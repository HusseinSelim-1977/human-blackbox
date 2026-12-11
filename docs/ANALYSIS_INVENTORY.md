# ANALYSIS INVENTORY

Phase 0.2 deliverable. Every tracked source file is listed below with purpose,
public surface, grep-verified callers, test coverage and known issues. Caller
verification excludes `docs/`, `*.md` and the `session/chat.txt` transcript.

Sections: Kotlin/Android/Gradle (A), Python modules and tests (B), support surface
docs/config/scripts/swarm/root (C), then the D1-D12 defect ledger with file and line
evidence.

The Python baseline recorded in section B is the pre-stabilization state; S0 fixed it
and the current result is 187 passed (see `docs/PROGRESS.md`).

## A. Kotlin, Android and Gradle

Scope: every tracked `*.kt`, `*.kts`, `*.xml` under `core/ sensors/ ml-audio/ ml-motion/ ml-vision/ ml-fusion/ data/ cloud/ testing/ localruntime/ app/`, plus root `settings.gradle.kts`, `build.gradle.kts`, `gradle.properties`, per-module `build.gradle.kts`, and `scripts/` Gradle files. Enumerated with `git ls-files`, opened and read. Callers verified by `rg` across the repository except `docs/`, `*.md` and the `session/chat.txt` transcript. `gradle/libs.versions.toml` is **not tracked and not present** (no version catalog).

## 1. File inventory

| path | language | purpose | public types/functions | callers (grep-verified) | test coverage | known issues |
| --- | --- | --- | --- | --- | --- | --- |
| settings.gradle.kts | Gradle Kotlin DSL | Declares 12 included modules and repository policy | `include(...)` | Gradle | NONE | Repositories unfiltered after removing the non-existent `includeGroupBy` allowlist; version catalog absent |
| build.gradle.kts | Gradle Kotlin DSL | Root plugin versions and `printModules` task | `plugins {}`, `printModules` | Gradle | NONE | No native-image plugin; plugin versions declared here |
| gradle.properties | Java properties | Build-wide Android/Kotlin/Gradle flags | n/a | Gradle | NONE | Configuration cache enabled; no native-image plugin/config |
| app/build.gradle.kts | Gradle Kotlin DSL | `:app` Android application config | dependencies block | Gradle | NONE | minSdk 29/targetSdk 34; firebase-messaging always on classpath; google-services only if json present |
| app/src/main/AndroidManifest.xml | XML | App manifest, permissions, launcher activity | `MainActivity` | Android runtime | NONE | No service or foregroundServiceType; INTERNET comment says no network I/O |
| app/src/main/kotlin/com/humanblackbox/app/LiveAdapterBridge.kt | Kotlin | Wires live hardware adapters into `LocalModelRuntime` | `LiveAdapterBridge` | MainActivity | NONE | `start()` collects three flows forever inside `coroutineScope`; no failure handling |
| app/src/main/kotlin/com/humanblackbox/app/LiveDashboard.kt | Kotlin | Compose live dashboard, council and benchmark panels | `LiveDashboard` | MainActivity | NONE | "LOCAL ESCALATION SENT" wording despite no dispatch; ~418 lines UI |
| app/src/main/kotlin/com/humanblackbox/app/LocalEventStore.kt | Kotlin | Encrypted prefs for contacts/events/consent; coarse location helper | `EmergencyContact`, `LocalSosEvent`, `LocalEventStore`, `CoarseLocation` | MainActivity | NONE | Uses alpha `security-crypto`; reads cached GPS/network fix rounded to 2 decimals (~1 km) |
| app/src/main/kotlin/com/humanblackbox/app/MainActivity.kt | Kotlin | Compose app shell, permission flow, manual SOS and 20 s check-in | `MainActivity`, `onSos` | Launcher intent | NONE | Check-in 20 s vs docs 15 s; calls FCM registrar despite local-only claim; 488-line activity |
| app/src/main/kotlin/com/humanblackbox/app/ManualSosController.kt | Kotlin | Manual SOS decision + local notification manager | `ManualSosController`, `LocalCheckInState`, `LocalManualSosController`, `LocalAlertNotifier` | MainActivity | NONE | Doc says "Placeholder: no emergency call, SMS or contact alert"; notification only |
| app/src/main/kotlin/com/humanblackbox/app/Screens.kt | Kotlin | Compose SOS/contacts/history/models/privacy sections | `SosSection`, `ContactsSection`, `HistorySection`, `StatusSection`, `PrivacySection` | MainActivity | NONE | No tests |
| app/src/main/res/drawable/ic_sos_notification.xml | XML | White notification vector icon | n/a | LocalAlertNotifier | NONE | none |
| app/src/main/res/values/themes.xml | XML | App theme | `Theme.HumanBlackBox` | Manifest | NONE | Parent `android:Theme.Material.NoActionBar`, not Material3 |
| core/build.gradle.kts | Gradle Kotlin DSL | `:core` library config | deps | Gradle | NONE | Test deps declared but core has no test sources |
| core/src/main/kotlin/com/humanblackbox/core/EventModels.kt | Kotlin | Shared event/detection contracts | `Modality`, `EventType`, `ClassProbability`, `Detection`, `Explanation`, `Decision`, `Action`, `EvidenceBundle`, `ModelStatus`, `clamp01`, `EVENT_CLASSES`, `CLASS_COUNT`, `CLASS_LABELS`, `ModalityClassifier` | ml-audio, ml-motion, ml-fusion, data, app, testing | NONE (TestFixtures constructs `Detection`/`Decision`) | `EvidenceBundle` unused; comment at line 90 says vision implements `ModalityClassifier`, it does not |
| core/src/main/kotlin/com/humanblackbox/core/FeatureFlags.kt | Kotlin | Data-driven modality kill switches | `ConfigSource`, `FeatureFlag`, `FeatureFlags` | none found | NONE | Not wired into app or modules |
| core/src/main/kotlin/com/humanblackbox/core/LiveRuntimeContracts.kt | Kotlin | Frontend/runtime contracts | `LinkStatus`, `HardwareLink`, `AdapterStatus`, `ModelThought`, `CouncilMessage`, `RuntimeBenchmark`, `RuntimeBackend`, `RuntimeModelState`, `RuntimeModelStatus`, `RuntimeSnapshot`, `LocalModelRuntime` | localruntime, sensors, app | NONE | `onAdapterStatuses` default is a no-op |
| core/src/main/kotlin/com/humanblackbox/core/ModelStatusRegistry.kt | Kotlin | Thread-safe model health registry | `ModelAvailability`, `DegradationReason`, `ModelHealth`, `ModelStatusSnapshot`, `ModelStatusRegistry` | none found | NONE | Not wired; no tests |
| core/src/main/kotlin/com/humanblackbox/core/PrivacyAuditLog.kt | Kotlin | Bounded in-memory privacy audit log | `AuditStage`, `AuditDestination`, `AuditFailure`, `AuditRecord`, `PrivacyAuditLog` | none found | NONE | Not wired; data module uses a different `PrivacyAuditLogger` |
| core/src/main/kotlin/com/humanblackbox/core/RuntimeConfig.kt | Kotlin | Typed detection thresholds and energy policy | `EnergyPolicy`, `RuntimeConfig` | none found | NONE | Verification window 3–10 s, inconsistent with 20 s UI check-in |
| sensors/build.gradle.kts | Gradle Kotlin DSL | `:sensors` library config | deps | Gradle | NONE | CameraX and lifecycle deps |
| sensors/src/main/AndroidManifest.xml | XML | Declares CAMERA/RECORD_AUDIO + optional camera feature | n/a | Android manifest merge | NONE | No foreground-service or background-camera permission |
| sensors/src/main/kotlin/com/humanblackbox/sensors/AudioCapture.kt | Kotlin | AudioRecord capture and 960/480 ms windowing | `AudioContracts`, `LogMelFeatureProvider`, `AudioWindowPreprocessor`, `AudioRecordSource` | none found (only `AudioContracts` used by LiveHardwareAdapters) | NONE | Preprocessor and AudioRecordSource unused; no `LogMelFeatureProvider` implementation exists |
| sensors/src/main/kotlin/com/humanblackbox/sensors/ImuFeatures.kt | Kotlin | IMU 32x9 feature encoder and window buffer | `ImuContracts`, `ImuFeatureEncoder`, `ImuWindowBuffer` | none found | NONE | Both classes unused; duplicates MotionClassifier.encodeWindow |
| sensors/src/main/kotlin/com/humanblackbox/sensors/LiveHardwareAdapters.kt | Kotlin | CameraX/AudioRecord/SensorManager live streams and link status | `LiveHardwareAdapters`, `createLiveHardwareAdapters` | MainActivity, LiveAdapterBridge | NONE | Camera binding needs a bound `PreviewView`; no tests |
| sensors/src/main/kotlin/com/humanblackbox/sensors/RollingEvidenceBuffer.kt | Kotlin | In-memory 60 s rolling evidence window | `EvidencePayload`, `EvidenceFrame`, `RollingEvidenceBuffer` | SensingService | NONE | Explicitly never persists (line 35 comment); not wired to app/data |
| sensors/src/main/kotlin/com/humanblackbox/sensors/SensingService.kt | Kotlin | Abstract foreground sensing service | `SensingService`, `FOREGROUND_NOTIFICATION_ID`, extras | none found | NONE | No concrete subclass; not declared in any manifest; needs FOREGROUND_SERVICE permission |
| sensors/src/main/kotlin/com/humanblackbox/sensors/SensorPipeline.kt | Kotlin | Sensor flow contracts and SensorManager pipeline | `AudioFrame`, `ImuSample`, `VisionFrame`, `AudioFrameSource`, `VisionFrameSource`, `SensorPipeline`, `AndroidSensorPipeline` | SensingService; RollingEvidenceBuffer | NONE | Not wired to app; gyro/accel pairing implemented |
| sensors/src/main/kotlin/com/humanblackbox/sensors/VisionCapture.kt | Kotlin | CameraX 320x320 frame capture | `VisionContracts`, `VisionFrameConverter`, `BitmapVisionFrameConverter`, `CameraXVisionSource` | LiveHardwareAdapters | NONE | Per-frame bitmap allocation/crop; no tests |
| ml-audio/build.gradle.kts | Gradle Kotlin DSL | `:ml-audio` library config | deps | Gradle | NONE | TFLite 2.16.1 |
| ml-audio/src/main/kotlin/com/humanblackbox/mlaudio/AudioClassifier.kt | Kotlin | Perch-style audio head over TFLite | `AudioClassifier`, `fromAsset`, `logMel` (internal), constants | LocalModelLoader | NONE | Placeholder filterbank at line 66; frames beyond 20 zero-padded; hard-coded model version |
| ml-motion/build.gradle.kts | Gradle Kotlin DSL | `:ml-motion` library config | deps | Gradle | NONE | Depends on `:sensors` |
| ml-motion/src/main/kotlin/com/humanblackbox/mlmotion/MotionClassifier.kt | Kotlin | TCN/GRU motion head over TFLite | `MotionClassifier`, `encodeWindow`, `fromAsset`, constants | LocalModelLoader | NONE | Duplicated gravity/feature logic; no test |
| ml-vision/build.gradle.kts | Gradle Kotlin DSL | `:ml-vision` library config | deps | Gradle | NONE | Depends on `:sensors` |
| ml-vision/src/main/kotlin/com/humanblackbox/mlvision/VisionClassifier.kt | Kotlin | YOLO+pose+temporal vision head over TFLite | `VisionClassifier`, `classify(frame,fps)`, `fromAsset`, constants | LocalModelLoader | NONE | Does **not** implement `ModalityClassifier` (lines 33, 39, 44); no test |
| ml-fusion/build.gradle.kts | Gradle Kotlin DSL | `:ml-fusion` library config | deps | Gradle | NONE | junit test dep |
| ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/AdaptiveThresholdStore.kt | Kotlin | Maps per-user sensitivity to thresholds | `AdaptiveThresholdStore` | ContextEngineTest, AdaptiveThresholdStoreTest | AdaptiveThresholdStoreTest | Unused by app |
| ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/AlertPolicy.kt | Kotlin | User-cancellable staged alert ladder | `AlertStage`, `AlertPolicyResult`, `AlertPolicy` | AlertPolicyTest | AlertPolicyTest | Not wired into app |
| ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/ContextEngine.kt | Kotlin | Context-flag threshold adjustment | `ContextFlag`, `ContextEngine` | ContextEngineTest | ContextEngineTest | Unused by app |
| ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt | Kotlin | Learned fusion TFLite head + hysteresis | `FusionEngine`, `decide`, `manualSos`, `reset`, `FEATURES`, `OUTPUT_SIZE`, `MODALITIES` | TemporalVerifier (constant), LocalModelLoader | NONE (no FusionEngineTest) | Writes exactly 27 features and enforces it (line 63); action uses hard-coded 0.90 notify |
| ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/SafetyThresholds.kt | Kotlin | Hard floors for safety thresholds | `SafetyThresholds`, `isActionableEvent` (internal), constants | AlertPolicy, AdaptiveThresholdStore, ContextEngine, TemporalVerifier, tests | SafetyThresholdsTest + 3 others | Floors hard-coded by design |
| ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/TemporalVerifier.kt | Kotlin | Two-modality sustained-tick verification gate | `VerificationTick`, `VerificationState`, `TemporalVerifier` | TemporalVerifierTest | TemporalVerifierTest | Not wired into app |
| ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/AdaptiveThresholdStoreTest.kt | Kotlin | Unit tests for threshold mapping | `AdaptiveThresholdStoreTest` | Gradle test | covers AdaptiveThresholdStore | none |
| ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/AlertPolicyTest.kt | Kotlin | Unit tests for alert staging | `AlertPolicyTest` | Gradle test | covers AlertPolicy | none |
| ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/ContextEngineTest.kt | Kotlin | Unit tests for context adjustment | `ContextEngineTest` | Gradle test | covers ContextEngine, AdaptiveThresholdStore | none |
| ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/SafetyThresholdsTest.kt | Kotlin | Unit tests for floors | `SafetyThresholdsTest` | Gradle test | covers SafetyThresholds | none |
| ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/TemporalVerifierTest.kt | Kotlin | Unit tests for verification states | `TemporalVerifierTest` | Gradle test | covers TemporalVerifier | none |
| ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/TestFixtures.kt | Kotlin | Shared test builders | `testDecision`, `testDetection`, `tickWithVotes` (internal) | AlertPolicyTest, TemporalVerifierTest | NONE (helper) | none |
| data/build.gradle.kts | Gradle Kotlin DSL | `:data` library with Room/KSP | deps | Gradle | NONE | Room 2.6.1, DataStore, security-crypto |
| data/src/main/AndroidManifest.xml | XML | Empty manifest | n/a | Manifest merge | NONE | none |
| data/src/main/kotlin/com/humanblackbox/data/BlackBoxDatabase.kt | Kotlin | Room DB and DAO, metadata-only tables | `BlackBoxDao`, `BlackBoxDatabase` | BlackBoxDataRepository | NONE | exportSchema=false; no migrations; singleton |
| data/src/main/kotlin/com/humanblackbox/data/BlackBoxDataRepository.kt | Kotlin | Facade over Room, evidence store, key rotation, audit | `ContributionBucket`, `EventHistory`, `AnonymizedDecisionLog`, `BlackBoxDataRepository` | none found | NONE | Not wired into app |
| data/src/main/kotlin/com/humanblackbox/data/DecisionLogEntity.kt | Kotlin | Anonymized decision-log Room row | `DecisionLogEntity` | BlackBoxDatabase, BlackBoxDataRepository | NONE | none |
| data/src/main/kotlin/com/humanblackbox/data/EventHistoryEntity.kt | Kotlin | Event metadata Room row | `EventHistoryEntity` | BlackBoxDatabase, BlackBoxDataRepository | NONE | none |
| data/src/main/kotlin/com/humanblackbox/data/ModelStatusEntity.kt | Kotlin | Model status Room row | `ModelStatusEntity` | BlackBoxDatabase, BlackBoxDataRepository | NONE | none |
| data/src/main/kotlin/com/humanblackbox/data/KeyRotationManager.kt | Kotlin | Keystore aliases, StrongBox custody, rotation | `KeyCustodySecurityLevel`, `KeyCustodyPolicy`, `KeyCustodyStatus`, `evaluateKeyCustody`, `KeyCustodyException`, `KeyRotationManager` | SecureEvidenceStore, BlackBoxDataRepository | NONE | Line 146 casts `KeyStore.getKey` result to `KeyInfo` (always null), so security level is always UNKNOWN and strict policy fails closed; StrongBox required by default |
| data/src/main/kotlin/com/humanblackbox/data/OutboundQueue.kt | Kotlin | JSONL offline queue for metadata/evidence refs | `OutboundMetadata`, `OutboundKind`, `OutboundItem`, `OutboundQueue` | cloud workers, AlertRepository | NONE | Unused Bluetooth/SMS/telephony and crypto imports (lines 3–18) |
| data/src/main/kotlin/com/humanblackbox/data/PrivacyAuditLogger.kt | Kotlin | Local anonymized audit file | `AuditActor`, `AuditEvent`, `AuditOutcome`, `PrivacyAuditEntry`, `PrivacyAuditLogger` | BlackBoxDataRepository, PrivacySettings, cloud workers | NONE | Swallows all failures; no test |
| data/src/main/kotlin/com/humanblackbox/data/PrivacySettings.kt | Kotlin | DataStore modality kill switches and upload consent | `PrivacySettings` | MainActivity, ConsentedEvidenceUploadWorker, BlackBoxDataRepository | NONE | Modalities default true; upload consent default false |
| data/src/main/kotlin/com/humanblackbox/data/SecureEvidenceStore.kt | Kotlin | Encrypted `.enc` evidence files | `SecureEvidenceStore` | BlackBoxDataRepository, KeyRotationManager | NONE | Depends on KeyRotationManager path, so save fails while custody check fails |
| cloud/build.gradle.kts | Gradle Kotlin DSL | `:cloud` Firebase/WorkManager library | deps | Gradle | NONE | No firebase-auth dependency |
| cloud/src/main/AndroidManifest.xml | XML | Declares INTERNET | n/a | Manifest merge | NONE | No services/receivers declared for workers |
| cloud/src/main/kotlin/com/humanblackbox/cloud/AlertRepository.kt | Kotlin | Alert dispatch interface and Firestore repository | `AlertDispatchResult`, `AlertDispatcher`, `FirestoreAlertRepository` | MinimalAlertSyncWorker | NONE | No tests |
| cloud/src/main/kotlin/com/humanblackbox/cloud/BackoffPolicy.kt | Kotlin | Exponential backoff and connectivity guard | `BackoffPolicy`, `ConnectivityGuard` | MinimalAlertSyncWorker, ConsentedEvidenceUploadWorker, AlertRepository | NONE | No tests |
| cloud/src/main/kotlin/com/humanblackbox/cloud/ConsentedEvidenceUploadWorker.kt | Kotlin | WorkManager worker for consented encrypted upload | `ConsentedEvidenceUploadWorker`, `inputData`, `enqueue` | none found | NONE | Never enqueued anywhere in repo |
| cloud/src/main/kotlin/com/humanblackbox/cloud/FcmTopicRegistrar.kt | Kotlin | FCM token/topic registration helper | `FcmRegistrationStatus`, `FcmRegistrationResult`, `FcmTopicRegistrar`, `subscribeAlertsTopic` | MainActivity, FirestoreAlertGateway | NONE | Token fetched but not persisted; requires FirebaseApp |
| cloud/src/main/kotlin/com/humanblackbox/cloud/FirestoreAlertGateway.kt | Kotlin | Six-field Firestore alert + Storage upload gateways | `MinimalAlert`, `toMinimalAlert`, `toOutboundMetadata`, `FirestoreAlertGateway`, `SAFE_EVIDENCE_EVENT_ID`, `SAFE_ENCRYPTED_PATH`, `ConsentedEvidenceUploader` | AlertRepository, ConsentedEvidenceUploadWorker, FcmTopicRegistrar | NONE | Duplicated `SAFE_ENCRYPTED_PATH` regex; upload path untested |
| cloud/src/main/kotlin/com/humanblackbox/cloud/MinimalAlertSyncWorker.kt | Kotlin | WorkManager worker for metadata alerts | `MinimalAlertSyncWorker`, `inputData`, `enqueue` | none found | NONE | Never enqueued anywhere in repo |
| localruntime/build.gradle.kts | Gradle Kotlin DSL | `:localruntime` library config | deps | Gradle | NONE | Depends on all four `ml-*` heads |
| localruntime/src/main/AndroidManifest.xml | XML | Empty manifest | n/a | Manifest merge | NONE | none |
| localruntime/src/main/kotlin/com/humanblackbox/localruntime/HeuristicLocalModelRuntime.kt | Kotlin | Deterministic rule runtime for Compose | `HeuristicLocalModelRuntime`, `createLocalModelRuntime` (2 overloads) | MainActivity | NONE | Test deps declared but no localruntime tests exist |
| localruntime/src/main/kotlin/com/humanblackbox/localruntime/LocalModelLoader.kt | Kotlin | Optional asset/interpreter loader with statuses | `LocalModelAssets`, `LocalModelBindings`, `LocalModelLoader` (internal) | HeuristicLocalModelRuntime | NONE | Loads interpreters but never supplies tensor input |
| testing/build.gradle.kts | Gradle Kotlin DSL | `:testing` library config | deps | Gradle | NONE | `buildConfigField` used without `buildFeatures.buildConfig = true` (line 14) under AGP 8 default-off |
| testing/src/main/AndroidManifest.xml | XML | Empty manifest | n/a | Manifest merge | NONE | none |
| testing/src/main/kotlin/com/humanblackbox/testing/BenchmarkHarness.kt | Kotlin | Local classifier latency harness | `BenchmarkResult`, `BenchmarkHarness` | none found | NONE | Unused; requires `ModalityClassifier`, which Vision does not implement |
| testing/src/main/kotlin/com/humanblackbox/testing/BenchmarkHelpers.kt | Kotlin | Benchmark timing and CSV formatting helpers | `BenchmarkMeasure`, `BenchmarkFormats` | none found | NONE | Unused; no test |
| testing/src/main/kotlin/com/humanblackbox/testing/BenchmarkProtocol.kt | Kotlin | Validates operator-supplied benchmark JSON | `BenchmarkProtocol`, `FieldState`, `FieldStatus`, `BenchmarkValidation`, `validateBenchmarkRecord`, `formatBenchmarkReport` | BenchmarkProtocolTest | BenchmarkProtocolTest | Reporting only; no device run |
| testing/src/test/kotlin/com/humanblackbox/testing/BenchmarkProtocolTest.kt | Kotlin | Unit tests for protocol validation | `BenchmarkProtocolTest` | Gradle test | covers BenchmarkProtocol | none |
| scripts/build.gradle.kts | Gradle Kotlin DSL | JVM application for helper CLI | `mainClass` | Gradle | NONE | No project dependencies |
| scripts/src/main/kotlin/com/humanblackbox/scripts/Main.kt | Kotlin | Helper CLI (`validate-manifest`) | `main`, `validateManifest`, `printUsage` | Gradle run | NONE | `validateManifest` only does substring checks; other commands error out |

## 2. Module dependency graph

From `implementation(project(...))` in each `build.gradle.kts`:

- `:app` -> `:core`
- `:app` -> `:sensors`
- `:app` -> `:localruntime`
- `:app` -> `:ml-audio`
- `:app` -> `:ml-motion`
- `:app` -> `:ml-vision`
- `:app` -> `:ml-fusion`
- `:app` -> `:data`
- `:app` -> `:cloud`
- `:sensors` -> `:core`
- `:ml-audio` -> `:core`
- `:ml-motion` -> `:core`
- `:ml-motion` -> `:sensors`
- `:ml-vision` -> `:core`
- `:ml-vision` -> `:sensors`
- `:ml-fusion` -> `:core`
- `:localruntime` -> `:core`
- `:localruntime` -> `:ml-audio`
- `:localruntime` -> `:ml-motion`
- `:localruntime` -> `:ml-vision`
- `:localruntime` -> `:ml-fusion`
- `:data` -> `:core`
- `:cloud` -> `:core`
- `:cloud` -> `:data`
- `:testing` -> `:core`
- `:scripts` -> (none)

## 3. Android manifest + runtime permissions

Permissions declared in `app/src/main/AndroidManifest.xml`:
`RECORD_AUDIO`, `CAMERA`, `ACCESS_FINE_LOCATION`, `ACCESS_COARSE_LOCATION`, `POST_NOTIFICATIONS`, `INTERNET`.

- `sensors/src/main/AndroidManifest.xml`: `CAMERA`, `RECORD_AUDIO`; `uses-feature android.hardware.camera.any` with `required="false"`.
- `cloud/src/main/AndroidManifest.xml`: `INTERNET`.
- `data/`, `localruntime/`, `testing/`: empty manifests (no permissions).

Services / receivers / providers: **none declared in any manifest**. `MainActivity` is the only component (`exported="true"`, MAIN/LAUNCHER). `SensingService` is an abstract Kotlin class with `startForeground(...)`, but no concrete service is declared, so it cannot run.

`foregroundServiceType`: **not declared anywhere**.

Background camera/mic: **not declared**. The app declares no `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_CAMERA`, `FOREGROUND_SERVICE_MICROPHONE` or `ACCESS_BACKGROUND_LOCATION`, and no service with a camera/microphone type. Capture is lifecycle-bound to the visible Compose activity via `LiveHardwareAdapters.bindCameraPreview`.

## 4. Surprises / discrepancies

- `docs/ARCHITECTURE.md:74` says FusionEngine "writes 33 values per tick"; `FusionEngine.kt:63` requires exactly `FEATURES = 3*(CLASS_COUNT+1)+3 = 27`, and the writer emits 27. Doc is stale.
- `docs/ARCHITECTURE.md:74` says capture "supplies no gyro"; `SensorPipeline.kt:107-140` pairs gyroscope with accelerometer and registers `TYPE_GYROSCOPE`.
- `docs/ARCHITECTURE.md:23` calls the app screen "a stub" and `:76` says the "SOS button callback is unimplemented"; `MainActivity.kt:120` is a full Compose app and `onSos()` is implemented at `MainActivity.kt:249`.
- `docs/PHASED_PLAN.md` Phase 3 lists "foreground service, permissions and sensor drivers not implemented"; `SensingService.kt:21`, `SensorPipeline.kt:79` and `LiveHardwareAdapters.kt:63` implement them (though the service is not declared in a manifest).
- `docs/ARCHITECTURE.md:9,47,115` specify a 15 s countdown; the v2 app uses `CHECK_IN_SECONDS = 20` (`MainActivity.kt:66`) and `ManualSosController.kt:26` documents 20 s. `RuntimeConfig` uses 3–10 s.
- `app/src/main/AndroidManifest.xml:11` says "this app path performs no network I/O", but `MainActivity.kt:383` calls `FcmTopicRegistrar.registerForAlerts()` (FCM network) when cloud opt-in is enabled.
- `docs/ARCHITECTURE.md:90` says ":data ... 60 s rolling encrypted evidence"; `RollingEvidenceBuffer.kt:35` states it never persists/serialises, and the encrypted `SecureEvidenceStore` is not wired to capture.
- `core/EventModels.kt:90` says `ModalityClassifier` is the contract "implemented by audio, motion and vision heads"; `VisionClassifier.kt:33,39,44` implements no interface and its `classify(frame, fps)` differs.
- `data/KeyRotationManager.kt:146` casts `KeyStore.getKey(...)` to `KeyInfo`; `getKey` returns a `Key`, so the cast is always null and strict StrongBox policy fails closed, blocking `SecureEvidenceStore.save`.
- `docs/FRONTEND_RUNTIME.md` describes `VisionCapture`/`AudioCapture`/`ImuFeatures` adapters; the app actually uses `LiveHardwareAdapters` from `LiveHardwareAdapters.kt:63`.

## B. Python modules, tests and scripts

Generated from `git ls-files` on branch `main`, clean tree. Every entry below was opened and read.
Baseline command: `python3 -m pytest tests/ -q` (see §5). No file outside this report was modified.

Scope note: the repo has no `conftest.py`, `pytest.ini`, `pyproject.toml`, `setup.cfg`, or `tox.ini`
(`ls conftest.py pytest.ini pyproject.toml setup.cfg tox.ini` -> all "No such file"). Test discovery is
pytest defaults; `tests/` has 14 files and the repo root has two ad-hoc scripts (`debug_temporal.py`,
`test_fusion_ambient.py`). The root `test_fusion_ambient.py` is **not** under `tests/`, so the baseline
`pytest tests/` does not collect it.

## 1. `modules/` inventory

| path | one-line purpose | public classes/functions (signature) | imported by (grep-verified) | test coverage | known issues (file:line) |
|---|---|---|---|---|---|
| `modules/__init__.py` | Package re-export of shared contract types/constants. | module-level imports; `__all__` list | implicit on `import modules`; `tests/test_audio_detector.py:12` | indirect only | none |
| `modules/types.py` | Backwards-compatible alias that wildcard re-exports `modality_types`. | `from modules.modality_types import *` (no local defs) | `fusion.py`, `fusion_enhanced.py`, `pipeline.py`, `rolling_buffer.py`, `alert_sender.py`, detectors, many tests | via `modality_types` | Re-export only; no duplicate definitions (`types.py:8`) |
| `modules/modality_types.py` | Shared data contracts per `docs/CONTRACTS.md`. | `AudioChunk.__init__(audio_data,timestamp,duration_sec,source_id)`, `ImuSample.__init__(...)`, `Frame.__init__(image_data,timestamp,width,height,source_id)`, `ModalityScore.__init__(score,confidence,decision=None,timestamp=0.0,modality_type="UNKNOWN",raw_features=None,normalized_score=1.0,baseline_mean=None,baseline_std=None,context_tags=None)`, `ModalityScore.as_dict()`, constants `EMERGENCY/NORMAL/INDETERMINATE/AUDIO/MOTION/VISION/FUSION`, `SensorChunk` | `modules/__init__.py`, `fusion.py`, both detectors, tests; `tests/test_fusion.py:9`, `tests/test_fusion_ambient_boost.py:6` | `test_fusion`, `test_fusion_ambient_boost` + all tests via `modules.types` | none |
| `modules/alert_sender.py` | Emergency alert with user-cancellable countdown; hashes evidence only. | `AlertSender.__init__(device_id,encryption_key,user_consent_manager,*,countdown_sec=15,tick=1.0,sleep_fn=time.sleep,notifier=None)`, `cancel_user_countdown(event=None)`, `send(decision,evidence_buffer,user_id)->bool`, `_build_payload`, `_summarize_evidence` | `tests/test_alert_sender.py:11`, `tests/test_integration_e2e.py:39` | `test_alert_sender` (16), `test_integration_e2e` | Stand-in HMAC-SHA256 crypto, not AES-GCM (`alert_sender.py:10-14`); test-only kw-only hooks (`:16-19`) |
| `modules/audio_detector.py` | YAMNet-style audio scoring; numpy heuristic fallback. | `AudioDetector.__init__(model_path,config)`, `predict(audio_chunk,config)->ModalityScore`, `_features`, `_heuristic`, `_predict_model` | `tests/test_audio_detector.py:20`, `tests/test_integration_e2e.py:40`, root `test_fusion_ambient.py:7` | `test_audio_detector` (32), `test_integration_e2e` | Reads `emergency_thresholds.audio_noise` (`:97-100`) while `config/default.yaml:45` also defines `detectors.audio.audio_noise`; `_predict_model` has a dead "model not loaded" branch (`:217-223`) unreachable from `predict`; heuristic assumptions `:7,:30,:212` |
| `modules/vision_detector.py` | YOLOv8-nano branch else numpy pixel-statistics heuristic. | `VisionDetector.__init__(model_path,config)`, `predict(frame,config)->ModalityScore`, `mode` property, `_load_yolo`, `_heuristic_score`, `_predict_yolo` | `tests/test_vision_detector.py:6`, `tests/test_integration_e2e.py:47`, root `test_fusion_ambient.py:6` | `test_vision_detector` (12), `test_integration_e2e` | `DEFAULT_THRESHOLD=0.50` (`:28`) differs from `config/default.yaml:56` `0.45`; YOLO branch self-described untested (`:86-88`,`:170-172`); assumptions `:25-30` |
| `modules/motion_detector.py` | IMU/IMU-sequence scoring; LSTM branch else deterministic heuristic. | `MotionDetector.__init__(model_path,config)`, `predict(imu_sample,config)->ModalityScore`, `_cfg`, `_load_model`, `_model_score`, `_parse` | `tests/test_motion_detector.py:5`, `tests/test_integration_e2e.py:43`, root `test_fusion_ambient.py:8` | `test_motion_detector` (27), `test_integration_e2e` | Default `threshold=0.80` (`:198-199`) vs `config/default.yaml:48` `0.65`; default `freefall_g=0.35` (`:145`) vs config `0.45` (`:50`); heuristic assumptions `:4-6,:18-24,:105,:111` |
| `modules/evidence_store.py` | Encrypted per-session evidence file with HMAC + XOR keystream. | `EvidenceStore.__init__(storage_path,encryption_key)`, `save(evidence,session_id)->bool`, `load(session_id)->dict`, `list_sessions()->list[str]` | `tests/test_evidence_store.py:8`, `tests/test_integration_e2e.py:41` | `test_evidence_store` (21), `test_integration_e2e` | Stand-in crypto `:15-17`; format doc `:6-13` |
| `modules/rolling_buffer.py` | Thread-safe encrypted rolling sensor window + ambient baselines + snapshot. | `RollingBuffer.__init__(buffer_size_sec,encryption_key,*,storage_path="buffer.enc",ambient_window_sec=30,ambient_features=None)`, `append(data_chunk,modality_score)`, `get_recent(seconds)->dict`, `save_to_storage()`, `load_from_storage()`, `get_ambient_stats()->dict`; `BufferSnapshot.plaintext_chunks(chunk_sec=5)`, `zeroize()` | `tests/test_rolling_buffer.py:7`, `tests/test_integration_e2e.py:45`, root `test_fusion_ambient.py:4` | `test_rolling_buffer` (15), `test_integration_e2e` | Stand-in crypto `:9-14`; `storage_path` is a kw-only contract extension (`:198-200`); `pickle.loads` after HMAC verify (`:360`) |
| `modules/fusion.py` | Canonical weighted/context/temporal fusion, Stage-2 gate, thermal guard, budget monitor. | `resolve_context(context,item,config)`, `ThermalGuard.evaluate(modalities,context)`, `Stage2Gate.evaluate(tau_pre=None,lux=None,proximity=None)`, `TemporalGate.submit(score,timestamp,modalities=0,valid=True)`, `BudgetMonitor.observe(latency_ms)`, `FusionStrategy.decide(modality_scores,config,context=None,skip_ambient_boost=False)`, `FusionSession.decide(scores,timestamp_ms,context=None,stage1_latency_ms=None)`, each `.replay()` | `tests/test_fusion.py:8`, `tests/test_fusion_temporal.py:5`, `tests/test_fusion_ambient_boost.py:5`, `tests/test_integration_e2e.py:42`, root `debug_temporal.py:4`, root `test_fusion_ambient.py:5` | `test_fusion` (21), `test_fusion_temporal` (8, 2 fail), `test_fusion_ambient_boost` (7), `test_integration_e2e` | `FusionSession.decide` calls `budget.observe` twice per call (`:756-757` and `:773-774`), double-counting `dropped_windows`; `pipeline.py:6` claims `fusion_enhanced` is canonical while `fusion_enhanced.py:3-7` says `fusion` is canonical; assumptions `:588-595` |
| `modules/fusion_enhanced.py` | Experimental adaptive/dominant/gated fusion modes; not wired in. | `ConfidenceAdaptiveFusion.decide`, `DominantModalityFusion.decide`, `ConfidenceGatedFusion.decide`, `FusionStrategy.__init__(mode="simple",config=None)`, `FusionStrategy.decide(modality_scores,config=None)` | NONE (grep for `modules.fusion_enhanced` outside `modules/` finds nothing) | NONE | Constructor signature `FusionStrategy(mode,config)` differs from `fusion.FusionStrategy(config)` (`:552-556`); module self-labels experimental `:3-7` |
| `modules/pipeline.py` | Wire detectors + fusion + buffer + alert sender with safety gates. | `EmergencyPipeline.__init__(audio_detector,motion_detector,vision_detector,fusion,buffer,alert_sender,consent_manager,config)`, `process(audio_chunk=None,imu_sample=None,frame=None)->ModalityScore`, `safety_audit()->dict`, `start_capture(sensor)->bool`, `stop_capture(sensor)` | `tests/test_pipeline.py:12`, `tests/test_integration_e2e.py:44` | `test_pipeline` (8), `test_integration_e2e` | `safety_audit` reads a `safety:` section (`:151-158`) absent from `config/default.yaml`; docstring `:6` says canonical fusion is `fusion_enhanced.FusionStrategy`, contradicted by tests/impl using `modules.fusion.FusionStrategy`; assumptions `:124-125,:138-141` |
| `modules/ui_notifiers.py` | Alternative countdown notifier styles for the alert hook. | `TickNotifier.notify(remaining)`, `PulseNotifier.notify`, `FadeNotifier.notify`, `ProgressiveNotifier.notify`, `_default_notifier(remaining)`, `_silent_mode_notifier(remaining,threshold=10)`, `_fade_in_out_notifier`, `_build_countdown_style(style="tick")` | NONE (grep finds no reference outside `modules/`) | NONE | `_build_countdown_style` and all classes are unused; `_default_notifier` (`:68-70`) duplicates `alert_sender.AlertSender._default_notifier` (`:64-67`) |
| `modules/user_consent.py` | Per-sensor consent state, recording indicator, fail-closed checks. | `ConsentRequiredError`, `UserConsentManager.request_consent(sensor)->bool`, `revoke_consent(sensor)`, `has_consent(sensor)->bool`, `start_recording(sensor)->bool`, `stop_recording(sensor)`, `recording_indicator_visible` property, `require_consent(sensor)` | `tests/test_alert_sender.py:12`, `tests/test_integration_e2e.py:46` | `test_alert_sender` (16), `test_integration_e2e` | none |
| `modules/evidence_forensics.py` | Hash-chain, ECDSA P-256 signed manifest, artifact framing reference. | `initial_hash`, `chain_chunk`, `compute_chain`, `verify_chain`, `signing_capability`, `require_signing_capability`, `generate_signing_keypair`, `load_public_key`, `load_private_key`, `private_key_to_bytes`, `EvidenceManifest` dataclass, `parse_manifest_envelope`, `sign_manifest`, `SeenManifestStore`, `verify_manifest`, `ManifestVerifier`, `encode_event_artifact`, `decode_event_artifact`, `monotonic_timestamp_ns` | NONE (grep finds no reference outside `modules/`) | NONE | No test references at all; pure-Python ECDSA fallback flagged available `:197`; algorithms `:35-38` |

`grep -rnE "TODO|FIXME|XXX|HACK|NotImplemented|not implemented" modules/*.py` returns no matches.

## 2. `tests/` inventory

Counts are collected test counts from `python3 -m pytest tests/ --collect-only -q`; status is from the
single full baseline run in §5 (so "PASS" = passing in that run).

| path | test count | modules under test | behaviour pinned | status |
|---|---|---|---|---|
| `tests/test_alert_sender.py` | 16 | `alert_sender`, `user_consent` | 15->1 countdown, cancel semantics, consent fail-closed, HMAC payload, no raw media | PASS |
| `tests/test_audio_detector.py` | 32 | `audio_detector`, `config.load_config` | silence/tonal/DC normal, broadband burst emergency, NaN->INDETERMINATE, range/determinism, repo config | PASS |
| `tests/test_config.py` | 0 (no `def test_`) | `config/default.yaml` (read directly) | Print-only structural report; not a pytest test module | not collected |
| `tests/test_evidence_store.py` | 21 | `evidence_store` | save/load roundtrip, plaintext absent, tamper/wrong-key, session-id path safety | PASS |
| `tests/test_freeze_verifier.py` | 10 | `scripts/python/freeze_verifier.py`, `check_local_models.py` | dataset overlap/class-map drift/unmapped labels, asset hashes, signature fail-closed, CLI exit | PASS |
| `tests/test_fusion_ambient_boost.py` | 7 | `fusion` | z-score boost/cap/zero-std skip, budget-overrun skips boost only | PASS |
| `tests/test_fusion.py` | 21 | `fusion`, `config.load_config` | empty/single/two-modality rules, confidence down-weight, unknown/duplicate modality, low-light/occlusion, thermal, budget, Stage-2 replay | PASS |
| `tests/test_fusion_temporal.py` | 8 | `fusion` | temporal coherence, 1.5s confirmation, gap/subthreshold reset, single-modality floor, EMA validation, budget overrun | 6 PASS / 2 FAIL |
| `tests/test_integration_e2e.py` | 4 | real `audio/motion/vision` detectors, `fusion`, `rolling_buffer`, `user_consent`, `alert_sender`, `pipeline`, `evidence_store` | end-to-end EMERGENCY + store roundtrip, cancel, consent fail-closed, safety audit | PASS |
| `tests/test_motion_detector.py` | 27 | `motion_detector` | freefall/impact/thermal, malformed input, window expiry, instance isolation, determinism | PASS |
| `tests/test_pipeline.py` | 8 | `pipeline` | detector wiring, alert-once, only-provided-input, safety audit, capture consent | PASS |
| `tests/test_robustness_scenarios.py` | 6 | `scripts/python/robustness_scenarios.py` | synthetic manifest metrics, calibration/provenance rejection, CLI codes/aliases | PASS |
| `tests/test_rolling_buffer.py` | 15 | `rolling_buffer` | bucket routing, expiry boundaries, encryption marker hidden, tamper/truncate/wrong-key | PASS |
| `tests/test_vision_detector.py` | 12 | `vision_detector` | fire/black/gray heuristic, invalid frame, determinism, config threshold/confidence | PASS |

Root-level ad-hoc scripts (not collected by `pytest tests/`):

| path | purpose | imports / calls |
|---|---|---|
| `debug_temporal.py` | Prints `FusionSession` temporal trace for 3 high + subthreshold samples. | `modules.fusion.FusionSession, ModalityScore, EMERGENCY, NORMAL`; `modules.modality_types.FUSION` (`:4-5`) |
| `test_fusion_ambient.py` | Print-oriented demo of ambient z-score boost; imports pytest-named but contains no `test_` funcs. | `modules.rolling_buffer.RollingBuffer`, `fusion.FusionStrategy`, `vision/audio/motion` detectors, `modules.types` (`:4-9`) |

## 3. Config / data coupling (`config/default.yaml`)

| module | keys consumed | evidence |
|---|---|---|
| `modules/audio_detector.py` | `detectors.audio.threshold`, `detectors.audio.sample_rate_hz`, `detectors.audio.window_sec`, `emergency_thresholds.audio_noise` | reads at `:92,:93,:96,:97-100`; config defines at `default.yaml:42,43,44,22` (also an unused `detectors.audio.audio_noise` at `:45`) |
| `modules/motion_detector.py` | `detectors.motion.sequence_length`, `.freefall_g`, `.freefall_min_samples`, `.impact_g`, `.window_sec`, `.threshold`; `emergency_thresholds.temperature_low/high` | `:72-73,:145,:146-147,:148,:149,:150-151,:152-153,:198-199`; config `:46-53,:19-20` |
| `modules/vision_detector.py` | `detectors.vision.threshold`, `.min_confidence`, `.emergency_classes`, `.min_person_area_ratio` | `:106-108,:173-174`; config `:54-64` |
| `modules/fusion.py` | `fusion.weights`, `.threshold`, `.min_confidence`, `.require_two_modalities`, `.temporal_window`, `.temporal_precedence`; `ambient_features` / `ambient_baselines.per_modality`; `z_score_boost`, `z_score_cap`; `context.lux_min`; `stage2.tau_pre_min/lux_min/proximity_required/proximity_max_distance`; `temporal.ema_alpha/confirmation_ms/max_gap_ms`; `thermal.temperature_high/low/motion_weight_factor`; `emergency_thresholds.temperature_high/low`; `budget.stage1_budget_ms` | `:97-113,:134-135,:237,:284-292,:321-330,:395-403,:490,:551-566`; config `:69-103,:117-136,:18-20` |
| `modules/pipeline.py` | `safety.require_mic_consent/require_camera_consent/recording_indicator/raw_media_on_device/share_evidence_default`; `alert.countdown_sec`; `ambient_baselines.enabled`; `user_id` | `:151-158,:161,:249-250,:86-88`; `default.yaml` has no `safety:` or `user_id:` key (verified by grep), so all safety defaults apply; `alert.countdown_sec` at `:151` |
| `modules/rolling_buffer.py` | constructor-supplied `buffer_size_sec`; defaults mirror `ambient_baselines.window_sec` (30) and `per_modality.*.features` | `:192-238`; callers pass `cfg["buffer"]["size_sec"]` (`test_integration_e2e.py:62`); config `:111-136` |
| `modules/alert_sender.py` | no config read; `countdown_sec` injected | `:39-56`; e2e passes `cfg["alert"]["countdown_sec"]` (`test_integration_e2e.py:55-56`); config `:150-151` |
| `config/__init__.py` | loads `config/default.yaml` | `load_config(config_path="default.yaml")` `:5-25` |
| `modality_types.py`, `types.py`, `user_consent.py`, `evidence_store.py`, `evidence_forensics.py`, `ui_notifiers.py`, `__init__.py` | no `default.yaml` reads | grep-verified: no `.get("...")` against that file; `evidence_store`/`rolling_buffer` get keys by constructor only |

## 4. Duplicate / overlapping implementations

- `modules/fusion.py` vs `modules/fusion_enhanced.py`: both define `FusionStrategy` and `DEFAULT_WEIGHTS = {"AUDIO":0.35,"MOTION":0.40,"VISION":0.25}` (`fusion.py:25`, `fusion_enhanced.py:37-41`). `fusion.FusionStrategy.__init__(config)` implements weights/context/thermal/temporal/Stage-2/budget (`fusion.py:528-734`); `fusion_enhanced.FusionStrategy.__init__(mode="simple",config=None)` dispatches adaptive/dominant/gated/simple (`fusion_enhanced.py:541-668`). Only `fusion` is imported by tests/e2e; `fusion_enhanced` has zero external imports. `pipeline.py:6` calls enhanced canonical, while `fusion_enhanced.py:3-7` calls `fusion` canonical — the two docstrings contradict.
- `modules/types.py` vs `modules/modality_types.py`: not a duplicate implementation. `types.py` is 8 lines and does `from modules.modality_types import *` (`types.py:8`); all class/constant definitions exist only in `modality_types.py:11-124`.
- `modules/alert_sender.py` vs `modules/ui_notifiers.py`: `AlertSender._default_notifier` (`alert_sender.py:64-67`) prints the same string as `ui_notifiers._default_notifier` (`ui_notifiers.py:68-70`) and `TickNotifier.notify` (`ui_notifiers.py:23-25`). `ui_notifiers` supplies 4 styles (`Tick/Pulse/Fade/Progressive`) plus helpers, but nothing imports it; `AlertSender` only accepts a notifier callable (`alert_sender.py:48,56`).
- Detector fallbacks: all three detectors ship a "heuristic vs model" dual path (`audio_detector.py:134-145`, `vision_detector.py:121-124`, `motion_detector.py:182-186`); only heuristic paths are exercised because model files are absent.

## 5. Exact baseline

Command: `python3 -m pytest tests/ -q`

Exact final summary line:

```
2 failed, 185 passed, 1 warning in 0.52s
```

Failing test ids:

1. `tests/test_fusion_temporal.py::test_timestamp_gap_and_subthreshold_sample_reset_streak`
   - Fails at `tests/test_fusion_temporal.py:180` `assert final["alert"] is True` -> `assert False is True`.
   - Observed: final sample at 3600 ms is 600 ms after the prior 3000 ms sample, while
     `TemporalGate.max_gap_ms` is 500 (`config` value used by the test at `test_fusion_temporal.py:128`,
     enforced at `modules/fusion.py:450-451`), so the streak resets and `streak_ms == 0`.
   - Also note `tests/test_fusion_temporal.py:179` builds `[2.0, 2.5, 3.0, 3.6] * 1000` (4000 samples, not 4).
2. `tests/test_fusion_temporal.py::test_budget_overrun_does_not_drop_temporal_alerts`
   - Fails at `tests/test_fusion_temporal.py:216` `assert results[-1]["budget"]["dropped_windows"] == 5` -> `assert 10 == 5`.
   - Cause in code: `FusionSession.decide` calls `self.budget.observe(stage1_latency_ms)` twice per call
     (`modules/fusion.py:756-757` and again `:773-774`); 5 tested calls produce 10 overruns.

Warning present: `dash/testing/plugin.py:104` `PytestRemovedIn10Warning` (third-party plugin, unrelated).

## 6. `scripts/python/` module usage (one row per script)

None of these scripts import `modules.*` or `config` (`grep -rn "from modules\|import modules" scripts/` -> no matches).

| path | purpose | calls into `modules/` |
|---|---|---|
| `scripts/python/augment.py` | Seeded operator-supplied `.npy` augmentations (`add_noise`, `time_mask`, `imu_jitter`, `main`). | NONE |
| `scripts/python/benchmark.py` | Descriptive stats over operator-supplied latency JSON/CSV (`summarize`, `main`). | NONE |
| `scripts/python/check_local_models.py` | Offline TFLite asset presence check (`main`, `EXPECTED_ASSETS`). | NONE |
| `scripts/python/convert_tflite.py` | Convert operator SavedModels to TFLite (`convert_*`, `main`). | NONE |
| `scripts/python/dataset_manifest.py` | Validate dataset provenance/license metadata (`validate`, `main`). | NONE |
| `scripts/python/evaluate.py` | Offline evaluation of operator prediction CSVs (`load_predictions`, `main`). | NONE |
| `scripts/python/features.py` | Log-mel / IMU window feature extraction (`log_mel_spectrogram`, `imu_window`, `main`). | NONE |
| `scripts/python/freeze_verifier.py` | Freeze/verify dataset+model manifests, hashes, signatures, dtypes (`validate_dataset_freeze`, `verify_model_manifest`, `build_freeze_report`, `main`). | NONE |
| `scripts/python/hardware_readiness.py` | Summarise operator hardware-readiness JSON (`summarize`, `main`). | NONE |
| `scripts/python/local_council_demo.py` | Deterministic synthetic council/latency JSON demo (`build_demo`, `main`). | NONE |
| `scripts/python/model_manifest.py` | Validate operator TFLite asset manifest metadata (`validate`, `main`). | NONE |
| `scripts/python/robustness_scenarios.py` | Reconcile four operator-supplied robustness scenarios (`run_analysis`, `normalise_scenario`, `main`); tested by `tests/test_robustness_scenarios.py`. | NONE |
| `scripts/python/statistics.py` | Dependency-free statistics helpers (Wilson CI, bootstrap, McNemar, etc.). | NONE |
| `scripts/python/train_all.py` | Training entry points; fail loudly without dataset/TF (`train_*`, `main`). | NONE |
| `scripts/python/validate_repo.py` | Offline repo layout/docs/link/metric-claim checks (`check_structure`, `check_links`, `main`). | NONE |

## 7. Check command results

- `test -s docs/analysis/python-inventory.md` -> success (non-empty).
- `grep -c '^| ' docs/analysis/python-inventory.md` -> `60` (all table lines: headers, separator rows, and data rows across the modules, tests, config-coupling, scripts, and summary tables).
- `git status --porcelain` -> `?? docs/analysis/` for this deliverable. Other entries present in the shared worktree (`M modules/fusion.py`, `?? docs/CONTRACT_DELTAS.md`, `?? docs/IMPLEMENTATION_MASTER_PLAN.md`, `?? docs/PROGRESS.md`) were not touched by this task.

---

## Section C — support surface (docs, config, swarm, scripts, root, non-Kotlin data)

Source: `docs/analysis/support-inventory.md` (93 table rows). Summary of verified findings:

| Area | Finding |
| --- | --- |
| `docs/` | 23 files; many describe behaviour the code does not have (see contradiction register below). Tier docs cite arXiv IDs that cannot be verified offline. |
| `config/default.yaml` | Authoritative-looking but contains unrelated-project leftovers; consumed keys are listed in the support inventory's key/grep table. |
| `swarm/` | Role-play artifacts (`barrier.py`, `done`, `issues`, `requests`, `results`, `reviews`, `STATE.md`, `verify_subagents.js`, `votes`). Nothing in `modules/`, `tests/`, `scripts/` imports it; it is process residue, not runtime code. |
| Root hygiene | Duplicate fusion reports (root `fusion_strategy_report.md`, `docs/FUSION_STRATEGY_REPORT.md`, `modules/fusion_report.md`); stray root `test_fusion_ambient.py`, `debug_temporal.py`; `.gradle/` build cache, `.history/`, `session/chat.txt` tracked. |
| Wrapper | `gradlew`/`gradlew.bat` present but `gradle/wrapper/gradle-wrapper.jar` absent; wrapper properties request Gradle 8.7. |
| Commits | Not a single commit: 5+ commits present (`git log --oneline`), so the "single git commit" part of D10 is refuted; the rest holds. |
| README | Test count 159 stale vs observed 187 (lines 47, 137). No "eight senior specialists" phrase found. |

### Docs-vs-code contradiction register (support inventory)

1. `docs/ARCHITECTURE.md:74` claims 33 fusion values/tick and no gyro; code uses 27 and pairs gyro.
2. Fusion threshold 0.55 in `config/default.yaml:75` vs 0.65 in `modules/fusion.py:26`.
3. README/YAML weights AUDIO .40 / MOTION .35 / VISION .25 vs `modules/fusion.py` .35/.40/.25.
4. ARCHITECTURE describes the app as a stub; `MainActivity.kt` is a full Compose app.
5. Documented 15 s countdown vs `CHECK_IN_SECONDS = 20` in the app.
6. Manifest comment claims no network I/O; `FcmTopicRegistrar` can register when cloud opt-in is enabled.
7. ARCHITECTURE claims a 60 s encrypted evidence buffer; `RollingEvidenceBuffer.kt:35` never persists.
8. `core/EventModels.kt:90` says vision implements `ModalityClassifier`; `VisionClassifier.classify(frame, fps)` has a different signature.
9. Docs describe `SensingService` as running; it is abstract, has no concrete subclass, and is declared in no manifest.
10. `docs/ROADMAP.md` cites unverified arXiv IDs 2609.x–2611.x.

---

## Section D — defect ledger D1–D12 (confirm / refute with evidence)

| # | Verdict | Evidence |
| --- | --- | --- |
| D1 | **CONFIRMED** | `ml-audio/src/main/kotlin/com/humanblackbox/mlaudio/AudioClassifier.kt:55-77`: frames reduced to one energy value, mel bins filled by `band * (1f - bin / MEL_BINS)`, commented "Placeholder filterbank"; frames past 20 zero-padded; no test. |
| D2 | **CONFIRMED** | `ml-fusion/.../FusionEngine.kt:78-84`: high branch resets `consecutiveLow`, low branch resets `consecutiveHigh`, middle band resets neither, so high/mid/high reaches 3 highs and confirms. |
| D3 | **CONFIRMED** | `ContextEngine`/`ContextFlag` used only by `ml-fusion` tests; no production caller; `AdaptiveThresholdStore` likewise unused; `config/default.yaml` `context_tags` block has no consumer. Context only down-weights, never raises risk. |
| D4 | **CONFIRMED** | `config/default.yaml:4-8` `assumed_model_size: "8B"`, `assumed_edge_compute: "NVIDIA Jetson Nano"`, `assumed_latency_ms`, `assumed_power_watts`; `:11-15` `sensor_types` includes thermistor/barometer; `:18-22` `emergency_thresholds` temperature_high/low, audio_noise. |
| D5 | **CONFIRMED (docs wrong, code right)** | `docs/ARCHITECTURE.md:74` says 33 per tick and no gyro; `FusionEngine.kt:59-63` `FEATURES = 3*(CLASS_COUNT+1)+3 = 27` with `require(cursor == base + FEATURES)`; `SensorPipeline.kt:107-140` pairs `TYPE_GYROSCOPE` with accelerometer. |
| D6 | **CONFIRMED** | README and `config/default.yaml:75-76` weights .40/.35/.25 threshold .55; `modules/fusion.py:26` threshold 0.65 and .35/.40/.25 weights; `docs/ROADMAP.md` says 0.65. |
| D7 | **CONFIRMED (ambiguous)** | Kotlin `:app` pipeline and Python `modules/pipeline.py` both claim the runtime role; no document assigns ownership. Resolution in `CONTRACT_DELTAS.md`: Kotlin app, Python training/simulation/evaluation + golden vectors. |
| D8 | **CONFIRMED** | `ml-vision/.../VisionClassifier.kt`: heuristic red-dominance→fire, edge density→person; YOLO path maps person/car/knife/hydrant/motorcycle all to emergency classes, so a normal person raises the emergency score. |
| D9 | **CONFIRMED** | `app/src/main/kotlin/com/humanblackbox/app/Screens.kt` `StatusSection` hard-codes every model UNAVAILABLE; manual SOS is the only action; History lists SOS only. |
| D10 | **PARTLY CONFIRMED** | Confirmed: `swarm/` artifacts, duplicate fusion reports, stray root `test_fusion_ambient.py`/`debug_temporal.py`, tracked `.gradle/` and `.history/`, no wrapper jar. Refuted: "single git commit" (5+ commits); "eight senior specialists" not present in README. |
| D11 | **CONFIRMED (unverified citations)** | Tier docs cite 2609.x–2611.x arXiv IDs (full list in `docs/REFERENCES.md`, all marked UNVERIFIED — no network check performed). |
| D12 | **CONFIRMED** | Permissions RECORD_AUDIO/CAMERA/location/POST_NOTIFICATIONS/INTERNET declared, but **no service, receiver or provider** is declared in any manifest; `SensingService` is abstract with no concrete subclass; no `foregroundServiceType`, no FOREGROUND_SERVICE* permissions; capture is lifecycle-bound to a visible activity. |

### Additional defect found during inventory (not in D1–D12)

- **D13 (new)** `data/src/main/kotlin/com/humanblackbox/data/KeyRotationManager.kt:146` casts `KeyStore.getKey(...)` to `KeyInfo`, which is always null, so the detected security level is always UNKNOWN; under a strict StrongBox policy this fails closed and blocks `SecureEvidenceStore.save`.
