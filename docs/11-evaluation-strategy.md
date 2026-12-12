# 11 — Evaluation Strategy

How to know the agent is right before and after processing all 500 requests.

## 11.1 The golden set `[verified]`

`dataset/sample_output.csv` contains 37 complete worked plans, each matched to a request in
`dataset/sample_marketing_requests.csv`. **The two sets are disjoint** — zero case-ID overlap with
the scored 500. So the samples are a genuine development target, not a subset of the scored run.

What the samples define as "correct":

| Property | Verified across all 37 |
| --- | --- |
| `sum(allocations) + unallocated == budget` | Exact, 37/37 |
| Allocation amounts | Every one `<= min(scope cap, ad limit cap)` |
| Allocation scope | Every `ad_variant_id` exists; every `scope_id` exists; no ineligible scope |
| `decision_metrics_json` | 270 rows total; 8-10 for typical cases; covers **all eligible** ad x scope pairs |
| Ineligible scopes in metrics | **Zero rows** |
| `comparisons_json` | Non-empty in only 6 of 37 rows |
| `creative_recommendations_json` | Non-empty in only 6 of 37 rows |
| `evidence_refs_json` | 8-26 refs; the `case_id` is always the first ref |
| `unallocated` values | Range 0 to 200; 2 rows are fully unallocated |
| Encoding | UTF-8, curly quotes and en-dashes used freely |

## 11.2 Check families

### Family A — Structural (every row)

| Check | Rule | Failure severity |
| --- | --- | --- |
| A1 | Exact 8-column header, in order | Fatal |
| A2 | Exactly 500 data rows | Fatal |
| A3 | Every scored `case_id` present exactly once; no extras | Fatal |
| A4 | Each `_json` cell parses as a JSON array of objects | Fatal |
| A5 | UTF-8, LF line endings, no BOM | Fatal |
| A6 | Compact JSON — no newlines inside a cell | Fatal |
| A7 | `null` for pending, `0` for measured zero, never `""` or `NaN` | Major |
| A8 | Numbers rounded to at most 2 dp | Minor |

### Family B — Evidence retrieval (every row)

| Check | Rule |
| --- | --- |
| B1 | Every `source_id` in `evidence_refs_json` resolves to a real record |
| B2 | Every cited report row has `reported_on <= as_of` |
| B3 | Every allocated ad belongs to the request's `campaign_id` |
| B4 | Every allocated scope belongs to the case and has `eligible = 1` |
| B5 | Every `decision_metrics_json` row references an eligible scope of this case |
| B6 | `source_id` kinds are plausible for the claim (`outcome-report_*` for counts, `secondary-report_*` for rates, `ad-limit_*` for caps, `scope_*` for caps, `video-segment_*` for timestamps) |
| B7 | The first evidence ref is the `case_id` (sample convention) |

### Family C — Reasoning (every row)

| Check | Rule |
| --- | --- |
| C1 | Recomputed primary value equals the reported value |
| C2 | Recomputed secondary value equals the reported value |
| C3 | `meets_limit` matches the request's operator and limit against the computed value |
| C4 | `status` is `confirmed` / `pending` / `unavailable` / `partial_window` and is consistent with the underlying records |
| C5 | Stress-test and normalization figures reproduce from the source counts |
| C6 | An analyzed comparison reports both arms with both metrics, and its `varied` / `held_fixed` are consistent with `changed_element` / `held_fixed` |
| C7 | A proposed comparison has `comparison_id: null` and a `decision_rule` |
| C8 | A creative recommendation's `reference` matches a real timestamp or an exact line of ad copy |
| C9 | Peer records are never presented as the client's own performance |

### Family D — Decision (every row)

| Check | Rule |
| --- | --- |
| D1 | `sum(allocations) + unallocated == budget_usd` within 0.01 |
| D2 | Every `allocation_usd > 0` and `<= effective_cap` |
| D3 | No funded candidate has `meets_limit is not True` |
| D4 | No funded candidate has a pending secondary or pending primary |
| D5 | Funded candidates are consistent with the objective (a cost objective funds low cost-per-outcome candidates) |
| D6 | `estimated_cost_usd`, `available_for_test_usd`, and `fits_budget` agree with the request's prices and the unallocated budget |
| D7 | `fits_deadline` is present only when the request gives a deadline for the test result |
| D8 | The rationale mentions the budget, the chosen ad, and the secondary constraint |

### Family E — Run-level

| Check | Rule |
| --- | --- |
| E1 | Two runs with a warm cache are byte-identical |
| E2 | The CSV was produced by the pipeline, not edited — evidenced by the trace's row count matching |
| E3 | Every case has a trace entry, including validation failures |
| E4 | Token counters sum to the `usage_report.md` figures |

## 11.3 Development sequence

**Stage 1 — Structural, no model.** Build the deterministic core, run it on the 37 samples, and fix
every Family A, B, and D check. This stage needs no API key.

**Stage 2 — Metric agreement.** For each of the 37 samples, recompute every value in
`decision_metrics_json` and compare to the sample:

| Agreement | Meaning |
| --- | --- |
| Exact | Value, unit, and status all match |
| Close | Value matches to 2 dp |
| Divergent | A genuine disagreement — investigate before proceeding |

**Stage 3 — Allocation agreement.** Compare chosen `(ad_id, scope_id)` and allocation amounts to
the samples.

| Agreement | Meaning |
| --- | --- |
| Exact | Same ad, same scope, same amount |
| Same set, different split | The ranking tie-break differs — tune `rank_key` |
| Different ad | The gating rule differs — inspect the rejection reason |

**Stage 4 — Narrative agreement.** Compare rationale tone and the presence/absence of
`comparisons_json` and `creative_recommendations_json`. Exact wording match is not required; the
*decisions* and the *citations* are.

**Stage 5 — Full 500 run.** Apply every check to all rows, produce the evaluator report, then package.

## 11.4 Acceptance gate before the 500 run

| Gate | Threshold |
| --- | --- |
| Family A checks | 500/500 rows pass |
| Family B checks | 500/500 rows pass |
| Family D checks | 500/500 rows pass |
| Metric agreement on the 37 samples | >= 90% exact-or-close |
| Allocation agreement on the 37 samples | >= 80% exact, 100% same ad set |
| Comparisons / creative presence | Matches the samples' pattern (present exactly when the request asks) |
| Determinism | Two warm-cache runs byte-identical |

If the allocation agreement is below threshold, the fix is in the deterministic ranker, not in the
prompt — that is the point of the architecture.

## 11.5 Known sample behaviours that are not rules

Two observations from the 37 samples that must **not** be copied blindly:

1. **Some samples under-fill.** `case_03` leaves $112 of $185 unallocated and `case_13` leaves all
   $200. `case_13` is correct (every candidate is blocked), but the general lesson is that the
   samples are not always maximizing spend. The evaluator should therefore **flag** large
   unallocated amounts as "possible under-allocation" rather than treat them as correct by
   definition.

2. **`decision_metrics_json` coverage varies.** The samples include 8-10 rows for typical cases and
   1-2 for narrow ones, but they do not follow a single formula — `case_01` has 4 rows (one per
   eligible ad x scope) while `case_02` has 10. The implementation should cover all eligible ad x
   scope pairs, which is the maximum-coverage, safest choice.

## 11.6 The evaluator deliverables

### `code/evaluation/main.py`

```python
def run(dataset_dir: Path, requests_csv: Path, output_csv: Path, traces: Path) -> EvaluationReport
```

Runs all five check families over every row, using the same `metrics.py` / `caps.py` functions the
agent used — so the evaluator independently recomputes rather than trusting the agent's own numbers.

### `code/evaluation/evaluation.md`

One verdict per scored `case_id`, 500 entries, in `case_id` order. Format:

```markdown
### case_001 — PASS

- **Decision:** ad_12 / scope_110 at $55; ad_13 / scope_29 at $110. Unallocated $15 of $180.
- **Evidence:** 13 refs, all resolving; all `reported_on <= 2026-06-05`.
- **Reasoning:** cost per outcome recomputed as $6.00 / $9.00; secondary 12.00% vs limit 10.00% -> rejected, 4.00% -> funded.
- **Validation:** 12/12 checks pass.
- **Notes:** pending Seattle text report (settles 2026-06-08) correctly excluded.
```

A failing case names the failed check. This file is a scored deliverable and must show real
per-case work, not a template.

### `code/evaluation/usage_report.md`

Generated from the run's counters, per `problem_statement.md`:

- providers and model names used,
- number of model calls,
- input and output token counts,
- total tokens and average tokens per request,
- estimated total cost and estimated cost per request,
- per-model breakdowns and overall totals if more than one model is used,
- and a note that the models used list at $0.

## 11.7 Self-evaluation of the agent's own trace

The problem statement asks the evaluator to review each case "from evidence retrieval to the
recommendation." The trace makes that possible: for every case the evaluator can assert the
candidate set was complete, the cutoff was respected, the gate rejected for the stated reason, and
the cited evidence covers the claim. The `evaluation.md` narrative is written from that trace, so
the report cannot drift from what the agent actually did.
