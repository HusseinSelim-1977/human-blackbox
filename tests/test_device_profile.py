"""Synthetic fixtures for the operator-supplied device-profile summarizer.

All numbers and files below are synthetic format samples with known values; they
are not device measurements and must not be presented as measured data. The
summarizer must only echo values found in the supplied exports and must mark
every absent input as UNMEASURED.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "python" / "device_profile.py"
FIXTURES = ROOT / "tests" / "fixtures" / "device"
sys.path.insert(0, str(ROOT / "scripts" / "python"))

import device_profile as dp  # noqa: E402


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _latency_csv(tmp_path: Path, values: list[float]) -> Path:
    lines = ["latency_ms", *(f"{value:g}" for value in values)]
    return _write(tmp_path / "latency.csv", "\n".join(lines) + "\n")


def _meminfo(tmp_path: Path) -> Path:
    return _write(
        tmp_path / "meminfo.txt",
        "Applications Memory Usage (in Kilobytes):\n"
        "Total PSS:  100000 K\n"
        "Total PSS:  120000 K\n",
    )


def _batterystats(tmp_path: Path) -> Path:
    return _write(
        tmp_path / "batterystats.txt",
        "Battery History:\n"
        "  0 (9) RESET:TIME: 2026-01-01-00-00-00\n"
        "  +1h00m00s to 01:00:00: 100 (4) 0c042200\n"
        "  +2h00m00s to 02:00:00: 095 (4) 0c042200\n"
        "  +3h00m00s to 03:00:00: 090 (4) 0c042200\n"
        "  +4h00m00s to 04:00:00: 085 (4) 0c042200\n"
        "  +5h00m00s to 05:00:00: 080 (4) 0c042200\n",
    )


def _thermal(tmp_path: Path) -> Path:
    return _write(
        tmp_path / "thermal.txt",
        "Temperature{mValue=30.0, mType=2, mName=CPU}\n"
        "Temperature{mValue=40.0, mType=2, mName=CPU}\n"
        "Temperature{mValue=50.0, mType=2, mName=CPU}\n"
        "Temperature{mValue=60.0, mType=2, mName=CPU}\n",
    )


def _assert_stats(section: dict, *, samples: int, p50: float, p95: float, low: float, high: float) -> None:
    assert section["status"] == "MEASURED"
    assert section["samples"] == samples
    assert section["p50"] == pytest.approx(p50)
    assert section["p95"] == pytest.approx(p95)
    assert section["min"] == pytest.approx(low)
    assert section["max"] == pytest.approx(high)


def test_latency_percentiles_are_exact(tmp_path: Path) -> None:
    summary = dp.summarize_profile(latency_csv=_latency_csv(tmp_path, list(range(1, 11))))
    # n=10: p50 index ceil(5)-1=4 -> 5; p95 index ceil(9.5)-1=9 -> 10.
    _assert_stats(summary["sections"]["latency"], samples=10, p50=5.0, p95=10.0, low=1.0, high=10.0)


def test_memory_percentiles_are_exact(tmp_path: Path) -> None:
    summary = dp.summarize_profile(meminfo=_meminfo(tmp_path))
    _assert_stats(summary["sections"]["memory"], samples=2, p50=100000.0, p95=120000.0, low=100000.0, high=120000.0)


def test_memory_comma_separated_summary_is_parsed_once(tmp_path: Path) -> None:
    # One dump prints both a "Total PSS:" summary and a "TOTAL" row; the summary
    # wins and its thousands separator must be parsed, not truncated to 85.
    path = _write(
        tmp_path / "meminfo_commas.txt",
        "Total PSS:  85,000 K\n"
        "        TOTAL    85,000    70000    15000\n",
    )
    summary = dp.summarize_profile(meminfo=path)
    _assert_stats(summary["sections"]["memory"], samples=1, p50=85000.0, p95=85000.0, low=85000.0, high=85000.0)


def test_battery_history_percentiles_are_exact(tmp_path: Path) -> None:
    summary = dp.summarize_profile(batterystats=_batterystats(tmp_path))
    # Sorted levels: 80, 85, 90, 95, 100; n=5 p50 index 2, p95 index 4.
    _assert_stats(summary["sections"]["battery"], samples=5, p50=90.0, p95=100.0, low=80.0, high=100.0)


def test_thermal_percentiles_are_exact(tmp_path: Path) -> None:
    summary = dp.summarize_profile(thermal=_thermal(tmp_path))
    _assert_stats(summary["sections"]["thermal"], samples=4, p50=40.0, p95=60.0, low=30.0, high=60.0)


def test_missing_inputs_are_unmeasured() -> None:
    summary = dp.summarize_profile()
    assert summary["status"] == "UNMEASURED"
    for name, section in summary["sections"].items():
        assert section["status"] == "UNMEASURED", name
        assert section["samples"] == 0
        assert section["p50"] is None
        assert section["p95"] is None
        assert section["min"] is None
        assert section["max"] is None


def test_partial_input_marks_only_supplied_section_measured(tmp_path: Path) -> None:
    summary = dp.summarize_profile(latency_csv=_latency_csv(tmp_path, [2.0, 4.0]))
    assert summary["status"] == "PARTIAL"
    assert summary["sections"]["latency"]["status"] == "MEASURED"
    assert summary["sections"]["memory"]["status"] == "UNMEASURED"
    markdown = dp.render_markdown(summary)
    assert "UNMEASURED" in markdown
    assert "latency" in markdown


def test_cli_writes_json_and_markdown(tmp_path: Path) -> None:
    json_out = tmp_path / "profile.json"
    md_out = tmp_path / "profile.md"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--latency-csv",
            str(_latency_csv(tmp_path, list(range(1, 11)))),
            "--json-out",
            str(json_out),
            "--markdown-out",
            str(md_out),
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["sections"]["latency"]["p95"] == pytest.approx(10.0)
    assert payload["sections"]["thermal"]["status"] == "UNMEASURED"
    assert "device profile" in md_out.read_text(encoding="utf-8").lower()


def test_cli_no_inputs_emits_unmeasured(tmp_path: Path) -> None:
    json_out = tmp_path / "profile.json"
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--json-out", str(json_out)],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["status"] == "UNMEASURED"


def test_malformed_latency_csv_is_rejected_nonzero(tmp_path: Path) -> None:
    bad = _write(tmp_path / "bad.csv", "latency_ms\nnot-a-number\n")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--latency-csv", str(bad)],
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    assert "failed" in completed.stderr.lower()


def test_malformed_meminfo_is_rejected_nonzero(tmp_path: Path) -> None:
    bad = _write(tmp_path / "bad_meminfo.txt", "no recognisable memory rows here\n")
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--meminfo", str(bad)],
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0


def test_sentinel_input_is_rejected(tmp_path: Path) -> None:
    bad = _write(tmp_path / "sentinel.csv", "latency_ms\n[INSERT MEASURED VALUE]\n")
    with pytest.raises(ValueError):
        dp.summarize_profile(latency_csv=bad)


# --- Synthetic format-sample fixtures (not measured device data) ---


def test_synthetic_perfetto_latency_fixture_api() -> None:
    # Synthetic Perfetto-style CSV export (format sample, not a measured trace).
    summary = dp.summarize_profile(latency_csv=FIXTURES / "perfetto_latency.synthetic.csv")
    section = summary["sections"]["latency"]
    _assert_stats(section, samples=10, p50=25.0, p95=120.5, low=12.5, high=120.5)
    assert section["source"].endswith("perfetto_latency.synthetic.csv")
    # Other sections remain UNMEASURED when not supplied.
    assert summary["status"] == "PARTIAL"
    assert summary["sections"]["memory"]["status"] == "UNMEASURED"


def test_synthetic_meminfo_fixture_api() -> None:
    # Synthetic dumpsys meminfo format sample (not measured device data).
    summary = dp.summarize_profile(meminfo=FIXTURES / "meminfo.synthetic.txt")
    section = summary["sections"]["memory"]
    # Fixture has one "Total PSS:" line (thousands separator) and one "TOTAL"
    # row for the same snapshot; the parser must count one sample, not two.
    _assert_stats(section, samples=1, p50=47598.0, p95=47598.0, low=47598.0, high=47598.0)
    assert section["source"].endswith("meminfo.synthetic.txt")


def test_synthetic_batterystats_fixture_api() -> None:
    # Synthetic batterystats checkin format sample (not measured device data).
    summary = dp.summarize_profile(batterystats=FIXTURES / "batterystats_checkin.synthetic.txt")
    section = summary["sections"]["battery"]
    # Sorted levels: 75, 82, 88, 93, 97, 100; n=6 p50 index 2, p95 index 5.
    _assert_stats(section, samples=6, p50=88.0, p95=100.0, low=75.0, high=100.0)
    assert section["source"].endswith("batterystats_checkin.synthetic.txt")


def test_synthetic_batterystats_verbose_fixture_api() -> None:
    # Synthetic batterystats "(count) <level>" verbose format sample (not measured
    # device data). The RESET line must not be mistaken for the series.
    summary = dp.summarize_profile(
        batterystats=FIXTURES / "batterystats_verbose.synthetic.txt"
    )
    section = summary["sections"]["battery"]
    # Sorted levels: 83, 88, 92, 96, 100; n=5 p50 index 2, p95 index 4.
    _assert_stats(section, samples=5, p50=92.0, p95=100.0, low=83.0, high=100.0)
    assert section["source"].endswith("batterystats_verbose.synthetic.txt")


def test_synthetic_thermal_fixture_api() -> None:
    # Synthetic thermalservice dump format sample (not measured device data).
    # CoolingDevice mValue entries must be excluded from the temperature series.
    summary = dp.summarize_profile(thermal=FIXTURES / "thermalservice.synthetic.txt")
    section = summary["sections"]["thermal"]
    # Sorted values: 29.0, 30.5, 32.0, 37.5, 41.0; n=5 p50 index 2, p95 index 4.
    _assert_stats(section, samples=5, p50=32.0, p95=41.0, low=29.0, high=41.0)
    assert section["source"].endswith("thermalservice.synthetic.txt")


def test_synthetic_fixtures_cli_json_and_markdown(tmp_path: Path) -> None:
    # Feeds each synthetic format-sample fixture through the CLI and checks
    # JSON + Markdown output. Inputs are not measured device data.
    json_out = tmp_path / "profile.json"
    md_out = tmp_path / "profile.md"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--latency-csv",
            str(FIXTURES / "perfetto_latency.synthetic.csv"),
            "--meminfo",
            str(FIXTURES / "meminfo.synthetic.txt"),
            "--batterystats",
            str(FIXTURES / "batterystats_checkin.synthetic.txt"),
            "--thermal",
            str(FIXTURES / "thermalservice.synthetic.txt"),
            "--json-out",
            str(json_out),
            "--markdown-out",
            str(md_out),
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["status"] == "MEASURED"
    assert payload["source_kind"] == "operator-supplied device exports"
    assert payload["schema_version"] == "device-profile-1.0.0"

    latency = payload["sections"]["latency"]
    assert latency["samples"] == 10
    assert latency["p50"] == pytest.approx(25.0)
    assert latency["p95"] == pytest.approx(120.5)
    assert latency["min"] == pytest.approx(12.5)
    assert latency["max"] == pytest.approx(120.5)

    memory = payload["sections"]["memory"]
    assert memory["samples"] == 1
    assert memory["p50"] == pytest.approx(47598.0)
    assert memory["p95"] == pytest.approx(47598.0)

    battery = payload["sections"]["battery"]
    assert battery["samples"] == 6
    assert battery["p50"] == pytest.approx(88.0)
    assert battery["p95"] == pytest.approx(100.0)

    thermal = payload["sections"]["thermal"]
    assert thermal["samples"] == 5
    assert thermal["p50"] == pytest.approx(32.0)
    assert thermal["p95"] == pytest.approx(41.0)

    md = md_out.read_text(encoding="utf-8")
    assert "# Device profile summary" in md
    assert "| latency | MEASURED | 10 | 25 | 120.5 | 12.5 | 120.5 |" in md
    assert "| memory | MEASURED | 1 | 47598 | 47598 | 47598 | 47598 |" in md
    assert "| battery | MEASURED | 6 | 88 | 100 | 75 | 100 |" in md
    assert "| thermal | MEASURED | 5 | 32 | 41 | 29 | 41 |" in md
    # All four sections were supplied, so no section row should be UNMEASURED.
    assert "| latency | MEASURED |" in md
    assert "| memory | MEASURED |" in md
    assert "| battery | MEASURED |" in md
    assert "| thermal | MEASURED |" in md
    # Source paths are echoed; synthetic fixture names make the provenance explicit.
    assert "perfetto_latency.synthetic.csv" in md


def test_malformed_partial_thermal_fixture_is_rejected() -> None:
    # Synthetic partial thermal dump (no temperature readings) must fail, not
    # silently produce a fake measured section.
    partial = FIXTURES / "thermal_partial.synthetic.txt"
    with pytest.raises(ValueError, match="no samples parsed"):
        dp.summarize_profile(thermal=partial)

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--thermal", str(partial)],
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    assert "no samples parsed" in (completed.stdout + completed.stderr).lower()
