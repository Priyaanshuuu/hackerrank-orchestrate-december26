"""Step 1 tests: the evidence layer and cutoff enforcement.

The important tests here are the leak tests. They prove that a record published
after `as_of` cannot reach a caller, even though its value exists in the
database.

Run:
    py -m unittest tests.test_evidence -v
"""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CODE_DIR = TESTS_DIR.parent
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

from lib import config  # noqa: E402
from lib.evidence import (  # noqa: E402
    CaseContext,
    load_sample_store,
    load_store,
    parse_brief,
)

LIB_DIR = CODE_DIR / "lib"

# ---------------------------------------------------------------------------
# Two request universes
# ---------------------------------------------------------------------------
# scored: case_36 .. case_643  (500 rows)  -> the submission run
# sample: case_01 .. case_637  (37 rows)   -> the golden set for the baseline
#
# They share the same scope / delivery / report tables and never overlap in
# case_id. A test that names a case id must use the store that owns it, or it
# gets a KeyError (which is the correct behaviour, not a bug).

SAMPLE_CASES = frozenset({"case_01", "case_25", "case_26", "case_636", "case_637"})


def sample_context(case_id: str, as_of: str | None = None) -> CaseContext:
    """Context over the 37 sample requests (the golden set)."""
    return CaseContext(case_id, as_of=as_of, store=load_sample_store())


def scored_context(case_id: str, as_of: str | None = None) -> CaseContext:
    """Context over the 500 scored requests."""
    return CaseContext(case_id, as_of=as_of, store=load_store())


class TestOwnershipRule(unittest.TestCase):
    """Only evidence.py may open SQLite (docs/07 section 7.2)."""

    def test_only_evidence_module_imports_sqlite3(self) -> None:
        offenders = []
        for path in sorted(LIB_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split(".")[0] == "sqlite3":
                            offenders.append(path.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.module and node.module.split(".")[0] == "sqlite3":
                        offenders.append(path.name)
        self.assertEqual(
            sorted(set(offenders)),
            ["evidence.py"],
            f"sqlite3 must only be imported by evidence.py, found: {sorted(set(offenders))}",
        )

    def test_only_evidence_module_calls_connect(self) -> None:
        offenders = []
        for path in sorted(LIB_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr == "connect"
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "sqlite3"
                ):
                    offenders.append(path.name)
        self.assertEqual(
            sorted(set(offenders)),
            ["evidence.py"],
            f"sqlite3.connect must only appear in evidence.py, found: {sorted(set(offenders))}",
        )

    def test_main_module_does_not_import_sqlite3(self) -> None:
        source = (CODE_DIR / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("sqlite3", source)


class TestCutoffLeakCase01(unittest.TestCase):
    """case_01 is the canonical leak: delivery_04 settles 2026-06-08, cutoff 06-05."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ctx = sample_context("case_01", as_of="2026-06-05")

    def test_as_of_defaults_to_the_request(self) -> None:
        self.assertEqual(self.ctx.as_of, "2026-06-05")
        self.assertEqual(sample_context("case_01").as_of, "2026-06-05")

    def test_future_secondary_row_is_excluded(self) -> None:
        # secondary-report_05 (reported 2026-06-08) carries the settled 0/28.
        self.assertIn("secondary-report_05", self.ctx.future_secondary_ids())
        visible_ids = {s.report_id for s in self.ctx.secondary()}
        self.assertNotIn("secondary-report_05", visible_ids)

    def test_pending_secondary_is_visible_as_pending_with_no_value(self) -> None:
        # secondary-report_04 is visible (reported 06-05) but pending (settles 06-08).
        pending = {s.report_id: s for s in self.ctx.secondary_pending("seven_day_uninstall_rate")}
        self.assertIn("secondary-report_04", pending)
        fact = pending["secondary-report_04"]
        self.assertIsNone(fact.numerator)
        self.assertEqual(fact.denominator, 28)
        self.assertEqual(fact.status, config.STATUS_PENDING)

    def test_confirmed_secondary_rows_are_present(self) -> None:
        confirmed = {s.report_id for s in self.ctx.secondary("seven_day_uninstall_rate")}
        self.assertIn("secondary-report_01", confirmed)  # Boston video 3/25
        self.assertIn("secondary-report_02", confirmed)  # Boston text  1/25
        self.assertIn("secondary-report_03", confirmed)  # Seattle video 1/30

    def test_no_visible_report_is_dated_after_the_cutoff(self) -> None:
        for fact in self.ctx.outcomes():
            self.assertLessEqual(fact.reported_on, self.ctx.as_of)
        for fact in self.ctx.secondary():
            self.assertLessEqual(fact.reported_on, self.ctx.as_of)
        for seg in self.ctx.segments():
            self.assertLessEqual(seg.reported_on, self.ctx.as_of)
        for lim in self.ctx.limits():
            self.assertLessEqual(lim.reported_on, self.ctx.as_of)

    def test_case_01_graph_shape(self) -> None:
        scopes = self.ctx.scopes()
        self.assertEqual(len(scopes.eligible), 2)
        self.assertEqual({s.scope_id for s in scopes.eligible}, {"scope_29", "scope_110"})
        self.assertEqual(len(self.ctx.deliveries()), 4)
        # The catalog holds 8 campaign ads and 1 peer ad for campaign_03
        # (the Dunkin' creative), but only two campaign ads were delivered.
        self.assertEqual(len(self.ctx.ads()), 8)
        self.assertTrue(all(a.is_campaign for a in self.ctx.ads()))
        peer_ads = self.ctx.peer_ads()
        self.assertEqual([a.ad_id for a in peer_ads], ["ad_17"])
        self.assertEqual(peer_ads[0].brand, "Dunkin’")
        delivered_ads = {d.ad_id for d in self.ctx.deliveries()}
        self.assertEqual(delivered_ads, {"ad_12", "ad_13"})
        # A peer ad can never appear in the campaign ad list used for funding.
        self.assertEqual(
            {a.ad_id for a in self.ctx.ads()} & {a.ad_id for a in peer_ads}, set()
        )

    def test_case_01_outcomes_are_confirmed_and_visible(self) -> None:
        outcomes = self.ctx.outcomes(event="first_fulfilled_attributed_app_order", stage="outcome")
        # delivery_01..04 -> 12, 8, 15, 9
        self.assertEqual(sorted(o.count for o in outcomes if o.count is not None), [8, 9, 12, 15])


class TestCutoffIsTheOnlyGate(unittest.TestCase):
    """Moving as_of across a settlement date flips the status, nothing else."""

    def test_moving_as_of_reveals_the_settled_row(self) -> None:
        before = sample_context("case_01", as_of="2026-06-05")
        after = sample_context("case_01", as_of="2026-06-08")

        # Before: report_05 is future, report_04 is pending.
        self.assertIn("secondary-report_05", before.future_secondary_ids())
        self.assertTrue(before.secondary_pending("seven_day_uninstall_rate"))

        # After: report_05 is visible and confirmed.
        self.assertNotIn("secondary-report_05", after.future_secondary_ids())
        visible = {s.report_id for s in after.secondary("seven_day_uninstall_rate")}
        self.assertIn("secondary-report_05", visible)

    def test_case_43_has_a_visible_settled_row_at_its_cutoff(self) -> None:
        # A "Qualification review still open" row (settles 2026-03-23) sits beside
        # the reconciled row reported 2026-03-24, which IS visible at as_of
        # 2026-03-24. This is why only 31 scored cases are still pending.
        ctx = scored_context("case_43", as_of="2026-03-24")
        settled = {o.report_id for o in ctx.outcomes() if o.count is not None}
        self.assertIn("outcome-report_1643", settled)
        self.assertEqual(ctx.outcomes_pending(), ())

    def test_future_ids_are_only_ids_never_facts(self) -> None:
        ctx = sample_context("case_01", as_of="2026-06-05")
        for report_id in ctx.future_report_ids():
            self.assertIsInstance(report_id, str)
            self.assertTrue(report_id)
        # A future id must not appear among visible facts of any kind.
        visible = (
            {o.report_id for o in ctx.outcomes()}
            | {s.report_id for s in ctx.secondary()}
            | {s.segment_report_id for s in ctx.segments()}
        )
        self.assertEqual(visible & set(ctx.future_report_ids()), set())


class TestStoreLoading(unittest.TestCase):
    """The store indexes every table, for both request universes."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()
        cls.sample = load_sample_store()

    def test_scored_store_loads_500_requests(self) -> None:
        self.assertEqual(self.store.stats()["requests"], 500)
        self.assertEqual(len(self.store.requests()), 500)
        self.assertEqual(len({r.case_id for r in self.store.requests()}), 500)

    def test_sample_store_loads_37_requests(self) -> None:
        self.assertEqual(self.sample.stats()["requests"], 37)
        self.assertEqual(len(self.sample.requests()), 37)
        self.assertTrue(self.sample.is_sample_universe())
        self.assertFalse(self.store.is_sample_universe())

    def test_request_universes_are_disjoint(self) -> None:
        scored = set(self.store.requests_by_case)
        sample = set(self.sample.requests_by_case)
        self.assertEqual(scored & sample, set())

    def test_shared_tables_have_identical_counts_in_both_stores(self) -> None:
        for table in (
            "case_scopes", "ads", "delivery_report", "outcome_reports",
            "secondary_reports", "ad_limits", "video_segment_metrics", "ab_tests",
            "campaign_briefs",
        ):
            self.assertEqual(
                self.store.stats()[table],
                self.sample.stats()[table],
                f"{table} differs between the two stores",
            )

    def test_store_loads_every_table(self) -> None:
        counts = self.store.stats()
        self.assertEqual(counts["campaign_briefs"], 30)
        self.assertEqual(counts["case_scopes"], 1239)
        self.assertEqual(counts["ads"], 221)
        self.assertEqual(counts["delivery_report"], 2155)
        self.assertEqual(counts["outcome_reports"], 4571)
        self.assertEqual(counts["secondary_reports"], 2193)
        self.assertEqual(counts["ad_limits"], 792)
        self.assertEqual(counts["video_segment_metrics"], 594)
        self.assertEqual(counts["ab_tests"], 210)

    def test_peer_and_campaign_ad_split(self) -> None:
        ads = list(self.store.ads_by_id.values())
        self.assertEqual(sum(1 for a in ads if a.is_campaign), 207)
        self.assertEqual(sum(1 for a in ads if a.is_peer), 14)

    def test_case_scope_eligibility_split(self) -> None:
        # 45 rows have case_id NULL (peer/catalog scopes) and are excluded here.
        client_scopes = [s for s in self.store.scope_by_id.values() if s.case_id]
        self.assertEqual(len(client_scopes), 1194)
        self.assertEqual(sum(1 for s in client_scopes if s.is_eligible), 726)
        self.assertEqual(sum(1 for s in client_scopes if not s.is_eligible), 468)

    def test_every_request_reaches_its_brief(self) -> None:
        for request in self.store.requests():
            self.assertIn(request.campaign_id, self.store.briefs_by_campaign)

    def test_briefs_parse_all_thirty_campaigns(self) -> None:
        self.assertEqual(len(self.store.briefs_by_campaign), 30)
        for campaign_id, brief in self.store.briefs_by_campaign.items():
            self.assertEqual(brief.campaign_id, campaign_id)
            self.assertTrue(brief.brand, f"{campaign_id} has no brand")
            self.assertIsNotNone(brief.total_budget_usd)
            self.assertIsNotNone(brief.testing_allowance_usd)

    def test_every_comparison_has_exactly_two_arms(self) -> None:
        # docs/02 section 2.4: 98 comparisons, all 2-arm.
        self.assertEqual(len(self.store.comparison_by_id), 98)
        for comparison in self.store.comparison_by_id.values():
            self.assertEqual(
                comparison.arm_count,
                2,
                f"{comparison.comparison_id} has {comparison.arm_count} arms",
            )

    def test_fourteen_comparisons_have_a_multi_delivery_arm(self) -> None:
        multi = [
            c for c in self.store.comparison_by_id.values()
            if any(len(v) > 1 for v in c.deliveries_by_arm.values())
        ]
        self.assertEqual(len(multi), 14)

    def test_limit_revision_ladder_shape(self) -> None:
        # 792 rows over 424 (scope, ad) pairs; 174 pairs have three rows.
        pairs: dict[tuple[str, str], int] = {}
        for limits in self.store.limits_by_scope.values():
            for lim in limits:
                key = (lim.scope_id, lim.ad_id)
                pairs[key] = pairs.get(key, 0) + 1
        self.assertEqual(len(pairs), 424)
        self.assertEqual(sum(1 for c in pairs.values() if c == 3), 174)
        self.assertEqual(sum(1 for c in pairs.values() if c == 1), 230)
        self.assertEqual(sum(1 for c in pairs.values() if c == 2), 20)


class TestMeasuredCutoffPopulations(unittest.TestCase):
    """The counts from the sensitivity analysis (docs/17, docs/02 section 2.6)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()

    def _cases(self, predicate) -> set[str]:
        return {c for c in self.store.request_order if predicate(self.store.context(c))}

    def test_cases_with_a_post_cutoff_outcome_row(self) -> None:
        self.assertEqual(len(self._cases(lambda c: c.future_outcome_ids())), 53)

    def test_cases_with_a_post_cutoff_secondary_row(self) -> None:
        self.assertEqual(len(self._cases(lambda c: c.future_secondary_ids())), 11)

    def test_cases_still_holding_a_pending_outcome(self) -> None:
        # 62 rows carry settles_on, but only 31 scored cases are still pending at
        # their own cutoff; the rest have their settled sibling row in view.
        self.assertEqual(len(self._cases(lambda c: c.outcomes_pending())), 31)

    def test_cases_holding_a_pending_secondary(self) -> None:
        self.assertEqual(len(self._cases(lambda c: c.secondary_pending())), 12)

    def test_pending_outcome_rows_total_62(self) -> None:
        rows = [
            o
            for outcomes in self.store.outcomes_by_delivery.values()
            for o in outcomes
            if o.settles_on is not None
        ]
        self.assertEqual(len(rows), 62)

    def test_all_pending_rows_are_null_valued(self) -> None:
        # The schema forces settles_on => count IS NULL.
        for outcomes in self.store.outcomes_by_delivery.values():
            for o in outcomes:
                if o.settles_on is not None:
                    self.assertIsNone(o.count)

    def test_cases_with_a_limit_not_yet_effective_at_the_cutoff(self) -> None:
        cases: set[str] = set()
        for case_id in self.store.request_order:
            request = self.store.request(case_id)
            for scope in self.store.scopes_by_case.get(case_id, ()):
                for lim in self.store.limits_by_scope.get(scope.scope_id, ()):
                    if lim.effective_on > request.as_of:
                        cases.add(case_id)
        self.assertEqual(len(cases), 142)

    def test_cases_with_a_limit_not_yet_reported_at_the_cutoff(self) -> None:
        cases: set[str] = set()
        for case_id in self.store.request_order:
            request = self.store.request(case_id)
            for scope in self.store.scopes_by_case.get(case_id, ()):
                for lim in self.store.limits_by_scope.get(scope.scope_id, ()):
                    if lim.reported_on > request.as_of:
                        cases.add(case_id)
        self.assertEqual(len(cases), 74)


class TestScopeSplitAndPeers(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()

    def test_ineligible_scopes_are_separated_not_dropped(self) -> None:
        ctx = sample_context("case_25", as_of="2026-02-15")
        split = ctx.scopes()
        self.assertTrue(split.ineligible, "case_25 has ineligible scopes")
        for scope in split.ineligible:
            self.assertFalse(scope.is_eligible)
            self.assertIsNone(scope.max_spend_usd)

    def test_eligible_only_ids_exclude_ineligible(self) -> None:
        ctx = sample_context("case_25", as_of="2026-02-15")
        split = ctx.scopes()
        self.assertEqual(split.eligible_ids & {s.scope_id for s in split.ineligible}, set())

    def test_ads_returns_only_campaign_ads(self) -> None:
        for case_id in self.store.request_order[:40]:
            ctx = self.store.context(case_id)
            self.assertTrue(all(a.is_campaign for a in ctx.ads()))

    def test_peer_lookup_finds_a_peer_delivery(self) -> None:
        # delivery_1977 is ad_95 (New Balance), cited by peer-benchmark requests.
        ctx = scored_context("case_68")
        found = ctx.peer("delivery_1977")
        self.assertIsNotNone(found, "delivery_1977 should resolve as a peer extract")
        delivery, ad = found  # type: ignore[misc]
        self.assertTrue(ad.is_peer)
        self.assertEqual(ad.ad_id, "ad_95")

    def test_peer_lookup_returns_none_for_a_client_delivery(self) -> None:
        ctx = sample_context("case_01", as_of="2026-06-05")
        self.assertIsNone(ctx.peer("delivery_01"))

    def test_unknown_case_raises_key_error(self) -> None:
        with self.assertRaises(KeyError):
            self.store.context("case_does_not_exist")


class TestLimitsView(unittest.TestCase):
    def test_limit_known_at_cutoff_excludes_future_reported_rows(self) -> None:
        ctx = sample_context("case_26", as_of="2026-07-10")
        for lim in ctx.limits():
            self.assertLessEqual(lim.reported_on, "2026-07-10")

    def test_limits_carry_their_reason_for_citation(self) -> None:
        ctx = sample_context("case_01", as_of="2026-06-05")
        limits = ctx.limits(scope_id="scope_110", ad_id="ad_12")
        self.assertEqual(len(limits), 1)
        self.assertEqual(limits[0].limit_id, "ad-limit_01")
        self.assertEqual(limits[0].max_spend_usd, 55.0)
        self.assertIn("Boston", limits[0].reason)


class TestSegmentsAndComparisons(unittest.TestCase):
    def test_case_01_segments_are_visible_and_sorted(self) -> None:
        ctx = sample_context("case_01", as_of="2026-06-05")
        segments = ctx.segments("delivery_03")
        self.assertEqual(len(segments), 4)
        starts = [s.segment_start_ms for s in segments]
        self.assertEqual(starts, sorted(starts))

    def test_segment_reference_format(self) -> None:
        ctx = sample_context("case_01", as_of="2026-06-05")
        second = ctx.segments("delivery_03")[1]  # 3000-4000 ms
        self.assertEqual(second.reference, "00:03–00:04")

    def test_case_01_sees_the_boston_comparison(self) -> None:
        ctx = sample_context("case_01", as_of="2026-06-05")
        comparisons = ctx.comparisons()
        self.assertEqual(len(comparisons), 1)
        comparison = comparisons[0]
        self.assertEqual(comparison.comparison_id, "ab-test_01")
        self.assertEqual(comparison.arm_count, 2)
        self.assertIsNotNone(comparison.arm_of("delivery_01"))

    def test_comparison_reported_after_cutoff_is_excluded(self) -> None:
        before = sample_context("case_01", as_of="2026-05-01")
        self.assertEqual(before.comparisons(), ())


class TestParseBrief(unittest.TestCase):
    def test_starbucks_brief_parses(self) -> None:
        text = (config.BRIEFS_DIR / "starbucks.md").read_text(encoding="utf-8")
        brief = parse_brief(text)
        self.assertEqual(brief.campaign_id, "campaign_03")
        self.assertEqual(brief.brand, "Starbucks")
        self.assertEqual(brief.total_budget_usd, 580.0)
        self.assertEqual(brief.testing_allowance_usd, 280.0)
        self.assertIn("first fulfilled", brief.primary_metric.lower())

    def test_att_brief_parses(self) -> None:
        text = (config.BRIEFS_DIR / "att.md").read_text(encoding="utf-8")
        brief = parse_brief(text)
        self.assertEqual(brief.campaign_id, "campaign_06")
        self.assertEqual(brief.brand, "AT&T")
        self.assertEqual(brief.total_budget_usd, 700.0)

    def test_parse_brief_tolerates_missing_fields(self) -> None:
        brief = parse_brief("# Acme · Test\n\nnothing useful here\n")
        self.assertEqual(brief.brand, "Acme")
        self.assertEqual(brief.campaign_id, "")
        self.assertIsNone(brief.total_budget_usd)


class TestStoreConvenience(unittest.TestCase):
    def test_context_defaults_to_request_as_of(self) -> None:
        ctx = sample_context("case_01")
        self.assertEqual(ctx.as_of, "2026-06-05")

    def test_scored_context_defaults_to_request_as_of(self) -> None:
        store = load_store()
        ctx = store.context("case_68")
        self.assertEqual(ctx.as_of, store.request("case_68").as_of)


if __name__ == "__main__":
    unittest.main(verbosity=2)
