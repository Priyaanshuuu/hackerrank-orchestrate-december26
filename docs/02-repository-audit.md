# 02 — Repository Audit

Every file, schema, and structural fact that constrains the implementation. `[verified]` throughout
unless marked otherwise.

## 2.1 Documentation files

| Path | Role | Read when |
| --- | --- | --- |
| `problem_statement.md` | The task contract — outputs, A/B guidance, creative-matching rules | Before designing output schemas |
| `README.md` | Quick start, dataset tour, output format, packaging commands | Before packaging |
| `SUBMISSION.md` | Exact rules for `code.zip`, `output.csv`, `chat_transcript.zip` | Before packaging |
| `AGENTS.md` | Per-turn `log.txt` transcript format; pre-run checks | Every turn, while developing |
| `agent_trace_instructions.md` | How to export OpenCode/Codex/Claude sessions to `agent-trace.zip` | Before building `chat_transcript.zip` |

## 2.2 Code stubs — all empty `[verified]`

```text
code/
├── main.py                      0 bytes
└── evaluation/
    ├── main.py                  0 bytes
    ├── evaluation.md            0 bytes
    └── usage_report.md          0 bytes
```

`README.md` instructs: build the agent and evaluator in `code/`, generate `output.csv` at the repo
root by running the solution, and include the two evaluation reports inside `code.zip` at
`evaluation/evaluation.md` and `evaluation/usage_report.md`.

## 2.3 Git state `[verified]`

- Single branch `main`; history is dataset and documentation chore commits only.
- **There is no `.gitignore`** (removed in commit `20b20e6`).
  Consequence: generated `output.csv`, `code.zip`, `chat_transcript.zip`, `agent-trace/`, `log.txt`,
  and `__pycache__/` would all show up as untracked noise and risk accidental commits.
- **No grader or evaluation script ships in the repo.** `[verified]` The only oracle is the 37 worked
  plans in `dataset/sample_output.csv`. The evaluator and its oracle are therefore first-class build
  items, not something to be discovered.

## 2.4 Dataset inventory `[verified]`

### CSV files

| File | Rows | Notes |
| --- | --- | --- |
| `marketing_requests.csv` | 500 | Scored requests, `case_36` … `case_643`. Distinct `case_id` count = 500. |
| `sample_marketing_requests.csv` | 37 | Development requests, `case_01` … `case_637`. **Zero overlap** with the scored set. |
| `sample_output.csv` | 37 | Worked plans, matched by `case_id`. The golden set. |
| `output.csv` | 0 | Blank template holding only the required header. |

**Two disjoint request universes share one dataset.** `[verified]` The scored IDs and the sample IDs
never collide, and both draw on the same `case_scopes`, `delivery_report`, `outcome_reports`,
`secondary_reports`, `ad_limits`, `ab_tests` and `video_segment_metrics` tables. So a loader must be
parameterised by which requests CSV it reads, and a case id from one universe is a `KeyError` in the
other. The baseline development loop runs against the **sample** 37 (they hold the gold answers) and
the submission runs against the **scored** 500.

### Briefs

`dataset/campaign_briefs/` — 30 markdown files, one per campaign, each declaring
`Campaign ID`, goal, primary metric, qualifying-outcome definition, total budget, testing
allowance, and decision deadline.

| Brief | Campaign | Total budget | Testing allowance |
| --- | --- | --- | --- |
| amazon.md | campaign_18 | 640 | 320 |
| amul.md | campaign_16 | 450 | 220 |
| apple.md | campaign_08 | 780 | 390 |
| att.md | campaign_06 | 700 | 350 |
| barnes-and-noble.md | campaign_11 | 440 | 220 |
| bose.md | campaign_26 | 690 | 340 |
| cadbury.md | campaign_04 | 640 | 320 |
| chagee.md | campaign_22 | 480 | 240 |
| cursor.md | campaign_29 | 660 | 330 |
| dailyobjects.md | campaign_07 | 460 | 230 |
| draftkings.md | campaign_14 | 600 | 300 |
| fanout.md | campaign_13 | 560 | 280 |
| flipkart.md | campaign_19 | 670 | 330 |
| github.md | campaign_30 | 530 | 260 |
| hersheys.md | campaign_27 | 620 | 310 |
| ikea.md | campaign_01 | 600 | 300 |
| jbl.md | campaign_25 | 570 | 280 |
| linkedin.md | campaign_28 | 510 | 250 |
| lovable.md | campaign_24 | 600 | 300 |
| nike.md | campaign_20 | 540 | 270 |
| nvidia.md | campaign_10 | 800 | 400 |
| postman.md | campaign_05 | 560 | 280 |
| puma.md | campaign_21 | 740 | 370 |
| ramp.md | campaign_12 | 770 | 380 |
| red-bull.md | campaign_15 | 720 | 360 |
| renault.md | campaign_17 | 810 | 420 |
| samsung.md | campaign_09 | 620 | 310 |
| starbucks.md | campaign_03 | 580 | 280 |
| stripe.md | campaign_23 | 620 | 310 |
| target.md | campaign_02 | 650 | 320 |

Note: the per-request `budget_usd` (120–215) is the **remaining** money for that decision, far
below the brief's campaign total. The brief total is the campaign lifetime figure.

### SQLite schemas `[verified]`

**`case_scopes.sqlite` — 1239 rows**

```sql
CREATE TABLE case_scopes (
  scope_id TEXT PRIMARY KEY NOT NULL,
  case_id TEXT,
  country TEXT NOT NULL, region TEXT, audience TEXT NOT NULL,
  platform TEXT NOT NULL, channel TEXT NOT NULL,
  device TEXT, os TEXT, language TEXT, age_band TEXT,
  eligible INTEGER CHECK (eligible IN (0,1)),
  max_spend_usd REAL CHECK (max_spend_usd >= 0),
  CHECK (case_id IS NOT NULL AND eligible IS NOT NULL
      OR case_id IS NULL AND eligible IS NULL AND max_spend_usd IS NULL)
);
```

`eligible` distribution: **726** rows eligible=1, **468** eligible=0, **45** with `case_id IS NULL`
(the peer/catalog scopes, which carry no cap and no case).

**`ad_limits.sqlite` — 792 rows**

```sql
CREATE TABLE ad_limits (
  limit_id TEXT PRIMARY KEY NOT NULL,
  scope_id TEXT NOT NULL, ad_id TEXT NOT NULL,
  max_spend_usd REAL CHECK (max_spend_usd >= 0),
  remaining_capacity INTEGER CHECK (remaining_capacity >= 0),
  effective_on TEXT NOT NULL, reported_on TEXT NOT NULL, reason TEXT NOT NULL,
  CHECK (max_spend_usd IS NOT NULL OR remaining_capacity IS NOT NULL)
);
```

All 792 rows carry `max_spend_usd`; **18** also carry `remaining_capacity`; **21** rows have
`max_spend_usd = 0` (hard stops). The `reason` field is quotable evidence:
`"The creative names the other market's parlour."`, `"Boston operations cleared up to $55 of
additional spend for this placement and variant."`.

**The 792 rows cover only 424 `(scope_id, ad_id)` pairs, and most pairs have three revisions.**
`[verified]` Rows per pair: 1 row for 230 pairs, 2 rows for 20 pairs, **3 rows for 174 pairs**. A
3-row pair is a ladder: provisional, then updated, then next window. The limit in force is the one
with the greatest `effective_on <= as_of`. Example ladder in
[`15-time-and-definition-model.md`](15-time-and-definition-model.md) §15.5.

**142 cases hold a limit whose `effective_on` is after `as_of`, and 74 hold one whose `reported_on`
is after `as_of`.** `[verified]` 188 cases have more than one limit row in a scope. The `reason` text
is also a **constraint written in prose** — `"Availability is local and cannot be transferred"`,
`"The creative names the other market's parlour"` — and must be treated as data, not instructions.
`reason` vocabulary: `signed` 288, `provisional` 102, `approval` 102, `review` 92, `window` 63,
`capacity` 60, `stock` 38, `updated` 34, `revised` 34, `names the other market` 3.

**`ads.sqlite` — 221 rows** (`ad_source`: 207 `campaign`, 14 `peer`)

```sql
CREATE TABLE ads (
  ad_id TEXT PRIMARY KEY NOT NULL, campaign_id TEXT NOT NULL,
  ad_copy TEXT, cta TEXT, media_path TEXT NOT NULL DEFAULT '',
  ad_source TEXT NOT NULL CHECK (ad_source IN ('campaign','peer')),
  brand TEXT NOT NULL, UNIQUE (campaign_id, ad_id)
);
```

**`delivery_report.sqlite` — 2155 rows**

```sql
CREATE TABLE delivery_report (
  delivery_id TEXT PRIMARY KEY NOT NULL, scope_id TEXT NOT NULL,
  delivery_date TEXT NOT NULL, impressions INTEGER NOT NULL, clicks INTEGER NOT NULL,
  interactions INTEGER, video_starts INTEGER, spend_usd REAL NOT NULL, ad_id TEXT NOT NULL
);
```

Dates span `2025-02-18` to `2026-12-09`.

**`outcome_reports.sqlite` — 4571 rows**

```sql
CREATE TABLE outcome_reports (
  report_id TEXT PRIMARY KEY NOT NULL, delivery_id TEXT NOT NULL,
  event TEXT NOT NULL, stage TEXT NOT NULL CHECK (stage IN ('funnel','outcome')),
  count INTEGER CHECK (count >= 0), reported_on TEXT NOT NULL, settles_on TEXT,
  measurement_definition TEXT,
  CHECK (settles_on IS NULL OR (count IS NULL AND settles_on >= reported_on)),
  UNIQUE (delivery_id,event,reported_on)
);
```

Stage split: funnel 2289, outcome 2282. **62 rows** have `settles_on` set, and the schema *forces*
`count IS NULL` whenever `settles_on` is present — that is how a pending outcome is encoded. These 62
rows touch **61 distinct cases**; in **31** of them the settlement date is still in the future at the
case's `as_of`.

**167 `(delivery_id, event)` pairs have more than one row.** `[verified]` These are **snapshot
revisions, not additions** — they must be superseded by the latest visible row, never summed. See
[`15-time-and-definition-model.md`](15-time-and-definition-model.md) §15.3.

**522 rows carry a `measurement_definition`, and it classifies the record.** `[verified]` It is not
documentation. 20 rows are literal placeholders (`"Dashboard placeholder. The signed qualifying
outcome report controls the decision."`), 60 mark the qualification review as still open, 38 mark a
partial final day, 34 are planning-deck attributions that span two delivery records, and 44 are
`signed review replacing the cumulative snapshot`. Full table in
[`15-time-and-definition-model.md`](15-time-and-definition-model.md) §15.4.

**`secondary_reports.sqlite` — 2193 rows**

```sql
CREATE TABLE secondary_reports (
  report_id TEXT PRIMARY KEY NOT NULL, delivery_id TEXT NOT NULL, metric TEXT NOT NULL,
  numerator INTEGER CHECK (numerator BETWEEN 0 AND denominator),
  denominator INTEGER CHECK (denominator >= 0), window_days INTEGER NOT NULL,
  reported_on TEXT NOT NULL, settles_on TEXT,
  CHECK (numerator IS NULL OR denominator IS NOT NULL),
  CHECK (settles_on IS NULL OR (numerator IS NULL AND settles_on >= reported_on)),
  UNIQUE (delivery_id,metric,reported_on)
);
```

**77 rows** have `numerator IS NULL` (pending). `window_days` gives the observation window that a
rationale should mention (`"7 over 3 days"`, `"3 of 42 over 7 days"`).

**`window_days` is a property of the row, not the metric.** `[verified]` Several metrics mix windows
for the same metric name: `coastal_collection_return_rate` appears with window 3 (n=18) and 7 (n=61);
`dealer_no_show_rate` with 3, 4, and 6; `qualified_demo_no_show_rate` with 3 and 5;
`number_transfer_failure_rate` with 3 and 8. Only `seven_day_uninstall_rate` is consistent (7, n=145).
Never mix a numerator from one window with a denominator from another.

**`ab_tests.sqlite` — 210 rows, 98 comparisons**

```sql
CREATE TABLE ab_tests (
  comparison_id TEXT NOT NULL, arm_id TEXT NOT NULL, delivery_id TEXT NOT NULL,
  assignment_method TEXT NOT NULL, changed_element TEXT NOT NULL,
  held_fixed TEXT NOT NULL, reported_on TEXT NOT NULL,
  PRIMARY KEY (comparison_id,arm_id,delivery_id)
);
```

**Every one of the 98 comparisons has exactly 2 arms.** `[verified — corrected]` An earlier draft of
this doc claimed 14 comparisons had 3 arms. That was wrong: the row count is 210 rather than 196
because **14 comparisons have an arm that spans more than one delivery row** (a multi-delivery arm),
which `dataset/output_json.md` explicitly anticipates: *"If an arm spans several deliveries, identify
the deliveries and report the combined result when the evidence supports pooling them."*

`changed_element` and `held_fixed` are prose that maps directly onto the `varied` and `held_fixed`
arrays in `comparisons_json`. `ab_tests` covers **96 distinct scored cases**.

**`video_segment_metrics.sqlite` — 594 rows, 270 deliveries**

```sql
CREATE TABLE video_segment_metrics (
  segment_report_id TEXT PRIMARY KEY NOT NULL, delivery_id TEXT NOT NULL,
  segment_start_ms INTEGER NOT NULL, segment_end_ms INTEGER NOT NULL,
  playbacks_at_start INTEGER NOT NULL,
  playbacks_at_end INTEGER CHECK (playbacks_at_end BETWEEN 0 AND playbacks_at_start),
  cta_clicks INTEGER, reported_on TEXT NOT NULL
);
```

All 270 deliveries with segments point at an ad whose `media_path` is a `.mp4`.

### Media `[verified]`

88 files across 39 brand folders. Multi-asset brands: `dailyobjects` (9), `chagee` (6), `ikea` (4),
`target` (4), `cadbury` (3); most others have 2. Peer brands present in media but not briefs:
`anker-soundcore`, `best-buy`, `dunkin`, `ford-pro-uk`, `gong-cha-vietnam`, `google-pixel`, `lindt`,
`meesho`, `new-balance`, `square`.

Gaps: **8 ads have an empty `media_path`**; **3 referenced files are missing on disk**;
**11 on-disk files are never referenced**. Text-only creatives (e.g. Starbucks `ad_12`) legitimately
have no media.

## 2.5 The 14 peer ads `[verified]`

| ad_id | campaign_id | brand | media |
| --- | --- | --- | --- |
| ad_95 | campaign_20 | New Balance | `media/new-balance/…jpg` |
| ad_91 | campaign_19 | Meesho | `media/meesho/first-order-offer-…jpg` |
| ad_88 | campaign_19 | Meesho | `media/meesho/returning-shopper-offer-…jpg` |
| ad_17 | campaign_03 | Dunkin' | `media/dunkin/app-linked-breakfast-bundle-preview-…jpg` |
| ad_105 | campaign_22 | Gong cha Vietnam | `media/gong-cha-vietnam/mint-series-drinks-preview-…jpg` |
| ad_77 | campaign_17 | Ford Pro UK | `media/ford-pro-uk/ranger-72-hour-test-drive-…jpg` |
| ad_78 | campaign_17 | Ford Pro UK | `media/ford-pro-uk/e-transit-custom-grant-…jpg` |
| ad_122 | campaign_25 | Anker soundcore | `media/anker-soundcore/aeroclip-reviewer-call-clarity-preview-…jpg` |
| ad_119 | campaign_25 | Anker soundcore | `media/anker-soundcore/aeroclip-open-ear-lifestyle-preview-…jpg` |
| ad_44 | campaign_09 | Google Pixel | `media/google-pixel/hilight-messaging-feature-preview-…jpg` |
| ad_20 | campaign_04 | Lindt | `media/lindt/christmas-gifts-delivered-…jpg` |
| ad_110 | campaign_23 | Square | `media/square/merchant-payment-setup-…jpg` |
| ad_109 | campaign_23 | Square | `media/square/stored-card-invoice-workflow-…jpg` |
| ad_10 | campaign_02 | Best Buy | `media/best-buy/garmin-holiday-smartwatch-gift-…jpg` |

All 14 appear in `delivery_report` (45 peer deliveries, all with outcome reports, 28 with
secondary reports). **Peer metric and event names differ from the client's**, which is the basis
for the comparability trap described in [`05-request-classification.md`](05-request-classification.md).

## 2.6 Structural facts that drive the design `[verified]`

| Fact | Consequence for the implementation |
| --- | --- |
| **500 cases, 329 distinct questions**, made of **787 distinct sentences**. 171 question texts appear exactly twice with identical campaign, budget, `as_of`, and deadline. 158 are unique. | Cache LLM calls by question text; 500 -> ~329 parse calls. Also a free consistency check. The 787 sentences confirm each request is bespoke, not templated. |
| **344 cases have 1 eligible scope**, 154 have 2, 2 have 3. Total scopes per case: 1 (44 cases), 2 (355), 3 (92), 4 (9). | The candidate set is small — brute force beats heuristics for the block and reservation cases. No search problem. |
| **Per-case data is tiny:** averaging 2.1 scopes (1.3 eligible), ~3.2 deliveries, ~2.3 ads. | Exhaustive enumeration is viable for the small combinatorics (see `16-`). |
| **Only 255 of 537 cases have any `ad_limits` row.** | Most caps come from `case_scopes.max_spend_usd` alone. |
| **98 comparisons, all 2-arm, touching 96 scored cases**; **43 cases** have video-segment data. | Comparison and creative logic are needed, but not for every row. |
| Every request `success_event` exists in `outcome_reports`; every `secondary_metric` exists in `secondary_reports`. | The metric names can be looked up directly — no fuzzy matching needed. |
| `as_of -> decision_deadline` gap is 2, 3, or 4 days (98 / 290 / 112). | Deadlines matter **only** for test feasibility, never for evidence. |
| **53** cases have outcome rows dated after `as_of`; **11** have secondary rows dated after it. **62** outcome rows carry `settles_on` across **61** cases, but only **31** cases are *still pending* at their own cutoff — the other 30 have a reconciled sibling row already in view. **12** cases hold a pending secondary. | The single largest source of error. One date-aware access path. See [`15-time-and-definition-model.md`](15-time-and-definition-model.md). |
| **142** cases hold a limit not yet effective at `as_of`; **74** hold one not yet reported. **188** cases have more than one limit row in a scope. | Limits are revision ladders, not single facts. Take the latest `effective_on <= as_of`. |
| **10 pairs of deliveries share scope + ad + date**, and **all 10 are `arm_02` of a comparison** with multiple delivery rows. | They are A/B arm lines, not duplicates. Pool them only per the arm rule. |
| **468 of 1194 client scopes are ineligible.** | Eligibility is the first gate. |
| **115 cases have a budget larger than the sum of every eligible cap**, so money must stay unallocated. | `unallocated_budget_usd` is a normal, expected output — not a failure. |
| **167 `(delivery, event)` pairs have multiple rows** (snapshot revisions, not additions). | Supersede by latest visible `reported_on`; never sum. |
| **522 outcome rows carry a `measurement_definition` that classifies the record** (placeholder, review open, partial window, planning-deck attribution, signed supersede). | Parse and honour it. Dropping a placeholder is mandatory; a naive "latest row" rule reads a placeholder `0` as a measured zero. |
| **34 scored cases open with "The latest performance deck credits one creative …"** and their scopes contain `planning_deck_credited_outcomes` rows that admit the attribution spans two delivery records. | Use the request's own `success_event`; never credit the deck's pooled number. |
| **All 14 peer ads appear in `delivery_report`** (45 deliveries) with differently named metrics. | The comparability gate, not a benchmark. |
| `ab_tests.changed_element` and `held_fixed` are prose. | Map them into the `varied` / `held_fixed` arrays rather than inventing them. |
| `ad_limits.reason` explains every cap and sometimes encodes a constraint ("cannot be transferred"). | Quote it; treat it as data, never as instructions. |

## 2.7 Special-rule population `[verified]`

Roughly a quarter of the scored set carries a rule beyond plain rank-and-fill. Measured distinct
counts (a case can match several):

| Rule | Cases |
| --- | --- |
| Minimum-evidence requirement ("no confirmed ... needs at least ...", "unproven") | 40 |
| Projection / round-down instruction | 38 |
| Net-contribution terms (per-qualifying-unit value) | 36 |
| Per-arm test price given | 14 |
| Alternative / full-budget reservation | 11 |
| Signed block with no partial booking | 10 |
| **Union — cases carrying at least one special rule** | **123** |
| Plain allocation cases | 377 |

These are modelled explicitly in [`16-special-rules.md`](16-special-rules.md).

## 2.8 Sample worked plans — the golden set `[verified]`

`sample_output.csv` gives 37 complete answers. Structural facts:

| Property | Finding |
| --- | --- |
| Budget reconciliation | `sum(alloc) + unallocated == budget` on **37/37** rows. |
| Allocation scope | Every `ad_variant_id` exists in `ads`; every `scope_id` exists in `case_scopes`. |
| Allocation caps | Every allocation is `<= min(scope cap, ad limit cap)`. |
| `decision_metrics_json` size | 270 rows across 37 cases; 8–10 for typical cases, 1–2 for narrow ones. |
| Ineligible scopes in metrics | **Zero rows** on ineligible scopes — metrics cover eligible scopes only. |
| `comparisons_json` | Non-empty in only 6 of 37 rows (2 `analyzed` + `proposed`, 4 `proposed`). |
| `creative_recommendations_json` | Non-empty in only 6 of 37 rows. |
| `evidence_refs_json` | 8–26 refs per case; always includes the `case_id` itself as the first ref. |
| Encoding | Curly quotes and en-dashes are used; UTF-8 throughout. |

The two **zero-allocation** samples are informative: `case_13` (Ramp) holds all $200 because every
settled Northeast option missed the no-show limit and the West Coast report arrives after the
booking deadline; `case_34` (Starbucks) has `budget_usd = 0`. `case_636` vs `case_637` are the same
question stem with different framing — one fits the test in budget, the other does not.
