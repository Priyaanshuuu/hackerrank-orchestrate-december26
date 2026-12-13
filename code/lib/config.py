"""Paths, model identifiers, and constants shared across the agent.

Nothing here does work; it only declares names and values so every other module
has a single source of truth.

Reference: docs/07-recommended-architecture.md and docs/10-model-strategy.md
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

# ---------------------------------------------------------------------------
# Dataset layout
# ---------------------------------------------------------------------------

# code/lib/config.py -> code/lib -> code -> <repo root>
REPO_ROOT: Path = Path(__file__).resolve().parents[2]
DATASET_DIR: Path = REPO_ROOT / "dataset"
BRIEFS_DIR: Path = DATASET_DIR / "campaign_briefs"
MEDIA_DIR: Path = DATASET_DIR / "media"

# The kickoff inputs the scored run must read.
REQUESTS_CSV: Path = DATASET_DIR / "marketing_requests.csv"
SAMPLE_REQUESTS_CSV: Path = DATASET_DIR / "sample_marketing_requests.csv"
SAMPLE_OUTPUT_CSV: Path = DATASET_DIR / "sample_output.csv"
DATASET_OUTPUT_TEMPLATE: Path = DATASET_DIR / "output.csv"

# SQLite sources consumed by code/lib/evidence.py only.
SQLITE_FILES: dict[str, Path] = {
    "case_scopes": DATASET_DIR / "case_scopes.sqlite",
    "ad_limits": DATASET_DIR / "ad_limits.sqlite",
    "ads": DATASET_DIR / "ads.sqlite",
    "delivery_report": DATASET_DIR / "delivery_report.sqlite",
    "outcome_reports": DATASET_DIR / "outcome_reports.sqlite",
    "secondary_reports": DATASET_DIR / "secondary_reports.sqlite",
    "ab_tests": DATASET_DIR / "ab_tests.sqlite",
    "video_segment_metrics": DATASET_DIR / "video_segment_metrics.sqlite",
}

# Submission location: the generated CSV lives at the repository root.
OUTPUT_CSV: Path = REPO_ROOT / "output.csv"

# Runtime output (git-ignored). Traces feed the evaluator report.
TRACES_DIR: Path = REPO_ROOT / "code" / "traces"
CACHE_DIR: Path = REPO_ROOT / "code" / "cache"

# ---------------------------------------------------------------------------
# Required output contract
# ---------------------------------------------------------------------------

OUTPUT_COLUMNS: tuple[str, ...] = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)

EXPECTED_ROW_COUNT: int = 500

# ---------------------------------------------------------------------------
# Status vocabulary (dataset/output_json.md fixes these strings)
# ---------------------------------------------------------------------------

STATUS_CONFIRMED = "confirmed"
STATUS_PENDING = "pending"
STATUS_UNAVAILABLE = "unavailable"
STATUS_PARTIAL_WINDOW = "partial_window"
STATUS_PROJECTED = "projected"

ALL_STATUSES: frozenset[str] = frozenset(
    {
        STATUS_CONFIRMED,
        STATUS_PENDING,
        STATUS_UNAVAILABLE,
        STATUS_PARTIAL_WINDOW,
        STATUS_PROJECTED,
    }
)

# Measurement-definition classes produced by code/lib/semantics.py.
# Measured counts over the 522 non-null definitions (see docs/15 section 15.4):
#   placeholder 20 | legacy_dashboard 23 | planning_deck 34 | partial_window 19
#   review_open 62 | signed_supersede 49 | reconciliation 122 | peer_dashboard 28
#   plain 165
DEF_PLACEHOLDER = "placeholder"
DEF_LEGACY_DASHBOARD = "legacy_dashboard"
DEF_PLANNING_DECK = "planning_deck"
DEF_PARTIAL_WINDOW = "partial_window"
DEF_REVIEW_OPEN = "review_open"
DEF_SIGNED_SUPERSEDE = "signed_supersede"
DEF_RECONCILIATION = "reconciliation"
DEF_PEER_DASHBOARD = "peer_dashboard"
DEF_PLAIN = "plain"

ALL_DEFINITION_CLASSES: frozenset[str] = frozenset(
    {
        DEF_PLACEHOLDER,
        DEF_LEGACY_DASHBOARD,
        DEF_PLANNING_DECK,
        DEF_PARTIAL_WINDOW,
        DEF_REVIEW_OPEN,
        DEF_SIGNED_SUPERSEDE,
        DEF_RECONCILIATION,
        DEF_PEER_DASHBOARD,
        DEF_PLAIN,
    }
)

# How a definition class is treated when resolving a value.
#   DROP          -> the row carries no usable qualifying value
#   PARTIAL       -> usable, but the observation window is incomplete
#   PENDING       -> the cohort has not been qualified yet; no value
#   AUTHORITATIVE -> a signed/ reconciled figure; the value of record
#   PEER          -> peer-exercise context; never the client's own metric
#   PLAIN         -> an ordinary definition; usable
TREAT_DROP = "DROP"
TREAT_PARTIAL = "PARTIAL"
TREAT_PENDING = "PENDING"
TREAT_AUTHORITATIVE = "AUTHORITATIVE"
TREAT_PEER = "PEER"
TREAT_PLAIN = "PLAIN"

DEFINITION_TREATMENT: dict[str, str] = {
    DEF_PLACEHOLDER: TREAT_DROP,
    DEF_LEGACY_DASHBOARD: TREAT_DROP,
    DEF_PLANNING_DECK: TREAT_DROP,
    DEF_PARTIAL_WINDOW: TREAT_PARTIAL,
    DEF_REVIEW_OPEN: TREAT_PENDING,
    DEF_SIGNED_SUPERSEDE: TREAT_AUTHORITATIVE,
    DEF_RECONCILIATION: TREAT_AUTHORITATIVE,
    DEF_PEER_DASHBOARD: TREAT_PEER,
    DEF_PLAIN: TREAT_PLAIN,
}

# Treatments that may supply a qualifying value.
TRUSTED_TREATMENTS: frozenset[str] = frozenset(
    {TREAT_AUTHORITATIVE, TREAT_PLAIN}
)

# ---------------------------------------------------------------------------
# Objectives and operators
# ---------------------------------------------------------------------------

OBJECTIVE_COST_PER_OUTCOME = "cost_per_outcome"
OBJECTIVE_NET_VALUE = "net_value"
OBJECTIVE_MAX_CONFIRMED_OUTCOMES = "max_confirmed_outcomes"

ALL_OBJECTIVES: frozenset[str] = frozenset(
    {
        OBJECTIVE_COST_PER_OUTCOME,
        OBJECTIVE_NET_VALUE,
        OBJECTIVE_MAX_CONFIRMED_OUTCOMES,
    }
)

OP_LE = "<="
OP_GE = ">="

# ---------------------------------------------------------------------------
# Numeric conventions
# ---------------------------------------------------------------------------

# Percentages and rates carry at most 2 decimals; allocations are whole dollars.
RATE_DECIMALS: int = 2
ALLOCATION_DECIMALS: int = 2
CENT_TOLERANCE: float = 0.01

# ---------------------------------------------------------------------------
# Models (docs/10-model-strategy.md)
# ---------------------------------------------------------------------------

MODEL_TEXT_PRIMARY = "opencode/deepseek-v4.1-flash-free"
MODEL_TEXT_FALLBACK = "opencode/mimo-v2.6-flash-free"
MODEL_VISION = "opencode/nemotron-3.5-super-vl-free"

TEMPERATURE: float = 0.0

LLM_CACHE_ENABLED: bool = True
LLM_MAX_RETRIES: int = 2
LLM_TIMEOUT_SECONDS: float = 60.0

# Models list at $0 input/output; usage_report.md states that explicitly.
MODEL_COST_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    MODEL_TEXT_PRIMARY: (0.0, 0.0),
    MODEL_TEXT_FALLBACK: (0.0, 0.0),
    MODEL_VISION: (0.0, 0.0),
}

# ---------------------------------------------------------------------------
# Run identity
# ---------------------------------------------------------------------------


def new_run_id() -> str:
    """Short stable identifier for one pipeline run.

    Recorded in the traces and the usage report so a CSV can be traced back to
    the run that produced it. LLM output is not byte-stable across cold runs, so
    the run id is how a discrepancy is audited.
    """
    return uuid.uuid4().hex[:12]


RUN_ID: str = os.environ.get("ORCHESTRATE_RUN_ID") or new_run_id()
