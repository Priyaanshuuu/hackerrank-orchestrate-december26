"""Step 0 smoke tests.

Verifies the scaffold: configuration resolves, every kickoff input exists, the
CLI parses, and .gitignore covers the generated artifacts.

Run:
    python -m unittest tests.test_smoke -v
"""

from __future__ import annotations

import csv
import io
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CODE_DIR = TESTS_DIR.parent
REPO_ROOT = CODE_DIR.parent
sys.path.insert(0, str(CODE_DIR))

import main as agent_main  # noqa: E402
from lib import config  # noqa: E402


class TestConfig(unittest.TestCase):
    """Paths and constants point at the real kickoff inputs."""

    def test_repo_root_is_the_checkout(self) -> None:
        self.assertTrue(
            (config.REPO_ROOT / "problem_statement.md").is_file(),
            f"repo root does not look like the checkout: {config.REPO_ROOT}",
        )
        self.assertEqual(config.REPO_ROOT, REPO_ROOT)

    def test_output_contract_columns(self) -> None:
        self.assertEqual(
            config.OUTPUT_COLUMNS,
            (
                "case_id",
                "allocations_json",
                "unallocated_budget_usd",
                "decision_metrics_json",
                "creative_recommendations_json",
                "comparisons_json",
                "evidence_refs_json",
                "rationale",
            ),
        )

    def test_expected_row_count(self) -> None:
        self.assertEqual(config.EXPECTED_ROW_COUNT, 500)

    def test_status_vocabulary_is_fixed(self) -> None:
        # dataset/output_json.md fixes these five strings.
        self.assertEqual(
            config.ALL_STATUSES,
            frozenset(
                {"confirmed", "pending", "unavailable", "partial_window", "projected"}
            ),
        )

    def test_objectives_match_the_dataset(self) -> None:
        self.assertEqual(
            config.ALL_OBJECTIVES,
            frozenset({"cost_per_outcome", "net_value", "max_confirmed_outcomes"}),
        )

    def test_models_are_declared_free(self) -> None:
        # Models list at $0; usage_report.md must state that explicitly.
        for model in (
            config.MODEL_TEXT_PRIMARY,
            config.MODEL_TEXT_FALLBACK,
            config.MODEL_VISION,
        ):
            self.assertIn(model, config.MODEL_COST_USD_PER_MTOK)

    def test_run_id_is_stable_within_a_process(self) -> None:
        self.assertEqual(config.RUN_ID, config.RUN_ID)
        self.assertTrue(config.RUN_ID)


class TestDatasetInputsExist(unittest.TestCase):
    """Every file the scored run needs is present."""

    def test_requests_csv_exists(self) -> None:
        self.assertTrue(config.REQUESTS_CSV.is_file(), config.REQUESTS_CSV)

    def test_eight_sqlite_sources_exist(self) -> None:
        self.assertEqual(len(config.SQLITE_FILES), 8)
        missing = [n for n, p in config.SQLITE_FILES.items() if not p.is_file()]
        self.assertEqual(missing, [], f"missing sqlite sources: {missing}")

    def test_briefs_directory_has_thirty_briefs(self) -> None:
        briefs = sorted(config.BRIEFS_DIR.glob("*.md"))
        self.assertEqual(len(briefs), 30, f"expected 30 briefs, found {len(briefs)}")

    def test_every_brief_declares_a_campaign_id(self) -> None:
        pattern = re.compile(r"Campaign ID\*\*\s*`(campaign_\d+)`")
        found = set()
        for brief in sorted(config.BRIEFS_DIR.glob("*.md")):
            text = brief.read_text(encoding="utf-8")
            match = pattern.search(text)
            self.assertIsNotNone(match, f"no Campaign ID in {brief.name}")
            found.add(match.group(1))
        self.assertEqual(len(found), 30, f"expected 30 distinct campaign ids, got {len(found)}")

    def test_media_directory_exists(self) -> None:
        self.assertTrue(config.MEDIA_DIR.is_dir(), config.MEDIA_DIR)

    def test_sample_requests_are_disjoint_from_scored(self) -> None:
        def ids(path: Path) -> set[str]:
            with path.open(encoding="utf-8", newline="") as handle:
                return {row["case_id"] for row in csv.DictReader(handle)}

        scored = ids(config.REQUESTS_CSV)
        sample = ids(config.SAMPLE_REQUESTS_CSV)
        self.assertEqual(len(scored), 500, "expected 500 scored case ids")
        self.assertEqual(len(sample), 37, "expected 37 sample case ids")
        self.assertEqual(
            scored & sample,
            set(),
            "sample and scored case ids must not overlap",
        )

    def test_sample_output_covers_the_sample_requests(self) -> None:
        def ids(path: Path) -> set[str]:
            with path.open(encoding="utf-8", newline="") as handle:
                return {row["case_id"] for row in csv.DictReader(handle)}

        self.assertEqual(ids(config.SAMPLE_OUTPUT_CSV), ids(config.SAMPLE_REQUESTS_CSV))


class TestCli(unittest.TestCase):
    """The CLI parses and resolves its defaults."""

    def test_defaults(self) -> None:
        args = agent_main.build_parser().parse_args([])
        self.assertIsNone(args.limit)
        self.assertFalse(args.resume)
        self.assertFalse(args.no_llm)
        self.assertEqual(args.out, config.OUTPUT_CSV)
        self.assertEqual(args.requests, config.REQUESTS_CSV)

    def test_limit_parses(self) -> None:
        args = agent_main.build_parser().parse_args(["--limit", "3"])
        self.assertEqual(args.limit, 3)

    def test_main_returns_zero_on_valid_config(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = agent_main.main([])
        self.assertEqual(code, 0)
        self.assertIn("run plan", buffer.getvalue())

    def test_main_rejects_bad_limit(self) -> None:
        # main() returns a nonzero exit code on a bad configuration.
        with redirect_stdout(io.StringIO()):
            code = agent_main.main(["--limit", "0"])
        self.assertEqual(code, 2)

    def test_validate_inputs_reports_missing_requests(self) -> None:
        args = agent_main.build_parser().parse_args(
            ["--requests", str(REPO_ROOT / "does-not-exist.csv")]
        )
        problems = agent_main.validate_inputs(args)
        self.assertTrue(any("requests CSV not found" in p for p in problems))

    def test_help_runs_as_a_subprocess(self) -> None:
        result = subprocess.run(
            [sys.executable, str(CODE_DIR / "main.py"), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--no-llm", result.stdout)

    def test_default_run_as_a_subprocess(self) -> None:
        result = subprocess.run(
            [sys.executable, str(CODE_DIR / "main.py"), "--limit", "1"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Step 0 scaffold", result.stdout)


class TestGitignoreCoversArtifacts(unittest.TestCase):
    """Generated submissions can never be committed by accident."""

    REQUIRED_PATTERNS = [
        "output.csv",
        "code.zip",
        "chat_transcript.zip",
        "agent-trace.zip",
        "agent-trace/",
        "submission-stage/",
        "code/traces/",
        "code/cache/",
        "__pycache__/",
        ".venv/",
        ".env",
        "*.key",
        "*.pem",
    ]

    def setUp(self) -> None:
        self.gitignore = REPO_ROOT / ".gitignore"
        self.assertTrue(self.gitignore.is_file(), ".gitignore is missing")
        self.lines = {
            line.strip()
            for line in self.gitignore.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }

    def test_required_patterns_present(self) -> None:
        missing = [p for p in self.REQUIRED_PATTERNS if p not in self.lines]
        self.assertEqual(missing, [], f".gitignore missing: {missing}")

    def test_generated_artifacts_are_ignored_by_git(self) -> None:
        # Ask git directly rather than trusting the file contents.
        probes = ["output.csv", "code.zip", "chat_transcript.zip", "agent-trace.zip"]
        result = subprocess.run(
            ["git", "check-ignore", *probes],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        ignored = {line.strip() for line in result.stdout.splitlines() if line.strip()}
        for probe in probes:
            self.assertIn(probe, ignored, f"{probe} is not ignored by git")


class TestNoSensitiveFilesTracked(unittest.TestCase):
    """A guard against shipping credentials later on."""

    def test_no_env_or_key_files_are_tracked(self) -> None:
        result = subprocess.run(
            ["git", "ls-files"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        tracked = result.stdout.splitlines()
        offenders = [
            path
            for path in tracked
            if path.endswith((".key", ".pem", ".p12"))
            or Path(path).name.startswith(".env")
        ]
        self.assertEqual(offenders, [], f"sensitive files tracked: {offenders}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
