import pytest
from conftest import read_sample

from cicd_mcp.models import FailureCategory as C


def test_analyze_saves_report(tools, db):
    result = tools.analyze_pipeline_logs("web", read_sample("dependency_failure.log"), "test")
    assert result.saved and result.analysis_method == "rule-based"
    report = db.get_report(result.report_id)
    assert report.job_name == "test"
    assert report.failure_category == C.DEPENDENCY
    assert "requirements.txt" in report.recommended_fix


def test_analyze_successful_log_saves_nothing(tools):
    result = tools.analyze_pipeline_logs("web", "all good")
    assert not result.saved
    assert tools.get_failure_history().count == 0


def test_stored_report_has_no_secret(tools, db):
    result = tools.analyze_pipeline_logs("web", "Error: login failed DB_PASSWORD=hunter2")
    assert "hunter2" not in db.get_report(result.report_id).error_summary


@pytest.mark.parametrize(("name", "log"), [("", "x"), ("  ", "x"), ("a" * 201, "x"), ("web", "")])
def test_analyze_invalid_input(tools, name, log):
    with pytest.raises(ValueError):
        tools.analyze_pipeline_logs(name, log)


def test_suggest_fix(tools):
    result = tools.suggest_pipeline_fix("dependency", "ModuleNotFoundError: No module named 'x'")
    assert result.matched_rule == "python-module-not-found"
    assert result.troubleshooting_steps and result.note is None


def test_suggest_fix_reports_category_mismatch(tools):
    result = tools.suggest_pipeline_fix("Test Failure", "npm ERR! code ERESOLVE")
    assert result.detected_category == C.DEPENDENCY
    assert "looks like a Dependency Failure" in result.note


def test_suggest_fix_without_a_match(tools):
    general = tools.suggest_pipeline_fix("Build Failure", "something odd")
    assert general.matched_rule is None and "general" in general.note
    unknown = tools.suggest_pipeline_fix("Unknown Failure", "something odd")
    assert unknown.matched_rule is None and unknown.troubleshooting_steps


@pytest.mark.parametrize("category", list(C))
def test_every_category_accepted(tools, category):
    assert tools.suggest_pipeline_fix(category.value, "odd").failure_category == category


@pytest.mark.parametrize(("category", "message"), [("bogus", "x"), ("Test Failure", "  ")])
def test_suggest_fix_invalid_input(tools, category, message):
    with pytest.raises(ValueError):
        tools.suggest_pipeline_fix(category, message)


def test_classify_does_not_save(tools):
    assert tools.classify_pipeline_failure("SyntaxError: bad").failure_category == C.BUILD
    assert tools.get_failure_history().count == 0


def test_history_filters(tools):
    tools.analyze_pipeline_logs("api", "SyntaxError: bad")
    tools.analyze_pipeline_logs("web", "AssertionError")
    assert tools.get_failure_history().reports[0].pipeline_name == "web"
    assert tools.get_failure_history("api").count == 1
    assert tools.get_failure_history(failure_category="test").reports[0].pipeline_name == "web"
    assert tools.get_failure_history(limit=1).count == 1
    with pytest.raises(ValueError):
        tools.get_failure_history(failure_category="bogus")
