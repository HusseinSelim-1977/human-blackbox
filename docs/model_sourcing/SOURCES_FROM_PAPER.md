# Artifacts From the Reference Paper (Phase P)

Recorded 2026-12-10. Every fact below was fetched or inspected this session.

## The paper

| Field | Value | Source |
|---|---|---|
| Title | *Human BlackBox: An Edge AI-based Real-Time Emergency Detection System* | Crossref `10.1109/icicnis66685.2025.11315541` |
| Authors | James J. Koduppanapolackal, Neo Joseph Rozario, Mahalakshmi P. | Crossref |
| Venue | 2025 6th International Conference on IoT Based Control Networks and Intelligent Systems (ICICNIS) | Crossref |
| Published | 2025-12-15 | Crossref |
| Publisher / DOI | IEEE / `10.1109/icicnis66685.2025.11315541` | Crossref |
| Access | **Closed** — OpenAlex `oa_status: closed`, `is_oa: false`, no repository full text | OpenAlex `doi:10.1109/icicnis66685.2025.11315541` |

Abstract (OpenAlex inverted index, reconstructed verbatim):

> The Human BlackBox project introduces an AI-powered, smartphone-based system designed to autonomously detect emergencies and provide real-time alerts without relying on external hardware. Utilizing built-in sensors such as the microphone, camera, accelerometer, and gyroscope, the system continuously monitors the user's environment to identify critical situations including falls, crashes, and distress events. It employs lightweight, on-device deep learning models **YAMNet for audio classification, LSTM for motion sequence analysis, and YOLOv8 for visual posture detection** optimized for edge performance using **TensorFlow Lite**. Upon identifying an emergency, the Human BlackBox captures the preceding 60 seconds of multi-sensor data, securely stores it, and transmits automated notifications to pre-registered emergency contacts through **Firebase Cloud Messaging**. … low-connectivity …

Paper-level implications for this project (recorded, not decided here):

- Audio = **YAMNet** (521-class AudioSet backbone), not the app's 7-class head.
- Motion = **LSTM**, not the app's TCN→GRU→attention.
- Vision = **YOLOv8** posture detection only — the paper names no separate detector/pose/temporal trio.
- Fusion = **not described as a learned model** in the abstract (sensor fusion is procedural). No fusion network is named.
- Deployment = **TFLite**.

## Artifact hunt

### GitHub search (live, 2026-12-10)

| Query | Total | Relevant hits |
|---|---|---|
| `"Human BlackBox"` | 4 | `jamezjk/HUMAN-BLACKBOX`, plus 3 unrelated |
| `HumanBlackBox` | 2 | `logancai/HumanBlackBox`, `logancai/HumanBlackBoxAndroid` (unrelated author) |
| `"Koduppanapolackal"` | 0 | — |
| `human-blackbox emergency` | 0 | — |
| `"human blackbox" emergency detection` | 0 | — |

### `jamezjk/HUMAN-BLACKBOX` (the likely author repo)

Owner `jamezjk`; description "Human Black Box – AI-Powered Life Logger & Crash Recorder"; created 2025-02-27, pushed 2026-03-06; **no license** (GitHub `license: null`); 27 KB.

Full tree (10 blobs):

```
README.md  app.py  app.spec  convert.py  early.py  main.py  sound_detection.py
models/yamnet_model.py  utils/{alert,audio_utils,logging}.py
data/yamnet_class_map.csv  yamnet_class_map.csv
sound_detection.h5
```

Findings:

- **`convert.py` writes a dummy model**:
  `tf.keras.Sequential([tf.keras.layers.Dense(1, input_shape=(1,))]).save(... sound_detection.h5)`.
- **`sound_detection.h5` (13,432 bytes, sha256 `4aa3cc1e85ba87dac187e533f76e122e0c5b2119abac0b407768ae5e77592607`) is that dummy**: h5py shows only `model_weights/dense/sequential/dense/{kernel (1,1), bias (1,)}`. It is not a trained classifier.
- Audio code calls **TF-Hub `https://tfhub.dev/google/yamnet/1`** directly and thresholds 16 class-map names (`gunshot`, `Scream`, `Glass breaking`, `Car crash`, …) at >0.6. No custom head, no dataset, no training loop.
- **No motion, vision, detector, pose, temporal, or fusion weights or training code** in the repo.
- No dataset, no evaluation, no checksum/README for any model.

### Other `human-blackbox` repos

- `toromo97-crypto/human-blackbox` — 2 HTML files, unrelated.
- `HusseinSelim-1977/human-blackbox` — a copy of **this** Android repo (same `.gradle/`, same `app/src/main/kotlin/com/humanblackbox/...` tree), not a paper artifact.
- `logancai/HumanBlackBox*` — different author, unrelated project.

## Conclusion (Phase P)

1. **No trained model weights were released with the paper.** The only weight file in the author repo is a `Dense(1)` dummy produced by `convert.py`.
2. **No license** on the author repo, so even the code/`h5` may not be reused or bundled.
3. The paper's own stack is YAMNet (audio) + LSTM (motion) + YOLOv8 (vision) + TFLite, with procedural fusion.
4. Therefore every app slot must be sourced independently against the app contract; the paper cannot supply artifacts. Vision still cannot use YOLOv8 without an explicit AGPL decision (HARD RULE 4 / X3).

## Implication for the solution ladder

| Slot | Paper says | Released artifact? | This project's route |
|---|---|---|---|
| audio | YAMNet | No (TF-Hub code only, no license, dummy h5) | Tier A/B on official YAMNet TFLite + own mapping, or Tier E |
| motion | LSTM | No | Tier C on real labeled IMU data (license decision pending) |
| vision_detector | YOLOv8 | No | Permissive detector conversion; AGPL needs approval |
| vision_pose | not named | No | Official MoveNet/MediaPipe pose (permissive) |
| vision_temporal | not named | No | Tier C on real labeled keypoints |
| fusion | procedural | No | Paper is rule-based → learned TFLite is Tier D, needs approval |
