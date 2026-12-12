# 06 — Architecture Comparison

Four candidate architectures, evaluated against what this task actually needs.

## 6.1 The task's defining constraints

Before comparing, the constraints that any architecture must satisfy: `[verified]`

| Constraint | Consequence |
| --- | --- |
| 500 records in **one** run | Per-row human-in-the-loop is impossible |
| Exact numeric correctness across 500 rows | Arithmetic cannot be delegated to a language model |
| Hard caps and an exact budget reconciliation | Requires a deterministic gate, not a soft prompt |
| Evidence must be cutoff-clean | Requires a central filter, not per-prompt diligence |
| Free-text `question` with 329 distinct variants | Needs a parsing step, but only ~329 of them |
| `usage_report.md` is a scored deliverable | Cost and call count matter |
| Grader may rerun the pipeline | Determinism and reproducibility matter |

## 6.2 Option 1 — Single LLM agent with multiple tools

One model with tool access (SQL queries, file reads, calculators), looping until it produces a plan.

**Strengths**
- Lowest implementation effort; familiar shape.
- Naturally handles free-text questions.
- Can inspect media directly if multimodal.

**Weaknesses**
- **Arithmetic drift.** The model computes cost per outcome, percentages, cap headroom, and budget
  arithmetic by hand across 500 requests. Errors are silent and land in exactly the fields the
  rubric checks.
- **Non-determinism.** Two runs diverge; the grader's rerun will not match the submitted CSV.
- **Cost and time.** A tool loop over 500 requests with 2155 deliveries, 4571 outcome rows, and
  2193 secondary rows means large context or many round trips.
- **Cutoff discipline is soft.** A prompt instruction to respect `as_of` is enforced only by
  attention, not by code. A single leaked future row is an invalid row.
- **Invalid output risk.** JSON with 8 columns and nested arrays, emitted free-form by a model,
  will occasionally break the schema.

**Verdict:** the accuracy ceiling is bounded by the model's arithmetic, and the rubric is mostly
about arithmetic. Rejected.

## 6.3 Option 2 — Multi-agent (research / analytics / strategy)

Several cooperating agents, each with its own prompt and tools, orchestrated by a supervisor.

**Strengths**
- Natural fit for the "researcher then analyst then strategist" story.
- Parallelizable across cases.

**Weaknesses**
- **No accuracy gain.** Every numeric fact still has to come from a tool call into the same
  deterministic code. Splitting one pipeline into three agents does not make the arithmetic better.
- **Worst cost and latency.** Three-plus agents per case, multiplied by 500 cases, multiplied by
  the number of internal turns.
- **More failure surface.** More prompts, more parsers, more inter-agent contracts, more places for a
  malformed handoff to corrupt a row.
- **Harder to guarantee determinism.** More model calls means more variance.
- **Prompt overhead that produces no score.** The rubric does not reward agent diversity; it rewards
  eligible spend, budget reconciliation, and cutoff-clean evidence.

**Verdict:** rejected. This is the "impressive-looking agent that misses the evaluation criteria"
outcome the user explicitly wanted to avoid.

## 6.4 Option 3 — Orchestrator with deterministic analytics modules and LLM reasoning

A coordinator chooses which analytical module to call; modules do the math; an LLM writes the prose.

**Strengths**
- Numbers are correct by construction.
- Reproducible.
- Clear separation of concerns.

**Weaknesses**
- If the orchestrator is an LLM, it still decides *which* candidates to compute and can omit the
  right one.
- Modules become an ad-hoc sprawl as new request shapes appear.
- The LLM still touches numeric fields when writing `decision_metrics_json` unless it is forced to
  copy from a computed payload.

**Verdict:** directionally right, but the orchestrator should not be a model, and the LLM should not
be allowed to author numbers.

## 6.5 Option 4 — Hybrid: deterministic pipeline + targeted LLM reasoning *(recommended)*

Every row flows through a fixed sequence of pure functions. The LLM is called at exactly three
places, always with computed inputs, and its output is either prose or a structured field that is
then validated.

```text
request row
   │
   ├─► PARSE      question + request row  ──► DecisionSpec          [LLM, cached by question text]
   │
   ├─► RETRIEVE   scopes, caps, ads, deliveries, reports              [Python, cutoff-filtered]
   │
   ├─► COMPUTE    primary + secondary + capacity for every candidate  [Python, pure]
   │
   ├─► SELECT     eligibility gate → secondary gate → rank           [Python, deterministic]
   │
   ├─► ALLOCATE   fill to caps, reconcile budget                     [Python, deterministic]
   │
   ├─► COMPARE    analyzed comparison / proposed test + cost+timing  [Python computes, LLM words]
   │
   ├─► CREATIVE   ad copy / video segment / image inspection        [LLM/vision, only if flagged]
   │
   ├─► RENDER     rationale + evidence refs                          [LLM, seeded with computed facts]
   │
   └─► VALIDATE   schema, budget, caps, eligibility, citations       [Python, gate]
                     │
             output.csv row
```

**Strengths**
- Every number is computed, so it is correct by construction and reproducible.
- Cutoff and eligibility are enforced in one place.
- The LLM's job shrinks to the part it is uniquely good at: reading a question, interpreting a
  creative, writing a two-sentence justification.
- Cheap: ~329 parse calls + ~329 rationale calls + a small number of vision calls, with caching.
- Schema validity is enforced by construction — the writer serializes typed objects, never parses
  free-form model JSON for numeric fields.

**Weaknesses**
- The `DecisionSpec` parser must cover enough request shapes to avoid silently ignoring a sub-question.
- The presentation layer is category-specific and takes real design work.
- Deterministic ranking may not reproduce every human-judgment allocation in the samples.

**Verdict:** recommended. The ranking mismatch is mitigated by tuning the deterministic ranker
against the 37 worked samples (see [`11-evaluation-strategy.md`](11-evaluation-strategy.md)).

## 6.6 Side-by-side comparison

| Criterion | 1. LLM agent | 2. Multi-agent | 3. Orchestrator + modules | 4. Hybrid |
| --- | --- | --- | --- | --- |
| Numeric accuracy | Low–Med | Low–Med | **High** | **High** |
| Cutoff discipline | Soft (prompt) | Soft | Hard (code) | **Hard (code)** |
| Determinism / reproducibility | Poor | Poor | **Good** | **Good** |
| Cost (500 cases) | High | **Highest** | Med | **Low–Med** |
| Latency | Slow | **Slowest** | Fast | **Fast** |
| Implementation complexity | Low | **High** | Med | Med |
| Maintainability | Low | Low | Med | **High** |
| Handles free-text requests | **Best** | Best | Good | Good |
| Handles 500 rows in one run | Weak | Weak | **Strong** | **Strong** |
| Produces valid structured output | Risky | Risky | Good | **Strong** |
| Uses LLMs where they add value | No (too much) | No (too much) | Partly | **Yes** |

## 6.7 Why not a hybrid with more LLM surface

A tempting middle ground is to let the LLM rank candidates and propose allocations, then validate in
Python. Rejected because:

- The candidate sets are **tiny** — 344 of 500 cases have exactly one eligible scope, and the rest
  have two or three, with a handful of ads each. There is nothing for a model to disambiguate that a
  deterministic ranker cannot, and a lot for it to get wrong.
- The rubrics are mechanical (cap, limit, cutoff, budget). A validator can only *reject* a bad row,
  whereas a deterministic ranker never produces one.
- Every additional LLM-authored numeric field is a place where a single hallucination invalidates a
  row.

## 6.8 Decision

**Option 4 — deterministic pipeline with targeted LLM reasoning.**

The architecture is deliberately boring: pure functions, typed intermediate objects, a validator
gate, and a cache. That is the point. The score comes from correct eligibility, correct cutoff
handling, correct caps, and exact budget reconciliation — all of which are software problems. The
LLM earns its place only on question parsing, creative interpretation, and prose.
