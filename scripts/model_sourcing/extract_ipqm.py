#!/usr/bin/env python3
"""Extract IPqM-Fall chest-phone windows into the app's [32, 9] motion tensor.

Dataset: IPqM-Fall, Zenodo 10.5281/zenodo.24654271, CC BY-4.0.
Only the chest-phone (LG Velvet) accel+gyro is used, because the app reads the
phone IMU. The dataset's prepared grid is 50 Hz; this script linearly resamples
to the app's 100 Hz and reproduces MotionClassifier.encodeWindow exactly
(state reset per 32-step window, ALPHA=0.8, clip +/-32).

Labels: fall intervals -> FALL, all other intervals -> NORMAL. No synthetic
samples are created; every window is a real recording window.

Usage:
    python3 scripts/model_sourcing/extract_ipqm.py \
        --data /tmp/ipqm/IPqM-Fall --out /tmp/ipqm/motion.npz
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

FS_IN = 50
FS_OUT = 100
STEPS = 32
FEATURES = 9
ALPHA = 0.8
CLIP = 32.0

COLS = [
    "chest_ax", "chest_ay", "chest_az",
    "chest_wx", "chest_wy", "chest_wz",
]


def resample_100(df: pd.DataFrame) -> np.ndarray:
    """Linear 50 Hz -> 100 Hz for the six chest channels."""
    n = len(df)
    t_in = np.arange(n, dtype=np.float64) / FS_IN
    t_out = np.arange(0, n * 2, dtype=np.float64) / FS_OUT
    out = np.stack(
        [np.interp(t_out, t_in, df[c].to_numpy(dtype=np.float64)) for c in COLS],
        axis=1,
    )
    return out.astype(np.float32)


def encode_window(win: np.ndarray) -> np.ndarray:
    """Exact parity with MotionClassifier.encodeWindow (Kotlin)."""
    if win.shape != (STEPS, 6):
        raise ValueError(f"expected ({STEPS}, 6), got {win.shape}")
    out = np.zeros((STEPS, FEATURES), dtype=np.float32)
    lx = ly = lz = 0.0
    for t in range(STEPS):
        ax_raw, ay_raw, az_raw, gx_raw, gy_raw, gz_raw = win[t]
        lx = ALPHA * lx + (1.0 - ALPHA) * ax_raw
        ly = ALPHA * ly + (1.0 - ALPHA) * ay_raw
        lz = ALPHA * lz + (1.0 - ALPHA) * az_raw
        ax = float(np.clip(ax_raw - lx, -CLIP, CLIP))
        ay = float(np.clip(ay_raw - ly, -CLIP, CLIP))
        az = float(np.clip(az_raw - lz, -CLIP, CLIP))
        gx = float(np.clip(gx_raw, -CLIP, CLIP))
        gy = float(np.clip(gy_raw, -CLIP, CLIP))
        gz = float(np.clip(gz_raw, -CLIP, CLIP))
        out[t, 0] = ax
        out[t, 1] = ay
        out[t, 2] = az
        out[t, 3] = gx
        out[t, 4] = gy
        out[t, 5] = gz
        out[t, 6] = np.sqrt(ax * ax + ay * ay + az * az)
        out[t, 7] = np.sqrt(gx * gx + gy * gy + gz * gz)
        out[t, 8] = out[t, 6] - np.sqrt(lx * lx + ly * ly + lz * lz)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/ipqm/IPqM-Fall")
    ap.add_argument("--out", default="/tmp/ipqm/motion.npz")
    ap.add_argument("--normal-stride", type=int, default=100,
                    help="100 Hz stride when sampling NORMAL windows (default 1 s)")
    ap.add_argument("--normal-per-fall", type=int, default=6,
                    help="cap NORMAL windows per subject at this multiple of fall windows")
    ap.add_argument("--val-subjects", default="ID13,ID14,ID15")
    args = ap.parse_args()

    root = Path(args.data)
    rec = pd.read_csv(root / "recordings_annotated.csv")
    val_subjects = {s.strip() for s in args.val_subjects.split(",") if s.strip()}

    X_train, y_train, s_train = [], [], []
    X_val, y_val, s_val = [], [], []
    stats = {}

    for pq in sorted(root.glob("ID*.parquet"), key=lambda p: int("".join(c for c in p.stem if c.isdigit()))):
        sid = pq.stem
        df = pd.read_parquet(pq, columns=COLS)
        stream = resample_100(df)
        n = len(stream)
        subject_rec = rec[rec["subject_id"] == sid].sort_values("start_index")
        fall_intervals = subject_rec[subject_rec["label"].str.startswith("fall")]
        fall_mask = np.zeros(n, dtype=bool)
        for _, row in fall_intervals.iterrows():
            s = min(n, int(row["start_index"]) * 2)
            e = min(n, int(row["end_index"]) * 2)
            fall_mask[s:e] = True

        fall_windows: list[np.ndarray] = []
        for _, row in fall_intervals.iterrows():
            s = int(row["start_index"]) * 2
            e = min(n, int(row["end_index"]) * 2)
            if e - s < STEPS:
                continue
            seg = stream[s:e]
            mag = np.sqrt((seg[:, :3] ** 2).sum(axis=1))
            peak = s + int(np.argmax(mag))
            # windows that end at or just after the impact, covering the descent
            for off in (-16, -8, 0, 8, 16):
                start = peak - STEPS + off
                if start < s:
                    start = s
                if start + STEPS > e:
                    start = e - STEPS
                if 0 <= start <= n - STEPS:
                    fall_windows.append(encode_window(stream[start:start + STEPS]))

        normal_windows: list[np.ndarray] = []
        for _, row in subject_rec[~subject_rec["label"].str.startswith("fall")].iterrows():
            s = int(row["start_index"]) * 2
            e = min(n, int(row["end_index"]) * 2)
            for start in range(s, max(s, e - STEPS) + 1, args.normal_stride):
                if start + STEPS > e or start < 0:
                    continue
                if fall_mask[start:start + STEPS].any():
                    continue
                normal_windows.append(encode_window(stream[start:start + STEPS]))

        rng = np.random.default_rng(abs(hash(sid)) % (2**32))
        cap = max(len(fall_windows), 1) * args.normal_per_fall
        if len(normal_windows) > cap:
            idx = rng.choice(len(normal_windows), size=cap, replace=False)
            normal_windows = [normal_windows[i] for i in idx]

        Xs = np.stack(fall_windows + normal_windows)
        ys = np.array([0] * len(fall_windows) + [1] * len(normal_windows), dtype=np.int64)
        order = rng.permutation(len(ys))
        Xs, ys = Xs[order], ys[order]

        if sid in val_subjects:
            X_val.append(Xs); y_val.append(ys); s_val += [sid] * len(ys)
        else:
            X_train.append(Xs); y_train.append(ys); s_train += [sid] * len(ys)

        stats[sid] = {
            "fall_intervals": int(len(fall_intervals)),
            "fall_windows": int(len(fall_windows)),
            "normal_windows": int(len(normal_windows)),
            "split": "val" if sid in val_subjects else "train",
        }

    X_train = np.concatenate(X_train).astype(np.float32)
    y_train = np.concatenate(y_train)
    X_val = np.concatenate(X_val).astype(np.float32)
    y_val = np.concatenate(y_val)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out,
        X_train=X_train, y_train=y_train,
        X_val=X_val, y_val=y_val,
        subject_train=np.array(s_train), subject_val=np.array(s_val),
    )

    meta = {
        "dataset": "IPqM-Fall",
        "doi": "10.5281/zenodo.24654271",
        "license": "CC BY-4.0",
        "sensor": "chest-phone (LG Velvet), accel+gyro",
        "input_hz": FS_IN,
        "app_hz": FS_OUT,
        "steps": STEPS,
        "features": FEATURES,
        "alpha": ALPHA,
        "clip": CLIP,
        "labels": {"0": "FALL", "1": "NORMAL", "abstain": "SUDDEN_IMPACT, MEDICAL_DISTRESS, VERBAL_DISTRESS, PHYSICAL_ASSAULT, FIRE_OR_SMOKE"},
        "split": {"train": sorted(set(s_train) - val_subjects), "val": sorted(val_subjects)},
        "counts": {
            "train": {"fall": int((y_train == 0).sum()), "normal": int((y_train == 1).sum())},
            "val": {"fall": int((y_val == 0).sum()), "normal": int((y_val == 1).sum())},
        },
        "subjects": stats,
        "out": str(out),
    }
    (out.with_suffix(".json")).write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta["counts"], indent=2))
    print("train", X_train.shape, "val", X_val.shape)
    print("wrote", out, "and", out.with_suffix(".json"))


if __name__ == "__main__":
    main()
