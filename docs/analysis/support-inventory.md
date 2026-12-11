# Support-surface inventory (Phase 0.2, Worker C)

Scope: tracked non-code support files (`docs/`, `config/`, `swarm/`, `tools/`, `gradle/`, root support files, `data/` non-Kotlin assets, `scripts/` non-Python, `app/src/main/assets/**`). Read-only inspection except this report. No `modules/`, `tests/`, or Kotlin source inventoried (other workers). Evidence gathered from `git ls-files`, file reads, `file`/`ls -l`, and `grep -n`.

## 1. Docs (`docs/*.md`, excluding this report)

| Path | Stated purpose | Sections current vs stale | Claims contradicted by code (code file:line) |
|---|---|---|---|
| `docs/ARCHITECTURE.md` | v2 module/deployment view + runnable Python baseline flow/safety/timing/failure modes. | Current as a status/design snapshot (explicitly says v2 unbuilt, Python baseline runnable). Stale/risky: repeats "33 values per tick / 8×27 overrun" and other skeleton-gap claims without noting code now asserts 27-feature layout. | Contradicts FusionEngine code layout: doc says "fusion declares `[1,8,27]` but writes 33 values per tick" (`docs/ARCHITECTURE.md:67-69`, `docs/MODEL_CARDS.md:128-130`, `docs/PHASED_PLAN.md:31-33`) but code defines `FEATURES = 3 * (CLASS_COUNT + 1) + 3` (27) and enforces `require(cursor == base + FEATURES)` (`ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,55-68,140-142`). Doc also claims "capture currently supplies no gyro" (`docs/ARCHITECTURE.md:67-68`) while sensor pipeline pairs gyro when available and carries `gyroAvailable` (`sensors/src/main/kotlin/com/humanblackbox/sensors/SensorPipeline.kt:25-33,123-156,167-179`); motion still treats gyro as zero-sentinel when unavailable (`docs/MODEL_CARDS.md:95-97` aligns with sentinel behavior). |
| `docs/ASSUMPTIONS.md` | Records config/model/sensor/operational/safety assumptions and known limitations. | Mostly current for Python baseline; stale as system-level assumption set for v2 (Jetson/8B/5W/50ms not evidenced by v2). | States fusion threshold is hard-coded `0.65` (`docs/ASSUMPTIONS.md:68-70`) but active config sets `fusion.threshold: 0.55` (`config/default.yaml:75`); Python fusion default is `0.65` (`modules/fusion.py:26`) while decision uses configured threshold (`modules/fusion.py:558,673,710`). "AES-256-GCM... provider injected" assumption (`docs/ASSUMPTIONS.md:49-52`) conflicts with same file's known limitation that buffer is XOR+HMAC stand-in (`docs/ASSUMPTIONS.md:62-67`) and config comment "ASSUMPTION..." (`config/default.yaml:114`). |
| `docs/CONTRACTS.md` | Shared Python data types/interfaces contract for detectors/buffer. | Partially stale: header/shape reflect older pipeline contract; still useful for Python baseline. | Contract omits fields present in actual `ModalityScore` used by fusion code (`context_tags`, `ambient_mean/std` referenced in `modules/fusion.py:186-210` and `modules/modality_types.py:79-116`) and omits fusion/context/budget behavior described elsewhere. RollingBuffer interface shows `encryption_key: str` (`docs/CONTRACTS.md:169-179`) but implementation uses XOR/HMAC stand-in (see `docs/ASSUMPTIONS.md:62-67`; code outside scope). |
| `docs/DEPLOYMENT_GUIDE.md` | Configuration/deployment/privacy boundary template; explicitly no Firebase DB instructions. | Current as "blocked/template" doc. | No direct code contradiction found; correctly states no `google-services.json`/cloud config present and app conditional Firebase apply (`docs/DEPLOYMENT_GUIDE.md:20-23,45-52`) consistent with repo absence (`LICENSE`/`.github` absent; no google-services file found by scan). |
| `docs/EVALUATION_PLAN.md` | Evaluation protocol/metrics/gates; no results claimed. | Current as protocol. | No direct code contradiction found. States baseline Python suite "159 tests reported" (`docs/EVALUATION_PLAN.md:29-31`) which matches README/STATE claim but not barrier artifact (`swarm/results/barrier.md` records 150 passed, 2026-11-24). |
| `docs/FRONTEND_RUNTIME.md` | Local runtime/Compose data flow, heuristic fallback, z-score/timing definitions, caveats. | Current for localruntime heuristic path. | Claims no TFLite asset present (`docs/FRONTEND_RUNTIME.md:3-9`) consistent with `app/src/main/assets/**` absent and `models/` not present. Notes Java 27 blocks build (`docs/FRONTEND_RUNTIME.md:5-8`) consistent with `tools/check_v2_build.sh` preflight logic and repo Java 27 evidence in docs/README. |
| `docs/FUSION_STRATEGY_REPORT.md` | Fusion tuning rationale/status for shipped Python fusion. | Mixed: marked "applied" and "159 passed" but also contains stale/ambiguous claims. | States config threshold 0.55 in "Recommendations/Decision" but earlier text still frames old baseline as 0.65 in context (`docs/FUSION_STRATEGY_REPORT.md:67-75,83-101`) while actual config is 0.55 (`config/default.yaml:75`) and fusion default constant remains 0.65 (`modules/fusion.py:26`). Says "tests/ has no dedicated ambient Z-score test" in Next Steps? no, README/STATE say that; report says ambient boost no-op unless runtime stats supplied (`docs/FUSION_STRATEGY_REPORT.md:100-105`) consistent with code path (`modules/fusion.py:201-210`, `603-620` read earlier). |
| `docs/IMPLEMENTATION_PLAN.md` | File tree, module order, interfaces, state machine, commands, rollout guidance. | Stale in places (file tree and claims lag repo). | File tree omits existing tracked files: `config/evaluation_label_map.json` (`config/evaluation_label_map.json`), `config/__init__.py` (`config/__init__.py`), `scripts/model_manifest.template.json` (`scripts/model_manifest.template.json`), `swarm/reviews/coordinator-judge.md`, `swarm/verify_subagents.js`, `swarm/votes/*`, root `test_fusion_ambient.py` (`test_fusion_ambient.py`), and tracked `debug_temporal.py` (`debug_temporal.py`). States "FusionEngine.decide currently writes 33..." is listed as blocker (`docs/IMPLEMENTATION_PLAN.md:255-257`) but code computes/writes 27 and asserts layout (`ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,55-68,140-142`). |
| `docs/MODEL_CARDS.md` | Model/contract cards for audio/motion/vision/fusion/personalization; metrics TBD. | Current as design contract, but contains a stale code-contradiction claim. | "Contract anomaly (blocking)" claims 33 values written per tick into 8x27 (`docs/MODEL_CARDS.md:128-131`) contradicts FusionEngine code (`ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:55-68,140-142`). States motion runtime window 32 timesteps/100Hz/320ms but gyro unavailable in Android IMU source (`docs/MODEL_CARDS.md:83-97`); sensor code shows gyro is paired opportunistically with sentinel when absent (`sensors/src/main/kotlin/com/humanblackbox/sensors/SensorPipeline.kt:25-33,123-156`). |
| `docs/MODALITY_CALIBRATION.md` | Per-modality tuning report; claims tuned values applied. | Mostly current for config values; date-stamped narrative. | Reports tuned values match config (`docs/MODALITY_CALIBRATION.md:115-168` vs `config/default.yaml:42-77`). Claims "159-test suite is green" (`docs/MODALITY_CALIBRATION.md:5-6,176-179`) conflicts with barrier artifact showing 150 passed (`swarm/results/barrier.md`) and with no v2 test evidence; matches README/STATE claim only. |
| `docs/OPERATOR_PROVISIONING.md` | Operator runbook for SDK/Gradle/JDK/assets/build/benchmarks. | Current as blocked runbook. | No direct code contradiction; consistent with `tools/detect-android-sdk.sh` and `tools/check_v2_build.sh` presence/behavior. Notes Java 27 blocks build (`docs/OPERATOR_PROVISIONING.md:3-10`) aligned with README/ARCHITECTURE/FRONTEND_RUNTIME. |
| `docs/PHASED_PLAN.md` | 7-phase plan with gates/blockers. | Current as plan; repeats stale fusion-contract blocker. | Fusion shape mismatch described as 33-vs-27 blocker (`docs/PHASED_PLAN.md:31-35`) contradicts current FusionEngine code layout/assertion (`ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,55-68,140-142`). |
| `docs/ROADMAP.md` | Post-thesis tier roadmap/index. | Current as future-design index (explicitly not implemented). | No direct code contradiction; correctly states Tier 1/2/3/4 not implemented. Notes crypto stand-in and fixed threshold as baseline gaps (`docs/ROADMAP.md:35-45,90-115`) which matches code/config split (fusion default 0.65 in code, config 0.55). |
| `docs/ROUNDTABLE.md` | Roundtable protocol and final four-lens review. | Stale as process snapshot (references 159 tests/2026-11-25) but internally consistent as historical review. | Claims "159 tests passing" / "8/8 SHIP" (`docs/ROUNDTABLE.md:63-70,121-170`) conflicts with barrier artifact (`swarm/results/barrier.md`: 150 passed, 2026-11-24). Also says "fusion_enhanced.py duplicates..." which is consistent with repo presence (`fusion_strategy_report.md`, `docs/FUSION_STRATEGY_REPORT.md`) but not verified here by code read. |
| `docs/TIER1-CONFORMAL-FUSION.md` | Future design for conformal/cost-sensitive fusion. | Current as design proposal (explicitly not implemented). | No code contradiction; references `FusionStrategy`/config shape that partially exists (`modules/fusion.py`, `config/default.yaml`) but proposal itself not implemented. |
| `docs/TIER2-TEMPORAL-EVENT-FUSION.md` | Future design for temporal/event fusion. | Current as design proposal. | No code contradiction; proposes modules not present (`modules/temporal.py`, training/). |
| `docs/TIER3-PERSONALIZATION.md` | Future design for on-device personalization. | Current as design proposal. | No code contradiction; proposes modules not present (`modules/adaptation.py`, `modules/replay.py`). |
| `docs/TIER4-DEPLOYMENT-PRIVACY.md` | Future design for AEAD/key store/thermal-mmWave/budgets. | Current as design proposal. | No code contradiction; states stand-in crypto in rolling buffer (matches assumptions/config comments). |
| `docs/FUSION_STRATEGY_REPORT.md` (duplicate name also at root) | See root hygiene; same-topic report. | Stale duplicate risk. | Root `fusion_strategy_report.md` and `docs/FUSION_STRATEGY_REPORT.md` are different files (sizes differ; root 6737 bytes, docs 7139 bytes) with overlapping content. |

## 2. Config keys (`config/default.yaml`)

Consumption check method: `grep -rn` over `*.py,*.kt,*.kts,*.md,*.yaml,*.json,*.sh` (excluding this report). "Consumed by" lists code/config references; docs mentions are noted separately where relevant.

| Key path | Value | Consumed by (grep-verified file:line) or UNUSED |
|---|---|---|
| `model_version` | `"1.0.0"` | No code/test consumer found by grep; only appears in config (`config/default.yaml:4`) and backup (`backup/config/default.yaml:4`). **UNUSED (code/test).** |
| `assumed_model_size` | `"8B"` | Only in config/backup (`config/default.yaml:5`, `backup/config/default.yaml:5`). No code/test consumer. **UNUSED.** |
| `assumed_edge_compute` | `"NVIDIA Jetson Nano"` | Only in config/backup (`config/default.yaml:6`, `backup/config/default.yaml:6`). No code/test consumer. **UNUSED.** |
| `assumed_latency_ms` | `"50ms"` | Only in config/backup (`config/default.yaml:7`, `backup/config/default.yaml:7`). No code/test consumer. **UNUSED.** |
| `assumed_power_watts` | `"5W"` | Only in config/backup (`config/default.yaml:8`, `backup/config/default.yaml:8`). No code/test consumer. **UNUSED.** |
| `sensor_types` | map (temperature/pressure/motion/audio) | No runtime code consumer found. Referenced by tests (`tests/test_config.py:14,53,55-84`) and config (`config/default.yaml:11`). **TEST-ONLY/UNUSED at runtime.** |
| `emergency_thresholds.temperature_high` | `40.0` | Consumed by motion detector (`modules/motion_detector.py:153`) and fusion thermal guard (`modules/fusion.py:284-301`); also in tests (`tests/test_motion_detector.py:23,245`) and config (`config/default.yaml:19`). |
| `emergency_thresholds.temperature_low` | `10.0` | Consumed by motion detector (`modules/motion_detector.py:152`) and fusion (`modules/fusion.py:290`); config (`config/default.yaml:20`). |
| `emergency_thresholds.motion_activity` | `0.8` | No code consumer found by grep; appears in config (`config/default.yaml:21`) and docs mention emergency thresholds generally. **UNUSED (code/test).** |
| `emergency_thresholds.audio_noise` | `80.0` | Consumed as fallback by audio detector (`modules/audio_detector.py:91-96` reads `emergency_thresholds.audio_noise` when detector-specific key absent); config (`config/default.yaml:22`); tests use detector-specific `audio_noise` (`tests/test_audio_detector.py:38`). |
| `detectors.audio.*` | model/classes/threshold/sample_rate/window/audio_noise | Consumed by audio detector (`modules/audio_detector.py` reads detector config; grep shows audio_noise/threshold usage) and tests (`tests/test_audio_detector.py:38`). Config (`config/default.yaml:26-45`). |
| `detectors.motion.*` | threshold/sequence_length/freefall/impact/window | Consumed by motion detector (`modules/motion_detector.py:152-167, 214-233 etc.`) and tests (`tests/test_motion_detector.py:20-33`). Config (`config/default.yaml:46-53`). |
| `detectors.vision.*` | threshold/classes/min_person_area/frame size | Consumed by vision detector code (not in scope to inventory, but present under modules); config (`config/default.yaml:54-67`). |
| `fusion.mode` | `"adaptive"` | Present in config (`config/default.yaml:71`) and docs; no Python fusion branch on mode found (`modules/fusion.py` has no `mode` use). **UNUSED in code (declarative/docs only).** |
| `fusion.weights` | AUDIO 0.40 / MOTION 0.35 / VISION 0.25 | Consumed by fusion (`modules/fusion.py:549-556`). Config (`config/default.yaml:72-75`). |
| `fusion.threshold` | `0.55` | Consumed by fusion (`modules/fusion.py:558,673,710`). Config (`config/default.yaml:75`). |
| `fusion.min_confidence` | `0.30` | Consumed by fusion (`modules/fusion.py:559-560`). |
| `fusion.require_two_modalities` | `true` | Consumed by fusion (`modules/fusion.py:561-562,674-676`). |
| `fusion.temporal_window` | `0.35` | Consumed by fusion (`modules/fusion.py:563-564,652-666`). |
| `fusion.temporal_precedence` | `0.18` | Consumed by fusion (`modules/fusion.py:565-567,658-663`). |
| `fusion.event_duration_window` | `0.35` | No code consumer found in fusion (`modules/fusion.py` no reference); config (`config/default.yaml:82`). **UNUSED in code (declared/declarative).** |
| `fusion.context.lux_min` | `5.0` | Consumed by fusion context parsing (`modules/fusion.py:240-245,260-266`). |
| `fusion.context.occlusion_key` | `"occluded"` | Consumed by fusion (`modules/fusion.py:241,247-257`). |
| `fusion.temporal.ema_alpha` | `1.0` | Consumed by fusion (`modules/fusion.py:371-384,410`). |
| `fusion.temporal.confirmation_ms` | `1500` | Consumed by fusion (`modules/fusion.py:376-384,414`). |
| `fusion.temporal.max_gap_ms` | `500` | Consumed by fusion (`modules/fusion.py:376-384,457`). |
| `fusion.stage2.*` | tau_pre_min/lux_min/proximity_required/proximity_max_distance | Consumed by fusion (`modules/fusion.py:340-361`). |
| `fusion.thermal.*` | temperature_high/low/motion_weight_factor | Consumed by fusion (`modules/fusion.py:280-316,596-602`). |
| `fusion.budget.stage1_budget_ms` | `null` | Consumed by fusion budget monitor path (`modules/fusion.py:398-407` reads `budget`; trace includes budget) and config (`config/default.yaml:104-107`). Value null means disabled/no claim. |
| `inference_timeout_ms` | `100` | No code consumer found by grep outside config/docs. **UNUSED (code/test).** |
| `batch_size` | `16` | No code consumer found by grep outside config/docs. **UNUSED (code/test).** |
| `buffer_size` | `1024` | No code consumer found by grep outside config/docs. **UNUSED (code/test).** |
| `buffer.size_sec` | `60` | Used by Python pipeline/buffer config consumers (pipeline/buffer modules outside scope) and docs; config (`config/default.yaml:112-115`). |
| `buffer.encryption` | `"AES-256-GCM"` | Declarative/config only; actual Python buffer is XOR+HMAC stand-in per docs (`docs/ASSUMPTIONS.md:62-67`). No enforcement code found by key grep. **Aspirational/unused as enforcement.** |
| `ambient_baselines.*` | enabled/window/update_frequency/per_modality features | `per_modality`/features consumed by fusion ambient boost (`modules/fusion.py:201-223,606-619`); other keys (`enabled/window_sec/update_frequency_sec`) not referenced in fusion code. Config (`config/default.yaml:119-136`). |
| `context_tags.enabled/sources/resolution_sec` | enabled + sources list + 30 | No runtime consumer found by grep; only type/docs mention `context_tags` field (`modules/modality_types.py:79-116`, `modules/fusion.py:186-194` reads tags from scores, not config). **UNUSED as config (runtime reads score/context fields, not this config block).** |
| `alert.countdown_sec` | `15` | Consumed by alert/pipeline paths (modules outside scope) and tests; config (`config/default.yaml:153`). |
| `alert.require_consent` | `true` | Configured (`config/default.yaml:154`); runtime consumption not verified in this scope. |
| `alert.max_retries` | `3` | Configured (`config/default.yaml:155`); runtime consumption not verified in this scope. |
| `alert.countdown_style` | `"tick"` | Configured (`config/default.yaml:156`); runtime consumption not verified in this scope. |
| `safety.*` | recording indicator/consent/raw_media/share defaults | Configured (`config/default.yaml:159-166`); runtime consumption not verified in this scope. |
| `logging.*` | level/file/rotation/rotation_count | Configured (`config/default.yaml:169-174`); runtime consumption not verified in this scope. |

Suspicious keys requested (explicit): `assumed_model_size`, `assumed_edge_compute`, `assumed_latency_ms`, `assumed_power_watts`, `sensor_types`, `emergency_thresholds.temperature_high`, `context_tags` — grep results above show only config/backup/docs/tests references; no runtime consumer for the first four and `context_tags` config block, `sensor_types` is test-only, `temperature_high` is consumed by `modules/motion_detector.py:153` and `modules/fusion.py:286-301`.

## 3. Swarm artifacts (`swarm/`)

| Path | What it is | Referenced by any code/test? (grep-verified) |
|---|---|---|
| `swarm/STATE.md` | Stage/status ledger (COMPLETE/SHIP, test counts, risks). | No code/test reference found; referenced by docs/humans. |
| `swarm/barrier.py` | Barrier checker; lists 8 done roles, runs `pytest tests/ -v` when complete, writes `swarm/results/barrier.md`. | Self-referential path strings (`swarm/barrier.py:4-10`); no other code/test import/reference found. |
| `swarm/verify_subagents.js` | Node script checking required module files exist and non-empty (8 modules). | No code/test reference found. |
| `swarm/requests/*.md` (9 files: alert-consent,audio-detector,buffer-crypto,evidence-store,fusion-engine,integration-safety,motion-detector,roundtable-review,vision-detector) | Task briefs/requests for swarm roles/roundtable. | No code/test references; some mention config keys in text (e.g., `swarm/requests/audio-detector.md:8`, `swarm/requests/motion-detector.md:7`). |
| `swarm/done/*.md` (8 files) | Completion markers/reports per role. | Presence checked by `swarm/barrier.py` (`swarm/barrier.py:18-47`) and `swarm/STATE.md`; no test/runtime reference. |
| `swarm/results/barrier.md` | Recorded pytest barrier run (2026-11-24, 150 passed, exit 0). | Written/read as artifact by barrier process (`swarm/barrier.py:6,79-97`); no test imports. |
| `swarm/reviews/consolidated.md` | Consolidated review summary (SHIP state confirmed, 150/150). | No code/test reference found. |
| `swarm/reviews/coordinator-judge.md` | Coordinator round-1 judge review (all PASS 5/5). | No code/test reference found. |
| `swarm/votes/*-signoff.md` (8 files) | SHIP signoff votes per role. | No code/test reference found. |

## 4. Root/supporting files

| Path | What it is | Notes (current/stale/unused) |
|---|---|---|
| `README.md` | Main project status/quick-start/safety/module map. | Current in intent but contains stale/conflicting claims: says baseline 159 tests (`README.md:56-58,115-117,147-149`) while latest barrier artifact records 150 (`swarm/results/barrier.md`); says "eight senior specialists" (`README.md:8-10,247-254`) not verifiable from code. Lists `modules/types.py` as shim (true). |
| `settings.gradle.kts` | Gradle settings: plugin/dependency repositories, includes 12 modules. | Current; repositories are unfiltered (`google()`, `mavenCentral()`, `gradlePluginPortal()`) after removing the invalid `includeGroupBy` allowlist. Includes `:core,:sensors,:ml-audio,:ml-motion,:ml-vision,:ml-fusion,:localruntime,:data,:cloud,:testing,:scripts,:app` (`settings.gradle.kts:25-38`). |
| `.gitignore` | Ignore rules for backup/cache/runtime artifacts/venv. | Current but narrow; does not ignore `.gradle/`, `local.properties`, `build/` outputs (and `local.properties` exists tracked/unignored risk). Ignores `modules/models/` and encrypted artifacts (`.gitignore:1-15`). |
| `gradlew` | No-download Gradle shim (POSIX). | Present/executable (`-rwxr-xr-x`); by design delegates to installed Gradle, no wrapper JAR. |
| `gradlew.bat` | No-download Gradle shim (Windows). | Present. |
| `gradle/wrapper/gradle-wrapper.properties` | Wrapper metadata pointing to Gradle 8.7 distribution. | Present; metadata only. |
| `gradle/wrapper/README.md` | Explains no-download shim/JAR policy. | Present/current. |
| `gradle/wrapper/gradle-wrapper.jar` | Wrapper JAR. | **Missing** (`ls`/`file`: no such file). |
| `tools/check_v2_build.sh` | Read-only preflight (and optional --build) for toolchain/SDK/Java/Gradle. | Present; checks Java 17-21, SDK, Gradle. |
| `tools/detect-android-sdk.sh` | Read-only Android SDK detector. | Present. |
| `scripts/README.md` | Offline Python/JVM helper usage notes. | Current as operator-tooling doc. |
| `scripts/build.gradle.kts` | JVM scripts module build (Kotlin/JVM 17, application). | Present. |
| `scripts/model_manifest.template.json` | Template model manifest metadata (placeholders). | Present; template only. |
| `scripts/src/main/kotlin/com/humanblackbox/scripts/Main.kt` | CLI entrypoint for manifest validation/help. | Present (non-Python script/module support). |
| `config/__init__.py` | Python config loader (`load_config`). | Present; loads `default.yaml` (`config/__init__.py`). |
| `config/default.yaml` | Main runtime/config assumptions. | Present; contains unused/aspirational keys (see section 2). |
| `config/evaluation_label_map.json` | Label-map policy for evaluation primary classes/abstentions. | Present; no runtime code consumer found by grep. |
| `data/` non-Kotlin assets | `data/build.gradle.kts`, `data/src/main/AndroidManifest.xml` only (no JSON/CSV/tflite/bin assets). | No model/data assets present. |
| `app/src/main/assets/**` | (none) | **No assets directory/files present.** |

Root hygiene findings:
- Duplicate/overlapping fusion report artifacts: `fusion_strategy_report.md` (root, 6737 bytes) vs `docs/FUSION_STRATEGY_REPORT.md` (7139 bytes) vs `modules/fusion_report.md` (present; not in this scope's doc table except as duplicate finding). Content overlaps but files differ.
- Stray root scripts: `test_fusion_ambient.py` (tracked; pytest-style root script not under `tests/`, referenced by STATE as not collected/failing collection), `debug_temporal.py` (tracked, debug script), `gradle-java27` (tracked executable shim), `local.properties` (tracked machine-local file, contains SDK path) and `.history` (tracked). These are root clutter/risk.
- CI config: no `.github/` directory present. No CI workflow files found.
- LICENSE: no `LICENSE*` file present.
- Gradle wrapper completeness: `gradle/wrapper/gradle-wrapper.jar` missing; only properties+README present.
- README claims needing verification: "159 tests" (conflicts with `swarm/results/barrier.md` 150 passed), "eight senior specialists" (process claim, not code-verifiable), status table marks Python baseline as "159 tests" and v2 unbuilt (v2 unbuilt consistent with docs/preflight).

## 5. Docs-vs-code contradiction register

1. `docs/ARCHITECTURE.md:67-69` vs `ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,55-68,140-142` — Doc says fusion declares `[1,8,27]` but writes 33 values per tick / overruns; code defines 27 features (`3*(CLASS_COUNT+1)+3`), writes 27 per tick, and asserts `cursor == base + FEATURES`.
2. `docs/MODEL_CARDS.md:128-131` vs `ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,55-68,140-142` — Model card claims 33 values (11 per modality) are written into an 8x27 array; code writes 8 per modality plus 3 global metadata (=27) and enforces the same layout.
3. `docs/PHASED_PLAN.md:31-35` vs `ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,140-142` — Plan lists 33-vs-27 fusion contract mismatch as unresolved blocker; current code is internally consistent for 27 features.
4. `docs/IMPLEMENTATION_PLAN.md:255-257` vs `ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt:27-31,55-68,140-142` — Implementation plan repeats the "33 written per tick" blocker; code contradicts this by fixed 27-feature layout/assertion.
5. `docs/ASSUMPTIONS.md:68-71` vs `config/default.yaml:75` and `modules/fusion.py:26,558,673` — Assumptions say fusion threshold is fixed `0.65`; config sets `fusion.threshold: 0.55`, Python code default is 0.65 but uses configured threshold at decision time.
6. `docs/MODALITY_CALIBRATION.md:60-68,145-168` vs `config/default.yaml:71-77` and `modules/fusion.py:5-7,558-567` — Calibration report labels `event_duration_window` as applied/tunable and gives `mode` behavior context; config contains them, but fusion code does not consume `mode` or `event_duration_window` (and report itself notes event_duration_window is declarative).
7. `docs/ARCHITECTURE.md:67-68` vs `sensors/src/main/kotlin/com/humanblackbox/sensors/SensorPipeline.kt:25-33,123-156,167-179` — Architecture states "capture currently supplies no gyro"; sensor pipeline implements optional gyroscope pairing (`TYPE_GYROSCOPE`), sets `gyroAvailable`, and uses a zero sentinel only when no paired gyro reading is available.
8. `docs/MODEL_CARDS.md:94-97` vs `sensors/src/main/kotlin/com/humanblackbox/sensors/SensorPipeline.kt:25-33,149-156` — Model card says Android IMU source currently supplies accelerometer only (gyro values zero) making 9-feature input unpopulatable end-to-end; code supports gyro pairing when sensor exists but still emits zero sentinel/false availability when absent, so "no gyro supplied" is conditional, not absolute.
9. `README.md:56-58,115-117` and `docs/ROUNDTABLE.md:63-70,121-170` and `swarm/STATE.md:6-8,49-52` vs `swarm/results/barrier.md:3-5,13` — README/ROUNDTABLE/STATE claim 159 tests passing; barrier artifact records `pytest` run on 2026-11-24 with 150 collected/passed.
10. `docs/ASSUMPTIONS.md:49-52` vs `docs/ASSUMPTIONS.md:62-67` and `config/default.yaml:112-115` — Same assumptions doc claims AES-256-GCM platform crypto injected, but also states rolling buffer uses XOR+HMAC stand-in (not AEAD); config labels AES-256-GCM as "ASSUMPTION: algorithm provided by platform crypto".

