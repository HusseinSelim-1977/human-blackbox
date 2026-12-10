#!/usr/bin/env python3
"""Reference log-mel front end that matches AudioClassifier.logMel (Kotlin).

Any audio head trained for the app must be fed features from exactly this
function; the Kotlin implementation is the runtime authority and this file is
its byte-for-byte algorithmic twin.

Contract
--------
input : float32 PCM, shape (15360,) in [-1, 1] (960 ms at 16 kHz)
output: float32 log-mel, shape (1, 96, 64, 1)

steps
-----
1. Split 15,360 samples into 96 contiguous 10 ms frames (160 samples, no hop).
2. Hann-window each frame (periodic Hann, denominator N-1).
3. Zero-pad to a 512-point FFT; power = |X|^2 / 512, bins 0..256.
4. Apply 64 triangular HTK-mel filters spanning 0..8,000 Hz.
5. Natural-log compress each band with a 1e-8 floor.

There are no learned or dataset-derived constants in this file.

Usage:
    python3 scripts/model_sourcing/audio_features.py --selftest
"""
from __future__ import annotations

import argparse
import math

import numpy as np

SAMPLE_RATE_HZ = 16_000
WINDOW_SAMPLES = 15_360
FRAME_COUNT = 96
MEL_BINS = 64
FRAME_SAMPLES = 160
FFT_SIZE = 512
LOG_FLOOR = 1e-8


def _hann() -> np.ndarray:
    return 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(FRAME_SAMPLES) / (FRAME_SAMPLES - 1))


def _mel_filters() -> np.ndarray:
    mel_min = 2595.0 * math.log10(1.0 + 0.0 / 700.0)
    mel_max = 2595.0 * math.log10(1.0 + (SAMPLE_RATE_HZ / 2.0) / 700.0)

    def mel_to_hz(mel: float) -> float:
        return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

    edges = np.array(
        [mel_to_hz(mel_min + (mel_max - mel_min) * i / (MEL_BINS + 1)) for i in range(MEL_BINS + 2)]
    )
    freqs = np.arange(FFT_SIZE // 2 + 1) * SAMPLE_RATE_HZ / FFT_SIZE
    filters = np.zeros((MEL_BINS, FFT_SIZE // 2 + 1), dtype=np.float32)
    for m in range(MEL_BINS):
        for b, freq in enumerate(freqs):
            if freq <= edges[m] or freq >= edges[m + 2]:
                continue
            if freq <= edges[m + 1]:
                filters[m, b] = (freq - edges[m]) / (edges[m + 1] - edges[m])
            else:
                filters[m, b] = (edges[m + 2] - freq) / (edges[m + 2] - edges[m + 1])
    return filters


_HANN = _hann()
_FILTERS = _mel_filters()


def log_mel(pcm: np.ndarray) -> np.ndarray:
    """Return (1, 96, 64, 1) float32 log-mel for one 960 ms window."""
    pcm = np.asarray(pcm, dtype=np.float32).reshape(-1)
    if pcm.size != WINDOW_SAMPLES:
        raise ValueError(f"expected {WINDOW_SAMPLES} PCM samples, got {pcm.size}")
    out = np.empty((FRAME_COUNT, MEL_BINS), dtype=np.float32)
    for frame in range(FRAME_COUNT):
        start = frame * FRAME_SAMPLES
        buf = np.zeros(FFT_SIZE, dtype=np.float64)
        buf[:FRAME_SAMPLES] = pcm[start:start + FRAME_SAMPLES] * _HANN
        spectrum = np.fft.rfft(buf)
        power = (spectrum.real ** 2 + spectrum.imag ** 2) / FFT_SIZE
        energy = _FILTERS @ power
        out[frame] = np.log(np.maximum(energy, LOG_FLOOR))
    return out.reshape(1, FRAME_COUNT, MEL_BINS, 1)


def _selftest() -> None:
    t = np.arange(WINDOW_SAMPLES) / SAMPLE_RATE_HZ
    tone = 0.5 * np.sin(2.0 * np.pi * 1000.0 * t).astype(np.float32)
    tone_mel = log_mel(tone)
    peak_band = int(tone_mel.mean(axis=(0, 3)).argmax())
    silence = log_mel(np.zeros(WINDOW_SAMPLES, dtype=np.float32))
    noise = log_mel(np.random.default_rng(0).normal(0.0, 0.1, WINDOW_SAMPLES).astype(np.float32))
    print("shape", tone_mel.shape, "dtype", tone_mel.dtype)
    print("1 kHz peak band", peak_band)
    print("silence min/unique", float(silence.min()), np.unique(silence.round(3))[:3].tolist())
    print("noise band-mean range", float(noise.mean(axis=(0, 3)).min()),
          float(noise.mean(axis=(0, 3)).max()))
    assert tone_mel.shape == (1, FRAME_COUNT, MEL_BINS, 1)
    assert np.isfinite(tone_mel).all() and np.isfinite(noise).all()
    assert abs(float(silence.min()) - math.log(LOG_FLOOR)) < 1e-6
    assert peak_band > 0
    print("selftest OK")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        _selftest()
    else:
        ap.print_help()
