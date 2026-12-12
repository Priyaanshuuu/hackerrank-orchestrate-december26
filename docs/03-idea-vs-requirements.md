# 03 — Original Idea vs. Actual Requirements

This doc takes the original "AI marketing strategist" concept apart and maps it onto what the
challenge actually grades. The short version: **keep the evidence-cross-checking instinct, drop the
chatbot and web-research framing.**

## 3.1 The original idea, decomposed

| # | Original component | Verdict |
| --- | --- | --- |
| 1 | Client supplies product, business, audience, objectives | **Remove** |
| 2 | Agent understands the product and suggests ad strategies | **Modify** |
| 3 | Agent researches market, competitors, their ad strategies | **Remove from core** |
| 4 | Agent analyses historical ad performance | **Retain — core** |
| 5 | Agent compares client performance to market intelligence | **Retain, narrowly** |
| 6 | Agent generates a narrative report | **Retain — as `rationale`** |
| 7 | Cross-check multiple sources to avoid single-source error | **Retain — core** |
| 8 | Agent that investigates, reasons about trade-offs, decides | **Retain — deterministic-first** |

## 3.2 Component-by-component analysis

### 1. Interactive client intake — REMOVE

Nothing in the task waits for a client. Product, audience, goal, budget, deadline, and the metric
definitions are already encoded in two places: the request row
(`objective`, `success_event`, `secondary_metric`, `secondary_limit_pct`) and the campaign brief
(`dataset/campaign_briefs/*.md`).

Worse, an intake loop would destroy throughput. The deliverable is **500 records in one run**, and
the challenge explicitly warns against hand-editing the CSV — the intent is an automated pipeline.
An agent that asks questions cannot produce a batch. `[inference]`

**Replace with:** `parse_question(question, request_row) -> DecisionSpec`, a one-shot structured read
of the free text.

### 2. Product understanding and strategy suggestion — MODIFY

The brief already states the strategy: *"Get adults with iPhones in Seattle and Boston to install
the Starbucks app for the first time and place an order at a participating store."* The agent's job
is not to invent positioning; it is to decide **which existing ad, in which placement, for how much
money, under which constraint**.

Creative strategy survives, but in a narrower form: the problem statement explicitly asks for
"a creative edit or a test" and for inspecting the text, image, or video when a detail changes the
decision. That is a **change to an existing creative grounded in segment data**, not open-ended
ideation.

**Replace with:** `interpret_creative(ad_id)` returning the element, the reference (timestamp, image
detail, or line of copy), and the proposed change.

### 3. Market and competitor web research — REMOVE from core

Three independent reasons:

1. **It is not citable under the grading rule.** The rubric asks whether claims "follow from the
   evidence available by `as_of`". The evidence set is the supplied dataset. A web citation has no
   `source_id` in the dataset and cannot be validated against `reported_on`.
2. **It introduces noise the rubric penalizes.** `problem_statement.md` says a peer benchmark is
   valid *"only when the goal, audience, and measurement window are comparable"*. External market
   data fails that test by construction.
3. **It is not what "market intelligence" means here.** The competitor intelligence in this dataset
   is the 14 peer ads with real deliveries and real outcomes. That is the intended material, and
   it is local.

**Keep as optional:** a documented `--research` flag that, when supplied with a corpus, can enrich
creative inspiration. It must never emit numbers into `decision_metrics_json` or `allocations_json`.
Off by default. `[inference]`

### 4. Historical performance analysis — RETAIN, and this is the core

This is where the entire score lives. Concretely it means joining
`delivery_report` -> `outcome_reports` -> `secondary_reports` -> `ad_limits` through the scope graph,
filtering by `as_of`, and computing:

- cost per qualifying outcome,
- net value per unit and per dollar of spend,
- confirmed outcome counts,
- secondary rates against the operator and limit,
- capacity left after caps.

The original idea is right that this is the substance. It just needs to be done in Python.

### 5. Comparison against market intelligence — RETAIN, narrowly

The competitor signal is real and local: 14 peer ads, 45 peer deliveries, all with outcome reports
and 28 with secondary metrics. ~19 scored requests explicitly name a peer and a peer delivery
(`case_68` -> `delivery_1977`, `case_72` -> `delivery_1984`, and 15 more).

But the data reveals the trap: **peer metrics are named differently.** The client's Nike campaign
measures `eligible_air_monarch_iv_return_rate`; the peer New Balance delivery reports `return_rate`.
The client counts `verified_in_store_footwear_sale`; the client's own success event is
`retained_eligible_air_monarch_iv_order`. The funnel event is `engagement_interaction` for the peer
and `attributed_new_app_install` for the client.

The correct behavior for these requests is stated in the problem statement: *"Use supplied peer
performance as a benchmark only when the goal, audience, and measurement window are comparable."*
They are not comparable here. So the right answer quotes the peer extract, **states that it cannot
set a fair benchmark**, and proposes a controlled test instead. `case_33` does exactly this in the
worked set: *"Meesho's free-delivery line is worth testing, but it also ran with a first-order
discount in a separate flight."*

**Replace with:** a `peer_benchmark_comparable(peer_delivery, client_success_event, client_metric)`
check. When it returns false, the rationale must say so.

### 6. Narrative report — RETAIN, reformat

The original wants a multi-section strategy report. The contract wants one `rationale` cell per
row. Looking at the 37 worked plans, the rationale is **two to three sentences** that state:

- what was funded and why,
- what was rejected and why (usually a limit breach or a pending report),
- what remains unallocated and what would change it.

Example (`case_03`): *"The Twin Cities buy has ended. In Chicago, ad_08 had four late orders out of
23 and failed the 6% limit. Ad_06 passed with one late order out of 24."*

A longer report cannot fit the schema, and the grader reads the `rationale` cell. The narrative
instinct survives; the format does not.

### 7. Cross-checking multiple sources — RETAIN, and promote it to a hard rule

This is the original idea's strongest instinct and the rubric's core: *"Does the agent retrieve the
relevant brief and records from the correct scope and use the evidence available at the cutoff?"*

Concretely, cross-checking means **never trust one table**:

- `outcome_reports` count without `delivery_report` spend is not a cost per outcome.
- `secondary_reports` without `reported_on` is not cutoff-safe.
- A scope without `case_scopes.eligible` is not bookable.
- A cap without `ad_limits` may be missed entirely — only 255 of 537 cases have any ad limit.
- `ad_limits.max_spend_usd = 0` is a hard stop that the scope cap alone would not reveal.

**Replace with:** the validator in [`09-tool-design.md`](09-tool-design.md) asserting every one of
these, and a `cap_of(scope, ad)` helper that is the single source of truth for every cap.

### 8. "Investigates and reasons" — RETAIN, but deterministic-first

The original says the agent should "understand the situation, investigate the available evidence,
reason about trade-offs, and produce useful decisions." Agreed. The disagreement is only about
**where the reasoning runs**.

An LLM doing arithmetic over 500 requests will produce silent errors in cost per outcome, rounding
on percentages, cap breaches, and budget mismatches. Those errors are exactly what the rubric
checks. A single hallucinated number in `decision_metrics_json` can invalidate a row.

So: **Python computes; the LLM interprets and explains.** Both halves are still needed.

## 3.3 What the final design keeps of the original idea

| Original value | Where it lives now |
| --- | --- |
| Understand the client's product and audience | `campaign_briefs` + `case_scopes` retrieval, summarized into `DecisionSpec` |
| Use creative inspection when it changes the decision | `interpret_creative` + `video_segment_metrics` + `ads.media_path` |
| Benchmark against competitors | 14 local peer ads, with an explicit comparability gate |
| Cross-check multiple sources | Validator layer + `cap_of()` + cutoff filter |
| Produce an actionable report | `rationale` + `creative_recommendations_json` + `comparisons_json` |
| Communicate uncertainty | `pending` / `unavailable` / `partial_window` statuses, `meets_limit: null`, `unallocated_budget_usd` |
| Avoid unsupported allocations | Conservative hold plan when evidence is insufficient (as in `case_13`) |

## 3.4 Net change to the plan

**Removed:** interactive intake, conversational flow, open-ended strategy ideation, core web
research, long-form reports, multi-agent orchestration, any LLM arithmetic.

**Added:** a strict cutoff filter, a single cap-resolution function, an exact budget reconciliation,
a validator gate, content-hash caching of LLM calls, and an explicit peer comparability check.

**Unchanged:** the agent still investigates, cross-checks, reasons about trade-offs, and produces a
decision it can defend with source IDs — it just does so inside a deterministic pipeline.
