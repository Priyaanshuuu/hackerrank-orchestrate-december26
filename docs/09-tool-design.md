# 09 — Tool Design

The exact retrieval, analytics, reasoning, and validation functions the agent needs, with signatures,
behavior, and worked examples.

## 9.1 Layer 1 — Retrieval (read-only, deterministic)

These functions do no arithmetic. They return cutoff-clean records with their source IDs attached.

```python
def get_brief(campaign_id: str) -> Brief
```
Locates `dataset/campaign_briefs/<file>.md` by scanning for `Campaign ID` `<campaign_id>`, then
extracts goal, primary metric, qualifying outcome, total budget, testing allowance, deadline.

```python
def get_scopes(case_id: str) -> ScopeSplit
```
Returns `eligible: list[Scope]` and `ineligible: list[Scope]`.

```python
def get_caps(scope_ids: list[str], ad_ids: list[str], as_of: str) -> dict[tuple[str, str], Cap]
```
Resolves `ad_limits` rows with `effective_on <= as_of`, preferring the latest `effective_on` per
`(scope_id, ad_id)`. Returns `max_spend_usd`, `remaining_capacity`, `limit_id`, `reason`.

```python
def get_candidates(case_id: str, campaign_id: str, as_of: str) -> list[Candidate]
```
The join described in [`04-dataset-architecture.md`](04-dataset-architecture.md): eligible scopes x
campaign ads x deliveries x cutoff-filtered reports.

```python
def get_outcomes(delivery_ids: list[str], event: str, as_of: str) -> list[OutcomeRecord]
def get_secondary(delivery_ids: list[str], metric: str, as_of: str) -> list[SecondaryRecord]
```
Both apply `reported_on <= as_of` and mark the rest pending.

```python
def get_ab_comparison(comparison_id: str, as_of: str) -> AbComparison | None
```
Returns arms, their delivery ids, `changed_element`, `held_fixed`, `assignment_method`,
`reported_on`, plus the pooled metrics per arm.

```python
def get_video_segments(delivery_ids: list[str], as_of: str) -> list[Segment]
def get_media(ad_id: str) -> MediaRef | None
```
`Segment` carries `segment_start_ms`, `segment_end_ms`, `playbacks_at_start`, `playbacks_at_end`,
`cta_clicks`, and a preformatted `reference` string like `"00:03–00:04"`.

```python
def get_peer_delivery(delivery_id: str) -> PeerExtract | None
```
Returns the peer ad, its copy, media path, outcome rows, and secondary rows — for reading, never
for funding.

## 9.2 Layer 2 — Analytics (pure functions, no I/O)

Every one of these is unit-testable in isolation. Rounding rule: 2 decimal places for percentages and
rates, whole dollars for allocations.

```python
def cost_per_outcome(spend_usd: float, outcomes: int | None) -> tuple[float | None, str]
```
Returns `(value, status)`. Zero outcomes -> `(None, "unavailable")` with spend and zero outcomes
reported separately, per the AT&T brief. `None` outcomes -> `(None, "pending")`.

```python
def net_value(outcomes: int, unit_value: float, incentive: float = 0.0) -> float
def net_value_per_dollar(net: float, spend_usd: float) -> float | None
```

```python
def count_outcomes(records: list[OutcomeRecord]) -> tuple[int | None, str]
```

```python
def rate(numerator: int | None, denominator: int | None) -> tuple[float | None, str]
```
`(None, "pending")` when the numerator is missing; `(None, "unavailable")` when the denominator is
zero or missing; otherwise `round(100 * num / den, 2)` with status `confirmed`.

```python
def meets_limit(value: float | None, operator: str, limit: float) -> bool | None
```
`<=` -> `value <= limit`; `>=` -> `value >= limit`; `None` when the value is `None`. **A value exactly
at the limit passes.**

```python
def cap_of(scope_cap: float | None, ad_limit: float | None) -> float
```
`min` of the two when the ad limit exists, else the scope cap; `0` when either is 0; `0` when the
scope cap is missing (ineligible).

```python
def allocate(budget: float, candidates: list[Candidate], objective: str) -> AllocationPlan
```
The rank-and-fill described in [`08-agent-workflow.md`](08-agent-workflow.md) Step 9.

```python
def rank_key(candidate: Candidate, objective: str) -> tuple
```
Total ordering with `ad_id` as the final tie-breaker, so results are stable.

```python
def pool_arms(comparison: AbComparison) -> list[ArmResult]
```
Sums spend, outcomes, and secondary numerators/denominators across an arm's deliveries. Only pools
when the deliveries share a scope, audience, and window — otherwise the arms are listed separately
as `dataset/output_json.md` requires.

```python
def stress_test(numerator: int, denominator: int, extra: int = 1) -> tuple[float, bool]
```
Recomputes the rate with `extra` added to the numerator, denominator held fixed, and returns
`(new_value, still_meets_limit)`.

```python
def per_hundred(count: float, base: float) -> float | None
def per_dollar(count: float, spend: float) -> float | None
def cta_per_100_playbacks(segment: Segment) -> float | None
```

```python
def cutoff_filter(records, as_of: str) -> tuple[list, list]
```
Splits into `visible` and `pending`.

## 9.3 Layer 3 — Reasoning (LLM)

Three calls, each with a narrow job and a JSON-schema-checked response.

### `parse_question`

```python
def parse_question(question: str, request: Request, brief: Brief) -> DecisionSpec
```

Prompt contract — return **only** JSON matching the `DecisionSpec` schema. The prompt supplies the
request row and a one-paragraph brief digest, and asks the model to identify: the markets named, the
ads and deliveries cited, whether a completed comparison is cited, the sub-questions asked, any
per-arm test prices, any test deadline, and a one-sentence paraphrase.

Explicitly instructed: *"List only ids that appear verbatim in the question. Do not invent ids."*

### `interpret_creative`

```python
def interpret_creative(candidate: Candidate, segments: list[Segment],
                        peer: PeerExtract | None) -> CreativeBlock
```

Supplies the ad copy, CTA, media path, the segment table with computed CTA-per-100 rates, and any
peer creative the request points at. The model returns `element`, `proposed_change`, `reference`,
`reason`, and a `source_id` drawn from the supplied records.

Instructed: *"Quote the exact line of copy or the exact timestamp from the supplied records. Never
invent a timestamp."*

### `write_rationale`

```python
def write_rationale(plan: PlanBundle) -> str
```

Supplies: the chosen allocations, the rejected candidates with their rejection reasons, the computed
primary and secondary values, the unallocated amount, and the cited source IDs. The model returns two
to three sentences, in the voice of the worked samples, with every figure quoted from the prompt.

Instructed: *"Use only the numbers given. If a figure is not given, omit it."*

Fallback template when the model is unavailable:

```text
"Funded {ad}/{scope} at ${amount} ({cost} per qualifying outcome, {secondary}% secondary). \
Rejected {n} candidate(s): {reasons}. ${unallocated} of the ${budget} budget is unallocated \
because {blocking reason}."
```

## 9.4 Layer 4 — Validation (the gate)

```python
def validate_row(row: PlanRow, request: Request, store: EvidenceStore) -> ValidationResult
```

Returns `ValidationResult(passed: bool, failures: list[str])`. Checks:

| # | Check |
| --- | --- |
| 1 | 8 columns present; each `_json` cell is a JSON array of objects |
| 2 | `case_id` is in the scored set and appears exactly once |
| 3 | `sum(allocations) + unallocated == budget_usd` within 0.01 |
| 4 | Every `allocation_usd > 0` and `<= effective_cap` |
| 5 | Every allocated scope is eligible and belongs to the case |
| 6 | Every allocated ad belongs to the campaign and has `ad_source = 'campaign'` |
| 7 | No funded candidate has `meets_limit is not True` or a non-confirmed secondary |
| 8 | Every `source_id` resolves to an existing record |
| 9 | Every cited report row satisfies `reported_on <= as_of` |
| 10 | Types: pending -> `null`, measured zero -> `0`, numbers rounded to 2 dp |
| 11 | `comparisons_json` entries have `status` in {analyzed, proposed}; proposed entries have `comparison_id: null` and a `decision_rule` |
| 12 | `creative_recommendations_json` entries have `element` and `proposed_change` |

On failure the row is replaced by a hold plan and the failure list is written to the trace.

## 9.5 Tool interface

The tools are plain Python functions in `code/lib/`, called directly — **not** exposed as an LLM tool
loop. Reasons:

- Deterministic: no model decides which tool to call, so no candidate is silently skipped.
- Cheap: no per-call schema overhead in the prompt.
- Testable: each function is unit-testable without a model.
- The agent still *has* tools; it just calls them from code rather than from a model turn.

A thin tool facade exists so the same functions can be exposed over an optional API later if needed.

## 9.6 Token accounting

```python
@dataclass
class UsageCounter:
    model: str
    calls: int
    cached_calls: int
    input_tokens: int
    output_tokens: int
```

The LLM client increments the counter on every call and every cache hit. `usage_report.md` is
generated from the accumulated counters, so it always reflects the run that produced the CSV.

## 9.7 Test plan for the tools

| Tool | Test |
| --- | --- |
| `cutoff_filter` | `delivery_04`'s settled row is excluded at `as_of = 2026-06-05` |
| `rate` | pending numerator -> `(None, "pending")`; zero denominator -> `(None, "unavailable")` |
| `meets_limit` | 94 vs floor 94 -> `True`; 93.99 -> `False`; `<=` at exactly the limit -> `True` |
| `cap_of` | scope 70 + ad limit 55 -> 55; ad limit 0 -> 0; scope None -> 0 |
| `allocate` | budget 180, caps 55 and 110 -> allocations 55 + 110, unallocated 15 |
| `pool_arms` | multi-delivery arm pools correctly; incompatible arms stay separate |
| `stress_test` | (1,16) -> 6.25 pass; (2,16) -> 12.5 fail |
| `cta_per_100_playbacks` | `video-segment_02` -> 5.22; opening segment -> 1.19 |
| `validate_row` | a row with an ineligible scope fails check 5 |
