# PROGRESS

Living record of the upgrade to a Multimodal Personal Safety and Situation-Awareness
Assistant. Every entry states what was run and what was observed. Nothing here is an
estimate presented as a measurement.

**Assistive tool only.** This project does not place emergency calls, does not replace
emergency services, and does not guarantee detection of unsafe situations.

## Environment (recorded 2026-12-07)

| Item | Observed value |
| --- | --- |
| OS | Linux (workstation) |
| Java | `openjdk 27.0.1.1 2026-11-17` (OpenJDK Runtime Environment, mixed mode) |
| Kotlin compiler | not installed (`kotlinc`/`kotlin` not found on PATH) |
| Gradle | not installed (`gradle` not found on PATH) |
| Gradle wrapper | `gradlew` present but is a **no-download shim**; `gradle/wrapper/gradle-wrapper.jar` is **missing**; expected distribution 8.7 per `gradle/wrapper/gradle-wrapper.properties` |
| Android SDK | present at `~/Android/Sdk` with `platforms/android-37.0`; `ANDROID_HOME` and `ANDROID_SDK_ROOT` are **unset** |
| Python | `Python 3.14.10` |
| Python packages | `numpy 2.5.5`, `pandas 2.3.3`, `pytest 9.2.0`, `PyYAML 6.0.3`, `dash 4.5.0` (no TensorFlow, PyTorch, ONNX, scikit-learn, librosa, soundfile observed) |
| Tracked files | 208 (`git ls-files | wc -l`) |
| Git branch | `main`, clean working tree at start of implementation |
| `./gradlew --version` | fails: "no installed Gradle found; ./gradlew is a no-download shim." |

Consequence: Kotlin/Android code **cannot be compiled or tested in this environment** until a
Gradle installation is supplied. New shared logic will therefore be written Android-free and
JVM-testable, with Python reference implementations and golden vectors where parity matters.
Any "Kotlin tests pass" claim requires an operator-run Gradle build; until then it will be
reported as "not compiled".

## Baseline (before any change)

Commands and exact results:

```
$ python3 -m pytest tests/ -q
2 failed, 185 passed, 1 warning in 0.52s
FAILED tests/test_fusion_temporal.py::test_timestamp_gap_and_subthreshold_sample_reset_streak
FAILED tests/test_fusion_temporal.py::test_budget_overrun_does_not_drop_temporal_alerts

$ python3 scripts/python/validate_repo.py
PASS: 12 module dirs (minimum 12), 3 root Gradle files, 6 wrapper/tool files,
78 relative links and 3 metric snippets checked; no invented numeric result claims.
```

The README claim of 159 tests is stale: the observed suite is 187 tests.

## Stabilization (S0) — done

- Goal: full Python suite green and the environment recorded, before Phase 0 documents.
- Cause 1: `FusionSession.decide` called `self.budget.observe()` twice per window, so
  `dropped_windows` double-counted. Fixed by observing once and reusing that result.
- Cause 2: the gap test fed a 600 ms gap against a documented 500 ms `max_gap_ms`
  contract, so a final alert was impossible. The fixture was corrected to a single
  500 ms gap; no assertion was weakened.
- Files changed: `modules/fusion.py` (7 lines), `tests/test_fusion_temporal.py` (2 lines).
- Result: `python3 -m pytest tests/ -q` → **187 passed, 1 warning in 0.35s**
  (was 2 failed, 185 passed).

## Phase 0 (documents only) — done

- 0.1 `docs/PROGRESS.md` (this file): environment, baseline, open questions with defaults.
- 0.2 `docs/ANALYSIS_INVENTORY.md`: file tables for Kotlin/Android/Gradle (A), Python
  modules and tests (B), support surface (C), plus the D1–D12 ledger. All twelve defects
  confirmed or refuted with file/line evidence; D10's "single commit" claim is refuted
  (5+ commits), and a new defect D13 was found in `KeyRotationManager.kt:146`.
- 0.3 `docs/CONTRACT_DELTAS.md`: additive contract changes, flags default OFF, YAML removals,
  the 7-class/27-feature contract preserved.
- 0.4 `docs/IMPLEMENTATION_MASTER_PLAN.md`: P1–P10 with files, interfaces, tests,
  acceptance, risks, rollback, dependency graph and explicit non-goals.
- 0.5 re-read: open questions are the ten above, each with a chosen default.

Gate evidence: 187 Python tests pass; `validate_repo.py` passes (78 links, 3 metric
snippets); every tracked file appears in the inventory tables.

## Execution order

1. **S0** stabilize (done)
2. **Phase 0** documents only: `PROGRESS.md` (this file), `ANALYSIS_INVENTORY.md`,
   `CONTRACT_DELTAS.md`, `IMPLEMENTATION_MASTER_PLAN.md`, re-read + open questions
3. **Phase 0 gate** (dev-team + council review, full suite, document checklist)
4. **P1** hygiene/build, then gates
5. **P2** real perception
6. **P3** context, **P4** baseline, **P5** risk
7. **P6** advice, **P7** recommendations, **P8** cascade/energy, **P9** evaluation,
   **P10** app/docs

Every phase gate runs the full Python suite, `validate_repo.py`, and the dev-team +
council review. Every task is committed separately as `P<phase>.<task>: <what and why>`.

## Open questions (max 10, each with a chosen default)

1. **Fusion contract scope.** Do situation types enter the fusion tensor?
   *Default:* no. Fusion keeps the 7-class modality contract (input 27, output 11, per
   modality 8); proactive situation types exist only at the risk layer.
2. **Kotlin vs Python roles.** *Default:* Kotlin is the on-device application; Python is
   training, simulation, evaluation, and the golden-vector reference.
3. **Threshold source of truth.** *Default:* `config/default.yaml` is authoritative, with a
   test asserting code defaults equal the YAML values.
4. **No Gradle.** *Default:* new `:context`, `:baseline`, `:risk`, `:advice` logic is
   Android-free; state clearly that Kotlin is uncompiled here.
5. **No labelled real data.** *Default:* synthetic data only; never auto-download; the
   operator supplies real data via `dataset_manifest` with licence/provenance.
6. **Conformal calibration.** *Default:* behind `conformal_v1`, default off; report a
   coverage estimate and exchangeability assumptions, never a guarantee.
7. **LLM/VLM phrasing.** *Default:* deterministic templates; optional on-device
   `llm_phrasing` may only render allowlisted advice and never triggers or cancels alerts.
8. **Coarse place clustering.** *Default:* 100–500 m grid with dwell-time and N-visit
   heuristics, stored encrypted on-device, editable and deletable.
9. **Review cadence.** *Default:* dev-team four-persona + council at every phase gate,
   read-only, synthesis in chat.
10. **Flag default.** *Default:* every new feature flag OFF, so legacy behaviour is
    byte-identical on fixed fixtures when all flags are off.

## Known discrepancies carried into Phase 0.2

- `README.md` test count (159) vs observed 187.
- Fusion documentation feature count 33 vs code 27; gyro "not captured" claim vs paired
  gyro in the sensor pipeline.
- Fusion weight / threshold mismatch between README, `config/default.yaml`,
  `modules/fusion.py`, and `ROADMAP.md`.
- `.gradle/` build cache and `.history` are tracked in git (hygiene, P1).
- `swarm/` role-play artifacts and duplicate fusion reports remain at the root (hygiene, P1).

## Phase 0 gate — PASS (documents only), 2026-12-07

Reviewed by dev-team (PM, Architect, Developer, QA) and council (Skeptic, Pragmatist,
Critic), read-only. All seven returned "conditional pass"; the conditions below are
binding on P1.

Gate evidence:
- Four deliverables exist: `PROGRESS.md`, `ANALYSIS_INVENTORY.md`, `CONTRACT_DELTAS.md`,
  `IMPLEMENTATION_MASTER_PLAN.md`.
- Defect ledger D1–D13 has file and line evidence; D5 and D10 are partly refuted as
  stated (code is 27-feature with gyro paired; there are 5+ commits, not one).
- Baseline artifact pinned: commit `49d24cd`, Python 3.14.10, no Kotlin compiler,
  no `gradle-wrapper.jar`; `187 passed` in 0.33 s; `validate_repo.py` PASS.
- S0 diff is two files: `modules/fusion.py` removes a duplicated `budget.observe()`
  call; `tests/test_fusion_temporal.py` replaces an input that violated the documented
  500 ms `max_gap_ms` contract (600 ms gap) with a valid one. No assertion was weakened.

Binding conditions:

1. **The gate is a documentation gate.** It does not certify the Android/Kotlin path.
   Kotlin remains uncompiled in this environment and every Kotlin claim must be labelled
   "not compiled" until an operator runs Gradle.
2. **"Flags OFF = byte-identical" is redefined.** It applies to code paths not covered by
   an intentional defect fix. Every intentional behaviour change (D2, threshold/weight
   alignment, D8 vision semantics) must be listed with before/after evidence. The
   invariant is not allowed to hide a safety fix behind a false claim of sameness.
3. **Golden fixture before D2.** P1.0 records current legacy alert-ladder outputs on
   fixed inputs. P1.2 lands separately from hygiene so its behaviour delta is visible
   and revertible on its own.
4. **Align documents to code, not code to documents.** Legacy code defaults are the
   behaviour of record: fusion weights MOTION .40 / AUDIO .35 / VISION .25 and threshold
   0.65 in `modules/fusion.py`; feature count 27; gyro paired with `gyroAvailable`. YAML
   and docs are corrected to these values. Any future change to weights or thresholds is
   a separate, flag-gated, evaluated task.
5. **D2 without a compiler is not a verified fix.** Its tests are written and committed,
   the task is marked UNVERIFIED in this file, and CI (P1.7) is the place where Kotlin
   tests run once a toolchain exists.
6. **One choke point for consent and kill switches** is added to the design record for
   P3/P5; no phase may read modality data around it.

Revised P1 order: P1.0 golden fixture → P1.1 wrapper honesty → P1.3 unused YAML keys →
P1.4 doc/code alignment → P1.5 hygiene → P1.6 references → P1.7 CI → P1.2 D2 isolated.

Open questions 1, 3 and 10 are updated by this gate: fusion contract stays 7-class/27
features/11 outputs; the YAML is authoritative *for documentation* while legacy code
defaults are authoritative *for current behaviour* until a flag-gated change; the
byte-identical claim carries the explicit exception list above.

## P1.1 — Wrapper state documented (no fabrication)

Inspected `gradlew`, `gradle/wrapper/`, root `gradle-java27`, and ran
`bash tools/check_v2_build.sh`.

- `gradlew` is a no-download shim: it resolves `GRADLE_BIN`, then
  `GRADLE_HOME/bin/gradle`, then `gradle` on `PATH`, otherwise exits 127 with an
  actionable message. `gradle/wrapper/README.md` states the JAR is intentionally
  not committed and gives the local generation command.
- `gradle/wrapper/gradle-wrapper.properties` targets Gradle 8.7 with
  `validateDistributionUrl=true`.
- Preflight result: PASS on scripts, wrapper properties, 12 included modules and
  51 Python files. BLOCKED: Gradle not installed, `kotlinc` absent, and JDK 27 is
  outside the supported range for Gradle 8.7 / AGP 8.5.2 / Kotlin 2.0.20
  (JDK 17–21 required). `gradle-wrapper.jar` is absent by design.
- `gradle-java27` is a broken tracked helper (points at
  `/tmp/gradle-8.7/bin/gradle`, which does not exist); queued for removal in P1.5.

No fake wrapper binary was created. Kotlin remains **not compiled**.

## P1.3 — Unused YAML keys removed (D4)

Grep over the repo (excluding `.git`, `.gradle`, `__pycache__`) before removal:

- `assumed_model_size`, `assumed_edge_compute`, `assumed_latency_ms`,
  `assumed_power_watts` — no reader → removed.
- `sensor_types` — read only by the print-only demo `tests/test_config.py`
  (no assertions, hard-coded absolute path) → removed from YAML; demo script
  left for P1.5.
- `context_tags` block — no config reader, only a `ModalityScore` field → removed.
- `emergency_thresholds` — **consumed** by `modules/motion_detector.py:152-153`,
  `modules/audio_detector.py:91`, `modules/fusion.py:284-302`,
  `tests/test_motion_detector.py:23-24` → **kept**.

`config/default.yaml` now has 10 top-level keys. New `tests/test_config_schema.py`
(4 tests) rejects unknown top-level keys and asserts the removed keys stay gone.

## P1.4 — D5/D6 alignment to code (deliberate behaviour change, listed)

Before: YAML weights AUDIO 0.40 / MOTION 0.35 / VISION 0.25, threshold 0.55;
docs claimed 33 features per tick and no gyro; `MODEL_CARDS.md` called the
fusion shape a blocking anomaly.

After (code defaults of record):

- `config/default.yaml` weights AUDIO 0.35 / MOTION 0.40 / VISION 0.25,
  threshold 0.65.
- `tests/test_threshold_parity.py` (3 tests) pins YAML threshold and weights to
  `modules.fusion.DEFAULT_THRESHOLD` / `DEFAULT_WEIGHTS`.
- `tests/test_fusion.py::test_uses_repository_default_config` updated from the
  stale literal 0.55/0.40-of-0.75 to 0.65/0.35-of-0.75 (assertions strengthened,
  not weakened; same properties checked).
- `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/MODEL_CARDS.md`: 27 features
  per tick, gyro paired at 100 Hz, weights/threshold corrected, stale swarm-SHIP
  and unwired-SOS claims removed; D2 recorded as a known, queued, UNVERIFIED
  defect.

Checks: `python3 -m pytest tests/ -q` → **201 passed, 1 warning in 0.43 s**;
`python3 scripts/python/validate_repo.py` → PASS (12 module dirs, 3 root Gradle
files, 6 wrapper/tool files, 78 links, 3 metric snippets; no invented claims).

## P1.5 — Hygiene cleanup (D10)

Changes, all reversible from git history:

- Moved root stray scripts into `tools/`: `test_fusion_ambient.py` →
  `tools/ambient_fusion_check.py`, `debug_temporal.py` → `tools/debug_temporal.py`,
  and the print-only `tests/test_config.py` → `tools/inspect_config.py` (its
  hard-coded absolute config path is now repo-relative). All three run.
- Removed the broken `gradle-java27` helper (it pointed at a nonexistent
  `/tmp/gradle-8.7/bin/gradle`).
- Consolidated fusion reports: kept `docs/FUSION_STRATEGY_REPORT.md`, removed the
  superseded root `fusion_strategy_report.md` and `modules/fusion_report.md`,
  and added an "Earlier reports" note pointing to git history.
- Untracked (kept on disk) generated/role-play state: `.gradle/`, `swarm/`,
  `session/chat.txt`; added `.gradle/`, `.history/`, `session/`, `swarm/` and
  `local.properties` to `.gitignore`. Physical deletion of `swarm/` awaits the
  repo owner; it is no longer tracked or referenced.
- `README.md`: test count corrected to 201; the "Swarm process" section that
  cited `swarm/STATE.md` is replaced by a Development process section describing
  phases, gates and `docs/PROGRESS.md`.

Checks: `python3 -m pytest tests/ -q` → **201 passed, 1 warning in 0.38 s**;
`python3 scripts/python/validate_repo.py` → PASS (77 links, no invented claims).

## P1.6 — Reference status (D11)

Created `docs/REFERENCES.md`: a per-identifier table for all 16 arXiv IDs cited
in `docs/TIER1`–`TIER4` and `docs/ROADMAP.md`, each marked **UNVERIFIED**
because no network verification was performed. It records which documents cite
each ID and a four-step human verification procedure.

`docs/ROADMAP.md` section 7 now opens with the citation-status warning and links
to `REFERENCES.md`.

Checks: `python3 scripts/python/validate_repo.py` → PASS after the new link.

## P1.7 — CI

Added `.github/workflows/ci.yml`:

- `python` job (blocking): Python 3.11, installs pytest, pyyaml and
  numpy, runs `python -m pytest tests/ -q` and
  `python3 scripts/python/validate_repo.py`.
- `kotlin` job (advisory, `continue-on-error: true`): Temurin JDK 17, Gradle 8.7
  via `gradle/actions/setup-gradle`, runs `:core:testDebugUnitTest`,
  `:ml-fusion:testDebugUnitTest`, `:app:testDebugUnitTest`,
  `:data:testDebugUnitTest` and `:testing:testDebugUnitTest`. It is explicitly
  labelled advisory because no Kotlin has ever been compiled in this
  environment; a red result is reported, not hidden and not claimed as passing.
- No secrets are referenced. Workflow YAML parses with `yaml.safe_load`.

### Gradle settings fix (settings evaluation)

`settings.gradle.kts` called a Gradle API that does not exist
(`includeGroupBy`), so settings evaluation failed before any module was
configured. Both repository `content { }` allowlists were removed; the
`google()`, `mavenCentral()` and `gradlePluginPortal()` repositories are now
unfiltered. The removed allowlist also omitted `androidx.*`, which only Google
Maven hosts, so correcting the method name alone would not have fixed
resolution.

The root `build.gradle.kts` also pinned `org.graalvm.buildtools.native` to
`0.13.0`, a version that has never been published; the never-applied
declaration and its inert `gradle.properties` switches were removed. The
advisory job now runs `gradle help` as a fail-fast settings/plugin resolution
step before the module tests.

Checks: `python -m pytest tests/ -q` → 312 passed;
`python scripts/python/validate_repo.py` → PASS. An isolated copy of
`settings.gradle.kts` plus the root plugin block configured successfully with
Gradle 8.7 / JDK 17 in Docker (`gradle help`, BUILD SUCCESSFUL). This is a
settings/plugin-resolution check only; no Android module has been configured
or tested locally, and C9–C11 remain UNVERIFIED. CI result: pending.

## P1.2 — D2 hysteresis fix (UNVERIFIED: not compiled)

`ml-fusion/.../FusionEngine.kt`: hysteresis counters now go through a pure
function `nextHysteresis(state, emergency, highThreshold, cancelThreshold)`:

- `>= emergencyThreshold` → high run +1, low run 0
- `<= cancelThreshold` → low run +1, high run 0
- otherwise → **both runs 0** (the D2 fix; previously the middle band reset
  neither, so high/mid/high accumulated two highs)

`decide()` writes the returned counters back, so `confirmed`/`cancelled` semantics
are unchanged apart from the reset.

New `ml-fusion/src/test/kotlin/com/humanblackbox/mlfusion/HysteresisTest.kt`
(6 tests): middle band resets both, high/mid/high does not confirm, three highs
confirm, three lows cancel, and each run resets the other.

**Verification status: UNVERIFIED.** No Kotlin compiler, Gradle or wrapper JAR is
available here, so these tests have not run. The CI `kotlin` job is where they
first execute. Nothing in this entry claims a Kotlin compile or test pass.

Before/after evidence for the invariant exception list: before, a sequence
high → middle → high produced `consecutiveHigh = 2`; after, it produces 1. This
is a deliberate safety-path behaviour change, isolated in this task.

## P6-blocker pass — the three top blockers and five missing harnesses

Scope: the three blockers from the threat-to-test review (integrity claims,
alert fallback, taxonomy/measurement placeholders) plus the five missing
harnesses. Six disjoint workstreams; Python work is executed here, Kotlin work
is UNVERIFIED because no compiler exists.

**Evidence integrity (`modules/evidence_store.py`).** Added a deterministic
per-chunk chain: `H_0 = SHA-256(event header)`;
`H_i = SHA-256(H_{i-1} || i.to_bytes(8,"big") || chunk)`; manifest stores
`header_hash`, per-chunk hashes and `chain_head`. `verify_chain` fails closed
with a structured `(ok, first_bad_index, reason)` on bitflip, chunk swap,
truncation, event-id mismatch and cross-event replay; `load` verifies and
legacy files without a manifest now fail closed. `save`/`load` round-trip API
unchanged. 18 new tests.

**Alert fallback (`app/.../AlertFallback.kt`, pure Kotlin).** Ordered
FCM → SMS → BLE → encrypted queue; one successful channel per alert; bounded
per-channel retries; stable lowercase-hex key
`SHA-256(eventId|dispatchEpochSeconds)` for dedup/replay; QUEUED terminal
sink. 8 JVM tests written. **UNVERIFIED: not compiled.**

**Key custody (`data/.../KeyRotationManager.kt`).** Removed the always-null
`getKey(...) as? KeyInfo` cast (D13) and now read `KeyInfo` via
`KeyFactory.getKeySpec` with an API-31 guard; added
`classifySecurityLevel` (SECURE_HARDWARE / TRUSTED_ENVIRONMENT / SOFTWARE /
UNKNOWN), explicit `KeyCustodyFallback` and `strongBoxAvailable`; STRICT still
fails closed on UNKNOWN/StrongBox-unavailable/attestation-missing. 13 JVM
tests written. **UNVERIFIED: not compiled.** Added
`junit:junit:4.13.2` `testImplementation` to `:app` and `:data`.

**Freeze verifier + taxonomy (`scripts/python/freeze_verifier.py`,
`config/taxonomy_mapping.yaml`).** Per-file SHA-256 fail-closed, split hashes,
subject-disjointness with offending ids, class-map validation against
`EventModels.kt`, canonical JSON freeze record (git SHA, UTC timestamp, hashes,
tflite dtype section) and `UNMEASURED` when TensorFlow is absent. The mapping
freezes the 4-class primary projection over every `EventType` with explicit
`abstain`, labelled a priori (not empirically canonical). 16 tests.

**Evaluation statistics (`scripts/python/evaluate_stats.py`).** Confusion
matrix, per-class + macro P/R/F1 with explicit zero-division denominators,
FPR/hour with Wilson 95% CI, paired McNemar exact test with Holm–Bonferroni,
deterministic byte-identical output, `UNMEASURED` for anything not computed.
9 hand-computed tests.

**Device harness (`scripts/python/device_profile.py`,
`testing/src/androidTest/.../DeviceProfileTest.kt`).** Operator-export
summarizer (Perfetto latency CSV, `dumpsys meminfo`, batterystats, thermal)
with p50/p95/min/max and `UNMEASURED` for absent inputs; instrumented test
records real timings/memory and gates a budget by JUnit assumption, with the
soak test `@Ignore`d. 11 Python tests. androidTest **not compiled**.

**Fusion gating persistence (`modules/fusion.py`).** Default-OFF
`temporal_persistence_v1`: 1500 ms sustained `tau_pre` streak, reset on
`max_gap_ms`/below-threshold, dark (lux ≤ 5) and pocketed/occluded proximity
zero-weight vision with reasons in the audit trail, EMA only reported (never
gates). Flag OFF reproduces the legacy fixture exactly. 12 tests.

Checks: `python3 -m pytest tests/ -q` → **246 passed, 1 warning in 1.13 s**
(was 201). `python3 scripts/python/validate_repo.py` → PASS.

Residual gaps, stated rather than hidden: the chain is unkeyed (the HMAC/sign
path remains primary against an attacker who can recompute it); Kotlin tests
have never run; TensorFlow is absent so TFLite dtype checks are `UNMEASURED`;
McNemar pairs rows positionally (no id-column re-keying); alert dedup is
per-process until the durable queue stores the idempotency key; the
`temporal_persistence_v1` flag is code-only, not yet in `config/default.yaml`.
No commit was made by this pass; the working tree also contains the earlier
uncommitted P1 changes.

## Post-blocker review — dev-team + council (2026-12-07)

Four dev-team lenses (PM, Architect, Developer, QA) and three council voices
(Skeptic, Pragmatist, Critic) reviewed the residual gaps read-only. All seven
agreed the next fixes must be Python-testable now; PM and QA additionally
treated uncompiled Kotlin as the hard baseline gate, while the other five
called it an environment-bound claim cap.

Consensus fixes and their evidence:

- **Keyed McNemar (`scripts/python/evaluate_stats.py`).** New `--pair-key`
  joins rows by sample id, order-independently; duplicate/missing keys or a
  `y_true` mismatch mark the comparison `UNMEASURED` with a reason and emit no
  p-value. Positional pairing now fails closed on divergence instead of
  warning and reporting a p-value. Holm turns `UNMEASURED` when any pair is.
  `tests/test_evaluate_stats.py`: 16 passed (7 new).
- **Config-discoverable flag (`config/default.yaml`).** Added
  `fusion.temporal.persistence_v1: false` with an operator comment; the
  nested key leaves the unknown-top-level schema test untouched.
  `tests/test_config_flags.py` (new) pins the default, reproduces the exact
  legacy decision, and checks all three resolver spellings.
- **Legacy evidence boundary (`modules/evidence_store.py`,
  `docs/EVIDENCE_MIGRATION.md`).** Added `LegacyEvidenceError`; `load()` fails
  closed before returning chunks when a pre-manifest file is opened. The note
  records why this is an integrity boundary, that earlier artifacts are
  unverifiable/orphaned, and that no auto-migration is performed.
- **Durable dedup contract (`AlertFallback.kt`).** Added injectable
  `AlertIdempotencyStore` (in-memory default) and 4 restart-dedup tests;
  key formula, channel order and one-success-only semantics unchanged.
  **UNVERIFIED: not compiled.** Production store still must be durable and
  encrypted; the default is deliberately process-local.

Deliverable: `docs/CLAIMS_EVIDENCE.md` is now the claims ↔ evidence ledger
(C1–C15) with VERIFIED / UNVERIFIED / UNMEASURED / NOT CLAIMED status and the
wording constraint for each claim.

Accepted and documented, not fixed here: the chain stays unkeyed SHA-256
(tamper-evident, not authentication against a device-key holder); the
AlertFallback default store stays per-process; TFLite dtype stays UNMEASURED
(no TensorFlow); Kotlin remains uncompiled (no Gradle/JDK 17); no keyed-chain
rewrite and no fabricated device numbers were added.

Checks: `python3 -m pytest tests/ -q` → **258 passed, 1 warning in 1.23 s**
(was 246); `python3 scripts/python/validate_repo.py` → PASS. No commit was
made; the user commits the working tree themselves. See
[`EVIDENCE_MIGRATION.md`](./EVIDENCE_MIGRATION.md) and
[`CLAIMS_EVIDENCE.md`](./CLAIMS_EVIDENCE.md).

## Toolchain-readiness closure (pass 3) — done, nothing measured

Dev-team (PM, Architect, Developer, QA) and council (Skeptic, Pragmatist,
Critic) reviewed how to "finish" the toolchain-dependent items without the
toolchain. Verdict: make every off-machine step executable and fail closed,
keep every unrun claim UNVERIFIED/UNMEASURED, and never manufacture a result.

- **CI hardening (`.github/workflows/ci.yml`, `tests/test_ci_workflow.py`).**
  Python job stays blocking. The Kotlin job stays `continue-on-error: true`
  (advisory, non-evidential) on Temurin JDK 17 + Gradle 8.7 + Android SDK 34,
  now runs `:core :ml-fusion :app :data :testing` unit tests, and uploads the
  JUnit XML + build log with `if: always()`. `tests/test_ci_workflow.py`:
  10 passed.
- **Fail-closed preflight (`tools/verify_toolchain.sh`,
  `tests/test_verify_toolchain.py`).** Checks Java 17–21, Gradle 8.7.x,
  `platforms/android-34`, and the wrapper JAR; distinct exit codes 10–15;
  prints the five pinned test commands only on success. The wrapper JAR is
  never fabricated; the exact `gradle wrapper --gradle-version 8.7` recovery
  command is printed when absent. `tests/test_verify_toolchain.py`: 5 passed;
  host run exits 11 (JDK 27 rejected, as designed).
- **Device-parser golden fixtures (`tests/test_device_profile.py`,
  `tests/fixtures/device/`).** Synthetic format samples (not measured data)
  for Perfetto latency CSV, `dumpsys meminfo`, `batterystats` (checkin and
  verbose forms), `thermalservice`, plus a partial thermal failure case.
  While writing them, four real parser bugs were fixed in
  `scripts/python/device_profile.py`: thousands separators (`85,000`) were
  truncated; one meminfo dump was double-counted via both `TOTAL` and
  `Total PSS:`; cooling-device `mValue` entries leaked into temperatures; and
  the non-checkin `(n) <level>` battery form fell back to the `RESET` line.
  `tests/test_device_profile.py`: 19 passed.
- **Operator runbooks + ledger guard.** Added
  `docs/TOOLCHAIN_RUNBOOK.md` (pinned toolchain, preflight, exact test
  commands, artifacts, advisory→blocking promotion rule) and
  `docs/DEVICE_MEASUREMENT_RUNBOOK.md` (`DeviceProfileTest` on hardware,
  required exports, provenance, C12-until-export rule).
  `tests/test_claims_ledger.py` machine-checks that C6/C9/C10/C11/C12 are not
  VERIFIED and that both runbooks keep the required commands and provenance
  keywords: 5 passed.

Statuses are unchanged: Kotlin/Android (C9–C11) remain **UNVERIFIED** (never
compiled), TFLite dtypes (C6) and device metrics (C12) remain **UNMEASURED**.
Checks: `python3 -m pytest tests/ -q` → **286 passed, 1 warning in 1.43 s**
(was 258); `python3 scripts/python/validate_repo.py` → PASS (82 relative
links). No Gradle/Kotlin/device/TensorFlow run was performed and no commit was
made.
