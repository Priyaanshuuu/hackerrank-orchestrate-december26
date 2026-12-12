# 12 — Failure Handling

What goes wrong in this dataset, how it is detected, and what the agent does about it. Every row
below is grounded in an observed record.

## 12.1 Missing and delayed data

### A secondary report that has not settled

**Signature:** `numerator IS NULL` and `settles_on` is in the future, with a *later* row carrying the
settled value whose `reported_on` is also in the future.

**Observed examples:**

| Report | Delivery | Reported | Settles | Settled value row |
| --- | --- | --- | --- | --- |
| `secondary-report_04` | delivery_04 | 2026-06-05 | 2026-06-08 | `secondary-report_05` reported 2026-06-08 |
| `secondary-report_30` | delivery_27 | 2026-12-11 | 2026-12-12 | reported 2026-12-12 |
| `secondary-report_52` | delivery_47 | 2026-05-26 | 2026-05-27 | reported 2026-05-27 |

**Detection:** the cutoff filter splits rows on `reported_on <= as_of`.

**Handling:** the candidate's secondary status is `pending`, `value` is `null`, and `meets_limit` is
`null`. **The candidate is not funded.** The rationale states what would reopen the decision, as in
`case_19`: *"Ad_84 would be cheaper at $3.18 versus $3.45 per fulfilled order, but its substitution
report is due Jul 8."*

**Critical:** the settled row must not be used even though its value is present in the database.
Using `secondary-report_05` at `as_of = 2026-06-05` is temporal leakage and invalidates the row.

### A pending outcome report

**Signature:** `count IS NULL` with a future `settles_on`. 62 such rows exist.

**Handling:** status `pending`; the candidate cannot be funded for a `cost_per_outcome` or
`max_confirmed_outcomes` objective. It is still reported in `decision_metrics_json` so the client can
see what is coming.

### A missing report entirely

**Signature:** no `secondary_reports` row for the delivery and metric.

**Handling:** status `unavailable`, value `null`, `meets_limit` `null`. The candidate is excluded and
the reason is recorded.

### A zero denominator

**Signature:** `denominator = 0`.

**Handling:** status `unavailable` — the rate is undefined, not zero. This is the distinction
`case_24` tests: *"The Stripe handoff shows zero misroutes for one cohort and a blank for another."*
A measured zero is `0`; a blank is `null`. `case_24`'s answer uses `ad_107` (0 misroutes in 30
reviews) and rejects `ad_112` (has checkouts but no published misroute count) — *"it can't clear the
check at cutoff."*

### Zero qualifying outcomes

**Signature:** confirmed outcome count of 0 with non-zero spend.

**Handling:** per the AT&T brief — *"For zero qualifying households, report spend and zero outcomes
and leave the ratio blank."* So `cost_per_outcome` is `null` with status `unavailable`, while
`spend_usd` and `qualifying_outcomes: 0` are still reported.

## 12.2 Time boundaries

| Boundary | Rule | Failure mode if broken |
| --- | --- | --- |
| Evidence cutoff | `reported_on <= as_of` for outcomes and secondary reports | Using future data — the single most damaging error |
| Limit validity | `ad_limits.effective_on <= as_of` | Applying a cap that is not yet in force |
| Comparison validity | `ab_tests.reported_on <= as_of` | Analyzing a test that has not been reported |
| Video segment validity | `video_segment_metrics.reported_on <= as_of` | Citing segment data that is not published yet |
| Decision deadline | `decision_deadline` gates **test feasibility**, not evidence | Proposing a test whose result cannot land in time |
| Peer scope rows | `case_id IS NULL` scopes are peer/catalog contexts, never client placements | Funding a placement that belongs to no case |

The distinction between the evidence cutoff and the decision deadline is important and easy to
conflate. The cutoff governs **what you may know**. The deadline governs **whether a proposed test
can produce a usable answer in time** — `fits_deadline` exists for that, and only when the request
supplies a deadline for the test result.

## 12.3 Conflicting and misleading records

### The client quotes a number from an ineligible scope

`case_02`: *"An IKEA reviewer copied the 30 Chicago kit requests into the approval sheet."* The 30
requests came from a delivery in an **ineligible** scope. The correct answer rejects that number,
uses the eligible Chicago delivery (19 requests, 5% rejection rate), and explains why: *"Chicago's
30-request line came from an ineligible audience."*

**Handling:** the eligibility gate is applied **before** any metric is computed for a scope. An
ineligible scope's deliveries never contribute to a candidate.

### A peer delivery looks like a client delivery

`case_68` cites `delivery_1977` — a real delivery of `ad_95` (New Balance). The client's success
event is `retained_eligible_air_monarch_iv_order`; the peer's is `verified_in_store_footwear_sale`.
The peer's secondary metric is `return_rate`; the client's is `eligible_air_monarch_iv_return_rate`.

**Handling:** a comparability check compares the peer's goal, audience, and window against the
client's. They differ, so the peer is **not** a benchmark. It may only be a source of creative
inspiration, and the rationale must say the comparison is not fair.

### An ad that belongs to another market

`case_17`: `ad_71` names the Nashik parlour, and its `ad_limits` row in Parbhani is
`max_spend_usd = 0` with reason *"The creative names the other market's parlour."*

**Handling:** the zero cap blocks it. The reason is quoted verbatim so the client understands the
exclusion is about the creative, not about performance.

### A scope that is closed

`case_29`: New York's scope cap is `$0`; Mexico City is ineligible. The highest verified-publish
count in the whole archive (27, Mexico City) is therefore irrelevant: *"Mexico City is out of scope
even with 27 verified publishes."*

**Handling:** rank and cap are applied together. A record that is impressive but unreachable cannot
be funded.

### A delivery from an inactive archive

`case_15`: *"A historic area B delivery looks stronger, and area A still shows eligible audiences."*
The archive audience is ineligible and area A has a zero cap.

**Handling:** eligibility is checked before any ranking, so a stronger-looking ineligible delivery
never wins.

### Multiple rows for the same delivery and metric

Both `outcome_reports` and `secondary_reports` allow several rows per `(delivery, event)` /
`(delivery, metric)` with different `reported_on` — one pending, one settled.

**Handling:** after the cutoff filter, exactly one row per `(delivery, event)` / `(delivery, metric)`
remains. The pooler asserts that invariant rather than summing duplicates.

## 12.4 The 14 comparison with 3 arms

`ab_tests` contains 14 comparisons with three arms. The output schema allows a list of arms, so the
aggregator must not assume two.

**Handling:** `pool_arms` returns every arm; the `finding` covers all of them; `arms` lists all arm
IDs.

## 12.5 Missing and broken media

| Problem | Count | Handling |
| --- | --- | --- |
| `media_path` empty (text-only ad) | 8 ads | Use `ad_copy` + `cta` as the creative evidence; no image reference |
| Referenced file missing on disk | 3 | Fall back to copy/CTA; note the gap in the trace; never cite a file that cannot be opened |
| File present but never referenced | 11 | Irrelevant; no action |
| `.mp4` with no segment rows | possible | Cannot cite a timestamp; fall back to a copy-level recommendation |

## 12.6 LLM failures

| Failure | Detection | Handling |
| --- | --- | --- |
| Non-JSON or off-schema response | Schema check | One retry with a stricter instruction, then a rule-based fallback |
| Hallucinated source ID | ID must exist in the store | Drop the ID, re-render the evidence list from the computed set |
| Hallucinated timestamp | Substring match against real segment bounds | Reject the creative entry, fall back to the best segment by CTA-per-100 |
| Number in the rationale not in the computed set | Numeral cross-check | Replace the rationale with the deterministic template |
| Model unreachable | Client error | Rule-based parser + template rationale; the run completes |
| Rate limit / timeout | Client error | Retry with backoff, then fallback; the batch never stalls on one case |

**Invariant:** a malformed model response can never produce an invalid row. The worst case is less
specific prose, and the validator still enforces the schema, the budget, and the caps.

## 12.7 Batch-level failures

| Failure | Handling |
| --- | --- |
| One case throws | Caught per case; a conservative hold plan is emitted; the run continues |
| The CSV writer hits a value that cannot be serialized | The row is rejected by the validator before writing; `NaN`/`inf` are rejected outright |
| The output file is written partially | The writer assembles all rows in memory, writes once, then verifies the row count and re-reads the file |
| A request has no eligible scope | `allocations_json = []`, full budget unallocated, reason recorded |

## 12.8 Invariants asserted on every row

```text
I1  sum(allocations) + unallocated == budget                      (within 0.01)
I2  every allocation > 0
I3  every allocation <= effective_cap(scope, ad)
I4  every allocated scope.eligible == 1 and belongs to the case
I5  every allocated ad.campaign_id == request.campaign_id and ad_source == 'campaign'
I6  every funded candidate has meets_limit == True
I7  every funded candidate has confirmed primary and secondary
I8  every evidence source_id resolves
I9  every cited report row has reported_on <= as_of
I10 every _json cell is a JSON array of objects
I11 no NaN, Infinity, or empty-string numerics
```

Violating any of these produces a hold plan plus a trace failure, never a malformed row.
