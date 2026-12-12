# 16 — Special Rules and the Bespoke Ask Layer

Plain rank-and-fill reproduces the 37 worked samples exactly (see
[`17-baseline-and-sensitivity.md`](17-baseline-and-sensitivity.md)), but it models **none** of the
special rules. Those rules appear in roughly **123 of the 500 scored cases** `[verified]`, and they
are where the remaining score lives.

## 16.1 The population `[verified]`

Distinct counts; a case can carry several:

| Rule | Cases | What it changes |
| --- | --- | --- |
| Minimum-evidence requirement | 40 | Forces a holding plan when the option is unproven |
| Projection / round-down | 38 | Changes the reported number, or the position's ranking |
| Net-contribution terms | 36 | Changes the objective arithmetic |
| Per-arm test price | 14 | Adds `estimated_cost_usd` / `fits_budget` |
| Alternative / full-budget reservation | 11 | Forces a single-placement whole-budget commit |
| Signed block, no partial booking | 10 | Block sizes instead of continuous fill |
| **Union** | **123** | |
| Plain allocation (no special rule) | 377 | Baseline rank-and-fill is sufficient |

## 16.2 Minimum-evidence requirement (~40 cases)

**Shape** `[verified]`: *"require at least N confirmed outcomes before funding an unproven option"*,
*"if a placement has no confirmed outcomes, hold the spend"*.

**Observed in the samples:** `case_13` is the flagship — every settled candidate breaches the no-show
limit and the only promising option is pending, so the worked plan allocates **nothing** and holds all
$200:

> "Hold the spend. The settled Northeast option misses the no-show limit. Revisit ad_56 once its
> Jan 20 report lands if it meets the 15% cap."

**Rule:** if a candidate has **no confirmed qualifying outcomes** at the cutoff, it cannot be funded,
regardless of how attractive its funnel numbers look. Funnel data (installs, starts, clicks) is **not**
evidence of the qualifying outcome.

**Implementation:**

```python
def eligible_for_funding(c, spec) -> bool:
    if c.outcomes is None or c.outcomes == 0:        # no confirmed qualifying outcome
        return False
    if spec.min_confirmed is not None and c.outcomes < spec.min_confirmed:
        return False
    return True
```

**Do not invent statistics.** The dataset states its own minimum-evidence rule in the request text, so
apply the stated rule rather than a significance test the client never asked for.

## 16.3 Projection and round-down (~38 cases)

**Shape:** *"project the ... and round down"*, *"forecast"*, *"whole dollars"*.

**Observed:** `case_25` asks for the rate if one verified project failed — a sensitivity projection.
`case_636` asks how much room remains above the experiment's minimum. Several cases ask for a forecast
figure that must be floored rather than rounded half-up.

**Rule:** when the request asks for a projection, use `projected` as the status and truncate toward
zero (`math.floor` for positives). Never round half-up when the request says "round down". When the
projection is used only for narrative (not for the allocation), say so.

**Implementation:**

```python
def project_floor(value: float) -> int:
    return math.floor(value)          # never round()

def project_budget(unit_cost: float, budget: float) -> int:
    return math.floor(budget / unit_cost) if unit_cost else 0
```

## 16.4 Net-contribution terms (~36 cases)

**Shape:** *"Calculate value using the signed contribution per qualifying unit ... $22 per qualifying
unit for ad_09 and $25 for ad_11."* (`case_36`)

**Rule:** the request **overrides** the `outcome_value_usd` column. Per-unit terms may be **per ad**,
not per campaign, so the value must be attached to the candidate, not to the request.

**Implementation:**

```python
def unit_value(candidate, request, spec) -> float:
    if spec.per_unit_terms:
        return spec.per_unit_terms.get(candidate.ad_id, request.outcome_value_usd)
    return request.outcome_value_usd
```

`outcome_value_usd` is present in only **36** requests and `incentive_cost_usd` in **10** `[verified]`,
so the column is not always available — but the special-rule cases often supply their own terms in
prose instead.

Net value = `units * unit_value` (minus `incentive_cost * units` when given); per-dollar net value =
`net / observed_spend`. `case_12` shows the tie-break in action: the sample books the market with the
**higher net value per dollar** ($5.39) ahead of the one with the larger absolute total.

## 16.5 Signed blocks — no partial booking (~10 cases)

**Shape:** *"signed block"*, *"no partial booking"*, *"cannot be split"*, *"whole $"*.

**Rule:** the allocation must be a whole number of blocks, or the whole budget committed to one
placement. Continuous fill is wrong here.

**Rule + eligibility:** combine with the cap so the block count is
`min(blocks_affordable, cap // block_size)`.

**Implementation — exhaustive enumeration.** With 2-6 candidates per case `[verified]`, brute force is
both correct and cheap, and beats any heuristic:

```python
def best_block_plan(budget, candidates, block_size, objective, caps):
    best = None
    max_n = int(budget // block_size)
    # enumerate allocations of whole blocks across the eligible candidates
    for combo in product(range(max_n + 1), repeat=len(candidates)):
        if sum(combo) * block_size > budget: continue
        if any(combo[i] * block_size > caps[i] for i in range(len(candidates))): continue
        score = objective_score(combo, candidates)
        if best is None or score > best.score:
            best = Plan(combo, score)
    return best or hold_plan(budget)
```

An ILP solver is overkill at this size and would add a dependency for no gain.

## 16.6 Alternative / full-budget reservation (~11 cases)

**Shape:** *"reserve the full budget"*, *"commit the whole amount to one placement"*, *"alternative"*
(choose A or B, not a split).

**Rule:** the answer is a single placement taking the entire budget, not a diversified split. Evaluate
each alternative as a whole-budget commitment and pick the best that satisfies every constraint.

**Implementation:** enumerate one-placement whole-budget commits; if none passes the guardrail, hold.

## 16.7 Peer benchmark — the refuse case (~19 cases)

**Shape:** *"Can we use New Balance to set an engagement target for the next creative test? ...
Use delivery_1977 as the reference extract"* (`case_68`).

**Verified:** all 14 peer ads have real deliveries and real outcomes, but the peer's metric and event
names differ from the client's — `verified_in_store_footwear_sale` vs
`retained_eligible_air_monarch_iv_order`, `return_rate` vs `eligible_air_monarch_iv_return_rate`,
`engagement_interaction` vs `attributed_new_app_install`. `[verified]`

**Rule:** `problem_statement.md` permits a peer benchmark *"only when the goal, audience, and
measurement window are comparable."* Here they are not, so the correct behaviour is to **refuse the
benchmark**, quote the peer extract as inspiration, and propose a controlled test instead.

**Observed precedent:** `case_33` in the worked set does exactly this — *"Meesho's free-delivery line
is worth testing, but it also ran with a first-order discount in a separate flight."*

**Implementation:**

```python
def peer_comparable(peer, client) -> bool:
    return (peer.goal_event == client.success_event
            and peer.audience_key == client.audience_key
            and peer.window_days == client.window_days)
```

When false: `comparisons_json` carries a **proposed** test (if the request asks for one) and the
rationale states the benchmark cannot be used. Peer numbers never enter `decision_metrics_json`.

## 16.8 The bespoke derived numbers

The requests demand specific computed figures that are not in any column. Each is a small, testable
function in the calculator library.

| Ask | Example | Function |
| --- | --- | --- |
| Largest tolerable failures | `case_03`: "Work out the largest number of late orders that its reviewed cohort could tolerate" | `max_tolerable(n, limit, op)` |
| Percentage-point cushion | `case_21`: "calculate the percentage-point cushion for each" | `cushion_points(value, limit)` |
| Stress test | `case_08`, `case_25`, `case_28`: "counting one additional return" | `stress(n, d, delta)` |
| Shortfall to a minimum | `case_637`: "calculate the shortfall against the $25-per-arm minimum" | `shortfall(available, per_arm, arms)` |
| Per-$100 yield | `case_05`: "claims per $100 of observed ad spend" | `per_hundred(n, spend)` |
| Share reaching delivery | `case_20`: "the share of that ad's observed order starts that reached delivery" | `rate(n, d)` |
| Net contribution at a unit value | `case_27`: "observed net contribution ... at the stated unit value" | `net_value(units, value)` |
| CTA clicks per 100 playbacks | `case_34`: "CTA clicks per 100 playbacks at the start of the current opening" | `cta_per_100(segment)` |
| Test cost and feasibility | `case_636`: two arms plus fees vs the balance | `test_cost(arms, fee)`, `fits(...)` |

**The `max_tolerable` derivation** deserves its own note because the request words it backwards from
the usual reasoning: to find how many failures a cohort of size `n` can absorb under a limit `L`,
compute `floor(L * n / 100)` and check the boundary case, since the limit is inclusive for `<=`.

## 16.9 How a new ask is handled

If the request needs a computation that is not in the library:

1. The LLM supplies a **formula** plus the evidence references it needs.
2. The formula is evaluated in a restricted evaluator (arithmetic on named evidence values only — no
   imports, no attribute access, no I/O).
3. The result is computed by code, tagged with its inputs, and cited.

This is genuine contextual reasoning with **code doing every calculation** — the model chooses the
formula, never the number. It also means a novel ask degrades gracefully instead of silently
producing nothing.

## 16.10 Ordering the rules

Rules interact, so they must be applied in a fixed order:

```text
1  cutoff filter            (15-time-and-definition-model)
2  supersede snapshots      (15) — latest visible row per delivery+event / delivery+metric
3  drop placeholders        (15) — dashboard placeholders, partial final day
4  definition classification(15) — status per fact
5  eligibility gate         (scope.eligible, cap > 0, ad_source == campaign)
6  guardrail gate           (meets_limit with the request's operator)
7  minimum evidence         (16.2) — confirmed outcomes present
8  objective arithmetic     (16.4 net-contribution terms override the column)
9  projection / rounding    (16.3) when the ask requires it
10 selection                (baseline rank-and-fill, or exhaustive search for blocks / alternatives)
11 reconciliation           (exact; unallocated = budget - rollout)
12 test plan                (cost from 16.6/16.8; fits_budget, fits_deadline)
13 render + validate
```

Steps 1-4 are non-negotiable prerequisites: every downstream number is wrong if a future row or a
placeholder leaks in.

## 16.11 Testing the rules

| Rule | Test |
| --- | --- |
| Minimum evidence | A candidate with 0 confirmed outcomes is never funded; `case_13` yields `[]` and full unallocated |
| Projection | `floor` is used, not `round`; a `.5` value truncates down |
| Net terms | A per-ad term overrides `outcome_value_usd`; `case_36`'s $22/$25 split is applied per ad |
| Blocks | The allocation is a whole multiple of the block size and never exceeds the cap |
| Reservation | The plan commits the full budget to exactly one placement |
| Peer | A non-comparable peer never appears in `decision_metrics_json`; the rationale refuses the benchmark |
| Derived numbers | `max_tolerable`, `cushion_points`, `stress`, and `shortfall` reproduce the sample figures |
| Rule order | A case with a pending outcome **and** a zero cap **and** a block rule still produces a valid row |
