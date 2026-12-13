"""Caps, eligibility, and the gates that decide what may be funded.

Three jobs:

1. **Resolve the binding cap.** A placement has a market ceiling
   (`case_scopes.max_spend_usd`) and sometimes an ad-specific ceiling
   (`ad_limits`). The binding limit is the smaller. The ad limit in force is the
   one with the greatest `effective_on <= as_of` — `ad_limits` holds 792 rows
   over only 424 `(scope, ad)` pairs, and most pairs carry three revisions.

2. **Gate eligibility.** A placement is fundable only when the scope is
   eligible, the resolved cap is positive, and the ad belongs to the client's
   own campaign (`ad_source == 'campaign'`). A peer ad is never fundable.

3. **Apply the value gates.** A candidate is excluded when its guardrail is not
   confirmed-passing, when there is no confirmed qualifying outcome, or when the
   request states a minimum evidence floor it does not meet.

This module holds no I/O and no model calls. It reasons over facts the evidence
layer already produced.

References: docs/09-tool-design.md, docs/12-failure-handling.md, docs/16-special-rules.md
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import calc
from .config import (
    OP_GE,
    OP_LE,
    STATUS_CONFIRMED,
    STATUS_PARTIAL_WINDOW,
    STATUS_PENDING,
    STATUS_UNAVAILABLE,
)
from .evidence import (
    Ad,
    ArmComparison,
    CaseContext,
    Delivery,
    Limit,
    OutcomeFact,
    Scope,
    SecondaryFact,
)

__all__ = [
    "CapResolution",
    "Candidate",
    "Eligibility",
    "GateResult",
    "apply_gates",
    "build_candidates",
    "is_comparable_peer",
    "resolve_cap",
    "resolve_limits",
]


# ---------------------------------------------------------------------------
# Cap resolution
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CapResolution:
    """The binding ceiling for one placement, with its provenance."""

    scope_cap: float | None
    ad_limit: float | None
    effective_cap: float
    limit_id: str | None
    limit_reason: str | None
    limit_effective_on: str | None
    scope_blocks: bool
    ad_blocks: bool
    blocking_reason: str | None

    @property
    def is_blocked(self) -> bool:
        return self.effective_cap <= 0

    @property
    def effective_source(self) -> str:
        """Which ceiling binds: 'ad_limit', 'scope', or 'blocked'."""
        if self.effective_cap <= 0:
            return "blocked"
        if self.ad_limit is not None and self.ad_limit <= (self.scope_cap or self.ad_limit):
            return "ad_limit"
        return "scope"


def resolve_limits(
    limits: tuple[Limit, ...],
    as_of: str,
) -> tuple[Limit, ...]:
    """Keep only limits in force at the cutoff, latest `effective_on` first.

    A limit whose `effective_on` is in the future is not yet in force even
    though the row exists. 142 scored cases hold such a row.
    """
    in_force = [lim for lim in limits if lim.effective_on <= as_of]
    in_force.sort(key=lambda lim: (lim.effective_on, lim.limit_id), reverse=True)
    return tuple(in_force)


def resolve_cap(
    scope: Scope,
    limits: tuple[Limit, ...],
    as_of: str,
    *,
    ad_id: str | None = None,
) -> CapResolution:
    """Resolve the binding ceiling for `scope` (and optionally one ad).

    Measured cap distribution over the 726 eligible scopes: 617 carry a positive
    `max_spend_usd`, 80 carry NULL, and 29 carry 0. An **eligible scope may have
    a NULL cap**, so "NULL cap" must not be read as "ineligible" — the schema
    only ties NULL to a NULL `case_id`.

    Precedence:
      1. an ineligible scope                                -> blocked
      2. an in-force ad limit present                        -> min(scope, ad)
      3. a positive scope cap alone                          -> that cap
      4. a scope cap of exactly 0                            -> blocked (closed)
      5. no limit and no scope cap                           -> blocked (undefined
         ceiling; a budget cannot be reconciled against it)
      6. an ad limit of 0                                    -> blocked (hard stop)

    Item 2 ordering matters: 62 scored scopes depend on it, all of which have a
    NULL scope cap and an ad limit that supplies the ceiling.
    """
    if not scope.is_eligible:
        return CapResolution(
            scope_cap=None, ad_limit=None, effective_cap=0.0,
            limit_id=None, limit_reason=None, limit_effective_on=None,
            scope_blocks=True, ad_blocks=False,
            blocking_reason="scope is not eligible",
        )

    scope_cap = scope.max_spend_usd

    if ad_id is not None:
        relevant = [lim for lim in limits if lim.ad_id == ad_id and lim.scope_id == scope.scope_id]
    else:
        relevant = [lim for lim in limits if lim.scope_id == scope.scope_id]

    in_force = resolve_limits(tuple(relevant), as_of)
    chosen = in_force[0] if in_force else None

    if chosen is None:
        if scope_cap is None:
            return CapResolution(
                scope_cap=None, ad_limit=None, effective_cap=0.0,
                limit_id=None, limit_reason=None, limit_effective_on=None,
                scope_blocks=True, ad_blocks=False,
                blocking_reason="no spend cap and no ad limit is defined for this placement",
            )
        if scope_cap <= 0:
            return CapResolution(
                scope_cap=scope_cap, ad_limit=None, effective_cap=0.0,
                limit_id=None, limit_reason=None, limit_effective_on=None,
                scope_blocks=True, ad_blocks=False,
                blocking_reason="scope spend cap is zero",
            )
        return CapResolution(
            scope_cap=scope_cap, ad_limit=None, effective_cap=float(scope_cap),
            limit_id=None, limit_reason=None, limit_effective_on=None,
            scope_blocks=False, ad_blocks=False, blocking_reason=None,
        )

    effective = calc.cap_of(scope_cap, chosen.max_spend_usd)
    ad_blocks = chosen.max_spend_usd is not None and chosen.max_spend_usd <= 0
    if ad_blocks:
        reason = chosen.reason
    elif scope_cap is None and chosen.max_spend_usd and chosen.max_spend_usd > 0:
        # The ad limit supplies the ceiling when the scope states none.
        reason = None
    elif effective <= 0:
        reason = chosen.reason
    else:
        reason = None

    return CapResolution(
        scope_cap=scope_cap,
        ad_limit=chosen.max_spend_usd,
        effective_cap=effective,
        limit_id=chosen.limit_id,
        limit_reason=chosen.reason,
        limit_effective_on=chosen.effective_on,
        scope_blocks=scope_cap is not None and scope_cap <= 0,
        ad_blocks=ad_blocks,
        blocking_reason=reason,
    )


# ---------------------------------------------------------------------------
# Eligibility
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Eligibility:
    """Whether a placement may be funded, and why not when it may not."""

    eligible: bool
    reasons: tuple[str, ...] = ()

    @property
    def blocked(self) -> bool:
        return not self.eligible


def check_eligibility(
    scope: Scope,
    ad: Ad,
    cap: CapResolution,
    case_id: str,
) -> Eligibility:
    """The eligibility gate: scope bookable, cap positive, ad is the client's."""
    reasons: list[str] = []
    if not scope.is_eligible:
        reasons.append("placement is not eligible")
    if scope.case_id != case_id:
        reasons.append("placement belongs to a different case")
    if cap.is_blocked:
        reasons.append(cap.blocking_reason or "spend cap is zero")
    if ad.is_peer:
        reasons.append("peer ad is not fundable")
    if not ad.is_campaign:
        reasons.append(f"ad source is {ad.ad_source!r}, not 'campaign'")
    return Eligibility(eligible=not reasons, reasons=tuple(reasons))


# ---------------------------------------------------------------------------
# Candidates
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class GateResult:
    """Every gate outcome for one candidate, with the reasons recorded."""

    may_fund: bool = False
    rejection_reasons: tuple[str, ...] = ()
    has_confirmed_outcome: bool = False
    guardrail_status: str = STATUS_UNAVAILABLE
    meets_limit: bool | None = None
    min_evidence_applied: bool = False


@dataclass(slots=True)
class Candidate:
    """One fundable ad x placement pair for a case, with its pooled metrics.

    Pooling happens once here so the allocator only ranks. `spend_usd` and the
    outcome counts come from cutoff-filtered, superseded facts.
    """

    ad_id: str
    scope_id: str
    case_id: str
    ad: Ad
    scope: Scope
    cap: CapResolution
    eligibility: Eligibility
    deliveries: tuple[Delivery, ...]

    spend_usd: float = 0.0
    outcomes: int | None = None
    outcome_status: str = STATUS_UNAVAILABLE
    outcome_report_ids: tuple[str, ...] = ()

    secondary_metric: str = ""
    secondary_operator: str = OP_LE
    secondary_limit: float | None = None
    secondary_value: float | None = None
    secondary_status: str = STATUS_UNAVAILABLE
    secondary_numerator: int | None = None
    secondary_denominator: int | None = None
    secondary_window_days: int | None = None
    secondary_report_ids: tuple[str, ...] = ()
    meets_limit: bool | None = None
    limit_dropped_ids: tuple[str, ...] = ()

    primary_value: float | None = None
    primary_unit: str = "USD"
    net_per_dollar: float | None = None

    gate: GateResult = field(default_factory=GateResult)

    # -- convenience -------------------------------------------------------

    @property
    def key(self) -> tuple[str, str]:
        return (self.ad_id, self.scope_id)

    @property
    def effective_cap(self) -> float:
        return self.cap.effective_cap

    @property
    def source_ids(self) -> tuple[str, ...]:
        return self.outcome_report_ids + self.secondary_report_ids

    def summary(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"{self.ad_id}@{self.scope_id} cap={self.effective_cap:g} "
            f"spend={self.spend_usd:g} outcomes={self.outcomes} "
            f"primary={self.primary_value} secondary={self.secondary_value} "
            f"meets={self.meets_limit} fund={self.gate.may_fund}"
        )


def _pool_outcomes(
    ctx: CaseContext,
    deliveries: tuple[Delivery, ...],
    event: str,
) -> tuple[int | None, str, tuple[str, ...]]:
    """Sum the qualifying outcome across deliveries, superseding revisions.

    Returns (count, status, report_ids). A pending row that is not accompanied
    by a confirmed value makes the whole pool pending.
    """
    from . import semantics  # local import avoids a module cycle at import time

    facts = [
        fact
        for delivery in deliveries
        for fact in ctx.outcomes()
        if fact.delivery_id == delivery.delivery_id and fact.event == event
    ]

    resolved = semantics.supersede(
        facts,
        key=lambda f: (f.delivery_id, f.event),
        as_of=ctx.as_of,
        reported_on=lambda f: f.reported_on,
        treatment=lambda f: semantics.classify_definition(
            f.measurement_definition
        ).treatment,
    )

    visible_resolved = [f for f in resolved.values()]
    if not visible_resolved:
        return None, STATUS_UNAVAILABLE, ()

    report_ids = tuple(sorted(f.report_id for f in visible_resolved))
    total = 0
    saw_value = False
    for fact in visible_resolved:
        if fact.count is None:
            continue
        saw_value = True
        total += fact.count

    if not saw_value:
        return None, STATUS_PENDING, report_ids
    return total, STATUS_CONFIRMED, report_ids


def _pool_secondary(
    ctx: CaseContext,
    deliveries: tuple[Delivery, ...],
    metric: str,
    operator: str,
    limit: float | None,
) -> tuple[
    float | None,
    str,
    bool | None,
    int | None,
    int | None,
    int | None,
    tuple[str, ...],
    tuple[str, ...],
]:
    """Pool a secondary metric across deliveries.

    Returns (value, status, meets_limit, numerator, denominator, window_days,
    report_ids, dropped_ids). A pending member makes the pool pending, which
    means `meets_limit` is None and the candidate cannot be funded.
    """
    facts = [
        fact
        for delivery in deliveries
        for fact in ctx.secondary()
        if fact.delivery_id == delivery.delivery_id and fact.metric == metric
    ]
    pending_facts = [
        fact
        for delivery in deliveries
        for fact in ctx.secondary_pending()
        if fact.delivery_id == delivery.delivery_id and fact.metric == metric
    ]

    all_facts: list[SecondaryFact] = list(facts) + list(pending_facts)
    if not all_facts:
        return None, STATUS_UNAVAILABLE, None, None, None, None, (), ()

    report_ids = tuple(sorted(f.report_id for f in all_facts))
    numerator = 0
    denominator = 0
    window_days: int | None = None
    for fact in facts:
        if fact.numerator is None:
            continue
        numerator += fact.numerator
        denominator += fact.denominator or 0
        window_days = fact.window_days if window_days is None else window_days

    if pending_facts:
        value = None
        status = STATUS_PENDING
    elif denominator:
        metric_result = calc.rate(numerator, denominator, window_days)
        value = metric_result.value
        status = metric_result.status
    else:
        value = None
        status = STATUS_UNAVAILABLE

    meets = calc.meets(value, operator, limit) if status == STATUS_CONFIRMED else None
    # A partial window is reported but still judged for now.
    if status == STATUS_UNAVAILABLE:
        meets = None
    return (
        value,
        status,
        meets,
        numerator if denominator else None,
        denominator or None,
        window_days,
        report_ids,
        (),
    )


def _primary_for(
    objective: str,
    spend_usd: float,
    outcomes: int | None,
    category: str,
    outcome_value: float | None,
    incentive_cost: float | None,
    net_ratio_basis: float | None = None,
) -> tuple[float | None, str, float | None]:
    """Compute the objective's headline value for a candidate."""
    if objective == "cost_per_outcome":
        result = calc.cost_per_outcome(spend_usd, outcomes)
        return result.value, result.unit, None
    if objective == "max_confirmed_outcomes":
        result = calc.confirm_count(outcomes, None)
        return result.value, result.unit, None
    if objective == "net_value":
        result = calc.net_value(outcomes, outcome_value, incentive_cost, spend_usd)
        ratio = (
            calc.net_value_per_dollar(result.value, net_ratio_basis or spend_usd).value
            if result.value is not None
            else None
        )
        return result.value, result.unit, ratio
    raise ValueError(f"unknown objective: {objective!r}")


def build_candidates(
    ctx: CaseContext,
    *,
    include_blocked: bool = True,
) -> tuple[Candidate, ...]:
    """Assemble the candidate set for one case.

    Two inclusion rules, both verified against the worked samples:

    * **Ineligible placements never produce candidates.** No sample
      `decision_metrics_json` row references one; that was confirmed across all
      270 metric rows.
    * **Eligible placements with a zero cap DO produce candidates**, and they
      appear in `decision_metrics_json` with their metrics, because the client is
      shown why a placement was closed. Nine of the 37 samples do this
      (`case_03`, `case_04`, `case_08`, `case_15`, `case_19`, `case_23`,
      `case_25`, `case_29`, `case_34`). They are never funded: `apply_gates()`
      rejects them, and the allocator cannot place money against a zero ceiling.

    Ads with no delivery in a placement are skipped entirely: nothing ran there,
    so there is no evidence to report.
    """
    request = ctx.request
    objective = request.objective
    candidates: list[Candidate] = []

    for scope in ctx.scopes().eligible:
        for ad in ctx.ads():
            deliveries = ctx.deliveries_for(ad.ad_id, scope.scope_id)
            if not deliveries:
                continue

            cap = resolve_cap(scope, ctx.limits(scope_id=scope.scope_id), ctx.as_of, ad_id=ad.ad_id)
            if cap.is_blocked and not include_blocked:
                continue
            eligibility = check_eligibility(scope, ad, cap, ctx.case_id)

            deliveries_sorted = tuple(sorted(deliveries, key=lambda d: (d.delivery_date, d.delivery_id)))
            spend = round(sum(d.spend_usd for d in deliveries_sorted), 2)

            outcomes, outcome_status, outcome_ids = _pool_outcomes(
                ctx, deliveries_sorted, request.success_event
            )
            (
                sec_value,
                sec_status,
                sec_meets,
                sec_num,
                sec_den,
                sec_window,
                sec_ids,
                sec_dropped,
            ) = _pool_secondary(
                ctx,
                deliveries_sorted,
                request.secondary_metric,
                request.secondary_operator,
                request.secondary_limit_pct,
            )

            primary_value, primary_unit, net_ratio = _primary_for(
                objective,
                spend,
                outcomes if outcome_status == STATUS_CONFIRMED else None,
                "",
                request.outcome_value_usd,
                request.incentive_cost_usd,
            )

            candidate = Candidate(
                ad_id=ad.ad_id,
                scope_id=scope.scope_id,
                case_id=ctx.case_id,
                ad=ad,
                scope=scope,
                cap=cap,
                eligibility=eligibility,
                deliveries=deliveries_sorted,
                spend_usd=spend,
                outcomes=outcomes,
                outcome_status=outcome_status,
                outcome_report_ids=outcome_ids,
                secondary_metric=request.secondary_metric,
                secondary_operator=request.secondary_operator,
                secondary_limit=request.secondary_limit_pct,
                secondary_value=sec_value,
                secondary_status=sec_status,
                secondary_numerator=sec_num,
                secondary_denominator=sec_den,
                secondary_window_days=sec_window,
                secondary_report_ids=sec_ids,
                meets_limit=sec_meets,
                limit_dropped_ids=sec_dropped,
                primary_value=primary_value,
                primary_unit=primary_unit,
                net_per_dollar=net_ratio,
            )
            candidate.gate = apply_gates(candidate, minimum=None)
            candidates.append(candidate)

    candidates.sort(key=lambda c: (c.scope_id, c.ad_id))
    return tuple(candidates)


def apply_gates(
    candidate: Candidate,
    *,
    minimum: int | None = None,
) -> GateResult:
    """Decide whether a candidate may be funded, recording every reason."""
    reasons: list[str] = list(candidate.eligibility.reasons)

    if candidate.cap.is_blocked and not reasons:
        reasons.append(candidate.cap.blocking_reason or "cap is zero")

    has_confirmed = (
        candidate.outcome_status == STATUS_CONFIRMED
        and candidate.outcomes is not None
    )

    if candidate.outcome_status == STATUS_PENDING:
        reasons.append("outcome report pending at cutoff")
    elif not has_confirmed:
        reasons.append("no confirmed qualifying outcome")

    if candidate.outcome_status == STATUS_CONFIRMED and candidate.outcomes == 0:
        reasons.append("no confirmed qualifying outcome")

    min_applied = False
    if minimum is not None and has_confirmed:
        min_applied = True
        if not calc.min_evidence_met(candidate.outcomes, minimum):
            reasons.append(
                f"needs at least {minimum} confirmed outcomes, has {candidate.outcomes}"
            )

    guardrail_ok = candidate.meets_limit is True
    if candidate.secondary_status == STATUS_PENDING:
        reasons.append("secondary report pending at cutoff")
    elif candidate.secondary_status == STATUS_UNAVAILABLE:
        reasons.append("secondary metric unavailable")
    elif not guardrail_ok:
        reasons.append(
            f"secondary {candidate.secondary_value} breaches "
            f"{candidate.secondary_operator} {candidate.secondary_limit}"
        )

    return GateResult(
        may_fund=not reasons,
        rejection_reasons=tuple(reasons),
        has_confirmed_outcome=has_confirmed,
        guardrail_status=candidate.secondary_status,
        meets_limit=candidate.meets_limit,
        min_evidence_applied=min_applied,
    )


# ---------------------------------------------------------------------------
# Peer comparability
# ---------------------------------------------------------------------------


def is_comparable_peer(
    peer_ad: Ad,
    peer_outcome_events: tuple[str, ...],
    client_event: str,
    peer_metric: str | None,
    client_metric: str,
    peer_window_days: int | None,
    client_window_days: int | None,
) -> tuple[bool, tuple[str, ...]]:
    """Whether a peer's performance may be used as a benchmark.

    `problem_statement.md` allows a peer benchmark only when the goal, audience
    and measurement window are comparable. Every one of the 14 peer ads fails
    this test: their event and metric names differ from the client's, so the
    honest answer quotes the peer extract as inspiration and refuses the
    benchmark.

    Returns (comparable, reasons_it_is_not).
    """
    reasons: list[str] = []
    if client_event not in peer_outcome_events:
        reasons.append(
            f"peer measures {peer_outcome_events or ('nothing',)}, not {client_event}"
        )
    if peer_metric is not None and peer_metric != client_metric:
        reasons.append(f"peer reports {peer_metric}, not {client_metric}")
    if (
        peer_window_days is not None
        and client_window_days is not None
        and peer_window_days != client_window_days
    ):
        reasons.append(
            f"peer window is {peer_window_days} days, client window is {client_window_days}"
        )
    return (not reasons), tuple(reasons)
