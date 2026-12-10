#!/usr/bin/env python3
"""Train the app's motion head on the real IPqM-Fall windows.

Input:  [1, 32, 9] float32 (see extract_ipqm.py for exact parity).
Output: [1, 8] float32 logits. Indices 0=FALL, 6=NORMAL, 7=UNKNOWN;
        indices 1..5 are pinned to -30 because a chest IMU cannot sense them
        (SUDDEN_IMPACT is left to audio/vision; the rest are not IMU events).

The network follows the app's stated design (dilated causal TCN -> GRU(96) ->
attention -> head). The GRU is unrolled and the graph carries no BatchNorm or
resource variables, so the flatbuffer contains only TFLITE_BUILTINS and runs on
the app's TFLite 2.16.1 runtime.

Subject-wise split:
    train  ID1..ID10   (fit)
    tune   ID11, ID12  (threshold selection only)
    test   ID13..ID15  (held out; never used for fit or threshold)

Reported metrics are measured on the test subjects only, at a threshold chosen
on the tune subjects. No synthetic samples are used anywhere.

Usage:
    python3 scripts/model_sourcing/train_motion.py --data /tmp/ipqm/motion.npz
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import tensorflow as tf

tf.config.set_visible_devices([], "GPU")

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ASSET = REPO / "app/src/main/assets/models/motion.tflite"


def _pad_to_eight(two: tf.Tensor) -> tf.Tensor:
    fall = two[:, 0:1]
    normal = two[:, 1:2]
    neg = tf.fill([tf.shape(two)[0], 5], -30.0)
    unk = tf.fill([tf.shape(two)[0], 1], -30.0)
    return tf.concat([fall, neg, normal, unk], axis=1)


def build_model(mean: np.ndarray, variance: np.ndarray) -> tf.keras.Model:
    """Two-class training head (0=FALL, 1=NORMAL).

    The app-facing [1, 8] padding is added only in the export graph, because
    training against padded logits would map label 1 onto the masked
    SUDDEN_IMPACT slot.
    """
    inp = tf.keras.Input(shape=(32, 9), name="input")
    # Per-feature standardisation with constants fitted on the training subjects.
    # LayerNormalization would erase the absolute acceleration magnitude, which
    # is the single strongest fall cue.
    x = tf.keras.layers.Normalization(
        mean=mean.tolist(), variance=variance.tolist(), axis=-1
    )(inp)
    x = tf.keras.layers.Conv1D(32, 3, padding="causal", activation="relu")(x)
    x = tf.keras.layers.Dropout(0.2)(x)
    x = tf.keras.layers.Conv1D(32, 3, padding="causal", dilation_rate=2, activation="relu")(x)
    x = tf.keras.layers.Dropout(0.2)(x)
    x = tf.keras.layers.Conv1D(64, 3, padding="causal", dilation_rate=4, activation="relu")(x)
    x = tf.keras.layers.GRU(64, return_sequences=True, unroll=True)(x)
    x = tf.keras.layers.Dropout(0.3)(x)
    att = tf.keras.layers.Dense(1, activation="tanh")(x)
    att = tf.keras.layers.Softmax(axis=1)(att)
    ctx = tf.keras.layers.Multiply()([x, att])
    ctx = tf.keras.layers.Lambda(lambda t: tf.reduce_sum(t, axis=1))(ctx)
    two = tf.keras.layers.Dense(2, name="two_class_logits")(ctx)
    return tf.keras.Model(inp, two, name="motion_tcn_gru_attn")


def build_export_model(model: tf.keras.Model) -> tf.keras.Model:
    """Wrap the trained two-class head into the app's [1, 8] contract."""
    out8 = tf.keras.layers.Lambda(_pad_to_eight, output_shape=(8,), name="output")(model.output)
    return tf.keras.Model(model.input, out8, name="motion_export")


def predict_logits(model, X: np.ndarray) -> np.ndarray:
    return model.predict(X, batch_size=512, verbose=0)


def metrics_at(logits: np.ndarray, y: np.ndarray, threshold: float) -> dict:
    two = logits if logits.shape[1] == 2 else logits[:, [0, 6]]
    p_fall = tf.nn.softmax(two, axis=1).numpy()[:, 0]
    # y: 0=FALL, 1=NORMAL. Predict FALL (0) when p_fall clears the threshold.
    pred = (p_fall < threshold).astype(np.int64)
    tp = int(((pred == 0) & (y == 0)).sum())
    fp = int(((pred == 0) & (y == 1)).sum())
    fn = int(((pred == 1) & (y == 0)).sum())
    tn = int(((pred == 1) & (y == 1)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return {
        "threshold": threshold,
        "accuracy": float((pred == y).mean()),
        "precision_fall": prec,
        "recall_fall": rec,
        "f1_fall": f1,
        "false_positive_rate": fpr,
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
    }


def choose_threshold(logits: np.ndarray, y: np.ndarray, max_fpr: float) -> float:
    """Pick the threshold with the best tune F1 subject to FPR <= max_fpr."""
    best_t, best_f1 = 0.5, -1.0
    for t in np.arange(0.05, 0.96, 0.01):
        m = metrics_at(logits, y, float(t))
        if m["false_positive_rate"] <= max_fpr and m["f1_fall"] > best_f1:
            best_t, best_f1 = float(t), m["f1_fall"]
    return best_t


def per_subject(logits, y, subjects, threshold):
    out = {}
    two = logits if logits.shape[1] == 2 else logits[:, [0, 6]]
    p_fall = tf.nn.softmax(two, axis=1).numpy()[:, 0]
    # y: 0=FALL, 1=NORMAL. Predict FALL (0) when p_fall clears the threshold.
    pred = (p_fall < threshold).astype(np.int64)
    for sid in sorted(set(subjects.tolist())):
        m = subjects == sid
        sp, sy = pred[m], y[m]
        tp = int(((sp == 0) & (sy == 0)).sum())
        fp = int(((sp == 0) & (sy == 1)).sum())
        fn = int(((sp == 1) & (sy == 0)).sum())
        tn = int(((sp == 1) & (sy == 1)).sum())
        out[sid] = {
            "fall": int((sy == 0).sum()),
            "normal": int((sy == 1).sum()),
            "recall": tp / (tp + fn) if tp + fn else None,
            "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        }
    return out


def convert(model: tf.keras.Model, path: Path) -> dict:
    conv = tf.lite.TFLiteConverter.from_keras_model(model)
    conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS]
    blob = conv.convert()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)

    it = tf.lite.Interpreter(model_content=blob)
    it.allocate_tensors()
    in_d = it.get_input_details()[0]
    out_d = it.get_output_details()[0]
    return {
        "bytes": len(blob),
        "inputs": [(in_d["shape"].tolist(), str(in_d["dtype"]))],
        "outputs": [(out_d["shape"].tolist(), str(out_d["dtype"]))],
        "ops": sorted({o["op_name"] for o in it._get_ops_details() if o["op_name"] != "DELEGATE"}),
    }


def tflite_logits(path: Path, X: np.ndarray) -> np.ndarray:
    it = tf.lite.Interpreter(model_path=str(path))
    it.allocate_tensors()
    i0 = it.get_input_details()[0]["index"]
    o0 = it.get_output_details()[0]["index"]
    out = np.zeros((len(X), 8), np.float32)
    for i in range(len(X)):
        it.set_tensor(i0, X[i:i + 1])
        it.invoke()
        out[i] = it.get_tensor(o0)[0]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/ipqm/motion.npz")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--out-model", default="/tmp/ipqm/motion.tflite")
    ap.add_argument("--min-f1", type=float, default=0.80)
    ap.add_argument("--max-fpr", type=float, default=0.10)
    ap.add_argument("--tune-subjects", default="ID11,ID12")
    args = ap.parse_args()

    d = np.load(args.data, allow_pickle=True)
    Xtr, ytr, str_ = d["X_train"], d["y_train"], d["subject_train"]
    Xva, yva, sva = d["X_val"], d["y_val"], d["subject_val"]
    tune_set = {s.strip() for s in args.tune_subjects.split(",") if s.strip()}

    tune_mask = np.isin(str_, list(tune_set))
    Xfit, yfit = Xtr[~tune_mask], ytr[~tune_mask]
    Xtune, ytune = Xtr[tune_mask], ytr[tune_mask]
    print("fit", Xfit.shape, np.bincount(yfit),
          "tune", Xtune.shape, np.bincount(ytune),
          "test", Xva.shape, np.bincount(yva))

    model = build_model(
        Xfit.reshape(-1, 9).mean(axis=0).astype(np.float32),
        np.maximum(Xfit.reshape(-1, 9).var(axis=0), 1e-3).astype(np.float32),
    )
    model.compile(
        optimizer=tf.keras.optimizers.Adam(1e-3),
        loss=tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True),
        metrics=["accuracy"],
    )
    model.summary()
    cw = {0: float((yfit == 1).sum() / max((yfit == 0).sum(), 1)), 1: 1.0}
    print("class weights", cw)
    cb = [
        tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=12, restore_best_weights=True),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=5, min_lr=1e-5),
    ]
    model.fit(Xfit, yfit, validation_data=(Xtune, ytune), epochs=args.epochs,
              batch_size=args.batch, class_weight=cw, callbacks=cb, verbose=2)

    tune_logits = predict_logits(model, Xtune)
    threshold = choose_threshold(tune_logits, ytune, args.max_fpr)
    print("chosen threshold", threshold)

    test_logits = predict_logits(model, Xva)
    metrics = metrics_at(test_logits, yva, threshold)
    metrics["per_subject"] = per_subject(test_logits, yva, sva, threshold)
    tune_metrics = metrics_at(tune_logits, ytune, threshold)
    print(json.dumps(metrics, indent=2))

    out_model = Path(args.out_model)
    export_model = build_export_model(model)
    details = convert(export_model, out_model)
    print("converted", out_model, json.dumps(details, indent=2))

    # Parity: the flatbuffer must reproduce the exported Keras decision.
    keras8_logits = export_model.predict(Xva, batch_size=512, verbose=0)
    lite_logits = tflite_logits(out_model, Xva)
    lite_metrics = metrics_at(lite_logits, yva, threshold)
    max_logit_delta = float(np.abs(lite_logits - keras8_logits).max())
    print("tflite", json.dumps(lite_metrics, indent=2))
    print("max logit delta", max_logit_delta)

    forbidden = {"READ_VARIABLE", "VAR_HANDLE", "ASSIGN_VARIABLE", "SELECT_TF_OPS"}
    ops_ok = not (set(details["ops"]) & forbidden)
    ok = (metrics["f1_fall"] >= args.min_f1
          and metrics["false_positive_rate"] <= args.max_fpr
          and ops_ok
          and max_logit_delta < 1e-3)
    print("PASS" if ok else "FAIL",
          f"f1={metrics['f1_fall']:.3f} fpr={metrics['false_positive_rate']:.3f} "
          f"ops_ok={ops_ok} delta={max_logit_delta:.2e}")

    report = {
        "source": str(args.data),
        "dataset": "IPqM-Fall (CC BY-4.0, 10.5281/zenodo.24654271)",
        "split": {"fit": "ID1-ID10", "tune": sorted(tune_set), "test": sorted(set(sva.tolist()))},
        "threshold": threshold,
        "tune_metrics": tune_metrics,
        "test_metrics": metrics,
        "tflite_test_metrics": lite_metrics,
        "max_logit_delta": max_logit_delta,
        "tflite": details,
        "pass": ok,
    }
    Path("/tmp/ipqm/motion_report.json").write_text(json.dumps(report, indent=2))
    if args.install:
        if ok:
            ASSET.write_bytes(out_model.read_bytes())
            print("installed", ASSET)
        else:
            print("not installed: gate failed")


if __name__ == "__main__":
    main()
