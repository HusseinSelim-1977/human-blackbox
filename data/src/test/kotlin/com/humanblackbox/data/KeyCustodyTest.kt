package com.humanblackbox.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * JVM unit tests for the pure custody logic. No Android class is loaded: the security-level
 * codes below mirror the public KeyProperties contract (SOFTWARE=0, TEE=1, STRONGBOX=2) and
 * are intentionally duplicated so the test does not depend on a stubbed android.jar.
 */
class KeyCustodyTest {
    private val strict = KeyCustodyPolicy.STRICT

    @Test
    fun strongBoxCodeClassifiesAsStrongBoxOnApi31Plus() {
        assertEquals(
            KeyCustodySecurityLevel.STRONGBOX,
            classifySecurityLevel(SECURITY_LEVEL_STRONGBOX, isInsideSecureHardware = true, sdkInt = 34),
        )
    }

    @Test
    fun trustedEnvironmentCodeClassifiesAsTrustedEnvironment() {
        assertEquals(
            KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT,
            classifySecurityLevel(SECURITY_LEVEL_TEE, isInsideSecureHardware = true, sdkInt = 34),
        )
    }

    @Test
    fun softwareCodeClassifiesAsSoftwareEvenInsideSecureHardware() {
        assertEquals(
            KeyCustodySecurityLevel.SOFTWARE,
            classifySecurityLevel(SECURITY_LEVEL_SOFTWARE, isInsideSecureHardware = true, sdkInt = 34),
        )
    }

    @Test
    fun unrecognisedCodeClassifiesAsUnknown() {
        assertEquals(
            KeyCustodySecurityLevel.UNKNOWN,
            classifySecurityLevel(SECURITY_LEVEL_UNRECOGNISED, isInsideSecureHardware = true, sdkInt = 34),
        )
    }

    @Test
    fun preApi31HardwareBackedKeyClassifiesAsTrustedEnvironmentOnly() {
        assertEquals(
            KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT,
            classifySecurityLevel(SECURITY_LEVEL_UNRECOGNISED, isInsideSecureHardware = true, sdkInt = 30),
        )
    }

    @Test
    fun preApi31SoftwareKeyClassifiesAsUnknown() {
        assertEquals(
            KeyCustodySecurityLevel.UNKNOWN,
            classifySecurityLevel(SECURITY_LEVEL_SOFTWARE, isInsideSecureHardware = false, sdkInt = 30),
        )
    }

    @Test
    fun strictPolicyAcceptsStrongBoxKeyWithAttestation() {
        val status = evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.STRONGBOX,
            attestationChainPresent = true,
            policy = strict,
        )
        assertTrue(status.allowed)
        assertEquals(KeyCustodyFallback.NONE, status.fallback)
    }

    @Test
    fun strictPolicyFailsClosedOnUnknownSecurityLevel() {
        val status = evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.UNKNOWN,
            attestationChainPresent = true,
            policy = strict,
        )
        assertFalse(status.allowed)
        assertEquals(KeyCustodyFallback.KEY_UNREADABLE, status.fallback)
        assertTrue(status.reason.contains("UNKNOWN"))
    }

    @Test
    fun strictPolicyRejectsTrustedEnvironmentWithExplicitFallbackStatus() {
        val status = evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT,
            attestationChainPresent = true,
            policy = strict,
        )
        assertFalse(status.allowed)
        assertEquals(KeyCustodyFallback.STRONGBOX_UNAVAILABLE, status.fallback)
        assertTrue(status.reason.contains("STRONGBOX_UNAVAILABLE"))
    }

    @Test
    fun strictPolicyFailsClosedWhenStrongBoxIsNotAvailable() {
        val status = evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.STRONGBOX,
            attestationChainPresent = true,
            policy = strict,
            strongBoxAvailable = false,
        )
        assertFalse(status.allowed)
        assertEquals(KeyCustodyFallback.STRONGBOX_UNAVAILABLE, status.fallback)
    }

    @Test
    fun strictPolicyFailsClosedWhenAttestationChainIsMissing() {
        val status = evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.STRONGBOX,
            attestationChainPresent = false,
            policy = strict,
        )
        assertFalse(status.allowed)
        assertEquals(KeyCustodyFallback.ATTESTATION_UNAVAILABLE, status.fallback)
    }

    @Test
    fun explicitSoftwareFallbackPolicyAllowsTrustedEnvironmentButLabelsTheFallback() {
        val status = evaluateKeyCustody(
            strongBoxRequested = true,
            reportedSecurityLevel = KeyCustodySecurityLevel.TRUSTED_ENVIRONMENT,
            attestationChainPresent = true,
            policy = KeyCustodyPolicy.EXPLICIT_SOFTWARE_FALLBACK,
        )
        assertTrue(status.allowed)
        assertEquals(KeyCustodyFallback.STRONGBOX_UNAVAILABLE, status.fallback)
    }

    @Test
    fun strongBoxNotRequestedAlwaysFailsClosed() {
        val status = evaluateKeyCustody(
            strongBoxRequested = false,
            reportedSecurityLevel = KeyCustodySecurityLevel.STRONGBOX,
            attestationChainPresent = true,
        )
        assertFalse(status.allowed)
        assertEquals(KeyCustodyFallback.NONE, status.fallback)
    }

    private companion object {
        const val SECURITY_LEVEL_SOFTWARE = 0
        const val SECURITY_LEVEL_TEE = 1
        const val SECURITY_LEVEL_STRONGBOX = 2
        const val SECURITY_LEVEL_UNRECOGNISED = 7
    }
}
