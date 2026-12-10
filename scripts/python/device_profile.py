"""Summarise operator-supplied Android device-profile exports.

SUPPLIED-DATA-ONLY: this script never runs the app, a device, a benchmark or a
profiler, and it never synthesises a sample. It reads exports the operator
already captured and reports descriptive statistics. Any input that was not
supplied is labelled ``"status": "UNMEASURED"`` with null statistics.

Accepted inputs (all optional; pass any subset):

  --latency-csv     Perfetto-derived latency CSV in milliseconds. A header
                    column named latency_ms / elapsed_ms / duration_ms / ms
                    (or --latency-column), or a single numeric column.
  --meminfo         ``dumpsys meminfo`` text. Prefers ``Total PSS: <n> K``
                    summary lines and falls back to ``TOTAL <n>`` rows only when
                    no summary line exists, so one dump is not counted twice.
                    Thousands separators (``85,000``) are accepted.
  --batterystats    ``dumpsys batterystats`` text. Reads the battery-level
                    series from ``Battery History`` rows (0-100), accepting both
                    ``to HH:MM:SS: <level> (n)`` and ``(n) <level>`` forms.
  --thermal         ``dumpsys thermalservice`` text. Reads ``Temperature{...}``
                    ``mValue=<n>`` entries (cooling-device ``mValue`` values are
                    ignored) and ``Temperature: <n>`` entries in degrees Celsius.

Statistics are nearest-rank percentiles, matching the Kotlin/Python benchmark
helpers: p50 index = ceil(0.50 * n) - 1, p95 index = ceil(0.95 * n) - 1.
Values are echoed exactly as parsed from the export; nothing is interpolated,
estimated or backfilled.

Outputs: ``--json-out`` and/or ``--markdown-out`` write the summary. With
neither flag the JSON and Markdown summaries are printed to stdout.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "device-profile-1.0.0"
SENTINEL = "[INSERT MEASURED VALUE]"
UNMEASURED = "UNMEASURED"
MEASURED = "MEASURED"
PARTIAL = "PARTIAL"
LATENCY_KEYS = ("latency_ms", "elapsed_ms", "duration_ms", "ms")
DISCLAIMER = (
    "Operator-supplied device exports only; this script ran no app, device, "
    "benchmark or profiler and synthesised no sample."
)

_MEMINFO_TOTAL_PSS = re.compile(
    r"Total\s+PSS:\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:[kK][bB]?)?", re.IGNORECASE
)
_MEMINFO_TOTAL_ROW = re.compile(
    r"^\s*TOTAL\s+([0-9][0-9,]*(?:\.[0-9]+)?)", re.MULTILINE
)
_BATTERY_HISTORY = re.compile(
    r"^\s*\+?[^\n]*\bto\b\s+(?:\d{4}-\d{2}-\d{2}[- ])?"
    r"\d{1,2}:\d{2}:\d{2}:\s*(\d{1,3})\s*\(",
    re.MULTILINE,
)
_BATTERY_COUNT_LEVEL = re.compile(
    r"^\s*\+[^\n()]*?\(\d+\)\s+(\d{1,3})\b",
    re.MULTILINE,
)
_BATTERY_RESET = re.compile(r"^\s*(\d{1,3})\s*\(\d+\)", re.MULTILINE)
_THERMAL_VALUE = re.compile(
    r"Temperature\s*\{[^}]*?\bmValue\s*=\s*(-?[0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_THERMAL_TEXT = re.compile(
    r"Temperature\s*:\s*(-?[0-9]+(?:\.[0-9]+)?)", re.IGNORECASE
)


def _empty_section(source: str | None = None) -> dict[str, Any]:
    return {
        "status": UNMEASURED,
        "source": source,
        "samples": 0,
        "p50": None,
        "p95": None,
        "min": None,
        "max": None,
    }


def _nearest_rank(ordered: list[float], quantile: float) -> float:
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def _stats(values: list[float], source: str) -> dict[str, Any]:
    if not values:
        raise ValueError(f"{source}: no samples parsed from the supplied export")
    if any(not math.isfinite(value) for value in values):
        raise ValueError(f"{source}: samples must be finite numbers")
    ordered = sorted(values)
    return {
        "status": MEASURED,
        "source": source,
        "samples": len(ordered),
        "p50": _nearest_rank(ordered, 0.50),
        "p95": _nearest_rank(ordered, 0.95),
        "min": ordered[0],
        "max": ordered[-1],
    }


def _read(path: Path) -> str:
    if not path.is_file():
        raise ValueError(f"input file not found: {path}")
    text = path.read_text(encoding="utf-8")
    if SENTINEL.lower() in text.lower():
        raise ValueError(f"{path}: contains the unmeasured {SENTINEL} sentinel")
    return text


def _latency_values(path: Path, column: str | None) -> list[float]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = [
            row
            for row in csv.reader(handle)
            if row and not row[0].strip().startswith("#")
        ]
    if not rows:
        raise ValueError(f"{path}: CSV has no data rows")

    first = rows[0]
    has_header = any(not _is_float(cell) for cell in first)
    if has_header:
        candidates = [column] if column else list(LATENCY_KEYS)
        index = next(
            (first.index(name) for name in candidates if name and name in first), None
        )
        if index is None:
            raise ValueError(
                f"{path}: no latency column found; pass --latency-column with the "
                f"exact header or use one of {', '.join(LATENCY_KEYS)}"
            )
        data_rows = rows[1:]
        offset = 2
    else:
        if column:
            raise ValueError(f"{path}: --latency-column requires a header row")
        index = 0
        data_rows = rows
        offset = 1

    values: list[float] = []
    for row_number, row in enumerate(data_rows, start=offset):
        if index >= len(row):
            raise ValueError(f"{path}:{row_number}: missing value in selected column")
        try:
            values.append(float(row[index]))
        except ValueError as exc:
            raise ValueError(
                f"{path}:{row_number}: not a number: {row[index]!r}"
            ) from exc
    if any(value < 0.0 for value in values):
        raise ValueError(f"{path}: latency values must be non-negative")
    return values


def _is_float(cell: str) -> bool:
    try:
        float(cell)
    except ValueError:
        return False
    return True


def _parse_number(value: str) -> float:
    return float(value.replace(",", ""))


def _memory_values(path: Path, text: str) -> list[float]:
    # Prefer the App Summary "Total PSS:" line; one meminfo dump prints both it
    # and a "TOTAL" row for the same snapshot, so counting both double-counts.
    values = [
        _parse_number(match.group(1))
        for match in _MEMINFO_TOTAL_PSS.finditer(text)
    ]
    if values:
        return values
    return [
        _parse_number(match.group(1))
        for match in _MEMINFO_TOTAL_ROW.finditer(text)
    ]


def _battery_values(path: Path, text: str) -> list[float]:
    values = [float(match.group(1)) for match in _BATTERY_HISTORY.finditer(text)]
    if not values:
        values = [
            float(match.group(1)) for match in _BATTERY_COUNT_LEVEL.finditer(text)
        ]
    if not values:
        values = [float(match.group(1)) for match in _BATTERY_RESET.finditer(text)]
    if any(value < 0.0 or value > 100.0 for value in values):
        raise ValueError(f"{path}: battery levels must be between 0 and 100")
    return values


def _thermal_values(path: Path, text: str) -> list[float]:
    values = [float(match.group(1)) for match in _THERMAL_VALUE.finditer(text)]
    if not values:
        values = [float(match.group(1)) for match in _THERMAL_TEXT.finditer(text)]
    return values


def summarize_profile(
    latency_csv: Path | str | None = None,
    meminfo: Path | str | None = None,
    batterystats: Path | str | None = None,
    thermal: Path | str | None = None,
    latency_column: str | None = None,
) -> dict[str, Any]:
    """Summarise the supplied exports; absent inputs stay UNMEASURED."""
    sections: dict[str, dict[str, Any]] = {
        "latency": _empty_section(),
        "memory": _empty_section(),
        "battery": _empty_section(),
        "thermal": _empty_section(),
    }

    if latency_csv is not None:
        path = Path(latency_csv)
        _read(path)
        # Re-read through the CSV parser so header/column rules stay in one place.
        sections["latency"] = _stats(_latency_values(path, latency_column), str(path))

    if meminfo is not None:
        path = Path(meminfo)
        text = _read(path)
        sections["memory"] = _stats(_memory_values(path, text), str(path))

    if batterystats is not None:
        path = Path(batterystats)
        text = _read(path)
        sections["battery"] = _stats(_battery_values(path, text), str(path))

    if thermal is not None:
        path = Path(thermal)
        text = _read(path)
        sections["thermal"] = _stats(_thermal_values(path, text), str(path))

    measured = sum(1 for section in sections.values() if section["status"] == MEASURED)
    if measured == 0:
        status = UNMEASURED
    elif measured == len(sections):
        status = MEASURED
    else:
        status = PARTIAL

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "source_kind": "operator-supplied device exports",
        "sections": sections,
        "disclaimer": DISCLAIMER,
    }


def _format_value(value: float | None) -> str:
    if value is None:
        return UNMEASURED
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Device profile summary",
        "",
        f"Status: **{summary['status']}**",
        "",
        f"> {summary['disclaimer']}",
        "",
        "| Section | Status | Samples | p50 | p95 | min | max | Source |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, section in summary["sections"].items():
        cells = [
            name,
            section["status"],
            str(section["samples"]),
            _format_value(section["p50"]),
            _format_value(section["p95"]),
            _format_value(section["min"]),
            _format_value(section["max"]),
            section["source"] or UNMEASURED,
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(
        [
            "",
            "Latency values are milliseconds; memory values are kilobytes as printed",
            "by `dumpsys meminfo`; battery values are percentage levels; thermal",
            "values are degrees Celsius. UNMEASURED means the operator supplied no",
            "export for that section, not that the value was zero.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="\n".join(__doc__.splitlines()[1:]),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--latency-csv", type=Path, help="Perfetto-derived latency CSV in ms (no samples are generated)")
    parser.add_argument("--latency-column", help="exact CSV header holding latency values")
    parser.add_argument("--meminfo", type=Path, help="dumpsys meminfo text export")
    parser.add_argument("--batterystats", type=Path, help="dumpsys batterystats text export")
    parser.add_argument("--thermal", type=Path, help="dumpsys thermalservice text export")
    parser.add_argument("--json-out", type=Path, help="write the JSON summary here")
    parser.add_argument("--markdown-out", type=Path, help="write the Markdown summary here")
    args = parser.parse_args()

    try:
        summary = summarize_profile(
            latency_csv=args.latency_csv,
            meminfo=args.meminfo,
            batterystats=args.batterystats,
            thermal=args.thermal,
            latency_column=args.latency_column,
        )
    except (ValueError, OSError) as exc:
        raise SystemExit(f"device profile summary failed: {exc}") from exc

    markdown = render_markdown(summary)
    if args.json_out is None and args.markdown_out is None:
        print(json.dumps(summary, indent=2, sort_keys=True))
        print()
        print(markdown)
        return

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"Wrote JSON summary: {args.json_out}")
    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(markdown, encoding="utf-8")
        print(f"Wrote Markdown summary: {args.markdown_out}")
    print("No app or device run was performed by this script.")


if __name__ == "__main__":
    main()
