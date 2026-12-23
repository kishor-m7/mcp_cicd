import pytest
from conftest import read_sample

from cicd_mcp.analyzer import MAX_LOG_CHARS, RuleBasedAnalyzer, redact
from cicd_mcp.models import FailureCategory as C

analyze = RuleBasedAnalyzer().analyze


@pytest.mark.parametrize(("sample", "category", "rule"), [
    ("build_failure.log", C.BUILD, "python-syntax-error"),
    ("dependency_failure.log", C.DEPENDENCY, "python-module-not-found"),
    ("test_failure.log", C.TEST, "assertion-failure"),
    ("deployment_failure.log", C.DEPLOYMENT, "deployment-timeout"),
])
def test_sample_logs(sample, category, rule):
    text = read_sample(sample)
    result = analyze(text)
    assert result.failure_category == category
    assert result.matched_rules[0] == rule
    lines = text.splitlines()
    for item in result.evidence:
        assert item.line in lines[item.line_number - 1]


@pytest.mark.parametrize(("line", "category"), [
    ("ModuleNotFoundError: No module named 'x'", C.DEPENDENCY),
    ("ImportError: cannot import name 'y' from 'z'", C.DEPENDENCY),
    ("SyntaxError: invalid syntax", C.BUILD),
    ("AssertionError: values differ", C.TEST),
    ("FAILED tests/test_a.py::test_b", C.TEST),
    ("npm ERR! code ERESOLVE", C.DEPENDENCY),
    ("npm error code E404", C.DEPENDENCY),
    ("ERROR: failed to solve: dockerfile parse error", C.BUILD),
    ("bash: ./deploy.sh: Permission denied", C.CONFIGURATION),
    ("Error: connect ECONNREFUSED 127.0.0.1:5432", C.INFRASTRUCTURE),
    ("Deployment timed out after 300s", C.DEPLOYMENT),
    ("Error: environment variable API_URL is not set", C.CONFIGURATION),
    ("write failed: No space left on device", C.INFRASTRUCTURE),
])
def test_common_errors(line, category):
    assert analyze(line).failure_category == category


def test_unknown_failure():
    result = analyze("ERROR: flux capacitor misaligned")
    assert result.failure_category == C.UNKNOWN
    assert result.confidence == "low"
    assert result.evidence[0].rule_id == "generic-error"


def test_successful_log_is_not_a_failure():
    result = analyze("Build succeeded\n24 passed, 0 failed\n0 errors")
    assert (result.failure_category, result.confidence, result.error_count) == (C.UNKNOWN, "none", 0)


@pytest.mark.parametrize("line", [
    "WARNING: connection refused, retrying",
    "2026-01-01T00:00:00Z [build] WARNING: permission denied on cache",
    "npm warn ERESOLVE overriding peer dependency",
])
def test_warnings_do_not_set_category(line):
    result = analyze(line)
    assert result.warning_count == 1
    assert result.failure_category == C.UNKNOWN


def test_secondary_categories_reported():
    result = analyze(read_sample("deployment_failure.log"))
    assert result.other_categories == [C.INFRASTRUCTURE]


@pytest.mark.parametrize("text", ["", "   \n\t", "x" * (MAX_LOG_CHARS + 1)])
def test_invalid_log(text):
    with pytest.raises(ValueError):
        analyze(text)


@pytest.mark.parametrize("text", [
    "API_TOKEN=abc123supersecret",
    "Authorization: Bearer abcdefgh12345678",
    "postgres://admin:hunter2@db:5432",
    "key ghp_abcdefghijklmnopqrstuvwx",
])
def test_secrets_are_redacted(text):
    cleaned = redact(text)
    assert "[REDACTED]" in cleaned
    for secret in ("abc123supersecret", "abcdefgh12345678", "hunter2", "ghp_abc"):
        assert secret not in cleaned


@pytest.mark.parametrize("line", [
    "KeyError: 'name'",
    "npm ERR! code ELIFECYCLE",
    "Setting deployment timeout: 600s",
])
def test_known_false_positives_stay_unclassified(line):
    assert analyze(line).failure_category == C.UNKNOWN


@pytest.mark.parametrize(("line", "category"), [
    ("KeyError: 'DATABASE_URL'", C.CONFIGURATION),
    ("Deployment timeout after 600s", C.DEPLOYMENT),
])
def test_tightened_rules_still_match(line, category):
    assert analyze(line).failure_category == category
