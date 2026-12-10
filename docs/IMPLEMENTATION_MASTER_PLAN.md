# IMPLEMENTATION MASTER PLAN

Derived from the master prompt and from the contracts in `docs/CONTRACT_DELTAS.md`.
Ordered, small, verifiable tasks. Every task: log → read → tests first → minimal
implementation → run → docs → commit `P<phase>.<task>: <what and why>`.

Environment constraint that shapes everything below: **no Gradle/Kotlin compiler in this
environment** (see `docs/PROGRESS.md`). All new decision logic is Android-free Kotlin
(`:core`, `:context`, `:baseline`, `:risk`, `:advice`) plus Python reference code, so the
Python suite plus golden-vector parity is the executable evidence here. Kotlin compilation
is reported as "not compiled" until an operator runs Gradle.

Every new behaviour sits behind a flag defaulting OFF. With all flags OFF the legacy path
must produce byte-identical outputs on fixed fixtures.

---

## P1 — Hygiene and build

| Task | Files | Change | Tests / check | Acceptance | Risk | Rollback |
| --- | --- | --- | --- | --- | --- | --- |
| P1.0 | `tests/test_golden_fixtures.py`, `tests/fixtures/golden/*.json` | Capture current legacy alert-ladder outputs on fixed inputs before any behaviour change; state the comparison rule | `pytest tests/test_golden_fixtures.py` twice with `--seed` | Fixture values come from executed code, never hand-written; outputs reproducible; comparison is exact on documented fields | Snapshotting an accidental bug as expected (mitigated by naming D2 as a known-bad and excluding it from the invariance claim) | Revert commit |
| P1.1 | `gradlew`, `gradle/wrapper/*`, `docs/PROGRESS.md` | Restore a real wrapper or document offline generation; never fabricate the jar | `./gradlew --version` (expected to fail offline and be recorded) | Wrapper state documented exactly; no fake binary committed | Committing a wrong jar | Revert commit |
| P1.2 | `ml-fusion/.../FusionEngine.kt`, `FusionEngineTest.kt` | Fix D2: middle band resets both counters | high/mid/high ⇒ no confirm; 3 highs ⇒ confirm; 3 lows ⇒ cancel | All three tests pass (operator-run Gradle) | Behaviour change for legacy fixtures | Flag-free fix, revert commit |
| P1.3 | `config/default.yaml`, `tests/test_config_schema.py` | Remove only grep-proven-unused keys (`assumed_*`, `sensor_types`, `emergency_thresholds` if unconsumed); unknown-top-level-key schema test | `pytest tests/test_config_schema.py`; `validate_repo.py` | No consumer broken; every remaining key traced to a reader or documented as reserved | Removing a consumed key | Revert commit |
| P1.4 | `README.md`, `docs/ROADMAP.md`, `config/default.yaml`, `tests/test_threshold_parity.py` | Align D5/D6 **to code**: 27 features, gyro paired, code defaults MOTION .40 / AUDIO .35 / VISION .25 and threshold 0.65 are the behaviour of record | Python test asserts YAML weights/threshold equal `modules/fusion.py` defaults; doc text grep | Docs and YAML match executable defaults exactly; no behaviour change in this task | Editing the wrong side and silently changing behaviour | Revert commit |
| P1.5 | root, `swarm/`, `docs/`, `tests/` | D10 cleanup: move root `test_fusion_ambient.py` into `tests/`, consolidate three fusion reports into one, remove tracked `.gradle/` and `.history` via `.gitignore` + `git rm --cached`, verify nothing imports `swarm/` | `grep -rn "swarm"`; full pytest | Suite unchanged/green; no dangling imports | Deleting something referenced | Revert commit |
| P1.6 | `docs/REFERENCES.md`, `docs/ROADMAP.md` | Citation register; mark every unverified arXiv ID UNVERIFIED (no network) | Manual table review; `validate_repo.py` link check | No citation presented as verified without a fetched source | — | Revert commit |
| P1.7 | `.github/workflows/ci.yml` | CI: Python tests + validate_repo always; Gradle JVM tests when available; Android when SDK present; no secrets | Workflow YAML lint / local dry read | CI file references only real commands | CI red on first push | Revert commit |

Gate P1: full pytest, `validate_repo.py`, dev-team + council review. P1.0 runs first;
P1.2 runs last, isolated, and is marked UNVERIFIED while Kotlin remains uncompiled.

## P2 — Real perception

| Task | Files | Change | Tests | Acceptance | Risk | Rollback |
| --- | --- | --- | --- | --- | --- | --- |
| P2.1 | `ml-audio/.../AudioClassifier.kt`, `modules/audio_detector.py`, `tests/test_logmel_parity.py`, fixtures | Real log-mel: 16 kHz framing (25 ms/10 ms), Hann, real FFT magnitude, 64 mel bins; delete the ramp; keep interpreter interface | Golden vectors Python↔Kotlin within tolerance; silence/impulse/sine cases | Ramp gone; parity test fails on old implementation | Numerical drift breaks model input scale | Keep old function under `legacy_logmel` flag |
| P2.2 | `core/.../ModelBundle.kt`, `ml-*` loaders, `app/Screens.kt`, `tests` | Manifest: name, shape, version, SHA-256, licence, data-manifest hash; refuse load on mismatch; wire `ModelStatusRegistry`; fix D9 hard-coded UNAVAILABLE | Unit tests for checksum mismatch/absent/valid; UI reads real statuses | Status screen reflects reality; unavailable is explicit | Wrong hash rejects valid model | Feature flag `model_bundle` off ⇒ legacy loader |
| P2.3 | `ml-motion`, `modules/motion_detector.py`, tests | 9-feature / 32-step accel+gyro+magnitudes with explicit `gyroAvailable` mask; synthetic IMU generators | Shape/mask tests; golden vector | Gyro absence is a mask, not zeros | Feature drift vs trained model | Flag off ⇒ legacy features |
| P2.4 | `ml-vision`, `modules/vision_detector.py`, docs | Fix D8: scene evidence (posture/lying, fire/smoke, crowd density); heuristic outputs labelled and confidence-capped so never alone alerts; car/person/hydrant no longer emergency | Tests: person alone ⇒ no alert; fire ⇒ evidence; heuristic label present | No single heuristic can trigger an alert | Under-detection | Flag off ⇒ legacy |
| P2.5 | `scripts/python/train_*`, `convert_tflite.py`, `dataset_manifest.py`, docs | Runnable on labelled synthetic data smoke tests; operator real data via manifest with licence/provenance/subject-wise splits; never auto-download; suggest public datasets with licence-verification instructions | `pytest tests/test_training_smoke.py` | Smoke test trains/convert on synthetic fixture | Slow tests | Mark slow, skip by default |

## P3 — `:context`

Tasks: P3.1 `SituationContext` data model + `ContextProvider` interfaces + fakes (Android-free,
confidence per field, UNKNOWN on missing permission). P3.2 Android providers in `:sensors`/`:app`
(activity, coarse place, time, device, environment). P3.3 on-device coarse place clustering
(100–500 m grid, dwell, HOME/WORK heuristics, N visits ⇒ KNOWN_OTHER, encrypted via `:data`,
view/rename/delete). P3.4 rework `ContextEngine` (D3) to consume `SituationContext`,
bidirectional but bounded, clamped by `SafetyThresholds`, floors untouched. P3.5 carrying-position
estimator feeding P5.1 quality. Flag `context_v2`.

Tests: serialization, permission-absent ⇒ UNKNOWN, monotonicity (better context never raises
floor events), clamp bounds, clustering stability on synthetic week. Acceptance: legacy context
path unchanged when flag off. Rollback: flag off.

## P4 — `:baseline`

P4.1 explainable `PersonalBaseline` (hour × place × activity frequencies, speed/cadence, noise,
device state; histograms + EWMA decay, encrypted, audit-logged, never uploaded). P4.2
`AnomalyScorer` in [0,1] with human-readable reasons. P4.3 cold start: N-day LEARNING, no
anomaly-only notification during learning. P4.4 optional Python offline comparison
(isolation-forest/autoencoder) — on-device default stays statistical. Flag `baseline`.

Tests: synthetic week routine; cold-start suppression; boundedness; reasons non-empty when
score > 0; encryption at rest; delete removes data. Rollback: flag off.

## P5 — `:risk`

P5.1 `SensorQualityEstimator` (muffled, dark, no gyro, stale GPS, battery saver) → `SensorQuality`
as first-class input. P5.2 `SituationType` proactive rules with documented score definitions,
unit-testable. P5.3 `RiskAssessor`: quality-weighted log-odds + EWMA trend, optional TFLite
`FusionEngine` behind flag, rule fallback labelled. P5.4 cross-modal consistency rules
(scream without motion + media playback downweight; impact without audio/posture + drop pattern
downweight; speed-bump in-vehicle downweight; stillness after impact + no check-in upweight),
surfaced in explanations. P5.5 conformal calibration behind `conformal_v1` (Python first, Kotlin
parity, abstention, coverage estimate, exchangeability stated, never claim guarantee). P5.6
`TemporalVerifier` respects `modalityAvailability`. Flags: `risk_assessor`, `conformal_v1`.

Tests: each rule boundary; quality gating; monotonicity; conformal coverage on synthetic
exchangeable sample; abstain path; no floor event downgraded. Rollback: flag off ⇒ legacy
`FusionEngine.decide`.

## P6 — `:advice`

P6.1 `InterventionTier` mapped into `Action`/`AlertStage` without breaking `AlertPolicy`; new
stages behind `alert_budget_v1`. P6.2 `AlertBudgetPolicy`: expected benefit vs interruption cost,
rolling budget, utility units/defaults in YAML, floors and high-severity ≥ CHECK_IN, may only
downgrade non-floor events. P6.3 dedup/cooldowns/episodes, escalate only on trend. P6.4 feedback
learning ("I'm fine", "Not now", "This was real", "Don't alert here/time") bounded per-user
offsets, undo/reset. P6.5 deterministic `ExplanationBuilder` from `RiskState.evidence` (no LLM).

Tests: budget exhaustion downgrades only non-floor; floor never below CHECK_IN; cooldown;
feedback bounded and reversible; explanation deterministic. Flag off ⇒ legacy ladder.

## P7 — Recommendations

P7.1 `RecommendationEngine` allowlisted `SuggestedAction` (share location intent-only, navigate
to safe place, fake call, siren, flash light, check-in, driving prompt, first-aid checklist, fire
evacuation checklist) with permission/consent visibility. P7.2 offline `PlaceDirectory` from an
operator-supplied OSM extract with attribution, no fabricated data, tiny labelled fixture. P7.3
static guidance content with `reviewed_by`/`source`, UNREVIEWED until expert review, disclaimer.
P7.4 optional `llm_phrasing` `AdvicePhraser` (template default; on-device only; allowlist +
max-length validation; malicious fake phraser rejection test). Flag `recommendations`, `llm_phrasing`.

## P8 — Cascade and energy

P8.1 `SensingScheduler` (IMU+activity+context always; audio gated by VAD+context; camera/VLM only
on cascade trigger + informative quality + consent + indicator; configurable duty cycles). P8.2
`BudgetMonitor` CPU/latency p50/p95/wakeups/battery/memory; Python summarizer for operator
measurements only. P8.3 D12 foreground-service types + runtime-permission audit; 
`docs/DEPLOYMENT_GUIDE.md` limitations. No measured numbers unless an operator supplies them.

## P9 — Evaluation

P9.1 `eval/scenarios/*.yaml` timelined scenarios with ground truth + seed; required set: commute
bus/metro bumps, gym weights+music, kitchen clanging/steam, TV screams/explosions, video-game
audio, phone dropped, pocket running, roller coaster/rough road, party crowd, genuine fall +
stillness, genuine fall + "I'm OK", night walk off-route unfamiliar, prolonged night stop low
battery, escalating conflict audio, fire alarm ± smoke, car crash. P9.2 `eval/simulator.py`
deterministic seeded SYNTHETIC streams + 7-day day-in-life composer. P9.3 `eval/run_eval.py`:
full Python chain (Kotlin JVM where available) → JSON + Markdown (alerts/user-day, precision/recall
by tier, recall at fixed FA budget, time-to-detect, cancel rate, per-context, confusion). P9.4
ablations via flags with bootstrap CIs; every number SYNTHETIC unless real data. P9.5 real-data
import path + `docs/USER_STUDY_PROTOCOL.md`; no fabricated study results. Bit-for-bit reproducible
with `--seed 1`; short CI version.

## P10 — App and docs

P10.1 wire pipeline in `:app` (SensingService → classifiers → `RiskAssessor` →
`AlertBudgetPolicy` → `AlertPolicy` → persist decisions with coarse context). P10.2 Compose UI:
Home situation/risk/quality/privacy; Alert/Check-in with "Why am I seeing this?" + suggestions;
History all decisions/filter/feedback; Places & Routine; Settings (budget, quiet hours, bounded
sensitivity, kill switches, consent); real Model/Status. 56 dp touch targets, accessibility.
P10.3 docs: README status table, ARCHITECTURE diagram, MODEL_CARDS, EVALUATION_PLAN,
DEPLOYMENT_GUIDE, ROADMAP, ASSUMPTIONS, new `docs/THESIS_CONTRIBUTIONS.md`. P10.4 final
consistency pass; flags OFF = legacy byte-identical.

---

## Dependency graph

```
P1 (hygiene) ──► P2 (perception) ──► P5 (risk) ──► P6 (advice) ──► P10 (app)
                     │                  ▲              │
                     └──► P3 (context) ─┘              └──► P7 (recommendations)
                     └──► P4 (baseline) ┘
P2, P5 ──► P8 (cascade) ──► P9 (eval) ──► P10
```

Critical path: P1.2/P1.3 (correctness) → P2.1 (real log-mel) → P3/P4 → P5.3 (risk) → P6.2
(budget) → P9.3 (eval runner) → P10.1 (wiring).

## What we will NOT do

- No automatic emergency call or SMS, ever.
- No model-generated MANUAL_SOS; manual SOS stays a user action that bypasses models.
- No network upload of raw media/location without explicit consent.
- No fabricated datasets, metrics, study results, or verified citations.
- No LLM allowed to trigger or cancel alerts or phrase outside the allowlist.
- No weakening or deletion of failing tests to obtain green.
- No committing the Gradle wrapper jar fabricated by hand.
- No new behaviour that is not behind a default-OFF flag.
- No claim that Kotlin compiles/tests pass in this environment.
