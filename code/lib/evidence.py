"""Evidence layer.

    CaseContext(case_id, as_of) is the ONLY way to read the dataset.

Nothing else in the agent opens SQLite. That is an ownership rule, not a
convention: if no other module can reach a database, then a cutoff leak has to
be a deliberate architecture bypass rather than an accident. A test in
`code/tests/test_evidence.py` enforces the rule by parsing the AST of every
module in `code/lib/`.

Every fact handed out carries its `source_id`, its `status`, and the date the
record was observed. Facts are frozen dataclasses, so a consumer cannot mutate
evidence in place.

Cutoff semantics (docs/15-time-and-definition-model.md):

    reported_on <= as_of   -> visible, becomes a fact
    reported_on  > as_of   -> FUTURE; dropped, exposed only as an id for tests
    settles_on   > as_of   -> pending; the row exists but carries no value

Dates are ISO-8601 `YYYY-MM-DD` strings, so lexicographic comparison is
equivalent to chronological comparison throughout this module.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from . import config
from .config import (
    STATUS_CONFIRMED,
    STATUS_PENDING,
    STATUS_UNAVAILABLE,
)

__all__ = [
    "Ad",
    "ArmComparison",
    "Brief",
    "CaseContext",
    "Delivery",
    "EvidenceStore",
    "Limit",
    "MediaRef",
    "OutcomeFact",
    "Request",
    "Scope",
    "ScopeSplit",
    "SecondaryFact",
    "Segment",
    "load_store",
]


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Request:
    """One scored request row from marketing_requests.csv."""

    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: float | None
    incentive_cost_usd: float | None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float


@dataclass(frozen=True, slots=True)
class Brief:
    """The campaign brief that the request shares with its siblings."""

    campaign_id: str
    brand: str
    title: str
    goal: str
    primary_metric: str
    qualifying_outcome: str
    total_budget_usd: float | None
    testing_allowance_usd: float | None
    deadline_text: str | None
    raw_markdown: str


@dataclass(frozen=True, slots=True)
class Scope:
    """A placement. `eligible == 1` is the bookability gate."""

    scope_id: str
    case_id: str | None
    country: str
    region: str | None
    audience: str
    platform: str
    channel: str
    device: str | None
    os: str | None
    language: str | None
    age_band: str | None
    eligible: int | None
    max_spend_usd: float | None

    @property
    def is_eligible(self) -> bool:
        return self.eligible == 1

    @property
    def market(self) -> str:
        return self.region or self.country


@dataclass(frozen=True, slots=True)
class Ad:
    """A creative. `ad_source` separates the client's own ads from peers."""

    ad_id: str
    campaign_id: str
    ad_copy: str | None
    cta: str | None
    media_path: str
    ad_source: str
    brand: str

    @property
    def is_campaign(self) -> bool:
        return self.ad_source == "campaign"

    @property
    def is_peer(self) -> bool:
        return self.ad_source == "peer"

    @property
    def is_video(self) -> bool:
        return self.media_path.lower().endswith(".mp4")

    @property
    def is_image(self) -> bool:
        return self.media_path.lower().endswith((".jpg", ".jpeg", ".png"))


@dataclass(frozen=True, slots=True)
class Delivery:
    """One delivery line: spend and engagement for an ad in a scope on a date."""

    delivery_id: str
    scope_id: str
    delivery_date: str
    impressions: int
    clicks: int
    interactions: int | None
    video_starts: int | None
    spend_usd: float
    ad_id: str


@dataclass(frozen=True, slots=True)
class OutcomeFact:
    """One outcome/funnel report row, already cutoff-filtered."""

    report_id: str
    delivery_id: str
    event: str
    stage: str
    count: int | None
    reported_on: str
    settles_on: str | None
    measurement_definition: str | None
    status: str

    @property
    def is_outcome(self) -> bool:
        return self.stage == "outcome"

    @property
    def is_funnel(self) -> bool:
        return self.stage == "funnel"


@dataclass(frozen=True, slots=True)
class SecondaryFact:
    """One secondary-metric row, already cutoff-filtered."""

    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None
    denominator: int | None
    window_days: int
    reported_on: str
    settles_on: str | None
    status: str


@dataclass(frozen=True, slots=True)
class Limit:
    """An ad-specific spend limit, known at the cutoff.

    Force-checking (`effective_on <= as_of`) happens in the caps layer, not here.
    """

    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: float | None
    remaining_capacity: int | None
    effective_on: str
    reported_on: str
    reason: str

    @property
    def is_hard_stop(self) -> bool:
        return self.max_spend_usd == 0


@dataclass(frozen=True, slots=True)
class Segment:
    """A timestamp window of an delivered video with its CTA clicks."""

    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None
    reported_on: str

    @property
    def duration_ms(self) -> int:
        return self.segment_end_ms - self.segment_start_ms

    @property
    def reference(self) -> str:
        """`mm:ss` bounds, the format used in the worked samples."""
        return f"{_mmss(self.segment_start_ms)}–{_mmss(self.segment_end_ms)}"


@dataclass(frozen=True, slots=True)
class ArmComparison:
    """A completed A/B comparison with its arms and delivery assignments."""

    comparison_id: str
    reported_on: str
    changed_element: str
    held_fixed: str
    assignment_method: str
    arms: tuple[str, ...]
    deliveries_by_arm: dict[str, tuple[str, ...]]

    @property
    def arm_count(self) -> int:
        return len(self.arms)

    def arm_of(self, delivery_id: str) -> str | None:
        for arm_id, delivery_ids in self.deliveries_by_arm.items():
            if delivery_id in delivery_ids:
                return arm_id
        return None


@dataclass(frozen=True, slots=True)
class MediaRef:
    """A creative asset resolved against the filesystem."""

    ad_id: str
    media_path: str
    absolute_path: Path | None
    exists: bool
    kind: str  # "video" | "image" | "none"


@dataclass(frozen=True, slots=True)
class ScopeSplit:
    """A case's placements, partitioned by eligibility."""

    eligible: tuple[Scope, ...]
    ineligible: tuple[Scope, ...]

    @property
    def all(self) -> tuple[Scope, ...]:
        return self.eligible + self.ineligible

    @property
    def eligible_ids(self) -> frozenset[str]:
        return frozenset(s.scope_id for s in self.eligible)

    def by_id(self, scope_id: str) -> Scope | None:
        return next((s for s in self.all if s.scope_id == scope_id), None)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _mmss(ms: int) -> str:
    total_seconds = ms / 1000.0
    minutes = int(total_seconds // 60)
    seconds = total_seconds - minutes * 60
    if abs(seconds - round(seconds)) < 1e-9:
        return f"{minutes:02d}:{int(round(seconds)):02d}"
    return f"{minutes:02d}:{seconds:04.1f}"


def _as_float(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _as_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _outcome_status(count: int | None, settles_on: str | None, as_of: str) -> str:
    if count is None:
        if settles_on is not None and settles_on > as_of:
            return STATUS_PENDING
        return STATUS_UNAVAILABLE
    return STATUS_CONFIRMED


def _secondary_status(numerator: int | None, settles_on: str | None, as_of: str) -> str:
    if numerator is None:
        if settles_on is not None and settles_on > as_of:
            return STATUS_PENDING
        return STATUS_UNAVAILABLE
    return STATUS_CONFIRMED


_BRIEF_FIELD_PATTERNS = {
    "campaign_id": re.compile(r"Campaign ID\*\*\s*`([^`]+)`"),
    "primary_metric": re.compile(r"Primary metric\*\*\s*(.+)"),
    "qualifying_outcome": re.compile(r"Qualifying outcome\*\*\s*(.+)"),
    "deadline_text": re.compile(r"Decision deadline\*\*\s*(.+)"),
}
_BRIEF_TOTAL_BUDGET = re.compile(r"Total budget\*\*\s*USD\s*([\d.]+)")
_BRIEF_TEST_ALLOWANCE = re.compile(r"Testing allowance\*\*\s*Up to USD\s*([\d.]+)")
_BRIEF_GOAL = re.compile(
    r"##\s+What the campaign is about\s*\n+(.*?)(?=\n##\s|\Z)", re.DOTALL
)
_BRAND_SPLIT = re.compile(r"\s*[·•\u2014|]\s*")


def parse_brief(markdown: str) -> Brief:
    """Parse one campaign brief. Tolerant: a missing field becomes None."""
    lines = markdown.splitlines()
    title = lines[0].lstrip("#").strip() if lines else ""
    parts = _BRAND_SPLIT.split(title, maxsplit=1)
    brand = parts[0].strip() if parts else ""
    heading = parts[1].strip() if len(parts) > 1 else ""

    campaign_match = _BRIEF_FIELD_PATTERNS["campaign_id"].search(markdown)
    campaign_id = campaign_match.group(1) if campaign_match else ""

    def field_text(key: str) -> str:
        match = _BRIEF_FIELD_PATTERNS[key].search(markdown)
        return match.group(1).strip() if match else ""

    goal_match = _BRIEF_GOAL.search(markdown)
    goal = re.sub(r"\s+", " ", goal_match.group(1).strip()) if goal_match else ""

    total = _BRIEF_TOTAL_BUDGET.search(markdown)
    allowance = _BRIEF_TEST_ALLOWANCE.search(markdown)

    return Brief(
        campaign_id=campaign_id,
        brand=brand,
        title=heading,
        goal=goal,
        primary_metric=field_text("primary_metric"),
        qualifying_outcome=field_text("qualifying_outcome"),
        total_budget_usd=float(total.group(1)) if total else None,
        testing_allowance_usd=float(allowance.group(1)) if allowance else None,
        deadline_text=field_text("deadline_text") or None,
        raw_markdown=markdown,
    )


# ---------------------------------------------------------------------------
# Store: loads the dataset once, indexes it, applies no cutoff
# ---------------------------------------------------------------------------


@dataclass
class EvidenceStore:
    """Raw, indexed dataset. Holds no cutoff logic.

    Built once and reused across every request in one run. Every per-case read
    goes through `CaseContext`, which applies the cutoff.

    Two request universes exist and both are needed:

    * the **scored** 500 (`case_36`..`case_643`) -> the submission run
    * the **sample** 37 (`case_01`..`case_637`) -> the golden set for the baseline

    They share the same scope/delivery/report tables and never overlap in
    `case_id`, so the store is parameterised by which requests CSV to load.
    """

    dataset_dir: Path
    requests_file: Path

    requests_by_case: dict[str, Request] = field(default_factory=dict)
    request_order: tuple[str, ...] = ()

    briefs_by_campaign: dict[str, Brief] = field(default_factory=dict)

    scopes_by_case: dict[str, tuple[Scope, ...]] = field(default_factory=dict)
    scope_by_id: dict[str, Scope] = field(default_factory=dict)

    ads_by_id: dict[str, Ad] = field(default_factory=dict)
    ads_by_campaign: dict[str, tuple[Ad, ...]] = field(default_factory=dict)

    delivery_by_id: dict[str, Delivery] = field(default_factory=dict)
    deliveries_by_scope: dict[str, tuple[Delivery, ...]] = field(default_factory=dict)

    outcomes_by_delivery: dict[str, tuple[OutcomeFact, ...]] = field(default_factory=dict)
    secondary_by_delivery: dict[str, tuple[SecondaryFact, ...]] = field(default_factory=dict)
    segments_by_delivery: dict[str, tuple[Segment, ...]] = field(default_factory=dict)
    limits_by_scope: dict[str, tuple[Limit, ...]] = field(default_factory=dict)

    comparison_by_id: dict[str, ArmComparison] = field(default_factory=dict)
    comparisons_by_delivery: dict[str, tuple[str, ...]] = field(default_factory=dict)

    table_counts: dict[str, int] = field(default_factory=dict)

    # -- convenience -------------------------------------------------------

    def request(self, case_id: str) -> Request:
        return self.requests_by_case[case_id]

    def requests(self) -> tuple[Request, ...]:
        return tuple(self.requests_by_case[c] for c in self.request_order)

    def brief(self, campaign_id: str) -> Brief:
        return self.briefs_by_campaign[campaign_id]

    def context(self, case_id: str, as_of: str | None = None) -> "CaseContext":
        return CaseContext(case_id=case_id, as_of=as_of, store=self)

    def stats(self) -> dict[str, int]:
        return dict(self.table_counts)

    def is_sample_universe(self) -> bool:
        return self.requests_file.name == config.SAMPLE_REQUESTS_CSV.name


def load_sample_store() -> EvidenceStore:
    """Store over the 37 sample requests, used for the Step 5 golden check."""
    return load_store(requests_file=str(config.SAMPLE_REQUESTS_CSV))


def _read_sqlite(path: Path, sql: str) -> list[tuple]:
    connection = sqlite3.connect(str(path))
    try:
        connection.row_factory = sqlite3.Row
        return [tuple(row) for row in connection.execute(sql)]
    finally:
        connection.close()


def _read_requests(path: Path) -> tuple[list[Request], tuple[str, ...]]:
    requests: list[Request] = []
    order: list[str] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            request = Request(
                case_id=row["case_id"],
                campaign_id=row["campaign_id"],
                question=row["question"],
                as_of=row["as_of"],
                decision_deadline=row["decision_deadline"],
                budget_usd=float(row["budget_usd"]),
                objective=row["objective"],
                success_event=row["success_event"],
                outcome_value_usd=_as_float(row.get("outcome_value_usd")),
                incentive_cost_usd=_as_float(row.get("incentive_cost_usd")),
                secondary_metric=row["secondary_metric"],
                secondary_operator=row["secondary_operator"],
                secondary_limit_pct=float(row["secondary_limit_pct"]),
            )
            requests.append(request)
            order.append(request.case_id)
    return requests, tuple(order)


def _index(items: list[tuple], key) -> dict[str, tuple]:
    buckets: dict[str, list] = {}
    for item in items:
        buckets.setdefault(key(item), []).append(item)
    return {k: tuple(v) for k, v in buckets.items()}


@lru_cache(maxsize=8)
def load_store(
    dataset_dir: str | None = None,
    requests_file: str | None = None,
) -> EvidenceStore:
    """Load and index the dataset. Cached per (dataset dir, requests file).

    Args:
        dataset_dir: dataset folder; defaults to `dataset/`.
        requests_file: which requests CSV to load. Defaults to the scored 500.
            Pass `sample_marketing_requests.csv` to run against the golden set.
    """
    root = Path(dataset_dir) if dataset_dir else config.DATASET_DIR
    requests_path = (
        Path(requests_file)
        if requests_file
        else root / config.REQUESTS_CSV.name
    )
    store = EvidenceStore(dataset_dir=root, requests_file=requests_path)

    # ---- requests --------------------------------------------------------
    requests, order = _read_requests(requests_path)
    store.requests_by_case = {r.case_id: r for r in requests}
    store.request_order = order
    store.table_counts["requests"] = len(requests)

    # ---- briefs ----------------------------------------------------------
    briefs: dict[str, Brief] = {}
    for brief_path in sorted((root / config.BRIEFS_DIR.name).glob("*.md")):
        brief = parse_brief(brief_path.read_text(encoding="utf-8"))
        if brief.campaign_id:
            briefs[brief.campaign_id] = brief
    store.briefs_by_campaign = briefs
    store.table_counts["campaign_briefs"] = len(briefs)

    # ---- case_scopes -----------------------------------------------------
    scope_rows = _read_sqlite(
        root / config.SQLITE_FILES["case_scopes"].name,
        "SELECT scope_id, case_id, country, region, audience, platform, channel, "
        "device, os, language, age_band, eligible, max_spend_usd FROM case_scopes",
    )
    scopes = [
        Scope(
            scope_id=r[0], case_id=r[1], country=r[2], region=r[3], audience=r[4],
            platform=r[5], channel=r[6], device=r[7], os=r[8], language=r[9],
            age_band=r[10], eligible=r[11], max_spend_usd=r[12],
        )
        for r in scope_rows
    ]
    store.scope_by_id = {s.scope_id: s for s in scopes}
    store.scopes_by_case = _index([s for s in scopes if s.case_id], lambda s: s.case_id or "")
    store.table_counts["case_scopes"] = len(scopes)

    # ---- ads -------------------------------------------------------------
    ad_rows = _read_sqlite(
        root / config.SQLITE_FILES["ads"].name,
        "SELECT ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand FROM ads",
    )
    ads = [
        Ad(ad_id=r[0], campaign_id=r[1], ad_copy=r[2], cta=r[3],
           media_path=r[4] or "", ad_source=r[5], brand=r[6])
        for r in ad_rows
    ]
    store.ads_by_id = {a.ad_id: a for a in ads}
    store.ads_by_campaign = _index(ads, lambda a: a.campaign_id)
    store.table_counts["ads"] = len(ads)

    # ---- delivery_report -------------------------------------------------
    delivery_rows = _read_sqlite(
        root / config.SQLITE_FILES["delivery_report"].name,
        "SELECT delivery_id, scope_id, delivery_date, impressions, clicks, "
        "interactions, video_starts, spend_usd, ad_id FROM delivery_report",
    )
    deliveries = [
        Delivery(delivery_id=r[0], scope_id=r[1], delivery_date=r[2], impressions=r[3],
                 clicks=r[4], interactions=r[5], video_starts=r[6], spend_usd=r[7], ad_id=r[8])
        for r in delivery_rows
    ]
    deliveries.sort(key=lambda d: (d.delivery_date, d.delivery_id))
    store.delivery_by_id = {d.delivery_id: d for d in deliveries}
    store.deliveries_by_scope = _index(deliveries, lambda d: d.scope_id)
    store.table_counts["delivery_report"] = len(deliveries)

    # ---- outcome_reports -------------------------------------------------
    outcome_rows = _read_sqlite(
        root / config.SQLITE_FILES["outcome_reports"].name,
        "SELECT report_id, delivery_id, event, stage, count, reported_on, settles_on, "
        "measurement_definition FROM outcome_reports",
    )
    outcomes = [
        OutcomeFact(report_id=r[0], delivery_id=r[1], event=r[2], stage=r[3], count=r[4],
                    reported_on=r[5], settles_on=r[6], measurement_definition=r[7],
                    status="")  # status assigned per-context by the cutoff
        for r in outcome_rows
    ]
    store.outcomes_by_delivery = _index(outcomes, lambda o: o.delivery_id)
    store.table_counts["outcome_reports"] = len(outcomes)

    # ---- secondary_reports -----------------------------------------------
    secondary_rows = _read_sqlite(
        root / config.SQLITE_FILES["secondary_reports"].name,
        "SELECT report_id, delivery_id, metric, numerator, denominator, window_days, "
        "reported_on, settles_on FROM secondary_reports",
    )
    secondaries = [
        SecondaryFact(report_id=r[0], delivery_id=r[1], metric=r[2], numerator=r[3],
                      denominator=r[4], window_days=r[5], reported_on=r[6], settles_on=r[7],
                      status="")
        for r in secondary_rows
    ]
    store.secondary_by_delivery = _index(secondaries, lambda s: s.delivery_id)
    store.table_counts["secondary_reports"] = len(secondaries)

    # ---- ad_limits -------------------------------------------------------
    limit_rows = _read_sqlite(
        root / config.SQLITE_FILES["ad_limits"].name,
        "SELECT limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, "
        "effective_on, reported_on, reason FROM ad_limits",
    )
    limits = [
        Limit(limit_id=r[0], scope_id=r[1], ad_id=r[2], max_spend_usd=r[3],
              remaining_capacity=r[4], effective_on=r[5], reported_on=r[6], reason=r[7])
        for r in limit_rows
    ]
    store.limits_by_scope = _index(limits, lambda x: x.scope_id)
    store.table_counts["ad_limits"] = len(limits)

    # ---- video_segment_metrics -------------------------------------------
    segment_rows = _read_sqlite(
        root / config.SQLITE_FILES["video_segment_metrics"].name,
        "SELECT segment_report_id, delivery_id, segment_start_ms, segment_end_ms, "
        "playbacks_at_start, playbacks_at_end, cta_clicks, reported_on "
        "FROM video_segment_metrics",
    )
    segments = [
        Segment(segment_report_id=r[0], delivery_id=r[1], segment_start_ms=r[2],
                segment_end_ms=r[3], playbacks_at_start=r[4], playbacks_at_end=r[5],
                cta_clicks=r[6], reported_on=r[7])
        for r in segment_rows
    ]
    segments.sort(key=lambda s: (s.delivery_id, s.segment_start_ms, s.segment_report_id))
    store.segments_by_delivery = _index(segments, lambda s: s.delivery_id)
    store.table_counts["video_segment_metrics"] = len(segments)

    # ---- ab_tests --------------------------------------------------------
    ab_rows = _read_sqlite(
        root / config.SQLITE_FILES["ab_tests"].name,
        "SELECT comparison_id, arm_id, delivery_id, assignment_method, changed_element, "
        "held_fixed, reported_on FROM ab_tests",
    )
    by_comparison: dict[str, list[tuple]] = {}
    for row in ab_rows:
        by_comparison.setdefault(row[0], []).append(row)

    comparisons: dict[str, ArmComparison] = {}
    comparisons_by_delivery: dict[str, list[str]] = {}
    for comparison_id, rows in by_comparison.items():
        arms_order = sorted({r[1] for r in rows})
        deliveries_by_arm: dict[str, list[str]] = {arm: [] for arm in arms_order}
        for r in rows:
            deliveries_by_arm[r[1]].append(r[2])
            comparisons_by_delivery.setdefault(r[2], []).append(comparison_id)
        first = rows[0]
        comparisons[comparison_id] = ArmComparison(
            comparison_id=comparison_id,
            reported_on=first[6],
            changed_element=first[4],
            held_fixed=first[5],
            assignment_method=first[3],
            arms=tuple(arms_order),
            deliveries_by_arm={a: tuple(sorted(v)) for a, v in deliveries_by_arm.items()},
        )
    store.comparison_by_id = comparisons
    store.comparisons_by_delivery = {k: tuple(sorted(set(v))) for k, v in comparisons_by_delivery.items()}
    store.table_counts["ab_tests"] = len(ab_rows)

    return store


# ---------------------------------------------------------------------------
# CaseContext: the cutoff-aware, per-case view
# ---------------------------------------------------------------------------


class CaseContext:
    """Cutoff-aware view of one case.

    Constructed with `as_of`, it holds only facts published at or before that
    date. Rows dated after the cutoff are dropped and remembered only as ids so
    tests can prove they were excluded.
    """

    def __init__(
        self,
        case_id: str,
        as_of: str | None = None,
        store: EvidenceStore | None = None,
    ) -> None:
        self._store = store or load_store()
        self._request = self._store.request(case_id)
        self.case_id = case_id
        self.as_of = as_of or self._request.as_of

        # scope view
        case_scopes = self._store.scopes_by_case.get(case_id, ())
        self._scope_split = ScopeSplit(
            eligible=tuple(s for s in case_scopes if s.is_eligible),
            ineligible=tuple(s for s in case_scopes if not s.is_eligible),
        )
        self._scope_ids = frozenset(s.scope_id for s in case_scopes)

        # deliveries in this case's scopes
        self._deliveries = tuple(
            sorted(
                (d for sid in self._scope_ids
                 for d in self._store.deliveries_by_scope.get(sid, ())),
                key=lambda d: (d.delivery_date, d.delivery_id),
            )
        )
        self._delivery_ids = frozenset(d.delivery_id for d in self._deliveries)

        self._bucket_reports()
        self._resolve_limits()
        self._resolve_comparisons()

    # -- request / brief ---------------------------------------------------

    @property
    def request(self) -> Request:
        return self._request

    def brief(self) -> Brief:
        return self._store.brief(self._request.campaign_id)

    # -- scopes ------------------------------------------------------------

    def scopes(self) -> ScopeSplit:
        return self._scope_split

    def scope(self, scope_id: str) -> Scope | None:
        return self._store.scope_by_id.get(scope_id)

    def scope_ids(self) -> frozenset[str]:
        return self._scope_ids

    # -- ads ---------------------------------------------------------------

    def ads(self) -> tuple[Ad, ...]:
        """The client's own ads for this campaign."""
        campaign_ads = self._store.ads_by_campaign.get(self._request.campaign_id, ())
        return tuple(sorted((a for a in campaign_ads if a.is_campaign), key=lambda a: a.ad_id))

    def peer_ads(self) -> tuple[Ad, ...]:
        campaign_ads = self._store.ads_by_campaign.get(self._request.campaign_id, ())
        return tuple(sorted((a for a in campaign_ads if a.is_peer), key=lambda a: a.ad_id))

    def ad(self, ad_id: str) -> Ad | None:
        return self._store.ads_by_id.get(ad_id)

    def media(self) -> tuple[MediaRef, ...]:
        refs: list[MediaRef] = []
        for ad in self.ads():
            if not ad.media_path:
                refs.append(MediaRef(ad.ad_id, "", None, False, "none"))
                continue
            absolute = self._store.dataset_dir / ad.media_path
            kind = "video" if ad.is_video else ("image" if ad.is_image else "none")
            refs.append(MediaRef(ad.ad_id, ad.media_path, absolute, absolute.is_file(), kind))
        return tuple(refs)

    # -- deliveries --------------------------------------------------------

    def deliveries(self) -> tuple[Delivery, ...]:
        return self._deliveries

    def delivery_ids(self) -> frozenset[str]:
        return self._delivery_ids

    def delivery(self, delivery_id: str) -> Delivery | None:
        return self._store.delivery_by_id.get(delivery_id)

    def deliveries_for(self, ad_id: str, scope_id: str | None = None) -> tuple[Delivery, ...]:
        return tuple(
            d for d in self._deliveries
            if d.ad_id == ad_id and (scope_id is None or d.scope_id == scope_id)
        )

    # -- reports (cutoff-filtered) ----------------------------------------

    def _bucket_reports(self) -> None:
        visible_outcomes: list[OutcomeFact] = []
        pending_outcomes: list[OutcomeFact] = []
        future_outcome_ids: list[str] = []

        for delivery_id in self._delivery_ids:
            for raw in self._store.outcomes_by_delivery.get(delivery_id, ()):
                if raw.reported_on > self.as_of:
                    future_outcome_ids.append(raw.report_id)
                    continue
                status = _outcome_status(raw.count, raw.settles_on, self.as_of)
                fact = OutcomeFact(
                    report_id=raw.report_id, delivery_id=raw.delivery_id, event=raw.event,
                    stage=raw.stage, count=raw.count, reported_on=raw.reported_on,
                    settles_on=raw.settles_on,
                    measurement_definition=raw.measurement_definition, status=status,
                )
                if status == STATUS_PENDING:
                    pending_outcomes.append(fact)
                else:
                    visible_outcomes.append(fact)

        visible_outcomes.sort(key=lambda o: (o.reported_on, o.report_id))
        pending_outcomes.sort(key=lambda o: (o.reported_on, o.report_id))
        self._outcomes = tuple(visible_outcomes)
        self._outcomes_pending = tuple(pending_outcomes)
        self._future_outcome_ids = frozenset(future_outcome_ids)

        visible_secondary: list[SecondaryFact] = []
        pending_secondary: list[SecondaryFact] = []
        future_secondary_ids: list[str] = []

        for delivery_id in self._delivery_ids:
            for raw in self._store.secondary_by_delivery.get(delivery_id, ()):
                if raw.reported_on > self.as_of:
                    future_secondary_ids.append(raw.report_id)
                    continue
                status = _secondary_status(raw.numerator, raw.settles_on, self.as_of)
                fact = SecondaryFact(
                    report_id=raw.report_id, delivery_id=raw.delivery_id, metric=raw.metric,
                    numerator=raw.numerator, denominator=raw.denominator,
                    window_days=raw.window_days, reported_on=raw.reported_on,
                    settles_on=raw.settles_on, status=status,
                )
                if status == STATUS_PENDING:
                    pending_secondary.append(fact)
                else:
                    visible_secondary.append(fact)

        visible_secondary.sort(key=lambda s: (s.reported_on, s.report_id))
        pending_secondary.sort(key=lambda s: (s.reported_on, s.report_id))
        self._secondary = tuple(visible_secondary)
        self._secondary_pending = tuple(pending_secondary)
        self._future_secondary_ids = frozenset(future_secondary_ids)

        visible_segments: list[Segment] = []
        future_segment_ids: list[str] = []
        for delivery_id in self._delivery_ids:
            for raw in self._store.segments_by_delivery.get(delivery_id, ()):
                if raw.reported_on > self.as_of:
                    future_segment_ids.append(raw.segment_report_id)
                    continue
                visible_segments.append(raw)
        visible_segments.sort(key=lambda s: (s.delivery_id, s.segment_start_ms))
        self._segments = tuple(visible_segments)
        self._future_segment_ids = frozenset(future_segment_ids)

    def outcomes(self, event: str | None = None, stage: str | None = None) -> tuple[OutcomeFact, ...]:
        """Visible outcome/funnel facts. Filter by event and/or stage."""
        return tuple(
            o for o in self._outcomes
            if (event is None or o.event == event) and (stage is None or o.stage == stage)
        )

    def outcomes_pending(self, event: str | None = None) -> tuple[OutcomeFact, ...]:
        return tuple(o for o in self._outcomes_pending if event is None or o.event == event)

    def secondary(self, metric: str | None = None) -> tuple[SecondaryFact, ...]:
        return tuple(s for s in self._secondary if metric is None or s.metric == metric)

    def secondary_pending(self, metric: str | None = None) -> tuple[SecondaryFact, ...]:
        return tuple(s for s in self._secondary_pending if metric is None or s.metric == metric)

    def segments(self, delivery_id: str | None = None) -> tuple[Segment, ...]:
        return tuple(
            s for s in self._segments
            if delivery_id is None or s.delivery_id == delivery_id
        )

    # -- exclusion audit (for tests and the evaluator) ---------------------

    def future_outcome_ids(self) -> frozenset[str]:
        return self._future_outcome_ids

    def future_secondary_ids(self) -> frozenset[str]:
        return self._future_secondary_ids

    def future_segment_ids(self) -> frozenset[str]:
        return self._future_segment_ids

    def future_report_ids(self) -> frozenset[str]:
        return (
            self._future_outcome_ids
            | self._future_secondary_ids
            | self._future_segment_ids
        )

    # -- limits ------------------------------------------------------------

    def _resolve_limits(self) -> None:
        known: list[Limit] = []
        future_ids: list[str] = []
        for scope_id in self._scope_ids:
            for lim in self._store.limits_by_scope.get(scope_id, ()):
                if lim.reported_on > self.as_of:
                    future_ids.append(lim.limit_id)
                    continue
                known.append(lim)
        known.sort(key=lambda x: (x.effective_on, x.limit_id))
        self._limits = tuple(known)
        self._future_limit_ids = frozenset(future_ids)

    def limits(self, scope_id: str | None = None, ad_id: str | None = None) -> tuple[Limit, ...]:
        """Limits known at the cutoff. Force-checking happens in the caps layer."""
        return tuple(
            x for x in self._limits
            if (scope_id is None or x.scope_id == scope_id)
            and (ad_id is None or x.ad_id == ad_id)
        )

    def future_limit_ids(self) -> frozenset[str]:
        return self._future_limit_ids

    # -- comparisons -------------------------------------------------------

    def _resolve_comparisons(self) -> None:
        found: dict[str, ArmComparison] = {}
        for delivery_id in self._delivery_ids:
            for comparison_id in self._store.comparisons_by_delivery.get(delivery_id, ()):
                comparison = self._store.comparison_by_id[comparison_id]
                if comparison.reported_on > self.as_of:
                    continue
                found[comparison_id] = comparison
        self._comparisons = tuple(found[c] for c in sorted(found))

    def comparisons(self) -> tuple[ArmComparison, ...]:
        """Comparisons whose deliveries are in this case and are reported by cutoff."""
        return self._comparisons

    def comparison(self, comparison_id: str) -> ArmComparison | None:
        return next((c for c in self._comparisons if c.comparison_id == comparison_id), None)

    def comparison_for_delivery(self, delivery_id: str) -> ArmComparison | None:
        for comparison in self._comparisons:
            if comparison.arm_of(delivery_id):
                return comparison
        return None

    # -- peers -------------------------------------------------------------

    def peer(self, delivery_id: str) -> tuple[Delivery, Ad] | None:
        """Resolve a delivery as a peer extract, or None if it is not a peer."""
        delivery = self._store.delivery_by_id.get(delivery_id)
        if delivery is None:
            return None
        ad = self._store.ads_by_id.get(delivery.ad_id)
        if ad is None or not ad.is_peer:
            return None
        return delivery, ad

    # -- misc --------------------------------------------------------------

    def is_eligible_scope(self, scope_id: str) -> bool:
        scope = self._store.scope_by_id.get(scope_id)
        return bool(scope and scope.is_eligible and scope.case_id == self.case_id)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"CaseContext(case_id={self.case_id!r}, as_of={self.as_of!r}, "
            f"eligible_scopes={len(self._scope_split.eligible)}, "
            f"deliveries={len(self._deliveries)})"
        )
