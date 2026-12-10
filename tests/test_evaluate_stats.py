from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "python"))

from evaluate_stats import (  # noqa: E402
    UNMEASURED,
    classification_metrics,
    fpr_per_hour,
    holm_bonferroni,
    mcnemar_exact,
    paired_mcnemar,
    wilson_interval,
)


def test_confusion_matrix_and_macro_metrics_hand_computed():
    # 3-class hand-computed example
    # rows (y_true, y_pred):
    # fall, fall
    # fall, normal
    # fire, fire
    # fire, fall
    # normal, normal
    # normal, normal
    # normal, fire
    pairs = [
        ("fall", "fall"),
        ("fall", "normal"),
        ("fire", "fire"),
        ("fire", "fall"),
        ("normal", "normal"),
        ("normal", "normal"),
        ("normal", "fire"),
    ]
    labels = ["fall", "fire", "normal"]
    m = classification_metrics(pairs, labels)

    assert m["confusion_matrix"] == [
        [1, 0, 1],
        [1, 1, 0],
        [0, 1, 2],
    ]

    fall = m["per_class"]["fall"]
    assert fall["tp"] == 1
    assert fall["fp"] == 1
    assert fall["fn"] == 1
    assert fall["support"] == 2
    assert fall["precision_denominator"] == 2
    assert fall["recall_denominator"] == 2
    assert fall["precision"] == pytest.approx(0.5)
    assert fall["recall"] == pytest.approx(0.5)
    assert fall["f1"] == pytest.approx(0.5)

    fire = m["per_class"]["fire"]
    assert fire["tp"] == 1
    assert fire["fp"] == 1
    assert fire["fn"] == 1
    assert fire["precision"] == pytest.approx(0.5)
    assert fire["recall"] == pytest.approx(0.5)
    assert fire["f1"] == pytest.approx(0.5)

    normal = m["per_class"]["normal"]
    assert normal["tp"] == 2
    assert normal["fp"] == 1
    assert normal["fn"] == 1
    assert normal["support"] == 3
    assert normal["precision_denominator"] == 3
    assert normal["recall_denominator"] == 3
    assert normal["precision"] == pytest.approx(2 / 3)
    assert normal["recall"] == pytest.approx(2 / 3)
    assert normal["f1"] == pytest.approx(2 / 3)

    # macro averages = mean of per-class
    expected_macro = (0.5 + 0.5 + (2 / 3)) / 3
    assert m["macro"]["precision"] == pytest.approx(expected_macro)
    assert m["macro"]["recall"] == pytest.approx(expected_macro)
    assert m["macro"]["f1"] == pytest.approx(expected_macro)
    assert m["macro"]["class_count"] == 3


def test_zero_division_yields_zero_with_explicit_denominators():
    # label "fire" never appears as true or predicted -> denominators 0
    pairs = [("fall", "fall"), ("fall", "normal")]
    labels = ["fall", "fire", "normal"]
    m = classification_metrics(pairs, labels)
    fire = m["per_class"]["fire"]
    assert fire["tp"] == 0
    assert fire["fp"] == 0
    assert fire["fn"] == 0
    assert fire["precision_denominator"] == 0
    assert fire["recall_denominator"] == 0
    assert fire["f1_denominator"] == 0.0
    assert fire["precision"] == 0.0
    assert fire["recall"] == 0.0
    assert fire["f1"] == 0.0
    # no NaN
    for v in [fire["precision"], fire["recall"], fire["f1"]]:
        assert v == v  # not NaN
        assert v != float("inf")
        assert v != float("-inf")


def test_wilson_interval_bounds_hand_computed():
    # successes=0, trials=100, z=1.959963984540054
    # p=0, z2=3.841458820694124, denom=1+z2/100=1.0384145882069412
    # centre = (0 + z2/200)/denom = 0.01920729410347062/1.0384145882069412
    # half   = z*sqrt((0 + z2/400)/100)/denom = z*sqrt(9.60364705173531e-05/100)/denom
    #        = z*sqrt(9.60364705173531e-07)/denom = 0.018496749103492836
    # upper  = centre + half = 0.03699349820698568
    w = wilson_interval(0, 100)
    assert w["successes"] == 0
    assert w["trials"] == 100
    assert w["lower"] == pytest.approx(0.0)
    assert w["upper"] == pytest.approx(0.03699349820698568, abs=1e-12)

    # symmetric sanity: 50/100
    w2 = wilson_interval(50, 100)
    assert w2["lower"] == pytest.approx(0.4038315303659956, abs=1e-9)
    assert w2["upper"] == pytest.approx(0.5961684696340044, abs=1e-9)


def test_mcnemar_exact_known_2x2():
    # b=1 (A correct, B wrong), c=9 (A wrong, B correct), n=10
    # p = 2 * (C(10,0)+C(10,1)) / 2^10 = 2 * 11 / 1024 = 0.021484375
    res = mcnemar_exact(b=1, c=9)
    assert res["b"] == 1
    assert res["c"] == 9
    assert res["n_discordant"] == 10
    assert res["p_value_exact"] == pytest.approx(0.021484375)

    # symmetric case => p 1.0
    res2 = mcnemar_exact(b=5, c=5)
    assert res2["p_value_exact"] == pytest.approx(1.0)

    # no discordant => 1.0
    res3 = mcnemar_exact(b=0, c=0)
    assert res3["p_value_exact"] == 1.0


def test_holm_bonferroni_ordering():
    items = [
        {"pair": "p1", "p_value_exact": 0.01},
        {"pair": "p2", "p_value_exact": 0.04},
        {"pair": "p3", "p_value_exact": 0.03},
    ]
    out = holm_bonferroni(items)
    by_pair = {r["pair"]: r for r in out}
    # sorted by p: p1(0.01), p3(0.03), p2(0.04), m=3
    # p1: 0.01*3=0.03
    # p3: 0.03*2=0.06
    # p2: 0.04*1=0.04 but monotonicity => 0.06
    assert by_pair["p1"]["p_value_holm"] == pytest.approx(0.03)
    assert by_pair["p3"]["p_value_holm"] == pytest.approx(0.06)
    assert by_pair["p2"]["p_value_holm"] == pytest.approx(0.06)
    assert by_pair["p1"]["holm_pairs_count"] == 3


def test_fpr_per_hour_with_wilson_ci():
    # 100 negative samples, 2 false positives, 2.5 hours
    rows = []
    for i in range(98):
        rows.append({"y_true": "normal", "y_pred": "normal"})
    rows.append({"y_true": "normal", "y_pred": "fall"})
    rows.append({"y_true": "normal", "y_pred": "fire"})
    # some non-negative rows should be ignored
    rows.append({"y_true": "fall", "y_pred": "fall"})

    res = fpr_per_hour(rows, negative_hours=2.5, negative_label="normal")
    assert res["negative_samples"] == 100
    assert res["false_positives"] == 2
    assert res["fp_per_hour"] == pytest.approx(0.8)
    ci = res["wilson_95_ci_per_hour"]
    # proportion CI for 2/100 scaled by 100/2.5 = 40
    w = wilson_interval(2, 100)
    assert ci["lower"] == pytest.approx(w["lower"] * 40)
    assert ci["upper"] == pytest.approx(w["upper"] * 40)
    assert ci["method"] == "wilson_scaled_to_per_hour"


def test_fpr_per_hour_unmeasured_when_no_hours():
    rows = [{"y_true": "normal", "y_pred": "fall"}]
    res = fpr_per_hour(rows, negative_hours=None, negative_label="normal")
    assert res["fp_per_hour"] == UNMEASURED
    assert res["wilson_95_ci_per_hour"] == UNMEASURED
    assert "UNMEASURED" in res["note"]


def test_cli_byte_identical_rerun_and_report(tmp_path: Path):
    pred = tmp_path / "pred.csv"
    pred.write_text(
        "y_true,y_pred,context,latency_ms,seed\n"
        "fall,fall,home,10,1\n"
        "fall,normal,home,11,1\n"
        "fire,fire,work,12,1\n"
        "fire,fall,work,13,1\n"
        "normal,normal,home,9,1\n"
        "normal,normal,home,8,1\n"
        "normal,fire,home,7,1\n",
        encoding="utf-8",
    )
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    cmd_base = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts" / "python" / "evaluate_stats.py"),
        "--predictions",
        str(pred),
        "--seeds",
        "5",
        "--seed",
        "1",
        "--labels",
        "fall,fire,normal",
        "--negative-hours",
        "2.0",
    ]
    r1 = subprocess.run(cmd_base + ["--out-dir", str(out1)], capture_output=True, text=True)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    r2 = subprocess.run(cmd_base + ["--out-dir", str(out2)], capture_output=True, text=True)
    assert r2.returncode == 0, r2.stdout + r2.stderr

    m1 = (out1 / "metrics.json").read_bytes()
    m2 = (out2 / "metrics.json").read_bytes()
    assert m1 == m2, "metrics.json must be byte-identical for same input+seed"

    report = (out1 / "report.md").read_text(encoding="utf-8")
    assert "UNMEASURED" in report or "mcnemar" in report.lower()
    # McNemar should be UNMEASURED because only one seed group / no system column pairing of 2 groups
    assert "no 'system' or 'seed' column for pairing" in report or "need >=2" in report or "UNMEASURED" in report

    metrics = json.loads(m1)
    assert metrics["confusion_matrix"]["matrix"] == [[1, 0, 1], [1, 1, 0], [0, 1, 2]]
    assert metrics["macro"]["f1"] == pytest.approx((0.5 + 0.5 + (2 / 3)) / 3)
    assert metrics["fpr_per_hour"]["fp_per_hour"] == pytest.approx(1 / 2.0)  # 1 FP out of 3 normal samples? wait
    # normal samples are rows 5,6,7: normal,normal; normal,normal; normal,fire => 1 FP
    assert metrics["fpr_per_hour"]["false_positives"] == 1
    assert metrics["fpr_per_hour"]["negative_samples"] == 3
    assert metrics["fpr_per_hour"]["fp_per_hour"] == pytest.approx(0.5)


def test_cli_mcnemar_between_systems_with_holm(tmp_path: Path):
    pred = tmp_path / "pred.csv"
    # 3 systems, same y_true aligned by position
    # system A: gets 2 right, 2 wrong on specific items
    # system B: opposite on 2 items
    # system C: different
    pred.write_text(
        "system,y_true,y_pred\n"
        "A,fall,fall\n"
        "A,fall,normal\n"
        "A,fire,fire\n"
        "A,fire,normal\n"
        "A,normal,normal\n"
        "B,fall,normal\n"
        "B,fall,fall\n"
        "B,fire,normal\n"
        "B,fire,fire\n"
        "B,normal,normal\n"
        "C,fall,fall\n"
        "C,fall,fall\n"
        "C,fire,fire\n"
        "C,fire,fire\n"
        "C,normal,normal\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    cmd = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts" / "python" / "evaluate_stats.py"),
        "--predictions", str(pred),
        "--out-dir", str(out),
        "--seed", "1",
        "--labels", "fall,fire,normal",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    metrics = json.loads((out / "metrics.json").read_text())
    mcn = metrics["mcnemar"]
    assert mcn["status"] == "computed"
    assert mcn["group_key"] == "system"
    pairs = {p["pair"]: p for p in mcn["pairs"]}
    # 3 systems => 3 pairs
    assert len(pairs) == 3
    # Each pair has exact p and holm
    for name, p in pairs.items():
        assert p["status"] == "computed"
        assert isinstance(p["p_value_exact"], float)
        assert isinstance(p["p_value_holm"], float)
        assert p["holm_pairs_count"] == 3
        assert 0.0 <= p["p_value_exact"] <= 1.0
        assert 0.0 <= p["p_value_holm"] <= 1.0
        # holm >= exact
        assert p["p_value_holm"] >= p["p_value_exact"] - 1e-12

    # A vs B: compare correctness
    # A correct on rows 1,3,5 (fall,fire,normal) wrong on 2,4
    # B correct on rows 2,4,5 wrong on 1,3
    # b = A correct B wrong = rows 1,3 => 2
    # c = A wrong B correct = rows 2,4 => 2
    ab = pairs["A vs B"]
    assert ab["b"] == 2
    assert ab["c"] == 2
    assert ab["p_value_exact"] == pytest.approx(1.0)

    # A vs C: A correct on 1,3,5; C correct on 1,2,3,4,5
    # b = A correct C wrong = none => 0
    # c = A wrong C correct = rows 2,4 => 2
    ac = pairs["A vs C"]
    assert ac["b"] == 0
    assert ac["c"] == 2
    # p = 2 * (C(2,0)) / 4 = 2*1/4 = 0.5
    assert ac["p_value_exact"] == pytest.approx(0.5)


def _row(system: str, sample_id: str, y_true: str, y_pred: str) -> dict[str, str]:
    return {"system": system, "sample_id": sample_id, "y_true": y_true, "y_pred": y_pred}


# A: correct only at s1; B: wrong only at s1.
# b (A correct, B wrong) = 1, c (A wrong, B correct) = 5.
# p = 2 * (C(6,0)+C(6,1)) / 2^6 = 2 * 7 / 64 = 0.21875
_KEYED_ROWS = [
    _row("A", "s1", "fall", "fall"),
    _row("A", "s2", "fire", "normal"),
    _row("A", "s3", "normal", "fall"),
    _row("A", "s4", "fall", "normal"),
    _row("A", "s5", "fire", "normal"),
    _row("A", "s6", "normal", "fall"),
    _row("B", "s1", "fall", "normal"),
    _row("B", "s2", "fire", "fire"),
    _row("B", "s3", "normal", "normal"),
    _row("B", "s4", "fall", "fall"),
    _row("B", "s5", "fire", "fire"),
    _row("B", "s6", "normal", "normal"),
]


def test_pair_key_join_is_order_independent_and_exact():
    sorted_res = paired_mcnemar(_KEYED_ROWS, pair_key="sample_id")
    shuffled_res = paired_mcnemar(list(reversed(_KEYED_ROWS)), pair_key="sample_id")

    assert sorted_res["pair_key"] == "sample_id"
    assert sorted_res["pairs"] == shuffled_res["pairs"]
    pair = sorted_res["pairs"][0]
    assert pair["status"] == "computed"
    assert pair["b"] == 1
    assert pair["c"] == 5
    assert pair["p_value_exact"] == pytest.approx(0.21875)
    assert pair["p_value_holm"] == pytest.approx(0.21875)


def test_pair_key_duplicate_keys_mark_unmeasured_without_p_value():
    rows = [
        _row("A", "s1", "fall", "fall"),
        _row("A", "s1", "fall", "fall"),  # duplicate key inside group A
        _row("A", "s2", "fire", "fire"),
        _row("B", "s1", "fall", "normal"),
        _row("B", "s2", "fire", "fire"),
    ]
    res = paired_mcnemar(rows, pair_key="sample_id")
    pair = res["pairs"][0]
    assert pair["status"] == "UNMEASURED"
    assert "duplicate" in pair["reason"]
    assert "s1" in pair["reason"]
    assert pair.get("p_value_exact") is None
    assert pair["p_value_holm"] == UNMEASURED


def test_pair_key_missing_in_one_group_is_unmeasured():
    rows = [
        _row("A", "s1", "fall", "fall"),
        _row("A", "s2", "fire", "fire"),
        _row("B", "s1", "fall", "fall"),
        _row("B", "s3", "normal", "normal"),  # s2 missing, s3 extra
    ]
    res = paired_mcnemar(rows, pair_key="sample_id")
    pair = res["pairs"][0]
    assert pair["status"] == "UNMEASURED"
    assert "present only in group A" in pair["reason"]
    assert "s2" in pair["reason"]
    assert "present only in group B" in pair["reason"]
    assert "s3" in pair["reason"]
    assert pair.get("p_value_exact") is None
    assert pair["p_value_holm"] == UNMEASURED


def test_pair_key_y_true_mismatch_is_unmeasured():
    rows = [
        _row("A", "s1", "fall", "fall"),
        _row("A", "s2", "fire", "fire"),
        _row("B", "s1", "fall", "fall"),
        _row("B", "s2", "normal", "normal"),  # same key, different truth
    ]
    res = paired_mcnemar(rows, pair_key="sample_id")
    pair = res["pairs"][0]
    assert pair["status"] == "UNMEASURED"
    assert "y_true differs at shared sample_id values" in pair["reason"]
    assert "s2" in pair["reason"]
    assert pair.get("p_value_exact") is None
    assert pair["p_value_holm"] == UNMEASURED


def test_positional_y_true_misalignment_suppresses_p_value():
    # Row-aligned y_true differs: (fall,fall) vs (fire,fire) at index 0.
    rows = [
        _row("A", "s1", "fall", "fall"),
        _row("A", "s2", "fire", "fire"),
        _row("B", "s1", "fire", "fire"),
        _row("B", "s2", "fall", "fall"),
    ]
    res = paired_mcnemar(rows)  # no pair_key => positional pairing
    pair = res["pairs"][0]
    assert pair["status"] == "UNMEASURED"
    assert "y_true differs between positionally paired rows" in pair["reason"]
    assert pair.get("p_value_exact") is None
    assert pair["p_value_holm"] == UNMEASURED


def test_pair_key_column_missing_is_unmeasured():
    rows = [
        _row("A", "s1", "fall", "fall"),
        _row("B", "s1", "fall", "fall"),
    ]
    res = paired_mcnemar(rows, pair_key="window_id")
    assert res["status"] == "UNMEASURED"
    assert "not present" in res["reason"]
    assert res["pairs"] == []


def test_cli_pair_key_shuffled_rows_byte_identical_p_value(tmp_path: Path):
    header = "system,y_true,y_pred,sample_id\n"
    sorted_text = header + "".join(
        f"{r['system']},{r['y_true']},{r['y_pred']},{r['sample_id']}\n" for r in _KEYED_ROWS
    )
    shuffled_rows = list(reversed(_KEYED_ROWS))
    shuffled_text = header + "".join(
        f"{r['system']},{r['y_true']},{r['y_pred']},{r['sample_id']}\n" for r in shuffled_rows
    )
    assert shuffled_text != sorted_text

    # Same basename in different dirs keeps source_predictions identical.
    sorted_dir = tmp_path / "sorted"
    shuffled_dir = tmp_path / "shuffled"
    sorted_dir.mkdir()
    shuffled_dir.mkdir()
    sorted_pred = sorted_dir / "pred.csv"
    shuffled_pred = shuffled_dir / "pred.csv"
    sorted_pred.write_text(sorted_text, encoding="utf-8")
    shuffled_pred.write_text(shuffled_text, encoding="utf-8")

    script = str(Path(__file__).resolve().parents[1] / "scripts" / "python" / "evaluate_stats.py")
    outs = []
    for pred, out in ((sorted_pred, tmp_path / "out_sorted"), (shuffled_pred, tmp_path / "out_shuffled")):
        cmd = [
            sys.executable,
            script,
            "--predictions", str(pred),
            "--out-dir", str(out),
            "--seed", "1",
            "--labels", "fall,fire,normal",
            "--pair-key", "sample_id",
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        outs.append(json.loads((out / "metrics.json").read_text()))

    sorted_metrics = (tmp_path / "out_sorted" / "metrics.json").read_bytes()
    shuffled_metrics = (tmp_path / "out_shuffled" / "metrics.json").read_bytes()
    assert sorted_metrics == shuffled_metrics, "keyed pairing must be row-order independent"

    p_sorted = {p["pair"]: p for p in outs[0]["mcnemar"]["pairs"]}["A vs B"]
    p_shuffled = {p["pair"]: p for p in outs[1]["mcnemar"]["pairs"]}["A vs B"]
    assert p_sorted["p_value_exact"] == p_shuffled["p_value_exact"] == pytest.approx(0.21875)
    assert p_sorted["b"] == p_shuffled["b"] == 1
    assert p_sorted["c"] == p_shuffled["c"] == 5
    assert outs[0]["mcnemar"]["pair_key"] == "sample_id"
