"""Step 3 tests: the metric math library.

Every expected value here is either hand-computed from a specific database row
or taken from a worked sample. The boundary tests are the important ones: a
value exactly at a limit must pass, and a missing value must never be treated
as a pass.

Run:
    py -m unittest tests.test_calc -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CODE_DIR = TESTS_DIR.parent
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

from lib import calc  # noqa: E402
from lib.config import (  # noqa: E402
    OP_GE,
    OP_LE,
    STATUS_CONFIRMED,
    STATUS_PENDING,
    STATUS_PROJECTED,
    STATUS_UNAVAILABLE,
)


class TestCostPerOutcome(unittest.TestCase):
    def test_case_01_boston_video(self) -> None:
        # delivery_01: spend 72.0, first_fulfilled_attributed_app_order 12
        result = calc.cost_per_outcome(72.0, 12)
        self.assertEqual(result.value, 6.0)
        self.assertEqual(result.status, STATUS_CONFIRMED)
        self.assertEqual(result.unit, "USD")

    def test_case_01_boston_text(self) -> None:
        # delivery_02: spend 72.0, outcomes 8
        self.assertEqual(calc.cost_per_outcome(72.0, 8).value, 9.0)

    def test_case_01_seattle_video(self) -> None:
        # delivery_03: spend 90.0, outcomes 15
        self.assertEqual(calc.cost_per_outcome(90.0, 15).value, 6.0)

    def test_case_01_seattle_text(self) -> None:
        # delivery_04: spend 90.0, outcomes 9
        self.assertEqual(calc.cost_per_outcome(90.0, 9).value, 10.0)

    def test_case_02_repeating_decimal_rounds_to_two(self) -> None:
        # delivery_18: 62.0 / 13 = 4.769... -> 4.77 (matches the sample)
        self.assertEqual(calc.cost_per_outcome(62.0, 13).value, 4.77)

    def test_pending_outcomes_is_pending_not_zero(self) -> None:
        result = calc.cost_per_outcome(90.0, None)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_PENDING)

    def test_zero_outcomes_is_unavailable_not_zero(self) -> None:
        # The AT&T brief: report spend and zero outcomes, leave the ratio blank.
        result = calc.cost_per_outcome(80.0, 0)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_UNAVAILABLE)

    def test_zero_spend_is_unavailable(self) -> None:
        result = calc.cost_per_outcome(0.0, 5)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_UNAVAILABLE)


class TestNetValue(unittest.TestCase):
    """Net contribution: outcomes * unit_value - incentive * outcomes - spend."""

    def test_case_12_reproduces_the_gold_value(self) -> None:
        # 19 retained playset orders at $26 with $58 observed spend
        # -> 19 * 26 - 58 = 436, which is exactly the sample's reported value.
        result = calc.net_value(19, 26.0, None, spend_usd=58.0)
        self.assertEqual(result.value, 436.0)

    def test_case_12_second_row(self) -> None:
        # 16 * 26 - 73 = 343
        self.assertEqual(calc.net_value(16, 26.0, None, spend_usd=73.0).value, 343.0)

    def test_case_27_reproduces_the_gold_value(self) -> None:
        # 19 coastal orders at $42 with $71 spend -> 19 * 42 - 71 = 727
        self.assertEqual(calc.net_value(19, 42.0, None, spend_usd=71.0).value, 727.0)
        # and 18 * 42 - 68 = 688
        self.assertEqual(calc.net_value(18, 42.0, None, spend_usd=68.0).value, 688.0)

    def test_spend_is_optional(self) -> None:
        # Gross contribution when no spend is supplied.
        self.assertEqual(calc.net_value(10, 20.0).value, 200.0)

    def test_incentive_is_deducted_per_unit(self) -> None:
        self.assertEqual(calc.net_value(10, 20.0, 5.0, spend_usd=0.0).value, 150.0)

    def test_pending_outcomes_is_pending(self) -> None:
        self.assertEqual(calc.net_value(None, 26.0, None, 58.0).status, STATUS_PENDING)

    def test_missing_unit_value_is_unavailable(self) -> None:
        self.assertEqual(
            calc.net_value(10, None, None, 58.0).status, STATUS_UNAVAILABLE
        )

    def test_net_value_per_dollar_case_12(self) -> None:
        # Midwest 436 + 343 = 779 net on 58 + 73 = 131 spend -> 5.9465... -> 5.95
        # The sample's rationale quotes 5.39 and 4.70 for the booked cohorts.
        self.assertEqual(calc.net_value_per_dollar(779.0, 131.0).value, 5.95)

    def test_net_value_per_dollar_zero_spend(self) -> None:
        self.assertEqual(
            calc.net_value_per_dollar(500.0, 0.0).status, STATUS_UNAVAILABLE
        )


class TestRate(unittest.TestCase):
    def test_case_01_boston_video_uninstall(self) -> None:
        # secondary-report_01: 3 / 25 = 12.0%
        result = calc.rate(3, 25, window_days=7)
        self.assertEqual(result.value, 12.0)
        self.assertEqual(result.window_days, 7)

    def test_case_01_boston_text_uninstall(self) -> None:
        # secondary-report_02: 1 / 25 = 4.0%
        self.assertEqual(calc.rate(1, 25).value, 4.0)

    def test_case_01_seattle_video_uninstall(self) -> None:
        # secondary-report_03: 1 / 30 = 3.333... -> 3.33 (matches the sample)
        self.assertEqual(calc.rate(1, 30).value, 3.33)

    def test_case_25_exact_floor_rate(self) -> None:
        # secondary-report_462: 47 / 50 = 94.0 exactly
        self.assertEqual(calc.rate(47, 50).value, 94.0)

    def test_case_25_one_fewer(self) -> None:
        # 46 / 50 = 92.0
        self.assertEqual(calc.rate(46, 50).value, 92.0)

    def test_pending_numerator_is_pending(self) -> None:
        result = calc.rate(None, 28, window_days=7)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_PENDING)
        self.assertEqual(result.denominator, 28)

    def test_zero_numerator_is_a_measured_zero(self) -> None:
        result = calc.rate(0, 28)
        self.assertEqual(result.value, 0.0)
        self.assertEqual(result.status, STATUS_CONFIRMED)

    def test_zero_denominator_is_unavailable(self) -> None:
        result = calc.rate(3, 0)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_UNAVAILABLE)

    def test_none_denominator_is_unavailable(self) -> None:
        result = calc.rate(3, None)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_UNAVAILABLE)

    def test_case_08_stress_candidate(self) -> None:
        # 1 / 16 = 6.25%
        self.assertEqual(calc.rate(1, 16).value, 6.25)

    def test_case_03_late_orders(self) -> None:
        # 4 / 23 = 17.391... -> 17.39 ; 1 / 24 = 4.166... -> 4.17
        self.assertEqual(calc.rate(4, 23).value, 17.39)
        self.assertEqual(calc.rate(1, 24).value, 4.17)


class TestMeetsBoundaries(unittest.TestCase):
    """The single most important behaviour: boundary equality passes."""

    def test_ceiling_exact_pass(self) -> None:
        self.assertTrue(calc.meets(8.0, OP_LE, 8.0))

    def test_ceiling_just_over_fails(self) -> None:
        self.assertFalse(calc.meets(8.01, OP_LE, 8.0))

    def test_ceiling_under_passes(self) -> None:
        self.assertTrue(calc.meets(4.0, OP_LE, 10.0))

    def test_floor_exact_pass_case_25(self) -> None:
        # 94.0 against a >= 94 floor passes; the reviewer was wrong.
        self.assertTrue(calc.meets(94.0, OP_GE, 94.0))

    def test_floor_just_under_fails_case_25(self) -> None:
        self.assertFalse(calc.meets(92.0, OP_GE, 94.0))

    def test_floor_over_passes(self) -> None:
        self.assertTrue(calc.meets(95.0, OP_GE, 94.0))

    def test_missing_value_is_not_a_pass(self) -> None:
        self.assertIsNone(calc.meets(None, OP_LE, 8.0))
        self.assertIsNone(calc.meets(5.0, OP_LE, None))

    def test_unknown_operator_raises(self) -> None:
        with self.assertRaises(ValueError):
            calc.meets(5.0, "==", 8.0)


class TestCapOf(unittest.TestCase):
    def test_case_01_boston_text_binds_at_the_ad_limit(self) -> None:
        # scope_110 cap 70, ad-limit_01 caps ad_12 at 55 -> 55
        self.assertEqual(calc.cap_of(70.0, 55.0), 55.0)

    def test_case_01_seattle_video_uses_the_scope_cap(self) -> None:
        # scope_29 cap 110, no ad limit -> 110
        self.assertEqual(calc.cap_of(110.0, None), 110.0)

    def test_zero_ad_limit_is_a_hard_stop(self) -> None:
        # ad-limit_02..04: "The creative names the other market's parlour."
        self.assertEqual(calc.cap_of(100.0, 0.0), 0.0)

    def test_null_scope_cap_is_supplied_by_the_ad_limit(self) -> None:
        # 62 eligible scopes carry a NULL max_spend_usd and rely on the ad limit.
        # A NULL scope cap means "the scope states no ceiling of its own", not
        # "blocked": treating it as zero would silently drop those placements.
        self.assertEqual(calc.cap_of(None, 55.0), 55.0)

    def test_null_on_both_sides_is_blocked(self) -> None:
        self.assertEqual(calc.cap_of(None, None), 0.0)

    def test_scope_cap_zero_still_blocks_even_with_an_ad_limit(self) -> None:
        # A scope cap of 0 is a closed placement, not an unspecified one.
        self.assertEqual(calc.cap_of(0.0, 55.0), 0.0)

    def test_negative_scope_cap_blocks(self) -> None:
        self.assertEqual(calc.cap_of(-5.0, 55.0), 0.0)

    def test_zero_scope_cap_blocks(self) -> None:
        # case_25 scope_53 has max_spend_usd 0.0 while eligible
        self.assertEqual(calc.cap_of(0.0, None), 0.0)

    def test_scope_cap_smaller_binds(self) -> None:
        self.assertEqual(calc.cap_of(30.0, 55.0), 30.0)

    def test_case_16_london_ad_cap(self) -> None:
        # ad-limit_05: scope_93 cap 75, ad_69 capped at 30 -> 30
        self.assertEqual(calc.cap_of(75.0, 30.0), 30.0)


class TestMinEvidence(unittest.TestCase):
    def test_zero_outcomes_blocks(self) -> None:
        self.assertFalse(calc.min_evidence_met(0, None))

    def test_pending_outcomes_block(self) -> None:
        self.assertFalse(calc.min_evidence_met(None, None))

    def test_any_confirmed_outcome_passes_by_default(self) -> None:
        self.assertTrue(calc.min_evidence_met(1, None))

    def test_stated_minimum_applies(self) -> None:
        self.assertFalse(calc.min_evidence_met(3, 5))
        self.assertTrue(calc.min_evidence_met(5, 5))
        self.assertTrue(calc.min_evidence_met(6, 5))


class TestDerivedNumbers(unittest.TestCase):
    def test_max_tolerable_case_03(self) -> None:
        # 23-unit cohort, 6% ceiling -> floor(6 * 23 / 100) = floor(1.38) = 1
        self.assertEqual(calc.max_tolerable(23, 6.0, OP_LE), 1)

    def test_max_tolerable_exact_boundary(self) -> None:
        # 20-unit cohort, 5% ceiling -> exactly 1
        self.assertEqual(calc.max_tolerable(20, 5.0, OP_LE), 1)

    def test_max_tolerable_zero_when_any_failure_breaches(self) -> None:
        # 10-unit cohort, 9% ceiling -> floor(0.9) = 0
        self.assertEqual(calc.max_tolerable(10, 9.0, OP_LE), 0)

    def test_cushion_points_case_21(self) -> None:
        # 10% ceiling: 5.88 -> 4.12 points, 5.56 -> 4.44 points
        self.assertEqual(calc.cushion_points(5.88, 10.0), 4.12)
        self.assertEqual(calc.cushion_points(5.56, 10.0), 4.44)

    def test_cushion_points_negative_when_failing(self) -> None:
        self.assertEqual(calc.cushion_points(12.0, 10.0), -2.0)

    def test_stress_case_08(self) -> None:
        # Baseline 1/16 = 6.25% passes the 9% limit. stress() adds delta to the
        # numerator, so stress(1, 16, delta=1) is the stressed 2/16 = 12.5%,
        # which fails. This is exactly the case_08 question.
        self.assertEqual(calc.rate(1, 16).value, 6.25)
        self.assertTrue(calc.meets(6.25, OP_LE, 9.0))
        stressed_value, passes = calc.stress(1, 16, delta=1, operator=OP_LE, limit=9.0)
        self.assertEqual(stressed_value, 12.5)
        self.assertFalse(passes)

    def test_stress_does_not_change_the_denominator(self) -> None:
        # The cohort size is held fixed, as the request requires.
        value, _ = calc.stress(1, 16, delta=1, limit=None)
        self.assertEqual(value, 12.5)  # 2/16, not 2/17

    def test_stress_case_25(self) -> None:
        # 47/50 = 94.0 passes a >= 94 floor; one fewer -> 46/50 = 92.0 fails
        value_ok, passes_ok = calc.stress(46, 50, delta=1, operator=OP_GE, limit=94.0)
        self.assertEqual(value_ok, 94.0)
        self.assertTrue(passes_ok)
        value_bad, passes_bad = calc.stress(45, 50, delta=1, operator=OP_GE, limit=94.0)
        self.assertEqual(value_bad, 92.0)
        self.assertFalse(passes_bad)

    def test_per_hundred_case_05(self) -> None:
        # West Midlands 41.51 and London 28.57 claims per $100
        self.assertEqual(calc.per_hundred(41.51 * 100 / 100, 100.0), 41.51)
        self.assertEqual(calc.per_hundred(40.0, 140.0), 28.57)

    def test_per_hundred_none_on_zero_spend(self) -> None:
        self.assertIsNone(calc.per_hundred(10, 0))

    def test_cta_per_100_case_34(self) -> None:
        # opening 7 / 980 = 0.714 -> 0.71 ; selector 29 / 549 = 5.282 -> 5.28
        self.assertEqual(calc.cta_per_100(980, 7), 0.71)
        self.assertEqual(calc.cta_per_100(549, 29), 5.28)

    def test_cta_per_100_case_01_segments(self) -> None:
        # video-segment_01: 1180 starts, 14 clicks -> 1.19
        # video-segment_02: 690 starts, 36 clicks -> 5.22
        self.assertEqual(calc.cta_per_100(1180, 14), 1.19)
        self.assertEqual(calc.cta_per_100(690, 36), 5.22)

    def test_cta_per_100_none_on_zero_playbacks(self) -> None:
        self.assertIsNone(calc.cta_per_100(0, 5))
        self.assertIsNone(calc.cta_per_100(500, None))

    def test_shortfall_case_637(self) -> None:
        # $25 per arm, two arms = $50, against $30 available -> $20 short
        self.assertEqual(calc.shortfall(30.0, 25.0, arms=2), 20.0)

    def test_shortfall_zero_when_it_fits_case_636(self) -> None:
        # $50 needed against $60 available -> fits, shortfall <= 0
        self.assertLessEqual(calc.shortfall(60.0, 25.0, arms=2) or 0.0, 0.0)

    def test_test_cost_two_arms_no_fee(self) -> None:
        self.assertEqual(calc.test_cost(25.0, arms=2), 50.0)

    def test_test_cost_includes_a_one_time_fee(self) -> None:
        self.assertEqual(calc.test_cost(25.0, arms=2, one_time_fee_usd=10.0), 60.0)

    def test_fits_budget_case_636_and_637(self) -> None:
        self.assertTrue(calc.fits_budget(60.0, 50.0))       # case_636
        self.assertFalse(calc.fits_budget(30.0, 50.0))      # case_637

    def test_fits_budget_exact_is_true(self) -> None:
        self.assertTrue(calc.fits_budget(50.0, 50.0))

    def test_fits_budget_none_inputs(self) -> None:
        self.assertIsNone(calc.fits_budget(None, 50.0))
        self.assertIsNone(calc.fits_budget(60.0, None))


class TestProjection(unittest.TestCase):
    def test_project_floor_truncates_not_rounds(self) -> None:
        self.assertEqual(calc.project_floor(3.99).value, 3.0)
        self.assertEqual(calc.project_floor(3.01).value, 3.0)

    def test_project_floor_half_does_not_round_up(self) -> None:
        # round() would give 4 here; a projection must not over-promise
        self.assertEqual(calc.project_floor(3.5).value, 3.0)

    def test_project_floor_with_unit_cost(self) -> None:
        # 150 budget at 4.21 per unit -> floor(35.63) = 35 units
        self.assertEqual(calc.project_floor(150.0, unit=4.21).value, 35.0)

    def test_project_floor_status(self) -> None:
        self.assertEqual(calc.project_floor(3.9).status, STATUS_PROJECTED)

    def test_project_floor_none_is_pending(self) -> None:
        self.assertEqual(calc.project_floor(None).status, STATUS_PENDING)

    def test_project_floor_zero_unit_is_unavailable(self) -> None:
        self.assertEqual(
            calc.project_floor(100.0, unit=0.0).status, STATUS_UNAVAILABLE
        )


class TestReconciliation(unittest.TestCase):
    def test_case_01_budget_splits_exactly(self) -> None:
        allocated, unallocated = calc.reconcile(180.0, [55.0, 110.0])
        self.assertEqual(allocated, 165.0)
        self.assertEqual(unallocated, 15.0)

    def test_full_allocation_leaves_zero(self) -> None:
        allocated, unallocated = calc.reconcile(151.0, [79.0, 72.0])
        self.assertEqual(allocated, 151.0)
        self.assertEqual(unallocated, 0.0)

    def test_nothing_allocated_leaves_the_whole_budget(self) -> None:
        allocated, unallocated = calc.reconcile(200.0, [])
        self.assertEqual(allocated, 0.0)
        self.assertEqual(unallocated, 200.0)

    def test_cents_do_not_drift(self) -> None:
        allocated, unallocated = calc.reconcile(125.0, [75.0, 50.0])
        self.assertEqual(round(allocated + unallocated, 2), 125.0)
        self.assertEqual(unallocated, 0.0)


class TestRateFromReports(unittest.TestCase):
    """Pooling visible secondary facts, with pending detection."""

    class _Fact:
        def __init__(self, numerator, denominator):
            self.numerator = numerator
            self.denominator = denominator

    def test_pools_confirmed_rows(self) -> None:
        facts = [self._Fact(1, 15), self._Fact(1, 24)]
        numerator, denominator, pending = calc.rate_from_reports(facts, "2026-12-11")
        self.assertEqual((numerator, denominator, pending), (2, 39, False))
        self.assertEqual(calc.summarise_rate(numerator, denominator, pending).value, 5.13)

    def test_any_pending_makes_the_pool_pending(self) -> None:
        facts = [self._Fact(1, 15), self._Fact(None, 24)]
        numerator, denominator, pending = calc.rate_from_reports(facts, "2026-12-11")
        self.assertTrue(pending)
        result = calc.summarise_rate(numerator, denominator, pending)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, STATUS_PENDING)


if __name__ == "__main__":
    unittest.main(verbosity=2)
