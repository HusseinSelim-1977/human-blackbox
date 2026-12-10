# Model Sourcing — Progress

Updated: 2026-12-10 (Phase 2 in progress)

## Current phase

**Phase 2 — training/installation.** `motion.tflite` is trained on real IPqM-Fall data, passes its gate, and is **installed**. The audio front end is fixed (real FFT + mel), but no audio model can be trained until a permissively licensed labeled audio set is chosen. `vision_detector` and `vision_pose` are built and staged in `/tmp/models/` but not installed, because the trio is all-or-nothing and `vision_temporal` does not exist yet. UR Fall research use was approved, so temporal extraction can start.

## HARD RULES (verbatim, do not weaken)

1. No fake models: never ship a random, hand-weighted, or untrained graph as a model. No placeholder `.tflite`.
2. Never invent URLs, checksums, licenses, metrics, shapes, dataset contents, labels, or claims about what the paper's authors released. Every fact comes from something fetched or inspected this session.
3. Sources: first-party or well-established only.
4. License-check every artifact (weights, datasets, code), INCLUDING ones already on the machine. Copyleft (AGPL/GPL, incl. Ultralytics YOLOv8/YOLO11) is not bundled without an explicit user decision. Non-commercial/research-only datasets are flagged; raw dataset files are never committed to the repo or bundled in the app.
5. The app contract is fixed. Adapt the MODEL to the app. Genuine app bugs are reported, not silently fixed.
6. Never claim accuracy not measured. Paper numbers and model-card numbers are labeled "claimed/published" with source. Project accuracy is "unmeasured" unless evaluated on real labeled data matching deployment.
7. Never use synthetic data as ground truth for an installed model.
8. Do not modify unrelated code, formatting, dependencies, or Gradle config beyond what integration needs.
9. Vision trio: install all three or none.
10. Use Write for text files; throwaway scripts in `/tmp`; reusable scripts in `scripts/model_sourcing/`.
11. The paper is a guide, not an authority over the app; conflicts follow X1–X5.
12. Installed ≠ verified. Identify provenance by hash and metadata. If provenance cannot be established, label `UNVERIFIED-PROVENANCE` and do not install.
13. Context/budget saving never justifies skipping a check, shortening verification, or weakening any rule above.

Also: never edit, bypass, or un-stub `scripts/python/train_all.py`. User commits the tree; do not commit.

## Session budget rules (condensed)

- Persist every fact that must survive to `docs/model_sourcing/`; after compression re-read this file and the HARD RULES.
- Small outputs by default (`head`/`tail`/`grep`/counts); large logs to files, read only relevant lines.
- Compress at phase boundaries / after large outputs / when context is large. Never compress ranges containing pending decisions, HARD RULES, label lists, checksums, license verdicts unless already saved here. Never end a turn merely because compression ran.
- If near a limit: stop starting new work, write complete PROGRESS.md with the exact next command, report where stopped.

## Verified on-disk facts (re-checked 2026-12-10)

- Python **3.14.10** (`/usr/bin/python3`). System interpreter has **numpy 2.5.5 only**. A dedicated conversion venv `/tmp/venv-tf` has **tensorflow 2.22.0** (verified `import tensorflow`). `~/ComfyUI/venv` has torch 2.14.1, torchvision 0.29.1, onnx, onnxruntime, scipy, opencv, flatbuffers.
- Disk `/home`: 295G total, 263G used, **17G free** (94%).
- CPU: 16 threads. OS: Linux 7.3.7-arch1-1 x86_64.
- `app/src/main/assets/models/` holds `motion.tflite` (258,672 B, sha256 `641273015a9c4c9802a39dd8a642cb332f77e6e0d8ee86109457509021ad7450`); the other five slots are absent.
- `scripts/model_sourcing/` exists: `extract_ipqm.py`, `train_motion.py`, `audio_features.py`.
- `scripts/python/train_all.py` is the refusal stub: `MODELS=("audio","motion","vision","fusion","personalization")`; every `train_*()` calls `_refuse()`.
- `check_local_models.py --asset-base app/src/main/assets --require-all` → all six MISSING, `0/6`, **exit 1**.
- App runtime: **`org.tensorflow:tensorflow-lite:2.16.1`** (ml-audio/motion/vision/fusion). Gradle **8.7**, Kotlin **2.0.20**, `minSdk = 29`, `jvmTarget = 17`. No `gradle-wrapper.jar` in repo. Android SDK at `~/Android/Sdk` (platforms/build-tools present; versions to be recorded in MACHINE_INVENTORY.md).
- Labels (code authority, `core/.../EventModels.kt:75-87`): `EVENT_CLASSES = [FALL, SUDDEN_IMPACT, MEDICAL_DISTRESS, VERBAL_DISTRESS, PHYSICAL_ASSAULT, FIRE_OR_SMOKE, NORMAL]`; `CLASS_COUNT = 7`; heads emit `[1, 8]` (7 classes + UNKNOWN as last logit).

## Target contracts (confirmed against Kotlin this session; code wins)

| Slot | Input | Output | Notes |
|---|---|---|---|
| `audio.tflite` | `[1,96,64,1]` float32 log-mel | `[1,8]` float32 | 16 kHz, 960 ms, `FRAME_COUNT=96`, `MEL_BINS=64`; real FFT/mel front end fixed (see CONTRACTS.md) |
| `motion.tflite` | `[1,32,9]` float32 | `[1,8]` float32 | 100 Hz, 320 ms; lin-acc xyz, gyro xyz, \|a\|, \|g\|, gravity-removed \|a\| |
| `vision_detector.tflite` | `[1,320,320,3]` float32 RGB [0,1] | `[1,20,6]` | up to 20 boxes post-NMS |
| `vision_pose.tflite` | `[1,320,320,3]` float32 RGB | `[1,51]` | COCO-17 × (x, y, score) |
| `vision_temporal.tflite` | `[1,40]` float32 | `[1,8]` float32 | 17×2 smoothed xy + 6 transition deltas |
| `fusion.tflite` | `[1,8,27]` float32 | `[1,11]` float32 | 8 ticks × 27; output emergency + 7 probs + 3 contributions |

Fallbacks: audio, motion, fusion independently optional; vision trio all-or-nothing (`LocalModelLoader`).

## Per-model status

| Slot | Tier | Status | Notes |
|---|---|---|---|
| audio | — | **PREPROC FIXED; NO MODEL** | Real FFT/mel front end implemented (`AudioClassifier.logMel`, `audio_features.py`). No audio model is installed; the remaining blocker is a permissively licensed labeled audio set. |
| motion | C | **INSTALLED** | IPqM-Fall (`10.5281/zenodo.24654271`, CC BY-4.0). TCN→GRU→attention trained on chest-phone accel/gyro, 50→100 Hz, exact `encodeWindow` parity. Held-out test subjects ID13–15: F1 0.895, recall 0.836, FPR 0.005, accuracy 0.972; TFLite/Keras max logit delta 3.8e-6. sha256 `6412730…`. |
| vision_detector | **B** | **BUILT** | `vision_detector.tflite` — SSD MobileNet V2 FPNLite 320 (Apache-2.0) wrapped to `[1,320,320,3]→[1,20,6]`. sha256 `e3a24dc3…`. Not installed (trio rule). |
| vision_pose | **B** | **BUILT** | `pose_wrapped.tflite` — MoveNet Lightning (Apache-2.0) wrapped to `[1,320,320,3]→[1,51]`. sha256 `71f0d0a4…`. Not installed (trio rule). |
| vision_temporal | C | **NEXT** | UR Fall research use approved (CC BY-NC-SA 4.0). Need to extract real COCO-17 keypoint sequences with MoveNet and train `[1,40]→[1,8]`; no raw dataset committed. |
| fusion | D/E | **HEURISTIC ACTIVE** | Paper fusion is procedural. User rejected synthetic/unrealistic fusion traces, so a learned fusion model remains blocked until real synchronized multimodal labeled data exists. |

## Phase P + Phase 1 findings (2026-12-10)

- Reference paper: *Human BlackBox: An Edge AI-based Real-Time Emergency Detection System*, Koduppanapolackal, Joseph Rozario, Mahalakshmi P., ICICNIS 2025, DOI `10.1109/icicnis66685.2025.11315541`; **closed access**, abstract names YAMNet + LSTM + YOLOv8 + TFLite + Firebase.
- Author repo `jamezjk/HUMAN-BLACKBOX`: **no license**, only weight file is a `Dense(1)` dummy written by `convert.py` (sha256 `4aa3cc1e…`). No motion/vision/fusion artifacts. Details in `SOURCES_FROM_PAPER.md`.
- Detector route resolved with a permissive model: SSD MobileNet V2 FPNLite 320 (Apache-2.0) wrapped to the app contract (Tier B).
- Pose route resolved: MoveNet Lightning wrapped to `[1,51]` (Tier B).
- Selection tables and X1–X5 in `SELECTION.md`.
- Motion unblocked by **IPqM-Fall** (Zenodo `10.5281/zenodo.24654271`): CC BY-4.0, 15 subjects, ~10 h, chest-phone + 2 wrist watches, 3-axis accel + 3-axis gyro, common **50 Hz** grid, per-recording labels. Prepared parquet set downloaded to `/tmp/ipqm/IPqM-Fall/` (15 `ID*.parquet`, `recordings*.csv`, `windows_2s_1s.csv`). App runs at 100 Hz with `ALPHA=0.8` and state reset per 32-step window, so training features must resample 50→100 Hz and replicate `encodeWindow` exactly.

## Phase 2 training result (motion)

Reproduction:

```bash
/tmp/venv-tf/bin/python scripts/model_sourcing/extract_ipqm.py \
    --data /tmp/ipqm/IPqM-Fall --out /tmp/ipqm/motion.npz
CUDA_VISIBLE_DEVICES='' /tmp/venv-tf/bin/python scripts/model_sourcing/train_motion.py \
    --data /tmp/ipqm/motion.npz --epochs 60 --batch 256 \
    --out-model /tmp/ipqm/motion.tflite --install
```

- Windows: 32 steps × 9 features, `ALPHA=0.8`, clip ±32, state reset per window.
- Labels: `fall-*` → FALL (0), all non-fall intervals → NORMAL (1); indices 1–5 and 7 pinned to `-30`.
- Split: fit ID1–ID10, tune threshold ID11–ID12, test ID13–ID15 (no subject overlap).
- Threshold 0.95 chosen on tune subjects under FPR ≤ 0.10.
- Test: F1 **0.895**, recall **0.836**, FPR **0.005**, accuracy **0.972**; per-subject recall 0.819 / 0.933 / 0.758.
- Graph: `TFLITE_BUILTINS` only, no `WHILE`/`READ_VARIABLE`; input `[1,32,9]` f32, output `[1,8]` f32.
- Installed: `app/src/main/assets/models/motion.tflite`, 258,672 B, sha256 `641273015a9c4c9802a39dd8a642cb332f77e6e0d8ee86109457509021ad7450`.
- Full report: `/tmp/ipqm/motion_report.json` (ephemeral; numbers copied here).

## Decisions recorded from the user (2026-12-10)

- **Audio**: fix the Kotlin `logMel` — done. No audio model yet; a permissively licensed labeled set is still needed.
- **Motion**: `fall→FALL`, `non-fall→NORMAL`, other 5 classes abstain (masked `-30`). Done and installed.
- **Detector**: user approved both options; the permissive SSD MobileNet (Apache-2.0) was selected to avoid AGPL. Explicit approval for AGPL YOLO is on record if needed later.
- **Fusion**: keep the heuristic active **and** pursue a learned model (option 3) only from real, synchronized multimodal labeled data — no synthetic or unrealistic fusion traces.
- **Temporal**: UR Fall (`CC BY-NC-SA 4.0`) approved for research use; no raw dataset committed.
- **X1**: app TCN→GRU→attention retained.
- **X2**: float32 tensor I/O retained; weights unquantized (motion artifact is 258 KB anyway).
- **X3**: permissive detector selected (AGPL also approved but not used).
- **X4**: heuristic fallback active; learned fusion blocked on real data.
- **X5**: app trio retained.

## Remaining blockers

- **Audio model**: need a permissively licensed labeled sound set matching the 7 classes (ESC-50 is CC BY-NC 3.0; FSD50K is ~40 GB vs 17 GB free).
- **Vision temporal**: run the approved UR Fall pipeline; vision trio stays uninstalled until it passes.
- **Fusion**: no real synchronized audio+motion+vision labeled corpus exists in hand.

## Next exact step

Build the UR Fall keypoint pipeline: download approved sequences, run the staged MoveNet `[1,320,320,3]→[1,51]`, build `[1,40]` features with exact `temporalFeatures` parity (`SMOOTHING=0.65`, deltas for keypoints `[0,5,6,7,11,12]`), train `[1,40]→[1,8]` FALL vs NORMAL with abstention, evaluate subject-wise, and install the trio only if all three pass.
