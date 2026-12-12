# 14 — Risks and Trade-offs

The register of what could go wrong, how likely it is, and what to do about it.

## 14.1 Correctness risks

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R1 | **Temporal leakage** — a settled report with `reported_on > as_of` is used | Medium | **Severe** — invalidates the row and every claim in it | One central `cutoff_filter`, applied before any aggregation; the evaluator asserts `reported_on <= as_of` on every cited report |
| R2 | **Cap violation** — an allocation exceeds `min(scope cap, ad limit cap)` | Medium | **Severe** | A single `cap_of()` used everywhere; invariant I3; 21 zero-cap rows must be respected |
| R3 | **Budget mismatch** — allocations plus unallocated does not equal the budget | Low–Medium | **Severe** — format failure | Exact reconciliation in `allocate`, re-asserted in the validator, and re-verified after the file is written |
| R4 | **Funding a pending or failing candidate** | Medium | High | The gate runs before ranking; `meets_limit is not True` and non-confirmed status both block funding |
| R5 | **Funding an ineligible scope** | Low–Medium | High | Eligibility is checked when candidates are built, so ineligible scopes never become candidates |
| R6 | **Funding a peer ad** | Low | High | `ad_source = 'campaign'` is an invariant on every allocation |
| R7 | **Hallucinated evidence ID** | Medium | High | The evidence list is built from the computed `report_ids` set, not from model output; any model-supplied ID is checked against the store |
| R8 | **Wrong operator direction** on the 10 `>=` floor requests | Medium | Medium–High | `meets_limit` reads the operator from the request row; unit-tested with the `>=` edge case |
| R9 | **Confusing funnel events with outcomes** | Low–Medium | High | Only `stage = 'outcome'` rows are counted, and only for the request's `success_event` |
| R10 | **Zero reported as blank** (or vice versa) | Medium | Medium | `rate()` distinguishes `pending` (null numerator), `unavailable` (zero denominator), and a measured `0` |

## 14.2 Design and allocation risks

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R11 | **The deterministic ranker disagrees with the worked samples** | **High** | Medium | The samples under-fill in places, so they are guidance rather than truth. Tune `rank_key` against the 37, but prefer a defensible rule over copying an arbitrary allocation. The evaluator flags large unallocated amounts as "possible under-allocation" rather than as errors |
| R12 | **Under-allocating when capacity exists** | Medium | Medium | A post-allocation sweep: if budget remains and an eligible, passing candidate has headroom, extend the fill. Guard against exceeding caps |
| R13 | **Over-allocating into a scope that should be left alone** | Low | High | The scope cap is authoritative; the fill never exceeds it |
| R14 | **Missing a market the request named** | Low–Medium | Medium | The spec carries `markets`; the validator cross-checks that every market mentioned in the question is either allocated or explicitly explained in the rationale |
| R15 | **A request asks for something the spec did not detect** | Medium | Medium | The fallback parser covers the same category families; the rationale states what was and was not addressed |

## 14.3 LLM risks

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R16 | **A malformed model response breaks a row** | Medium | High | JSON-schema validation, one retry, then a deterministic fallback. A model response can never produce an invalid row |
| R17 | **A hallucinated timestamp in a creative recommendation** | Medium | Medium | The `reference` must substring-match a real segment bound or an exact line of ad copy |
| R18 | **A hallucinated number in the rationale** | Medium | Medium | The numeral cross-check against the computed fact set; a mismatch triggers the template |
| R19 | **A model call fails or the API is unavailable** | Medium | Medium | Rule-based parser plus template rationale. The pipeline completes offline |
| R20 | **The model returns an off-schema `DecisionSpec`** | Medium | Medium | Schema validation, retry, fallback to the rule-based parser |
| R21 | **Prompt injection via the request text** | Low | Medium | The question text is data, not instructions. The prompt places it in a delimited data block and instructs the model to treat it as a description to parse. The validator independently checks every id the model returns |
| R22 | **Cost or latency blowup** | Low–Medium | Medium | Question deduplication (500 -> 329), plan-hash caching, vision gating, precomputed evidence, single-turn calls |

## 14.4 Deliverable and packaging risks

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R23 | **`output.csv` is edited by hand** | Low | **Severe** — disqualifying | The pipeline writes the file; the trace row count must match the CSV row count. `SUBMISSION.md` forbids hand-editing |
| R24 | **Row count or header mismatch** | Low | Severe | The writer assembles in memory, writes once, then re-reads and verifies |
| R25 | **Windows line endings in the output** | Medium | Medium | The writer opens with `newline="\n"` and the verification step asserts no `\r` |
| R26 | **Non-compact JSON or multi-line cells** | Low | Medium | `json.dumps(..., separators=(",", ":"))` and a verification pass |
| R27 | **`code.zip` contains a nested archive or the dataset** | Medium | Medium | Stage in a clean directory and exclude by pattern, per `SUBMISSION.md` |
| R28 | **`chat_transcript.zip` has the wrong root structure** | Medium | Medium | Build with `python -m zipfile -c` and verify the listing shows exactly `log.txt` and `agent-trace.zip` |
| R29 | **API keys or `.env` files leak into `code.zip`** | Low | **Severe** — security | The staging script excludes `.env*`, `*.key`, `*.pem`, `credentials*`; the archive is inspected before upload |
| R30 | **`log.txt` is incomplete or has placeholder text** | Medium | Medium | `AGENTS.md` requires a session-start entry plus a dated entry per turn with all four section labels. Write entries as work happens |
| R31 | **`usage_report.md` disagrees with the run** | Low | High | It is generated from the run's counters, never written by hand |
| R32 | **The documented run command does not work for the grader** | Medium | High | The offline fallback; the README documents both the API-keyed and keyless paths |
| R33 | **Generated artifacts get committed** | Medium | Low–Medium | `.gitignore` added in Phase 0 |

## 14.5 Scope risks

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R34 | **Scope creep into a multi-agent system** | Low | Medium | Explicitly rejected in [`06-architecture-comparison.md`](06-architecture-comparison.md). The module layout is fixed |
| R35 | **Building a web-research layer** | Low | Medium | Declared out of scope for the core workflow; optional and off by default |
| R36 | **Building an API service** | Low | Low | Not required. A thin facade may exist later without changing the pipeline |
| R37 | **Over-engineering the creative layer** | Medium | Low | Video work is driven by the segment table, not by model vision. Vision is only needed for image stills |
| R38 | **Chasing exact sample wording** | Medium | Low | The rubric grades decisions, citations, and evidence-following, not prose style |

## 14.6 Accepted trade-offs

| Trade-off | Choice | Rationale |
| --- | --- | --- |
| Deterministic prose vs. model prose | Model prose with a template fallback | Better specificity; the numeral cross-check bounds the risk |
| More allocations vs. conservative holds | Fund only passing, confirmed candidates | A wrongly funded row violates a hard constraint; an unallocated dollar is a documented outcome the samples also use |
| Spending the whole budget vs. leaving room | Leave room when no eligible candidate can take it | The samples do this, and `unallocated_budget_usd` exists to report it |
| Covering all candidates vs. only the winners in `decision_metrics_json` | Cover all eligible ad x scope pairs | Maximum auditability; matches the samples' intent |
| Cost per request vs. quality of the rationale | Accept ~700 model calls for the full run | The tokens are cheap here, and the rationale is a graded field |
| Parse once per question vs. per case | Parse once per distinct question | The 171 duplicated pairs share campaign, budget, cutoff, and objective |

## 14.7 Severity ranking

**Must not fail** (submission-invalidating):

1. R23 — no hand-editing of `output.csv`.
2. R24 — correct header and exactly 500 rows.
3. R25 / R26 — encoding and JSON shape.
4. R29 — no credentials in the archive.
5. R30 — a complete `log.txt`.
6. R32 — a run command the grader can actually execute.

**Must not fail** (score-destroying):

7. R1 — temporal leakage.
8. R2 — cap violations.
9. R3 — budget mismatch.
10. R4 — funding a failing or pending candidate.
11. R7 — hallucinated evidence.

**Should not fail** (quality):

12. R11 / R12 — allocation ranking quality.
13. R16 / R18 — LLM output hygiene.
14. R21 — prompt injection.
