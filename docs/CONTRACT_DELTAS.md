# CONTRACT DELTAS

Proposed changes to shared contracts, with before/after, call sites, and migration.
Nothing in this document is implemented yet. It is the contract half of the Phase 0
gate.

Contract owners today:

| Contract | Kotlin source of truth | Python mirror |
| --- | --- | --- |
| Modalities, events, detections, decisions, actions | `core/src/main/kotlin/com/humanblackbox/core/EventModels.kt` | `modules/modality_types.py` |
| Alert ladder | `ml-fusion/src/main/kotlin/com/humanblackbox/ml/fusion/AlertPolicy.kt` | none (no Python alert ladder) |
| Thresholds | `ml-fusion/.../SafetyThresholds.kt` | `config/default.yaml` (`fusion.*`) |
| Feature flags | `core/.../FeatureFlags.kt` | `config/default.yaml` (new sections) |

## 1. Decision: keep the modality contract, add the risk contract

**Accepted.** The 7-class modality contract stays unchanged:

- `EventType` = FALL, SUDDEN_IMPACT, MEDICAL_DISTRESS, VERBAL_DISTRESS, PHYSICAL_ASSAULT,
  FIRE_OR_SMOKE, UNKNOWN, NORMAL.
- `EVENT_CLASSES` = the 7 real classes with NORMAL last; `CLASS_COUNT = 7`.
- Fusion tensor has 8 slots per modality (7 class probabilities + unknown), three
  modalities, plus three quality aggregates: `FEATURES = 3 * (7 + 1) + 3 = 27` over
  `HISTORY_TICKS = 8`, output `1 + 7 + 3 = 11`.

Proactive *situation* types (walking alone at night in an unfamiliar place, following or
route deviation, prolonged unexplained stop, lost or disoriented, unsafe driving,
escalating conflict, medical stillness) are **not** modalities and **not**
`EventType`s. They are computed at the risk layer from context, baseline, and modality
detections:

```kotlin
// core: new file SituationModels.kt (Android-free)
enum class SituationType {
    NORMAL, UNKNOWN,
    WALKING_ALONE_NIGHT_UNFAMILIAR,
    FOLLOWING_OR_ROUTE_DEVIATION,
    PROLONGED_UNEXPLAINED_STOP,
    LOST_OR_DISORIENTED,
    UNSAFE_DRIVING,
    ESCALATING_CONFLICT_AUDIO,
    MEDICAL_STILLNESS
}
```

Why not extend `EventType`:

1. The fusion model is trained on 7 event classes; adding classes changes the tensor
   shape and invalidates every existing model and golden vector.
2. Situations are *contextual*, not perceptual. The same audio raises or lowers risk
   depending on place, time, and activity; putting them in the perception contract would
   force context into the classifiers, which is exactly defect D3.
3. The 7-class contract is referenced by `Detection`, `FusionEngine.FEATURES`, the
   Python `ModalityScore` path, and tests. Keeping it preserves byte-identical legacy
   behaviour when all new flags are off.

Migration cost: none for existing call sites; `SituationType` is additive.

## 2. `ModalityAvailability` and `SensorQuality` (new, `core`)

Today a disabled or failed modality is indistinguishable from a zero score. Invariant 5
and invariant 7 require an explicit marker.

```kotlin
// core: new file QualityModels.kt (Android-free)
enum class ModalityAvailability { AVAILABLE, DISABLED_BY_USER, UNAVAILABLE, STALE, DEGRADED }

data class SensorQuality(
    val score: Float,          // 0..1, 1 = best
    val reasons: List<String>, // human-readable, e.g. "muffled", "no gyro"
    val availability: ModalityAvailability
)
```

`Detection` is unchanged on the wire. The availability travels beside it:

```kotlin
data class ModalityObservation(
    val detection: Detection?,
    val quality: SensorQuality
)
```

Call sites: `FusionEngine.decide` gains an overload taking
`List<Map<Modality, ModalityObservation>>`; the old
`List<Map<Modality, Detection>>` overload delegates with `AVAILABLE` / quality 1.0, so
existing tests keep compiling and all-off behaviour is unchanged. `:risk` consumes
`ModalityObservation`, not raw `Detection`.

## 3. `RiskState` (new, `core`)

The risk layer's output. It is *not* a `Decision`; `Decision` remains the fusion
contract consumed by `AlertPolicy`.

```kotlin
data class RiskState(
    val situationType: SituationType,
    val riskScore: Float,          // 0..1
    val trend: Trend,              // RISING, FLAT, FALLING
    val uncertainty: Float,        // 0..1
    val confidence: Float,         // 0..1 after calibration, or raw if uncalibrated
    val evidence: List<EvidenceItem>,
    val modalityAvailability: Map<Modality, ModalityAvailability>,
    val quality: Map<Modality, SensorQuality>,
    val abstained: Boolean,
    val timestampMs: Long
) {
    enum class Trend { RISING, FLAT, FALLING }
}

data class EvidenceItem(
    val source: String,       // "audio", "motion", "context.place", "baseline.hour"
    val description: String,  // deterministic, no LLM
    val contribution: Float   // signed log-odds contribution
)
```

Conversion to the legacy pipeline is explicit and one-way:

```kotlin
// :risk
fun RiskState.toDecision(nowMs: Long): Decision
```

It sets `eventType` from the dominant modality signal (or `UNKNOWN`), maps
`riskScore`/confidence into `emergencyProbability`, and fills `Explanation` from
`evidence`. `:+advice` then maps `RiskState` to `InterventionTier`;
`AlertBudgetPolicy` may downgrade non-floor tiers; `AlertPolicy` stays the final
executor of `Action`.

## 4. `InterventionTier` (new, `:advice`)

```kotlin
enum class InterventionTier {
    LOG_ONLY, AMBIENT_NUDGE, NOTIFICATION, CHECK_IN,
    SILENT_LOCAL_ALERT, NOTIFY_CONTACTS, MANUAL_SOS
}
```

Mapping into the existing `Action`/`AlertStage`, without changing either enum:

| Tier | Action | AlertStage |
| --- | --- | --- |
| LOG_ONLY | NONE | IDLE |
| AMBIENT_NUDGE | NONE | IDLE (UI-only nudge) |
| NOTIFICATION | NONE | IDLE (local notification) |
| CHECK_IN | CHECK_IN | CHECK_IN |
| SILENT_LOCAL_ALERT | SILENT_LOCAL_ALERT | SILENT_LOCAL_ALERT |
| NOTIFY_CONTACTS | NOTIFY_CONTACTS | NOTIFY_CONTACTS |
| MANUAL_SOS | MANUAL_SOS | MANUAL_SOS |

`AMBIENT_NUDGE`/`NOTIFICATION` deliberately map to `NONE`: they are advice-layer
surfaces below the alert ladder and must never touch `AlertPolicy` state. This keeps
`AlertPolicy`'s staging logic and its tests intact.

## 5. `Action` and `AlertStage` unchanged

No new members. Adding `RECOMMEND_SHARE_LOCATION` to `Action` would break exhaustive
`when` blocks and conflate "what the alert system does" with "what the user could do".
Recommendations are a separate allowlist:

```kotlin
enum class SuggestedAction {
    SHARE_LIVE_LOCATION_INTENT, NAVIGATE_TO_SAFE_PLACE, FAKE_CALL,
    SIREN, FLASH_LIGHT, CHECK_IN, DRIVING_PROMPT,
    FIRST_AID_CHECKLIST, FIRE_EVACUATION_CHECKLIST
}
```

Only `CHECK_IN` overlaps with `Action`, and it stays in both by design: the advice layer
may suggest it; `AlertPolicy` is the only thing that stages it.

## 6. Feature flags (Kotlin + YAML)

`FeatureFlag` enum gains entries, all `defaultEnabled = false`:

```kotlin
CONTEXT_V2("context_v2", false),
BASELINE("baseline", false),
RISK_ASSESSOR("risk_assessor", false),
ALERT_BUDGET("alert_budget_v1", false),
CONFORMAL("conformal_v1", false),
RECOMMENDATIONS("recommendations", false),
LLM_PHRASING("llm_phrasing", false),
MODEL_BUNDLE("model_bundle", false)
```

`FeatureFlags` gains matching `val`s. `isEnabled` is unchanged for the four legacy
modality flags. New code paths are reachable only when their flag is on; existing
behaviour with all flags false is the regression baseline.

YAML mirrors it under a new top-level `feature_flags:` map with the same keys and
`false` defaults. A Python test asserts the Kotlin enum strings and YAML keys agree
(by parsing the Kotlin source; no compilation needed).

## 7. `config/default.yaml` schema changes

### 7.1 Remove (P1.3, only after grep proves no consumer)

| Key | Current value | Evidence |
| --- | --- | --- |
| `assumed_model_size` | `"8B"` | no reader found in `modules/`, `scripts/`, `tests/` |
| `assumed_edge_compute` | `"NVIDIA Jetson Nano"` | no reader |
| `assumed_latency_ms` | `"50ms"` | no reader |
| `assumed_power_watts` | `"5W"` | no reader |
| `sensor_types.*` | thermistor, barometer, accelerometer, microphone | no reader |
| `emergency_thresholds.*` | temperature/audio noise gates | no reader; unrelated sensing model |

Keep `model_version`, `detectors`, `fusion`, `buffer`, `ambient_baselines`,
`context_tags`, `alert`, `inference_timeout_ms`, `batch_size`, `buffer_size` unless the
consumer grep says otherwise (the `context_tags` block *is* read per its own comment).

### 7.2 Add (all inert until the matching flag is on)

```yaml
feature_flags:
  context_v2: false
  baseline: false
  risk_assessor: false
  alert_budget_v1: false
  conformal_v1: false
  recommendations: false
  llm_phrasing: false
  model_bundle: false

context_v2:
  place_grid_m: 250
  dwell_min: 10
  known_other_visits: 3
  confidence_floor: 0.3

baseline:
  learning_days: 7
  hour_buckets: 24
  ewma_half_life_days: 14

risk:
  fusion_weight: 0.6
  context_weight: 0.25
  baseline_weight: 0.15
  trend_ewma_alpha: 0.3
  abstain_uncertainty: 0.55
  floors:
    - SUDDEN_IMPACT
    - FIRE_OR_SMOKE
    - MEDICAL_STILLNESS

calibration:
  conformal:
    alpha: 0.1
    min_calibration_samples: 50

alert_budget:
  window_min: 60
  max_interruptions: 2
  benefit_units:
    CHECK_IN: 1.0
    SILENT_LOCAL_ALERT: 3.0
    NOTIFY_CONTACTS: 10.0
  cost_units:
    AMBIENT_NUDGE: 0.2
    NOTIFICATION: 1.0
    CHECK_IN: 2.0

recommendations:
  place_directory: null   # operator-supplied OSM extract path; absent = no POIs
  allow_llm_phrasing: false
```

A schema test (P1.3) fails on unknown top-level keys and on keys added here without a
consumer, so the file cannot drift back into fiction.

## 8. Threshold reconciliation (D6)

Current observed values:

| Source | AUDIO | MOTION | VISION | threshold |
| --- | --- | --- | --- | --- |
| `README.md` / `config/default.yaml` | 0.40 | 0.35 | 0.25 | 0.55 |
| `modules/fusion.py` | 0.35 | 0.40 | 0.25 | 0.65 |
| `docs/ROADMAP.md` | — | — | — | 0.65 |

Proposal: `config/default.yaml` is authoritative. `modules/fusion.py` reads its defaults
from a loader that asserts equality with the YAML (`test_config_contract.py`, P1.4).
`docs/ROADMAP.md` and `README.md` copy the YAML numbers and a test asserts the doc
snippet. No silent third value.

Open item for the Phase 0 gate: which of 0.55 vs 0.65 is the intended fusion threshold.
Default chosen: keep 0.55 as the YAML value, because the YAML is the declared source of
truth and the higher 0.65 appears only in code and one doc. This is flagged in
`PROGRESS.md` item 3 and can be overridden by the operator.

## 9. Python mirror (`modules/modality_types.py`)

`ModalityScore` is unchanged; the new concepts get separate dataclasses so existing
tests and the legacy pipeline are untouched:

```python
# modules/situation_types.py (new)
from dataclasses import dataclass, field
from enum import Enum

class SituationType(str, Enum):
    NORMAL = "NORMAL"
    UNKNOWN = "UNKNOWN"
    WALKING_ALONE_NIGHT_UNFAMILIAR = "WALKING_ALONE_NIGHT_UNFAMILIAR"
    FOLLOWING_OR_ROUTE_DEVIATION = "FOLLOWING_OR_ROUTE_DEVIATION"
    PROLONGED_UNEXPLAINED_STOP = "PROLONGED_UNEXPLAINED_STOP"
    LOST_OR_DISORIENTED = "LOST_OR_DISORIENTED"
    UNSAFE_DRIVING = "UNSAFE_DRIVING"
    ESCALATING_CONFLICT_AUDIO = "ESCALATING_CONFLICT_AUDIO"
    MEDICAL_STILLNESS = "MEDICAL_STILLNESS"

class ModalityAvailability(str, Enum):
    AVAILABLE = "AVAILABLE"
    DISABLED_BY_USER = "DISABLED_BY_USER"
    UNAVAILABLE = "UNAVAILABLE"
    STALE = "STALE"
    DEGRADED = "DEGRADED"

@dataclass
class SensorQuality:
    score: float
    reasons: list[str] = field(default_factory=list)
    availability: ModalityAvailability = ModalityAvailability.AVAILABLE

@dataclass
class EvidenceItem:
    source: str
    description: str
    contribution: float

@dataclass
class RiskState:
    situation_type: SituationType
    risk_score: float
    trend: str                 # RISING | FLAT | FALLING
    uncertainty: float
    confidence: float
    evidence: list[EvidenceItem] = field(default_factory=list)
    modality_availability: dict[str, ModalityAvailability] = field(default_factory=dict)
    abstained: bool = False
    timestamp: float = 0.0
```

The values are the same strings as Kotlin (golden vectors assert this). Python remains
the training/simulation/evaluation implementation; the app uses the Kotlin types.

## 10. `Detection`/`ModalityScore` compatibility

No field is removed or renamed. `Detection` keeps `unknownProbability`, `top()`,
`isInformative`. `ModalityScore` keeps `score`, `confidence`, `decision`, `raw_features`,
`normalized_score`, baselines, `context_tags`. New risk/quality concepts are additive
dataclasses in both languages. This is the whole point: the perception contract is
frozen so the perception models and their golden vectors stay valid.

## 11. Golden vectors

New parity fixtures under `testing/golden/` (Kotlin-readable) and
`tests/golden/` (Python-readable) cover, at minimum:

1. log-mel of a fixed 16 kHz waveform (P2.1),
2. risk fusion of a fixed set of detections + context + baseline (P5),
3. conformal quantile on a fixed calibration set (P5),
4. situation mapping for each rule (P5).

Each fixture records the producer version and the seed. Values are generated by one
implementation and checked by the other within a stated tolerance (float 1e-4 relative
unless the doc says otherwise). No fixture is hand-filled.

## 12. Migration order

1. Add new enums/dataclasses additively; nothing consumes them yet. Suite stays green.
2. Add `FeatureFlags` entries and YAML `feature_flags` block; parity test.
3. Add `ModalityObservation` overload to `FusionEngine`; old overload delegates.
4. Land `:context`, `:baseline`, `:risk`, `:advice` behind flags.
5. Wire `:app` last; all flags off must reproduce the legacy path exactly.

Every step is independently revertible; no step rewrites an existing contract in place.
