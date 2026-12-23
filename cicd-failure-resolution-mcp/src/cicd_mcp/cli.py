"""Direct CLI runner for analyzing real GitHub Actions runs without sample data."""

import argparse
import getpass
import json
import os
import sys
from collections.abc import Sequence

from cicd_mcp.database import DatabaseError, FailureDatabase
from cicd_mcp.github import TOKEN_ENV_VAR, GitHubClient, GitHubError, load_dotenv_if_present
from cicd_mcp.models import FailureHistory, GitHubRunAnalysis
from cicd_mcp.tools import PipelineTools


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cicd-github",
        description="Fetch and analyze failed GitHub Actions runs from a real GitHub repository.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="GitHub repo (owner/name, repo URL, or Actions run URL).",
    )
    parser.add_argument(
        "-r",
        "--repo",
        dest="repo",
        help="GitHub repo (owner/name, repo URL, or Actions run URL).",
    )
    parser.add_argument(
        "--run-id",
        type=int,
        default=None,
        help="Specific GitHub Actions run ID (default: latest failed run).",
    )
    parser.add_argument(
        "--token",
        default=None,
        help=f"GitHub token (prefer setting {TOKEN_ENV_VAR} or .env instead of passing on CLI).",
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="Show stored failure reports from the local database instead of fetching GitHub.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of history reports to show (1-100, default: 10).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print structured JSON output.",
    )
    return parser


def _format_run_analysis(result: GitHubRunAnalysis) -> str:
    lines = [
        f"Repository : {result.repository}",
        f"Status     : {result.message}",
    ]
    if result.workflow:
        lines.append(f"Workflow   : {result.workflow}")
    if result.run_id is not None:
        lines.append(f"Run ID     : {result.run_id}")
    if result.run_url:
        lines.append(f"Run URL    : {result.run_url}")

    for idx, job in enumerate(result.jobs, start=1):
        lines.append("")
        lines.append(f"--- Job {idx}: {job.job_name or job.pipeline_name} ---")
        lines.append(f"Category   : {job.failure_category.value} (confidence: {job.confidence})")
        if job.report_id is not None:
            lines.append(f"Report ID  : {job.report_id} (saved to database)")
        lines.append(f"Error      : {job.error_summary}")
        lines.append(f"Root Cause : {job.root_cause}")
        if job.matched_rules:
            lines.append(f"Rules      : {', '.join(job.matched_rules)}")
        if job.evidence:
            lines.append("Evidence   :")
            for ev in job.evidence[:5]:
                lines.append(f"  L{ev.line_number}: {ev.line}")
        if job.recommended_fix:
            lines.append("Fixes      :")
            for step_num, step in enumerate(job.recommended_fix, start=1):
                lines.append(f"  {step_num}. {step}")

    return "\n".join(lines)


def _format_history(history: FailureHistory) -> str:
    if not history.reports:
        return "No failure reports stored in the database yet."
    lines = [f"Stored failure reports ({history.count}):"]
    for report in history.reports:
        job_part = f" [{report.job_name}]" if report.job_name else ""
        lines.append(
            f"\n#{report.id} | {report.created_at} | {report.pipeline_name}{job_part}\n"
            f"  Category : {report.failure_category.value}\n"
            f"  Error    : {report.error_summary}\n"
            f"  Cause    : {report.root_cause}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run GitHub Actions failure analysis directly from the command line."""
    load_dotenv_if_present()
    parser = _build_parser()
    args = parser.parse_args(argv)

    database = FailureDatabase()

    if args.history:
        try:
            tools = PipelineTools(database)
            history = tools.get_failure_history(
                pipeline_name=args.repo or args.target,
                limit=args.limit,
            )
        except (ValueError, DatabaseError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if args.as_json:
            print(json.dumps(history.model_dump(mode="json"), indent=2))
        else:
            print(_format_history(history))
        return 0

    repository = (args.repo or args.target or "").strip()
    if not repository:
        if not sys.stdin.isatty():
            parser.error("Provide a GitHub repository or run URL (e.g. https://github.com/owner/repo).")
        repository = input("GitHub repository or Actions run URL: ").strip()

    token = (args.token or os.getenv(TOKEN_ENV_VAR, "")).strip()
    if not token and sys.stdin.isatty():
        token = getpass.getpass(f"{TOKEN_ENV_VAR} (input hidden): ").strip()

    try:
        tools = PipelineTools(database, github=GitHubClient(token=token or None))
        result = tools.analyze_github_run(repository, args.run_id)
    except (ValueError, GitHubError, DatabaseError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result.model_dump(mode="json"), indent=2))
    else:
        print(_format_run_analysis(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
