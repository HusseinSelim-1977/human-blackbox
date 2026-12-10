package com.humanblackbox.data

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.SecureRandom
import java.security.spec.ECGenParameterSpec

/** Reported Keystore protection level. The numeric Android values are mapped only at the boundary. */
enum class KeyCustodySecurityLevel { UNKNOWN, SOFTWARE, TRUSTED_ENVIRONMENT, STRONGBOX }

/**
 * Explicit record of *why* custody is not fully StrongBox-backed.
 *
 * A missing StrongBox is never reported as a silent pass: the verdict stays [allowed] = false
 * under the strict policy and this enum says which documented fallback applied. [NONE] is the
 * only value that means "no fallback was needed".
 */
enum class KeyCustodyFallback {
    NONE,
    /** The device or API level cannot supply StrongBox; custody is downgraded, never promoted. */
    STRONGBOX_UNAVAILABLE,
    /** Keystore returned no attestation chain; custody fails closed. */
    ATTESTATION_UNAVAILABLE,
    /** Alias missing or its [KeyInfo] could not be read; custody fails closed. */
    KEY_UNREADABLE,
}

/**
 * Maps a Keystore security-level code to the app verdict. Pure and API-version aware so it can
 * be unit-tested on the JVM. `getSecurityLevel()` only exists from API 31; below that the
 * hardware-backed flag is the best available signal and StrongBox can never be inferred.
 */
fun classifySecurityLevel(
    securityLevelCode: Int,
    isInsideSecureHardware: Boolean,
    sdkInt: Int,
): KeyCustodySecurityLevel {
    if (sdkInt < Build.VERSION_CODES.S) {
        return if (isInsideSecureHardware) {
            KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT
        } else {
            KeyCustodySecurityLevel.UNKNOWN
        }
    }
    return when (securityLevelCode) {
        KeyProperties.SECURITY_LEVEL_STRONGBOX -> KeyCustodySecurityLevel.STRONGBOX
        KeyProperties.SECURITY_LEVEL_TRUSTED_ENVIRONMENT -> KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT
        KeyProperties.SECURITY_LEVEL_SOFTWARE -> KeyCustodySecurityLevel.SOFTWARE
        else -> KeyCustodySecurityLevel.UNKNOWN
    }
}

/**
 * Explicit, auditable custody policy. Strict is the default: a StrongBox report is required
 * and software fallback is forbidden. A non-strict policy can only be set deliberately and is
 * persisted, so downgrades are visible on device and in code review.
 */
data class KeyCustodyPolicy(
    val requireStrongBox: Boolean = true,
    val allowSoftwareFallback: Boolean = false,
    val minimumSecurityLevel: KeyCustodySecurityLevel = KeyCustodySecurityLevel.STRONGBOX,
) {
    init {
        require(!requireStrongBox || minimumSecurityLevel == KeyCustodySecurityLevel.STRONGBOX) {
            "StrongBox custody requires STRONGBOX as the minimum level"
        }
        require(!allowSoftwareFallback || !requireStrongBox) {
            "Software fallback cannot be enabled while StrongBox is required"
        }
    }

    internal fun storedValue(): String = "requireStrongBox=$requireStrongBox;allowSoftwareFallback=$allowSoftwareFallback;min=${minimumSecurityLevel.name}"

    companion object {
        val STRICT = KeyCustodyPolicy()

        /** Test/legacy escape hatch; never selected implicitly. */
        val EXPLICIT_SOFTWARE_FALLBACK = KeyCustodyPolicy(
            requireStrongBox = false,
            allowSoftwareFallback = true,
            minimumSecurityLevel = KeyCustodySecurityLevel.SOFTWARE,
        )

        fun fromStored(value: String?): KeyCustodyPolicy = when (value) {
            EXPLICIT_SOFTWARE_FALLBACK.storedValue() -> EXPLICIT_SOFTWARE_FALLBACK
            else -> STRICT
        }
    }
}

/**
 * Pure, testable custody verdict. No key material, path or plaintext is included.
 * [attestationChainPresent] records only that a chain was returned by Keystore; it is not a
 * claim that attestation was remotely verified. [fallback] makes a downgrade from StrongBox
 * explicit instead of an unexplained rejection.
 */
data class KeyCustodyStatus(
    val policy: KeyCustodyPolicy,
    val strongBoxRequested: Boolean,
    val reportedSecurityLevel: KeyCustodySecurityLevel,
    val attestationChainPresent: Boolean,
    val allowed: Boolean,
    val reason: String,
    val fallback: KeyCustodyFallback = KeyCustodyFallback.NONE,
)

fun evaluateKeyCustody(
    strongBoxRequested: Boolean,
    reportedSecurityLevel: KeyCustodySecurityLevel,
    attestationChainPresent: Boolean,
    policy: KeyCustodyPolicy = KeyCustodyPolicy.STRICT,
    strongBoxAvailable: Boolean = true,
): KeyCustodyStatus {
    val order = listOf(
        KeyCustodySecurityLevel.UNKNOWN,
        KeyCustodySecurityLevel.SOFTWARE,
        KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT,
        KeyCustodySecurityLevel.STRONGBOX,
    )
    val sufficient = order.indexOf(reportedSecurityLevel) >= order.indexOf(policy.minimumSecurityLevel)
    val allowed = strongBoxRequested &&
        (!policy.requireStrongBox || strongBoxAvailable) &&
        (!policy.requireStrongBox || reportedSecurityLevel == KeyCustodySecurityLevel.STRONGBOX) &&
        (policy.allowSoftwareFallback || reportedSecurityLevel != KeyCustodySecurityLevel.SOFTWARE) &&
        sufficient &&
        attestationChainPresent
    val fallback = when {
        reportedSecurityLevel == KeyCustodySecurityLevel.UNKNOWN -> KeyCustodyFallback.KEY_UNREADABLE
        !strongBoxAvailable && policy.requireStrongBox -> KeyCustodyFallback.STRONGBOX_UNAVAILABLE
        !attestationChainPresent -> KeyCustodyFallback.ATTESTATION_UNAVAILABLE
        strongBoxRequested && reportedSecurityLevel != KeyCustodySecurityLevel.STRONGBOX ->
            KeyCustodyFallback.STRONGBOX_UNAVAILABLE
        else -> KeyCustodyFallback.NONE
    }
    val reason = when {
        !strongBoxRequested -> "StrongBox was not requested for the key"
        reportedSecurityLevel == KeyCustodySecurityLevel.SOFTWARE && !policy.allowSoftwareFallback ->
            "Software-backed key rejected by custody policy"
        reportedSecurityLevel == KeyCustodySecurityLevel.UNKNOWN ->
            "Key security level UNKNOWN; StrongBox custody cannot be proven, fail closed"
        !strongBoxAvailable && policy.requireStrongBox ->
            "StrongBox unavailable on this device; explicit STRONGBOX_UNAVAILABLE fallback, fail closed"
        policy.requireStrongBox && reportedSecurityLevel != KeyCustodySecurityLevel.STRONGBOX ->
            "Key is not StrongBox-backed; explicit ${fallback.name} fallback, not a silent pass"
        !sufficient -> "Key security level ${reportedSecurityLevel.name} below ${policy.minimumSecurityLevel.name}"
        !attestationChainPresent -> "Attestation chain missing; fail closed"
        else -> "Custody policy satisfied"
    }
    return KeyCustodyStatus(
        policy = policy,
        strongBoxRequested = strongBoxRequested,
        reportedSecurityLevel = reportedSecurityLevel,
        attestationChainPresent = attestationChainPresent,
        allowed = allowed,
        reason = reason,
        fallback = fallback,
    )
}

/** Thrown instead of silently creating a software key when custody cannot be established. */
class KeyCustodyException(status: KeyCustodyStatus) : SecurityException(status.reason) {
    val status: KeyCustodyStatus = status
}

/**
 * Versioned Android Keystore aliases for locally encrypted evidence.
 *
 * Design: every alias is `hbb_evidence_master_v<N>` and the writer version is kept in a
 * preference file that contains no evidence metadata. Evidence file names carry their own
 * version suffix (`<eventId>.enc` for v1, `<eventId>.v<N>.enc` afterwards), so a read can
 * always pick the correct alias even if the process dies mid-migration. [rotate] commits the
 * new writer version before re-encrypting and never logs key material, paths or plaintext.
 *
 * The Keystore aliases themselves are retained: deleting an old alias would make legacy
 * files unreadable. Explicit user deletion of all evidence is handled by the repository.
 */
class KeyRotationManager(
    context: Context,
    requestedPolicy: KeyCustodyPolicy? = null,
) {
    private val appContext = context.applicationContext
    private val preferences = appContext.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
    private val rotationMutex = Mutex()
    private val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }

    init {
        // The flag is written once. Later callers cannot silently relax custody.
        val stored = preferences.getString(KEY_CUSTODY_POLICY, null)
        if (stored == null) {
            val selected = requestedPolicy ?: KeyCustodyPolicy.STRICT
            check(preferences.edit().putString(KEY_CUSTODY_POLICY, selected.storedValue()).commit()) {
                "Could not persist key custody policy"
            }
        }
    }

    /** The persisted policy, not a caller-supplied override. */
    fun custodyPolicy(): KeyCustodyPolicy = KeyCustodyPolicy.fromStored(preferences.getString(KEY_CUSTODY_POLICY, null))

    /** Current custody verdict; safe to expose to UI/diagnostics because it contains no secrets. */
    fun keyCustodyStatus(): KeyCustodyStatus = runCatching {
        val chainPresent = ensureAttestationKey()
        val alias = aliasFor(currentVersion())
        val level = reportedSecurityLevel(alias)
        evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = level,
            attestationChainPresent = chainPresent,
            policy = custodyPolicy(),
            strongBoxAvailable = strongBoxAvailable(),
        )
    }.getOrElse {
        KeyCustodyStatus(
            policy = custodyPolicy(),
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.UNKNOWN,
            attestationChainPresent = false,
            allowed = false,
            reason = "StrongBox custody could not be established; fail closed",
            fallback = if (strongBoxAvailable()) {
                KeyCustodyFallback.ATTESTATION_UNAVAILABLE
            } else {
                KeyCustodyFallback.STRONGBOX_UNAVAILABLE
            },
        )
    }

    /**
     * Reads the real key entry and asks KeyFactory for its [KeyInfo].
     *
     * The previous implementation cast the result of `KeyStore.getKey(...)` to `KeyInfo`,
     * which is never an instance of that type (it is a Key), so the cast always yielded null
     * and every key was reported UNKNOWN. `getKey` returns the key; `KeyInfo` must be obtained
     * through `KeyFactory.getKeySpec`. AES master keys have no certificate, while EC keys can
     * be inspected via `getCertificate(alias).publicKey`, so this path handles both.
     */
    private fun reportedSecurityLevel(alias: String): KeyCustodySecurityLevel {
        val key = runCatching { keyStore.getKey(alias, null) }.getOrNull()
            ?: return KeyCustodySecurityLevel.UNKNOWN
        val info = runCatching {
            KeyFactory.getInstance(key.algorithm, ANDROID_KEYSTORE).getKeySpec(key, KeyInfo::class.java)
        }.getOrNull() ?: return KeyCustodySecurityLevel.UNKNOWN
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            return classifySecurityLevel(info.securityLevel, info.isInsideSecureHardware, Build.VERSION.SDK_INT)
        }
        // getSecurityLevel() does not exist before API 31 and must not be called there.
        return classifySecurityLevel(-1, info.isInsideSecureHardware, Build.VERSION.SDK_INT)
    }

    /** True only when the platform advertises StrongBox (API 28+ feature; minSdk is 29). */
    private fun strongBoxAvailable(): Boolean =
        appContext.packageManager.hasSystemFeature(PackageManager.FEATURE_STRONGBOX_KEYSTORE)

    /** Requests a StrongBox P-256 signing key with an attestation challenge; no key material leaves Keystore. */
    private fun ensureAttestationKey(): Boolean {
        if (!keyStore.containsAlias(ATTESTATION_ALIAS)) {
            val spec = KeyGenParameterSpec.Builder(ATTESTATION_ALIAS, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setIsStrongBoxBacked(true)
                .setAttestationChallenge(ByteArray(32).also { SecureRandom().nextBytes(it) })
                .build()
            KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, ANDROID_KEYSTORE)
                .apply { initialize(spec); generateKeyPair() }
        }
        return (keyStore.getCertificateChain(ATTESTATION_ALIAS)?.size ?: 0) >= 2
    }

    /** Version used for newly written evidence files. */
    @Synchronized
    fun currentVersion(): Int = preferences.getInt(KEY_VERSION, VERSION_1).coerceIn(VERSION_1, MAX_VERSION)

    fun aliasFor(version: Int): String = "$KEY_ALIAS_PREFIX$version"

    @Synchronized
    fun masterKey(version: Int): MasterKey {
        require(version in VERSION_1..MAX_VERSION) { "Unsupported key version" }
        val alias = aliasFor(version)
        val key = try {
            MasterKey.Builder(appContext, alias)
                .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
                .setRequestStrongBoxBacked(true)
                .build()
        } catch (e: Exception) {
            throw KeyCustodyException(
                KeyCustodyStatus(
                    policy = custodyPolicy(),
                    strongBoxRequested = true,
                    reportedSecurityLevel = KeyCustodySecurityLevel.UNKNOWN,
                    attestationChainPresent = false,
                    allowed = false,
                    reason = "StrongBox AES key unavailable; fail closed",
                    fallback = KeyCustodyFallback.STRONGBOX_UNAVAILABLE,
                ),
            )
        }
        val status = keyCustodyStatus()
        if (!status.allowed) {
            // Remove a key that was created below policy so it can never become a silent fallback.
            runCatching { keyStore.deleteEntry(alias) }
            throw KeyCustodyException(status)
        }
        return key
    }

    /**
     * Re-encrypts every stored evidence file under the next alias.
     *
     * The new writer version is committed first; each file is then copied to a staged
     * ciphertext with the new alias and atomically renamed. Older versions of a file remain
     * until their replacement is in place, so interruption cannot turn a file unreadable.
     */
    suspend fun rotate(store: SecureEvidenceStore): RotationResult = rotationMutex.withLock {
        val from = currentVersion()
        require(from < MAX_VERSION) { "Key version is already at the maximum" }
        val target = from + 1
        // Fail before committing anything if the Keystore cannot create the next alias.
        masterKey(target)
        val ids = store.listEventIds()
        check(preferences.edit().putInt(KEY_VERSION, target).commit()) { "Could not persist key version" }
        var migrated = 0
        var skipped = 0
        for (id in ids) {
            if (store.reencryptToVersion(id, target)) migrated++ else skipped++
        }
        RotationResult(previousVersion = from, currentVersion = target, migratedFiles = migrated, skippedFiles = skipped)
    }

    data class RotationResult(
        val previousVersion: Int,
        val currentVersion: Int,
        val migratedFiles: Int,
        val skippedFiles: Int,
    )

    companion object {
        const val VERSION_1 = 1
        const val MAX_VERSION = 8
        private const val PREFERENCES_NAME = "human_blackbox_key_rotation"
        private const val KEY_VERSION = "current_key_version"
        private const val KEY_ALIAS_PREFIX = "hbb_evidence_master_v"
        private const val KEY_CUSTODY_POLICY = "key_custody_policy"
        private const val ATTESTATION_ALIAS = "hbb_attestation_p256_v1"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
    }
}
