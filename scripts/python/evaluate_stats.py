"""Compute reproducible evaluation statistics from operator-supplied predictions.

SUPPLIED-DATA-ONLY: reads a CSV of predictions and writes metrics.json + report.md.
It never runs a model, device, or benchmark. Every unmeasured quantity is reported
as UNMEASURED, never fabricated.

Usage:
  python3 scripts/python/evaluate_stats.py --predictions pred.csv --out-dir out \
      --seeds 5 --seed 1 --labels fall,fire,normal --negative-hours 2.5

Predictions CSV columns: y_true,y_pred,context,latency_ms,seed (seed optional).
Optional: system (for paired McNemar between systems).

Paired McNemar pairs rows positionally by default. Pass --pair-key COLUMN
(e.g. sample_id, window_id) to join rows on that column inside each
system/seed group. Keyed pairing fails closed: duplicate keys, keys present in
only one group, or a y_true mismatch at the same key mark the comparison
UNMEASURED with no p_value. Positional pairing likewise reports UNMEASURED
(no p_value) when row-aligned y_true differs.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
from itertools import combinations
from pathlib import Path
from typing import Any

UNMEASURED = "UNMEASURED"
Z_95 = 1.959963984540054


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> dict[str, Any]:
    """Wilson score 95% interval for a binomial proportion.

    Returns dict with lower/upper and explicit denominators. No nan.
    """
    if trials <= 0:
        raise ValueError("trials must be positive")
    if not 0 <= successes <= trials:
        raise ValueError("successes must lie between 0 and trials")
    p = successes / trials
    z2 = z * z
    denom = 1.0 + z2 / trials
    centre = (p + z2 / (2.0 * trials)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * trials)) / trials) / denom
    lower = max(0.0, centre - half)
    upper = min(1.0, centre + half)
    return {
        "lower": lower,
        "upper": upper,
        "successes": successes,
        "trials": trials,
        "z": z,
        "method": "wilson",
    }


def confusion_matrix(pairs: list[tuple[str, str]], labels: list[str]) -> dict[str, Any]:
    """Confusion matrix with rows=true, cols=pred over labels."""
    index = {label: i for i, label in enumerate(labels)}
    counts = [[0 for _ in labels] for _ in labels]
    for true_label, pred_label in pairs:
        if true_label not in index or pred_label not in index:
            raise ValueError(f"label not in configured label list: {(true_label, pred_label)!r}")
        counts[index[true_label]][index[pred_label]] += 1
    return {"labels": list(labels), "matrix": counts}


def classification_metrics(pairs: list[tuple[str, str]], labels: list[str]) -> dict[str, Any]:
    """Per-class precision/recall/F1 and macro averages.

    Zero-division => 0.0 with explicit denominators, no nan.
    """
    cm = confusion_matrix(pairs, labels)
    matrix = cm["matrix"]
    per_class: dict[str, Any] = {}
    precisions: list[float] = []
    recalls: list[float] = []
    f1s: list[float] = []
    for i, label in enumerate(labels):
        tp = matrix[i][i]
        fp = sum(matrix[r][i] for r in range(len(labels))) - tp
        fn = sum(matrix[i][c] for c in range(len(labels))) - tp
        support = sum(matrix[i])
        pred_support = sum(matrix[r][i] for r in range(len(labels)))
        prec_denom = tp + fp
        rec_denom = tp + fn
        precision = 0.0 if prec_denom == 0 else tp / prec_denom
        recall = 0.0 if rec_denom == 0 else tp / rec_denom
        f1_denom = precision + recall
        f1 = 0.0 if f1_denom == 0 else 2 * precision * recall / f1_denom
        per_class[label] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "support": support,
            "predicted_support": pred_support,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "precision_denominator": prec_denom,
            "recall_denominator": rec_denom,
            "f1_denominator": f1_denom,
        }
        precisions.append(precision)
        recalls.append(recall)
        f1s.append(f1)
    n = len(labels)
    macro = {
        "precision": 0.0 if n == 0 else sum(precisions) / n,
        "recall": 0.0 if n == 0 else sum(recalls) / n,
        "f1": 0.0 if n == 0 else sum(f1s) / n,
        "class_count": n,
    }
    return {"labels": list(labels), "confusion_matrix": matrix, "per_class": per_class, "macro": macro}


def mcnemar_exact(b: int, c: int) -> dict[str, Any]:
    """Exact two-sided McNemar test (binomial exact) for discordant pair (b,c).

    b = count where system A correct, system B wrong
    c = count where system A wrong, system B correct
    """
    if b < 0 or c < 0:
        raise ValueError("b and c must be non-negative integers")
    n = b + c
    if n == 0:
        p = 1.0
    else:
        k = min(b, c)
        tail = sum(math.comb(n, i) for i in range(k + 1))
        p = min(1.0, 2.0 * tail / (2 ** n))
    return {
        "b": b,
        "c": c,
        "n_discordant": n,
        "p_value_exact": p,
        "method": "mcnemar_exact_binomial_two_sided",
    }


def holm_bonferroni(p_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply Holm-Bonferroni correction.

    Each item must have 'pair' and 'p_value_exact'. Returns items with
    p_value_holm added, preserving original pair identity.
    """
    m = len(p_items)
    # sort by raw p ascending, stable
    indexed = list(enumerate(p_items))
    indexed.sort(key=lambda t: (t[1]["p_value_exact"], t[0]))
    adjusted: list[float | None] = [None] * m
    prev = 0.0
    for rank, (orig_idx, item) in enumerate(indexed):
        multiplier = m - rank
        adj = min(1.0, item["p_value_exact"] * multiplier)
        adj = max(adj, prev)  # monotonicity
        prev = adj
        adjusted[orig_idx] = adj
    out: list[dict[str, Any]] = []
    for i, item in enumerate(p_items):
        row = dict(item)
        row["p_value_holm"] = adjusted[i]
        row["holm_pairs_count"] = m
        out.append(row)
    return out


def fpr_per_hour(
    rows: list[dict[str, str]],
    *,
    negative_hours: float | None,
    negative_label: str = "normal",
) -> dict[str, Any]:
    """Compute false-positive rate per hour on negative stream with Wilson 95% CI.

    FP = negative sample predicted as non-negative. n = total negative samples.
    Rate = FP / hours. Wilson CI computed on FP proportion (FP/n) and scaled to per hour.
    """
    negatives = [r for r in rows if r.get("y_true") == negative_label]
    n_neg = len(negatives)
    fp = sum(1 for r in negatives if r.get("y_pred") != negative_label)
    result: dict[str, Any] = {
        "negative_label": negative_label,
        "negative_samples": n_neg,
        "false_positives": fp,
        "negative_hours": negative_hours if negative_hours is not None else UNMEASURED,
    }
    if n_neg == 0:
        result["fp_per_hour"] = UNMEASURED
        result["fp_proportion"] = UNMEASURED
        result["wilson_95_ci_proportion"] = UNMEASURED
        result["wilson_95_ci_per_hour"] = UNMEASURED
        result["note"] = "UNMEASURED: no negative samples"
        return result
    proportion = fp / n_neg
    wilson = wilson_interval(fp, n_neg)
    result["fp_proportion"] = proportion
    result["fp_proportion_denominator"] = n_neg
    result["wilson_95_ci_proportion"] = {
        "lower": wilson["lower"],
        "upper": wilson["upper"],
        "method": "wilson",
        "z": Z_95,
        "successes": fp,
        "trials": n_neg,
    }
    if negative_hours is None:
        result["fp_per_hour"] = UNMEASURED
        result["wilson_95_ci_per_hour"] = UNMEASURED
        result["note"] = "UNMEASURED: --negative-hours not provided"
        return result
    if not _is_finite_number(negative_hours) or negative_hours <= 0:
        raise ValueError("--negative-hours must be a finite positive number")
    hours = float(negative_hours)
    result["fp_per_hour"] = fp / hours
    # Scale proportion CI to per-hour by n_neg/hours (fp/hour = proportion * n_neg / hours)
    scale = n_neg / hours
    result["wilson_95_ci_per_hour"] = {
        "lower": wilson["lower"] * scale,
        "upper": wilson["upper"] * scale,
        "method": "wilson_scaled_to_per_hour",
        "z": Z_95,
        "scale_n_neg_per_hour": scale,
    }
    result["note"] = "computed"
    return result


def read_predictions(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: CSV has no header")
        required = {"y_true", "y_pred"}
        missing = required - set(reader.fieldnames)
        if missing:
            raise ValueError(f"{path}: missing required columns: {sorted(missing)}")
        rows: list[dict[str, str]] = []
        for i, row in enumerate(reader, start=2):
            if not row.get("y_true") or not row.get("y_pred"):
                raise ValueError(f"{path}:{i}: y_true and y_pred must be non-empty")
            rows.append({k: (v if v is not None else "") for k, v in row.items()})
    if not rows:
        raise ValueError(f"{path}: no prediction rows")
    return rows


def infer_labels(rows: list[dict[str, str]], explicit: str | None) -> list[str]:
    if explicit:
        p = Path(explicit)
        if p.suffix.lower() in {".csv", ".txt"} or p.exists():
            if p.exists():
                raw = p.read_text(encoding="utf-8").strip()
                # support one-per-line or comma-separated
                parts = [x.strip() for line in raw.splitlines() for x in line.split(",")]
                labels = [x for x in parts if x and x.lower() != "label"]
                if not labels:
                    raise ValueError(f"--labels file {explicit} was empty")
                return labels
        labels = [x.strip() for x in explicit.split(",") if x.strip()]
        if not labels:
            raise ValueError("--labels was provided but empty")
        return labels
    return sorted(set(r["y_true"] for r in rows) | set(r["y_pred"] for r in rows))


def _group_key(rows: list[dict[str, str]]) -> str | None:
    if not rows:
        return None
    keys = rows[0].keys()
    if "system" in keys:
        return "system"
    if "seed" in keys:
        return "seed"
    return None


def _preview(values: list[str], limit: int = 3) -> str:
    shown = ", ".join(repr(v) for v in values[:limit])
    if len(values) > limit:
        shown += f", ... ({len(values)} total)"
    return shown


def _positional_pair(
    a_name: str, b_name: str, a_rows: list[dict[str, str]], b_rows: list[dict[str, str]]
) -> dict[str, Any]:
    """Pairs two groups by row position; misalignment fails closed."""
    entry: dict[str, Any] = {
        "pair": f"{a_name} vs {b_name}",
        "group_a": a_name,
        "group_b": b_name,
        "pairing": "position",
    }
    if len(a_rows) != len(b_rows):
        entry.update({
            "status": "UNMEASURED",
            "reason": f"unequal lengths ({len(a_rows)} vs {len(b_rows)})",
            "p_value_exact": None,
        })
        return entry
    misaligned = [
        str(i) for i, (ra, rb) in enumerate(zip(a_rows, b_rows)) if ra["y_true"] != rb["y_true"]
    ]
    if misaligned:
        entry.update({
            "status": "UNMEASURED",
            "reason": (
                f"y_true differs between positionally paired rows at index {_preview(misaligned)}; "
                "pass --pair-key to join on a stable key"
            ),
            "p_value_exact": None,
            "n": len(a_rows),
            "y_true_misaligned": len(misaligned),
        })
        return entry
    b_count = 0  # A correct, B wrong
    c_count = 0  # A wrong, B correct
    for ra, rb in zip(a_rows, b_rows):
        a_correct = ra["y_pred"] == ra["y_true"]
        b_correct = rb["y_pred"] == rb["y_true"]
        if a_correct and not b_correct:
            b_count += 1
        elif (not a_correct) and b_correct:
            c_count += 1
    entry.update({
        "status": "computed",
        "n": len(a_rows),
        "y_true_misaligned": 0,
        **mcnemar_exact(b_count, c_count),
    })
    return entry


def _keyed_pair(
    a_name: str,
    b_name: str,
    a_rows: list[dict[str, str]],
    b_rows: list[dict[str, str]],
    pair_key: str,
) -> dict[str, Any]:
    """Pairs two groups by a shared key column; any inconsistency fails closed."""
    entry: dict[str, Any] = {
        "pair": f"{a_name} vs {b_name}",
        "group_a": a_name,
        "group_b": b_name,
        "pairing": f"key:{pair_key}",
        "pair_key": pair_key,
    }
    problems: list[str] = []

    def _index(rows: list[dict[str, str]], label: str) -> dict[str, dict[str, str]]:
        indexed: dict[str, dict[str, str]] = {}
        empty = 0
        duplicates: list[str] = []
        for row in rows:
            value = row.get(pair_key, "")
            if value == "":
                empty += 1
                continue
            if value in indexed:
                duplicates.append(value)
            else:
                indexed[value] = row
        if empty:
            problems.append(f"{label} has {empty} row(s) with empty {pair_key}")
        if duplicates:
            problems.append(
                f"{label} has duplicate {pair_key} values {_preview(sorted(set(duplicates)))}"
            )
        return indexed

    a_index = _index(a_rows, f"group {a_name}")
    b_index = _index(b_rows, f"group {b_name}")
    if not problems:
        only_a = sorted(set(a_index) - set(b_index))
        only_b = sorted(set(b_index) - set(a_index))
        if only_a:
            problems.append(f"{pair_key} present only in group {a_name}: {_preview(only_a)}")
        if only_b:
            problems.append(f"{pair_key} present only in group {b_name}: {_preview(only_b)}")
    if problems:
        entry.update({
            "status": "UNMEASURED",
            "reason": "; ".join(problems),
            "p_value_exact": None,
        })
        return entry
    keys = sorted(a_index)
    mismatched = [k for k in keys if a_index[k]["y_true"] != b_index[k]["y_true"]]
    if mismatched:
        entry.update({
            "status": "UNMEASURED",
            "reason": f"y_true differs at shared {pair_key} values {_preview(mismatched)}",
            "p_value_exact": None,
            "n": len(keys),
            "y_true_misaligned": len(mismatched),
        })
        return entry
    b_count = 0  # A correct, B wrong
    c_count = 0  # A wrong, B correct
    for key in keys:
        ra = a_index[key]
        rb = b_index[key]
        a_correct = ra["y_pred"] == ra["y_true"]
        b_correct = rb["y_pred"] == rb["y_true"]
        if a_correct and not b_correct:
            b_count += 1
        elif (not a_correct) and b_correct:
            c_count += 1
    entry.update({
        "status": "computed",
        "n": len(keys),
        "y_true_misaligned": 0,
        **mcnemar_exact(b_count, c_count),
    })
    return entry


def paired_mcnemar(
    rows: list[dict[str, str]],
    *,
    group_col: str | None = None,
    pair_key: str | None = None,
) -> dict[str, Any]:
    """Paired McNemar exact tests across all pairs of groups, with Holm-Bonferroni.

    Without ``pair_key`` rows are paired by position. With ``pair_key``, rows
    are joined on that column inside each group. Duplicate keys, keys missing
    from one side, or a ``y_true`` mismatch at a key mark the comparison
    UNMEASURED and suppress the p-value instead of reporting a wrong test.
    """
    key = group_col or _group_key(rows)
    if key is None:
        return {"status": "UNMEASURED", "reason": "no 'system' or 'seed' column for pairing", "pairs": []}
    if pair_key is not None:
        columns = {name for row in rows for name in row}
        if pair_key not in columns:
            return {
                "status": "UNMEASURED",
                "reason": f"pair key column {pair_key!r} is not present in the predictions CSV",
                "pairs": [],
                "group_key": key,
                "pair_key": pair_key,
            }
    groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        g = row.get(key, "")
        if g == "":
            return {"status": "UNMEASURED", "reason": f"missing {key} value", "pairs": []}
        groups.setdefault(g, []).append(row)
    names = sorted(groups)
    if len(names) < 2:
        return {"status": "UNMEASURED", "reason": f"need >=2 {key} groups, found {len(names)}", "pairs": [], "group_key": key}
    pair_results: list[dict[str, Any]] = []
    for a_name, b_name in combinations(names, 2):
        a_rows = groups[a_name]
        b_rows = groups[b_name]
        if pair_key is None:
            pair_results.append(_positional_pair(a_name, b_name, a_rows, b_rows))
        else:
            pair_results.append(_keyed_pair(a_name, b_name, a_rows, b_rows, pair_key))

    # Holm-Bonferroni across computed pairs with p-values
    computable = [p for p in pair_results if p.get("p_value_exact") is not None]
    adjusted = holm_bonferroni(
        [{"pair": p["pair"], "p_value_exact": p["p_value_exact"]} for p in computable]
    )
    adj_map = {a["pair"]: a["p_value_holm"] for a in adjusted}
    for p in pair_results:
        if p["pair"] in adj_map:
            p["p_value_holm"] = adj_map[p["pair"]]
            p["holm_pairs_count"] = len(computable)
        else:
            p["p_value_holm"] = UNMEASURED
            p["holm_pairs_count"] = len(computable)
    result: dict[str, Any] = {"status": "computed", "group_key": key, "groups": names, "pairs": pair_results}
    if pair_key is not None:
        result["pair_key"] = pair_key
    return result


def _json_default(obj: Any) -> Any:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return UNMEASURED
        return obj
    raise TypeError(f"not JSON serializable: {type(obj)!r}")


def build_metrics(
    rows: list[dict[str, str]],
    *,
    labels: list[str],
    negative_hours: float | None,
    negative_label: str,
    seed: int,
    seeds: int,
    predictions_path: str,
    pair_key: str | None = None,
) -> dict[str, Any]:
    rng = random.Random(seed)  # seeded for determinism; no random draws currently
    _ = rng.random()  # consume one draw to bind seed in state (deterministic)
    pairs = [(r["y_true"], r["y_pred"]) for r in rows]
    cls = classification_metrics(pairs, labels)
    fpr = fpr_per_hour(rows, negative_hours=negative_hours, negative_label=negative_label)
    mcnemar = paired_mcnemar(rows, pair_key=pair_key)
    # latency summary (computed if present)
    latencies: list[float] = []
    for r in rows:
        v = r.get("latency_ms", "")
        if v == "" or v is None:
            continue
        try:
            latencies.append(float(v))
        except ValueError:
            pass
    latency_summary: dict[str, Any]
    if latencies:
        ordered = sorted(latencies)
        latency_summary = {
            "status": "computed",
            "count": len(ordered),
            "mean_ms": sum(ordered) / len(ordered),
            "p95_ms": ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)],
            "max_ms": ordered[-1],
        }
    else:
        latency_summary = {"status": "UNMEASURED", "reason": "no numeric latency_ms values"}
    return {
        "schema_version": "1",
        "source_predictions": predictions_path,
        "seed": seed,
        "seeds": seeds,
        "n_rows": len(rows),
        "labels": labels,
        "confusion_matrix": {
            "labels": cls["labels"],
            "matrix": cls["confusion_matrix"],
            "note": "rows=true_labels, cols=predicted_labels",
        },
        "per_class": cls["per_class"],
        "macro": cls["macro"],
        "fpr_per_hour": fpr,
        "mcnemar": mcnemar,
        "latency_ms": latency_summary,
        "determinism": {
            "seeded": True,
            "seed": seed,
            "seeds": seeds,
            "note": "same input+seed => byte-identical metrics.json",
        },
    }


def render_report(metrics: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Evaluation Stats Report")
    lines.append("")
    lines.append("SUPPLIED-DATA-ONLY. No app/device/model run was performed by this script.")
    lines.append("")
    lines.append(f"- source_predictions: {metrics['source_predictions']}")
    lines.append(f"- n_rows: {metrics['n_rows']}")
    lines.append(f"- seed: {metrics['seed']}")
    lines.append(f"- seeds: {metrics['seeds']}")
    lines.append(f"- labels: {', '.join(metrics['labels'])}")
    lines.append("")

    lines.append("## Confusion Matrix (rows=true, cols=pred)")
    labels = metrics["labels"]
    header = "| true \\ pred | " + " | ".join(labels) + " |"
    sep = "|---|" + "|".join(["---"] * len(labels)) + "|"
    lines.append(header)
    lines.append(sep)
    for i, lab in enumerate(labels):
        row = metrics["confusion_matrix"]["matrix"][i]
        lines.append("| " + lab + " | " + " | ".join(str(x) for x in row) + " |")
    lines.append("")

    lines.append("## Per-class Metrics")
    lines.append("| class | tp | fp | fn | support | precision | recall | f1 | prec_denom | rec_denom |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for lab in labels:
        m = metrics["per_class"][lab]
        lines.append(
            f"| {lab} | {m['tp']} | {m['fp']} | {m['fn']} | {m['support']} | "
            f"{m['precision']:.6f} | {m['recall']:.6f} | {m['f1']:.6f} | "
            f"{m['precision_denominator']} | {m['recall_denominator']} |"
        )
    macro = metrics["macro"]
    lines.append("")
    lines.append(
        f"- macro_precision: {macro['precision']:.6f} (class_count={macro['class_count']})"
    )
    lines.append(f"- macro_recall: {macro['recall']:.6f} (class_count={macro['class_count']})")
    lines.append(f"- macro_f1: {macro['f1']:.6f} (class_count={macro['class_count']})")
    lines.append("")

    lines.append("## FPR per Hour (negative stream)")
    fpr = metrics["fpr_per_hour"]
    lines.append(f"- negative_label: {fpr['negative_label']}")
    lines.append(f"- negative_samples: {fpr['negative_samples']}")
    lines.append(f"- false_positives: {fpr['false_positives']}")
    lines.append(f"- negative_hours: {fpr['negative_hours']}")
    lines.append(f"- fp_per_hour: {_fmt(fpr['fp_per_hour'])}")
    if isinstance(fpr.get("wilson_95_ci_per_hour"), dict):
        ci = fpr["wilson_95_ci_per_hour"]
        lines.append(f"- wilson_95_ci_per_hour: [{ci['lower']:.6f}, {ci['upper']:.6f}] (Wilson, z={ci['z']})")
    else:
        lines.append(f"- wilson_95_ci_per_hour: {UNMEASURED}")
    if isinstance(fpr.get("wilson_95_ci_proportion"), dict):
        ci = fpr["wilson_95_ci_proportion"]
        lines.append(f"- wilson_95_ci_proportion: [{ci['lower']:.6f}, {ci['upper']:.6f}] (Wilson, z={ci['z']})")
    else:
        lines.append(f"- wilson_95_ci_proportion: {UNMEASURED}")
    lines.append(f"- note: {fpr.get('note', UNMEASURED)}")
    lines.append("")

    lines.append("## Paired McNemar (exact) + Holm-Bonferroni")
    mcnemar = metrics["mcnemar"]
    lines.append(f"- status: {mcnemar['status']}")
    if mcnemar.get("reason"):
        lines.append(f"- reason: {mcnemar['reason']}")
    if mcnemar.get("group_key"):
        lines.append(f"- group_key: {mcnemar['group_key']}")
    if mcnemar.get("pair_key"):
        lines.append(f"- pair_key: {mcnemar['pair_key']}")
    pairs = mcnemar.get("pairs", [])
    if not pairs:
        lines.append(f"- pairs: {UNMEASURED}")
    else:
        lines.append("")
        lines.append("| pair | n | b(A+,B-) | c(A-,B+) | p_exact | p_holm | status |")
        lines.append("|---|---:|---:|---:|---:|---:|---|")
        for p in pairs:
            lines.append(
                f"| {p['pair']} | {_fmt(p.get('n'))} | {_fmt(p.get('b'))} | {_fmt(p.get('c'))} | "
                f"{_fmt_p(p.get('p_value_exact'))} | {_fmt_p(p.get('p_value_holm'))} | {p.get('status', UNMEASURED)} |"
            )
        for p in pairs:
            if p.get("reason"):
                lines.append(f"- reason ({p['pair']}): {p['reason']}")
            if p.get("warning"):
                lines.append(f"- warning ({p['pair']}): {p['warning']}")
    lines.append("")

    lines.append("## Latency")
    lat = metrics["latency_ms"]
    if lat.get("status") == "computed":
        lines.append(f"- mean_ms: {lat['mean_ms']:.6f}")
        lines.append(f"- p95_ms: {lat['p95_ms']:.6f}")
        lines.append(f"- max_ms: {lat['max_ms']:.6f}")
        lines.append(f"- count: {lat['count']}")
    else:
        lines.append(f"- latency_ms: {UNMEASURED} ({lat.get('reason', 'not computed')})")
    lines.append("")

    lines.append("## Determinism")
    lines.append(f"- seeded: {metrics['determinism']['seeded']}")
    lines.append(f"- seed: {metrics['determinism']['seed']}")
    lines.append(f"- seeds: {metrics['determinism']['seeds']}")
    lines.append(f"- note: {metrics['determinism']['note']}")
    lines.append("")
    return "\n".join(lines)


def _fmt(value: Any) -> str:
    if value is None or value == UNMEASURED:
        return UNMEASURED
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return UNMEASURED
        return f"{value:.6f}"
    return str(value)


def _fmt_p(value: Any) -> str:
    if value is None or value == UNMEASURED:
        return UNMEASURED
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return UNMEASURED
        return f"{value:.12g}"
    return str(value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--predictions", type=Path, required=True, help="CSV with y_true,y_pred,context,latency_ms,seed")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for metrics.json and report.md")
    parser.add_argument("--seeds", type=int, default=5, help="Number of seeds declared for the run (recorded)")
    parser.add_argument("--seed", type=int, default=1, help="Primary seed (recorded; all random draws seeded)")
    parser.add_argument("--labels", type=str, default=None, help="Comma-separated label list; default: sorted union from data")
    parser.add_argument("--negative-hours", type=float, default=None, help="Hours of negative stream for FPR/hour")
    parser.add_argument("--negative-label", type=str, default="normal", help="Label treated as negative class (default: normal)")
    parser.add_argument(
        "--pair-key",
        type=str,
        default=None,
        help="Column to join paired rows on within each system/seed group (e.g. sample_id, window_id); default: positional",
    )
    args = parser.parse_args()

    rows = read_predictions(args.predictions)
    labels = infer_labels(rows, args.labels)
    metrics = build_metrics(
        rows,
        labels=labels,
        negative_hours=args.negative_hours,
        negative_label=args.negative_label,
        seed=args.seed,
        seeds=args.seeds,
        predictions_path=args.predictions.name,
        pair_key=args.pair_key,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = args.out_dir / "metrics.json"
    report_path = args.out_dir / "report.md"
    # byte-identical deterministic JSON
    metrics_path.write_text(json.dumps(metrics, indent=2, sort_keys=False, ensure_ascii=False, default=_json_default) + "\n", encoding="utf-8")
    report_path.write_text(render_report(metrics), encoding="utf-8")

    print(f"Wrote {metrics_path}")
    print(f"Wrote {report_path}")
    print(f"rows={metrics['n_rows']} labels={len(labels)} macro_f1={metrics['macro']['f1']:.6f}")


if __name__ == "__main__":
    main()
