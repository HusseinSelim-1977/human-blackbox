# Bundled TFLite models (operator-supplied)

The Android runtime in `:localruntime` loads interpreters from **APK assets** at
`models/*.tflite` (`LocalModelLoader`, `FusionEngine.fromAsset`). The loader code
and the asset directory already exist; what does not exist in this repository is
any real model binary.

**Honest status:** no `.tflite` asset is committed and C6 (dtypes / INT8
quantization) remains `UNMEASURED`. Nothing here downloads or fabricates a model.
An APK built from this tree packages whatever is present under
`app/src/main/assets/models/`; with no files there it uses the deterministic
heuristic fallback, which is an expected mode, not a benchmark result.

## Expected assets

`scripts/python/check_local_models.py` defines the six expected paths:

```
models/audio.tflite
models/motion.tflite
models/vision_detector.tflite
models/vision_pose.tflite
models/vision_temporal.tflite
models/fusion.tflite
```

## How to actually bundle models

1. Obtain licensed, provenance-recorded `.tflite` binaries (train with
   `scripts/python/train_all.py` + `convert_tflite.py`, or use a vendor model
   whose licence you have read).
2. Put them at `app/src/main/assets/models/<name>.tflite`.
3. Record licence, provenance, SHA-256 and tensor dtypes in a model manifest
   based on `scripts/model_manifest.template.json`. Verify it:
   `python3 scripts/python/check_local_models.py --asset-base app/src/main/assets --manifest OPERATOR_SUPPLIED/model.json --require-int8`
4. Confirm presence:
   `python3 scripts/python/check_local_models.py --asset-base app/src/main/assets --require-all`
5. Build with the fail-closed gate:
   `gradle :app:assembleDebug -PrequireBundledModels=true`

The gate runs `check_local_models.py --require-all` as a `preBuild` dependency
and fails the build if any expected asset is missing. It checks **existence
only**; dtype, checksum and signature checks come from the manifest step in (3).

## What this does and does not prove

- Packaging an asset means the file is inside the APK, not that the model is
  accurate, trained for this task, or correctly quantized.
- Keep C6 `UNMEASURED` in `docs/CLAIMS_EVIDENCE.md` until real assets exist and
  their dtypes are inspected from the actual files.
- Do not commit binaries without provenance; a build that contains a model is
  still not evidence of on-device performance.
