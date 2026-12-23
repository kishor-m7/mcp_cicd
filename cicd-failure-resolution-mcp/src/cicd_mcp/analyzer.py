"""Deterministic, rule-based CI/CD log analyzer (no LLM is involved).

To add a failure pattern, append a :class:`Rule` to :data:`RULES`. To plug in
another engine (for example an AI model), implement :class:`LogAnalyzer`.
"""

import re
from dataclasses import dataclass
from typing import Protocol

from cicd_mcp.models import AnalysisResult, Confidence, Evidence, FailureCategory

MAX_LOG_CHARS = 1_000_000
MAX_LINE_CHARS = 300
MAX_EVIDENCE = 10
MAX_WARNINGS = 10


@dataclass(frozen=True)
class Rule:
    """A failure pattern. Higher ``priority`` means a more specific cause."""

    rule_id: str
    category: FailureCategory
    priority: int
    patterns: tuple[re.Pattern[str], ...]
    root_cause: str
    fixes: tuple[str, ...]

    def matches(self, line: str) -> bool:
        """Return True if any pattern occurs in the line."""
        return any(pattern.search(line) for pattern in self.patterns)


def _rule(
    rule_id: str,
    category: FailureCategory,
    priority: int,
    patterns: list[str],
    root_cause: str,
    fixes: list[str],
) -> Rule:
    compiled = tuple(re.compile(p, re.IGNORECASE) for p in patterns)
    return Rule(rule_id, category, priority, compiled, root_cause, tuple(fixes))


C = FailureCategory

RULES: tuple[Rule, ...] = (
    _rule(
        "python-module-not-found", C.DEPENDENCY, 90,
        [r"\bModuleNotFoundError\b", r"\bNo module named\b"],
        "A Python module needed by the job is not installed in the environment running it.",
        ["Add the package to requirements.txt or pyproject.toml.",
         "Make sure the install step runs before this step, in the same environment.",
         "Check that the import name maps to the right package (for example, 'yaml' is PyYAML).",
         "For local packages, install the project itself (pip install -e . or uv sync)."],
    ),
    _rule(
        "npm-install", C.DEPENDENCY, 88,
        [r"npm (ERR!|error).*\b(ERESOLVE|E404|ETARGET|EUSAGE|EINTEGRITY)\b",
         r"npm (ERR!|error).*(unable to resolve dependency tree|No matching version)",
         r"\bERESOLVE\b"],
        "npm could not resolve or download a consistent set of packages.",
        ["Read the first npm error to find the package and version that conflict.",
         "Regenerate package-lock.json with npm install locally and commit it.",
         "Use the same Node.js and npm versions locally and in CI.",
         "Check the registry URL and that the requested version exists."],
    ),
    _rule(
        "pip-resolution", C.DEPENDENCY, 87,
        [r"Could not find a version that satisfies the requirement",
         r"No matching distribution found", r"ResolutionImpossible"],
        "pip cannot find package versions that satisfy the requirements.",
        ["Check the package name and version pin.",
         "Confirm the package supports the Python version used by the job.",
         "Relax conflicting pins and regenerate the lock file."],
    ),
    _rule(
        "python-import-error", C.DEPENDENCY, 80,
        [r"\bImportError\b"],
        "An import failed, commonly because of a version mismatch or a circular import.",
        ["Check the installed version of the package against the one you develop with.",
         "Pin a compatible version.",
         "If the message mentions a partially initialized module, break the circular import."],
    ),
    _rule(
        "python-syntax-error", C.BUILD, 85,
        [r"\b(SyntaxError|IndentationError|TabError)\b"],
        "The source code cannot be parsed.",
        ["Open the file and line shown in the traceback and fix the syntax.",
         "Run python -m compileall on the source folder locally.",
         "Check that CI uses a Python version that supports the syntax you wrote."],
    ),
    _rule(
        "assertion-failure", C.TEST, 70,
        [r"\bAssertionError\b", r"(^|\]\s+)E\s+assert\b"],
        "A test assertion failed: actual behaviour differs from expected behaviour.",
        ["Run the failing test alone: pytest path::test_name -vv.",
         "Compare the actual and expected values in the log.",
         "Decide whether the code or the test expectation is wrong, then fix that one."],
    ),
    _rule(
        "pytest-failure", C.TEST, 65,
        [r"(^|\]\s+)FAILED\s+\S+", r"=+.*\b[1-9]\d* failed\b", r"\bTests:\s+[1-9]\d* failed"],
        "One or more automated tests failed.",
        ["Open the first failing test in the log and reproduce it locally.",
         "Check for differences between CI and local setup (data, time zone, environment variables).",
         "Fix the defect or the test, then rerun the whole suite."],
    ),
    _rule(
        "docker-build", C.BUILD, 40,
        [r"failed to solve", r"docker build.*(failed|error)",
         r"ERROR:.*process \"/bin/(ba)?sh -c", r"returned a non-zero code"],
        "A Docker image build instruction failed.",
        ["Find the failing Dockerfile instruction and the first error above it.",
         "Reproduce with docker build --progress=plain --no-cache .",
         "Check the base image tag and that copied files are in the build context."],
    ),
    _rule(
        "compile-error", C.BUILD, 45,
        [r"\berror TS\d+\b", r"\bBUILD FAILED\b", r"\bBUILD FAILURE\b",
         r"\bCompilation (failed|error)\b"],
        "The compiler or build tool reported errors.",
        ["Fix the first compiler error; later ones are often consequences.",
         "Run the same build command locally with a clean cache."],
    ),
    _rule(
        "configuration-missing", C.CONFIGURATION, 75,
        [r"(environment variable|env var)\b.*(not set|missing|required|undefined)",
         r"(missing|undefined) (required )?(environment variable|secret|configuration)",
         r"\bKeyError: ['\"](?-i:[A-Z][A-Z0-9]*_[A-Z0-9_]+)['\"]", r"\bInvalid workflow file\b",
         r"\b(yaml\.\w+\.)?(ScannerError|ParserError)\b"],
        "The pipeline configuration is invalid or a required setting is missing.",
        ["Define the missing variable or secret for this pipeline and environment.",
         "Check secret names for typos and that forks or branches may read them.",
         "Validate the pipeline YAML before committing."],
    ),
    _rule(
        "permission-denied", C.CONFIGURATION, 68,
        [r"permission denied", r"\bEACCES\b"],
        "The job lacks permission for a file, socket or remote service.",
        ["Identify which file or service refused access.",
         "For scripts, set the executable bit: git update-index --chmod=+x script.sh.",
         "Review the runner user, token scopes and service account roles.",
         "Grant only the permission required; avoid chmod 777."],
    ),
    _rule(
        "deployment-timeout", C.DEPLOYMENT, 78,
        [r"deploy(ment)?\b.*(timed out|exceeded its progress deadline)",
         r"deploy(ment)? timeout (after|exceeded|reached|error)",
         r"\b(error|fatal)\b.*deploy(ment)?\b.*timeout",
         r"exceeded its progress deadline", r"timed out waiting for .*(rollout|deployment|condition)",
         r"ProgressDeadlineExceeded"],
        "The new release did not become healthy within the deployment time limit.",
        ["Check the logs and events of the new instances.",
         "Verify the readiness and health-check path and port.",
         "Confirm required services and configuration are reachable from the target.",
         "Roll back if users are affected; raise the timeout only if startup is truly slow."],
    ),
    _rule(
        "deployment-crash", C.DEPLOYMENT, 76,
        [r"CrashLoopBackOff", r"ImagePullBackOff", r"\bdeployment failed\b",
         r"health ?check failed"],
        "The deployed service failed to start or pass its health check.",
        ["Inspect the container logs and events.",
         "Verify the image tag exists and registry credentials work.",
         "Roll back to the last healthy release while investigating."],
    ),
    _rule(
        "connection-refused", C.INFRASTRUCTURE, 60,
        [r"connection refused", r"\bECONNREFUSED\b"],
        "Nothing accepted the connection: the service is down, not ready, or the address is wrong.",
        ["Confirm the host and port the job is using.",
         "Check the service is running and add a readiness wait before using it.",
         "In containers, use the service name instead of localhost where appropriate.",
         "Check firewall and network policy rules."],
    ),
    _rule(
        "resource-exhausted", C.INFRASTRUCTURE, 82,
        [r"No space left on device", r"\bOOMKilled\b", r"JavaScript heap out of memory",
         r"Cannot allocate memory", r"runner has received a shutdown signal"],
        "The build machine ran out of resources or was shut down.",
        ["Check disk and memory usage on the runner.",
         "Clear old caches and images, or use a larger runner.",
         "Retry once to rule out a transient runner fault."],
    ),
    _rule(
        "npm-generic", C.DEPENDENCY, 35,
        [r"npm (ERR!|error) code\b(?! ELIFECYCLE)", r"npm (install|ci)\b.*failed"],
        "An npm command failed during dependency installation.",
        ["Find the npm error code and the first error message.",
         "Run npm ci locally with the same Node.js version."],
    ),
)

# GitHub Actions starts every log line with a timestamp.
_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_WARNING = re.compile(
    r"^\s*(\d{4}-\d\d-\d\dT\S+\s+)?(\[[\w .-]+\]\s*)*(\[?warn(ing)?\]?\b|npm warn\b|##\[warning\])|\b\w*Warning:",
    re.IGNORECASE,
)
_GENERIC_ERROR = re.compile(
    r"\b(error|fatal|failed|failure|exception|traceback)\b|\w+Error\b|##\[error\]", re.IGNORECASE
)
_ZERO_COUNTS = re.compile(r"\b(0|no) (errors?|failed|failures?)\b", re.IGNORECASE)

_SECRETS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(bearer|token)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"(?i)([A-Z0-9_]*(password|passwd|secret|token|api[_-]?key)[A-Z0-9_]*\s*[=:]\s*)\S+"),
     r"\1[REDACTED]"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})\b"), "[REDACTED]"),
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1[REDACTED]@"),
)


def redact(text: str) -> str:
    """Mask common credential formats. Best effort, not a secret scanner."""
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


def _clean(line: str) -> str:
    return redact(_ANSI.sub("", line).strip())[:MAX_LINE_CHARS]


def validate_log(log_content: str) -> None:
    """Reject empty or oversized input.

    Raises:
        ValueError: if the log is blank or longer than ``MAX_LOG_CHARS``.
    """
    if not log_content or not log_content.strip():
        raise ValueError("log_content must not be empty.")
    if len(log_content) > MAX_LOG_CHARS:
        raise ValueError(
            f"log_content exceeds {MAX_LOG_CHARS} characters; send the end of the log."
        )


class LogAnalyzer(Protocol):
    """Interface any analysis engine must satisfy."""

    def analyze(self, log_content: str) -> AnalysisResult:
        """Analyze a log and return a structured result."""
        ...


class RuleBasedAnalyzer:
    """Match each log line against an ordered set of rules."""

    def __init__(self, rules: tuple[Rule, ...] = RULES) -> None:
        self.rules = rules

    def analyze(self, log_content: str) -> AnalysisResult:
        """Classify a log and return evidence for the decision.

        The primary cause is the matching rule with the highest priority;
        ties go to the rule seen first. Warning lines never set the category.
        """
        validate_log(log_content)
        lines = log_content.splitlines()
        hits: dict[str, list[Evidence]] = {}
        rules_by_id: dict[str, Rule] = {}
        warnings: list[str] = []
        generic: list[Evidence] = []
        warning_count = 0
        error_count = 0

        for number, raw in enumerate(lines, start=1):
            line = _clean(raw)
            if not line:
                continue
            body = _TIMESTAMP.sub("", line)
            if _WARNING.search(body):
                warning_count += 1
                if len(warnings) < MAX_WARNINGS:
                    warnings.append(f"line {number}: {line}")
                continue
            matched = [rule for rule in self.rules if rule.matches(body)]
            for rule in matched:
                rules_by_id[rule.rule_id] = rule
                hits.setdefault(rule.rule_id, []).append(
                    Evidence(line_number=number, line=line, rule_id=rule.rule_id)
                )
            is_generic = bool(_GENERIC_ERROR.search(_ZERO_COUNTS.sub("", body)))
            if matched or is_generic:
                error_count += 1
                if not matched and len(generic) < MAX_EVIDENCE:
                    generic.append(Evidence(line_number=number, line=line, rule_id="generic-error"))

        counts = {"error_count": error_count, "warning_count": warning_count,
                  "total_lines": len(lines), "warnings": warnings}

        if not rules_by_id:
            return self._unknown(generic, counts)

        ranked = sorted(
            rules_by_id.values(),
            key=lambda r: (-r.priority, hits[r.rule_id][0].line_number),
        )
        primary = ranked[0]
        evidence = [item for rule in ranked for item in hits[rule.rule_id]][:MAX_EVIDENCE]
        others = list(dict.fromkeys(
            r.category for r in ranked if r.category != primary.category
        ))
        confidence: Confidence = (
            "high" if primary.priority >= 70 else "medium" if primary.priority >= 45 else "low"
        )
        return AnalysisResult(
            failure_category=primary.category,
            confidence=confidence,
            error_summary=hits[primary.rule_id][0].line,
            root_cause=primary.root_cause,
            recommended_fix=list(primary.fixes),
            evidence=evidence,
            matched_rules=[r.rule_id for r in ranked],
            other_categories=others,
            **counts,
        )

    @staticmethod
    def _unknown(generic: list[Evidence], counts: dict) -> AnalysisResult:
        found = bool(generic)
        return AnalysisResult(
            failure_category=FailureCategory.UNKNOWN,
            confidence="low" if found else "none",
            error_summary=generic[0].line if found else "No errors detected.",
            root_cause=("Errors were found but none match a known rule." if found
                        else "No failure indicators were found in this log."),
            recommended_fix=list(UNKNOWN_FIXES),
            evidence=generic,
            matched_rules=[],
            other_categories=[],
            **counts,
        )


UNKNOWN_FIXES: tuple[str, ...] = (
    "Read the log from the first error, not the last line.",
    "Rerun the job with verbose or debug logging.",
    "Compare with the last successful run: code, dependencies, runner image, configuration.",
)
