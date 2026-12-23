"""GitHub integration, tested with a fake source and a local HTTP server."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cicd_mcp.cli import main as cli_main
from cicd_mcp.database import DB_ENV_VAR
from cicd_mcp.github import (
    TOKEN_ENV_VAR,
    GitHubClient,
    GitHubError,
    Job,
    Run,
    load_dotenv_if_present,
    parse_github_target,
    parse_repository,
)
from cicd_mcp.models import FailureCategory as C

LOG = (
    "\ufeff2026-12-23T04:00:00.1234567Z ##[group]Run pytest\n"
    "2026-12-23T04:00:01.1234567Z E       assert 1 == 2\n"
    "2026-12-23T04:00:02.1234567Z FAILED tests/test_a.py::test_b\n"
)


class FakeSource:
    def __init__(self, run=True, jobs=True):
        self.run, self.jobs = run, jobs

    def latest_failed_run(self, repository):
        return Run(id=7, name="CI", url="https://example.test/7") if self.run else None

    def get_run(self, repository, run_id):
        return Run(id=run_id, name="CI", url="https://example.test")

    def failed_jobs(self, repository, run_id):
        return [Job(id=1, name="unit")] if self.jobs else []

    def job_log(self, repository, job_id):
        return LOG.lstrip("\ufeff")


def test_analyzes_latest_failed_run(tools):
    tools.github = FakeSource()
    result = tools.analyze_github_run("https://github.com/me/app.git")
    assert result.repository == "me/app" and result.run_id == 7
    assert result.jobs[0].failure_category == C.TEST
    assert result.jobs[0].matched_rules == ["assertion-failure", "pytest-failure"]
    assert tools.get_failure_history("me/app").count == 1


@pytest.mark.parametrize(("source", "text"), [
    (FakeSource(run=False), "No failed workflow runs"),
    (FakeSource(jobs=False), "no failed jobs"),
])
def test_nothing_to_analyze(tools, source, text):
    tools.github = source
    assert text in tools.analyze_github_run("me/app").message


@pytest.mark.parametrize("bad", ["app", "a/b/c", "../x", "me/..", "me/app?x=1", ""])
def test_rejects_bad_repository(bad):
    with pytest.raises(ValueError):
        parse_repository(bad)


def test_missing_token(monkeypatch):
    monkeypatch.delenv(TOKEN_ENV_VAR, raising=False)
    with pytest.raises(GitHubError, match=TOKEN_ENV_VAR):
        GitHubClient().latest_failed_run("me/app")


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_http_flow_keeps_token_off_redirect(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    seen = {}

    class Storage(BaseHTTPRequestHandler):
        def do_GET(self):
            seen["storage"] = self.headers.get("Authorization")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(LOG.encode())

        def log_message(self, *args):
            pass

    storage = serve(Storage)

    class Api(BaseHTTPRequestHandler):
        def do_GET(self):
            seen["api"] = self.headers.get("Authorization")
            if self.path.endswith("/logs"):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{storage.server_port}/blob")
                self.end_headers()
                return
            if "/jobs" in self.path:
                body = {"jobs": [{"id": 1, "name": "a", "conclusion": "success"},
                                 {"id": 2, "name": "b", "conclusion": "failure"}]}
            else:
                body = {"workflow_runs": [{"id": 9, "name": "CI", "html_url": "u"}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    api = serve(Api)
    client = GitHubClient("secret-value", f"http://127.0.0.1:{api.server_port}")
    try:
        assert client.latest_failed_run("me/app").id == 9
        assert [j.id for j in client.failed_jobs("me/app", 9)] == [2]
        assert client.job_log("me/app", 2).startswith("2026-12-23")
    finally:
        api.shutdown()
        storage.shutdown()
    assert seen == {"api": "Bearer secret-value", "storage": None}


@pytest.mark.parametrize(("value", "expected"), [
    ("me/app", ("me/app", None)),
    ("https://github.com/me/app", ("me/app", None)),
    ("http://github.com/me/app/", ("me/app", None)),
    ("https://www.github.com/me/app.git", ("me/app", None)),
    ("github.com/me/app/actions", ("me/app", None)),
    ("https://github.com/me/app/actions/runs/42", ("me/app", 42)),
    ("https://github.com/me/app/actions/runs/42/job/99", ("me/app", 42)),
])
def test_parse_github_target_urls(value, expected):
    assert parse_github_target(value) == expected


def test_analyze_github_run_extracts_run_id_from_url(tools):
    tools.github = FakeSource()
    result = tools.analyze_github_run("https://github.com/me/app/actions/runs/12345/job/9")
    assert result.repository == "me/app"
    assert result.run_id == 12345
    assert result.jobs[0].failure_category == C.TEST


def test_load_dotenv_if_present(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nGITHUB_TOKEN='tok_from_dotenv'\nOTHER=keep\n", encoding="utf-8")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("OTHER", "already_set")

    load_dotenv_if_present(env_file)

    assert os.environ["GITHUB_TOKEN"] == "tok_from_dotenv"
    assert os.environ["OTHER"] == "already_set"


def test_cli_runs_real_github_flow_and_history(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "cli.db"
    monkeypatch.setenv(DB_ENV_VAR, str(db_path))
    monkeypatch.setenv(TOKEN_ENV_VAR, "test-token")
    monkeypatch.setattr("cicd_mcp.cli.GitHubClient", lambda token=None: FakeSource())

    exit_code = cli_main(["https://github.com/me/app/actions/runs/55", "--json"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["repository"] == "me/app"
    assert payload["run_id"] == 55
    assert payload["jobs"][0]["failure_category"] == "Test Failure"

    history_code = cli_main(["--history"])
    assert history_code == 0
    history_out = capsys.readouterr().out
    assert "me/app: CI" in history_out
    assert "Test Failure" in history_out
