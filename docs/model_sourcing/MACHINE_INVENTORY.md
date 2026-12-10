# Machine Inventory (Phase M)

Recorded 2026-12-10. Facts below were measured on this machine this session.

## Host

- OS: Linux 7.3.7-arch1-1, x86_64; 16 CPU threads.
- Disk `/home`: 295 GB total, 263 GB used, **17 GB free** (94%).
- Network: PyPI reachable; measured HTTP range download **5.7 MB/s** (8 MB in 1.40 s), so the earlier ~150 KB/s estimate no longer applies.

## Python interpreters and packages

| Interpreter | Version | Relevant packages |
|---|---|---|
| `/usr/bin/python3` | 3.14.10 | `numpy 2.5.5` only |
| `/tmp/venv-tf` (created this session) | 3.14.10 | tensorflow 2.22.0 (installing; see below) |
| `~/venvs/convert` | 3.14.10 | `torch 2.11.0+cpu`, `numpy 1.26.4` |
| `~/ComfyUI/venv` | 3.14.10 | `torch 2.14.1`, `torchvision 0.29.1`, `onnx 1.23.2`, `onnxruntime 1.31.0`, `scipy 1.18.1`, `opencv-python 5.0.0.93`, `flatbuffers 25.12.19`, `numpy 2.5.4` |

Absent on the system interpreter: `tensorflow`, `tf-keras`, `tflite_runtime`, `flatbuffers`, `librosa`, `onnx`, `onnx2tf`, `torch`, `ultralytics`, `kagglehub`, `tensorflow-hub`, `ai-edge-litert`, `ai-edge-torch`, `mediapipe`, `opencv`.

### Cached wheels / provenance

- `~/.cache/pip` is 6.2 GB. It contains **`tensorflow-2.22.0rc0-cp314-cp314-manylinux_2_27_x86_64.whl`** (638,377,298 bytes). SHA-256 of the cached body is `ce5a28251457053a01e6d9acba03452257b7da01105d98ad16718700fe445deb`, which **matches PyPI's published digest** for that filename. Provenance: PyPI, verified.
- Also cached: `grpcio 1.85.1`, `h5py 3.15.1`, `ml_dtypes 0.6.0`, `protobuf 7.36.2`, `flatbuffers 25.12.19`, `wrapt 2.6.0.dev1`, `packaging 26.3`, `requests 2.34.2`, `typing_extensions 4.16.0`, `six 1.17.0`.
- TF 2.22.0 stable is published for cp314 (x86_64 wheel 635,616,777 bytes) and was chosen for the conversion venv instead of the rc0.

## Android / Gradle toolchain

- Gradle wrapper metadata pins **Gradle 8.7**; `gradle-wrapper.jar` is **absent** from the repo, `gradle` is not on PATH.
- AGP **8.5.2**, Kotlin **2.0.20**, `compileSdk = 34`, `minSdk = 29`, `targetSdk = 34`, Java/Kotlin target **17**.
- App runtime dependency: **`org.tensorflow:tensorflow-lite:2.16.1`** in `ml-audio`, `ml-motion`, `ml-vision`, `ml-fusion` (`build.gradle.kts` line 19/20 in each).
- Installed JDK: **OpenJDK 27.0.1.1** only (the project targets 17; 27 is untested).
- Android SDK at `~/Android/Sdk`: platforms `android-37.0` only; build-tools `36.0.0` only; no `android-34`, no NDK. `kotlinc` absent.
- Consequence: no Gradle/Kotlin build can be run here without installing JDK 17 + SDK 34 (network is now fast enough, but that is Phase 5 operator work; keep C9–C11 unverified).

## Existing model files on the machine

Machine-wide scan of `/home/MASTER-H`, `/opt`, `/usr/local` (files: `.tflite`, `.keras`, `.h5`, `.onnx`, `.pt`, `.pth`, `.litertlm`, `.tfl`; dirs: `saved_model`, TF-Hub caches):

- **`.tflite`: exactly one** — `/home/MASTER-H/.config/chromium-headless/scoped_dir1XvXSk/OptGuidePredictionModels/GeolocationPermissions/2026.11.18.1620/model.tflite` (31,520 bytes, 2026-11-18). Unrelated Chromium geolocation model; not used.
- `.onnx`: 167, all under `~/ComfyUI/venv/.../onnx/backend/test/data` (tiny test fixtures), not usable models.
- `.pt`/`.pth`: 11, only `~/ComfyUI/models/upscale_models/RealESRGAN_x4plus.pth` (67 MB) plus path-marker `.pth` files; no detector/pose/audio models.
- `saved_model` dirs: only Python type-stub directories, not models.
- `~/.cache/huggingface`: `chopratejas/kompress-v2-base`, `answerdotai/ModernBERT-base`, `IFM/Jais-ASR` (refs only). Text/ASR models, none matches a slot.
- No YAMNet, MoveNet, BlazePose, EfficientDet, SSD, YOLO, or fall-detection weights anywhere on the machine.

## Implication

Nothing installed satisfies a slot as-is. Tier A is unavailable from the machine. The viable path is Tier B/C using models downloaded from official origins (network now fast) and converted/exported with TensorFlow 2.22.0 in `/tmp/venv-tf`, verifying op compatibility against the app's TFLite 2.16.1 runtime.
