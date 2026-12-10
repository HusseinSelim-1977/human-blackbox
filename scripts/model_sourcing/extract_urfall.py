#!/usr/bin/env python3
"""Extract app-parity temporal features from the UR Fall Detection dataset.

Source: https://fenix.ur.edu.pl/~mkepski/ds/data/ (CC BY-NC-SA 4.0).
Research use approved by the operator. Raw videos are downloaded to /tmp and
never committed; only the derived keypoint features may leave this script.

The extraction deliberately mirrors the Android runtime:

1. `BitmapVisionFrameConverter` centre-crops the camera frame to a square, then
   bilinearly scales to 320x320. UR Fall previews are 640x240 side-by-side
   (depth | RGB); the RGB half is 320x240, so the equivalent square is the
   centre 240x240 of that half, scaled to 320x320.
2. `VisionClassifier.normalise` divides RGB bytes by 255.
3. The staged MoveNet Lightning wrapper returns 17 interleaved (y, x, score)
   keypoints for the 320x320 frame.
4. `VisionClassifier.temporalFeatures` smooths keypoints with SMOOTHING=0.65
   (state reset per sequence, matching classifier construction) and emits
   17*2 coordinates plus |delta| for keypoints [0,5,6,7,11,12].

Labels come from the official cam0 annotation CSVs bundled with the dataset.
The dataset page defines column 3 as *posture*: -1 = not lying, 0 = the person
is falling, 1 = lying on the ground. Fall sequences therefore map -1 to NORMAL
and 0/1 to FALL. ADL sequences are NORMAL for every frame, even when the
subject lies down voluntarily and the column reads 1; otherwise intentional
lying would be trained as a fall. Frames absent from the CSV are skipped
rather than guessed.

Usage:
    python3 scripts/model_sourcing/extract_urfall.py --download
    python3 scripts/model_sourcing/extract_urfall.py --videos /tmp/urfall/videos
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import numpy as np

BASE = "https://fenix.ur.edu.pl/~mkepski/ds/data/"
SEQUENCES = [f"fall-{i:02d}" for i in range(1, 31)] + [f"adl-{i:02d}" for i in range(1, 41)]
SMOOTHING = np.float32(0.65)
DELTA_KEYPOINTS = (0, 5, 6, 7, 11, 12)
INPUT_SIZE = 320
KEYPOINTS = 17
FEATURE_DIM = KEYPOINTS * 2 + 2 * len(DELTA_KEYPOINTS)

# Group ids follow the dataset's recording sessions (annotations/subjects.csv in
# the MahranAmor mirror lists the same grouping). Groups 4 and 5 are held out.
GROUP_BY_SEQUENCE: dict[str, int] = {}
for _i in range(1, 12):
    GROUP_BY_SEQUENCE[f"adl-{_i:02d}"] = 1
for _i in range(12, 24):
    GROUP_BY_SEQUENCE[f"adl-{_i:02d}"] = 2
for _i in range(24, 30):
    GROUP_BY_SEQUENCE[f"adl-{_i:02d}"] = 3
for _i in range(30, 31):
    GROUP_BY_SEQUENCE[f"adl-{_i:02d}"] = 4
for _i in range(36, 41):
    GROUP_BY_SEQUENCE[f"adl-{_i:02d}"] = 4
for _i in range(31, 36):
    GROUP_BY_SEQUENCE[f"adl-{_i:02d}"] = 5
for _i in range(1, 31):
    GROUP_BY_SEQUENCE[f"fall-{_i:02d}"] = (_i - 1) // 6 + 1


def _fetch(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as src, open(tmp, "wb") as out:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)


def download(videos: Path, labels: Path) -> dict[str, str]:
    """Fetch the 70 preview mp4s and both annotation CSVs; return sha256 map."""
    labels.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for name in ("urfall-cam0-falls.csv", "urfall-cam0-adls.csv"):
        dest = labels / name
        _fetch(BASE + name, dest)
        hashes[name] = hashlib.sha256(dest.read_bytes()).hexdigest()
    for n, seq in enumerate(SEQUENCES, 1):
        dest = videos / f"{seq}-cam0.mp4"
        _fetch(BASE + f"{seq}-cam0.mp4", dest)
        hashes[dest.name] = hashlib.sha256(dest.read_bytes()).hexdigest()
        print(f"[{n}/{len(SEQUENCES)}] {seq}", flush=True)
    return hashes


def read_labels(labels_dir: Path) -> dict[str, dict[int, int]]:
    """seq -> {1-based frame -> raw posture}: -1 not lying, 0 falling, 1 lying."""
    out: dict[str, dict[int, int]] = {}
    for name in ("urfall-cam0-falls.csv", "urfall-cam0-adls.csv"):
        path = labels_dir / name
        if not path.exists():
            raise SystemExit(f"missing annotations: {path}")
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            parts = line.split(",")
            seq, frame, label = parts[0], int(parts[1]), int(parts[2])
            if label not in (-1, 0, 1):
                raise SystemExit(f"unexpected label {label} in {name}")
            out.setdefault(seq, {})[frame] = label
    return out


def _frames(video: Path) -> np.ndarray:
    """Decode 320x320 RGB frames with the app's crop-then-scale geometry."""
    vf = "crop=320:240:320:0,crop=240:240:40:0,scale=320:320:flags=bilinear"
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video),
            "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        check=True,
        stdout=subprocess.PIPE,
    )
    raw = np.frombuffer(proc.stdout, dtype=np.uint8)
    if raw.size % (INPUT_SIZE * INPUT_SIZE * 3) != 0:
        raise SystemExit(f"unexpected frame bytes for {video}")
    return raw.reshape(-1, INPUT_SIZE, INPUT_SIZE, 3).astype(np.float32) / np.float32(255.0)


class TemporalFeatures:
    """Exact Python twin of VisionClassifier.temporalFeatures."""

    def __init__(self) -> None:
        self.smoothed = np.zeros(KEYPOINTS * 3, dtype=np.float32)
        self.previous = np.zeros(KEYPOINTS * 3, dtype=np.float32)

    def __call__(self, raw: np.ndarray) -> np.ndarray:
        raw = np.asarray(raw, dtype=np.float32).reshape(KEYPOINTS * 3)
        self.smoothed = SMOOTHING * self.smoothed + (np.float32(1.0) - SMOOTHING) * raw
        out = np.empty(FEATURE_DIM, dtype=np.float32)
        cursor = 0
        for k in range(KEYPOINTS):
            out[cursor] = self.smoothed[k * 3]
            out[cursor + 1] = self.smoothed[k * 3 + 1]
            cursor += 2
        for k in DELTA_KEYPOINTS:
            out[cursor] = abs(self.smoothed[k * 3] - self.previous[k * 3])
            out[cursor + 1] = abs(self.smoothed[k * 3 + 1] - self.previous[k * 3 + 1])
            cursor += 2
        self.previous = self.smoothed.copy()
        return out


def extract(videos: Path, labels_dir: Path, pose_path: Path) -> dict:
    import tensorflow as tf

    labels = read_labels(labels_dir)
    interp = tf.lite.Interpreter(model_path=str(pose_path))
    interp.allocate_tensors()
    in_detail = interp.get_input_details()[0]
    out_detail = interp.get_output_details()[0]
    if in_detail["shape"].tolist() != [1, INPUT_SIZE, INPUT_SIZE, 3]:
        raise SystemExit(f"unexpected pose input {in_detail['shape']}")
    if out_detail["shape"].tolist() != [1, KEYPOINTS * 3]:
        raise SystemExit(f"unexpected pose output {out_detail['shape']}")

    feats, ys, seqs, frames, groups, scores, raw_kp, postures = [], [], [], [], [], [], [], []
    per_sequence: dict[str, dict] = {}
    for seq in SEQUENCES:
        video = videos / f"{seq}-cam0.mp4"
        if not video.exists():
            raise SystemExit(f"missing video: {video}")
        frame_labels = labels.get(seq, {})
        frames_rgb = _frames(video)
        state = TemporalFeatures()
        kept = falls = 0
        for idx, rgb in enumerate(frames_rgb):
            frame_no = idx + 1
            raw_label = frame_labels.get(frame_no)
            if raw_label is None:
                continue
            # ADL posture is not an event: lying down voluntarily is NORMAL.
            label = 0 if seq.startswith("adl-") else (0 if raw_label == -1 else 1)
            interp.set_tensor(in_detail["index"], rgb[None])
            interp.invoke()
            keypoints = interp.get_tensor(out_detail["index"])[0]
            feats.append(state(keypoints))
            raw_kp.append(np.asarray(keypoints, dtype=np.float32).reshape(KEYPOINTS, 3).copy())
            scores.append(np.asarray(keypoints, dtype=np.float32).reshape(KEYPOINTS, 3)[:, 2].copy())
            ys.append(label)
            postures.append(raw_label)
            seqs.append(seq)
            frames.append(frame_no)
            groups.append(GROUP_BY_SEQUENCE[seq])
            kept += 1
            falls += label
        per_sequence[seq] = {"frames": len(frames_rgb), "labelled": kept, "fall": falls}
        print(f"{seq}: {len(frames_rgb)} frames, {kept} labelled, {falls} fall", flush=True)

    return {
        "features": np.stack(feats).astype(np.float32),
        "labels": np.asarray(ys, dtype=np.int8),
        "posture": np.asarray(postures, dtype=np.int8),
        "sequence": np.asarray(seqs),
        "frame": np.asarray(frames, dtype=np.int32),
        "group": np.asarray(groups, dtype=np.int8),
        "keypoint_scores": np.stack(scores).astype(np.float32),
        "keypoints": np.stack(raw_kp).astype(np.float32),
        "per_sequence": per_sequence,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--videos", default="/tmp/urfall/videos")
    ap.add_argument("--labels", default="/tmp/urfall/labels")
    ap.add_argument("--pose", default="/tmp/models/pose_wrapped.tflite")
    ap.add_argument("--out", default="/tmp/urfall/temporal.npz")
    ap.add_argument("--report", default="/tmp/urfall/temporal_extract.json")
    args = ap.parse_args()

    videos = Path(args.videos)
    labels_dir = Path(args.labels)
    hashes = download(videos, labels_dir) if args.download else {}
    data = extract(videos, labels_dir, Path(args.pose))

    out = Path(args.out)
    np.savez_compressed(out, **{k: v for k, v in data.items() if k != "per_sequence"})
    report = {
        "dataset": "UR Fall Detection Dataset (URFD), cam0 RGB",
        "source": BASE,
        "license": "CC BY-NC-SA 4.0 (research use approved by operator)",
        "pose_model": str(args.pose),
        "feature_dim": FEATURE_DIM,
        "smoothing": float(SMOOTHING),
        "delta_keypoints": list(DELTA_KEYPOINTS),
        "labels": "fall sequences: -1=NORMAL, 0/1=FALL; adl sequences: all NORMAL",
        "posture": "raw CSV column 3 per frame (-1 not lying, 0 falling, 1 lying)",
        "split_groups": {"fit": [1, 2, 3], "tune": [4], "test": [5]},
        "sequences": data["per_sequence"],
        "samples": int(data["labels"].size),
        "fall_frames": int(data["labels"].sum()),
        "sha256_downloads": hashes,
    }
    Path(args.report).write_text(json.dumps(report, indent=2))
    print(json.dumps({k: report[k] for k in ("samples", "fall_frames", "feature_dim")}, indent=2))
    print("wrote", out, "and", args.report)


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10+ required")
    main()
