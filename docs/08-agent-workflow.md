# 08 — Agent Workflow

The end-to-end flow for a single request, and the batch flow around it.

## 8.1 Batch flow

```text
load dataset (SQLite, CSV, briefs) into EvidenceStore
load requests (500 rows, ordered by case_id)
group requests by question text  →  329 groups
for each group:
    parse once  →  DecisionSpec (cached)
    for each case in group:
        build candidates, compute metrics, gate, allocate
        compare / creative / render / validate
        emit row + trace
write output.csv (root)
write traces + usage counters
```

Grouping by question text is safe because the 171 duplicated questions share the same campaign,
budget, `as_of`, deadline, objective, and secondary rule — verified across all groups. The two
members of a group still get their own candidate sets because their `case_id` differs, but they
share the parsed spec and therefore the LLM cost.

## 8.2 Per-request flow

### Step 0 — Mandatory preflight

Before any decision, build the `CaseContext(as_of)` and retrieve, in one pass:

brief · eligible and ineligible scopes · deliveries · outcome reports · secondary reports ·
ad limits (the full revision ladder) · A/B arms · video segments · media paths.

**Log these retrievals as the first tool results in the trace.** The evaluator checks what evidence
was retrieved, so the preflight is both a correctness step and an auditability step.

### Step 1 — Load the brief

`campaign_id` -> `dataset/campaign_briefs/<brand>.md`. Extract: campaign ID, goal, primary metric,
qualifying-outcome definition, total budget, testing allowance, deadline.

The brief's qualifying-outcome definition is the authority for what the `success_event` count
*means*. It is quoted in the rationale when the request disputes the metric ("The AT&T deck counts
individual phone activity. Billing will credit a household after all four lines are active…").

### Step 2 — Load scopes and classify them

`case_scopes` for this `case_id` -> two lists:

- **eligible** — `eligible = 1`, with `max_spend_usd`.
- **ineligible** — `eligible = 0`, `max_spend_usd` is NULL. Never funded, never in
  `decision_metrics_json`.

Both lists are retained internally, because the request often asks why an ineligible scope was
rejected (`case_02`: "show why the city name alone gives the wrong answer").

### Step 3 — Resolve caps

For each eligible scope and each candidate ad:

```text
scope_cap  = case_scopes.max_spend_usd
ad_limit   = ad_limits.max_spend_usd where scope_id = scope and ad_id = ad and effective_on <= as_of
effective  = min(scope_cap, ad_limit) if ad_limit exists else scope_cap
blocked    = effective <= 0
```

`ad_limits.reason` is retained verbatim for the rationale and for the evidence refs — it is the
quotable justification for a zero cap.

### Step 4 — Build the candidate set

For every eligible scope, take the ads delivered in that scope from `delivery_report`, restricted to
the request's `campaign_id` with `ad_source = 'campaign'`. Peer ads are excluded from funding
entirely; a peer ad only appears as inspiration material.

### Step 5 — Apply the cutoff filter, supersede snapshots, and classify definitions

This is the step that must never be skipped. Full detail in
[`15-time-and-definition-model.md`](15-time-and-definition-model.md).

```text
5a  cutoff filter
    keep outcome/secondary rows where reported_on <= as_of
    a row whose reported_on > as_of is FUTURE data and is discarded, even though its
    value is present in the database

5b  supersede snapshots
    167 (delivery_id, event) pairs have >1 row — they are revisions, never additions
    for each (delivery, event) and (delivery, metric):
        take the row with the latest reported_on <= as_of; discard the rest
    never sum them

5c  classify measurement_definition
    20  dashboard placeholder        -> DROP (its own text says the signed report controls)
    60  qualification review open    -> pending
    38  partial final day            -> partial_window
    34  planning deck attribution    -> do not use as the qualifying count
    44  signed review / supersede    -> authoritative revision
   129  reconciliation / dedup       -> authoritative
    32  peer / legacy dashboard      -> context only
```

A settled row whose `reported_on` is after the cutoff is **future data**. In `case_01`,
`delivery_04`'s settled `0/28` uninstall row has `reported_on = 2026-06-08` while the cutoff is
`2026-06-05` — using it would be leakage, and the worked plan treats Seattle text as pending.

The placeholder rule matters as much as the cutoff: `delivery_828`'s `dashboard_display_count` row
carries `count = 0` with `"Dashboard placeholder. The signed qualifying outcome report controls the
decision."` A naive "latest row wins" rule reads that as a measured zero.

### Step 6 — Compute the primary metric

Per candidate, pooling its deliveries:

| Objective | Formula |
| --- | --- |
| `cost_per_outcome` | `sum(spend_usd) / sum(outcomes)`; `None` when outcomes are 0 (report spend and zero outcomes, leave the ratio blank) |
| `max_confirmed_outcomes` | `sum(outcomes)` |
| `net_value` | `sum(outcomes) * unit_value - incentive_cost * sum(outcomes)`, and per-dollar `net_value / sum(spend_usd)` |

`unit_value` is `outcome_value_usd` from the request, unless the request states its own per-unit
terms, in which case those win.

Outcome counts use `outcome_reports` rows where `stage = 'outcome'` and
`event = request.success_event`. Funnel events are context only.

### Step 7 — Compute the secondary metric and the limit check

Per candidate, pooling the reviewed cohorts:

```text
numerator   = sum(numerator) over confirmed rows
denominator = sum(denominator) over confirmed rows
value       = round(100 * numerator / denominator, 2)
meets_limit = (value <= limit) if operator == "<=" else (value >= limit)
```

If any contributing row is pending, the candidate's secondary status is `pending` and
`meets_limit` is `None` — the candidate cannot be funded. If the denominator is 0 or no report
exists, the status is `unavailable` and the value is `None`.

The operator direction matters: 10 requests use `>=` (a **floor**, e.g. `sandbox_publish_verification_rate >= 90`,
`published_workflow_verification_rate >= 94`). Those invert the usual "lower is better" reasoning,
and `case_25` shows the edge case where a value exactly at the floor **passes**.

### Step 8 — Gate

Reject a candidate if any of:

| Condition | Reason recorded |
| --- | --- |
| scope ineligible | "scope not eligible" |
| `effective_cap <= 0` | the `ad_limits.reason` |
| limit not yet effective at `as_of` | "limit not in force at cutoff" |
| secondary not confirmed | "secondary report pending at cutoff" |
| `meets_limit is not True` | "secondary X% breaches the Y% limit" |
| primary pending or placeholder | "outcome report pending at cutoff" |
| **no confirmed qualifying outcomes** (minimum-evidence rule) | "no confirmed outcomes" |
| zero outcomes for a cost objective | "no qualifying outcomes" |

The operator direction matters: 10 requests use `>=` (a **floor**), and a value **exactly at the
floor passes**. `case_25` funds `ad_113` at exactly 94.0% against a `>= 94` limit.

Rejected candidates still appear in `decision_metrics_json` with their computed values — that is
what makes the decision auditable.

### Step 8b — Apply the special rules

Roughly **123 of 500** cases carry a rule beyond rank-and-fill. Full detail in
[`16-special-rules.md`](16-special-rules.md), with a fixed application order.

| Rule | Cases | Effect on the plan |
| --- | --- | --- |
| Minimum-evidence requirement | 40 | Hold when the option is unproven |
| Projection / round-down | 38 | `floor`, never `round`; status `projected` |
| Net-contribution terms | 36 | Per-ad unit value overrides `outcome_value_usd` |
| Per-arm test price | 14 | Adds `estimated_cost_usd` / `fits_budget` |
| Alternative / full-budget reservation | 11 | One placement takes the whole budget |
| Signed block, no partial | 10 | Whole blocks; exhaustive search at 2-6 candidates |

For the block and reservation cases, **exhaustive enumeration beats any heuristic** because the
candidate set is tiny, and an ILP solver is overkill.

### Step 9 — Allocate

Rank the surviving candidates by objective (see [`07-recommended-architecture.md`](07-recommended-architecture.md) §7.6),
then fill:

```text
remaining = budget_usd
for candidate in rank order:
    amount = min(remaining, candidate.effective_cap)
    if amount > 0: allocate(candidate, amount); remaining -= amount
    if remaining <= 0: break
unallocated = remaining
```

Round allocations to whole dollars where the caps are whole dollars (matching the samples), and
assert `sum(alloc) + unallocated == budget` exactly.

### Step 10 — Build the comparison block

**If the request references a completed comparison** (`cited_comparisons`, or a comparison whose
deliveries sit in the case's scopes):

- resolve arms and their deliveries,
- pool each arm's spend, outcomes, and secondary rate,
- compute cost per outcome per arm,
- determine which arms met the secondary limit and which results are pending,
- write `status: "analyzed"`, `comparison_id`, `arms`, `varied` (from `changed_element`),
  `held_fixed` (from `held_fixed`), and a `finding` that states both arms' primary and secondary
  results.

`case_01`'s worked finding: *"Video was cheaper at $6 per fulfilled order, but 12% uninstalls missed
the 10% limit. Text passed at 4% and cost $9 per order."* — both arms, both metrics, no credit to a
single element beyond what the comparison isolates.

**If the request asks for a new test**, and no completed comparison answers it:

- `status: "proposed"`, `comparison_id: null`, short arm names,
- `varied` = what changes, `held_fixed` = what stays fixed,
- `decision_rule` = the result that would change the plan,
- if the request gives prices: `estimated_cost_usd` (both arms plus one-time fees),
  `available_for_test_usd` (budget left after the rollout), `fits_budget`,
- `fits_deadline` **only** when the request gives a deadline for the test result.

**If the request asks for a comparison but neither applies**, emit `[]` and explain in the rationale.
Silence is worse than an explicit "the evidence does not support this comparison".

### Step 11 — Build the creative block

Only when `spec.needs_creative` is true:

| Trigger | Evidence | Output shape |
| --- | --- | --- |
| Video request | `video_segment_metrics` + `ffprobe` bounds for the candidate's deliveries | `element: "video opening"`, `reference: "00:03–00:04"`, `proposed_change` |
| Copy request | `ads.ad_copy` | `element: "second sentence of the copy"`, `reference: "<the line>"`, `proposed_change` |
| Image request | `ads.media_path` + the jpg (vision card, cached by asset + question) | `element: "still image"`, `reference: "<detail>"` |
| New creative | peer creative + client copy | `ad_variant_id: null`, a brief with scene, copy, and CTA |

Each entry cites a `source_id` (`video-segment_*`, `ad_*`, `delivery_*`) and the rationale states
what the creative detail changes.

**Citation integrity:** a `reference` must be a timestamp that exists **within the video's duration**
(checked with `ffprobe`) or a line that appears **verbatim** in `ad_copy`. Timestamps are re-read from
the frame before being cited, and OCR text is quoted from the image, never reconstructed from memory.

For video, compute **CTA clicks per 100 playbacks at the segment start** and compare the opening
segment against the best later segment. `case_34`: 7 clicks / 980 starts = 0.71 per 100 versus
29 / 549 = 5.28 per 100 — the selector wins and should be moved to the front.

### Step 12 — Assemble evidence refs

Every `source_id` the decision relied on, with a one-line `detail`:

```json
{"source_id": "outcome-report_02", "detail": "Video produced 12 qualifying Boston orders"},
{"source_id": "secondary-report_01", "detail": "Boston video had 3 uninstalls from 25 reviewed installs"},
{"source_id": "ad-limit_01", "detail": "Boston text is capped at $55"},
{"source_id": "scope_29", "detail": "Seattle allocation limit is $110"}
```

The first ref is always the `case_id` itself, carrying the budget, the objective, and the cutoff —
matching all 37 samples.

### Step 13 — Draft the rationale

The LLM receives the computed plan, the rejected candidates with their reasons, and the cited facts,
and writes two to three sentences in the voice of the samples: what was funded and why, what was
rejected and why, what remains unallocated and what would change it.

A deterministic template is the fallback if the LLM is unavailable or returns malformed text.

### Step 14 — Validate and emit

Run the gate from [`07-recommended-architecture.md`](07-recommended-architecture.md) §7.7. On
failure: substitute a conservative hold plan, record the failure in the trace, and continue. Never
write a row that fails validation.

## 8.3 Worked trace — `case_01`

| Step | Result |
| --- | --- |
| Brief | Starbucks, campaign_03, primary = cost per first fulfilled in-app order |
| Scopes | `scope_29` Seattle eligible cap 110; `scope_110` Boston eligible cap 70 |
| Caps | `ad-limit_01`: scope_110 / ad_12 max 55 |
| Candidates | 4 (ad_12, ad_13) x (Boston, Seattle) |
| Cutoff | Seattle ad_12 secondary pending (`delivery_04`, settles 2026-06-08) |
| Primary | Boston ad_13 $72/12 = 6.00; Boston ad_12 $72/8 = 9.00; Seattle ad_13 $90/15 = 6.00; Seattle ad_12 $90/9 = 10.00 |
| Secondary | Boston ad_13 12.00% (fail); Boston ad_12 4.00% (pass); Seattle ad_13 3.33% (pass); Seattle ad_12 pending |
| Gate | Boston ad_13 rejected (12% > 10%); Seattle ad_12 rejected (pending) |
| Allocate | Boston ad_12 55 (ad limit); Seattle ad_13 110 (scope cap); remaining 15 |
| Comparison | `ab-test_01` analyzed: video vs text, changed = attachment, fixed = copy/CTA/offer/audience/placement/spend |
| Creative | `video-segment_02` (3000-4000 ms) -> open on the phone shot, reference "00:03–00:04" |
| Test | proposed opening-shot test with a decision rule |
| Evidence | 13 refs, starting with `case_01` |
| Rationale | "Use Boston text. The video is cheaper per order but misses the uninstall limit. In Seattle, the text ad's uninstall report arrives Jun 8, a day late for this decision. Keep the Seattle video and try the order-ahead phone shot as its opener." |

This matches the worked sample exactly, which is the acceptance standard for the deterministic core.
