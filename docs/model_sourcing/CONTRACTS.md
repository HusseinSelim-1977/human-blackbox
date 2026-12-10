# Contracts (Phase 0)

Source: Kotlin code on disk, read 2026-12-10. The code is the authority; any model built later must match these exactly.

## Label set (all heads)

`core/src/main/kotlin/com/humanblackbox/core/EventModels.kt:75-87`

```
EVENT_CLASSES = [FALL, SUDDEN_IMPACT, MEDICAL_DISTRESS, VERBAL_DISTRESS,
                 PHYSICAL_ASSAULT, FIRE_OR_SMOKE, NORMAL]
CLASS_COUNT = 7
CLASS_LABELS = EVENT_CLASSES
```

Every modality head emits `[1, 8]` float32: indices 0..6 in the order above, index 7 = unknown. `Detection.unknownProbability = probabilities[CLASS_COUNT]`.

There is no separate per-class calibration table in code; probabilities are the softmax of the head logits.

## audio.tflite

`ml-audio/src/main/kotlin/com/humanblackbox/mlaudio/AudioClassifier.kt`

- Input `[1, 96, 64, 1]` float32 log-mel.
- Output `[1, 8]` float32 (logits; softmax applied in Kotlin).
- Constants: `SAMPLE_RATE_HZ = 16000`, `WINDOW_SAMPLES = 15360`, `HOP_SAMPLES = 7680` (window hop, unchanged), `FRAME_COUNT = 96`, `MEL_BINS = 64`, `FRAME_SAMPLES = 160`, `FFT_SIZE = 512`.
- Asset `models/audio.tflite`, version string `audio-perch-at-v2-int8`.

### Preprocessing (fixed 2026-12-10, user-approved)

The old `logMel()` was a placeholder band filterbank with no FFT and no mel
weighting (94 of 96 frames were a constant taper). It has been replaced by a
real front end; the runtime authority is `AudioClassifier.logMel` and the
byte-for-byte Python twin is `scripts/model_sourcing/audio_features.py`
(`--selftest` asserts 1 kHz peaks at band 22, silence floors at `ln(1e-8)`).

1. 15,360 samples → 96 contiguous 10 ms frames (160 samples, no overlap).
2. Periodic Hann window, zero-pad to a 512-point FFT.
3. Power `|X|² / 512`, bins 0..256.
4. 64 triangular HTK-mel filters over 0..8,000 Hz.
5. `ln(max(energy, 1e-8))`, row-major `[96, 64]`, packed as `[1, 96, 64, 1]`.

Any audio head must be trained on `audio_features.log_mel`, not on a different
mel convention.

## motion.tflite

`ml-motion/src/main/kotlin/com/humanblackbox/mlmotion/MotionClassifier.kt`

- Input `[1, 32, 9]` float32 (line 36-41).
- Output `[1, 8]` float32.
- Constants (lines 86-91): `SAMPLE_RATE_HZ = 100`, `WINDOW_STEPS = 32`, `FEATURES = 9`, `ALPHA = 0.8` (gravity low-pass), clip to `[-32, 32]`.
- Feature layout per timestep (`encodeWindow`, lines 54-73): `[ax, ay, az, gx, gy, gz, |a|, |g|, |a| - |gravity_lp|]` where `a = accel - gravity_lp` (linear acceleration), `g` = gyro, `|a| = sqrt(ax²+ay²+az²)`, `|g| = sqrt(gx²+gy²+gz²)`.
- Asset `models/motion.tflite`, version `motion-tcn-gru-attn-v2-int8`.

Python parity must reproduce the exact sequential low-pass (state carried across the 32 steps) and the clip.

## vision_detector.tflite

`ml-vision/src/main/kotlin/com/humanblackbox/mlvision/VisionClassifier.kt`

- Input `[1, 320, 320, 3]` float32 RGB in `[0,1]` (`normalise`, lines 67-77: ARGB → R,G,B / 255).
- Output `[1, 20, 6]` float32 (line 47).
- Constants: `INPUT_SIZE = 320`, `MAX_BOXES = 20`.
- **The detector output is not consumed**: `boxes` is allocated, passed to `detector.run`, and then never read. Only pose keypoints feed the temporal head. Column order therefore cannot be verified from code and must be documented as `[x1, y1, x2, y2, score, class]` by convention (state this in the manifest).

## vision_pose.tflite

- Input `[1, 320, 320, 3]` float32 RGB `[0,1]` (same `rgb` array reused).
- Output `[1, 51]` float32 = 17 keypoints × `(x, y, score)` (line 48).
- `KEYPOINTS = 17` (COCO-17 order implied; the app consumes indices 0,5,6,7,11,12 as head/shoulders/wrists/hips).

## vision_temporal.tflite

- Input `[1, 10, 46]` float32: a 10-frame window of the per-frame feature vector, oldest frame first. Each frame vector is 17 smoothed `(x, y)` pairs (34 values, score dropped), then 12 `|delta|` values for keypoints `[0, 5, 6, 7, 11, 12]` — head, shoulders, elbows, hips — x and y.
- Output `[1, 8]` float32.
- Features (`temporalFeatures`, lines 88-108): per-element exponential smoothing `s = 0.65*s + 0.35*raw` (the index expression simplifies to `raw[i]`), then `|s[k] - previous[k]|` for the six delta keypoints.
- Window (`windowOf`, lines 116-129): ring buffer of the last `WINDOW = 10` feature vectors. Until the buffer fills, the front of the window repeats the earliest vector; at a sequence start the first vector therefore fills all preceding slots.
- `SMOOTHING = 0.65`, `WINDOW = 10`, `FEATURE_DIM = 46`.
- State arrays `smoothed` / `previous` are `KEYPOINTS * 3` = **51**, because the smoothing loop covers x, y and score and the coordinate/delta reads reach index 49 (fixed 2026-12-10; they were wrongly `KEYPOINTS * 2` = 34 and would throw on every vision inference).
- Contract history: the code originally allocated `17*2 + 6` = 40 output slots while writing 46 values, and the docs said `[1,40]`. The user approved fixing the app to 46 on 2026-12-10. On the same day the user approved the windowed `[1,10,46]` contract after the frame-level `[1,46]` head failed the sequence gate.

## fusion.tflite

`ml-fusion/src/main/kotlin/com/humanblackbox/mlfusion/FusionEngine.kt`

- Input `[1, 8, 27]` float32 (lines 47-66).
- Per tick, for each modality in `[AUDIO, MOTION, VISION]`: 7 class probabilities + unknown (8), then `presence = present/3`, `mean top confidence`, `informative = informativeCount/3`. Missing modality contributes eight zeros.
- Output `[1, 11]`: `[0]` emergency probability, `[1..7]` seven type probabilities, `[8..10]` audio/motion/vision contributions (lines 67-76).
- `HISTORY_TICKS = 8`, `FEATURES = 27`, `OUTPUT_SIZE = 11` (lines 156-161).
- Default thresholds: `emergencyThreshold = 0.72`, `cancelThreshold = 0.40`, `hysteresisTicks = 3`; `manualSos()` bypasses models (lines 40-46, 110-117).

## Loader / fallback behavior

`localruntime/src/main/kotlin/com/humanblackbox/localruntime/LocalModelLoader.kt`

- Audio, motion, fusion are independently optional; a missing asset → `HEURISTIC_FALLBACK` (lines 81-93, 120-126).
- Vision is all-or-nothing: any missing file in the trio → fallback for all three (lines 94-118).
- A present but unloadable asset → `LOAD_FAILED` (lines 169-190); `AudioClassifier.fromAsset` catches `IOException`/`RuntimeException` and returns null.
- Paths: `models/{audio,motion,vision_detector,vision_pose,vision_temporal,fusion}.tflite` (lines 13-20).
- `hasAsset` uses `context.assets.list(dir).contains(file)` (lines 193-198).

## Packaging note (applied)

`app/build.gradle.kts` now declares `androidResources { noCompress += "tflite" }`. The loaders use `context.assets.openFd(...)` and memory-map the descriptor; without this, compressed assets cannot be opened that way and the load would silently fall back. This is the only build-script change made for model integration; it still needs an operator build to confirm.
