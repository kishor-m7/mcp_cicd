"""Business logic behind the MCP tools, independent of the MCP SDK."""

from cicd_mcp.analyzer import (
    RULES,
    UNKNOWN_FIXES,
    LogAnalyzer,
    RuleBasedAnalyzer,
    redact,
    validate_log,
    MAX_LOG_CHARS,
)
from cicd_mcp.database import FailureDatabase
from cicd_mcp.github import GitHubClient, RunSource, parse_github_target
from cicd_mcp.models import (
    Classification,
    FailureCategory,
    FailureHistory,
    FixSuggestion,
    GitHubRunAnalysis,
    PipelineAnalysis,
)

MAX_NAME_CHARS = 200
MAX_JOBS = 5


def _clean_name(value: str, field: str) -> str:
    name = value.strip()
    if not name:
        raise ValueError(f"{field} must not be empty.")
    if len(name) > MAX_NAME_CHARS or not name.isprintable():
        raise ValueError(f"{field} must be printable and at most {MAX_NAME_CHARS} characters.")
    return redact(name)


class PipelineTools:
    """The operations exposed as MCP tools."""

    def __init__(self, database: FailureDatabase, analyzer: LogAnalyzer | None = None,
                 github: RunSource | None = None) -> None:
        self.database = database
        self.github = github or GitHubClient()
        self.analyzer = analyzer or RuleBasedAnalyzer()

    def analyze_pipeline_logs(
        self, pipeline_name: str, log_content: str, job_name: str | None = None
    ) -> PipelineAnalysis:
        """Analyze a log and store a report when errors are found."""
        pipeline = _clean_name(pipeline_name, "pipeline_name")
        job = _clean_name(job_name, "job_name") if job_name and job_name.strip() else None
        result = self.analyzer.analyze(log_content)
        report_id = None
        if result.confidence != "none":
            report_id = self.database.insert_report(
                pipeline_name=pipeline,
                job_name=job,
                failure_category=result.failure_category,
                error_summary=result.error_summary,
                root_cause=result.root_cause,
                recommended_fix="\n".join(result.recommended_fix),
            )
        return PipelineAnalysis(
            **result.model_dump(),
            pipeline_name=pipeline,
            job_name=job,
            report_id=report_id,
            saved=report_id is not None,
        )

    def suggest_pipeline_fix(self, failure_category: str, error_message: str) -> FixSuggestion:
        """Recommend troubleshooting steps for an error message."""
        requested = FailureCategory.parse(failure_category)
        validate_log(error_message)
        result = self.analyzer.analyze(error_message)
        matched = [r for r in RULES if r.rule_id in result.matched_rules]
        # Prefer rules in the requested category; matched_rules is already ranked.
        matched.sort(key=lambda r: result.matched_rules.index(r.rule_id))
        in_category = [r for r in matched if r.category == requested]
        note = None

        if in_category:
            rule = in_category[0]
        elif matched:
            rule = matched[0]
            if requested != FailureCategory.UNKNOWN:
                note = (f"The message looks like a {rule.category.value}, not a "
                        f"{requested.value}. Advice follows the message.")
        else:
            rule = next((r for r in RULES if r.category == requested), None)
            if rule:
                note = (f"No rule matched the message. This is general {requested.value} "
                        "guidance and may not fit this error.")

        if rule is None:
            return FixSuggestion(
                failure_category=requested,
                detected_category=result.failure_category,
                matched_rule=None,
                probable_root_causes=["The cause cannot be determined from this message."],
                troubleshooting_steps=list(UNKNOWN_FIXES),
                explanation="No known pattern matched, so these are general investigation steps.",
                note=note,
            )

        causes = [rule.root_cause]
        causes += [r.root_cause for r in matched if r.rule_id != rule.rule_id]
        return FixSuggestion(
            failure_category=requested,
            detected_category=result.failure_category,
            matched_rule=rule.rule_id if matched else None,
            probable_root_causes=causes[:3],
            troubleshooting_steps=list(rule.fixes),
            explanation=(f"{rule.root_cause} Start with: {rule.fixes[0]} "
                         "Work through the remaining steps in order."),
            note=note,
        )

    def classify_pipeline_failure(self, log_content: str) -> Classification:
        """Return only the category, with supporting evidence. Nothing is stored."""
        result = self.analyzer.analyze(log_content)
        return Classification(
            failure_category=result.failure_category,
            confidence=result.confidence,
            matched_rules=result.matched_rules,
            evidence=result.evidence,
        )

    def get_failure_history(
        self,
        pipeline_name: str | None = None,
        failure_category: str | None = None,
        limit: int = 10,
    ) -> FailureHistory:
        """Return stored reports, newest first, with optional filters."""
        category = (FailureCategory.parse(failure_category)
                    if failure_category and failure_category.strip() else None)
        reports = self.database.search_reports(
            (pipeline_name or "").strip() or None, category, limit
        )
        return FailureHistory(count=len(reports), reports=reports)

    def analyze_github_run(
        self, repository: str, run_id: int | None = None
    ) -> GitHubRunAnalysis:
        """Fetch and analyze the failed jobs of a run (latest failed by default)."""
        repo, url_run_id = parse_github_target(repository)
        effective_run_id = run_id if run_id is not None else url_run_id
        if effective_run_id is not None and effective_run_id < 1:
            raise ValueError("run_id must be a positive number.")
        run = (self.github.get_run(repo, effective_run_id) if effective_run_id
               else self.github.latest_failed_run(repo))
        if run is None:
            return GitHubRunAnalysis(repository=repo, message="No failed workflow runs found.")

        jobs = self.github.failed_jobs(repo, run.id)
        analyses = []
        for job in jobs[:MAX_JOBS]:
            log = self.github.job_log(repo, job.id)[-MAX_LOG_CHARS:]
            if log.strip():
                name = f"{repo}: {run.name}"[:MAX_NAME_CHARS]
                analyses.append(self.analyze_pipeline_logs(name, log, job.name[:MAX_NAME_CHARS]))
        message = f"Analyzed {len(analyses)} of {len(jobs)} failed job(s)."
        if not jobs:
            message = "This run has no failed jobs."
        return GitHubRunAnalysis(
            repository=repo, run_id=run.id, run_url=run.url, workflow=run.name,
            failed_job_count=len(jobs), jobs=analyses, message=message,
        )
