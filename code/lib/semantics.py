"""Time and definition semantics.

Two jobs, both deterministic:

1. **Classify** a `measurement_definition` string so the reader knows whether a
   row carries a usable qualifying value. 20 rows are literal placeholders that
   each carry `count = 0` while their own text says the signed report controls
   the decision; treating one as a measured zero is the classic mistake.

2. **Supersede** revision rows. 167 `(delivery_id, event)` pairs hold more than
   one row, and 76 `(delivery_id, metric)` pairs do. They are *revisions*, not
   additions, so the value of record is the latest visible trusted revision —
   never a sum, and never a row the definition disowns.

Why "latest trusted" and not just "latest":

    delivery_1061  as_of 2026-01-29
      outcome-report_2197  count 23  2026-01-26  signed seven-day reconciliation
      outcome-report_2200  count 13  2026-01-28  signed seven-day reconciliation
      outcome-report_5211  count 27  2026-01-29  operational dashboard export

    latest-any     -> 27 (a dashboard row)
    latest-trusted -> 13 (the signed revision)

Only two scored cases are affected, but both would otherwise be wrong.

References: docs/15-time-and-definition-model.md sections 15.3 and 15.4.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence, TypeVar

from . import config
from .config import (
    DEF_LEGACY_DASHBOARD,
    DEF_PARTIAL_WINDOW,
    DEF_PEER_DASHBOARD,
    DEF_PLAIN,
    DEF_PLACEHOLDER,
    DEF_PLANNING_DECK,
    DEF_RECONCILIATION,
    DEF_REVIEW_OPEN,
    DEF_SIGNED_SUPERSEDE,
    DEFINITION_TREATMENT,
    STATUS_PARTIAL_WINDOW,
    STATUS_PENDING,
    STATUS_UNAVAILABLE,
    TREAT_AUTHORITATIVE,
    TREAT_DROP,
    TREAT_PARTIAL,
    TREAT_PEER,
    TREAT_PENDING,
    TREAT_PLAIN,
    TRUSTED_TREATMENTS,
)

__all__ = [
    "Classified",
    "classify_definition",
    "drop_reason",
    "is_trusted",
    "latest_trusted",
    "resolve_series",
    "status_for_treatment",
    "supersede",
    "treatment_counts",
]


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

# First match wins, so the order below is the precedence order.
_CLASS_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Hard drops: the row itself says it is not the value of record.
    (DEF_PLACEHOLDER, ("dashboard placeholder",)),
    (DEF_LEGACY_DASHBOARD, (
        "old dashboard",
        "operational dashboard",
        "session denominator for this dashboard",
    )),
    (DEF_PLANNING_DECK, ("planning deck labels",)),
    # Incomplete observation window.
    (DEF_PARTIAL_WINDOW, (
        "final day is a partial export",
        "final day is incomplete",
        "partial export",
    )),
    # Cohort not yet qualified.
    (DEF_REVIEW_OPEN, (
        "qualification review still open",
        "migration reconciliation pending",
    )),
    # Signed / reconciled figures: the value of record.
    (DEF_SIGNED_SUPERSEDE, (
        "signed review replacing",
        "signed review",
        "signed seven-day reconciliation",
        "signed return reconciliation",
    )),
    (DEF_RECONCILIATION, (
        "after reconciliation",
        "reconciliation",
        "reconciled",
        "deduplicated",
    )),
    # Peer exercise context only.
    (DEF_PEER_DASHBOARD, ("peer exercise",)),
    (DEF_PLAIN, ()),
)


@dataclass(frozen=True, slots=True)
class Classified:
    """The result of classifying one definition string."""

    definition_class: str
    treatment: str
    matched_on: str | None

    @property
    def is_droppable(self) -> bool:
        return self.treatment == TREAT_DROP

    @property
    def is_trusted(self) -> bool:
        return self.treatment in TRUSTED_TREATMENTS


def classify_definition(definition: str | None) -> Classified:
    """Map a `measurement_definition` string to its class and treatment.

    A missing definition is `plain`: the absence of a disqualifying note is not
    itself a disqualification.
    """
    if definition is None or not definition.strip():
        return Classified(DEF_PLAIN, TREAT_PLAIN, None)

    text = definition.lower()
    for definition_class, keywords in _CLASS_RULES:
        if not keywords:
            return Classified(definition_class, DEFINITION_TREATMENT[definition_class], None)
        for keyword in keywords:
            if keyword in text:
                return Classified(
                    definition_class,
                    DEFINITION_TREATMENT[definition_class],
                    keyword,
                )
    return Classified(DEF_PLAIN, TREAT_PLAIN, None)


def is_trusted(definition: str | None) -> bool:
    """True when the row may supply a qualifying value."""
    return classify_definition(definition).is_trusted


def drop_reason(definition: str | None) -> str | None:
    """A short human explanation when a row must be dropped, else None."""
    classified = classify_definition(definition)
    if classified.treatment == TREAT_DROP:
        if classified.definition_class == DEF_PLACEHOLDER:
            return "placeholder row: the signed qualifying outcome report controls the decision"
        if classified.definition_class == DEF_LEGACY_DASHBOARD:
            return "legacy dashboard export, not the qualifying outcome report"
        if classified.definition_class == DEF_PLANNING_DECK:
            return "planning-deck attribution across two delivery records"
    if classified.treatment == TREAT_PEER:
        return "peer-exercise context, not the client's own metric"
    return None


def status_for_treatment(treatment: str) -> str:
    """The output status string implied by a definition treatment."""
    if treatment == TREAT_PENDING:
        return STATUS_PENDING
    if treatment == TREAT_PARTIAL:
        return STATUS_PARTIAL_WINDOW
    if treatment == TREAT_DROP:
        return STATUS_UNAVAILABLE
    return "confirmed"


# ---------------------------------------------------------------------------
# Superseding
# ---------------------------------------------------------------------------

T = TypeVar("T")


def supersede(
    rows: Iterable[T],
    key: callable,
    *,
    as_of: str,
    reported_on: callable,
    treatment: callable,
    keep_untrusted: bool = False,
) -> dict[tuple, T]:
    """Group revision rows by key and keep the latest visible trusted one.

    Args:
        rows: facts to group (raw store rows or `CaseContext` facts).
        key: maps a row to its grouping key, e.g. `(delivery_id, event)`.
        as_of: evidence cutoff; later rows are ignored entirely.
        reported_on: maps a row to its publication date.
        treatment: maps a row to a treatment string (`DROP`, `AUTH`, `PLAIN`, ...).
        keep_untrusted: when True, fall back to the latest visible row of any
            treatment if no trusted row exists. Off by default, because a
            dropped row carries no value of record.

    Returns:
        One row per key.
    """
    groups: dict[tuple, list[T]] = {}
    for row in rows:
        published = reported_on(row)
        if published > as_of:
            continue
        groups.setdefault(key(row), []).append(row)

    resolved: dict[tuple, T] = {}
    for group_key, group in groups.items():
        trusted = [r for r in group if treatment(r) in TRUSTED_TREATMENTS]
        pool = trusted or (group if keep_untrusted else [])
        if not pool:
            continue
        resolved[group_key] = max(pool, key=reported_on)
    return resolved


def latest_trusted(
    rows: Sequence[T],
    *,
    as_of: str,
    reported_on: callable,
    treatment: callable,
) -> T | None:
    """The latest visible trusted row from a single series, or None."""
    candidates = [
        row for row in rows
        if reported_on(row) <= as_of and treatment(row) in TRUSTED_TREATMENTS
    ]
    if not candidates:
        return None
    return max(candidates, key=reported_on)


def resolve_series(
    rows: Sequence[T],
    *,
    as_of: str,
    reported_on: callable,
    treatment: callable,
) -> list[T]:
    """All visible rows, ordered by publication date (supersede order)."""
    visible = [row for row in rows if reported_on(row) <= as_of]
    visible.sort(key=reported_on)
    return visible


# ---------------------------------------------------------------------------
# Reporting helpers
# ---------------------------------------------------------------------------


def treatment_counts(definitions: Iterable[str | None]) -> dict[str, int]:
    """Count rows per treatment. Used by tests to pin the measured figures."""
    counts: dict[str, int] = {}
    for definition in definitions:
        treatment = classify_definition(definition).treatment
        counts[treatment] = counts.get(treatment, 0) + 1
    return counts


# Re-exported for callers that want the constant names.
TREATMENTS = (
    TREAT_DROP,
    TREAT_PARTIAL,
    TREAT_PENDING,
    TREAT_AUTHORITATIVE,
    TREAT_PEER,
    TREAT_PLAIN,
)
