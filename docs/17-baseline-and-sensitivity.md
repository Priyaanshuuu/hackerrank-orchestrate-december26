# 17 — Baseline and Sensitivity Analysis

The measured evidence that the allocation decision is **rule-generated**, and the measured magnitude
of each mistake. This is the empirical justification for the architecture in
[`06-architecture-comparison.md`](06-architecture-comparison.md).

## 17.1 The baseline `[reported — measured by the user]`

A five-step deterministic policy with **no LLM and no special rules**:

1. Take the latest snapshot at or before `as_of`.
2. Drop placeholder and pending rows.
3. Compute cost and guardrail from the raw counts.
4. Use the latest effective ad limit.
5. Rank eligible placements by cost, then fill to `min(ad limit, scope cap, budget left)`.

**Result: 37 of 37 sample allocations and unallocated amounts reproduced exactly.**

That is the single most important measurement in this project. It means the worked plans were
produced by a rule, not by judgment — so a correct deterministic core can reproduce the graded
allocations rather than approximate them.

## 17.2 Baseline behaviour on the 500 scored cases `[reported — diagnostic, no gold]`

| Outcome | Cases |
| --- | --- |
| Fully allocates | 379 |
| Partially allocates | 120 |
| Allocates nothing | 1 |
| Leftover | averages $12.5, or 8.9% of budget |

The 115 cases where the budget exceeds every eligible cap `[verified]` are the structural reason
partial allocations are normal and not a bug. `unallocated_budget_usd` exists precisely to report
that money.

## 17.3 Sensitivity — what each mistake costs `[reported]`

| Mistake | Cases whose allocation changes |
| --- | --- |
| Ignore `as_of` on reports | 49 / 500 |
| Ignore limit dates | 72 / 500 |
| Ignore the guardrail | 77 / 500 |
| **Both date mistakes together** | **121 / 500** |

Around **24% of the dataset** is decided by date handling. No other single decision comes close. This
is why [`15-time-and-definition-model.md`](15-time-and-definition-model.md) is a mandatory prerequisite
rather than a checklist item, and why the architecture puts the cutoff in **one** function instead of
trusting a prompt.

## 17.4 Why 37/37 is strong evidence but not proof `[inferred]`

**What it establishes:** the graded allocation is reproducible by a five-step rule over the supplied
tables. Any solution that computes metrics correctly *can* match the gold allocations.

**What it does not establish:**

| Limit | Consequence |
| --- | --- |
| The baseline models **none** of the ~123 special-rule cases | The rules in [`16-special-rules.md`](16-special-rules.md) must be built and cannot be inferred from the allocations alone |
| The samples are only **37 of 500** and may be easier than the scored set | Report results **by pattern**, not just overall (see [`11-evaluation-strategy.md`](11-evaluation-strategy.md)) |
| The samples' narrative fields were not matched | Only allocations and unallocated amounts were verified |
| The scored set has **no gold** | Only diagnostics are available; correctness relies on invariants and metamorphic tests |

**The honest position:** treat 37/37 as evidence that the allocation core is rule-generated. Do not
treat it as proof that the baseline is complete.

## 17.5 What this changes in the plan

| Original assumption | Correction |
| --- | --- |
| "The samples under-fill, so the ranker needs tuning" | The baseline matches all 37 exactly, so the ranker is **not** the problem. The special rules are |
| "The LLM may need to choose the allocation" | No — a deterministic policy reproduces the gold. The LLM's job is interpretation and prose |
| "Missing extra arms in 14 comparisons" | Wrong — **all 98 comparisons have 2 arms**; 14 have an arm spanning multiple delivery rows |
| "Cutoff handling is one bullet among many" | It is the largest error source: 121/500 cases flip on date mistakes |

## 17.6 Reproducing these numbers

The baseline is worth re-running as the **first** Phase 1 artifact, because it validates the whole
data layer before any model is involved:

1. Implement steps 1-5 as pure functions.
2. Run on the 37 sample requests.
3. Assert exact equality of `allocations_json` and `unallocated_budget_usd` for **37/37**.
4. Only then add the special rules from [`16-special-rules.md`](16-special-rules.md) and re-measure.
5. Only then add the LLM layer.

If step 3 fails, the bug is in the date handling or the cap resolution — not in the ranking.

## 17.7 Diagnostic outputs to keep

For the evaluator report and the interview, retain:

- allocation-coverage distribution (fully / partially / nothing),
- average and distribution of leftover budget, with the count tied to the 115 cap-bound cases,
- the four sensitivity numbers above, recomputed on the final implementation,
- per-pattern pass rates (minimum-evidence, block, net value, peer, video, A/B pending, projection),
- the count of cases where the LLM's narrative was rejected and the fallback used.

These are the artifacts that make the claim "the model interprets, code decides, a verifier gates"
verifiable rather than rhetorical.
