"""Pydantic models and enumerations shared across the application."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class FailureCategory(str, Enum):
    """Supported pipeline failure categories."""

    BUILD = "Build Failure"
    DEPENDENCY = "Dependency Failure"
    TEST = "Test Failure"
    CONFIGURATION = "Configuration Failure"
    DEPLOYMENT = "Deployment Failure"
    INFRASTRUCTURE = "Infrastructure Failure"
    UNKNOWN = "Unknown Failure"

    @classmethod
    def parse(cls, value: str) -> "FailureCategory":
        """Parse ``"Test Failure"``, ``"test"`` or ``"test_failure"``.

        Raises:
            ValueError: if the text does not name a category.
        """
        key = value.strip().lower().replace("_", " ").replace("-", " ")
        key = key.removesuffix(" failure").strip()
        for category in cls:
            if category.value.lower().removesuffix(" failure") == key:
                return category
        allowed = ", ".join(c.value for c in cls)
        raise ValueError(f"Unknown failure category {value!r}. Use one of: {allowed}.")


Confidence = Literal["high", "medium", "low", "none"]


class Evidence(BaseModel):
    """A log line that matched a rule."""

    line_number: int = Field(ge=1)
    line: str
    rule_id: str


class AnalysisResult(BaseModel):
    """Outcome of analyzing a log."""

    failure_category: FailureCategory
    confidence: Confidence
    error_summary: str
    root_cause: str
    recommended_fix: list[str]
    evidence: list[Evidence]
    warnings: list[str]
    matched_rules: list[str]
    other_categories: list[FailureCategory]
    error_count: int
    warning_count: int
    total_lines: int


class PipelineAnalysis(AnalysisResult):
    """Analysis of a named pipeline run, plus its stored report id."""

    pipeline_name: str
    job_name: str | None = None
    report_id: int | None = None
    saved: bool = False
    analysis_method: str = "rule-based"


class Classification(BaseModel):
    """Category assigned to a piece of log text."""

    failure_category: FailureCategory
    confidence: Confidence
    matched_rules: list[str]
    evidence: list[Evidence]


class FixSuggestion(BaseModel):
    """Troubleshooting advice for one error."""

    failure_category: FailureCategory
    detected_category: FailureCategory
    matched_rule: str | None
    probable_root_causes: list[str]
    troubleshooting_steps: list[str]
    explanation: str
    note: str | None = None


class FailureReport(BaseModel):
    """A row of the ``failure_reports`` table."""

    id: int
    pipeline_name: str
    job_name: str | None
    failure_category: FailureCategory
    error_summary: str
    root_cause: str
    recommended_fix: str
    created_at: str


class FailureHistory(BaseModel):
    """Result of a history query."""

    count: int
    reports: list[FailureReport]


class GitHubRunAnalysis(BaseModel):
    """Analysis of the failed jobs in one GitHub Actions run."""

    repository: str
    run_id: int | None = None
    run_url: str | None = None
    workflow: str | None = None
    failed_job_count: int = 0
    jobs: list[PipelineAnalysis] = Field(default_factory=list)
    message: str
