"""Entry point for the marketing allocation agent.

Usage
-----
    python code/main.py                 # full scored run -> output.csv
    python code/main.py --limit 5       # first N requests (smoke test)
    python code/main.py --no-llm        # deterministic only, no model calls
    python code/main.py --out other.csv # write somewhere else

At Step 0 this resolves configuration and prints the plan without doing work.
The staged pipeline is wired in later steps:

    Step 1  evidence.CaseContext
    Step 4  candidates
    Step 5  baseline allocator
    Step 6  verify + writer  -> first valid output.csv (no LLM)
    Step 7  spec.AskSpec
    Step 9  special rules
    Step 12 number slots
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow `python code/main.py` from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import config  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Recommend ad allocations for the December 2026 Orchestrate challenge.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="process only the first N requests (smoke test)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="skip rows already present in the output file",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=config.OUTPUT_CSV,
        metavar="PATH",
        help=f"output CSV path (default: {config.OUTPUT_CSV})",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="deterministic only; never call a model",
    )
    parser.add_argument(
        "--requests",
        type=Path,
        default=config.REQUESTS_CSV,
        metavar="PATH",
        help="input requests CSV (default: dataset/marketing_requests.csv)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress the run summary",
    )
    return parser


def validate_inputs(args: argparse.Namespace) -> list[str]:
    """Return a list of problems with the resolved configuration."""
    problems: list[str] = []

    if not args.requests.exists():
        problems.append(f"requests CSV not found: {args.requests}")

    missing = [name for name, path in config.SQLITE_FILES.items() if not path.exists()]
    if missing:
        problems.append(f"missing sqlite sources: {', '.join(sorted(missing))}")

    if not config.BRIEFS_DIR.is_dir():
        problems.append(f"briefs directory not found: {config.BRIEFS_DIR}")

    if not config.MEDIA_DIR.is_dir():
        problems.append(f"media directory not found: {config.MEDIA_DIR}")

    if args.limit is not None and args.limit <= 0:
        problems.append("--limit must be a positive integer")

    return problems


def summarise(args: argparse.Namespace) -> str:
    """Human-readable description of what this run would do."""
    mode = "deterministic only (--no-llm)" if args.no_llm else "deterministic + LLM"
    scope = f"first {args.limit} request(s)" if args.limit else "all scored requests"
    models = "none" if args.no_llm else config.MODEL_TEXT_PRIMARY
    lines = [
        "Orchestrate agent - run plan",
        f"  run id      : {config.RUN_ID}",
        f"  repo root   : {config.REPO_ROOT}",
        f"  requests    : {args.requests}",
        f"  scope       : {scope}",
        f"  output      : {args.out}",
        f"  mode        : {mode}",
        f"  text model  : {models}",
        f"  sqlite srcs : {len(config.SQLITE_FILES)}",
        f"  output cols : {len(config.OUTPUT_COLUMNS)}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    problems = validate_inputs(args)
    if problems:
        print("configuration problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2

    if not args.quiet:
        print(summarise(args))
        print("  pipeline    : not wired yet (Step 0 scaffold)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
