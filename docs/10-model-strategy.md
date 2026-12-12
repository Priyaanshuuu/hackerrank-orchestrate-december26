# 10 — Model Strategy

Where a language model genuinely adds value, where it must not be used, and how to keep the cost
and the token bill under control.

## 10.1 The dividing line

> **A model may interpret language and images. It may not produce a number that a formula can
> produce.**

Every field in the output that can be computed from the data is computed. This includes values the
model would otherwise "helpfully" round, and it includes values that look like arithmetic but are
judgement (for example, whether a creative edit is worth proposing) — those go to the model as
*narrative* only, after the numbers are settled.

## 10.2 Model roster `[verified]`

| Role | Model | Provider | List price | Use |
| --- | --- | --- | --- | --- |
| Text (primary) | `opencode/deepseek-v4.1-flash-free` | opencode | $0 in / $0 out | `parse_question`, `write_rationale` |
| Text (fallback) | `opencode/mimo-v2.6-flash-free` | opencode | $0 in / $0 out | used if the primary is unavailable |
| Vision | `opencode/nemotron-3.5-super-vl-free` | opencode | $0 in / $0 out | `interpret_creative` on flagged rows |

Both selected models report zero input and output cost. The `usage_report.md` will therefore report
**$0 estimated cost**, and must say explicitly that the models used list at $0 so that a $0 total is
read as a measurement rather than a missing field. Token counts are still reported in full because
they are the meaningful measure of run size and cache effectiveness.

## 10.3 What the LLM does, with the exact contract

### `parse_question` — 329 calls (not 500)

**Input:** the question text, the request row, a one-paragraph brief digest, and the list of
candidate ad IDs and delivery IDs actually present in this case's scopes.

**Output:** a `DecisionSpec` JSON object.

**Why a model is needed:** the sub-questions are written in varied English — *"Work out the largest
number of late orders that its reviewed cohort could tolerate under the limit"* is a stress-test
request; *"Turn the confirmed gift claims into claims per $100 of observed ad spend"* is a
normalization request. A keyword matcher would misfire on a large fraction of these.

**Why the model is not trusted with numbers:** it returns identifiers and flags only. The validator
rejects any `cited_ads` / `cited_deliveries` / `cited_comparisons` value that is not actually present
in the case's records.

### `write_rationale` — ~329 calls (cached by plan hash)

**Input:** the computed plan, rejected candidates with reasons, computed metric values, the
unallocated amount, and the cited source IDs.

**Output:** two to three sentences of prose.

**Why a model is needed:** the rationale has to *explain* — say which candidate failed on which
limit, note that a pending report arrives after the deadline, mention what would change the plan.
Assembling that from templates produces repetitive, non-specific text.

**Why it cannot corrupt numbers:** the prompt carries the figures as literal text and instructs
*"Use only the numbers given. If a figure is not given, omit it."* The rendered rationale is then
cross-checked: any numeral in the prose must appear in the computed fact set. A mismatch triggers a
template fallback. This check is cheap and catches the failure mode entirely.

### `interpret_creative` — ~40–60 calls (flagged rows only)

**Input:** ad copy, CTA, media path, the video segment table with computed CTA-per-100 rates, and
any peer creative the request points at.

**Output:** `element`, `proposed_change`, `reference`, `reason`, `source_id`.

**Why a model is needed:** deciding *which* segment should open the video, or which sentence of
copy is ambiguous, is genuine interpretation. And for image creatives, only a vision model can read
the still.

**Why it is scoped narrowly:** only 50 requests mention video and a subset mention copy or image
detail. Running it on all 500 would burn tokens on rows whose correct output is `[]`.

**Guardrail:** the `reference` must be a timestamp or an exact line that appears in the supplied
records. The validator checks this by substring match, which makes hallucinated timestamps
impossible to pass.

## 10.4 What the LLM never does

| Never | Why |
| --- | --- |
| Compute cost per outcome | Silent arithmetic errors across 500 rows |
| Compute a percentage | Same, plus rounding disagreements |
| Decide whether a limit is met | Must follow the request's operator exactly |
| Choose an allocation amount | Must respect caps and reconcile the budget |
| Invent a source ID | Directly penalized by the rubric |
| Pick which candidates to evaluate | A skipped candidate is an invisible error |
| Summarize a video's content without segment data | The mp4 timestamps are the verifiable ground truth |

## 10.5 Cost and token controls

| Control | Mechanism | Effect |
| --- | --- | --- |
| Question deduplication | Group the 500 requests by exact question text; parse once per group (329 groups) | 171 fewer parse calls, and guaranteed consistency between duplicated cases |
| Plan-hash caching | Cache the rationale by a hash of the computed plan | Identical plans cost nothing |
| Vision gating | Only call the vision model when `spec.needs_creative` and a creative detail is actually cited | ~40-60 calls instead of 500 |
| Precomputed evidence | All records are assembled in Python before the prompt is built | No database queries inside a prompt, no repeated context |
| Compact prompts | Structured, minimal prompts with the facts already computed | Low input tokens per call |
| No conversation history | Each call is a single request/response | No accumulated context, no runaway tokens |
| Prompt + response capture | Every call stores its prompt and response in the trace | Reproducibility and auditability |

## 10.6 Expected usage shape

```text
parse_question      ~329 calls   (text)
write_rationale     ~329 calls   (text, minus cache hits)
interpret_creative   ~40-60      (vision)
                          -------
                     ~700-720 calls total
```

Per-request averages in `usage_report.md` will be computed against **500 requests** (the run size),
as `problem_statement.md` requires: *"Use the number of requests in the run for the per-request
averages."*

## 10.7 Nondeterminism policy

The README must state this plainly:

- **Numbers are deterministic.** Allocations, metrics, limits, unallocated budget, and citations come
  from pure functions over the dataset.
- **Prose may vary between cold runs.** Model output is not byte-stable. The trace stores every
  prompt and response, and a warm cache reproduces the submitted CSV exactly.
- **The submitted `output.csv` is the output of one specific run**, and the trace for that run is
  what goes into `code.zip`.

This is honest and matches the submission rule: *"Participants and coding agents must not edit it by
hand."*

## 10.8 Offline fallback

If no model is reachable at all, the pipeline must still produce a valid `output.csv`:

- `parse_question` falls back to a rule-based parser (regex families for allocation, comparison,
  test, creative, stress, normalization, peer).
- `write_rationale` falls back to the template in [`09-tool-design.md`](09-tool-design.md).
- `interpret_creative` falls back to the best video segment by CTA-per-100 with a templated change.

The degraded output is still schema-valid, budget-reconciled, and evidence-grounded — it just has less
specific prose. This keeps the pipeline runnable by a grader who has no API key, which matters for
the reproducibility requirement.
