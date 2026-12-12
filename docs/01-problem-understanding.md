# 01 — Problem Understanding

## The one-line reframe

This is **a batch decision engine**, not a chatbot and not an open-ended strategy exercise. `[verified]`

Read 500 pre-written marketing requests. For each one, gather the right evidence, compute the right
numbers, respect the client's hard constraints, and emit one structured allocation record.

## What the challenge expects

### Input `[verified]`

`dataset/marketing_requests.csv` — 500 rows, one per `case_id`. Columns:

| Column | Meaning |
| --- | --- |
| `case_id` | Scored request ID |
| `campaign_id` | Links to the shared brief |
| `question` | The free-text ask (this is the hard part) |
| `as_of` | **Evidence cutoff.** Nothing reported after this date may be used |
| `decision_deadline` | When the client must decide |
| `budget_usd` | Money available for this decision |
| `objective` | `cost_per_outcome` (418), `net_value` (52), `max_confirmed_outcomes` (30) |
| `success_event` | The qualifying outcome event name to count |
| `outcome_value_usd` | Per-unit value (36 rows) |
| `incentive_cost_usd` | Per-unit incentive (10 rows) |
| `secondary_metric` | The metric with a limit to protect |
| `secondary_operator` | `<=` (490) or `>=` (10) |
| `secondary_limit_pct` | The limit value |

### Output `[verified]`

`output.csv` at the **repository root** — exactly 500 data rows plus this header:

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Format law from `README.md` and `SUBMISSION.md`:

- UTF-8, LF line endings.
- Each `_json` cell is a JSON **array of objects**, compact and on one line.
- `[]` for an empty array, `null` for pending/undefined, `0` for a measured zero.
- **Never hand-edit the file.** If a check fails, fix the code or the CSV writer and rerun.

### Deliverables

| Artifact | Contents |
| --- | --- |
| `output.csv` | The 500 generated plans |
| `code.zip` | Runnable agent + evaluator + deps + README + scored traces + `evaluation/evaluation.md` + `evaluation/usage_report.md` |
| `chat_transcript.zip` | `log.txt` + `agent-trace.zip` at the archive root |

## How the solution is scored `[verified]`

From `README.md` and `problem_statement.md`:

> Scoring considers whether each plan uses eligible ads and placements, reconciles to the request
> budget, and supports the client's objective and secondary limit. It also considers whether the
> metrics, creative recommendations, comparison findings or test proposals, citations, and
> rationale follow from the evidence available by `as_of`.

That decomposes into five checks:

1. **Eligibility** — funded ads and placements are the eligible ones.
2. **Budget reconciliation** — allocations plus unallocated equals the request budget.
3. **Objective + secondary limit** — the plan optimizes the stated metric and respects the limit.
4. **Evidence grounding** — every number and claim traces to a source record available by `as_of`.
5. **Conditional completeness** — creative recommendations and A/B comparisons appear when the
   request calls for them, and stay empty when it does not.

## What makes an answer correct `[verified from the 37 worked samples]`

**Rule 1 — allocations respect caps.**
The binding limit for a placement is `min(case_scopes.max_spend_usd, ad_limits.max_spend_usd)`
when an ad limit exists. Ineligible scopes have `max_spend_usd = NULL` and can never be funded.
`ad_limits.max_spend_usd = 0` is a hard stop.

**Rule 2 — the budget reconciles exactly.**
`sum(allocation_usd) + unallocated_budget_usd == budget_usd`, to the cent. Verified on 37/37
worked samples.

**Rule 3 — a limit breach or a pending metric disqualifies a candidate.**
Cheaper is not better if the secondary metric fails. And a candidate whose secondary report has
not settled by `as_of` cannot be used for today's decision.

**Rule 4 — the cited evidence must exist and be visible at the cutoff.**
Sample `source_id` values include `outcome-report_*`, `secondary-report_*`, `ad-limit_*`,
`scope_*`, `video-segment_*`, `ab-test_*`, `delivery_*`, `ad_*`, and the `case_id` itself.

**Rule 5 — `decision_metrics_json` enumerates the candidate set, not just the winners.**
In the samples, every candidate ad × scope in the eligible scopes appears with its primary value,
secondary value, status, and limit check — including the ones that were rejected.

## What the request text actually asks for `[verified]`

The `question` field is the specification. It names the markets, the variants, the constraint to
apply, and often a derived quantity the client wants computed. Examples:

- `case_01` — "Divide the $180 using the completed Boston comparison … then propose a single
  opening-shot test with a timestamp."
- `case_08` — "stress-test its reviewed return rate by counting one additional return in the same
  cohort."
- `case_05` — "Turn the confirmed gift claims … into claims per $100 of observed ad spend."
- `case_17` — "identify which message can travel and which placement has a hard stop."

Each request typically carries **two or three sub-questions**: the booking decision, one analytical
sub-question, and sometimes a creative or test request. A correct plan answers all of them.

## The five traps a generic solution falls into `[verified]`

| Trap | Evidence |
| --- | --- |
| **Temporal leakage** | A pending row (`numerator = NULL`, future `settles_on`) is followed by a settled row whose `reported_on` is *after* the cutoff — e.g. `delivery_04` settles `2026-06-08`, settled value `reported_on = 2026-06-08`. Using it violates the cutoff. |
| **Eligibility by creative** | Ads naming another market's store carry `max_spend_usd = 0` (Amul parlour ads, `case_17`; overseas scope, `case_29`). |
| **Peer benchmark trap** | ~19 requests cite a peer delivery. Peer metrics are named differently (`verified_in_store_footwear_sale`, `return_rate`) so they **cannot set a fair benchmark** — the correct answer says so. |
| **Volume versus efficiency** | `case_22`: the install leader is rejected for the purchase goal. `case_23`: the volume leader had 19.35% cancellations and loses. |
| **Confusing funnel with outcome** | `outcome_reports.stage` separates funnel events (installs, starts) from outcome events (qualified orders). Only outcomes count. |

## Summary

The challenge rewards a system that is **precise about the cutoff, strict about eligibility, exact
about the budget, and explicit about what the evidence does not support.** That is a software
engineering problem with an LLM finishing pass, not a prompting problem.
