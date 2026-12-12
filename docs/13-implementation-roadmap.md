# 13 — Implementation Roadmap

Phased build with dependencies, exit criteria, and effort estimates. **Nothing has been implemented
yet.**

## 13.0 Time budget

Submission closes **6:00 PM IST** (interview cutoff 7:00 PM). Hours below are relative to now, so the
schedule must be re-anchored to the actual clock before starting. A compact hour-by-hour plan is in
[`18-build-brief.md`](18-build-brief.md).

## 13.1 Phase map

```text
Phase 0  Scaffold and guardrails
   │
Phase 1  Deterministic core          ◄── carries most of the score
   │
Phase 2  Parse layer (LLM)
   │
Phase 3  Reasoning render (LLM)
   │
Phase 4  Multimodal, targeted
   │
Phase 5  Evaluator and reports
   │
Phase 6  Full run and packaging
```

Phases 1 and 2 are the critical path. Phases 4-6 are completeness; a strong submission is possible
without Phase 4 if the video/image recommendations are degraded gracefully.

## 13.2 Phase 0 — Scaffold and guardrails

**Work**

| Item | Detail |
| --- | --- |
| `docs/` | This documentation set (done) |
| `.gitignore` | Ignore `output.csv`, `code.zip`, `chat_transcript.zip`, `agent-trace/`, `agent-trace.zip`, `log.txt`, `__pycache__/`, `*.pyc`, `.venv/`, `submission-stage/` |
| `log.txt` | Create with the session-start entry per `AGENTS.md`, using the current timestamp, tool, and model |
| `code/lib/` | Create the package skeleton and `config.py` with paths, model IDs, and rounding constants |
| `code/requirements.txt` | Start empty (stdlib only); add entries only if a dependency is introduced |
| `code/README.md` | Stub with the sections the final README needs: setup, run command, architecture, determinism notes |

**Exit criteria:** the package imports cleanly, `python code/main.py` runs and exits 0 with an empty
output, and `.gitignore` covers every generated artifact.

**Effort:** ~1 hour.

**Note:** `AGENTS.md` requires a `log.txt` session-start entry when a coding session starts, and a
dated entry per user turn with the four section labels. Write entries as the work proceeds, not at
the end.

## 13.3 Phase 1 — Deterministic core

**Build the baseline first.** Everything else depends on it, and it is the only place where the gold
standard can be checked exactly. See [`17-baseline-and-sensitivity.md`](17-baseline-and-sensitivity.md).

**Work**

| Module | Contents |
| --- | --- |
| `evidence.py` | `CaseContext(as_of)` — the only SQLite access path; cutoff filtering; candidate assembly |
| `semantics.py` | `measurement_definition` classification; status per fact; supersede snapshots |
| `policy.py` | Gates, the special-rule policies, objective policies, budget reconciliation |
| `calc.py` | `cost_per_outcome`, `net_value`, `rate`, `meets`, `cap_of`, `stress`, `per_hundred`, `cta_per_100`, `max_tolerable`, `cushion_points`, `shortfall`, `project_floor` |
| `verify.py` | The validator gate and the invariant checks |
| `render.py` (partial) | Assemble rows with a deterministic rationale and evidence refs |

**Testing**

1. Unit tests for every metric function against hand-computed sample values:
   `delivery_01` cost 72/12 = 6.00; `secondary-report_01` 3/25 = 12.00; `meets(94, ">=", 94)` -> `True`;
   `cap_of(70, 55)` -> 55; `allocate(180, ...)` -> 55 + 110, unallocated 15.
2. **Leak tests:** `delivery_04` (`secondary-report_05` must be excluded at `as_of = 2026-06-05`);
   `delivery_1061` (supersede to the latest visible signed revision); `delivery_828` (placeholder `0`
   must not become a measured zero); the `scope_1006 / ad_117` limit ladder.
3. Run the baseline on the 37 sample requests and assert **37/37 exact** agreement of
   `allocations_json` and `unallocated_budget_usd`.
4. Run it on the 500 scored cases and inspect the allocation-coverage distribution (expect roughly
   379 / 120 / 1 with ~8.9% average leftover, of which 115 cases are cap-bound by construction).

**Exit criteria:** 37/37 exact allocation agreement; all leak tests pass; the deterministic pass over
500 produces only valid rows.

**Effort:** ~3-4 hours. Protect this phase — it is where the score is.

**Risk (corrected):** the ranking is **not** the risk. The baseline matches all 37 samples, so a
mismatch means a bug in date handling or cap resolution, not a ranking judgement call.

## 13.4 Phase 2 — AskSpec and the special rules

**Work**

| Item | Detail |
| --- | --- |
| `spec.py` | `AskSpec` dataclass; `parse_question` LLM call; schema validation; rule-based fallback |
| `llm.py` | Model client; content-hash cache; `UsageCounter`; retry with backoff; offline fallback |
| Grouping | Group the 500 requests by exact question text; parse once per group (329 calls) |
| `calc.py` (extend) | The bespoke derived numbers: `max_tolerable`, `cushion_points`, `stress`, `shortfall`, `per_hundred` |
| `policy.py` (extend) | Minimum-evidence, projection, net-contribution terms, blocks, reservations, peer refusal |
| `abtests.py` | Arm pooling; analyzed comparisons |
| `testplan.py` | Proposed tests with `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline` |

**Testing**

1. Parse all 329 distinct questions; dump each `AskSpec` and read them.
2. Check the cited IDs all exist in the case's records — the validator rejects any that do not.
3. Confirm the group-level parse is consistent for both members of each duplicated pair.
4. Measure parse quality per pattern: minimum-evidence, block, net value, peer, video, A/B pending,
   projection.
5. Confirm `case_636` yields `fits_budget: true` and `case_637` `fits_budget: false` ($60 vs $30
   available against a $50 test).

**Exit criteria:** every parsed spec has valid ids; the `asks` list matches the pattern table; the
special-rule policies reproduce the sample figures for `case_08`, `case_25`, `case_28`, `case_36`,
`case_13`, and `case_12`.

**Effort:** ~3-4 hours.

**Risks:** the model may miss a sub-question phrased unusually. Mitigation: the fallback parser
covers the same rule families, so a failed parse degrades to rule-based behaviour rather than silence.

## 13.5 Phase 3 — Reasoning render

**Work**

| Item | Detail |
| --- | --- |
| `compare.py` | Analyzed comparisons (both arms, both metrics, pooled spend and outcomes); proposed tests with `decision_rule`, `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline` |
| `render.py` (complete) | `write_rationale` LLM call with a deterministic fallback; the numeral cross-check |
| Presentation wiring | Include `comparisons_json` only when the request asks for a comparison; include `creative_recommendations_json` only when a creative detail is cited |
| Evidence assembly | Build the evidence list from the computed `report_ids`, with `detail` strings |

**Testing**

1. Run on all 37 samples; compare the presence and absence of `comparisons_json` and
   `creative_recommendations_json` against the samples.
2. Confirm `case_636` yields `fits_budget: true` and `case_637` yields `fits_budget: false` with
   `available_for_test_usd` 60 and 30.
3. Confirm the numeral cross-check rejects a rationale containing an unsourced figure.

**Exit criteria:** sample narrative agreement on decisions and citations; no malformed output.

**Effort:** ~4-5 hours.

## 13.6 Phase 4 — Multimodal, targeted

**Work**

| Item | Detail |
| --- | --- |
| `creative.py` | Video segment analysis; CTA-per-100 comparison; timestamp formatting; `interpret_creative` LLM call; copy-level recommendations; image inspection via the vision model |
| Gating | Call the vision model only when `spec.needs_creative` and a media file exists |
| Validation | `reference` must substring-match a real segment bound or an exact line of ad copy |

**Testing**

1. `case_34`: the recommendation must cite `00:04–00:07.8` and the 5.28-vs-0.71-per-100 comparison.
2. `case_01`: the creative entry must cite `video-segment_02` at `00:03–00:04`.
3. `case_636`: the copy recommendation must quote the exact second sentence of `ad_139`.
4. Confirm the count of vision calls stays in the 40-60 range, not 500.

**Exit criteria:** every creative row cites a resolvable source and a verifiable reference.

**Effort:** ~3-4 hours.

**Risks:** vision output quality varies. Mitigation: the video path does not actually require vision —
the segment table is the ground truth. Vision is only needed for image stills, where the fallback is
a copy-level recommendation.

## 13.7 Phase 5 — Evaluator and reports

**Work**

| Item | Detail |
| --- | --- |
| `code/evaluation/main.py` | Run Families A-E over `output.csv` using the same `metrics.py` / `caps.py` functions |
| `code/evaluation/evaluation.md` | One verdict per scored `case_id`, written from the trace |
| `code/evaluation/usage_report.md` | Providers, models, calls, tokens, totals, per-request averages, estimated costs, per-model breakdown |
| `code/trace.py` | Already emitting traces; confirm the evaluator consumes them |

**Testing**

1. Deliberately inject a bad row (ineligible scope, budget mismatch) and confirm the evaluator
   catches it.
2. Confirm all 500 verdicts are present and each cites real checks.
3. Confirm the usage figures match the run counters exactly.

**Exit criteria:** the evaluator runs clean on the real output and catches every injected fault.

**Effort:** ~4-5 hours.

## 13.8 Phase 6 — Full run and packaging

**Work**

| Item | Detail |
| --- | --- |
| Full run | Generate `output.csv` at the repo root from the supplied inputs |
| Verification | Row count, header, encoding, LF endings, JSON validity, budget reconciliation, determinism across a warm rerun |
| `code.zip` | Stage the solution files, exclude `.git/`, caches, `__pycache__`, `.venv`, the dataset, generated submissions; ensure `evaluation/evaluation.md` and `evaluation/usage_report.md` land at those paths inside the ZIP |
| `chat_transcript.zip` | `log.txt` plus `agent-trace.zip` at the archive root, per `agent_trace_instructions.md` |
| Traces | Include the scored agent traces inside `code.zip` |
| `code/README.md` | Setup, one command to reproduce `output.csv`, how the agent uses comparisons, how the evaluator reviews decisions, nondeterminism notes |
| Transcript export | `opencode session list --format json`, then `opencode session export <id>` for this session, staged under `agent-trace/opencode/` |

**Exit criteria:** `output.csv` passes every validator; `code.zip` extracts to a clean directory with
the README, entry point, and dependency files present, and the documented run command regenerates the
CSV; `chat_transcript.zip` lists exactly `log.txt` and `agent-trace.zip` at its root.

**Effort:** ~3-4 hours.

**Risk:** the documented run command must work for a grader who has no API key. The offline fallback
in [`10-model-strategy.md`](10-model-strategy.md) covers this — the README must document it.

## 13.9 Dependency graph

```text
Phase 0
  └─► Phase 1 (dataset, evidence, metrics, caps, allocate, validate)
        └─► Phase 2 (spec, llm)              [needs Phase 1's candidate set to validate ids]
              └─► Phase 3 (compare, render)  [needs Phase 2's asks to gate blocks]
                    └─► Phase 4 (creative)    [needs Phase 2's needs_creative flag]
                          └─► Phase 5 (evaluator, reports)
                                └─► Phase 6 (full run, packaging)
```

Phases 3 and 4 are parallelizable once Phase 2 lands.

## 13.10 Effort summary

| Phase | Effort | Risk |
| --- | --- | --- |
| 0 — Scaffold | ~1 h | Low |
| 1 — Deterministic core | ~6-8 h | **Medium** — ranking may differ from samples |
| 2 — Parse layer | ~3-4 h | Medium — unusual phrasings |
| 3 — Reasoning render | ~4-5 h | Low–Medium |
| 4 — Multimodal | ~3-4 h | Medium — vision quality |
| 5 — Evaluator | ~4-5 h | Low |
| 6 — Full run + packaging | ~3-4 h | Low |
| **Total** | **~24-31 h** | |

## 13.11 What to do first

If time is limited, in priority order:

1. **Phase 1** — without correct numbers and caps, nothing else matters.
2. **Phase 6's verification steps** — a valid, reconciled CSV beats a clever one.
3. **Phase 2 + 3** — the spec and the prose are what make the plan *answer the question* rather than
   just allocate money.
4. **Phase 5** — required deliverables.
5. **Phase 4** — the highest-scoring rows for creative work are also the fewest.
6. **Phase 0's packaging polish** — already covered by Phase 6.
