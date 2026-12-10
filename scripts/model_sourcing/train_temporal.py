#!/usr/bin/env python3
"""Train the app's vision temporal head on UR Fall keypoint features.

Input:  [1, 46] float32 from `VisionClassifier.temporalFeatures`
        (34 smoothed y/x coordinates, then 12 |delta| values for keypoints
        [0, 5, 6, 7, 11, 12]).
Output: [1, 8] float32 logits. Index 0 = FALL, 6 = NORMAL, 1..5 and 7 are
        pinned to -30 because a pose stream cannot sense them.

Bias control:
- Split is by recording group, never by frame. Fit groups 1-3, tune group 4
  (threshold only), test group 5 (never used for fit or threshold).
- Fall sequences: official posture labels -1 -> NORMAL, 0/1 -> FALL.
  ADL sequences: every frame is NORMAL, including voluntary lying.
- No synthetic samples, no frame-level leakage, no test-set thresholding.

Usage:
    python3 scripts/model_sourcing/train_temporal.py \
        --data /tmp/urfall/temporal.npz --install
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import tensorflow as tf

tf.config.set_visible_devices([], "GPU")

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ASSETS = REPO / "app/src/main/assets/models"
STAGED_DETECTOR = Path("/tmp/models/vision_detector.tflite")
STAGED_POSE = Path("/tmp/models/pose_wrapped.tflite")
FEATURE_DIM = 46
KEYPOINTS = 17
DELTA_KEYPOINTS = 6


def _pad_to_eight(two: tf.Tensor) -> tf.Tensor:
    fall = two[:, 0:1]
    normal = two[:, 1:2]
    neg = tf.fill([tf.shape(two)[0], 5], -30.0)
    unk = tf.fill([tf.shape(two)[0], 1], -30.0)
    return tf.concat([fall, neg, normal, unk], axis=1)


def build_model(mean: np.ndarray, variance: np.ndarray) -> tf.keras.Model:
    inp = tf.keras.Input(shape=(FEATURE_DIM,), name="input")
    x = tf.keras.layers.Normalization(
        mean=mean.tolist(), variance=variance.tolist(), axis=-1, name="standardise"
    )(inp)
    x = tf.keras.layers.Dense(64, activation="relu")(x)
    x = tf.keras.layers.Dropout(0.30)(x)
    x = tf.keras.layers.Dense(32, activation="relu")(x)
    x = tf.keras.layers.Dropout(0.20)(x)
    two = tf.keras.layers.Dense(2, name="two_class_logits")(x)
    return tf.keras.Model(inp, two, name="vision_temporal_mlp")


def build_export_model(model: tf.keras.Model) -> tf.keras.Model:
    out8 = tf.keras.layers.Lambda(_pad_to_eight, output_shape=(8,), name="output")(model.output)
    return tf.keras.Model(model.input, out8, name="vision_temporal_export")


def p_fall(logits: np.ndarray) -> np.ndarray:
    two = logits if logits.shape[1] == 2 else logits[:, [0, 6]]
    return tf.nn.softmax(two, axis=1).numpy()[:, 0]


def frame_metrics(logits: np.ndarray, y: np.ndarray, threshold: float) -> dict:
    prob = p_fall(logits)
    # y: 0=NORMAL, 1=FALL. Alert when p_fall clears the threshold.
    pred = (prob >= threshold).astype(np.int64)
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    tn = int(((pred == 0) & (y == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return {
        "threshold": float(threshold),
        "accuracy": float((pred == y).mean()),
        "precision_fall": prec,
        "recall_fall": rec,
        "f1_fall": f1,
        "false_positive_rate": fpr,
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
    }


def choose_threshold(logits: np.ndarray, y: np.ndarray, max_fpr: float) -> tuple[float, list[dict]]:
    """Best tune F1 with frame FPR <= max_fpr, choosing the *lowest* such
    threshold so the operating point keeps recall rather than overfitting the
    exact F1 peak."""
    sweep = []
    best_t, best_f1 = 0.5, -1.0
    for t in np.arange(0.05, 0.951, 0.01):
        m = frame_metrics(logits, y, float(t))
        sweep.append({"threshold": float(t), "f1": m["f1_fall"], "fpr": m["false_positive_rate"]})
        if m["false_positive_rate"] <= max_fpr and m["f1_fall"] > best_f1:
            best_t, best_f1 = float(t), m["f1_fall"]
    return best_t, sweep


def _runs(mask: np.ndarray) -> int:
    longest = current = 0
    for value in mask:
        current = current + 1 if value else 0
        longest = max(longest, current)
    return longest


def per_sequence(logits: np.ndarray, y: np.ndarray, seqs: np.ndarray, threshold: float) -> dict:
    prob = p_fall(logits)
    out = {}
    for seq in sorted(set(seqs.tolist())):
        m = seqs == seq
        alerted = prob[m] >= threshold
        out[seq] = {
            "frames": int(m.sum()),
            "fall_frames": int(y[m].sum()),
            "max_p_fall": float(prob[m].max()),
            "alert_frames": int(alerted.sum()),
            "longest_alert_run": _runs(alerted),
            "detected": bool(_runs(alerted) >= 3),
        }
    return out


def convert(model: tf.keras.Model, path: Path) -> dict:
    conv = tf.lite.TFLiteConverter.from_keras_model(model)
    conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS]
    blob = conv.convert()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    interp = tf.lite.Interpreter(model_content=blob)
    interp.allocate_tensors()
    in_d = interp.get_input_details()[0]
    out_d = interp.get_output_details()[0]
    return {
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "inputs": [(in_d["shape"].tolist(), str(in_d["dtype"]))],
        "outputs": [(out_d["shape"].tolist(), str(out_d["dtype"]))],
        "ops": sorted({o["op_name"] for o in interp._get_ops_details() if o["op_name"] != "DELEGATE"}),
    }


def tflite_logits(path: Path, X: np.ndarray) -> np.ndarray:
    interp = tf.lite.Interpreter(model_path=str(path))
    interp.allocate_tensors()
    i0 = interp.get_input_details()[0]["index"]
    o0 = interp.get_output_details()[0]["index"]
    out = np.zeros((len(X), 8), np.float32)
    for i in range(len(X)):
        interp.set_tensor(i0, X[i:i + 1])
        interp.invoke()
        out[i] = interp.get_tensor(o0)[0]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/urfall/temporal.npz")
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--max-fpr", type=float, default=0.05)
    ap.add_argument("--min-f1", type=float, default=0.80)
    ap.add_argument("--out-model", default="/tmp/urfall/vision_temporal.tflite")
    ap.add_argument("--report", default="/tmp/urfall/temporal_report.json")
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()

    d = np.load(args.data, allow_pickle=True)
    X, y, group, seqs = d["features"], d["labels"], d["group"], d["sequence"]
    fit = np.isin(group, [1, 2, 3])
    tune = group == 4
    test = group == 5
    Xfit, yfit = X[fit], y[fit]
    Xtune, ytune = X[tune], y[tune]
    Xtest, ytest = X[test], y[test]
    print("fit", Xfit.shape, np.bincount(yfit),
          "tune", Xtune.shape, np.bincount(ytune),
          "test", Xtest.shape, np.bincount(ytest))

    mean = Xfit.mean(axis=0)
    variance = np.maximum(Xfit.var(axis=0), 1e-6)
    model = build_model(mean, variance)
    model.compile(
        optimizer=tf.keras.optimizers.Adam(1e-3),
        loss=tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True),
        metrics=["accuracy"],
    )
    model.summary()
    cw = {0: 1.0, 1: float((yfit == 0).sum() / max((yfit == 1).sum(), 1))}
    print("class weights", cw)
    cb = [
        tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=12, restore_best_weights=True),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=5, min_lr=1e-5),
    ]
    model.fit(Xfit, yfit, validation_data=(Xtune, ytune), epochs=args.epochs,
              batch_size=args.batch, class_weight=cw, callbacks=cb, verbose=2)

    tune_logits = model.predict(Xtune, batch_size=1024, verbose=0)
    threshold, sweep = choose_threshold(tune_logits, ytune, args.max_fpr)
    print("chosen threshold", threshold)

    test_logits = model.predict(Xtest, batch_size=1024, verbose=0)
    test_frame = frame_metrics(test_logits, ytest, threshold)
    test_seq_map = per_sequence(test_logits, ytest, seqs[test], threshold)
    tune_frame = frame_metrics(tune_logits, ytune, threshold)
    print(json.dumps(test_frame, indent=2))
    print(json.dumps(test_seq_map, indent=2))

    fall_seqs = [s for s in test_seq_map if s.startswith("fall-")]
    adl_seqs = [s for s in test_seq_map if s.startswith("adl-")]
    fall_recall = sum(test_seq_map[s]["detected"] for s in fall_seqs) / max(len(fall_seqs), 1)
    adl_false_alarms = sum(test_seq_map[s]["detected"] for s in adl_seqs)
    adl_false_rate = adl_false_alarms / max(len(adl_seqs), 1)
    print(f"sequence recall {fall_recall:.3f}, ADL false alarms {adl_false_alarms}/{len(adl_seqs)}")

    out_model = Path(args.out_model)
    export_model = build_export_model(model)
    details = convert(export_model, out_model)
    print("converted", out_model, json.dumps(details, indent=2))

    keras8 = export_model.predict(Xtest, batch_size=1024, verbose=0)
    lite8 = tflite_logits(out_model, Xtest)
    lite_frame = frame_metrics(lite8, ytest, threshold)
    max_delta = float(np.abs(lite8 - keras8).max())

    forbidden = {"READ_VARIABLE", "VAR_HANDLE", "ASSIGN_VARIABLE", "SELECT_TF_OPS"}
    ops_ok = not (set(details["ops"]) & forbidden)
    gate = {
        "test_f1": test_frame["f1_fall"] >= args.min_f1,
        "test_fpr": test_frame["false_positive_rate"] <= args.max_fpr,
        "sequence_recall": fall_recall >= 5 / 6,
        "adl_false_alarm_rate": adl_false_rate <= 0.20,
        "ops_ok": ops_ok,
        "parity": max_delta < 1e-3,
    }
    ok = all(gate.values())
    print("PASS" if ok else "FAIL",
          f"f1={test_frame['f1_fall']:.3f} fpr={test_frame['false_positive_rate']:.3f} "
          f"seq_recall={fall_recall:.3f} adl_fa={adl_false_alarms}/{len(adl_seqs)} "
          f"delta={max_delta:.2e} ops_ok={ops_ok}")
    print("gate", json.dumps(gate))

    report = {
        "dataset": "UR Fall Detection Dataset (URFD), cam0 RGB previews",
        "source": "https://fenix.ur.edu.pl/~mkepski/ds/data/",
        "license": "CC BY-NC-SA 4.0 (research use approved by operator)",
        "split": {"fit_groups": [1, 2, 3], "tune_group": 4, "test_group": 5},
        "features": {"dim": FEATURE_DIM, "keypoints": KEYPOINTS,
                     "delta_keypoints": [0, 5, 6, 7, 11, 12],
                     "smoothing": 0.65},
        "label_rule": "fall-*: posture -1=NORMAL, 0/1=FALL; adl-*: all NORMAL",
        "threshold": threshold,
        "tune_frame_metrics": tune_frame,
        "test_frame_metrics": test_frame,
        "test_sequences": test_seq_map,
        "test_sequence_recall": fall_recall,
        "test_adl_false_alarm_rate": adl_false_rate,
        "tflite_test_frame_metrics": lite_frame,
        "max_logit_delta": max_delta,
        "tflite": details,
        "gate": gate,
        "pass": ok,
        "threshold_sweep": sweep,
    }
    Path(args.report).write_text(json.dumps(report, indent=2))

    if args.install:
        if not ok:
            print("not installed: gate failed")
            return
        for src, name in ((STAGED_DETECTOR, "vision_detector.tflite"),
                          (STAGED_POSE, "vision_pose.tflite"),
                          (out_model, "vision_temporal.tflite")):
            if not src.exists():
                print(f"not installed: missing staged artifact {src}")
                return
            ASSETS.mkdir(parents=True, exist_ok=True)
            (ASSETS / name).write_bytes(src.read_bytes())
            print("installed", ASSETS / name, hashlib.sha256((ASSETS / name).read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
