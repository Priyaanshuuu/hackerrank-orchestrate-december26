# 00 — Locked Decisions and Open Questions

## Status

Research phase complete. No implementation written.

## Locked decisions (agreed with the user)

| # | Decision | Detail |
| --- | --- | --- |
| D1 | **Model for parse + rationale** | `opencode/deepseek-v4.1-flash-free` (cheap text model). Fallback `opencode/mimo-v2.6-flash-free`. |
| D2 | **Model for creative inspection** | `opencode/nemotron-3.5-super-vl-free` (vision-language), used only on flagged rows. |
| D3 | **Project structure** | One `code/main.py` entry point + `code/lib/` modules. Stdlib-first (`sqlite3`, `csv`, `json`). |
| D4 | **No FastAPI** | Not required by the challenge; adds packaging and documentation overhead for no scoring benefit. |
| D5 | **No multi-agent system** | Explicitly rejected — see [`06-architecture-comparison.md`](06-architecture-comparison.md). |
| D6 | **No web research in the core workflow** | Optional capability only; see [`03-idea-vs-requirements.md`](03-idea-vs-requirements.md). |
| D7 | **Python only** | No TypeScript; one language keeps `code.zip` reproducible. |

## Why the free models still need a cost report

`usage_report.md` is a required deliverable regardless of cost. Both selected models list at
$0 input/output, so the report must:

- list provider and model names,
- list model call counts,
- list input and output token counts,
- report total tokens and average tokens per request,
- report estimated total cost and estimated cost per request,
- and **state explicitly that the list price of the models used is $0**, so a $0 total is not
  read as a missing measurement.

## Scope boundaries

**In scope**

- Batch processing of all 500 scored requests into `output.csv`.
- Deterministic metrics, caps, eligibility, and budget reconciliation.
- LLM-assisted question parsing, targeted creative interpretation, rationale drafting.
- Evaluator producing one verdict per scored `case_id`.
- `usage_report.md`, `code.zip`, `chat_transcript.zip`, `log.txt`.

**Out of scope**

- Any interactive chat surface.
- Live ad-platform integration.
- Training or fine-tuning.
- Any network research for marketing recommendations.

## Open questions (need user answers before Phase 2)

| # | Question | Current default if unanswered |
| --- | --- | --- |
| Q1 | Should ineligible scopes ever appear in `decision_metrics_json` as context? | **No** — exclude them, matching all 37 worked samples (verified: zero ineligible scopes in 270 sample metric rows). |
| Q2 | For peer-benchmark requests, should `comparisons_json` be `[]` with an explanatory rationale, or a `proposed` test borrowing the peer idea? | **Propose a test** when the request asks for one, but never present peer numbers as a fair benchmark. |
| Q3 | Preferred run command in the README? | `python code/main.py` plus `--limit N` and `--resume` flags. |
| Q4 | Create `.gitignore` and `log.txt` in Phase 0 as the first repo changes? | **Yes** — the repo has no `.gitignore` and generated artifacts are currently unguarded. |
| Q5 | Do a quick structural pass over the 80 referenced media files before building the creative layer? | **Yes**, but only after the baseline is 37/37 — it is not on the critical path. See [`18-build-brief.md`](18-build-brief.md) §18.3. |
| Q6 | Which special-rule family first? | minimum-evidence (40) -> projection (38) -> net contribution (36) -> test pricing (14) -> reservation (11) -> blocks (10). |

## Decisions revised after the independent review

| Was | Now | Why |
| --- | --- | --- |
| A general "deterministic core + LLM" pipeline | **Ledger-first** with `CaseContext(as_of)` as the only SQLite access path | 121/500 allocations flip on date mistakes |
| LLM writes the rationale freely | **Number slots** that code substitutes | Makes numeric hallucination structurally impossible |
| The ranking is the main risk | The ranking is **proven**; the **special rules** are the gap | The baseline reproduces 37/37 exactly |
| "14 comparisons have 3 arms" | All 98 comparisons have **2 arms**; 14 have multi-delivery arms | Miscount corrected in [`02-repository-audit.md`](02-repository-audit.md) §2.4 |
| Evaluation assumed to be a script to find | The evaluator and its oracle are **first-class build items** | No grader ships in the repo |

## Working assumptions to confirm during Phase 1

| ID | Assumption | How to confirm |
| --- | --- | --- |
| A1 | `unallocated_budget_usd` is always `budget_usd - sum(allocations)` | Verified 37/37 in samples; re-check across the 500. |
| A2 | A candidate whose primary metric is `pending` at cutoff must not be funded | Inferred from `case_04`, `case_13`, `case_19`, `case_22`. |
| A3 | Ad-specific caps bind in addition to scope caps, and the binding limit is the minimum | Verified on all sample allocations. |
| A4 | The 171 duplicated questions have byte-identical ideal answers | Same campaign/budget/date and same scope graph — near-certain, but verify a sample. |
| A5 | Allocation rank order follows the primary metric (lowest cost, or highest count, or highest net value) | Inferred from samples; some samples under-fill, so treat as a heuristic, not a rule. |
