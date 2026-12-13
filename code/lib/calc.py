"""Metric math.

Every number that reaches `output.csv` is produced here. These are pure
functions: no I/O, no model calls, no globals, no state. That makes them
individually testable, and it makes the output reproducible.

Rounding conventions (docs/09-tool-design.md):
  * percentages and rates -> 2 decimals
  * money                 -> 2 decimals
  * counts                -> integers
  * projections           -> floor toward zero, never round-half-up

The `null` vs `0` distinction is enforced by returning status alongside value:

    value is None  -> pending (not settled) or unavailable (no usable evidence)
    value == 0     -> a measured zero

References: docs/09-tool-design.md, docs/15-time-and-definition-model.md
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import config
from .config import (
    OP_GE,
    OP_LE,
    RATE_DECIMALS,
    STATUS_CONFIRMED,
    STATUS_PENDING,
    STATUS_PROJECTED,
    STATUS_UNAVAILABLE,
)

__all__ = [
    "Metric",
    "cap_of",
    "cost_per_outcome",
    "cushion_points",
    "cta_per_100",
    "max_tolerable",
    "meets",
    "min_evidence_met",
    "net_value",
    "net_value_per_dollar",
    "per_dollar",
    "per_hundred",
    "project_floor",
    "rate",
    "rate_from_reports",
    "shortfall",
    "stress",
    "summarise_rate",
]


# ---------------------------------------------------------------------------
# Result carrier
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Metric:
    """A computed value with its status and the counts behind it.

    `unit` mirrors the output contract's `unit` field ("USD", "percent",
    "count"). `numerator`/`denominator` are carried for citation, so a rationale
    can say "3 of 25 reviewed installs" without recomputing.
    """

    value: float | None
    status: str
    unit: str
    numerator: int | None = None
    denominator: int | None = None
    window_days: int | None = None

    @property
    def is_usable(self) -> bool:
        return self.value is not None and self.status in (
            STATUS_CONFIRMED,
            STATUS_PROJECTED,
        )

    @property
    def is_pending(self) -> bool:
        return self.status == STATUS_PENDING

    @property
    def is_unavailable(self) -> bool:
        return self.status == STATUS_UNAVAILABLE


def _round(value: float, decimals: int = RATE_DECIMALS) -> float:
    """Round half-up at the given precision, avoiding binary drift.

    Uses Decimal-free arithmetic: scaling by 10**d then rounding is adequate
    here because every input is a quotient of small integers or a money amount
    with at most 2 decimals.
    """
    factor = 10 ** decimals
    scaled = value * factor
    # guard against 4.125 -> 4.12 due to binary representation
    rounded = math.floor(scaled + 0.5) if scaled >= 0 else math.ceil(scaled - 0.5)
    return rounded / factor


# ---------------------------------------------------------------------------
# Primary metrics
# ---------------------------------------------------------------------------


def cost_per_outcome(spend_usd: float | None, outcomes: int | None) -> Metric:
    """Spend divided by qualifying outcomes.

    * outcomes is None  -> pending: the outcome count has not settled
    * outcomes == 0     -> unavailable: the ratio is undefined, and the AT&T
                           brief says to report spend and zero outcomes and
                           leave the ratio blank
    * spend is None/0   -> unavailable
    """
    if outcomes is None:
        return Metric(None, STATUS_PENDING, "USD")
    if spend_usd is None or spend_usd <= 0:
        return Metric(None, STATUS_UNAVAILABLE, "USD", numerator=outcomes, denominator=0)
    if outcomes == 0:
        return Metric(None, STATUS_UNAVAILABLE, "USD", numerator=0, denominator=None)
    return Metric(
        _round(spend_usd / outcomes),
        STATUS_CONFIRMED,
        "USD",
        numerator=None,
        denominator=outcomes,
    )


def net_value(
    outcomes: int | None,
    unit_value: float | None,
    incentive_cost: float | None = None,
    spend_usd: float | None = None,
) -> Metric:
    """Net contribution: `outcomes * unit_value - incentive * outcomes - spend_usd`.

    The observed ad spend is deducted. This was verified against the worked
    samples, not assumed: for `case_12` the sample reports 436.0 for 19
    retained orders at a stated value of $26 with $58 of observed spend, and
    `19 * 26 - 58 = 436` exactly. An earlier draft omitted the spend deduction
    and mismatched all 16 net_value sample rows.

    unit_value is the signed contribution per qualifying unit. A request may
    supply its own per-ad terms, which override `outcome_value_usd`; that
    override happens in the policy layer, not here.
    """
    if outcomes is None:
        return Metric(None, STATUS_PENDING, "USD")
    if unit_value is None:
        return Metric(None, STATUS_UNAVAILABLE, "USD", numerator=0, denominator=outcomes)
    per_unit = unit_value - (incentive_cost or 0.0)
    gross = per_unit * outcomes
    if spend_usd is None:
        return Metric(_round(gross), STATUS_CONFIRMED, "USD", numerator=int(outcomes))
    return Metric(
        _round(gross - spend_usd),
        STATUS_CONFIRMED,
        "USD",
        numerator=int(outcomes),
        denominator=None,
    )


def net_value_per_dollar(net: float | None, spend_usd: float | None) -> Metric:
    """Net contribution per dollar of observed ad spend.

    `case_12` ranks Midwest ($5.39 per dollar) ahead of Northeast ($4.70) on
    this ratio, which is the tie-break the request asks for.
    """
    if net is None:
        return Metric(None, STATUS_PENDING, "USD")
    if not spend_usd:
        return Metric(None, STATUS_UNAVAILABLE, "USD")
    return Metric(_round(net / spend_usd), STATUS_CONFIRMED, "USD")


def confirm_count(count: int | None, settles_on: str | None = None) -> Metric:
    """A raw qualifying-outcome count, carrying its status.

    Used for `max_confirmed_outcomes`, where the objective is the count itself.
    """
    if count is None:
        status = STATUS_PENDING if settles_on else STATUS_UNAVAILABLE
        return Metric(None, status, "count")
    return Metric(float(count), STATUS_CONFIRMED, "count", numerator=int(count))


# ---------------------------------------------------------------------------
# Secondary rates and the limit check
# ---------------------------------------------------------------------------


def rate(
    numerator: int | None,
    denominator: int | None,
    window_days: int | None = None,
) -> Metric:
    """A percentage rate from counts, as a percent (0-100 scale).

    * numerator None      -> pending (a settlement row exists)
    * denominator None/0  -> unavailable (the rate is undefined, not zero)
    * numerator 0         -> a measured zero percent, which is not the same
                             thing as a missing value
    """
    if numerator is None:
        return Metric(None, STATUS_PENDING, "percent", denominator=denominator,
                      window_days=window_days)
    if not denominator:
        return Metric(None, STATUS_UNAVAILABLE, "percent", numerator=int(numerator),
                      denominator=denominator, window_days=window_days)
    value = _round(100.0 * numerator / denominator)
    return Metric(value, STATUS_CONFIRMED, "percent", numerator=int(numerator),
                  denominator=int(denominator), window_days=window_days)


def meets(
    value: float | None,
    operator: str,
    limit: float | None,
) -> bool | None:
    """Whether a value satisfies the client's limit.

    Two rules that matter:

    * **A value exactly at the limit passes.** `case_25` funds an ad at exactly
      94.0% against a `>= 94` floor, and the request text says the reviewer was
      wrong to treat that as a rejection.
    * **A missing value is not a pass.** It returns None, which means "not
      established", never True.
    """
    if value is None or limit is None:
        return None
    if operator == OP_LE:
        return value <= limit
    if operator == OP_GE:
        return value >= limit
    raise ValueError(f"unknown secondary operator: {operator!r}")


def rate_from_reports(
    facts,
    as_of: str,
) -> tuple[int, int, bool]:
    """Pool visible secondary facts into (numerator, denominator, has_pending).

    Facts are already cutoff-filtered by the evidence layer, so this only pools.
    A pending fact in the series marks the result as not settled.
    """
    numerator = 0
    denominator = 0
    has_pending = False
    for fact in facts:
        if fact.numerator is None:
            has_pending = True
            continue
        numerator += fact.numerator
        denominator += fact.denominator or 0
    return numerator, denominator, has_pending


def summarise_rate(
    numerator: int,
    denominator: int,
    has_pending: bool,
) -> Metric:
    """Status helper: a pool with any pending member is pending overall."""
    if has_pending:
        return Metric(None, STATUS_PENDING, "percent", denominator=denominator)
    return rate(numerator, denominator)


# ---------------------------------------------------------------------------
# Capacity and eligibility
# ---------------------------------------------------------------------------


def cap_of(
    scope_cap: float | None,
    ad_limit: float | None,
) -> float:
    """The binding ceiling for a placement, as `min(scope cap, ad limit)`.

    Rules, in order:
      * a scope cap of 0 (or less) is a closed placement  -> 0
      * an ad limit of 0 (or less) is a hard stop         -> 0
      * **a NULL scope cap means the scope states no ceiling of its own**, so an
        ad limit, when present, supplies it -> that ad limit
      * when both are positive, the smaller binds
      * NULL on both sides means no ceiling is defined    -> 0

    The NULL rule matters: 80 eligible scopes carry a NULL `max_spend_usd`, and
    62 of them are only spendable because an `ad_limits` row supplies the cap.
    Treating a NULL scope cap as zero would silently drop those placements.
    """
    if scope_cap is not None and scope_cap <= 0:
        return 0.0
    if ad_limit is not None and ad_limit <= 0:
        return 0.0
    if scope_cap is None and ad_limit is None:
        return 0.0
    if scope_cap is None:
        return float(ad_limit)  # type: ignore[arg-type]
    if ad_limit is None:
        return float(scope_cap)
    return float(min(scope_cap, ad_limit))


def min_evidence_met(outcomes: int | None, minimum: int | None) -> bool:
    """The minimum-evidence gate.

    A candidate with no confirmed qualifying outcome cannot be funded, however
    attractive its funnel numbers look. When the request states its own floor
    (`minimum`), that floor applies instead of the default.
    """
    if outcomes is None or outcomes == 0:
        return False
    if minimum is None:
        return True
    return outcomes >= minimum


# ---------------------------------------------------------------------------
# Derived numbers the requests ask for
# ---------------------------------------------------------------------------


def max_tolerable(
    cohort: int | None,
    limit_pct: float | None,
    operator: str = OP_LE,
) -> int | None:
    """The largest number of failures a cohort could absorb and still pass.

    For a `<=` ceiling, the largest k with `100k / n <= L` is `floor(L * n / 100)`.
    For a `>=` floor (a success floor), the largest number of failures is
    `n - ceil(L * n / 100)`.

    `case_03` asks this for a 23-unit cohort under a 6% late-order limit:
    floor(6 * 23 / 100) = floor(1.38) = 1.
    """
    if cohort is None or limit_pct is None or cohort <= 0:
        return None
    exact = limit_pct * cohort / 100.0
    if operator == OP_LE:
        # allow for float error at exact integers, e.g. 5 * 20 / 100 = 1.0
        return int(math.floor(exact + 1e-9))
    if operator == OP_GE:
        required_successes = int(math.ceil(exact - 1e-9))
        return max(0, cohort - required_successes)
    raise ValueError(f"unknown operator: {operator!r}")


def cushion_points(value: float | None, limit: float | None) -> float | None:
    """Percentage points of headroom between a value and its ceiling.

    `case_21` asks for the cushion against a 10% return ceiling:
    10 - 5.88 = 4.12 for California, 10 - 5.56 = 4.44 for New York.
    """
    if value is None or limit is None:
        return None
    return _round(limit - value)


def stress(
    numerator: int,
    denominator: int,
    delta: int = 1,
    operator: str = OP_LE,
    limit: float | None = None,
) -> tuple[float | None, bool | None]:
    """Recompute a rate with `delta` added to the numerator, cohort held fixed.

    `case_08`: 1/16 = 6.25% passes a 9% limit; 2/16 = 12.50% does not.
    `case_25`: 47/50 = 94.0% passes a `>= 94` floor; 46/50 = 92.0% does not.
    """
    stressed = rate(numerator + delta, denominator)
    if limit is None:
        return stressed.value, None
    return stressed.value, meets(stressed.value, operator, limit)


def per_hundred(count: float | None, spend_usd: float | None) -> float | None:
    """Count per $100 of observed spend.

    `case_05` reports 41.51 and 28.57 eligible claims per $100.
    """
    if count is None or not spend_usd:
        return None
    return _round(100.0 * count / spend_usd)


def per_dollar(count: float | None, denominator: float | None) -> float | None:
    """Count per unit of a denominator (spend, starts, playbacks)."""
    if count is None or not denominator:
        return None
    return _round(count / denominator)


def cta_per_100(playbacks_at_start: int | None, cta_clicks: int | None) -> float | None:
    """CTA clicks per 100 playbacks at a video segment start.

    `case_34` compares the current opening (7 clicks / 980 starts = 0.71) with a
    later pickup-time selector (29 / 549 = 5.28).
    """
    if not playbacks_at_start or cta_clicks is None:
        return None
    return _round(100.0 * cta_clicks / playbacks_at_start)


def shortfall(
    available_usd: float | None,
    per_arm_usd: float | None,
    arms: int = 2,
) -> float | None:
    """How much is missing to afford a proposed test.

    `case_637`: a $25-per-arm two-arm test needs $50 against $30 available, so
    the shortfall is $20.
    """
    if available_usd is None or per_arm_usd is None:
        return None
    return _round(per_arm_usd * arms - available_usd)


def test_cost(
    per_arm_usd: float | None,
    arms: int = 2,
    one_time_fee_usd: float | None = None,
) -> float | None:
    """Total cost of a proposed test: both arms plus any one-time fee."""
    if per_arm_usd is None:
        return None
    return _round(per_arm_usd * arms + (one_time_fee_usd or 0.0))


def fits_budget(available_usd: float | None, cost_usd: float | None) -> bool | None:
    """Whether the budget left after the rollout can cover the test."""
    if available_usd is None or cost_usd is None:
        return None
    return available_usd >= cost_usd - config.CENT_TOLERANCE


def project_floor(value: float | None, unit: float | None = None) -> Metric:
    """A projection, floored - never rounded half-up.

    Some requests ask how many units a budget can buy and require the answer
    truncated. Rounding up would over-promise.
    """
    if value is None:
        return Metric(None, STATUS_PENDING, "count")
    if unit is None:
        return Metric(float(math.floor(value + 1e-9)), STATUS_PROJECTED, "count")
    if unit <= 0:
        return Metric(None, STATUS_UNAVAILABLE, "count")
    return Metric(float(math.floor(value / unit + 1e-9)), STATUS_PROJECTED, "count")


def reconcile(
    budget_usd: float,
    allocations: list[float],
) -> tuple[float, float]:
    """Split a budget into (allocated_total, unallocated).

    Exact to the cent. `unallocated_budget_usd` is computed from the rollout
    allocations alone: a proposed test's cost is never subtracted from it.
    """
    allocated = _round(sum(allocations))
    unallocated = _round(round(budget_usd, 2) - allocated)
    return allocated, unallocated
