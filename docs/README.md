# Docs Index

Research and implementation design for the December 2026 Orchestrate challenge
**"Are the Campaigns Working?"** (marketing allocation agent).

Repo root: `C:\Users\Priyanshu Sinha\Desktop\hackerrank-orchestrate-december26`

## How to read this

Start with [`01-problem-understanding.md`](01-problem-understanding.md) — it reframes the task.
Then read **[`15-time-and-definition-model.md`](15-time-and-definition-model.md)**, which is the
highest-risk area and a prerequisite for everything else. Then
[`07-recommended-architecture.md`](07-recommended-architecture.md) for the build, and
[`13-implementation-roadmap.md`](13-implementation-roadmap.md) to execute.

## Files

| File | Contents |
| --- | --- |
| [`00-decisions.md`](00-decisions.md) | Locked decisions, open questions, scope boundaries |
| [`01-problem-understanding.md`](01-problem-understanding.md) | What the challenge actually expects; what makes an answer correct |
| [`02-repository-audit.md`](02-repository-audit.md) | Every file, schema, dataset, and the structural facts that drive design |
| [`03-idea-vs-requirements.md`](03-idea-vs-requirements.md) | The original chatbot/market-research idea vs. the real contract |
| [`04-dataset-architecture.md`](04-dataset-architecture.md) | Join graph and data-source map |
| [`05-request-classification.md`](05-request-classification.md) | The request categories and their complexity |
| [`06-architecture-comparison.md`](06-architecture-comparison.md) | Four candidate architectures, scored |
| [`07-recommended-architecture.md`](07-recommended-architecture.md) | Final architecture: ledger-first, deterministic core, LLM around it |
| [`08-agent-workflow.md`](08-agent-workflow.md) | Step-by-step flow per request |
| [`09-tool-design.md`](09-tool-design.md) | Retrieval, analytics, reasoning, and validation tools |
| [`10-model-strategy.md`](10-model-strategy.md) | Where an LLM is needed vs. what stays deterministic |
| [`11-evaluation-strategy.md`](11-evaluation-strategy.md) | Checks, golden set, metamorphic tests, acceptance gate |
| [`12-failure-handling.md`](12-failure-handling.md) | Missing data, conflicts, time boundaries, invalid output |
| [`13-implementation-roadmap.md`](13-implementation-roadmap.md) | Phased build plan with dependencies and deadlines |
| [`14-risks-and-tradeoffs.md`](14-risks-and-tradeoffs.md) | Risk register and mitigations |
| **[`15-time-and-definition-model.md`](15-time-and-definition-model.md)** | **The five date fields, superseding snapshots, `measurement_definition` semantics, limit revision ladders** |
| **[`16-special-rules.md`](16-special-rules.md)** | **Minimum-evidence, projections, net-contribution terms, signed blocks, reservations, peer refusal, the bespoke derived numbers** |
| **[`17-baseline-and-sensitivity.md`](17-baseline-and-sensitivity.md)** | **The measured baseline (37/37) and the sensitivity of allocations to each mistake** |
| **[`18-build-brief.md`](18-build-brief.md)** | **The one-page build brief to paste into the coding agent, plus the compact time plan** |

## Conventions used in these docs

- `[verified]` — observed directly in the repository data (SQLite queries, CSV inspection, file listings).
- `[reported]` — a measurement supplied by the user's own analysis, not independently re-run here.
- `[inference]` — reasoning derived from verified facts; not directly measured.
- `[assumption]` — a working belief that still needs confirmation; listed in [`00-decisions.md`](00-decisions.md).

## Corrections applied after review

An independent review (Claude) challenged the first draft. Every claim was re-verified against the
data, and the following were corrected:

| Claim in the first draft | Correction |
| --- | --- |
| "14 comparisons have 3 arms" | **Wrong.** All **98** comparisons have exactly **2** arms. The 14 are comparisons whose arm spans multiple delivery rows. See [`02-repository-audit.md`](02-repository-audit.md) §2.4 |
| "The samples under-fill, so the ranker needs tuning" | The baseline reproduces **37/37** allocations exactly, so the ranker is correct. The missing piece is the ~123 special-rule cases. See [`17-baseline-and-sensitivity.md`](17-baseline-and-sensitivity.md) |
| Cutoff handling as one item among many | It is the **largest** error source: 121/500 cases flip on date mistakes alone. Promoted to its own doc, [`15-time-and-definition-model.md`](15-time-and-definition-model.md) |
| "Some samples may include ineligible scopes" | Confirmed never: zero ineligible scopes across all 270 sample metric rows |
| Peer data as a benchmark source | Confirmed as a **refuse** case: peer metrics are named differently. See [`16-special-rules.md`](16-special-rules.md) §16.7 |

## Status

Research complete and reviewed. **No implementation has been written yet.** `code/main.py` and
`code/evaluation/*` remain empty stubs, and no `output.csv` has been generated.
