#!/usr/bin/env python3
"""Train the app's windowed vision temporal head on UR Fall keypoint features.

Contract (matches `ml-vision/.../VisionClassifier.kt`):
  Input:  [1, 10, 46] float32, oldest frame first.
          46 per-frame features = 34 smoothed (x, y) keypoints + 12 |delta|
          values for keypoints [0, 5, 6, 7, 11, 12].
  Output: [1, 8] float32 logits. Index 0 = FALL, 6 = NORMAL, 1..5 and 7 are
          pinned to -30 because a pose stream cannot sense them.

Why a window: at the app's 10 fps a single frame cannot distinguish a
voluntary lie-down from a post-fall lie (same posture); the transition is
what separates them. The frame-level [1, 46] head failed the sequence gate
on held-out group 5.

Bias control:
- Split is by recording group, never by frame. Fit groups 1-3, tune group 4
  (threshold only), test group 5 (never used for fit or threshold).
- Training augments with the three deployment frame rates (5/10/15 fps,
  strides 6/3/2 over the 30 fps source) so the ring buffer does not depend
  on the camera's instantaneous rate.
- Event labels: FALL = a posture-0 (falling) frame inside a fall sequence.
  ADL lie-downs (posture 0 in ADL sequences) are hard negatives, and
  post-fall lying (posture 1) is outside the training mask but is scored as
  a false-fire rate.
- Torso canonicalisation lives inside the exported graph, so the app only
  feeds the raw 46 features.
- No synthetic samples, no frame-level leakage, no test-set thresholding.

Usage:
    python3 scripts/model_sourcing/extract_urfall.py --download   # once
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
WINDOW = 10
SMOOTHING = np.float32(0.65)
DELTA_KEYPOINTS = (0, 5, 6, 7, 11, 12)
# App fps -> stride over the 30 fps source frames.
FPS_STRIDE = {5: 6, 10: 3, 15: 2}
REFERENCE_FPS = 10


# ---------------------------------------------------------------------------
# Features and canonicalisation (NumPy twins of the app / exported graph).
# ---------------------------------------------------------------------------
def features_from(kp: np.ndarray) -> np.ndarray:
    """kp: (n, 17, 3) raw keypoints -> (n, 46), exact app smoothing/deltas."""
    state = np.zeros(51, np.float32)
    prev = np.zeros(51, np.float32)
    out = np.empty((len(kp), FEATURE_DIM), np.float32)
    for i, raw in enumerate(kp.reshape(-1, 51).astype(np.float32)):
        state = SMOOTHING * state + (np.float32(1) - SMOOTHING) * raw
        f = np.empty(FEATURE_DIM, np.float32)
        f[:34] = np.stack([state[0::3], state[1::3]], axis=1).reshape(-1)
        f[34:] = np.stack(
            [np.abs(state[0::3] - prev[0::3]), np.abs(state[1::3] - prev[1::3])],
            axis=1,
        )[list(DELTA_KEYPOINTS)].reshape(-1)
        out[i] = f
        prev = state
    return out


def canonicalise_torso(f: np.ndarray) -> np.ndarray:
    """Centre on the shoulder/hip centroid and scale by mean torso length."""
    c = f[..., :34].reshape(-1, KEYPOINTS, 2)
    d = f[..., 34:].reshape(-1, 12)
    anchor = c[:, [5, 6, 11, 12], :].mean(axis=1)
    s1 = np.linalg.norm(c[:, 5] - c[:, 11], axis=1)
    s2 = np.linalg.norm(c[:, 6] - c[:, 12], axis=1)
    scale = np.maximum((s1 + s2) / 2.0, 0.05)
    cn = (c - anchor[:, None, :]) / scale[:, None, None]
    return np.concatenate(
        [cn.reshape(-1, 34), d / scale[:, None]], axis=1
    ).astype(np.float32)


def canonicalise_torso_tf(t: tf.Tensor) -> tf.Tensor:
    """(B, T, 46) raw -> (B, T, 46) torso-canonicalised. TFLite-builtin ops only."""
    batch = tf.shape(t)[0]
    c = tf.reshape(t[:, :, :34], (-1, KEYPOINTS, 2))
    d = tf.reshape(t[:, :, 34:], (-1, 12))
    anchor = tf.reduce_mean(tf.gather(c, [5, 6, 11, 12], axis=1), axis=1)
    s1 = tf.sqrt(tf.reduce_sum(tf.square(c[:, 5] - c[:, 11]), axis=-1))
    s2 = tf.sqrt(tf.reduce_sum(tf.square(c[:, 6] - c[:, 12]), axis=-1))
    scale = tf.maximum((s1 + s2) / 2.0, 0.05)
    cn = (c - anchor[:, None, :]) / scale[:, None, None]
    flat = tf.concat([tf.reshape(cn, (-1, 34)), d / scale[:, None]], axis=-1)
    return tf.reshape(flat, (batch, WINDOW, FEATURE_DIM))


# ---------------------------------------------------------------------------
# Dataset construction.
# ---------------------------------------------------------------------------
def build_windows(data: dict, stride: int, offset: int = 0) -> dict:
    """Window every contiguous run of a sequence at the given frame stride.

    [offset] shifts the sampling phase (0..stride-1). Real cameras start at an
    arbitrary phase, so the fit set uses every phase; tune and test use offset
    0 so the evaluation stays deterministic.
    """
    if not 0 <= offset < stride:
        raise ValueError(f"offset {offset} outside 0..{stride - 1}")
    kp_all = data["keypoints"].astype(np.float32)
    seq_all = data["sequence"].astype(str)
    frame_all = data["frame"].astype(np.int64)
    group_all = data["group"].astype(np.int64)
    posture_all = data["posture"].astype(np.int64)

    # Primary key sequence, secondary key frame.
    order = np.lexsort((frame_all, seq_all))
    kp, seq, frame = kp_all[order], seq_all[order], frame_all[order]
    group, posture = group_all[order], posture_all[order]

    xs, ys, gs, ss, fs, ps, adls = [], [], [], [], [], [], []
    start = 0
    n = len(frame)
    for i in range(1, n + 1):
        boundary = i == n or seq[i] != seq[start] or frame[i] != frame[i - 1] + 1
        if not boundary:
            continue
        feats = features_from(kp[start:i][offset::stride])
        frm = frame[start:i][offset::stride]
        post = posture[start:i][offset::stride]
        grp = group[start:i][offset::stride]
        if len(feats) == 0:
            start = i
            continue
        is_adl = bool(seq[start].startswith("adl-"))
        event = (post == 0) & (not is_adl)
        for j in range(len(feats)):
            lo = max(0, j - WINDOW + 1)
            w = feats[lo:j + 1]
            if len(w) < WINDOW:
                w = np.concatenate([np.repeat(w[:1], WINDOW - len(w), axis=0), w], axis=0)
            xs.append(w)
            ys.append(int(event[lo:j + 1].any()))
            gs.append(int(grp[j]))
            ss.append(seq[start])
            fs.append(int(frm[j]))
            ps.append(int(post[j]))
            adls.append(is_adl)
        start = i

    return {
        "x": np.stack(xs).astype(np.float32),
        "y": np.asarray(ys, np.int64),
        "group": np.asarray(gs, np.int64),
        "sequence": np.asarray(ss),
        "frame": np.asarray(fs, np.int64),
        "posture": np.asarray(ps, np.int64),
        "adl": np.asarray(adls, bool),
        "stride": stride,
    }


def standardise(w: dict, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    flat = canonicalise_torso(w["x"].reshape(-1, FEATURE_DIM))
    return ((flat - mean) / std).reshape(w["x"].shape).astype(np.float32)


# ---------------------------------------------------------------------------
# Model.
# ---------------------------------------------------------------------------
def build_keras_model() -> tf.keras.Model:
    inp = tf.keras.Input(shape=(WINDOW, FEATURE_DIM), name="input")
    x = tf.keras.layers.Conv1D(48, 3, padding="same", activation="relu")(inp)
    x = tf.keras.layers.Conv1D(48, 3, padding="same", activation="relu")(x)
    x = tf.keras.layers.GlobalMaxPooling1D()(x)
    x = tf.keras.layers.Dense(32, activation="relu")(x)
    x = tf.keras.layers.Dropout(0.20)(x)
    return tf.keras.Model(inp, tf.keras.layers.Dense(2, name="two_class_logits")(x))


class ExportModule(tf.Module):
    """Raw [1, 10, 46] -> torso canonicalisation -> standardise -> logits -> 8."""

    def __init__(self, model: tf.keras.Model, mean: np.ndarray, var: np.ndarray):
        super().__init__()
        layers = [l for l in model.layers if l.__class__.__name__ == "Conv1D"]
        denses = [l for l in model.layers if l.__class__.__name__ == "Dense"]
        (self.c1w, self.c1b), (self.c2w, self.c2b) = [l.get_weights() for l in layers]
        (self.d1w, self.d1b), (self.d2w, self.d2b) = [l.get_weights() for l in denses]
        self.c1w = tf.constant(self.c1w, tf.float32)
        self.c1b = tf.constant(self.c1b, tf.float32)
        self.c2w = tf.constant(self.c2w, tf.float32)
        self.c2b = tf.constant(self.c2b, tf.float32)
        self.d1w = tf.constant(self.d1w, tf.float32)
        self.d1b = tf.constant(self.d1b, tf.float32)
        self.d2w = tf.constant(self.d2w, tf.float32)
        self.d2b = tf.constant(self.d2b, tf.float32)
        self.mean = tf.constant(mean.reshape(1, 1, -1), tf.float32)
        self.var = tf.constant(var.reshape(1, 1, -1), tf.float32)

    @tf.function(input_signature=[tf.TensorSpec([1, WINDOW, FEATURE_DIM], tf.float32, name="input")])
    def __call__(self, x: tf.Tensor) -> dict:
        x = canonicalise_torso_tf(x)
        x = (x - self.mean) / tf.sqrt(self.var)
        x = tf.nn.relu(tf.nn.conv1d(x, self.c1w, 1, "SAME") + self.c1b)
        x = tf.nn.relu(tf.nn.conv1d(x, self.c2w, 1, "SAME") + self.c2b)
        x = tf.reduce_max(x, axis=1)
        x = tf.nn.relu(tf.matmul(x, self.d1w) + self.d1b)
        two = tf.matmul(x, self.d2w) + self.d2b
        return {"output": pad_to_eight(two)}


def pad_to_eight(two: tf.Tensor) -> tf.Tensor:
    """Two-class (0=NORMAL, 1=FALL) -> 8 slots (0=FALL, 6=NORMAL)."""
    normal = two[:, 0:1]
    fall = two[:, 1:2]
    neg = tf.fill([tf.shape(two)[0], 5], -30.0)
    unk = tf.fill([tf.shape(two)[0], 1], -30.0)
    return tf.concat([fall, neg, normal, unk], axis=1)


def p_fall(logits: np.ndarray) -> np.ndarray:
    """P(FALL). Accepts 2-class [NORMAL, FALL] or 8-slot app logits."""
    two = logits if logits.shape[1] == 2 else logits[:, [6, 0]]
    return tf.nn.softmax(two, axis=1).numpy()[:, 1]


# ---------------------------------------------------------------------------
# Metrics.
# ---------------------------------------------------------------------------
def _runs(mask: np.ndarray) -> int:
    longest = current = 0
    for value in mask:
        current = current + 1 if value else 0
        longest = max(longest, current)
    return longest


def sequence_stats(p: np.ndarray, seqs: np.ndarray, threshold: float) -> dict:
    hits: dict[str, bool] = {}
    for s in sorted(set(seqs.tolist())):
        hits[s] = _runs(p[seqs == s] >= threshold) >= 3
    fall = [s for s in hits if s.startswith("fall-")]
    adl = [s for s in hits if s.startswith("adl-")]
    return {
        "fall_detected": int(sum(hits[s] for s in fall)),
        "fall_total": len(fall),
        "adl_false_alarms": int(sum(hits[s] for s in adl)),
        "adl_total": len(adl),
        "per_sequence": hits,
    }


def choose_threshold(p: np.ndarray, seqs: np.ndarray) -> tuple[float, list[dict]]:
    """Highest threshold on the zero-ADL plateau that keeps the best fall
    recall. Ties go to the higher threshold: it is the conservative choice
    against brief false-alarm spikes, and the plateau is chosen on tune only."""
    sweep = []
    best_recall = -1
    best_t = 0.95
    for t in np.arange(0.30, 0.995, 0.01):
        s = sequence_stats(p, seqs, float(t))
        sweep.append({
            "threshold": float(t),
            "fall_detected": s["fall_detected"],
            "adl_false_alarms": s["adl_false_alarms"],
        })
        if s["adl_false_alarms"] == 0 and s["fall_detected"] >= best_recall:
            best_recall = s["fall_detected"]
            best_t = float(t)
    return best_t, sweep


def window_auc(p: np.ndarray, y: np.ndarray) -> float:
    order = np.argsort(p, kind="mergesort")
    p, y = p[order], y[order]
    ranks = np.empty(len(p))
    i = 0
    while i < len(p):
        j = i
        while j + 1 < len(p) and p[j + 1] == p[i]:
            j += 1
        ranks[i:j + 1] = (i + j) / 2 + 1
        i = j + 1
    n1 = int(y.sum())
    n0 = len(y) - n1
    if not n1 or not n0:
        return 0.5
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def event_frame_metrics(p: np.ndarray, y: np.ndarray, threshold: float) -> dict:
    pred = p >= threshold
    tp = int((pred & (y == 1)).sum())
    fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum())
    tn = int((~pred & (y == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {
        "threshold": float(threshold),
        "precision_fall": prec,
        "recall_fall": rec,
        "f1_fall": f1,
        "false_positive_rate": fp / (fp + tn) if fp + tn else 0.0,
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
    }


# ---------------------------------------------------------------------------
# Export / verification.
# ---------------------------------------------------------------------------
def convert(module: ExportModule, path: Path) -> dict:
    concrete = module.__call__.get_concrete_function()
    conv = tf.lite.TFLiteConverter.from_concrete_functions([concrete], module)
    conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS]
    blob = conv.convert()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    interp = tf.lite.Interpreter(model_content=blob)
    interp.allocate_tensors()
    in_d = interp.get_input_details()[0]
    out_d = interp.get_output_details()[0]
    return {
        "path": str(path),
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "inputs": [(in_d["shape"].tolist(), str(in_d["dtype"]))],
        "outputs": [(out_d["shape"].tolist(), str(out_d["dtype"]))],
        "ops": sorted({o["op_name"] for o in interp._get_ops_details() if o["op_name"] != "DELEGATE"}),
    }


def tflite_probe(path: Path, sample: np.ndarray) -> tuple[np.ndarray, dict]:
    interp = tf.lite.Interpreter(model_path=str(path))
    interp.allocate_tensors()
    i0 = interp.get_input_details()[0]
    o0 = interp.get_output_details()[0]
    if i0["shape"].tolist() != [1, *sample.shape[1:]]:
        raise SystemExit(f"{path}: input {i0['shape'].tolist()} != {[1, *sample.shape[1:]]}")
    out = np.zeros((len(sample), 8), np.float32)
    for i in range(len(sample)):
        interp.set_tensor(i0["index"], sample[i:i + 1])
        interp.invoke()
        out[i] = interp.get_tensor(o0["index"])[0]
    return out, {
        "input": (i0["shape"].tolist(), str(i0["dtype"])),
        "output": (o0["shape"].tolist(), str(o0["dtype"])),
    }


def ios_of(path: Path) -> dict:
    interp = tf.lite.Interpreter(model_path=str(path))
    interp.allocate_tensors()
    i0, o0 = interp.get_input_details()[0], interp.get_output_details()[0]
    return {
        "input": i0["shape"].tolist(),
        "input_dtype": str(i0["dtype"]),
        "output": o0["shape"].tolist(),
        "output_dtype": str(o0["dtype"]),
    }


# ---------------------------------------------------------------------------
# Main.
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/urfall/temporal.npz")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--fps", type=int, nargs="+", default=list(FPS_STRIDE),
                    help="frame rates to train on (default: all deployment rates)")
    ap.add_argument("--ref-boost", type=float, default=1.0,
                    help="relative total weight of the reference frame rate")
    ap.add_argument("--finetune-epochs", type=int, default=0,
                    help="epochs of multi-rate fine-tuning after the initial fit")
    ap.add_argument("--finetune-lr", type=float, default=1e-4)
    ap.add_argument("--phase-augment", action=argparse.BooleanOptionalAction, default=True,
                    help="train on every sampling phase of each stride (default: on)")
    ap.add_argument("--out-model", default="/tmp/urfall/vision_temporal.tflite")
    ap.add_argument("--report", default="/tmp/urfall/temporal_report.json")
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()

    data_path = Path(args.data)
    raw = np.load(data_path, allow_pickle=True)
    required = {"keypoints", "sequence", "frame", "group", "posture"}
    missing = required - set(raw.files)
    if missing:
        raise SystemExit(
            f"{data_path} lacks {sorted(missing)}; rerun "
            "scripts/model_sourcing/extract_urfall.py to regenerate it"
        )
    data = {k: raw[k] for k in required}

    all_windows = {fps: build_windows(data, stride) for fps, stride in FPS_STRIDE.items()}
    per_stride = {fps: all_windows[fps] for fps in args.fps}
    if REFERENCE_FPS not in per_stride:
        raise SystemExit(f"--fps must include the reference rate {REFERENCE_FPS}")
    for fps, w in per_stride.items():
        print(f"{fps:2d} fps stride {w['stride']}: {len(w['y'])} windows, "
              f"{int(w['y'].sum())} event windows", flush=True)

    phase_cache: dict[tuple[int, int], dict] = {(fps, 0): w for fps, w in all_windows.items()}

    def phases(fps: int, w: dict) -> list[dict]:
        """All sampling phases for a frame rate (the fit-side augmentation)."""
        if not args.phase_augment:
            return [w]
        out = []
        for off in range(w["stride"]):
            key = (fps, off)
            if key not in phase_cache:
                phase_cache[key] = build_windows(data, w["stride"], off)
            out.append(phase_cache[key])
        return out

    fit_mask = lambda w: np.isin(w["group"], [1, 2, 3])
    tune_mask = lambda w: w["group"] == 4
    test_mask = lambda w: w["group"] == 5

    # Per frame rate, concatenate every sampling phase of the fit groups. A real
    # camera starts at an arbitrary phase within the stride, so this teaches the
    # head to be phase-invariant without inventing data.
    fit_sets = []
    for fps, w in per_stride.items():
        parts = phases(fps, w)
        fit_sets.append((
            fps,
            np.concatenate([p["x"][fit_mask(p)] for p in parts]),
            np.concatenate([p["y"][fit_mask(p)] for p in parts]),
        ))
    fit_x = np.concatenate([x for _, x, _ in fit_sets])
    fit_y = np.concatenate([y for _, _, y in fit_sets])
    n_ref_fit = sum(len(y) for fps, _, y in fit_sets if fps == REFERENCE_FPS)
    # Equal total weight per frame rate so 15 fps does not swamp the others.
    fit_weight = np.concatenate([
        np.full(len(y), args.ref_boost if fps == REFERENCE_FPS else n_ref_fit / max(len(y), 1))
        for fps, _, y in fit_sets
    ])
    fit_c = canonicalise_torso(fit_x.reshape(-1, FEATURE_DIM))
    mean = fit_c.mean(axis=0)
    stddev = np.maximum(fit_c.std(axis=0), 1e-3)
    var = stddev ** 2
    print("fit windows", fit_x.shape, "fall fraction", float(fit_y.mean()), flush=True)

    def prep(w: dict, mask) -> np.ndarray:
        return standardise({**w, "x": w["x"][mask]}, mean, stddev)

    fit_std = np.concatenate([
        ((canonicalise_torso(x.reshape(-1, FEATURE_DIM)) - mean) / stddev).reshape(x.shape)
        for _, x, _ in fit_sets
    ]).astype(np.float32)

    tune_sets = [(fps, prep(w, tune_mask(w)), w["y"][tune_mask(w)])
                 for fps, w in per_stride.items()]
    tune_std = np.concatenate([x for _, x, _ in tune_sets])
    tune_y = np.concatenate([y for _, _, y in tune_sets])
    del tune_sets

    ft_fit_x = ft_fit_y = ft_weight = ft_tune_std = ft_tune_y = None
    if args.finetune_epochs > 0:
        ft_parts = []
        for fps in FPS_STRIDE:
            w = all_windows[fps]
            parts = phases(fps, w)
            x = np.concatenate([prep(p, fit_mask(p)) for p in parts])
            y = np.concatenate([p["y"][fit_mask(p)] for p in parts])
            ft_parts.append((fps, x, y))
        ft_fit_x = np.concatenate([x for _, x, _ in ft_parts])
        ft_fit_y = np.concatenate([y for _, _, y in ft_parts])
        ft_n_ref = sum(len(y) for fps, _, y in ft_parts if fps == REFERENCE_FPS)
        ft_weight = np.concatenate([
            np.full(len(y), 1.0 if fps == REFERENCE_FPS else ft_n_ref / max(len(y), 1))
            for fps, _, y in ft_parts
        ])
        ft_tune_std = tune_std
        ft_tune_y = tune_y
        del ft_parts

    best = None
    for seed in args.seeds:
        tf.keras.utils.set_random_seed(seed)
        model = build_keras_model()
        model.compile(
            optimizer=tf.keras.optimizers.Adam(1e-3),
            loss=tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True),
            metrics=["accuracy"],
        )
        cw = {0: 1.0, 1: float((fit_y == 0).sum() / max((fit_y == 1).sum(), 1))}
        # Fold the class weight into the per-rate weights (Keras forbids both).
        fit_weight_final = fit_weight * np.where(fit_y == 1, cw[1], 1.0)
        model.fit(
            fit_std,
            fit_y,
            sample_weight=fit_weight_final,
            validation_data=(tune_std, tune_y),
            epochs=args.epochs,
            batch_size=args.batch,
            verbose=0,
            callbacks=[
                tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=10,
                                                 restore_best_weights=True),
                tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5,
                                                     patience=4, min_lr=1e-5),
            ],
        )
        if args.finetune_epochs > 0:
            model.compile(
                optimizer=tf.keras.optimizers.Adam(args.finetune_lr),
                loss=tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True),
                metrics=["accuracy"],
            )
            cw = {0: 1.0, 1: float((ft_fit_y == 0).sum() / max((ft_fit_y == 1).sum(), 1))}
            ft_w_final = ft_weight * np.where(ft_fit_y == 1, cw[1], 1.0)
            model.fit(
                ft_fit_x, ft_fit_y,
                sample_weight=ft_w_final,
                validation_data=(ft_tune_std, ft_tune_y),
                epochs=args.finetune_epochs,
                batch_size=args.batch,
                verbose=0,
                callbacks=[
                    tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=8,
                                                     restore_best_weights=True),
                    tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5,
                                                         patience=3, min_lr=1e-6),
                ],
            )
        # Threshold is selected on the reference rate (10 fps) tune windows.
        ref = per_stride[REFERENCE_FPS]
        tune_ref_idx = tune_mask(ref)
        tune_ref_std = prep(ref, tune_ref_idx)
        p_tune_ref = p_fall(model.predict(tune_ref_std, verbose=0))
        t, sweep = choose_threshold(p_tune_ref, ref["sequence"][tune_ref_idx])
        s = sequence_stats(p_tune_ref, ref["sequence"][tune_ref_idx], t)
        auc = window_auc(p_tune_ref, ref["y"][tune_ref_idx])
        # Secondary (still tune-only) check: evaluate the same threshold at the
        # other deployment rates and require no weak rate before picking a seed.
        tune_by_rate = {REFERENCE_FPS: s}
        for other_fps, w in all_windows.items():
            if other_fps == REFERENCE_FPS:
                continue
            idx = tune_mask(w)
            p_other = p_fall(model.predict(prep(w, idx), verbose=0))
            tune_by_rate[other_fps] = sequence_stats(p_other, w["sequence"][idx], t)
        rate_text = " ".join(
            f"{fps}fps {r['fall_detected']}/{r['fall_total']}f"
            f" {r['adl_false_alarms']}/{r['adl_total']}a"
            for fps, r in sorted(tune_by_rate.items())
        )
        print(f"seed {seed}: tune t={t:.2f} {rate_text} AUC={auc:.3f}", flush=True)
        # Selection stays on the reference rate (the deployed default); the
        # other-rate numbers above are reported but not used to pick the seed,
        # because group 4 has only six falls and selection noise dominates.
        score = (s["fall_detected"] - 100 * s["adl_false_alarms"], auc)
        if best is None or score > best["score"]:
            best = {"seed": seed, "model": model, "threshold": t, "sweep": sweep,
                    "score": score, "tune": s, "tune_auc": auc,
                    "tune_by_rate": {str(f): r for f, r in tune_by_rate.items()}}

    seed, model, threshold = best["seed"], best["model"], best["threshold"]
    print("selected seed", seed, "threshold", threshold, flush=True)

    module = ExportModule(model, mean, var)
    out_model = Path(args.out_model)
    details = convert(module, out_model)
    print("converted", out_model, json.dumps(details, indent=2))

    # Per-fps test evaluation of the exported TFLite graph.
    rng = np.random.default_rng(0)
    test_report = {}
    for fps, w in all_windows.items():
        m = test_mask(w)
        lite8, _ = tflite_probe(out_model, w["x"][m])
        p = p_fall(lite8)
        s = sequence_stats(p, w["sequence"][m], threshold)
        lie = w["posture"][m] == 1
        fire_lie = float((p[lie] >= threshold).mean()) if lie.any() else 0.0
        adl_lie = (w["adl"][m]) & lie
        fire_adl_lie = float((p[adl_lie] >= threshold).mean()) if adl_lie.any() else 0.0
        test_report[fps] = {
            **s,
            "window_auc": window_auc(p, w["y"][m]),
            "event_frame_metrics": event_frame_metrics(p, w["y"][m], threshold),
            "lying_fire_rate": fire_lie,
            "adl_lying_fire_rate": fire_adl_lie,
        }
        print(f"test {fps:2d} fps: fall {s['fall_detected']}/{s['fall_total']} "
              f"adl {s['adl_false_alarms']}/{s['adl_total']} "
              f"AUC={test_report[fps]['window_auc']:.3f} "
              f"lyingFire={fire_lie:.3f}", flush=True)

    # Frame-level parity on a fixed random sample of reference-speed windows.
    ref = per_stride[REFERENCE_FPS]
    m = test_mask(ref)
    xs_std = prep(ref, m)
    idx = rng.choice(len(xs_std), size=min(400, len(xs_std)), replace=False)
    keras_two = model.predict(xs_std[idx], verbose=0)
    lite8, lite_io = tflite_probe(out_model, ref["x"][m][idx])
    # Export order is [FALL, ...], index 6 = NORMAL; Keras is [NORMAL, FALL].
    delta = float(np.abs(lite8[:, [6, 0]] - keras_two).max())
    print("max |tflite - keras| on [NORMAL,FALL] logits:", delta)

    forbidden = {"READ_VARIABLE", "VAR_HANDLE", "ASSIGN_VARIABLE", "SELECT_TF_OPS"}
    ops_ok = not (set(details["ops"]) & forbidden)
    ref = test_report[REFERENCE_FPS]
    gate = {
        "tune_zero_adl": best["tune"]["adl_false_alarms"] == 0,
        "reference_fall_recall": ref["fall_detected"] / max(ref["fall_total"], 1) >= 5 / 6,
        "reference_adl_false_alarms": ref["adl_false_alarms"] == 0,
        "other_fps_fall_recall": all(
            r["fall_detected"] / max(r["fall_total"], 1) >= 4 / 6
            for f, r in test_report.items() if f != REFERENCE_FPS
        ),
        "other_fps_adl_false_alarms": all(
            r["adl_false_alarms"] <= 1
            for f, r in test_report.items() if f != REFERENCE_FPS
        ),
        "ops_ok": ops_ok,
        "parity": delta < 1e-3,
    }
    ok = all(gate.values())
    print("PASS" if ok else "FAIL", json.dumps(gate))
    print(json.dumps(test_report, indent=2)[:2000])

    report = {
        "dataset": "UR Fall Detection Dataset (URFD), cam0 RGB previews",
        "source": "https://fenix.ur.edu.pl/~mkepski/ds/data/",
        "license": "CC BY-NC-SA 4.0 (research use approved by operator)",
        "contract": {"input": [1, WINDOW, FEATURE_DIM], "output": [1, 8],
                     "class_map": {"0": "FALL", "6": "NORMAL", "7": "UNKNOWN",
                                   "1_5": -30}},
        "split": {"fit_groups": [1, 2, 3], "tune_group": 4, "test_group": 5},
        "features": {"dim": FEATURE_DIM, "keypoints": KEYPOINTS,
                     "delta_keypoints": list(DELTA_KEYPOINTS),
                     "smoothing": float(SMOOTHING),
                     "window": WINDOW,
                     "canonicalisation": "torso centroid + mean shoulder-hip length"},
        "fps_trained": args.fps,
        "fps_strides": FPS_STRIDE,
        "label_rule": "FALL = posture 0 inside fall-*; ADL lie-downs and "
                      "post-fall lying are outside the event label",
        "seeds": args.seeds,
        "selected_seed": seed,
        "threshold": threshold,
        "threshold_sweep": best["sweep"],
        "tune": {"sequence": best["tune"], "window_auc": best["tune_auc"],
                 "by_rate": best.get("tune_by_rate")},
        "test": test_report,
        "tflite": details,
        "tflite_io": lite_io,
        "max_logit_delta": delta,
        "gate": gate,
        "pass": ok,
    }
    Path(args.report).write_text(json.dumps(report, indent=2))

    if args.install:
        if not ok:
            print("not installed: gate failed")
            return
        expected = [
            (STAGED_DETECTOR, [1, 320, 320, 3], [1, 20, 6]),
            (STAGED_POSE, [1, 320, 320, 3], [1, 51]),
            (out_model, [1, WINDOW, FEATURE_DIM], [1, 8]),
        ]
        for path, want_in, want_out in expected:
            if not path.exists():
                print(f"not installed: missing staged artifact {path}")
                return
            io = ios_of(path)
            if io["input"] != want_in or io["output"] != want_out:
                print(f"not installed: {path} has {io}")
                return
        ASSETS.mkdir(parents=True, exist_ok=True)
        for src, name in ((STAGED_DETECTOR, "vision_detector.tflite"),
                          (STAGED_POSE, "vision_pose.tflite"),
                          (out_model, "vision_temporal.tflite")):
            dst = ASSETS / name
            dst.write_bytes(src.read_bytes())
            print("installed", dst, hashlib.sha256(dst.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
