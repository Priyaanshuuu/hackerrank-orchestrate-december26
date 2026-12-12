# 05 — Request Classification

The 500 requests are not one problem. This doc sorts them by the decision they require and flags the
hard ones. Counts are `[verified]` unless marked.

## 5.1 Distribution across all 500 requests `[verified]`

| Signal | Count |
| --- | --- |
| Question mentions an A/B test, comparison, or experiment | 214 |
| Question mentions creative, copy, caption, headline, image, or still | 262 |
| Question mentions video, timestamp, opening, cut, playback, or segment | 50 |
| Question mentions a cap, top-up, maximum, or remaining capacity | 77 |
| Question asks to split, allocate, divide, distribute, or book | 102 |
| Question mentions a peer, competitor, or an overseas scope | 19 |
| Question mentions a pending result or a report arriving later | 7 (explicit) |
| Question mentions another market or moving a creative | 16 |
| Question mentions language | 4 (only 2 non-empty; `case_388`, `case_455`) |
| Question asks for an arm cost, fee, or deadline feasibility | 57 |

Objective mix: `cost_per_outcome` 418, `net_value` 52, `max_confirmed_outcomes` 30.
Secondary operator mix: `<=` 490, `>=` 10.

## 5.2 The ten categories

### C1 — Budget allocation under caps *(majority)*

Pick the eligible ad and placement, split the money, respect ceilings.

Example `case_31`: `ad_139` in Northeast ($79, scope cap) and West Coast ($72, scope cap $79) =
$151 of a $151 budget, unallocated $0.

**Difficulty:** low–medium. The cap arithmetic is trivial; picking the right ad is not.

### C2 — Secondary-limit gate *(applies to every row)*

The secondary metric is a hard filter, not a tiebreaker. A cheaper ad that breaches the limit loses.

| Case | Cheaper candidate | Outcome |
| --- | --- | --- |
| `case_03` | `ad_08` Chicago, 19 units | 4 late of 23 = 17.39% > 6% -> rejected; `ad_06` at 4.17% funded |
| `case_13` | `ad_57` Northeast | 5 of 20 = 25% > 15% -> rejected; West Coast pending -> **all $200 held** |
| `case_11` | `ad_48` Northeast | 20 of 25 = 80% < 92% floor -> rejected; `ad_47` at 93.75% funded |
| `case_25` | — | Exactly at floor (47/50 = 94%) **passes**; the reviewer was wrong |

**Difficulty:** medium. The operator must be read correctly (`>=` floors invert the logic), and a
value exactly at the limit passes.

### C3 — Cross-market / creative-travel eligibility *(hard)*

An ad can be excellent in its home market and ineligible elsewhere, signalled by
`ad_limits.max_spend_usd = 0` with a `reason`.

- `case_17` — "Ad_71 names that parlour and has a zero spend cap in Parbhani."
- `case_29` — "Mexico City is out of scope even with 27 verified publishes."
- `case_15` — "area A has a zero spend cap."

**Difficulty:** high for a generic agent, because the *evidence* for ineligibility is a limit row,
not an obvious flag on the ad.

### C4 — Completed A/B interpretation

98 cases have a comparison in scope. The agent must use **both arms**, report changed vs held-fixed,
and say whether the result changes the recommendation.

`case_32` is the clearest: the oolong still beat matcha, but *"The test also changed flavor, so cup
count needs its own test."* The finding must not credit cup framing when flavor also changed —
exactly the rule in `problem_statement.md`: *"Give a specific element credit only when the
comparison isolates it."*

**Difficulty:** medium–high. Requires isolating what actually varied.

### C5 — Proposed test with cost and timing *(hard)*

When the request gives prices, the estimate must include both arms plus one-time fees, and be
compared against the budget left after the rollout.

`case_636` vs `case_637` are the cleanest pair — identical setup, different framing:
- `case_636`: rollout $90, remaining $60, test costs $50 -> `fits_budget: true`.
- `case_637`: rollout $120, remaining $30, test costs $50 -> `fits_budget: false`, rationale
  "Defer the test because its two arms cost $20 more than the balance after rollout."

Fields required per `dataset/output_json.md`: `estimated_cost_usd`, `available_for_test_usd`,
`fits_budget`, plus `fits_deadline` **only** when the request gives a deadline for the test result.

**Difficulty:** high. Requires correctly sequencing rollout-before-test and reading the
`unallocated_budget_usd` as the test budget.

### C6 — Video / opening-shot creative *(hard)*

~50 requests mention video. The evidence is `video_segment_metrics`: CTA clicks per 100 playbacks
at a segment start, plus the segment bounds in `mm:ss` format.

`case_34`: the current opening (0-3 s) yields 7 CTA clicks over 980 starts (0.71 per 100); the
pickup-time selector (4-7.8 s) yields 29 over 549 (5.28 per 100). The recommendation is to open on
the selector, with `reference: "00:04–00:07.8"`.

**Difficulty:** high. Needs the ms-to-`mm:ss` conversion, the rate per 100, and the insight that a
late high-engagement segment should move to the front.

### C7 — Peer / competitor benchmark *(hard — a deliberate trap)*

~19 requests cite a peer delivery explicitly, e.g. `case_68`: *"Use delivery_1977 as the reference
extract for this review."*

The peer delivery is real:

```text
delivery_1977  scope_1091  2026-09-16  42723 imp  972 clk  $603.54  ad_95 (New Balance)
  outcome: engagement_interaction 1269 (funnel) | verified_in_store_footwear_sale 72 (outcome)
```

But the client's success event is `retained_eligible_air_monarch_iv_order` and the peer's is
`verified_in_store_footwear_sale` — **not the same goal, not the same audience, not the same window**.
`problem_statement.md` permits a peer benchmark *"only when the goal, audience, and measurement window
are comparable."* Here they are not.

Correct behavior: quote the peer extract, state it cannot set a fair benchmark, and propose a test
that holds the client's audience, offer, and measurement fixed. `case_33` does this.

**Difficulty:** high. The tempting wrong answer is to compare the numbers directly.

### C8 — Stress / sensitivity sub-questions

The request asks what happens under one more failure. Six explicit instances plus more implicit.

- `case_08` — "counting one additional return in the same cohort": 1/16 = 6.25% passes the 9% limit;
  2/16 = 12.50% fails.
- `case_25` — "if one of the currently verified projects failed review with the cohort size held
  fixed": 47/50 = 94% passes; 46/50 = 92% fails.
- `case_28` — "would a second substitution inside the same reviewed sample still meet the limit":
  2/21 = 9.52% > 9%.

**Difficulty:** medium. The arithmetic is simple, but the denominator must be held fixed and the
comparison must be stated numerically.

### C9 — Normalization sub-questions

The client wants a normalized rate, not the raw metric.

- `case_05` — "claims per $100 of observed ad spend": West Midlands 41.51 vs London 28.57.
- `case_20` — "the share of that ad's observed order starts that reached delivery": Hyderabad
  20/37 vs Pune 18/52.
- `case_07` — "the combined historical household count for the booked ads and the transfer failure
  rate across their reviewed cohorts": 26 households, 2 failures in 28 reviews combined.
- `case_21` — "the percentage-point cushion for each": 4.12 points and 4.44 points.

**Difficulty:** medium. Pooling across deliveries is required in some of these.

### C10 — New creative brief

Five explicit instances. The output is a brief the client could hand to a designer: the image or
video scene, the headline or copy, and the call to action.

- `case_275` — "The Renault dealer group needs a brief for one new still-image ad for Greater
  London … Review Renault's existing ads and Ford Pro UK's creative."
- `case_636` — replace the second sentence of `ad_139`'s copy with a specific expected-output check.

**Difficulty:** medium–high. Needs genuine creative judgment plus a citation of the detail that
inspired it.

## 5.3 Category distribution by campaign

Every campaign has 14-20 requests spanning several categories. `[verified]`

| Campaign | Requests | Notes |
| --- | --- | --- |
| campaign_02 (Target) | 20 | Largest campaign_02 also has 20 |
| campaign_11 (Barnes & Noble) | 20 | `net_value` objective |
| campaign_26 (Bose) | 20 | `net_value` objective |
| campaign_15 (Red Bull) | 18 | Multi-allocation (3 rows) |
| campaign_16 (Amul) | 18 | Creative-travel trap |
| campaign_19 (Flipkart) | 18 | Peer benchmark + language rows |
| campaign_23 (Stripe) | 18 | Zero-vs-blank reporting states |
| All other 23 campaigns | 16 each | |

## 5.4 Special structural cases

| Case | Why it is unusual |
| --- | --- |
| `case_13` | **Zero allocations.** All $200 held. The whole budget is unallocated. |
| `case_34` | `budget_usd = 0`. Plan only: a proposed test, no rollout. |
| `case_32`, `case_33`, `case_35` | Small budgets ($40, $50, $70) with narrow asks. |
| `case_636`, `case_637` | Same campaign, same `as_of`, near-identical questions — one fits the test in budget, one does not. |
| `case_17`, `case_29`, `case_15` | Zero-cap hard stops requiring a stated reason. |
| `case_22`, `case_23` | The volume leader must be rejected for the actual objective. |
| `case_02` | The client quotes a number from an **ineligible** audience; the answer must say the city name alone is wrong. |
| `case_24` | Distinguishes a measured zero from a missing value — `0` vs `null`. |
| `case_31` | Pools two markets and answers "which booking could still expand". |

## 5.5 Handling strategy per category

| Category | Handling |
| --- | --- |
| C1 | Deterministic rank-and-fill, capped. |
| C2 | Deterministic gate before ranking. Never LLM. |
| C3 | Deterministic cap check + quote the `reason`. |
| C4 | Deterministic arm aggregation; LLM only for the `finding` prose, seeded with the computed numbers. |
| C5 | Deterministic cost/fits computation; LLM for arms and `decision_rule` prose. |
| C6 | Deterministic rate-per-100 and timestamp formatting; LLM/vision for the visual claim. |
| C7 | Deterministic comparability check; LLM prose must state non-comparability. |
| C8 | Deterministic stress arithmetic. |
| C9 | Deterministic normalization. |
| C10 | LLM/vision creative authoring, seeded with cited ad copy and segment data. |

**The pattern:** the *computation* is uniform across all ten categories; only the *presentation* is
category-specific. That is why one deterministic core with a thin per-category presentation layer is
the right design, not ten separate agents.
