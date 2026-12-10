"""Canonical licence/access registry shared by the dataset manifest and catalogue.

Flags here are deliberately conservative and are **not legal advice**:

* Non-commercial licences (``*-nc-*``) and ``research-only`` prohibit commercial
  use.
* ``request-only`` and ``link-based`` datasets prohibit redistribution even when
  the underlying media licence would otherwise allow it: the agreement, not the
  licence, governs.
* ``link-based`` (e.g. YouTube-derived) data carries platform terms that are not
  a dataset licence; treat redistribution as prohibited.

An operator must still read the dataset's own page and record
``license_verified: true`` in the manifest before relying on any entry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class License:
    """One recognised licence/access identifier and its conservative flags."""

    id: str
    commercial_use: bool
    redistribution: str  # "allowed" | "restricted" | "prohibited"
    requires_agreement: bool = False
    note: str = ""


_LICENSES: tuple[License, ...] = (
    License("cc0-1.0", True, "allowed", note="Public-domain dedication."),
    License("cc-by-4.0", True, "allowed", note="Attribution required."),
    License("cc-by-sa-4.0", True, "allowed", note="Attribution + share-alike."),
    License(
        "cc-by-nc-4.0",
        False,
        "restricted",
        note="Non-commercial; derivative redistribution stays non-commercial.",
    ),
    License(
        "cc-by-nc-sa-4.0",
        False,
        "restricted",
        note="Non-commercial + share-alike.",
    ),
    License("mit", True, "allowed", note="Permissive software licence."),
    License("apache-2.0", True, "allowed", note="Permissive software licence."),
    License("odbl-1.0", True, "allowed", note="Open Database Licence; attribution + share-alike."),
    License(
        "research-only",
        False,
        "prohibited",
        note="Research use only; no redistribution or commercial use.",
    ),
    License(
        "request-only",
        False,
        "prohibited",
        requires_agreement=True,
        note="Signed agreement required; the agreement governs redistribution.",
    ),
    License(
        "link-based",
        False,
        "prohibited",
        note="Media fetched via third-party links; platform terms apply.",
    ),
)

LICENSES: dict[str, License] = {entry.id: entry for entry in _LICENSES}

# Backwards-compatible name used by older callers: every recognised identifier.
ALLOWED_LICENSES: frozenset[str] = frozenset(LICENSES)

CLAIM_KEYS = ("commercial_use", "redistribution", "agreement_signed")


def canonical(license_id: str) -> License:
    """Return the registry entry for ``license_id`` or raise ``ValueError``."""
    if not isinstance(license_id, str) or not license_id.strip():
        raise ValueError("missing or empty required key 'license'")
    key = license_id.strip().lower()
    try:
        return LICENSES[key]
    except KeyError:
        raise ValueError(
            f"unknown license '{license_id}'; allowed: " + ", ".join(sorted(LICENSES))
        ) from None


def check_claims(license_id: str, manifest: dict) -> list[str]:
    """Return human-readable problems where a manifest over-claims its licence.

    Only keys that are present are checked; absent keys are not assumed.
    """
    entry = canonical(license_id)
    problems: list[str] = []

    claimed_commercial = manifest.get("commercial_use")
    if claimed_commercial is not None:
        if not isinstance(claimed_commercial, bool):
            problems.append("'commercial_use' must be a boolean when present")
        elif claimed_commercial and not entry.commercial_use:
            problems.append(
                f"license '{entry.id}' prohibits commercial use but the manifest claims it"
            )

    claimed_redistribution = manifest.get("redistribution")
    if claimed_redistribution is not None:
        if not isinstance(claimed_redistribution, str):
            problems.append("'redistribution' must be a string when present")
        else:
            claimed = claimed_redistribution.strip().lower()
            if claimed not in ("allowed", "restricted", "prohibited"):
                problems.append(
                    "'redistribution' must be one of allowed/restricted/prohibited"
                )
            elif claimed == "allowed" and entry.redistribution != "allowed":
                problems.append(
                    f"license '{entry.id}' does not allow unrestricted redistribution"
                )

    if entry.requires_agreement and manifest.get("agreement_signed") is not True:
        problems.append(
            f"license '{entry.id}' requires a signed agreement; set 'agreement_signed': true"
        )

    return problems
