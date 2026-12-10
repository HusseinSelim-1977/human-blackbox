# Model Sourcing — Progress

Updated: 2026-12-10 (Phase 2: motion + vision trio installed; audio/fusion blocked)

## Current phase

**Phase 2 — training/installation.** `motion.tflite` is trained on real IPqM-Fall data, passes its gate, and is **installed**. The **vision trio is also installed**: SSD MobileNet V2 FPNLite detector + MoveNet Lightning pose + a windowed `[1,10,46]` temporal head trained on UR Fall, which passed the group-5 sequence gate at 5/10/15 fps after phase augmentation and multi-rate training. The audio front end is fixed (real FFT + mel), but no audio model can be trained until a permissively licensed labeled audio set is chosen. Fusion stays heuristic because no real synchronized multimodal labeled data exists.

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
- `app/src/main/assets/models/` holds `motion.tflite` (258,672 B, sha256 `641273015a9c4c9802a39dd8a642cb332f77e6e0d8ee86109457509021ad7450`), `vision_detector.tflite` (12,318,748 B, sha256 `e3a24dc3c650cd3f4b0d11929819924956a9016aa3062d3e5f614dac403dcf24`), `vision_pose.tflite` (9,424,784 B, sha256 `71f0d0a430741d11ff03094b836c9b9d657ca5729e9102cb8d3e8780ab432236`) and `vision_temporal.tflite` (71,136 B, sha256 `d453b5943d9e7208582d774585baa3e50dd3bd50dc3f5ad3a4b8b14142a55a91`); `audio.tflite` and `fusion.tflite` are absent.
- `scripts/model_sourcing/` exists: `extract_ipqm.py`, `train_motion.py`, `audio_features.py`, `extract_urfall.py`, `train_temporal.py`.
- `scripts/python/train_all.py` is the refusal stub: `MODELS=("audio","motion","vision","fusion","personalization")`; every `train_*()` calls `_refuse()`.
- `check_local_models.py --asset-base app/src/main/assets` → **4/6** present (audio and fusion MISSING); `--require-all` would exit 1 on the two intentionally absent slots.
- App runtime: **`org.tensorflow:tensorflow-lite:2.16.1`** (ml-audio/motion/vision/fusion). Gradle **8.7**, Kotlin **2.0.20**, `minSdk = 29`, `jvmTarget = 17`. No `gradle-wrapper.jar` in repo. Android SDK at `~/Android/Sdk` (platforms/build-tools present; versions to be recorded in MACHINE_INVENTORY.md).
- Labels (code authority, `core/.../EventModels.kt:75-87`): `EVENT_CLASSES = [FALL, SUDDEN_IMPACT, MEDICAL_DISTRESS, VERBAL_DISTRESS, PHYSICAL_ASSAULT, FIRE_OR_SMOKE, NORMAL]`; `CLASS_COUNT = 7`; heads emit `[1, 8]` (7 classes + UNKNOWN as last logit).

## Target contracts (confirmed against Kotlin this session; code wins)

| Slot | Input | Output | Notes |
|---|---|---|---|
| `audio.tflite` | `[1,96,64,1]` float32 log-mel | `[1,8]` float32 | 16 kHz, 960 ms, `FRAME_COUNT=96`, `MEL_BINS=64`; real FFT/mel front end fixed (see CONTRACTS.md) |
| `motion.tflite` | `[1,32,9]` float32 | `[1,8]` float32 | 100 Hz, 320 ms; lin-acc xyz, gyro xyz, \|a\|, \|g\|, gravity-removed \|a\| |
| `vision_detector.tflite` | `[1,320,320,3]` float32 RGB [0,1] | `[1,20,6]` | up to 20 boxes post-NMS |
| `vision_pose.tflite` | `[1,320,320,3]` float32 RGB | `[1,51]` | COCO-17 × (x, y, score) |
| `vision_temporal.tflite` | `[1,10,46]` float32 | `[1,8]` float32 | 10-frame window; per frame 17×2 smoothed xy + 12 transition deltas (6 keypoints) |
| `fusion.tflite` | `[1,8,27]` float32 | `[1,11]` float32 | 8 ticks × 27; output emergency + 7 probs + 3 contributions |

Fallbacks: audio, motion, fusion independently optional; vision trio all-or-nothing (`LocalModelLoader`).

## Per-model status

| Slot | Tier | Status | Notes |
|---|---|---|---|
| audio | — | **PREPROC FIXED; NO MODEL** | Real FFT/mel front end implemented (`AudioClassifier.logMel`, `audio_features.py`). No audio model is installed; the remaining blocker is a permissively licensed labeled audio set. |
| motion | C | **INSTALLED** | IPqM-Fall (`10.5281/zenodo.24654271`, CC BY-4.0). TCN→GRU→attention trained on chest-phone accel/gyro, 50→100 Hz, exact `encodeWindow` parity. Held-out test subjects ID13–15: F1 0.895, recall 0.836, FPR 0.005, accuracy 0.972; TFLite/Keras max logit delta 3.8e-6. sha256 `6412730…`. |
| vision_detector | **B** | **INSTALLED** | `vision_detector.tflite` — SSD MobileNet V2 FPNLite 320 (Apache-2.0) wrapped to `[1,320,320,3]→[1,20,6]`. sha256 `e3a24dc3…`, 12,318,748 B. |
| vision_pose | **B** | **INSTALLED** | `vision_pose.tflite` — MoveNet Lightning (Apache-2.0) wrapped to `[1,320,320,3]→[1,51]`. sha256 `71f0d0a4…`, 9,424,784 B. |
| vision_temporal | C | **INSTALLED** | Windowed `[1,10,46]→[1,8]` head trained on real UR Fall keypoints (CC BY-NC-SA 4.0, research use approved). Phase-augmented, multi-rate (5/10/15 fps) training; test group 5: 6/6 falls at 10 fps, 5/6 at 5 and 15 fps, 0/5 ADL false alarms at 5/10 fps and 1/5 at 15 fps; AUC 0.988/0.985/0.970. Gate PASS, TFLite/Keras delta 3.8e-6. sha256 `d453b594…`, 71,136 B. See "Vision temporal findings". |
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

## Vision temporal findings (2026-12-10)

Reproduction: `/tmp/urfall/temporal.npz` from `extract_urfall.py` (downloads the 70 official preview mp4s + the two official annotation CSVs to `/tmp`; nothing committed). Features are the app-exact 46-dim vector. Experiment scripts live in `/tmp`; `train_temporal.py` is the reusable trainer.

### Data and labels

- 11,544 labelled frames, 46 features. Event labels: **1,803 FALL / 9,741 NORMAL**. Raw posture column: `-1` 7,452, `0` (falling) 1,719, `1` (lying) 2,373.
- Official CSV column 3 is **posture**: `-1` not lying, `0` falling, `1` lying. Fall sequences: `-1` → NORMAL, `0/1` → FALL. ADL sequences: every frame NORMAL, including voluntary lying (`1`, 1,470 frames).
- Groups by recording session/person: fit 1–3, tune 4, test 5 (never used for fit or threshold).
- Event semantics used for training: FALL = a posture-`0` frame inside a `fall-*` sequence; voluntary ADL lie-downs are hard negatives; post-fall lying (posture `1`) is outside the training mask and scored as a false-fire rate.

### Pose quality is the limiting factor

MoveNet mean keypoint confidence on the RGB half:

| frames | mean | 10th pct | mean < 0.3 |
|---|---|---|---|
| fall, posture -1 | 0.517 | 0.413 | 1% |
| fall, posture 0 (falling) | 0.425 | 0.295 | 10% |
| fall, posture 1 (lying) | 0.262 | 0.160 | 72% |
| ADL, posture -1 | 0.418 | 0.202 | 19% |
| ADL, posture 1 (voluntary lying) | 0.236 | 0.157 | 85% |

- Detector-guided person crop lifts a standing frame from 0.63 to 0.88 max confidence, but lying frames stay at 0.23–0.48. MoveNet Thunder, 90°/180°/270° rotations and full-resolution official PNGs (640×480) do not fix prone poses. Full-frame detector boxes are therefore not the missing piece.

### Evaluation bug found and fixed (experiment only)

- Training uses `0=NORMAL, 1=FALL`, but the first evaluator/export read output column 0 as FALL. Every earlier "FAIL" metric was `P(NORMAL)` scored as `P(FALL)`. Corrected: `p_fall = softmax(logits)[:, 1]`; export must map column 1 → FALL slot and column 0 → NORMAL slot.
- The app's `VisionClassifier` also allocated `smoothed`/`previous` as `KEYPOINTS * 2` = 34 while indexing up to 49. Fixed to `KEYPOINTS * 3` = 51 (same approval as the 46-slot output fix; without it every vision inference throws).

### Frame-level head (rejected)

10 fps, torso-canonicalised features (app default rate; frames subsampled 3:1):

| head | tune AUC | test AUC | test at tune-selected threshold |
|---|---|---|---|
| frame `[1,46]` | 0.771 | 0.898 | 3/6 fall sequences, 2/5 ADL false alarms (t = 0.99) |
| window `[1,10,46]` (early prototype) | 0.779 | 0.948 | 6/6 fall sequences, 0/5 ADL false alarms (t = 0.95) |
| window `[1,15,46]` | 0.758 | 0.945 | 3/6 fall sequences, 0/5 ADL false alarms (t = 0.99) |
| window `[1,10,46]`, bbox | 0.829 | 0.959 | 3/6 fall sequences, 0/5 ADL false alarms (t = 0.99) |

- Frame-level `[1,46]` cannot meet a gate that requires both fall recall and no voluntary-lying false alarms, because voluntary lying and post-fall lying are the same single-frame posture. The app was changed to a `[1,10,46]` ring-buffer contract with the operator's approval on 2026-12-10.

### Final windowed head (installed)

`train_temporal.py`: `Conv1D(48,3)→Conv1D(48,3)→GlobalMaxPool→Dense(32)→Dropout(0.2)→Dense(2)`; torso canonicalisation and standardisation run inside the exported graph, so the app feeds raw 46-dim features. Training uses every sampling phase of each stride (5/10/15 fps = strides 6/3/2), equal total weight per frame rate, 80 epochs, seeds 1–5, threshold selected on group-4 tune at 10 fps.

| test group 5 | fall recall | ADL false alarms | window AUC | lying fire rate |
|---|---|---|---|---|
| 5 fps | 5/6 | 0/5 | 0.988 | 0.173 |
| 10 fps (reference) | 6/6 | 0/5 | 0.985 | 0.184 |
| 15 fps | 5/6 | 1/5 | 0.970 | 0.148 |

- Gate: `tune_zero_adl`, reference recall ≥5/6, reference ADL = 0, other-rate recall ≥4/6, other-rate ADL ≤1, ops clean, TFLite/Keras parity <1e-3 → **PASS**.
- TFLite export: `[1,10,46]→[1,8]` f32, `TFLITE_BUILTINS` only (no `WHILE`/`READ_VARIABLE`); max logit delta 3.8e-6.
- The tune split still detects only 3/6 falls at the selected threshold while test detects 6/6. Group 4 has six falls and six ADLs, so selection is noisy; report the test numbers as a single held-out split, not a guarantee.
- Installed: `app/src/main/assets/models/vision_temporal.tflite`, 71,136 B, sha256 `d453b5943d9e7208582d774585baa3e50dd3bd50dc3f5ad3a4b8b14142a55a91`.
- Report: `/tmp/urfall/temporal_report_multi.json` (ephemeral; numbers copied here). Reproduction command:
  ```bash
  /tmp/venv-tf/bin/python scripts/model_sourcing/train_temporal.py \
      --epochs 80 --fps 5 10 15 --seeds 1 2 3 4 5 \
      --out-model /tmp/urfall/vision_temporal_multi.tflite \
      --report /tmp/urfall/temporal_report_multi.json
  ```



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
- **Fusion**: no real synchronized audio+motion+vision labeled corpus exists in hand; a learned model stays blocked and the heuristic remains active.

## Next exact step

- **Audio**: choose a permissively licensed labeled audio set (or obtain explicit operator approval for a research/NC set) before training `audio.tflite`.
- **Fusion**: only pursue a learned fusion model if real, synchronized multimodal labeled data becomes available.
- **Vision**: installed and gated; no further work required unless the operator wants a re-train or a different fps policy.
