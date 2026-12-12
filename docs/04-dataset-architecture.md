# 04 — Dataset Architecture

How the eight data sources connect, and what each one is for. `[verified]` throughout.

## 4.1 The join graph

```text
marketing_requests.csv
  ├── case_id ──────► case_scopes.case_id ──► scope_id ──┬──► case_scopes.max_spend_usd  (market cap)
  │                          │                          │
  │                          │                          ├──► delivery_report.scope_id
  │                          │                          │      └──► delivery_id ──┬──► outcome_reports
  │                          │                          │                          ├──► secondary_reports
  │                          │                          │                          ├──► video_segment_metrics
  │                          │                          │                          └──► ab_tests
  │                          │                          └──► ad_limits(scope_id, ad_id)
  │                          │
  └── campaign_id ───► ads.campaign_id ──► ad_id ────────┘
                             │
                             └──► media_path ──► media/<brand>/<file> (.jpg | .mp4)

campaign_briefs/<brand>.md  ──► declared Campaign ID ──► goal, primary metric, testing allowance
```

### Keys at each hop

| Hop | Key | Cardinality |
| --- | --- | --- |
| request -> scopes | `case_id` | 1 case -> 1-4 scopes |
| scope -> deliveries | `scope_id` | 1 scope -> 1-16 deliveries |
| delivery -> reports | `delivery_id` | 1 delivery -> 1-2 outcome reports, 0-2 secondary reports, 0-N video segments |
| delivery -> comparison | `delivery_id` | 0 or 1 arm of 1 comparison |
| campaign -> ads | `campaign_id` | 1 campaign -> 6-9 ads |
| scope + ad -> cap | (`scope_id`, `ad_id`) | 0 or 1 ad limit row |

### Worked example — `case_01` (Starbucks) `[verified]`

```text
case_01  as_of 2026-06-05  budget 180  objective cost_per_outcome  secondary seven_day_uninstall_rate <= 10

scopes for case_01:
  scope_29  Seattle  eligible=1  max_spend_usd 110
  scope_110 Boston   eligible=1  max_spend_usd 70

deliveries:
  delivery_01  scope_110  2026-05-26  6400 imp  168 clk  $72  ad_13 (video)
  delivery_02  scope_110  2026-05-26  6400 imp  132 clk  $72  ad_12 (text)
  delivery_03  scope_29   2026-05-27  7550 imp  193 clk  $90  ad_13 (video)
  delivery_04  scope_29   2026-05-31  7430 imp  151 clk  $90  ad_12 (text)

outcome_reports (all reported_on <= as_of):
  delivery_01  attributed_new_install 25 | first_fulfilled_attributed_app_order 12
  delivery_02  attributed_new_install 25 | first_fulfilled_attributed_app_order  8
  delivery_03  attributed_new_install 30 | first_fulfilled_attributed_app_order 15
  delivery_04  attributed_new_install 28 | first_fulfilled_attributed_app_order  9

secondary_reports:
  delivery_01  seven_day_uninstall_rate  3/25   reported 2026-06-03
  delivery_02  seven_day_uninstall_rate  1/25   reported 2026-06-03
  delivery_03  seven_day_uninstall_rate  1/30   reported 2026-06-04
  delivery_04  seven_day_uninstall_rate  NULL/28 reported 2026-06-05 settles 2026-06-08   <-- PENDING
  delivery_04  seven_day_uninstall_rate  0/28   reported 2026-06-08                     <-- AFTER CUTOFF

ad_limits:
  ad-limit_01  scope_110  ad_12  max_spend 55   "Boston operations cleared up to $55 ..."
  (none for scope_29)

ab_tests:
  ab-test_01  arm_01 -> delivery_01   (control,  video attached)
  ab-test_01  arm_02 -> delivery_02   (treatment, text only)

video_segment_metrics for delivery_03:
  video-segment_01   0-3000 ms    1180 starts -> 690 end,  14 CTA clicks
  video-segment_02   3000-4000 ms  690 starts -> 580 end,  36 CTA clicks   <-- the phone shot
  video-segment_471  4000-7800 ms  580 starts -> 431 end,  15 CTA clicks
  video-segment_472  7800-10005ms 431 starts -> 375 end,   8 CTA clicks
```

The worked answer: Boston video costs $72/12 = $6.00 but uninstalls are 3/25 = 12% > 10% (fail);
Boston text costs $72/8 = $9.00 with 1/25 = 4% (pass), capped at $55 by `ad-limit_01`; Seattle video
costs $90/15 = $6.00 with 1/30 = 3.33% (pass) and the scope cap is $110; Seattle text is $90/9 =
$10.00 but its uninstall report is pending, so it cannot be judged today. Allocation: `ad_12`/Boston
$55 + `ad_13`/Seattle $110 = $165, leaving $15 unallocated. `[verified]`

This single case exercises: two candidate ads, two eligible scopes, one ad-level cap, one scope-level
cap, one pending secondary report, one completed A/B test, four video segments, and an exact budget
reconciliation.

## 4.2 Data-source map

### `case_scopes.sqlite` — the eligibility gate and market cap

| Column | Use |
| --- | --- |
| `eligible` | 1 = bookable, 0 = must never be funded |
| `max_spend_usd` | Per-scope spend ceiling. `NULL` on ineligible scopes; `0` means the scope is closed |
| `country`, `region` | Market identity — the request usually names a market in words |
| `audience` | Matching audience text to the request's "approved market" language |
| `platform`, `channel`, `device`, `os`, `language`, `age_band` | Delivery dimensions. Only 4 scored requests mention language |

### `ad_limits.sqlite` — per-ad ceilings and hard stops

| Situation | Meaning |
| --- | --- |
| `max_spend_usd = 55` | That ad may take at most $55 in that scope (Boston text) |
| `max_spend_usd = 0` | **Blocked.** The `reason` field says why — usually "The creative names the other market's parlour." |
| `remaining_capacity` | Integer stock/capacity cap on 18 rows (e.g. JBL Florida stock) |
| `effective_on` / `reported_on` | Check the limit is in force at the decision date |
| `reason` | Quotiable explanation for the rationale and evidence refs |

Only 255 of 537 cases have any ad limit row, so **the absence of an ad limit is not permission to
ignore scope caps.**

### `ads.sqlite` — creative identity and content

| Column | Use |
| --- | --- |
| `ad_copy` | The headline/caption. A copy change can be the creative recommendation (see `case_636`) |
| `cta` | The button label. Part of the creative; held fixed in most A/B designs |
| `media_path` | Points at the jpg/mp4. 8 ads are text-only (empty path) |
| `ad_source` | `campaign` = the client's own; `peer` = a competitor's. **Peers must never be funded.** |
| `brand` | Useful for spotting a peer creative that travels between markets |

### `delivery_report.sqlite` — spend and engagement denominators

`spend_usd` is the numerator base for every cost metric. `impressions`, `clicks`, `interactions`,
and `video_starts` are the funnel context and the denominators for rates like CTA clicks per 100
playbacks. **Never treat clicks or impressions as outcomes.**

### `outcome_reports.sqlite` — the qualifying outcome

| Pattern | Meaning |
| --- | --- |
| `stage = 'outcome'` | The qualifying outcome. Count these, keyed by the request's `success_event` |
| `stage = 'funnel'` | Context only (installs, starts, clicks). Used to explain, never to score |
| `count IS NULL` + `settles_on` | Pending at the cutoff. Schema-enforced |
| `measurement_definition` | Occasionally present; quote it when the request disputes the definition |

### `secondary_reports.sqlite` — the protected metric

| Pattern | Meaning |
| --- | --- |
| `numerator/denominator` | The rate. `100 * num / den`, rounded to 2 dp in the samples |
| `numerator IS NULL` + `settles_on` | Pending — `meets_limit` must be `null` and the candidate cannot be funded |
| `window_days` | The observation window. Cite it: "3 of 42 over 7 days" |
| `metric` name | Must match the request's `secondary_metric`. All 39 request metric names exist in this table |

### `ab_tests.sqlite` — completed comparisons

`changed_element` names what differed ("The attachment changed from video to text only"), and
`held_fixed` names what did not ("Both arms shared copy, CTA label, offer, audience, placement,
delivery dates, and total arm spend"). Those map directly onto the `varied` and `held_fixed` arrays.
`assignment_method` explains the randomization. 14 comparisons have 3 arms — handle arm counts > 2.

### `video_segment_metrics.sqlite` — opening-shot evidence

The key metric for creative tests is **CTA clicks per 100 playbacks at a segment start**:

```text
delivery_03 segment 3000-4000 ms:  690 starts, 36 CTA clicks -> 5.22 per 100
delivery_03 segment 0-3000 ms:     1180 starts, 14 CTA clicks -> 1.19 per 100
```

`case_34` uses exactly this comparison, and the worked rationale cites "5.28 per 100, versus 0.71 in
the opening" — the precise numbers come from the same table with a different delivery cohort.

### `campaign_briefs/` — goal, primary metric, testing allowance

The brief supplies the **qualifying-outcome definition** the request restates in its own words, plus
the campaign's testing allowance (always ~50% of the campaign budget) — needed to sanity-check a
proposed test's cost.

## 4.3 Cross-source rules the implementation must enforce

| Rule | Why |
| --- | --- |
| `reported_on <= as_of` for every outcome and secondary row | Prevents temporal leakage; the settled value of a pending report is published *after* the cutoff |
| `scope.eligible == 1` for any funded scope | The main eligibility gate |
| `allocation <= min(scope.max_spend_usd, ad_limit.max_spend_usd)` | Two independent ceilings |
| `ad_id` must belong to the request's `campaign_id` | A peer or foreign-campaign ad is never fundable |
| `sum(alloc) + unallocated == budget_usd` | Exact reconciliation |
| Secondary status must be `confirmed` before funding | A pending limit cannot be assumed to pass |
| Peer rows must never appear in `allocations_json` | `ad_source = 'peer'` is disqualifying |
| A candidate with zero qualifying outcomes has no cost per outcome | Report spend and zero outcomes, leave the ratio blank (AT&T brief) |
