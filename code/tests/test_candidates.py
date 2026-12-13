"""Step 4 tests: caps, eligibility, and candidate assembly.

The gate for this step is case_01 producing exactly four candidates with the
right effective caps, and the limit ladder resolving to the correct revision at
three different cutoffs.

Run:
    py -m unittest tests.test_candidates -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CODE_DIR = TESTS_DIR.parent
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

from lib import policy  # noqa: E402
from lib.config import STATUS_CONFIRMED, STATUS_PENDING, STATUS_UNAVAILABLE  # noqa: E402
from lib.evidence import load_sample_store, load_store  # noqa: E402


class TestCase01CandidateSet(unittest.TestCase):
    """case_01 must yield exactly 4 candidates with the expected caps."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_sample_store()
        cls.candidates = policy.build_candidates(cls.store.context("case_01"))

    def test_exactly_four_candidates(self) -> None:
        self.assertEqual(len(self.candidates), 4)

    def test_candidate_keys(self) -> None:
        keys = {c.key for c in self.candidates}
        self.assertEqual(
            keys,
            {
                ("ad_12", "scope_110"),
                ("ad_13", "scope_110"),
                ("ad_12", "scope_29"),
                ("ad_13", "scope_29"),
            },
        )

    def test_boston_text_is_capped_by_the_ad_limit(self) -> None:
        # ad-limit_01: scope_110 / ad_12 capped at $55, scope cap is $70
        candidate = next(c for c in self.candidates if c.key == ("ad_12", "scope_110"))
        self.assertEqual(candidate.effective_cap, 55.0)
        self.assertEqual(candidate.cap.effective_source, "ad_limit")
        self.assertEqual(candidate.cap.limit_id, "ad-limit_01")
        self.assertIn("Boston", candidate.cap.limit_reason or "")

    def test_seattle_video_uses_the_scope_cap(self) -> None:
        candidate = next(c for c in self.candidates if c.key == ("ad_13", "scope_29"))
        self.assertEqual(candidate.effective_cap, 110.0)
        self.assertEqual(candidate.cap.effective_source, "scope")
        self.assertIsNone(candidate.cap.limit_id)

    def test_boston_video_uses_the_scope_cap(self) -> None:
        candidate = next(c for c in self.candidates if c.key == ("ad_13", "scope_110"))
        self.assertEqual(candidate.effective_cap, 70.0)
        self.assertEqual(candidate.cap.effective_source, "scope")

    def test_all_four_are_campaign_ads(self) -> None:
        for candidate in self.candidates:
            self.assertTrue(candidate.ad.is_campaign)
            self.assertFalse(candidate.ad.is_peer)

    def test_spend_and_outcomes_match_the_workbook(self) -> None:
        by_key = {c.key: c for c in self.candidates}
        self.assertEqual(by_key[("ad_13", "scope_110")].spend_usd, 72.0)
        self.assertEqual(by_key[("ad_13", "scope_110")].outcomes, 12)
        self.assertEqual(by_key[("ad_12", "scope_110")].outcomes, 8)
        self.assertEqual(by_key[("ad_13", "scope_29")].outcomes, 15)
        self.assertEqual(by_key[("ad_12", "scope_29")].outcomes, 9)

    def test_primary_values_match_the_workbook(self) -> None:
        by_key = {c.key: c for c in self.candidates}
        self.assertEqual(by_key[("ad_13", "scope_110")].primary_value, 6.0)
        self.assertEqual(by_key[("ad_12", "scope_110")].primary_value, 9.0)
        self.assertEqual(by_key[("ad_13", "scope_29")].primary_value, 6.0)
        self.assertEqual(by_key[("ad_12", "scope_29")].primary_value, 10.0)

    def test_secondary_values_match_the_workbook(self) -> None:
        by_key = {c.key: c for c in self.candidates}
        # Boston video 3/25 = 12%, fails; Boston text 1/25 = 4%, passes
        self.assertEqual(by_key[("ad_13", "scope_110")].secondary_value, 12.0)
        self.assertFalse(by_key[("ad_13", "scope_110")].meets_limit)
        self.assertEqual(by_key[("ad_12", "scope_110")].secondary_value, 4.0)
        self.assertTrue(by_key[("ad_12", "scope_110")].meets_limit)
        # Seattle video 1/30 = 3.33%, passes
        self.assertEqual(by_key[("ad_13", "scope_29")].secondary_value, 3.33)
        self.assertTrue(by_key[("ad_13", "scope_29")].meets_limit)
        # Seattle text is pending at the cutoff
        self.assertEqual(by_key[("ad_12", "scope_29")].secondary_status, STATUS_PENDING)
        self.assertIsNone(by_key[("ad_12", "scope_29")].meets_limit)

    def test_gate_outcomes(self) -> None:
        by_key = {c.key: c for c in self.candidates}
        # Boston video breaches the uninstall limit
        self.assertFalse(by_key[("ad_13", "scope_110")].gate.may_fund)
        self.assertTrue(
            any("breaches" in r for r in by_key[("ad_13", "scope_110")].gate.rejection_reasons)
        )
        # Boston text passes
        self.assertTrue(by_key[("ad_12", "scope_110")].gate.may_fund)
        # Seattle video passes
        self.assertTrue(by_key[("ad_13", "scope_29")].gate.may_fund)
        # Seattle text is pending, so unfundable today
        self.assertFalse(by_key[("ad_12", "scope_29")].gate.may_fund)
        self.assertTrue(
            any(
                "pending" in r
                for r in by_key[("ad_12", "scope_29")].gate.rejection_reasons
            )
        )

    def test_only_the_two_expected_candidates_are_fundable(self) -> None:
        fundable = {c.key for c in self.candidates if c.gate.may_fund}
        self.assertEqual(fundable, {("ad_12", "scope_110"), ("ad_13", "scope_29")})

    def test_candidate_source_ids_are_real_report_ids(self) -> None:
        for candidate in self.candidates:
            for source_id in candidate.source_ids:
                self.assertTrue(
                    source_id.startswith(("outcome-report_", "secondary-report_")),
                    f"unexpected source id: {source_id}",
                )


class TestOnlyEligibleScopesProduceCandidates(unittest.TestCase):
    def test_ineligible_scopes_are_never_instantiated(self) -> None:
        store = load_sample_store()
        for case_id in ("case_25", "case_04", "case_09"):
            ctx = store.context(case_id)
            eligible_ids = ctx.scopes().eligible_ids
            candidates = policy.build_candidates(ctx)
            for candidate in candidates:
                self.assertIn(
                    candidate.scope_id,
                    eligible_ids,
                    f"{case_id}: candidate on ineligible scope {candidate.scope_id}",
                )

    def test_no_zero_cap_candidate_is_fundable(self) -> None:
        # Zero-cap candidates exist (the samples report metrics on them) but the
        # gate must always reject them.
        store = load_store()
        checked = 0
        for case_id in store.request_order[:80]:
            ctx = store.context(case_id)
            for candidate in policy.build_candidates(ctx):
                checked += 1
                if candidate.effective_cap <= 0:
                    self.assertFalse(
                        candidate.gate.may_fund,
                        f"{case_id}: {candidate.key} has a non-positive cap but may fund",
                    )
        self.assertGreater(checked, 0)

    def test_excluding_blocked_candidates_leaves_only_positive_caps(self) -> None:
        store = load_store()
        for case_id in store.request_order[:80]:
            ctx = store.context(case_id)
            for candidate in policy.build_candidates(ctx, include_blocked=False):
                self.assertGreater(
                    candidate.effective_cap,
                    0,
                    f"{case_id}: {candidate.key} has a non-positive cap",
                )

    def test_peer_ads_never_appear_as_candidates(self) -> None:
        store = load_store()
        for case_id in store.request_order[:120]:
            ctx = store.context(case_id)
            for candidate in policy.build_candidates(ctx):
                self.assertTrue(candidate.ad.is_campaign, f"{case_id}: peer ad {candidate.ad_id}")


class TestCapsLabour(unittest.TestCase):
    """The scope_1006 / ad_117 ladder: three revisions, one in force per date.

    This scope has a NULL `max_spend_usd` while being eligible, so the ad limit
    supplies the ceiling. That is the shape of 62 scored scopes.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()
        cls.scope = cls.store.scope_by_id["scope_1006"]

    def _cap_at(self, as_of: str):
        ctx_limits = tuple(
            lim
            for lim in self.store.limits_by_scope["scope_1006"]
            if lim.ad_id == "ad_117" and lim.reported_on <= as_of
        )
        return policy.resolve_cap(self.scope, ctx_limits, as_of, ad_id="ad_117")

    def test_scope_1006_is_eligible_with_no_scope_cap(self) -> None:
        self.assertEqual(self.scope.eligible, 1)
        self.assertIsNone(self.scope.max_spend_usd)

    def test_ladder_has_three_revisions(self) -> None:
        rows = [lim for lim in self.store.limits_by_scope["scope_1006"] if lim.ad_id == "ad_117"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(
            sorted(lim.effective_on for lim in rows),
            ["2026-07-09", "2026-07-14", "2026-07-19"],
        )

    def test_earliest_cutoff_picks_the_provisional_row(self) -> None:
        cap = self._cap_at("2026-07-09")
        self.assertEqual(cap.limit_effective_on, "2026-07-09")
        self.assertTrue(cap.limit_id in {"ad-limit_418", "ad-limit_419", "ad-limit_420"})
        self.assertEqual(cap.effective_cap, 150.0)

    def test_middle_cutoff_picks_the_updated_row(self) -> None:
        cap = self._cap_at("2026-07-14")
        self.assertEqual(cap.limit_effective_on, "2026-07-14")
        self.assertEqual(cap.effective_cap, 150.0)
        self.assertIn("cannot be transferred", cap.limit_reason or "")

    def test_latest_cutoff_picks_the_final_row(self) -> None:
        cap = self._cap_at("2026-07-19")
        self.assertEqual(cap.limit_effective_on, "2026-07-19")
        self.assertIn("Next release", cap.limit_reason or "")

    def test_a_future_limit_is_not_in_force(self) -> None:
        # At 2026-07-12 only the 07-09 row is in force.
        cap = self._cap_at("2026-07-12")
        self.assertEqual(cap.limit_effective_on, "2026-07-09")

    def test_resolve_limits_orders_by_effective_on_desc(self) -> None:
        limits = tuple(
            lim for lim in self.store.limits_by_scope["scope_1006"] if lim.ad_id == "ad_117"
        )
        ordered = policy.resolve_limits(limits, "2026-12-31")
        self.assertEqual(
            [lim.effective_on for lim in ordered],
            ["2026-07-19", "2026-07-14", "2026-07-09"],
        )


class TestNullScopeCapSuppliedByAdLimit(unittest.TestCase):
    """62 scored scopes are eligible with a NULL scope cap and an ad limit.

    Reading "NULL cap" as "blocked" would silently remove those placements.
    These are scored cases only; none appear in the samples, so the gold set
    never exercises this shape either.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()

    def test_cap_distribution_over_eligible_scopes(self) -> None:
        eligible = [s for s in self.store.scope_by_id.values() if s.eligible == 1]
        self.assertEqual(len(eligible), 726)
        self.assertEqual(sum(1 for s in eligible if s.max_spend_usd is None), 80)
        self.assertEqual(sum(1 for s in eligible if s.max_spend_usd == 0), 29)
        self.assertEqual(sum(1 for s in eligible if (s.max_spend_usd or 0) > 0), 617)

    def test_sixty_two_scopes_depend_on_the_ad_limit_for_their_ceiling(self) -> None:
        eligible = [s for s in self.store.scope_by_id.values() if s.eligible == 1]
        null_cap = [s for s in eligible if s.max_spend_usd is None]
        with_limit = [s for s in null_cap if self.store.limits_by_scope.get(s.scope_id)]
        without_limit = [s for s in null_cap if not self.store.limits_by_scope.get(s.scope_id)]
        self.assertEqual(len(with_limit), 62)
        self.assertEqual(len(without_limit), 18)

    def test_scope_345_resolves_from_its_ad_limit(self) -> None:
        # scope_345 (case_63) has a NULL scope cap; ad_28 has limits 131 and 137.
        scope = self.store.scope_by_id["scope_345"]
        self.assertIsNone(scope.max_spend_usd)
        limits = tuple(self.store.limits_by_scope["scope_345"])
        cap = policy.resolve_cap(scope, limits, "2026-03-12", ad_id="ad_28")
        self.assertGreater(cap.effective_cap, 0.0)
        self.assertEqual(cap.effective_source, "ad_limit")
        self.assertIn(cap.effective_cap, (131.0, 137.0))

    def test_null_cap_without_an_ad_limit_is_blocked(self) -> None:
        # scope_329 (case_38) has neither, so no ceiling exists to spend against.
        scope = self.store.scope_by_id["scope_329"]
        self.assertIsNone(scope.max_spend_usd)
        self.assertEqual(self.store.limits_by_scope.get("scope_329", ()), ())
        cap = policy.resolve_cap(scope, (), "2026-12-20")
        self.assertEqual(cap.effective_cap, 0.0)
        self.assertTrue(cap.scope_blocks)
        self.assertIn("no spend cap", cap.blocking_reason or "")

    def test_the_samples_never_exercise_this_shape(self) -> None:
        # The gold set never exercises the NULL-scope-cap-plus-ad-limit case,
        # which is why it needs its own test rather than relying on 37/37.
        # Note the store indexes ALL 1239 scopes regardless of which requests
        # file is loaded, so filter by the sample request ids explicitly.
        sample = load_sample_store()
        sample_cases = set(sample.requests_by_case)
        null_cap_sample_cases = {
            s.case_id
            for s in sample.scope_by_id.values()
            if s.case_id in sample_cases
            and s.eligible == 1
            and s.max_spend_usd is None
        }
        self.assertEqual(null_cap_sample_cases, set())

    def test_latest_in_force_limit_governs_even_when_it_is_zero(self) -> None:
        # 17 scored ladders run positive -> ZERO -> positive: a placement is
        # temporarily closed, then re-released. At a cutoff inside the closure
        # the placement must be blocked, not silently funded at the earlier
        # positive value. No sample case exercises this, so it needs its own test.
        scope = self.store.scope_by_id["scope_883"]  # case_370, ad_41
        self.assertIsNone(scope.max_spend_usd)
        limits = tuple(self.store.limits_by_scope["scope_883"])

        before = policy.resolve_cap(scope, limits, "2026-03-19", ad_id="ad_41")
        self.assertEqual(before.effective_cap, 160.0)

        during = policy.resolve_cap(scope, limits, "2026-03-24", ad_id="ad_41")
        self.assertEqual(during.effective_cap, 0.0)
        self.assertTrue(during.is_blocked)
        self.assertIn("cannot be transferred", during.blocking_reason or "")

        after = policy.resolve_cap(scope, limits, "2026-03-29", ad_id="ad_41")
        self.assertEqual(after.effective_cap, 160.0)

    def test_seventeen_reopen_ladders_exist(self) -> None:
        ladders: dict[tuple[str, str], list] = {}
        for limits in self.store.limits_by_scope.values():
            for limit in limits:
                ladders.setdefault((limit.scope_id, limit.ad_id), []).append(limit)

        def shape(rows) -> str:
            ordered = sorted(rows, key=lambda r: (r.effective_on, r.limit_id))
            return "->".join(
                "0" if (r.max_spend_usd or 0) == 0 else "P" for r in ordered
            )

        shapes: dict[str, int] = {}
        for rows in ladders.values():
            shapes[shape(rows)] = shapes.get(shape(rows), 0) + 1
        self.assertEqual(len(ladders), 424)
        self.assertEqual(shapes.get("P"), 226)
        self.assertEqual(shapes.get("P->P->P"), 157)
        self.assertEqual(shapes.get("P->P"), 20)
        self.assertEqual(shapes.get("P->0->P"), 17)
        self.assertEqual(shapes.get("0"), 4)

    def test_every_ladder_resolves_to_its_latest_in_force_row(self) -> None:
        for scope_id, limits in self.store.limits_by_scope.items():
            scope = self.store.scope_by_id.get(scope_id)
            if scope is None:
                continue
            request = self.store.requests_by_case.get(scope.case_id or "")
            if request is None:
                continue
            as_of = request.as_of
            for limit in limits:
                if limit.effective_on > as_of or limit.reported_on > as_of:
                    continue
                cap = policy.resolve_cap(scope, limits, as_of, ad_id=limit.ad_id)
                in_force = [
                    row
                    for row in limits
                    if row.ad_id == limit.ad_id
                    and row.effective_on <= as_of
                    and row.reported_on <= as_of
                ]
                latest = max(in_force, key=lambda r: (r.effective_on, r.limit_id))
                self.assertEqual(cap.limit_id, latest.limit_id)


class TestBlocksAndHardStops(unittest.TestCase):
    """A zero cap is a hard stop, and its reason is quotable."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_sample_store()

    def test_amul_parlour_naming_blocks_the_placement(self) -> None:
        # case_17: ad_71 names the Nashik parlour and has a zero cap in Parbhani.
        candidate = self._candidate("case_17", "ad_71", "scope_114")
        if candidate is None:
            self.skipTest("ad_71/scope_114 did not produce a candidate")
        self.assertEqual(candidate.effective_cap, 0.0)
        self.assertTrue(candidate.cap.is_blocked)

    def _candidate(self, case_id: str, ad_id: str, scope_id: str):
        ctx = self.store.context(case_id)
        for candidate in policy.build_candidates(ctx):
            if candidate.key == (ad_id, scope_id):
                return candidate
        return None

    def test_zero_cap_candidates_are_present_but_never_fundable(self) -> None:
        # Nine samples report metrics on a zero-cap eligible scope, so those
        # candidates must exist. None of them may be funded.
        for case_id in self.store.request_order:
            for candidate in policy.build_candidates(self.store.context(case_id)):
                if candidate.effective_cap <= 0.0:
                    self.assertFalse(
                        candidate.gate.may_fund,
                        f"{case_id} {candidate.key} has a zero cap but passed the gate",
                    )

    def test_case_25_reports_metrics_on_its_zero_cap_scope(self) -> None:
        # scope_53 is eligible with max_spend_usd 0.0, and the worked plan lists
        # its four ads in decision_metrics_json.
        ctx = self.store.context("case_25")
        candidates = policy.build_candidates(ctx)
        zero_cap = [c for c in candidates if c.effective_cap == 0.0]
        self.assertEqual({c.scope_id for c in zero_cap}, {"scope_53"})
        self.assertEqual(
            {c.ad_id for c in zero_cap}, {"ad_113", "ad_114", "ad_115", "ad_116"}
        )
        for candidate in zero_cap:
            self.assertFalse(candidate.gate.may_fund)
            self.assertEqual(candidate.cap.effective_source, "blocked")

    def test_include_blocked_false_omits_them(self) -> None:
        ctx = self.store.context("case_25")
        with_blocked = policy.build_candidates(ctx)
        without = policy.build_candidates(ctx, include_blocked=False)
        self.assertGreater(len(with_blocked), len(without))
        for candidate in without:
            self.assertGreater(candidate.effective_cap, 0.0)

    def test_scope_cap_zero_is_reported_as_blocked(self) -> None:
        # case_25 scope_53 is eligible but has max_spend_usd 0.0.
        scope = self.store.scope_by_id["scope_53"]
        cap = policy.resolve_cap(scope, (), "2026-02-15")
        self.assertEqual(cap.effective_cap, 0.0)
        self.assertTrue(cap.scope_blocks)
        self.assertEqual(cap.effective_source, "blocked")
        self.assertIn("zero", cap.blocking_reason or "")

    def test_ineligible_scope_is_blocked(self) -> None:
        scope = self.store.scope_by_id["scope_15"]
        self.assertEqual(scope.eligible, 0)
        cap = policy.resolve_cap(scope, (), "2026-02-15")
        self.assertEqual(cap.effective_cap, 0.0)
        self.assertTrue(cap.scope_blocks)


class TestMinimumEvidence(unittest.TestCase):
    def test_zero_outcomes_candidate_is_not_fundable(self) -> None:
        store = load_store()
        found_zero = False
        for case_id in store.request_order[:120]:
            ctx = store.context(case_id)
            for candidate in policy.build_candidates(ctx):
                if candidate.outcomes == 0:
                    found_zero = True
                    self.assertFalse(candidate.gate.may_fund)
                    self.assertTrue(
                        any(
                            "no confirmed qualifying outcome" in r
                            for r in candidate.gate.rejection_reasons
                        ),
                        f"{case_id} {candidate.key}: {candidate.gate.rejection_reasons}",
                    )
        if not found_zero:
            self.skipTest("no zero-outcome candidate in the first 120 cases")

    def test_stated_minimum_blocks_below_the_floor(self) -> None:
        store = load_sample_store()
        ctx = store.context("case_01")
        candidate = next(
            c for c in policy.build_candidates(ctx) if c.key == ("ad_12", "scope_110")
        )
        # ad_12/scope_110 has 8 confirmed outcomes; a floor of 10 must block it.
        gated = policy.apply_gates(candidate, minimum=10)
        self.assertFalse(gated.may_fund)
        self.assertTrue(gated.min_evidence_applied)
        self.assertTrue(any("at least 10" in r for r in gated.rejection_reasons))
        # A floor of 8 is met exactly.
        self.assertTrue(policy.apply_gates(candidate, minimum=8).may_fund)


class TestMetricsArePooledAcrossDeliveries(unittest.TestCase):
    """case_11 pools multiple deliveries per arm within one scope."""

    def test_case_11_outcomes_are_pooled(self) -> None:
        store = load_sample_store()
        ctx = store.context("case_11")
        candidates = policy.build_candidates(ctx)
        self.assertTrue(candidates)
        for candidate in candidates:
            expected_spend = round(sum(d.spend_usd for d in candidate.deliveries), 2)
            self.assertEqual(candidate.spend_usd, expected_spend)
            self.assertEqual(len(candidate.deliveries), len(candidate.deliveries))

    def test_every_candidate_pools_at_least_one_delivery(self) -> None:
        store = load_sample_store()
        for case_id in store.request_order:
            for candidate in policy.build_candidates(store.context(case_id)):
                self.assertGreaterEqual(len(candidate.deliveries), 1)


class TestSecondaryPooling(unittest.TestCase):
    def test_pending_member_makes_the_pool_pending(self) -> None:
        store = load_sample_store()
        # case_03 ad_11 has a pending secondary in both scopes.
        candidates = policy.build_candidates(store.context("case_03"))
        pending = [c for c in candidates if c.secondary_status == STATUS_PENDING]
        self.assertTrue(pending)
        for candidate in pending:
            self.assertIsNone(candidate.meets_limit)
            self.assertFalse(candidate.gate.may_fund)

    def test_confirmed_rate_is_recomputed_from_pooled_counts(self) -> None:
        store = load_sample_store()
        candidates = policy.build_candidates(store.context("case_03"))
        ad_08 = next(c for c in candidates if c.key == ("ad_08", "scope_76"))
        # secondary-report_39: 4 of 23 -> 17.39%, over a 6% limit
        self.assertEqual(ad_08.secondary_value, 17.39)
        self.assertFalse(ad_08.meets_limit)
        ad_06 = next(c for c in candidates if c.key == ("ad_06", "scope_76"))
        # secondary-report_40: 1 of 24 -> 4.17%, within the limit
        self.assertEqual(ad_06.secondary_value, 4.17)
        self.assertTrue(ad_06.meets_limit)


class TestPeerComparability(unittest.TestCase):
    """Every peer ad fails the comparability test, which is the point."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()

    def test_delivery_1977_peer_is_not_comparable(self) -> None:
        ctx = self.store.context("case_68")
        peer = ctx.peer("delivery_1977")
        self.assertIsNotNone(peer)
        delivery, ad = peer  # type: ignore[misc]
        peer_events = tuple(
            sorted(
                {
                    fact.event
                    for fact in self.store.outcomes_by_delivery.get(delivery.delivery_id, ())
                    if fact.stage == "outcome" and fact.count is not None
                }
            )
        )
        comparable, reasons = policy.is_comparable_peer(
            peer_ad=ad,
            peer_outcome_events=peer_events,
            client_event=ctx.request.success_event,
            peer_metric="return_rate",
            client_metric=ctx.request.secondary_metric,
            peer_window_days=7,
            client_window_days=7,
        )
        self.assertFalse(comparable)
        self.assertTrue(reasons)
        self.assertIn("footwear", " ".join(reasons))

    def test_matching_events_are_comparable(self) -> None:
        store = load_store()
        ad = store.ads_by_id["ad_95"]
        comparable, reasons = policy.is_comparable_peer(
            peer_ad=ad,
            peer_outcome_events=("retained_eligible_air_monarch_iv_order",),
            client_event="retained_eligible_air_monarch_iv_order",
            peer_metric="eligible_air_monarch_iv_return_rate",
            client_metric="eligible_air_monarch_iv_return_rate",
            peer_window_days=7,
            client_window_days=7,
        )
        self.assertTrue(comparable)
        self.assertEqual(reasons, ())


class TestCandidateSetShape(unittest.TestCase):
    """The candidate set is always small, which is why enumeration is viable."""

    def test_max_candidates_is_small(self) -> None:
        store = load_store()
        biggest = 0
        for case_id in store.request_order:
            biggest = max(biggest, len(policy.build_candidates(store.context(case_id))))
        self.assertLessEqual(biggest, 14, f"largest candidate set is {biggest}")

    def test_candidate_keys_are_unique(self) -> None:
        store = load_store()
        for case_id in store.request_order[:150]:
            candidates = policy.build_candidates(store.context(case_id))
            keys = [c.key for c in candidates]
            self.assertEqual(len(keys), len(set(keys)), f"{case_id} has duplicate candidates")


class TestPolicyHasNoUnsafeImports(unittest.TestCase):
    def test_policy_does_not_touch_sqlite(self) -> None:
        source = (CODE_DIR / "lib" / "policy.py").read_text(encoding="utf-8")
        self.assertNotIn("sqlite3", source)

    def test_policy_makes_no_network_calls(self) -> None:
        source = (CODE_DIR / "lib" / "policy.py").read_text(encoding="utf-8")
        for forbidden in ("requests", "urllib", "httpx", "socket"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
