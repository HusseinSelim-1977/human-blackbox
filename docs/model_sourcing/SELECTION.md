# Model Selection (Phase 1)

Recorded 2026-12-10. Contract authority: `CONTRACTS.md`. License verdicts below were fetched or read this session; source URL shown.

## Solution ladder (from the task spec)

- **Tier A** — exact pretrained TFLite that already matches the app contract.
- **Tier B** — deterministic wrapper around an official pretrained model (re-export / reshape / reorder), no retraining.
- **Tier C** — pretrained backbone + small head trained on real labeled data.
- **Tier D** — synthetic supervision, **prepare only, never install without approval**.
- **Tier E** — no model; heuristic fallback (already implemented in `localruntime`).

## Candidate matrix

| Slot | Candidate | Origin / license | Contract fit | Tier | Verdict |
|---|---|---|---|---|---|
| audio | YAMNet TFLite | Kaggle `google/yamnet` mirror of TF-Hub `google/yamnet/1`; **Apache-2.0** (tensorflow.org/hub/tutorials/yamnet) | `[15600] f32 waveform → [1,521]`; app needs `[1,96,64,1]` log-mel | — | **Not usable as-is**: wrong input modality; would need a new head trained on real data |
| audio | ESC-50 (data) | `karolpiczak/ESC-50` LICENSE; **CC BY-NC 3.0** | n/a | C | **Blocked**: non-commercial |
| motion | **IPqM-Fall** | Zenodo `10.5281/zenodo.24654271`; **CC BY-4.0**; 15 subjects, ~10 h, chest-phone + 2 wrist watches, accel+gyro, **resampled to 50 Hz**, 5 fall types + 12 ADL + 9 military maneuvers, per-recording labels | 6-axis; app expects 9 features at 100 Hz → resample 50→100 Hz and reproduce `encodeWindow` exactly | C | **INSTALLED** — F1 0.895 / FPR 0.005 on held-out subjects ID13–15 |
| motion | UR Fall acc | `fenix.ur.edu.pl/~mkepski/ds/uf.html`; **CC BY-NC-SA 4.0** | 3-axis accel only (no gyro); app needs 9 features | C | **Blocked**: NC + missing gyro |
| motion | SisFall / UniMiB SHAR / KFall | research-request-only (sites down/forms) | 9-axis in some | C | **Blocked**: request-only, unclear license |
| motion | FallAllD | IEEE Sensors J. 2020 (10.1109/JSEN.2020.3018335), "open dataset"; hosting/license **not yet verified** | accel+gyro+mag, wrist/waist/neck | C | Superseded by IPqM-Fall (verified CC BY-4.0) |
| vision_detector | **SSD MobileNet V2 FPNLite 320×320 (COCO17)** | `download.tensorflow.org/models/object_detection/tf2/20200711/ssd_mobilenet_v2_fpnlite_320x320_coco17_tpu-8.tar.gz`; tensorflow/models `/research` **Apache-2.0** | wrapped to `[1,320,320,3] f32 → [1,20,6]` | **B** | **PASS** — built and verified (see below) |
| vision_detector | EfficientDet-Lite0 | MediaPipe storage; Apache-2.0 | raw `[1,19206,90]`; SavedModel fails `TensorListReserve` | B | Rejected: not convertible to builtins without Flex |
| vision_detector | YOLOv8 / YOLO11 | Ultralytics; **AGPL-3.0** | native `[1,84,N]`, needs NMS | B/C | **Blocked**: copyleft (X3) |
| vision_pose | **MoveNet SinglePose Lightning (TF2 SavedModel)** | Kaggle `google/movenet/TensorFlow2/singlepose-lightning/4`; Apache-2.0 | wrapped to `[1,320,320,3] f32 → [1,51]` | **B** | **PASS** — built and verified |
| vision_pose | MediaPipe Pose Landmarker | MediaPipe storage; Apache-2.0 | `.task` bundle, 33 landmarks | B | Rejected: 33 landmarks vs app COCO-17 |
| vision_temporal | **UR Fall (URFD) keypoints** | `fenix.ur.edu.pl/~mkepski/ds/data/`; **CC BY-NC-SA 4.0**, research use approved by operator; no raw data committed | features computed app-exactly, then a `[1,10,46]` window head | C | **INSTALLED** — gate PASS on held-out group 5 |
| fusion | paper method | abstract says procedural sensor fusion, no network | app is learned `[1,8,27]→[1,11]` | D | **Blocked**: Tier D needs approval |
| fusion | torchvision/net | no matching pretrained model exists | — | — | No Tier A/B source |

## Built artifacts (installed)

The vision trio is installed together in `app/src/main/assets/models/` after the temporal gate passed. `motion.tflite` is also installed; `audio.tflite` and `fusion.tflite` remain absent.

### `vision_detector.tflite`

- Provenance: TF2 Detection Zoo `ssd_mobilenet_v2_fpnlite_320x320_coco17_tpu-8` (Apache-2.0), re-exported with TF 2.22.0.
- Wrapper: uint8→float boundary, `detection_boxes` (`ymin,xmin,ymax,xmax`, normalised) reordered to `x1,y1,x2,y2`, `top_k(20)` on `detection_scores`, class index appended.
- Shape: `[1,320,320,3]` float32 → `[1,20,6]` float32.
- Ops: all `TFLITE_BUILTINS` (includes `NON_MAX_SUPPRESSION_V5`, `TOPK_V2`); no SELECT_TF_OPS/custom ops.
- Size 12,318,748 B; sha256 `e3a24dc3c650cd3f4b0d11929819924956a9016aa3062d3e5f614dac403dcf24`.
- Checks: finite output, varies with input, 20 rows; boxes ∈ [0,1], classes ∈ [1,90].
- Column convention (app never reads it): `[x1, y1, x2, y2, score, class]`, boxes normalised to image size; class = COCO index.
- Runtime 2.16.1 on-device load not yet performed (no device; all ops are long-standing builtins).

### `vision_pose.tflite`

- Provenance: MoveNet SinglePose Lightning TF2 SavedModel (Apache-2.0), re-exported with TF 2.22.0.
- Wrapper: bilinear resize to 192×192, uint8, MoveNet `(y,x,score)` → app `(x,y,score)`, flatten to `[1,51]`.
- Shape: `[1,320,320,3]` float32 → `[1,51]` float32; all `TFLITE_BUILTINS`.
- Size 9,424,784 B; sha256 `71f0d0a430741d11ff03094b836c9b9d657ca5729e9102cb8d3e8780ab432236`.
- Checks: finite, varies with input, 51 values.

### `vision_temporal.tflite`

- Provenance: trained in this session on keypoint features extracted from the official UR Fall cam0 preview videos + official annotation CSVs. UR Fall is **CC BY-NC-SA 4.0**; the operator approved research use, and no raw dataset or video is committed.
- Pipeline: `extract_urfall.py` reproduces the app's crop/scale, MoveNet pose, and 46-dim smoothing/delta features; `train_temporal.py` builds 10-frame windows, torso-canonicalises and standardises inside the exported graph.
- Labels: event semantics — FALL = posture-`0` frame in a `fall-*` sequence; ADL lie-downs are hard negatives; post-fall lying is outside the mask and scored as a fire rate.
- Split: fit groups 1–3, tune group 4 (threshold only), test group 5 (never used for fit/threshold).
- Training: all sampling phases per stride (5/10/15 fps = strides 6/3/2), equal total weight per rate, 80 epochs, seeds 1–5. Selected seed 2 at t = 0.99.
- Shape: `[1,10,46]` float32 → `[1,8]` float32; all `TFLITE_BUILTINS`; no `WHILE`/`READ_VARIABLE`.
- Size 71,136 B; sha256 `d453b5943d9e7208582d774585baa3e50dd3bd50dc3f5ad3a4b8b14142a55a91`.
- Held-out group-5 test: 5 fps 5/6 falls, 0/5 ADL (AUC 0.988); 10 fps 6/6, 0/5 (AUC 0.985); 15 fps 5/6, 1/5 (AUC 0.970). Gate PASS; TFLite/Keras max logit delta 3.8e-6.
- Caveat: group 4 tune detects only 3/6 falls at the selected threshold vs 6/6 on test, so treat this as one held-out split, not a population guarantee.

## X1–X5 (paper vs app) — resolved

| ID | Paper | App | Decision |
|---|---|---|---|
| **X1** | LSTM for motion | TCN→GRU(96)→attention, 32×9 | **Resolved:** keep app architecture; motion head trained to it. Paper LSTM was never released. |
| **X2** | "optimized … using TFLite" | float32 tensor I/O; weights may be int8/f16 | **Resolved:** float32 I/O retained; motion artifact is unquantized but only 258 KB. |
| **X3** | YOLOv8 | detector+pose+temporal trio | **Resolved:** permissive SSD MobileNet selected; user also approved AGPL YOLO but it is not used. |
| **X4** | procedural fusion | learned `[1,8,27]→[1,11]` | **Resolved:** heuristic stays; learned fusion only from real synchronized multimodal labeled data (no synthetic traces). |
| **X5** | posture detection only | detector + pose + temporal | **Resolved:** app trio retained; pose/temporal drive the visual signal. |

## Chosen routes

- **vision_detector**: Tier B, SSD MobileNet V2 FPNLite wrapper — **installed**.
- **vision_pose**: Tier B, MoveNet Lightning wrapper — **installed**.
- **vision_temporal**: Tier C on UR Fall (research use approved) — **installed**; `[1,10,46]` window gate PASS on group 5.
- **motion**: Tier C on **IPqM-Fall (CC BY-4.0, verified)** — installed; F1 0.895, FPR 0.005 on held-out ID13–15; exact `encodeWindow` parity.
- **audio**: Kotlin `logMel` fixed to a real FFT + 64-band mel (`audio_features.py` twin); no model until a permissive labeled set is chosen (ESC-50 NC blocked).
- **fusion**: heuristic active; learned model blocked on real multimodal data.

## Vision trio consequence

The all-or-nothing loader rule is satisfied: detector, pose and temporal are all present and installed. `check_local_models.py --asset-base app/src/main/assets` reports 4/6 present; audio and fusion are intentionally absent and use their fallbacks.
