package com.humanblackbox.data

import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.SecureRandom
import java.security.spec.ECGenParameterSpec

/** Reported Keystore protection level. The numeric Android values are mapped only at the boundary. */
enum class KeyCustodySecurityLevel { UNKNOWN, SOFTWARE, TRUSTED_ENVIRONMENT, STRONGBOX }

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
 * claim that attestation was remotely verified.
 */
data class KeyCustodyStatus(
    val policy: KeyCustodyPolicy,
    val strongBoxRequested: Boolean,
    val reportedSecurityLevel: KeyCustodySecurityLevel,
    val attestationChainPresent: Boolean,
    val allowed: Boolean,
    val reason: String,
)

fun evaluateKeyCustody(
    strongBoxRequested: Boolean,
    reportedSecurityLevel: KeyCustodySecurityLevel,
    attestationChainPresent: Boolean,
    policy: KeyCustodyPolicy = KeyCustodyPolicy.STRICT,
): KeyCustodyStatus {
    val order = listOf(
        KeyCustodySecurityLevel.UNKNOWN,
        KeyCustodySecurityLevel.SOFTWARE,
        KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT,
        KeyCustodySecurityLevel.STRONGBOX,
    )
    val sufficient = order.indexOf(reportedSecurityLevel) >= order.indexOf(policy.minimumSecurityLevel)
    val allowed = strongBoxRequested &&
        (!policy.requireStrongBox || reportedSecurityLevel == KeyCustodySecurityLevel.STRONGBOX) &&
        (policy.allowSoftwareFallback || reportedSecurityLevel != KeyCustodySecurityLevel.SOFTWARE) &&
        sufficient &&
        attestationChainPresent
    val reason = when {
        !strongBoxRequested -> "StrongBox was not requested for the key"
        reportedSecurityLevel == KeyCustodySecurityLevel.SOFTWARE && !policy.allowSoftwareFallback ->
            "Software-backed key rejected by custody policy"
        !sufficient -> "Key security level ${reportedSecurityLevel.name} below ${policy.minimumSecurityLevel.name}"
        policy.requireStrongBox && reportedSecurityLevel != KeyCustodySecurityLevel.STRONGBOX ->
            "Key is not StrongBox-backed"
        !attestationChainPresent -> "Attestation chain missing; fail closed"
        else -> "Custody policy satisfied"
    }
    return KeyCustodyStatus(policy, strongBoxRequested, reportedSecurityLevel, attestationChainPresent, allowed, reason)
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
        val level = (keyStore.getKey(alias, null) as? KeyInfo)?.let(::securityLevelOf)
            ?: KeyCustodySecurityLevel.UNKNOWN
        evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = level,
            attestationChainPresent = chainPresent,
            policy = custodyPolicy(),
        )
    }.getOrElse {
        KeyCustodyStatus(
            policy = custodyPolicy(),
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.UNKNOWN,
            attestationChainPresent = false,
            allowed = false,
            reason = "StrongBox custody could not be established; fail closed",
        )
    }

    private fun securityLevelOf(info: KeyInfo): KeyCustodySecurityLevel {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return KeyCustodySecurityLevel.UNKNOWN
        return when (info.securityLevel) {
            KeyProperties.SECURITY_LEVEL_STRONGBOX -> KeyCustodySecurityLevel.STRONGBOX
            KeyProperties.SECURITY_LEVEL_TRUSTED_ENVIRONMENT -> KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT
            KeyProperties.SECURITY_LEVEL_SOFTWARE -> KeyCustodySecurityLevel.SOFTWARE
            else -> KeyCustodySecurityLevel.UNKNOWN
        }
    }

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
