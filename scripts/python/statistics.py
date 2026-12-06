"""Dependency-free statistical helpers for the offline evaluation runner.

All functions operate on operator-supplied observations. Undefined quantities
are represented by ``UNMEASURED`` instead of a substituted number. No function
loads external data, contacts a service, or estimates a value that was not
present in its inputs.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

UNMEASURED = "[INSERT MEASURED VALUE]"

# Two-sided 95% normal quantile; fixed mathematical constant, not a result.
Z_95 = 1.959963984540054


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> tuple[float, float]:
    """Computes the Wilson score interval for a binomial proportion.

    Raises ValueError when the trial count is not positive or the success
    count lies outside the valid range.
    """
    if trials <= 0:
        raise ValueError("trials must be positive")
    if not 0 <= successes <= trials:
        raise ValueError("successes must lie between 0 and trials")
    p = successes / trials
    z2 = z * z
    denominator = 1.0 + z2 / trials
    centre = (p + z2 / (2.0 * trials)) / denominator
    half = (
        z
        * math.sqrt(p * (1.0 - p) / trials + z2 / (4.0 * trials * trials))
        / denominator
    )
    return max(0.0, centre - half), min(1.0, centre + half)


def wilson_rate_per_hour_interval(
    episodes: int,
    hours: float,
    refractory_seconds: float = 60.0,
) -> tuple[float, float] | str:
    """Scales a Wilson interval from refractory-length bins to episodes/hour.

    Returns ``UNMEASURED`` when the supplied hours cannot accommodate the
    observed episode count; that inconsistency is reported instead of being
    hidden by a fabricated interval.
    """
    if not math.isfinite(hours) or hours <= 0.0:
        raise ValueError("negative-stream hours must be finite and positive")
    if not math.isfinite(refractory_seconds) or refractory_seconds <= 0.0:
        raise ValueError("refractory_seconds must be finite and positive")
    if episodes < 0:
        raise ValueError("episodes must be non-negative")
    bins = max(1, math.ceil(hours * 3600.0 / refractory_seconds))
    if episodes > bins:
        return UNMEASURED
    low, high = wilson_interval(episodes, bins)
    scale = 3600.0 / refractory_seconds
    return low * scale, high * scale


def merge_refractory_episodes(
    timestamps: Iterable[float],
    refractory_seconds: float = 60.0,
) -> list[list[float]]:
    """Merges alerting timestamps into episodes under a refractory period.

    A timestamp starts a new episode only when it is at least
    ``refractory_seconds`` after the most recent alert in the current episode.
    Input order is ignored; timestamps are sorted before merging.
    """
    if not math.isfinite(refractory_seconds) or refractory_seconds <= 0.0:
        raise ValueError("refractory_seconds must be finite and positive")
    values = sorted(float(value) for value in timestamps)
    if any(not math.isfinite(value) for value in values):
        raise ValueError("timestamps must be finite")
    episodes: list[list[float]] = []
    for value in values:
        if not episodes or value - episodes[-1][-1] >= refractory_seconds:
            episodes.append([value])
        else:
            episodes[-1].append(value)
    return episodes


def confusion_matrix(
    pairs: Sequence[tuple[str, str]],
    classes: Sequence[str],
) -> dict[str, Any]:
    """Builds raw and row-normalised confusion matrices for labelled pairs.

    Rows are true classes, columns are predicted classes. A row with zero
    support has no defined normalisation and emits ``UNMEASURED`` cells.
    """
    index = {label: position for position, label in enumerate(classes)}
    counts = [[0 for _ in classes] for _ in classes]
    for true_label, predicted_label in pairs:
        if true_label not in index or predicted_label not in index:
            raise ValueError("confusion labels must belong to the frozen class list")
        counts[index[true_label]][index[predicted_label]] += 1
    normalized: list[list[int | float | str]] = []
    for row in counts:
        total = sum(row)
        if total == 0:
            normalized.append([UNMEASURED for _ in row])
        else:
            normalized.append([100.0 * value / total for value in row])
    support = {label: sum(row) for label, row in zip(classes, counts)}
    return {
        "classes": list(classes),
        "counts": counts,
        "row_normalized_percent": normalized,
        "support": support,
    }


def _safe_ratio(numerator: float, denominator: float) -> float | str:
    """Returns a ratio, or ``UNMEASURED`` when the denominator is zero."""
    if denominator == 0.0:
        return UNMEASURED
    return numerator / denominator


def classification_metrics(
    pairs: Sequence[tuple[str, str]],
    classes: Sequence[str],
) -> dict[str, Any]:
    """Computes per-class and macro precision, recall, F1 and pooled accuracy.

    Metrics with a zero denominator are emitted as ``UNMEASURED``. Macro
    averages use only the defined per-class values, and the number of
    contributing classes is reported explicitly.
    """
    matrix = confusion_matrix(pairs, classes)
    counts = matrix["counts"]
    per_class: dict[str, dict[str, Any]] = {}
    macro_precision: list[float] = []
    macro_recall: list[float] = []
    macro_f1: list[float] = []
    for column, label in enumerate(classes):
        true_positive = counts[column][column]
        predicted_support = sum(row[column] for row in counts)
        actual_support = matrix["support"][label]
        precision = _safe_ratio(true_positive, predicted_support)
        recall = _safe_ratio(true_positive, actual_support)
        if precision == UNMEASURED or recall == UNMEASURED:
            f1: float | str = UNMEASURED
        elif precision == 0.0 and recall == 0.0:
            f1 = 0.0
        else:
            f1 = 2.0 * precision * recall / (precision + recall)
        if isinstance(precision, float):
            macro_precision.append(precision)
        if isinstance(recall, float):
            macro_recall.append(recall)
        if isinstance(f1, float):
            macro_f1.append(f1)
        per_class[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": actual_support,
            "predicted_support": predicted_support,
            "true_positive": true_positive,
        }

    total = len(pairs)
    correct = sum(true_label == predicted_label for true_label, predicted_label in pairs)
    return {
        "per_class": per_class,
        "support": matrix["support"],
        "prediction_support": {
            label: sum(row[column] for row in counts)
            for column, label in enumerate(classes)
        },
        "macro_precision": _mean_or_unmeasured(macro_precision),
        "macro_recall": _mean_or_unmeasured(macro_recall),
        "macro_f1": _mean_or_unmeasured(macro_f1),
        "macro_components": {
            "precision": len(macro_precision),
            "recall": len(macro_recall),
            "f1": len(macro_f1),
        },
        "pooled_accuracy": _safe_ratio(float(correct), float(total)),
        "correct": correct,
        "scored_rows": total,
    }


def _mean_or_unmeasured(values: Sequence[float]) -> float | str:
    """Returns the arithmetic mean, or ``UNMEASURED`` for an empty sequence."""
    if not values:
        return UNMEASURED
    return sum(values) / len(values)


def macro_f1(
    pairs: Sequence[tuple[str, str]],
    classes: Sequence[str],
) -> float | str:
    """Returns the macro-F1 value used as a bootstrap statistic."""
    value = classification_metrics(pairs, classes)["macro_f1"]
    if value == UNMEASURED:
        return UNMEASURED
    return float(value)


def percentile(sorted_values: Sequence[float], fraction: float) -> float:
    """Returns a linearly interpolated percentile of pre-sorted values."""
    if not sorted_values:
        raise ValueError("percentile requires at least one value")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must lie between 0 and 1")
    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(sorted_values[lower])
    weight = position - lower
    return float(sorted_values[lower]) * (1.0 - weight) + float(sorted_values[upper]) * weight


def bootstrap_percentile_ci(
    sample_statistic: Any,
    population_size: int,
    *,
    resamples: int = 1000,
    seed: int = 20251201,
    lower_fraction: float = 0.025,
    upper_fraction: float = 0.975,
) -> dict[str, Any]:
    """Computes a percentile bootstrap interval with a fixed, recorded seed.

    ``sample_statistic`` receives a list of sampled indices and returns either
    a finite number or ``UNMEASURED``. Missing statistics are excluded and
    counted rather than replaced with a default value.
    """
    if population_size <= 0:
        raise ValueError("population_size must be positive")
    if resamples <= 0:
        raise ValueError("resamples must be positive")
    rng = random.Random(seed)
    values: list[float] = []
    for _ in range(resamples):
        indices = [rng.randrange(population_size) for _ in range(population_size)]
        value = sample_statistic(indices)
        if value == UNMEASURED:
            continue
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("bootstrap statistic must be finite or UNMEASURED")
        values.append(number)
    if not values:
        return {
            "lower": UNMEASURED,
            "upper": UNMEASURED,
            "resamples": resamples,
            "valid_resamples": 0,
            "seed": seed,
            "method": "percentile bootstrap",
            "note": "no defined statistic in any resample",
        }
    values.sort()
    return {
        "lower": percentile(values, lower_fraction),
        "upper": percentile(values, upper_fraction),
        "resamples": resamples,
        "valid_resamples": len(values),
        "seed": seed,
        "method": "percentile bootstrap",
    }


def bootstrap_macro_f1_ci(
    pairs: Sequence[tuple[str, str]],
    classes: Sequence[str],
    *,
    resamples: int = 1000,
    seed: int = 20251201,
) -> dict[str, Any]:
    """Computes the 95% bootstrap interval for macro-F1 over paired labels."""
    if not pairs:
        return {
            "lower": UNMEASURED,
            "upper": UNMEASURED,
            "resamples": resamples,
            "valid_resamples": 0,
            "seed": seed,
            "method": "percentile bootstrap",
            "note": "no operator-supplied scored rows",
        }
    return bootstrap_percentile_ci(
        lambda indices: macro_f1([pairs[index] for index in indices], classes),
        len(pairs),
        resamples=resamples,
        seed=seed,
    )


def bootstrap_rate_ci(
    flags: Sequence[bool],
    *,
    resamples: int = 1000,
    seed: int = 20251202,
) -> dict[str, Any]:
    """Computes the 95% bootstrap interval for a binary detection rate."""
    if not flags:
        return {
            "lower": UNMEASURED,
            "upper": UNMEASURED,
            "resamples": resamples,
            "valid_resamples": 0,
            "seed": seed,
            "method": "percentile bootstrap",
            "note": "no operator-supplied annotations",
        }
    return bootstrap_percentile_ci(
        lambda indices: sum(flags[index] for index in indices) / len(flags),
        len(flags),
        resamples=resamples,
        seed=seed,
    )


def detect_scipy_capability() -> bool:
    """Reports whether SciPy's exact binomial test is importable.

    Capability is detected at call time on a minimal probe and never assumed
    from the presence of an unrelated SciPy submodule.
    """
    try:
        from scipy.stats import binomtest  # type: ignore[import-not-found]
    except Exception:
        return False
    try:
        probe = binomtest(1, 10, 0.5, alternative="two-sided")
        return math.isfinite(float(probe.pvalue))
    except Exception:
        return False


def chi_square_no_continuity_p(discordant_b: int, discordant_c: int) -> float:
    """Computes the McNemar chi-square p-value without continuity correction."""
    total = discordant_b + discordant_c
    if total <= 0:
        return 1.0
    statistic = (discordant_b - discordant_c) ** 2 / total
    return math.erfc(math.sqrt(statistic / 2.0))


def _regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    """Evaluates the regularized incomplete beta function via continued fractions."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0

    def continued_fraction(alpha: float, beta: float, value: float) -> float:
        tiny = 1.0e-300
        qab = alpha + beta
        qap = alpha + 1.0
        qam = alpha - 1.0
        c = 1.0
        d = 1.0 - qab * value / qap
        if abs(d) < tiny:
            d = tiny
        d = 1.0 / d
        result = d
        for m in range(1, 301):
            m2 = 2 * m
            aa = m * (beta - m) * value / ((qam + m2) * (alpha + m2))
            d = 1.0 + aa * d
            if abs(d) < tiny:
                d = tiny
            c = 1.0 + aa / c
            if abs(c) < tiny:
                c = tiny
            d = 1.0 / d
            result *= d * c
            aa = -(alpha + m) * (qab + m) * value / ((alpha + m2) * (qap + m2))
            d = 1.0 + aa * d
            if abs(d) < tiny:
                d = tiny
            c = 1.0 + aa / c
            if abs(c) < tiny:
                c = tiny
            d = 1.0 / d
            delta = d * c
            result *= delta
            if abs(delta - 1.0) < 3.0e-14:
                break
        return result

    front = math.exp(
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return front * continued_fraction(a, b, x) / a
    return 1.0 - front * continued_fraction(b, a, 1.0 - x) / b


def exact_binomial_p(
    discordant_b: int,
    discordant_c: int,
    scipy_available: bool | None = None,
) -> float:
    """Computes the two-sided exact binomial p-value for discordant pairs.

    SciPy is used only when its capability was explicitly detected; otherwise
    the same test is evaluated with a dependency-free incomplete-beta routine.
    """
    total = discordant_b + discordant_c
    if total <= 0:
        return 1.0
    if discordant_b < 0 or discordant_c < 0:
        raise ValueError("discordant counts must be non-negative")
    if scipy_available is None:
        scipy_available = detect_scipy_capability()
    if scipy_available:
        from scipy.stats import binomtest  # type: ignore[import-not-found]

        return min(
            1.0,
            float(
                binomtest(
                    min(discordant_b, discordant_c),
                    total,
                    0.5,
                    alternative="two-sided",
                ).pvalue
            ),
        )
    smaller = min(discordant_b, discordant_c)
    cdf = _regularized_incomplete_beta(float(total - smaller), float(smaller + 1), 0.5)
    return min(1.0, 2.0 * cdf)


def mcnemar_test(
    discordant_b: int,
    discordant_c: int,
    scipy_available: bool | None = None,
) -> dict[str, Any]:
    """Computes McNemar statistics and selects a documented p-value method.

    The chi-square without continuity correction is the primary method when
    SciPy capability is detected; the exact binomial test is the explicit
    dependency-free fallback. Both p-values are always reported.
    """
    total = discordant_b + discordant_c
    if scipy_available is None:
        scipy_available = detect_scipy_capability()
    statistic = 0.0 if total == 0 else (discordant_b - discordant_c) ** 2 / total
    asymptotic_p = chi_square_no_continuity_p(discordant_b, discordant_c)
    exact_p = exact_binomial_p(discordant_b, discordant_c, scipy_available=scipy_available)
    method = "chi_square_no_continuity" if scipy_available else "exact_binomial"
    return {
        "discordant_ablation_only_correct": discordant_b,
        "discordant_full_only_correct": discordant_c,
        "discordant_total": total,
        "statistic": statistic,
        "asymptotic_no_continuity_p": asymptotic_p,
        "exact_binomial_p": exact_p,
        "scipy_capability_detected": scipy_available,
        "primary_method": method,
        "fallback_used": not scipy_available,
        "primary_p": asymptotic_p if scipy_available else exact_p,
    }


def holm_bonferroni(
    pvalues: Mapping[str, float],
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Applies Holm-Bonferroni correction to a family of p-values.

    Significance uses a strict comparison against ``alpha``. Ties are broken
    by comparison name so the result is deterministic.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must lie strictly between 0 and 1")
    for name, value in pvalues.items():
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"p-value for {name!r} must lie between 0 and 1")
    ordered = sorted(pvalues.items(), key=lambda item: (item[1], item[0]))
    family_size = len(ordered)
    running = 0.0
    comparisons: dict[str, dict[str, Any]] = {}
    for rank, (name, raw_p) in enumerate(ordered):
        running = max(running, (family_size - rank) * raw_p)
        corrected = min(1.0, running)
        comparisons[name] = {
            "raw_p": raw_p,
            "corrected_p": corrected,
            "significant": corrected < alpha,
        }
    return {
        "alpha": alpha,
        "family_size": family_size,
        "order": [name for name, _ in ordered],
        "comparisons": comparisons,
    }
