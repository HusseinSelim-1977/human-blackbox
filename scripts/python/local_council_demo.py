"""Deterministic, offline demo of the local council/thought/latency JSON shape.

This CLI is a local heuristic over SYNTHETIC input only. It does not run an
Android app, a sensor, a TFLite model, a device benchmark or any trained
inference. Every number it prints is either an operator-supplied synthetic
number or a seeded placeholder; nothing is a measurement and nothing supports
a reliability, accuracy or latency claim.

Example (all flags optional; --camera accepts an optional true/false value):

    python3 scripts/python/local_council_demo.py --audio 0.8 --imu 0.2 --camera true --seed 7
"""

from __future__ import annotations

import argparse
import json
import math
import random
from typing import Any

SOURCE = "local_heuristic_synthetic_input"
DISCLAIMER = (
    "Synthetic input and seeded heuristic placeholders only: not device "
    "measurements, not trained-model results, and no reliability claim."
)


def _unit_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from exc
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise argparse.ArgumentTypeError("expected a finite number in [0, 1]")
    return number


def _optional_bool(value: str | None) -> bool:
    if value is None:
        return True
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise argparse.ArgumentTypeError(f"expected true/false, got {value!r}")


def _nearest_rank_p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _label(value: float | bool | None, supplied: bool, surrogate: float | bool) -> dict[str, Any]:
    return {
        "value": value if supplied else surrogate,
        "supplied": supplied,
        "origin": "operator-supplied synthetic number" if supplied else "seeded synthetic surrogate",
    }


def build_demo(audio: float | None, imu: float | None, camera: bool | None, seed: int) -> dict[str, Any]:
    """Return a deterministic JSON-ready record; no timing or model call occurs."""
    rng = random.Random(seed)
    surrogate_audio = round(rng.random(), 6)
    surrogate_imu = round(rng.random(), 6)
    surrogate_camera = bool(rng.getrandbits(1))

    a = _label(audio, audio is not None, surrogate_audio)
    m = _label(imu, imu is not None, surrogate_imu)
    c = _label(camera, camera is not None, surrogate_camera)

    audio_score = float(a["value"])
    imu_score = float(m["value"])
    camera_score = 1.0 if c["value"] else 0.0

    # Illustrative weighted score only. These weights are NOT calibrated and
    # are not claimed to match any deployed fusion component.
    fused = 0.40 * audio_score + 0.35 * imu_score + 0.25 * camera_score

    stage_latency_ms = [round(1.0 + 2.0 * rng.random(), 3) for _ in range(5)]
    mean_latency_ms = math.fsum(stage_latency_ms) / len(stage_latency_ms)
    variance = math.fsum((value - mean_latency_ms) ** 2 for value in stage_latency_ms) / len(
        stage_latency_ms
    )
    deviation = math.sqrt(variance)
    z_score = 0.0 if deviation == 0.0 else (stage_latency_ms[-1] - mean_latency_ms) / deviation
    mean_latency_ms = round(mean_latency_ms, 3)
    p95_latency_ms = round(_nearest_rank_p95(stage_latency_ms), 3)
    think_ms = round(math.fsum(stage_latency_ms[:4]), 3)
    respond_ms = round(math.fsum(stage_latency_ms), 3)

    council_messages = [
        {
            "bot": "audio_heuristic",
            "message": f"Synthetic audio input {audio_score:.3f}; no waveform or audio model was read.",
        },
        {
            "bot": "imu_heuristic",
            "message": f"Synthetic IMU input {imu_score:.3f}; no accelerometer stream was read.",
        },
        {
            "bot": "vision_heuristic",
            "message": f"Synthetic camera flag {bool(c['value'])}; no frame or vision model was read.",
        },
        {
            "bot": "fusion_heuristic",
            "message": (
                f"Illustrative fused score {fused:.3f}; local timing z-score "
                f"{z_score:.3f} describes synthetic latency variation only."
            ),
        },
    ]

    thought_entries = [
        {
            "step": 1,
            "stage": "observe",
            "entry": "Inputs are synthetic numbers or seeded surrogates; no adapter was invoked.",
            "placeholder_latency_ms": stage_latency_ms[0],
        },
        {
            "step": 2,
            "stage": "score",
            "entry": "Per-modality heuristic scores were computed from synthetic values.",
            "placeholder_latency_ms": stage_latency_ms[1],
        },
        {
            "step": 3,
            "stage": "compare",
            "entry": "Illustrative z-score compares the last synthetic stage latency with its window.",
            "placeholder_latency_ms": stage_latency_ms[2],
        },
        {
            "step": 4,
            "stage": "vote",
            "entry": "Council messages were formatted; no bot voted on a real event.",
            "placeholder_latency_ms": stage_latency_ms[3],
        },
        {
            "step": 5,
            "stage": "respond",
            "entry": "Response payload assembled; respond_ms includes the synthetic respond stage.",
            "placeholder_latency_ms": stage_latency_ms[4],
        },
    ]

    return {
        "source": SOURCE,
        "disclaimer": DISCLAIMER,
        "seed": seed,
        "inputs": {"audio": a, "imu": m, "camera": c},
        "effective_synthetic_inputs": {
            "audio": audio_score,
            "imu": imu_score,
            "camera": bool(c["value"]),
        },
        "council_messages": council_messages,
        "thought_entries": thought_entries,
        "latency_samples_ms": stage_latency_ms,
        "mean_latency_ms": mean_latency_ms,
        "p95_latency_ms": p95_latency_ms,
        "p95_method": "nearest-rank over synthetic stage placeholders",
        "z_score": round(z_score, 6),
        "z_score_definition": "(last_placeholder_latency_ms - mean_latency_ms) / population_std_ms",
        "z_score_baseline": {
            "kind": "rolling window of synthetic stage latency placeholders",
            "population_std_ms": round(deviation, 6),
            "zero_when_std_is_zero": True,
        },
        "think_ms": think_ms,
        "respond_ms": respond_ms,
        "timing_kind": "seeded placeholders; not stopwatch timings",
        "model_inference_performed": False,
        "device_measurement_performed": False,
        "trained_model_result": False,
        "reliability_claim": "none",
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog=DISCLAIMER,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--audio", type=_unit_float, help="synthetic audio score in [0, 1]; not sensor data")
    parser.add_argument("--imu", type=_unit_float, help="synthetic IMU score in [0, 1]; not sensor data")
    parser.add_argument(
        "--camera",
        nargs="?",
        type=_optional_bool,
        const=True,
        default=None,
        metavar="BOOL",
        help="synthetic camera flag: --camera (=true), --camera true, or --camera false",
    )
    parser.add_argument("--seed", type=int, default=0, help="seed for all synthetic surrogates and placeholders (default: 0)")
    args = parser.parse_args()
    print(json.dumps(build_demo(args.audio, args.imu, args.camera, args.seed), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
