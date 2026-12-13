"""Step 2 tests: definition classification and snapshot superseding.

Two things are being pinned here:

1. The classifier reproduces the measured treatment counts over the 522
   non-null `measurement_definition` rows.
2. The supersede rule keeps the latest visible TRUSTED revision, which differs
   from "latest visible row" in exactly 2 scored cases.

Run:
    py -m unittest tests.test_semantics -v
"""

from __future__ import annotations

import collections
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CODE_DIR = TESTS_DIR.parent
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

from lib import config, semantics  # noqa: E402
from lib.evidence import load_sample_store, load_store  # noqa: E402

# 4571 outcome rows total, 522 with a definition.
# Treatment split: DROP 77 | PARTIAL 19 | PENDING 62 | AUTHORITATIVE 171 | PEER 28 | PLAIN 4214
TOTAL_OUTCOME_ROWS = 4571
EXPECTED_TREATMENTS = {
    config.TREAT_DROP: 77,
    config.TREAT_PARTIAL: 19,
    config.TREAT_PENDING: 62,
    config.TREAT_AUTHORITATIVE: 171,
    config.TREAT_PEER: 28,
    config.TREAT_PLAIN: 4214,
}
EXPECTED_CLASSES = {
    config.DEF_PLACEHOLDER: 20,
    config.DEF_LEGACY_DASHBOARD: 23,
    config.DEF_PLANNING_DECK: 34,
    config.DEF_PARTIAL_WINDOW: 19,
    config.DEF_REVIEW_OPEN: 62,
    config.DEF_SIGNED_SUPERSEDE: 49,
    config.DEF_RECONCILIATION: 122,
    config.DEF_PEER_DASHBOARD: 28,
    config.DEF_PLAIN: 4214,
}


def treatment_of(fact) -> str:
    """Treatment of an outcome fact, using its definition string."""
    return semantics.classify_definition(fact.measurement_definition).treatment


class TestClassificationBasics(unittest.TestCase):
    def test_placeholder_is_dropped(self) -> None:
        text = "Dashboard placeholder. The signed qualifying outcome report controls the decision."
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_PLACEHOLDER)
        self.assertEqual(result.treatment, config.TREAT_DROP)
        self.assertTrue(result.is_droppable)
        self.assertFalse(result.is_trusted)
        self.assertIn("placeholder", semantics.drop_reason(text) or "")

    def test_operational_dashboard_is_dropped(self) -> None:
        text = "Operational dashboard export. Rolling 14-day request submissions at refresh time."
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_LEGACY_DASHBOARD)
        self.assertEqual(result.treatment, config.TREAT_DROP)

    def test_old_dashboard_denominator_is_dropped(self) -> None:
        text = "Denominator for the old dashboard engagement rate. The export covers one complete day."
        self.assertEqual(semantics.classify_definition(text).treatment, config.TREAT_DROP)

    def test_planning_deck_is_dropped(self) -> None:
        text = (
            "Planning deck labels this result as ad_97 across two delivery records. "
            "This is a planning attribution."
        )
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_PLANNING_DECK)
        self.assertEqual(result.treatment, config.TREAT_DROP)
        self.assertIn("planning-deck", semantics.drop_reason(text) or "")

    def test_partial_final_day_is_partial_window(self) -> None:
        text = (
            "Engaged sessions. The final day is a partial export. "
            "Reporting window 2026-03-04 through 2026-03-10."
        )
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_PARTIAL_WINDOW)
        self.assertEqual(result.treatment, config.TREAT_PARTIAL)
        self.assertEqual(
            semantics.status_for_treatment(result.treatment), config.STATUS_PARTIAL_WINDOW
        )

    def test_session_denominator_for_this_dashboard_is_dropped(self) -> None:
        text = "Session denominator for this dashboard. The final day is incomplete."
        self.assertEqual(semantics.classify_definition(text).treatment, config.TREAT_DROP)

    def test_review_open_is_pending(self) -> None:
        text = "Qualification review still open for this cohort."
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_REVIEW_OPEN)
        self.assertEqual(result.treatment, config.TREAT_PENDING)
        self.assertFalse(result.is_trusted)
        self.assertEqual(semantics.status_for_treatment(result.treatment), config.STATUS_PENDING)

    def test_signed_review_is_authoritative(self) -> None:
        text = (
            "Signed review replacing the cumulative snapshot. Exclusions include duplicate "
            "order, canceled pickup, or featured drink."
        )
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_SIGNED_SUPERSEDE)
        self.assertEqual(result.treatment, config.TREAT_AUTHORITATIVE)
        self.assertTrue(result.is_trusted)

    def test_signed_seven_day_reconciliation_is_authoritative(self) -> None:
        text = (
            "Signed seven-day reconciliation. One eligible kit request per household. "
            "Complete New York City cohort."
        )
        self.assertEqual(
            semantics.classify_definition(text).definition_class,
            config.DEF_SIGNED_SUPERSEDE,
        )

    def test_signed_return_reconciliation_is_authoritative(self) -> None:
        text = (
            "Signed return reconciliation. Seven of the 90 originally credited orders were "
            "returned and removed from the retained-order count."
        )
        self.assertEqual(
            semantics.classify_definition(text).definition_class,
            config.DEF_SIGNED_SUPERSEDE,
        )

    def test_final_unique_outcomes_is_reconciliation(self) -> None:
        text = "Final unique qualifying outcomes after reconciliation."
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_RECONCILIATION)
        self.assertEqual(result.treatment, config.TREAT_AUTHORITATIVE)

    def test_peer_exercise_is_peer(self) -> None:
        text = "Tracked starts of the next step in the peer exercise."
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_PEER_DASHBOARD)
        self.assertEqual(result.treatment, config.TREAT_PEER)
        self.assertFalse(result.is_trusted)
        self.assertIn("peer", semantics.drop_reason(text) or "")

    def test_plain_definition_is_trusted(self) -> None:
        text = "A paid eligible AeroClip order remained after the return window."
        result = semantics.classify_definition(text)
        self.assertEqual(result.definition_class, config.DEF_PLAIN)
        self.assertEqual(result.treatment, config.TREAT_PLAIN)
        self.assertTrue(result.is_trusted)

    def test_missing_definition_is_plain_and_trusted(self) -> None:
        for value in (None, "", "   "):
            result = semantics.classify_definition(value)
            self.assertEqual(result.definition_class, config.DEF_PLAIN)
            self.assertTrue(result.is_trusted)
            self.assertIsNone(semantics.drop_reason(value))

    def test_precedence_placeholder_beats_reconciliation(self) -> None:
        text = (
            "Dashboard placeholder. The signed qualifying outcome report controls the decision. "
            "Final unique qualifying outcomes after reconciliation."
        )
        self.assertEqual(
            semantics.classify_definition(text).definition_class, config.DEF_PLACEHOLDER
        )

    def test_every_class_maps_to_a_known_treatment(self) -> None:
        for definition_class in config.ALL_DEFINITION_CLASSES:
            self.assertIn(definition_class, config.DEFINITION_TREATMENT)


class TestMeasuredTreatmentCounts(unittest.TestCase):
    """The classifier must reproduce the measured split of the definitions."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()
        cls.definitions = [
            fact.measurement_definition
            for facts in cls.store.outcomes_by_delivery.values()
            for fact in facts
        ]
        cls.non_null = [d for d in cls.definitions if d is not None]

    def test_total_rows_and_non_null(self) -> None:
        self.assertEqual(len(self.definitions), TOTAL_OUTCOME_ROWS)
        self.assertEqual(len(self.non_null), 522)

    def test_treatment_split(self) -> None:
        counts = semantics.treatment_counts(self.definitions)
        for treatment, expected in EXPECTED_TREATMENTS.items():
            self.assertEqual(
                counts.get(treatment, 0), expected, f"treatment {treatment} count differs"
            )

    def test_treatment_counts_sum_to_the_row_total(self) -> None:
        counts = semantics.treatment_counts(self.definitions)
        self.assertEqual(sum(counts.values()), TOTAL_OUTCOME_ROWS)

    def test_class_split(self) -> None:
        counts = collections.Counter(
            semantics.classify_definition(d).definition_class for d in self.definitions
        )
        for definition_class, expected in EXPECTED_CLASSES.items():
            self.assertEqual(
                counts[definition_class],
                expected,
                f"class {definition_class} count differs",
            )

    def test_class_counts_sum_to_the_row_total(self) -> None:
        counts = collections.Counter(
            semantics.classify_definition(d).definition_class for d in self.definitions
        )
        self.assertEqual(sum(counts.values()), TOTAL_OUTCOME_ROWS)


class TestSupersedeRule(unittest.TestCase):
    """Latest visible trusted revision wins; dropped rows are excluded."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()

    def _resolve(self, delivery_id: str, as_of: str, *, keep_untrusted: bool = False):
        return semantics.supersede(
            self.store.outcomes_by_delivery[delivery_id],
            key=lambda f: (f.delivery_id, f.event),
            as_of=as_of,
            reported_on=lambda f: f.reported_on,
            treatment=treatment_of,
            keep_untrusted=keep_untrusted,
        )

    def test_delivery_1061_keeps_the_signed_revision(self) -> None:
        # 23 @01-26 signed, 13 @01-28 signed, 27 @01-29 dashboard -> 13 wins.
        fact = self._resolve("delivery_1061", "2026-01-29")[
            ("delivery_1061", "confirmed_eligible_kit_request")
        ]
        self.assertEqual(fact.count, 13)
        self.assertEqual(fact.report_id, "outcome-report_2200")

    def test_delivery_923_drops_the_dashboard_row(self) -> None:
        # 23 @01-26 signed, 27 @01-29 dashboard, 13 @01-30 signed -> 13 wins.
        fact = self._resolve("delivery_923", "2026-01-30")[
            ("delivery_923", "confirmed_eligible_kit_request")
        ]
        self.assertEqual(fact.count, 13)
        self.assertEqual(fact.report_id, "outcome-report_1882")

    def test_future_rows_are_ignored(self) -> None:
        fact = self._resolve("delivery_923", "2026-01-26")[
            ("delivery_923", "confirmed_eligible_kit_request")
        ]
        self.assertEqual(fact.report_id, "outcome-report_1879")
        self.assertEqual(fact.count, 23)

    def test_no_droppable_row_is_ever_selected(self) -> None:
        resolved = self._resolve("delivery_828", "2026-12-31")
        for fact in resolved.values():
            self.assertNotEqual(
                treatment_of(fact),
                config.TREAT_DROP,
                f"a droppable row was selected: {fact.report_id}",
            )

    def test_delivery_828_placeholder_zero_is_never_reported(self) -> None:
        facts = self.store.outcomes_by_delivery["delivery_828"]
        placeholder = next(f for f in facts if f.event == "dashboard_display_count")
        self.assertEqual(placeholder.count, 0)
        self.assertTrue(
            semantics.classify_definition(placeholder.measurement_definition).is_droppable
        )
        resolved = self._resolve("delivery_828", "2026-12-31")
        self.assertNotIn(("delivery_828", "dashboard_display_count"), resolved)

    def test_keep_untrusted_falls_back_when_nothing_is_trusted(self) -> None:
        resolved = self._resolve("delivery_828", "2026-12-31", keep_untrusted=True)
        self.assertIn(("delivery_828", "dashboard_display_count"), resolved)

    def test_supersede_ignores_rows_after_the_cutoff(self) -> None:
        early = self._resolve("delivery_923", "2026-01-26")
        late = self._resolve("delivery_923", "2026-01-30")
        self.assertNotEqual(
            early[("delivery_923", "confirmed_eligible_kit_request")].report_id,
            late[("delivery_923", "confirmed_eligible_kit_request")].report_id,
        )


class TestSecondarySupersede(unittest.TestCase):
    """Secondary series supersede the same way, over (delivery, metric)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()

    @staticmethod
    def _secondary_treatment(fact) -> str:
        return config.TREAT_PENDING if fact.numerator is None else config.TREAT_PLAIN

    def test_seventy_six_secondary_series_have_revisions(self) -> None:
        groups: dict[tuple[str, str], int] = {}
        for delivery_id, facts in self.store.secondary_by_delivery.items():
            for fact in facts:
                key = (delivery_id, fact.metric)
                groups[key] = groups.get(key, 0) + 1
        multi = {k: v for k, v in groups.items() if v > 1}
        self.assertEqual(len(multi), 76)
        self.assertEqual(sum(1 for v in multi.values() if v > 2), 1)

    def test_settled_row_wins_over_a_pending_row(self) -> None:
        resolved = semantics.supersede(
            self.store.secondary_by_delivery["delivery_04"],
            key=lambda f: (f.delivery_id, f.metric),
            as_of="2026-06-08",
            reported_on=lambda f: f.reported_on,
            treatment=self._secondary_treatment,
        )
        fact = resolved[("delivery_04", "seven_day_uninstall_rate")]
        self.assertIsNotNone(fact.numerator)
        self.assertEqual(fact.report_id, "secondary-report_05")

    def test_pending_row_wins_when_it_is_the_only_visible_row(self) -> None:
        resolved = semantics.supersede(
            self.store.secondary_by_delivery["delivery_04"],
            key=lambda f: (f.delivery_id, f.metric),
            as_of="2026-06-05",
            reported_on=lambda f: f.reported_on,
            treatment=self._secondary_treatment,
            keep_untrusted=True,
        )
        fact = resolved[("delivery_04", "seven_day_uninstall_rate")]
        self.assertIsNone(fact.numerator)
        self.assertEqual(fact.report_id, "secondary-report_04")


class TestSupersedeImpactOnScoredCases(unittest.TestCase):
    """Exactly 2 scored cases change when drops are excluded; no sample case does."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.store = load_store()
        cls.sample = load_sample_store()

    @staticmethod
    def _divergent_cases(store) -> set[str]:
        scope_case = {
            scope.scope_id: scope.case_id
            for scope in store.scope_by_id.values()
            if scope.case_id
        }
        delivery_scope = {d.delivery_id: d.scope_id for d in store.delivery_by_id.values()}

        groups: dict[tuple[str, str], list] = {}
        for delivery_id, facts in store.outcomes_by_delivery.items():
            for fact in facts:
                if fact.count is None:
                    continue
                groups.setdefault((delivery_id, fact.event), []).append(fact)

        divergent: set[str] = set()
        for case_id in store.request_order:
            as_of = store.request(case_id).as_of
            for (delivery_id, _event), facts in groups.items():
                if scope_case.get(delivery_scope.get(delivery_id)) != case_id:
                    continue
                visible = [f for f in facts if f.reported_on <= as_of]
                if len(visible) < 2:
                    continue
                latest_any = max(visible, key=lambda f: f.reported_on)
                trusted = [f for f in visible if treatment_of(f) in config.TRUSTED_TREATMENTS]
                if not trusted:
                    continue
                latest_trusted = max(trusted, key=lambda f: f.reported_on)
                if latest_trusted.count != latest_any.count:
                    divergent.add(case_id)
        return divergent

    def test_two_scored_cases_diverge(self) -> None:
        self.assertEqual(self._divergent_cases(self.store), {"case_164", "case_323"})

    def test_no_sample_case_diverges(self) -> None:
        # The 37 gold samples never exercise the supersede rule, so a 37/37
        # baseline does not validate it. This is the honest limitation.
        self.assertEqual(self._divergent_cases(self.sample), set())

    def test_the_two_divergent_values(self) -> None:
        expectations = {
            ("delivery_923", "2026-01-29"): (27, 23),
            ("delivery_1061", "2026-01-29"): (27, 13),
        }
        for (delivery_id, as_of), (latest_any_count, latest_trusted_count) in expectations.items():
            facts = [
                f
                for f in self.store.outcomes_by_delivery[delivery_id]
                if f.reported_on <= as_of and f.count is not None
            ]
            any_row = max(facts, key=lambda f: f.reported_on)
            trusted_row = max(
                (f for f in facts if treatment_of(f) in config.TRUSTED_TREATMENTS),
                key=lambda f: f.reported_on,
            )
            self.assertEqual(any_row.count, latest_any_count)
            self.assertEqual(trusted_row.count, latest_trusted_count)
            self.assertFalse(treatment_of(any_row) in config.TRUSTED_TREATMENTS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
