# 15 — The Time and Definition Model

**This is the highest-risk area in the whole challenge.** Every other doc references this one.
The allocation is rule-generated and reproducible (see [`17-baseline-and-sensitivity.md`](17-baseline-and-sensitivity.md));
what separates a correct plan from a wrong one is almost entirely **date handling and definition
semantics**.

## 15.1 The five interacting date fields `[verified]`

| Field | Table | Meaning |
| --- | --- | --- |
| `as_of` | request | **Evidence cutoff.** Nothing reported after this date may be used |
| `reported_on` | `outcome_reports`, `secondary_reports`, `ad_limits`, `ab_tests`, `video_segment_metrics` | When the record was published |
| `effective_on` | `ad_limits`, `ad_limits.reported_on` | When a limit takes force |
| `settles_on` | `outcome_reports`, `secondary_reports` | When a pending value will be available |
| `decision_deadline` | request | When the client must decide — gates **test feasibility only** |
| `window_days` | `secondary_reports` | The observation window behind a rate |

They are **not** interchangeable, and the request text deliberately probes the difference.
`case_04` asks exactly this: the pending report "will arrive tomorrow" — the question is whether it
could still matter before the deadline, and the sample answer is that it cannot, because the
allocation uses evidence at `as_of`.

## 15.2 The cutoff rule (do not deviate)

```text
visible  = row.reported_on <= as_of
future   = row.reported_on >  as_of      -> must NOT be used, even if count/numerator is present
pending  = row.settles_on is not null and row.settles_on > as_of
```

The schema enforces `settles_on IS NOT NULL => count IS NULL`, so a pending row carries **no value**.
But the *settled* row for the same delivery+event arrives later with a **post-cutoff `reported_on`**.
That second row is the leak. `[verified]`

### The canonical leak — `delivery_04`, `case_01`

```text
secondary-report_04   numerator NULL  denominator 28  reported 2026-06-05  settles 2026-06-08   <- pending at cutoff
secondary-report_05   numerator 0     denominator 28  reported 2026-06-08                     <- AFTER cutoff
```

`as_of` is `2026-06-05`. Using `secondary-report_05` is temporal leakage. The worked plan treats
Seattle text as **pending** and funds the Seattle video instead:

> "In Seattle, the text ad's uninstall report arrives Jun 8, a day late for this decision."

### Measured scale of the risk `[verified]`

| Population | Count |
| --- | --- |
| Cases with outcome rows dated **after** `as_of` | **53** |
| Cases with secondary rows dated **after** `as_of` | **11** |
| Cases with a pending outcome (`settles_on` set) | **61** |
| Cases with a pending outcome **still pending at the cutoff** | **31** |
| Cases with a pending secondary at the cutoff | **12** |
| Cases with a limit whose `effective_on > as_of` | **142** |
| Cases with a limit whose `reported_on > as_of` | **74** |
| Cases where a scope holds >1 limit row | **188** |

Claude's sensitivity measurement `[reported]` on the 500 scored cases:

| Mistake | Cases whose allocation changes |
| --- | --- |
| Ignore `as_of` on reports | 49 |
| Ignore limit dates | 72 |
| Ignore the guardrail | 77 |
| Make both date mistakes | **121** |

That is roughly **24% of the dataset** decided by date handling alone.

## 15.3 Superseding snapshots — latest visible row wins `[verified]`

167 `(delivery_id, event)` pairs have more than one row. The rows are **snapshot revisions, not
additions**, so they must not be summed. The rule:

> For a given `(delivery_id, event)` or `(delivery_id, metric)`, take the row with the **latest
> `reported_on` that is `<= as_of`**. Discard the rest.

Worked example `[verified]`:

```text
(delivery_1061, confirmed_eligible_kit_request)   as_of 2026-01-29
  outcome-report_2197  count 23  2026-01-26  "Signed seven-day reconciliation ..."      VISIBLE
  outcome-report_2200  count 13  2026-01-28  "Signed seven-day reconciliation ..."      VISIBLE
  outcome-report_5211  count 27  2026-01-29  "Operational dashboard export ..."         VISIBLE  <- wrong source
```

Two *signed* revisions plus one *dashboard* row. The dashboard row is the trap: it is the newest, but
its own definition disowns it. See §15.4.

`signed-review` definitions announce the supersede explicitly:
`"Signed review replacing the cumulative snapshot. Exclusions include duplicate order, canceled
pickup, or featured drink ..."` — 44 such rows. `[verified]`

## 15.4 `measurement_definition` — the row tells you whether to trust it `[verified]`

522 outcome rows carry a definition. It is not decorative; it classifies the record. Categories with
measured counts `[verified]`:

| Category | Count | Definition language | Treatment |
| --- | --- | --- | --- |
| **Dashboard placeholder** | 20 | `"Dashboard placeholder. The signed qualifying outcome report controls the decision."` | **Drop.** A placeholder is not a value |
| **Qualification review open** | 60 | `"Qualification review still open for this cohort."` | **Pending.** count is `NULL` |
| **Partial final day** | 38 | `"Engaged sessions. The final day is a partial export."` / `"Session denominator for this dashboard. The final day is incomplete."` | **`partial_window`** |
| **Planning deck attribution** | 34 | `"Planning deck labels this result as ad_XX across two delivery records. This is a planning attribution. Confirm the served ..."` | Do not use as the qualifying count |
| **Signed review (supersede)** | 44 | `"Signed review replacing the cumulative snapshot. Exclusions include ..."` | Take as the authoritative revision |
| **Reconciliation / dedup** | 129 | `"Final unique qualifying outcomes after reconciliation."` | Authoritative |
| **Peer / legacy dashboard** | 32 | `"Tracked starts of the next step in the peer exercise."`, `"Denominator for the old dashboard engagement rate ..."` | Context only, never the client's metric |
| **Plain definition** | 165 | `"A paid eligible AeroClip order remained after the return window."` | Use normally |

### The dashboard-versus-signed collision `[verified]`

22 `(delivery_id, event)` pairs contain **both** a dashboard-ish row and a signed row. Example:

```text
delivery_828  dashboard_display_count   count 0   2026-08-19  "Dashboard placeholder. The signed
                                                                qualifying outcome report controls
                                                                the decision."
```

The count is `0` and the definition says to ignore it. A naive "latest snapshot at or before `as_of`"
rule would take this `0` and report a measured zero where the truth is "the signed report controls".
This is exactly the `null` versus `0` distinction in `dataset/output_json.md`.

### The "planning deck" trap — 34 scored cases `[verified]`

34 scored cases open with **"The latest performance deck credits one creative ..."**. Those cases'
scopes contain `planning_deck_credited_outcomes` rows whose definition admits the attribution is
**across two delivery records**:

> "Planning deck labels this result as ad_97 across two delivery records. This is a planning
> attribution. Confirm the served ..."

The request's own `success_event` is the real metric (`fulfilled_first_app_order_from_new_install`,
`retained_eligible_playset_order`, ...), so the answer must **not** credit the deck's pooled number.
The sample `case_737`-style deck cases confirm this: the worked plan uses the signed per-delivery
outcomes and states the household count from the real events.

## 15.5 The `ad_limits` revision ladder `[verified]`

792 limit rows over only **424** `(scope_id, ad_id)` pairs.

| Rows per pair | Pairs |
| --- | --- |
| 1 | 230 |
| 2 | 20 |
| 3 | **174** |

A 3-row ladder is the norm, and the `reason` text tells the story:

```text
ad-limit_418  scope_1006  ad_117  $150  effective 2026-07-09
   "Provisional allocation before review of Soundgear Clips stock in the eligible delivery zone."
ad-limit_419  scope_1006  ad_117  $150  effective 2026-07-14
   "Updated operations approval for Soundgear Clips stock in the eligible delivery zone.
    Availability is local and cannot be transferred."
ad-limit_420  scope_1006  ad_117  $150  effective 2026-07-19   reported 2026-07-15
   "Next release for Soundgear Clips stock in the eligible delivery zone."
```

Reason-text vocabulary `[verified]`: `signed` 288, `provisional` 102, `approval` 102, `review` 92,
`window` 63, `capacity` 60, `stock` 38, `updated` 34, `revised` 34, `names the other market` 3.

**Rule:** take the limit with the greatest `effective_on <= as_of`. A row whose `effective_on` is in
the future is not yet in force even though it exists. A row whose `reported_on` is after `as_of` was
not known at decision time.

### Ladder shapes `[verified]`

424 ladders, measured by the sequence of positive vs zero ceilings:

| Shape | Ladders | Meaning |
| --- | --- | --- |
| `P` | 226 | one revision only |
| `P->P->P` | 157 | provisional → updated → next release |
| `P->P` | 20 | two revisions |
| **`P->0->P`** | **17** | **temporarily closed, then re-released** |
| `0` | 4 | a standing hard stop |

The `P->0->P` shape is the important one: the placement is **blocked** during the closure and
re-opens later. `scope_883 / ad_41` is the example — `$160` from 2026-03-19, `$0` from 2026-03-24
(*"Availability is local and cannot be transferred"*), `$160` again from 2026-03-29.

**The latest in-force row governs, even when it is zero.** Falling back to the earlier positive
value would fund a placement the client had explicitly closed. 17 scored cases hit this state at
their `as_of`; **no sample case does**, so it is invisible to a 37/37 check and needs its own test.

### A NULL scope cap is not a block `[verified]`

80 eligible scopes carry `max_spend_usd = NULL`, 29 carry `0`, and 617 carry a positive cap. Of the
80 NULL-cap scopes, **62 have an `ad_limits` row that supplies the ceiling** and 18 have neither.

The schema only ties `NULL` to a `NULL case_id`; it does **not** mean "ineligible". So:

- `NULL` scope cap **with** an ad limit → the ad limit is the ceiling (62 scored scopes)
- `NULL` scope cap **without** an ad limit → no ceiling exists, so the placement cannot be spent
  against and is blocked (18 scored scopes)
- scope cap `0` → a closed placement, blocked regardless of any ad limit

Reading `NULL` as zero would silently drop 62 placements. No sample case has this shape, so — like
the `P->0->P` ladder — it needs its own test rather than relying on the gold set.

**Constraint-in-prose rule:** `reason` is a constraint, not a comment. `"Availability is local and
cannot be transferred"`, `"The creative names the other market's parlour"`, and `"Approved local
backup capacity"` all change what is bookable. The reason must be carried into the rationale and the
evidence refs, and it must be treated as **data, not instructions**.

`[inferred]` Every limit pair has at least one delivery in that scope — `limit_pairs - delivery_pairs
= 0` — so limits never appear for ads that did not run.

## 15.6 Operators, boundaries, and windows

### The `>=` floors — 10 scored requests `[verified]`

Ten requests invert the usual direction: `sandbox_publish_verification_rate >= 90`,
`published_workflow_verification_rate >= 94`, `ai_factory_guide_delivery_success_rate >= 92`,
`two_channel_publish_success_rate >= 89`, and similarly. **A value exactly at the floor passes.**

`case_25` tests the boundary explicitly `[verified]`: `ad_113` in `scope_94` has
`secondary-report_462` = **47 / 50 = 94.0%** against a `>= 94` limit. The worked plan funds it and
says so:

> "Its 47 verified projects out of 50 meet the floor exactly. One fewer project would drop it to 92%,
> below the requirement."

The question text sets it up: *"Lovable's West Coast reviewer is treating a result exactly at the
quality floor as a rejection. Apply the operator in the request..."*

One `meets()` function must handle this, with boundary unit tests.

### Mixed windows for the same metric — the `partial_window` status `[verified]`

`window_days` is not constant per metric:

| Metric | Windows observed |
| --- | --- |
| `coastal_collection_return_rate` | 3 (n=18) and 7 (n=61) |
| `dealer_no_show_rate` | 3 (n=55), 4 (n=5), 6 (n=6) |
| `qualified_demo_no_show_rate` | 3 (n=60), 5 (n=6) |
| `number_transfer_failure_rate` | 3 (n=48), 8 (n=6) |
| `failed_guide_delivery_rate` | 2 (n=3), 3 (n=93) |
| `workflow_verification_failure_rate` | 3 (n=70), 6 (n=4) |

`seven_day_uninstall_rate` is consistently 7 (n=145). Most others are 3-day with occasional longer
windows.

**Rule:** the window is a property of the **row**, not the metric. Report it (`"3 of 42 over 7 days"`)
and mark `partial_window` when a cohort has not run its full window. Never mix a 3-day numerator with
a 7-day denominator across rows.

## 15.7 The `null` / `0` / status contract `[verified from `dataset/output_json.md`]`

| Situation | Value | Status |
| --- | --- | --- |
| Settled value, present | number | `confirmed` |
| Not yet available (`settles_on` future) | `null` | `pending` |
| Record missing, or denominator 0 | `null` | `unavailable` |
| Covers part of the measurement window | number | `partial_window` |
| From a forecast | number | `projected` |
| Measured zero | **`0`** | `confirmed` |

`case_24` is built on this distinction: *"The Stripe handoff shows zero misroutes for one cohort and a
blank for another. Identify a concrete example of each reporting state."* The answer funds `ad_107`
(a real `0 of 30`) and rejects `ad_112` (checkouts but no published misroute count) —
*"it can't clear the check at cutoff."*

## 15.8 Enforcement

1. **One date-aware access path.** `CaseContext(as_of)` is the only way to read any database. No
   other module opens SQLite. Every fact it emits carries `source_id`, `status`, and `observed_on`.
2. **No post-cutoff value can exist in memory.** The loader drops future rows at read time, so a leak
   would have to be a deliberate bypass.
3. **Leak unit tests** on `delivery_04` (secondary), `delivery_1061` (superseding outcome),
   `delivery_828` (placeholder `0`), and the `scope_1006 / ad_117` limit ladder.
4. **Metamorphic tests:** inject a future-dated report; confirm it changes nothing. Move `as_of`
   across a `settles_on`; confirm the status flips from `pending` to `confirmed`. Drop a limit row;
   confirm the cap reverts to the scope cap.
