# Claims ↔ Evidence Ledger

One row per claim the thesis may make. Status vocabulary:

- **VERIFIED** — an executable check in this checkout produces the stated result.
- **UNVERIFIED** — code and tests exist but have never been compiled or run here.
- **UNMEASURED** — requires hardware, data or TensorFlow that is absent; no value is claimed.
- **NOT CLAIMED** — explicitly outside the thesis scope or the threat model.

Environment of record (2026-12-07): Python 3.14.10, `python3 -m pytest tests/ -q` →
**258 passed, 1 warning**; `validate_repo.py` → PASS. OpenJDK 27 only; **no** Gradle,
`kotlinc`, JDK 17/21, Android device, SDK 34 instrumentation or TensorFlow.

| ID | Claim | Evidence | Status | Wording constraint |
| --- | --- | --- | --- | --- |
| C1 | The Python reference pipeline and fusion rules behave as tested | `tests/` full suite (258) | VERIFIED | Say "Python reference"; never "the Android app does this". |
| C2 | Stage-2 temporal-persistence gating works and is default OFF | `tests/test_fusion_persistence.py`, `tests/test_config_flags.py` | VERIFIED | Synthetic fixtures only; flag is `fusion.temporal.persistence_v1: false`. |
| C3 | Evidence chunks are tamper-evident against naive edit/swap/truncate/replay | `tests/test_evidence_chaining.py` | VERIFIED (Python) | Unkeyed SHA-256; not the Android store; not a signature. |
| C4 | Pre-manifest (legacy) evidence fails closed | `tests/test_evidence_chaining.py`, `docs/EVIDENCE_MIGRATION.md` | VERIFIED | Earlier artifacts are unverifiable/orphaned; no auto-migration. |
| C5 | Freeze verifier checks asset hashes, subject-disjoint splits and the class map | `tests/test_freeze_verifier.py` | VERIFIED | Operator-supplied manifests only; no dataset was evaluated. |
| C6 | TFLite tensor dtypes / INT8 quantization | `freeze_verifier` record | UNMEASURED | TensorFlow absent; report the literal word UNMEASURED. |
| C7 | Evaluation statistics: confusion, macro P/R/F1, FPR/hour + Wilson CI, exact McNemar + Holm, keyed pairing | `tests/test_evaluate_stats.py` | VERIFIED on synthetic/hand-computed fixtures | No real-data precision/recall/FPR values exist. |
| C8 | The four-class taxonomy is empirically canonical | `config/taxonomy_mapping.yaml` | NOT CLAIMED | It is an **a priori projection**, not derived from measurements; UNKNOWN/abstention reported separately. |
| C9 | FCM→SMS→BLE→queue failover with stable idempotency and restart-safe dedup | `AlertFallbackTest.kt` (12 tests written) | UNVERIFIED | Kotlin never compiled; SMS/BLE are interfaces, not real transports. |
| C10 | StrongBox/KeyInfo custody classification and fail-closed policy | `KeyCustodyTest.kt` (13 tests written) | UNVERIFIED | Same; no device attestation exists. |
| C11 | Android build, unit tests and instrumented tests pass | — | UNVERIFIED | No Gradle/JDK 17; CI kotlin job is advisory only. |
| C12 | On-device p50/p95 latency, memory, battery, thermal behaviour | `scripts/python/device_profile.py`, `DeviceProfileTest.kt` | UNMEASURED | Harness only; every numeric table cell stays TBD until an operator supplies measurements. |
| C13 | Evidence integrity holds against an attacker who controls the device key | — | NOT CLAIMED | Tamper-evident against outsiders only; the HMAC/key path is the primary defence. |
| C14 | The app actually sends SMS/BLE/calls in an emergency | `AlertFallback.kt` interfaces | NOT CLAIMED | Manual SOS is user-only and local; the project never auto-places emergency calls/SMS. |
| C15 | Real-world detection accuracy, recall, FPR/hour | — | UNMEASURED | No labelled real dataset or device run; synthetic-only results must be labelled synthetic. |

## Standing limits

- **Kotlin is uncompiled.** Every Kotlin claim (C9, C10, C11) is unverified until an
  operator runs JDK 17/21 + Gradle 8.7 on a machine with the Android SDK.
- **No keyed chain was added.** C3 remains tamper-evidence, not authentication; closing
  C13 requires key custody/attestation outside this environment.
- **No device measurements exist.** C6 and C12 must stay UNMEASURED until TensorFlow and
  hardware are supplied; do not infer numbers from the harness.
- **Taxonomy is a projection.** C8 must be presented as a pre-registered many-to-one
  mapping with a reconciliation table and a separate abstention rate.

## How a status can be upgraded

1. Run `./gradlew :core:testDebugUnitTest :ml-fusion:testDebugUnitTest :app:testDebugUnitTest :data:testDebugUnitTest :testing:testDebugUnitTest`
   on JDK 17/21 with Gradle 8.7 → C9/C10 become VERIFIED or fail loudly. Follow
   [`TOOLCHAIN_RUNBOOK.md`](./TOOLCHAIN_RUNBOOK.md) and run
   `tools/verify_toolchain.sh` first; the CI Kotlin job stays advisory until a real
   green run with uploaded artifacts exists.
2. Install TensorFlow and re-run `freeze_verifier.py` against real assets → C6 gains
   measured dtypes. No TensorFlow, schema module or `.tflite` asset exists in this
   environment, so C6 stays UNMEASURED here.
3. Run `DeviceProfileTest` on a device and feed the exports to `device_profile.py` →
   C12 gains operator-labelled measurements. Follow
   [`DEVICE_MEASUREMENT_RUNBOOK.md`](./DEVICE_MEASUREMENT_RUNBOOK.md); fixtures under
   `tests/fixtures/device/` are synthetic format samples, never measured data.
4. Obtain a labelled, licence-cleared dataset → C7/C15 can report real metrics, still
   labelled by split and subject-disjointness.
