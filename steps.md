# steps.md — Build Execution Plan

The ordered work plan for the December 2026 Orchestrate challenge. Design detail lives in
[`docs/`](docs/README.md); this file is the **operating checklist**.

---

## Rules of engagement

1. **One step at a time.** I complete a step, run its tests, show you the evidence, and **stop**.
2. **You approve, then you commit.** I do not start the next step until you have approved the current
   one and committed it.
3. **No silent failures.** If a test fails, I fix it inside that step and re-present. I do not move on
   with a red test.
4. **Every step is a clean commit.** Each step is scoped so it can be committed on its own without
   breaking anything.
5. **Never hand-edit `output.csv`.** If a cell is wrong, the code is wrong. Fix and rerun.
6. **A `log.txt` entry per step** in the `AGENTS.md` format (User Prompt / Agent Response Summary /
   Actions / Context).
7. **Tests are stdlib only.** `unittest`, not `pytest`, so `requirements.txt` stays clean and the
   grader needs no install.

### If you are short on time

Say **"bundle 1–4"** and I will merge steps. The bundle groups below are safe:

| Bundle | Steps | Why they group |
| --- | --- | --- |
| A | 0–1 | Scaffold plus the evidence layer |
| B | 2–4 | Semantics, math, and candidate assembly (no LLM) |
| C | 8–10 | AskSpec, calculators, special rules |
| D | 11–12 | Comparisons and test plans |
| E | 13–15 | Creative, narrative, evaluator |

---

## Progress tracker

| Step | Title | Status | Gate |
| --- | --- | --- | --- |
| 0 | Scaffold and guardrails | ✅ | `main.py` runs, artifacts ignored |
| 1 | Evidence layer | ✅ | Leak tests pass |
| 2 | Time and definition semantics | ✅ | Supersede + placeholder tests pass |
| 3 | Metric math library | ✅ | 270/270 gold rows recomputed |
| 4 | Caps, eligibility, candidate assembly | ✅ | `case_01` → 4 candidates; cap shapes pinned |
| 5 | **Baseline allocator** | ☐ | **37/37 exact match** ⭐ |
| 6 | Validator, writer, deterministic 500 run | ☐ | 500 valid rows, no LLM |
| 7 | LLM plumbing and `AskSpec` | ☐ | 329 specs, all IDs valid |
| 8 | Calculator library | ☐ | Sample derived numbers reproduce |
| 9 | Special-rule policies | ☐ | 6 flagship cases reproduce |
| 10 | A/B comparisons and test plans | ☐ | `case_636`/`case_637` split correctly |
| 11 | Creative layer (video + multimodal) | ☐ | Timestamps/copy verify |
| 12 | Narrative number slots and repair | ☐ | Bad numeral triggers fallback |
| 13 | Independent evaluator and metamorphic suite | ☐ | Injected faults caught |
| 14 | Final scored run and reports | ☐ | 500 rows + 2 reports |
| 15 | Packaging, clean room, submission | ☐ | Regenerates in clean dir |

**Test command used throughout:**

```bash
python -m unittest discover -s code/tests -v
```

---

## Step 0 — Scaffold and guardrails

**Goal:** a runnable skeleton and a repo that cannot accidentally commit generated artifacts.

**Files**

```text
.gitignore                      NEW
code/main.py                    REPLACE the empty file
code/lib/__init__.py            NEW
code/lib/config.py              NEW
code/requirements.txt           NEW
code/tests/__init__.py          NEW
code/tests/test_smoke.py        NEW
```

**Work**

- `.gitignore`: `output.csv`, `code.zip`, `chat_transcript.zip`, `agent-trace/`, `agent-trace.zip`,
  `submission-stage/`, `__pycache__/`, `*.pyc`, `.venv/`, `.env*`, `*.key`, `*.pem`,
  `code/traces/`, `code/cache/`
- `config.py`: dataset paths, model IDs, rounding rules, `RUN_ID`, status constants
  (`confirmed`, `pending`, `unavailable`, `partial_window`, `projected`)
- `main.py`: argparse with `--limit N`, `--resume`, `--out`, `--no-llm`; prints the resolved plan and
  exits 0 without doing work yet

**Test script**

```python
# code/tests/test_smoke.py
def test_imports_and_config(): ...
def test_cli_parses(): ...
def test_dataset_paths_exist(): ...   # the 7 sqlite files + 3 csvs + briefs dir
def test_gitignore_covers_artifacts():  # read .gitignore, assert each pattern present
```

**Exit criteria**

- `python code/main.py --help` exits 0.
- `python code/main.py --limit 1` exits 0.
- All 11 dataset paths resolve.
- `git status --short` shows no generated artifact after a dry run.

**Depends on:** nothing.
**Est. time:** ~1 h.
**Commit message:** `chore: scaffold agent package, config, cli, gitignore`

---

## Step 1 — Evidence layer

**Goal:** `CaseContext(as_of)` — the **only** module that opens SQLite. Every fact carries
`source_id`, `status`, `observed_on`.

**Files**

```text
code/lib/evidence.py            NEW
code/tests/test_evidence.py     NEW
```

**Work**

- Load all 7 databases once into in-memory indexes keyed by `scope_id`, `delivery_id`, `ad_id`,
  `comparison_id`.
- `CaseContext(as_of)` exposes: `brief()`, `scopes()`, `deliveries()`, `outcomes()`,
  `secondary()`, `limits()`, `hours()`, `segments()`, `media()`, `peer(delivery_id)`.
- **Cutoff applied at read time**: a row with `reported_on > as_of` never enters memory.
- Assert `CaseContext` is the sole `sqlite3.connect` caller (grep test).

**Test script — the leak tests** (`docs/15` §15.8)

```python
def test_cutoff_excludes_future_secondary():
    ctx = CaseContext("case_01", as_of="2026-06-05")
    # delivery_04 must show seven_day_uninstall_rate as pending,
    # and secondary-report_05 (reported 2026-06-08) must be ABSENT
def test_cutoff_excludes_future_outcome(): ...
def test_no_other_module_connects_to_sqlite(): ...   # ast/grep over code/lib
def test_counts_match_probe(): 53 / 11 / 61 cases with post-cutoff or pending rows
```

**Exit criteria:** leak tests pass; the connectivity grep test passes; the measured counts
(53, 11, 61) reproduce from the loader.

**Depends on:** Step 0.
**Est. time:** ~2 h.
**Commit message:** `feat(evidence): CaseContext with as_of-aware access and leak tests`

---

## Step 2 — Time and definition semantics

**Goal:** superseding snapshots, `measurement_definition` classification, and the status contract.

**Files**

```text
code/lib/semantics.py           NEW
code/tests/test_semantics.py    NEW
```

**Work**

- `supersede(rows)` — for each `(delivery_id, event)` and `(delivery_id, metric)`, keep the latest
  visible `reported_on`; never sum. Applies to the **167** multi-row pairs.
- `classify(definition)` — returns one of: `placeholder`, `review_open`, `partial_window`,
  `planning_deck`, `signed_supersede`, `reconciliation`, `peer_dashboard`, `plain`.
- `status_of(fact)` — returns `confirmed` / `pending` / `unavailable` / `partial_window` / `projected`.
- Drop rule: `placeholder` rows are discarded and **must not** become a measured `0`.

**Test script**

```python
def test_supersede_delivery_1061():
    # three visible rows (23 @01-26, 13 @01-28, 27 @01-29 operational)
    # -> the signed revision wins; the dashboard row is dropped, not summed
def test_placeholder_not_a_measured_zero():
    # delivery_828 dashboard_display_count count=0 -> unavailable, never 0
def test_classification_counts():
    # 20 placeholder / 60 review_open / 38 partial / 34 planning_deck
    # 44 signed_supersede / 129 reconciliation / 32 peer_dashboard
def test_pending_carries_no_value(): ...   # settles_on set => value is None, status pending
def test_null_vs_zero(): ...  # case_24 shape: real 0 vs missing
```

**Exit criteria:** all counts match the measured figures; the placeholder rule is enforced by the
loader, not by caller discipline.

**Depends on:** Step 1.
**Est. time:** ~1.5 h.
**Commit message:** `feat(semantics): supersede snapshots, definition classifier, status contract`

---

## Step 3 — Metric math library

**Goal:** every number in the output, as pure testable functions.

**Files**

```text
code/lib/calc.py                NEW
code/tests/test_calc.py         NEW
```

**Work**

`cost_per_outcome`, `net_value`, `net_value_per_dollar`, `rate`, `meets`, `cap_of`,
`count_outcomes`, `stress`, `per_hundred`, `per_dollar`, `cta_per_100`, `max_tolerable`,
`cushion_points`, `shortfall`, `project_floor`.

**Test script — hand-computed values from the worked samples**

```python
def test_cost_per_outcome_case_01():   # delivery_01: 72/12 == 6.00
def test_rate_secondary_report_01():   # 3/25 == 12.00
def test_meets_boundary():             # meets(94, ">=", 94) is True   (case_25)
def test_meets_floor_fail():           # meets(93.99, ">=", 94) is False
def test_meets_ceiling_boundary():     # meets(8, "<=", 8) is True
def test_cap_of():                     # cap_of(70, 55) == 55 ; cap_of(70, 0) == 0 ; cap_of(None, 55) == 0
def test_zero_outcomes_is_unavailable_not_zero():   # AT&T brief rule
def test_zero_denominator_is_unavailable(): ...
def test_stress_case_08():             # (1,16)=6.25 pass ; (2,16)=12.5 fail
def test_stress_case_25():             # 47/50=94.0 pass ; 46/50=92.0 fail
def test_max_tolerable_case_03():      # floor(6 * 23 / 100) boundary reasoning
def test_cushion_points_case_21():     # 4.12 and 4.44
def test_shortfall_case_637():         # 50 - 30 == 20
def test_project_floor():              # floor, never round
def test_cta_per_100_case_34():        # selector 29/549 == 5.28 ; opening 7/980 == 0.71
```

**Exit criteria:** all boundary tests pass, in particular `>=` equality and `<=` equality.

**Result:** 79 tests pass. An independent recomputation of all 276 gold metric rows
(270 with a primary value, 206 with a secondary value) reproduced **every** value and status.
The net_value formula was wrong in the first draft and was corrected — see the step log.

**Depends on:** Step 1.
**Est. time:** ~2 h.
**Commit message:** `feat(calc): pure metric functions with boundary and stress tests`

---

## Step 4 — Caps, eligibility, candidate assembly

**Goal:** turn a case into its full candidate set with resolved caps.

**Files**

```text
code/lib/policy.py              NEW  (caps + eligibility portion)
code/lib/candidates.py          NEW
code/tests/test_candidates.py   NEW
```

**Work**

- `effective_cap(scope, ad, as_of)` = `min(scope.max_spend_usd, limit.max_spend_usd)` using the
  limit with the greatest `effective_on <= as_of`; `0` when either is zero or the scope is ineligible.
- Eligibility gate: `scope.eligible == 1`, `effective_cap > 0`, `ad_source == 'campaign'`.
- Assemble candidates from eligible scopes × campaign ads × deliveries × cutoff-clean reports.
- Carry `limit_id` and `limit_reason` for citation.

**Test script**

```python
def test_case_01_candidates():
    # exactly 4: (ad_12, scope_110), (ad_13, scope_110), (ad_12, scope_29), (ad_13, scope_29)
    # ad_12/scope_110 cap == 55 via ad-limit_01 ; ad_13/scope_29 cap == 110 via scope
def test_ineligible_scopes_never_become_candidates(): ...   # case_01 has none, case_25 has scope_15
def test_limit_ladder_uses_latest_effective_on():
    # scope_1006 / ad_117 -> the 2026-07-19 row, not the provisional or the updated one
def test_future_limit_not_in_force(): ...
def test_zero_cap_blocks(): ...   # Amul parlour naming -> cap 0
def test_no_llm_in_this_layer(): ...
```

**Exit criteria:** `case_01` yields exactly 4 candidates with the correct caps; the limit ladder picks
the right revision at three different `as_of` values.

**Result:** 49 tests pass; the full suite is 239. Three cap shapes were found in the scored set that
the 37 samples never exercise, each of which would corrupt allocations if mishandled:

| Shape | Scored cases | Wrong behaviour if mishandled |
| --- | --- | --- |
| Eligible scope with a **NULL** cap supplied by an ad limit | 62 | Dropped as "capped at zero" |
| Ladder `positive -> ZERO -> positive` (temporary closure) | 17 | Funded at the stale positive value |
| Eligible scope with a **NULL** cap and no ad limit (blocked) | 18 | Funded against an undefined ceiling |

Also established: **eligible scopes with a zero cap still produce candidates** and appear in
`decision_metrics_json` (9 of 37 samples do this) but are never fundable.

**Depends on:** Steps 2, 3.
**Est. time:** ~2 h.
**Commit message:** `feat(policy): caps resolution, eligibility gate, candidate assembly`

---

## Step 5 — Baseline allocator ⭐ THE GATE

**Goal:** reproduce the gold allocations **exactly**. This is the single most important checkpoint.

**Files**

```text
code/lib/allocate.py            NEW
code/tests/test_allocate.py     NEW
```

**Work** — the five-step baseline from [`docs/17`](docs/17-baseline-and-sensitivity.md):

1. latest snapshot at or before `as_of`
2. drop placeholder and pending rows
3. compute cost and guardrail from raw counts
4. latest effective ad limit
5. rank eligible placements by cost, fill to `min(ad limit, scope cap, budget left)`

Plus `rank_key` with total ordering (final tie-break on `ad_id`) and exact reconciliation
`unallocated = budget - sum(allocations)`.

**Test script — the gate**

```python
def test_case_01_exact():
    # allocations == [ad_12/scope_110 = 55, ad_13/scope_29 = 110] ; unallocated == 15
def test_all_37_samples_exact():
    # for every case in sample_output.csv:
    #   compare allocations_json (as a set of (ad, scope, amount)) and unallocated_budget_usd
    # assert 37/37
def test_case_13_holds_everything():   # [] and 200 unallocated
def test_case_03_partial():            # ad_06/scope_76 = 73 ; unallocated 112
def test_budget_reconciles_to_the_cent(): ...
def test_determinism():                # two runs -> identical bytes
```

**Exit criteria**

- **37 of 37 sample cases match exactly** on allocations and unallocated amount.
- If this fails, the bug is in Steps 1–4, **not** in the ranking. Do not proceed.

**Depends on:** Step 4.
**Est. time:** ~2 h.
**Commit message:** `feat(allocate): baseline policy reproducing 37/37 sample allocations`

**Note:** this is the phase where the design is proven. Everything after it is additive.

---

## Step 6 — Validator, writer, deterministic 500 run

**Goal:** end-to-end deterministic CSV with **no LLM**, and a validator that blocks bad rows.

**Files**

```text
code/lib/verify.py              NEW
code/lib/render.py              NEW  (deterministic template rationale)
code/lib/writer.py              NEW
code/tests/test_contract.py     NEW
code/tests/test_run_500.py      NEW
```

**Work**

- `verify.row(row, request, ctx)` — the 12 checks: schema, 500-case coverage, budget reconciliation,
  caps, eligibility, campaign ownership, guardrail, resolvable `source_id`s, cutoff on every citation,
  type rules (`null`/`0`), comparison shape, creative shape.
- Writer: UTF-8, **LF**, compact JSON (`separators=(",", ":")`), assemble in memory, write once, then
  re-read and verify the row count and absence of `\r`.
- `main.py --no-llm` produces a full 500-row `output.csv` with a templated rationale.

**Test script**

```python
def test_validator_passes_sample_output():   # contract + decision checks on the 37 gold rows
def test_validator_catches_bad_scope():      # injected ineligible scope -> fail
def test_validator_catches_budget_mismatch(): ...
def test_validator_catches_future_citation(): ...
def test_writer_lf_and_compact(): ...
def test_full_run_500_rows():                # 500 data rows, header exact, all validations pass
def test_diagnostics():                      # print coverage + leftover distribution
```

**Also record the diagnostics**

Expected from the baseline: fully allocates ~379, partially ~120, nothing ~1, leftover ~8.9%
average, **115 cases cap-bound by construction**.

**Exit criteria:** 500 valid rows; the validator catches all four injected faults; writer output is
LF-only with compact JSON.

**Depends on:** Step 5.
**Est. time:** ~2.5 h.
**Commit message:** `feat(verify,writer): validator gate, csv writer, deterministic 500 run`

---

## Step 7 — LLM plumbing and `AskSpec`

**Goal:** parse each bespoke question into a typed spec, cached.

**Files**

```text
code/lib/llm.py                 NEW
code/lib/spec.py                NEW
code/tests/test_spec.py         NEW
```

**Work**

- `llm.py`: model client (`opencode/deepseek-v4.1-flash-free`), content-hash cache, `UsageCounter`,
  retry with backoff, temperature 0, offline fallback.
- `AskSpec`: markets, cited ads/deliveries/comparisons, sub-asks, per-unit terms, test prices,
  test deadline, `needs_creative`, `needs_comparison`, paraphrase.
- Group the 500 by exact question text → **329 parse calls**.
- Validate every cited ID against the case's records.

**Test script**

```python
def test_all_329_specs_parse(): ...
def test_cited_ids_exist(): ...            # any fabricated id -> rejected
def test_duplicate_groups_consistent(): ...  # both members of a duplicated pair share the spec
def test_flags_match_patterns():
    # 40 minimum-evidence / 38 projection / 36 net terms / 14 test-price / 11 reservation / 10 blocks
def test_offline_fallback(): ...           # no API key -> rule-based parser still yields a spec
def test_usage_counter_records(): ...
```

**Exit criteria:** every spec has only real IDs; flags match the measured pattern counts within a
documented tolerance; the run works with no API key.

**Depends on:** Step 6.
**Est. time:** ~3 h.
**Commit message:** `feat(spec,llm): AskSpec parser with caching and offline fallback`

---

## Step 8 — Calculator library for bespoke asks

**Goal:** the derived numbers the requests demand, plus a restricted formula evaluator.

**Files**

```text
code/lib/calc.py                EXTEND
code/lib/formula.py             NEW
code/tests/test_formula.py      NEW
```

**Work**

- Named calculators: `max_tolerable`, `cushion_points`, `stress`, `shortfall`, `per_hundred`,
  `share_reaching`, `net_contribution`, `cta_per_100`, `test_cost`.
- `formula.py`: a restricted evaluator — arithmetic over named evidence values only, **no imports,
  no attribute access, no I/O**. Used when an ask needs a computation outside the library.

**Test script**

```python
def test_max_tolerable_case_03(): ...
def test_cushion_case_21(): ...
def test_stress_cases(): ...        # case_08, case_25, case_28
def test_shortfall_case_637(): ...
def test_per_hundred_case_05(): ... # 41.51 and 28.57
def test_share_reaching_case_20(): ...  # 20/37 and 18/52
def test_formula_rejects_io(): ...      # __import__, open, attribute access all blocked
```

**Exit criteria:** every derived number in the sample set reproduces; the formula sandbox rejects
unsafe expressions.

**Depends on:** Step 7.
**Est. time:** ~2 h.
**Commit message:** `feat(calc): bespoke calculators and restricted formula evaluator`

---

## Step 9 — Special-rule policies

**Goal:** the ~123 cases the baseline cannot handle. See [`docs/16`](docs/16-special-rules.md).

**Files**

```text
code/lib/policy.py              EXTEND
code/lib/enumerate.py           NEW
code/tests/test_rules.py        NEW
```

**Work**

- minimum-evidence gate (no confirmed qualifying outcomes → do not fund)
- projection / round-down (`floor`, status `projected`)
- net-contribution terms (per-ask unit value **overrides** `outcome_value_usd`)
- signed blocks (whole multiples) + alternative/full-budget reservation — **exhaustive enumeration**
  over the 2–6 candidates; no ILP
- peer comparability refusal
- the fixed rule order from [`docs/16`](docs/16-special-rules.md) §16.10

**Test script**

```python
def test_case_13_holds_all(): ...              # minimum evidence -> [] and 200 unallocated
def test_case_36_per_ad_terms(): ...           # $22 for ad_09, $25 for ad_11
def test_case_12_net_value_ordering(): ...     # Midwest first at $5.39 per dollar
def test_case_25_floor_equality(): ...         # 94.0 passes, funds ad_113/scope_94 = 65
def test_case_08_block_or_stress(): ...
def test_peer_refusal_case_68(): ...           # no peer number in decision_metrics_json
def test_enumerate_small_combinatorics(): ...  # brute force equals the intended plan
def test_rule_order_survives_conflict(): ...   # pending + zero cap + block rule together
```

**Exit criteria:** the six flagship cases reproduce; a non-comparable peer never enters the metrics.

**Depends on:** Step 8.
**Est. time:** ~3 h.
**Commit message:** `feat(policy): minimum-evidence, projections, net terms, blocks, reservations, peer refusal`

---

## Step 10 — A/B comparisons and test plans

**Goal:** analyzed findings and proposed designs, with cost and timing.

**Files**

```text
code/lib/abtests.py             NEW
code/lib/testplan.py            NEW
code/tests/test_abtests.py      NEW
code/tests/test_testplan.py     NEW
```

**Work**

- `abtests.py`: pool arms across deliveries (the **14 comparisons with multi-delivery arms**), produce
  `analyzed` findings with **both arms and both metrics**, `varied` from `changed_element`,
  `held_fixed` from `held_fixed`. **All 98 comparisons have 2 arms.**
- `testplan.py`: `proposed` designs with `decision_rule`, `estimated_cost_usd` (both arms + fees),
  `available_for_test_usd` (budget left after rollout), `fits_budget`, and `fits_deadline` **only**
  when the request supplies a deadline for the result.

**Test script**

```python
def test_case_01_analyzed_finding():
    # ab-test_01: video $6/order 12% fail ; text $9/order 4% pass
def test_multi_delivery_arm_pools(): ...       # the 14 multi-row arms combine, not double-count
def test_case_636_fits(): ...                  # estimated 50, available 60, fits_budget True
def test_case_637_does_not_fit(): ...          # available 30, fits_budget False
def test_fits_deadline_only_when_given(): ...  # absent when the request gives no test deadline
def test_unallocated_excludes_test_cost(): ... # contract trap
def test_objective_only_when_asked(): ...      # case_32 precedent: do not credit an element the
                                              # comparison does not isolate (flavor also changed)
```

**Exit criteria:** `case_636`/`case_637` split correctly; `unallocated_budget_usd` excludes test cost;
`fits_deadline` appears only when justified.

**Depends on:** Step 9.
**Est. time:** ~2.5 h.
**Commit message:** `feat(abtests,testplan): analyzed comparisons and proposed test designs`

---

## Step 11 — Creative layer (video + multimodal)

**Goal:** cited, verifiable creative recommendations.

**Files**

```text
code/lib/creative.py            NEW
code/tests/test_creative.py     NEW
```

**Work**

- Video: CTA-per-100 at each segment start, `mm:ss` formatting, `ffprobe` duration bounds.
- Copy: exact line extraction from `ad_copy`.
- Images: vision model (`opencode/nemotron-3.5-super-vl-free`) with **cached cards keyed by asset +
  question**; OCR quoted from the image.
- Only run when `spec.needs_creative`.
- **Citation integrity:** a `reference` must be a timestamp within the video duration or a line that
  appears verbatim in the copy.

**Test script**

```python
def test_case_34_selector_wins():
    # reference "00:04–00:07.8" ; 5.28 per 100 vs 0.71 in the opening
def test_case_01_segment_cited(): ...         # video-segment_02 at 00:03–00:04
def test_case_636_copy_line_verbatim(): ...   # the second sentence exists in ad_139
def test_timestamp_within_duration(): ...     # ffprobe bound check
def test_hallucinated_timestamp_rejected(): ...
def test_vision_gating(): ...                 # only flagged rows incur a vision call (< 100)
def test_creative_empty_when_not_asked(): ...
```

**Exit criteria:** every creative entry cites a resolvable source and a verifiable reference;
vision calls stay in the expected range.

**Depends on:** Step 10.
**Est. time:** ~3 h.
**Commit message:** `feat(creative): video segment analysis, copy and image recommendations`

---

## Step 12 — Narrative number slots and repair

**Goal:** prose that cannot contain a fabricated number.

**Files**

```text
code/lib/render.py              EXTEND
code/lib/verify.py              EXTEND
code/tests/test_render.py       NEW
```

**Work**

- The LLM writes narrative with `{cost:ad_12@scope_110}` style slots; code substitutes the computed
  values.
- Verify: every substituted value traces to a computed fact; a numeral in the prose that is not in the
  fact set → reject.
- Repair: at most **two** rounds, then the deterministic template fallback.
- `write_rationale` seeded with computed facts; `rationale` covers budget, chosen ad, secondary
  constraint, and what would change the plan.

**Test script**

```python
def test_slot_substitution(): ...
def test_unresolved_slot_triggers_fallback(): ...
def test_bad_numeral_triggers_repair_then_fallback(): ...
def test_rationale_mentions_budget_and_constraint(): ...
def test_offline_template_is_valid(): ...
def test_no_model_number_reaches_output(): ...
```

**Exit criteria:** a deliberately corrupted narrative is caught and replaced; the offline run still
produces valid rows.

**Depends on:** Step 11.
**Est. time:** ~2.5 h.
**Commit message:** `feat(render,verify): number slots, numeral cross-check, repair and fallback`

---

## Step 13 — Independent evaluator and metamorphic suite

**Goal:** the agent cannot grade itself with its own bugs.

**Files**

```text
code/evaluation/main.py         REPLACE the empty file
code/evaluation/oracle.py       NEW
code/tests/test_oracle.py       NEW
code/tests/test_metamorphic.py  NEW
```

**Work**

- `oracle.py`: recompute cost, rate, status, and `meets_limit` **from raw SQL**, independently of
  `calc.py` and `policy.py`.
- `evaluation/main.py`: run check families A–E from [`docs/11`](docs/11-evaluation-strategy.md) over
  `output.csv` + traces.
- Metamorphic suite: inject a future-dated report; move `as_of` across a `settles_on`; flip an
  operator; drop a limit; scale caps; put instructions inside ad copy. Each mutation must change the
  plan **exactly as expected**, or nothing.

**Test script**

```python
def test_oracle_matches_sample_output(): ...      # recomputes the 37 gold rows independently
def test_oracle_disagrees_when_agent_is_wrong(): ...
def test_metamorphic_ignore_asof(): ...           # 49/500 change
def test_metamorphic_ignore_limit_dates(): ...    # 72/500
def test_metamorphic_ignore_guardrail(): ...      # 77/500
def test_metamorphic_both_date_mistakes(): ...    # 121/500
def test_injection_in_ad_copy_is_ignored(): ...   # copy is data, not instructions
def test_evaluator_catches_injected_fault(): ...  # ineligible scope, budget mismatch, future cite
```

**Exit criteria:** the four sensitivity figures reproduce; every injected fault is caught; the
injection test shows the copy is treated as data.

**Depends on:** Step 12.
**Est. time:** ~3 h.
**Commit message:** `feat(evaluation): independent oracle, check families, metamorphic suite`

---

## Step 14 — Final scored run and reports

**Goal:** the submitted `output.csv` and both reports.

**Files**

```text
output.csv                      GENERATED at the repo root
code/evaluation/evaluation.md   GENERATED
code/evaluation/usage_report.md GENERATED
code/traces/                    GENERATED
code/README.md                  NEW
```

**Work**

- One clean full run over all 500 scored cases with the LLM enabled, cost caps on, caches warm.
- `evaluation.md`: one verdict per scored `case_id` (500 entries), written from the traces, each
  naming the decision, the evidence, the recomputation, and the check result.
- `usage_report.md`: providers, model names, call counts, input/output tokens, totals, average tokens
  per request (over **500** requests), estimated cost per request, per-model breakdown, and the note
  that the selected models list at **$0**.
- `code/README.md`: setup, one command to reproduce `output.csv`, how the agent uses comparisons, how
  the evaluator reviews decisions, nondeterminism notes (numbers deterministic, prose cache-dependent,
  offline fallback documented).
- Pattern-level results: minimum-evidence, block, net value, peer, video, A/B pending, projection.

**Test script**

```python
def test_final_output_500_rows(): ...
def test_all_rows_pass_validation(): ...
def test_evaluation_md_has_500_verdicts(): ...
def test_usage_matches_counters(): ...
def test_warm_rerun_is_byte_identical(): ...
def test_pattern_report_present(): ...
```

**Exit criteria:** 500 valid rows; 500 verdicts; usage figures match the counters exactly; a warm
rerun is byte-identical.

**Depends on:** Step 13.
**Est. time:** ~3.5 h.
**Commit message:** `feat: final scored run, evaluation report, usage report, solution README`

---

## Step 15 — Packaging, clean room, submission

**Goal:** three uploadable artifacts that survive a clean-room test.

**Files**

```text
code.zip                        GENERATED
chat_transcript.zip             GENERATED
agent-trace.zip                 GENERATED
agent-trace/opencode/*.json     GENERATED
```

**Work**

- Stage `code/` in a clean directory; exclude the dataset, `.git/`, caches, `__pycache__`, `.venv`,
  generated submissions, and any `.env` / key file.
- Confirm `evaluation/evaluation.md` and `evaluation/usage_report.md` sit at those paths **inside**
  the ZIP, and that the scored traces are included.
- Export this session: `opencode session list --format json`, then
  `opencode session export <id> > agent-trace/opencode/<id>.json`.
- Build `chat_transcript.zip` with exactly `log.txt` and `agent-trace.zip` at the root.
- **Clean-room test:** extract `code.zip` to a fresh directory and run the documented command.

**Test script**

```powershell
# clean-room verification
Expand-Archive -Path code.zip -DestinationPath $env:TEMP\cr -Force
cd $env:TEMP\cr ; python main.py --limit 5 --out $env:TEMP\cr\smoke.csv
python -m zipfile -l ..\code.zip
python -m zipfile -t ..\code.zip
python -m zipfile -l ..\chat_transcript.zip
```

```python
def test_code_zip_has_required_paths(): ...
def test_code_zip_has_no_secrets(): ...        # scan for key patterns, .env, *.pem
def test_chat_transcript_root_members(): ...   # exactly log.txt and agent-trace.zip
def test_log_txt_format(): ...                 # >= 4 sections, all 4 labels each, no placeholders
def test_clean_room_regenerates_csv(): ...
```

**Exit criteria:** the clean-room run regenerates a valid CSV; the ZIPs list the required paths; no
secrets; `log.txt` passes the format check.

**Depends on:** Step 14.
**Est. time:** ~2.5 h.
**Commit message:** `chore: package code.zip, agent traces, chat transcript`

---

## Final submission checklist

| Item | Check |
| --- | --- |
| `output.csv` | 500 rows, exact header, LF, compact JSON, generated by the run |
| `code.zip` | agent + evaluator + traces + both reports + README + deps |
| `chat_transcript.zip` | `log.txt` + `agent-trace.zip` at the root |
| `log.txt` | session start + per-turn entries, all four labels, no placeholders |
| Secrets | none in any archive |
| Reproduction | one documented command regenerates `output.csv` |
| Deadline | submitted before **6:00 PM IST**, interview started immediately after |

---

## The three checkpoints that matter most

If time runs short, protect these in order:

1. **Step 5 — 37/37.** It proves the deterministic core. Without it, nothing else is trustworthy.
2. **Step 6 — valid output.** A reconciled, schema-correct CSV beats a clever one.
3. **Step 13 — the leak and metamorphic tests.** They are what catch the 121/500 date errors.

---

## Reference: verified numbers to assert against

| Quantity | Value |
| --- | --- |
| Scored cases / distinct questions / distinct sentences | 500 / 329 / 787 |
| Duplicated question pairs | 171 |
| Cases with 1 / 2 / 3 eligible scopes | 344 / 154 / 2 |
| Cases with a post-cutoff outcome / secondary report | 53 / 11 |
| Cases with a pending outcome (still pending at cutoff) | 61 (31) |
| Cases with a pending secondary | 12 |
| Cases with a limit not yet effective / not yet reported | 142 / 74 |
| Cases with >1 limit row in a scope | 188 |
| `ad_limits` rows / distinct pairs / 3-row ladders | 792 / 424 / 174 |
| `(delivery, event)` multi-row pairs | 167 |
| `measurement_definition` rows | 522 |
| Comparisons / arms each / multi-delivery arms | 98 / 2 / 14 |
| Scored cases touched by a comparison | 96 |
| Cases with video segments | 43 |
| Peer ads / brands / deliveries | 14 / 10 / 45 |
| Ineligible client scopes | 468 of 1194 |
| Cases where budget exceeds every eligible cap | 115 |
| Special-rule cases (union) | 123 |
| Baseline on 500: full / partial / none | 379 / 120 / 1 |
| Sensitivity: as_of / limits / guardrail / both | 49 / 72 / 77 / 121 |
