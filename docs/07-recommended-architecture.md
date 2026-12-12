# 07 — Recommended Architecture

**Decision: a ledger-first pipeline with a deterministic decision core and an LLM around it.**
One request in, one validated record out.

The full comparison and the reasoning behind rejecting the alternatives is in
[`06-architecture-comparison.md`](06-architecture-comparison.md). This doc specifies the chosen design.

## 7.1 The guiding principle

> **Code decides. The model interprets, and code verifies. No number reaches the output unless code
> computed it.**

Three properties make this non-negotiable:

1. The baseline in [`17-baseline-and-sensitivity.md`](17-baseline-and-sensitivity.md) reproduces
   **37/37** gold allocations with pure rules, so the allocation genuinely is deterministic.
2. Date mistakes flip **121 of 500** allocations, so the cutoff must live in code, not in a prompt.
3. The rubric grades budget reconciliation, caps, and evidence grounding — all mechanical.

### The number-slot mechanism

The LLM writes narrative with **typed placeholders** instead of figures:

```text
"Funded {cost:ad_12@scope_110} per fulfilled first order, which clears the {limit:seven_day_uninstall_rate} limit."
```

A code pass substitutes the computed values. A placeholder that does not resolve to a computed fact
invalidates the narrative and triggers the deterministic template. This makes numeric hallucination
**structurally impossible** rather than merely discouraged.

## 7.2 Module layout

```text
code/
├── main.py                      entry point: python code/main.py
├── requirements.txt             dependency manifest (stdlib + Decimal; no vector DB)
├── README.md                    setup + one-command reproduction + architecture notes
├── lib/
│   ├── __init__.py
│   ├── config.py                paths, model ids, constants, rounding rules
│   ├── evidence.py              CaseContext(as_of) — the ONLY way to read the databases
│   ├── semantics.py             measurement_definition classification + status per fact
│   ├── policy.py                the decision core: gates, special rules, objective policies
│   ├── calc.py                  the calculator library (derived numbers, projections, test cost)
│   ├── abtests.py               arm pooling, analyzed comparisons
│   ├── testplan.py              proposed test design, fits_budget / fits_deadline
│   ├── creative.py              ad copy, video segments, ffprobe bounds, cached vision cards
│   ├── spec.py                  AskSpec dataclass + parse_question LLM call
│   ├── agent.py                 the LLM loop: optional evidence, narrative with number slots
│   ├── llm.py                   model client, content-hash cache, token accounting
│   ├── render.py                slot substitution, row assembly, CSV writer
│   ├── verify.py                validator gate + repair rounds + deterministic fallback
│   ├── usage.py                 run counters -> usage_report.md
│   └── trace.py                 per-case trace records for the evaluator
└── evaluation/
    ├── main.py                  independent oracle over output.csv + traces
    ├── evaluation.md            one verdict per scored case_id
    └── usage_report.md          providers, calls, tokens, costs
```

**`evidence.py` ownership rule:** no other module opens SQLite. `CaseContext(as_of)` is the single
date-aware access path, so a cutoff leak would require deliberately bypassing the architecture. See
[`15-time-and-definition-model.md`](15-time-and-definition-model.md) §15.8.

**No vector DB, no RAG.** Each case has 2-6 deliveries. Retrieval is a deterministic evidence pack;
letting a model choose tables adds misses and adds noise.

## 7.3 Data flow

```text
dataset/ ──► dataset.py ──► EvidenceStore (in-memory indexes)
                               │
  marketing_requests.csv ─────┼──► per case:
                               │      spec.py     ──► DecisionSpec
                               │      evidence.py ──► CandidateSet (cutoff-clean)
                               │      metrics.py  ──► MetricSet (primary/secondary per candidate)
                               │      caps.py     ──► CapacitySet + eligibility
                               │      allocate.py ──► AllocationPlan
                               │      compare.py  ──► ComparisonBlock
                               │      creative.py ──► CreativeBlock
                               │      render.py   ──► PlanRow
                               │      validate.py ──► pass / hold-fallback
                               └──────────────────────► output.csv row + trace
```

## 7.4 The `DecisionSpec`

One parsed object per distinct question (329 of them, cached). It tells the deterministic core what
the request is asking for, without the core needing to read English.

```python
@dataclass
class DecisionSpec:
    question_id: str                # hash of the question text
    markets: list[str]              # regions the request names
    audience_refs: list[str]        # scope audiences it references
    cited_ads: list[str]            # ad_xx ids named in the text
    cited_deliveries: list[str]     # delivery_xx ids named in the text
    cited_comparisons: list[str]    # ab-test_xx ids named in the text
    asks: list[str]                 # e.g. ["allocate", "compare_completed", "propose_test",
                                    #      "creative_edit", "stress_test", "normalize_per_100",
                                    #      "new_creative", "peer_benchmark", "sensitivity"]
    peer_delivery: str | None       # delivery id of a peer ad, when the request cites one
    test_prices: dict | None        # per-arm price and one-time fees, when given
    test_deadline: str | None       # deadline for the test result, when given
    needs_creative: bool
    needs_comparison: bool
    notes: str                      # short paraphrase used to seed the rationale
```

The `asks` list is the switchboard for the presentation layer. The deterministic core always
computes the same candidate set and the same metrics; `asks` controls what extra blocks appear in
the output.

## 7.5 The `CandidateSet`

Built once per case, cutoff-clean:

```python
@dataclass
class Candidate:
    ad_id: str
    scope_id: str
    scope_cap: float | None        # case_scopes.max_spend_usd
    ad_limit: float | None         # ad_limits.max_spend_usd
    limit_id: str | None
    limit_reason: str | None
    effective_cap: float           # min(scope_cap, ad_limit), 0 if blocked
    deliveries: list[Delivery]
    spend_usd: float              # summed, only rows within cutoff
    outcomes: int | None          # success_event count, None if pending
    outcome_status: str           # confirmed | pending | unavailable | partial_window
    secondary_value: float | None
    secondary_numerator: int | None
    secondary_denominator: int | None
    secondary_status: str
    secondary_window_days: int | None
    meets_limit: bool | None
    cost_per_outcome: float | None
    net_value: float | None
    net_value_per_dollar: float | None
    report_ids: list[str]         # every source_id this candidate consumed
```

Only **eligible** scopes produce candidates. That matches the 37 samples, where
`decision_metrics_json` never contains an ineligible scope.

## 7.6 Deterministic ordering rules

`allocate.py` sorts candidates by the request's objective:

| Objective | Rank | Tie-breakers |
| --- | --- | --- |
| `cost_per_outcome` | ascending cost per outcome | descending outcomes, then larger effective cap, then ad_id |
| `max_confirmed_outcomes` | descending confirmed outcomes | descending outcomes per dollar, then ad_id |
| `net_value` | descending net value per dollar of observed spend | descending absolute net value, then ad_id |

Candidates are skipped when:

- `scope.eligible != 1`,
- `effective_cap <= 0`,
- `secondary_status != "confirmed"`,
- `meets_limit is not True`,
- `outcomes is None` (pending primary) — unless the request explicitly asks to consider a pending
  option, in which case it is reported but not funded.

Fill: for each candidate in rank order, allocate `min(remaining_budget, effective_cap)`. Stop when
the budget is exhausted or no candidate can take more. Then
`unallocated_budget_usd = budget_usd - sum(allocations)`.

`net_value` uses `outcome_value_usd` from the request. `incentive_cost_usd` (10 rows) is subtracted
from the unit value when present. Where the request supplies its own per-unit terms (e.g. `case_36`:
*"$22 per qualifying unit for ad_09 and $25 for ad_11"*), those terms override the request column —
the `spec` captures that instruction and the parser records it.

## 7.7 Validator gate

Every row passes all of these before it is written. A failure produces a conservative hold plan
(`allocations_json = []`, full budget unallocated) plus a trace entry, never a malformed row.

| Check | Rule |
| --- | --- |
| Schema | Exactly 8 columns; each `_json` cell parses as a JSON array of objects |
| Case coverage | One row per scored `case_id`, no extras, no duplicates |
| Budget | `sum(alloc) + unallocated == budget_usd` within one cent |
| Cap | Every `allocation_usd <= effective_cap` for that `(ad_id, scope_id)` |
| Eligibility | Every allocated `scope_id` has `eligible = 1` and belongs to the case |
| Campaign | Every allocated `ad_id` belongs to the request's `campaign_id` and has `ad_source = 'campaign'` |
| Secondary | No funded candidate has `meets_limit is not True` or a non-confirmed secondary status |
| Citations | Every `source_id` in `evidence_refs_json` resolves to a real record |
| Cutoff | Every cited report row has `reported_on <= as_of` |
| Types | `null` for pending, `0` for measured zero, numbers rounded to 2 dp |

## 7.8 LLM integration

| Call | Input | Output | Cached by |
| --- | --- | --- | --- |
| `parse_question` | question text + request row + brief digest | `DecisionSpec` (JSON) | question text hash |
| `write_rationale` | computed plan + metrics + cited facts | 2-3 sentence string | (question, plan hash) |
| `interpret_creative` | ad copy, CTA, media path, video segment table, cited peer creative | `element`, `proposed_change`, `reference`, `reason` | ad_id (+ segment set) |

All three write through a JSON-schema-checked wrapper; a malformed or off-schema response is retried
once, then falls back to a deterministic template so the batch never stalls.

The LLM is never asked for a number. The rationale prompt includes the computed figures as literal
text, so the model quotes them rather than deriving them.

## 7.9 Trace records

For the evaluator and for `code.zip`, each case emits a trace:

```json
{
  "case_id": "case_01",
  "spec": { "...": "parsed decision spec" },
  "candidates_considered": 4,
  "candidates_rejected": [ {"ad_id": "ad_13", "scope_id": "scope_110", "reason": "secondary 12% > 10% limit"} ],
  "allocation": [ {"ad_id": "ad_12", "scope_id": "scope_110", "allocation_usd": 55} ],
  "unallocated_budget_usd": 15,
  "source_ids_used": ["outcome-report_02", "secondary-report_01", "..."],
  "llm_calls": [ {"step": "parse_question", "model": "...", "input_tokens": 812, "output_tokens": 143, "cached": false} ],
  "validation": { "status": "pass", "checks": 10, "failures": [] }
}
```

This makes `evaluation/evaluation.md` writeable from real data rather than from assertion.

## 7.10 Determinism and reproducibility

- All ranking uses explicit tie-breakers ending in `ad_id`, so ordering is total and stable.
- No randomness anywhere.
- LLM calls are cached by content hash; a rerun with a warm cache is byte-identical.
- A cold rerun may differ in prose, so the CSV writer records a `run_id` and the trace stores the
  prompt and response for every LLM call, making any difference auditable. The README will document
  this: **numbers are deterministic; prose may vary between runs unless the cache is reused.**

## 7.11 Cost control

| Lever | Effect |
| --- | --- |
| Parse caching by question hash | 500 requests -> 329 parse calls |
| Rationale caching by plan hash | identical plans cost nothing |
| Vision only on flagged rows | ~40-60 calls, not 500 |
| Precomputed in-memory evidence | no DB round-trips inside prompts |
| Short, structured prompts | low input tokens per call |

Expected shape of `usage_report.md`: a few hundred text calls plus a few dozen vision calls, with
list cost $0 for the free models used. The report will state the per-model call counts, token
counts, and the $0 list price so the numbers are interpretable.
