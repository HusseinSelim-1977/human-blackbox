# Kotlin / Android / Gradle Source Inventory (Phase 0.2)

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
