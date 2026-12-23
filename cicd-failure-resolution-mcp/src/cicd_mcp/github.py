"""Read-only access to GitHub Actions runs and job logs (REST API)."""

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel

TOKEN_ENV_VAR = "GITHUB_TOKEN"
API_URL = "https://api.github.com"
API_VERSION = "2026-03-10"
MAX_DOWNLOAD_BYTES = 10_000_000
FAILED = ("failure", "timed_out")

_REPOSITORY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*)/[A-Za-z0-9._-]+")
_RUN_PATH = re.compile(r"^/actions/runs/(\d+)(?:/.*)?$")


class GitHubError(RuntimeError):
    """A GitHub request could not be completed."""


class Run(BaseModel):
    """The parts of a workflow run that the tool needs."""

    id: int
    name: str
    url: str


class Job(BaseModel):
    """A failed job of a workflow run."""

    id: int
    name: str


class RunSource(Protocol):
    """Where runs and logs come from (tests substitute a fake)."""

    def latest_failed_run(self, repository: str) -> Run | None: ...
    def get_run(self, repository: str, run_id: int) -> Run: ...
    def failed_jobs(self, repository: str, run_id: int) -> list[Job]: ...
    def job_log(self, repository: str, job_id: int) -> str: ...


def load_dotenv_if_present(env_path: Path | None = None) -> None:
    """Populate unset environment variables from a local ``.env`` file if present."""
    candidates = [env_path] if env_path else [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for path in candidates:
        if not path or not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
        break


def parse_github_target(value: str) -> tuple[str, int | None]:
    """Accept ``owner/name``, a github.com repo URL, or an Actions run URL.

    Returns:
        ``(repository, run_id)`` where ``run_id`` is extracted from ``/actions/runs/<id>``
        if present, otherwise ``None``.

    Raises:
        ValueError: if the text is not a valid GitHub repository reference.
    """
    text = value.strip()
    run_id: int | None = None

    if text.startswith(("http://", "https://", "github.com/", "www.github.com/")):
        normalized = text if "://" in text else f"https://{text}"
        parts = urlsplit(normalized)
        if parts.scheme not in ("http", "https") or parts.netloc.lower() not in ("github.com", "www.github.com"):
            raise ValueError("repository must look like 'owner/name' or https://github.com/owner/name.")
        segments = [seg for seg in parts.path.split("/") if seg]
        if len(segments) < 2:
            raise ValueError("repository must look like 'owner/name' or https://github.com/owner/name.")
        owner, repo = segments[0], segments[1].removesuffix(".git")
        rest = "/" + "/".join(segments[2:]) if len(segments) > 2 else ""
        match = _RUN_PATH.match(rest)
        if match:
            run_id = int(match.group(1))
        text = f"{owner}/{repo}"
    else:
        text = text.rstrip("/").removesuffix(".git")

    if not _REPOSITORY.fullmatch(text) or text.split("/")[1] in (".", ".."):
        raise ValueError("repository must look like 'owner/name' or https://github.com/owner/name.")
    return text, run_id


def parse_repository(value: str) -> str:
    """Accept ``owner/name`` or a github.com URL and return ``owner/name``.

    Raises:
        ValueError: if the text is not a repository reference.
    """
    repo, _ = parse_github_target(value)
    return repo


class _DropTokenOnRedirect(urllib.request.HTTPRedirectHandler):
    """Log downloads redirect to file storage, which must not get the token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urlsplit(newurl).netloc != urlsplit(req.full_url).netloc:
            new.remove_header("Authorization")
        return new


class GitHubClient:
    """Minimal client. The token is read from ``GITHUB_TOKEN`` when needed."""

    def __init__(self, token: str | None = None, api_url: str = API_URL) -> None:
        self._token = token
        self.api_url = api_url
        self._opener = urllib.request.build_opener(_DropTokenOnRedirect)

    def _get(self, path: str) -> bytes:
        token = (self._token or os.getenv(TOKEN_ENV_VAR, "")).strip()
        if not token:
            raise GitHubError(
                f"Set the {TOKEN_ENV_VAR} environment variable for the server to a token "
                "with read access to Actions."
            )
        request = urllib.request.Request(
            self.api_url + path,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "cicd-failure-resolution-agent",
            },
        )
        try:
            with self._opener.open(request, timeout=30) as response:
                # Keep the end of very large logs, where failures appear.
                data = b""
                while chunk := response.read(65536):
                    data = (data + chunk)[-MAX_DOWNLOAD_BYTES:]
                return data
        except urllib.error.HTTPError as exc:
            hints = {
                401: "The token is invalid or expired.",
                403: "Access denied or rate limit reached. Check the token permissions.",
                404: "Not found. Check the name, and that the token can access this repository.",
                410: "These logs have expired or were deleted.",
            }
            detail = ""
            try:
                raw_body = exc.read(1024).decode("utf-8", errors="replace").strip()
                if raw_body:
                    parsed = json.loads(raw_body)
                    if isinstance(parsed, dict) and parsed.get("message"):
                        detail = f" ({parsed['message']})"
            except (OSError, json.JSONDecodeError, ValueError):
                pass
            raise GitHubError(f"GitHub returned {exc.code}{detail}. {hints.get(exc.code, '')}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GitHubError(f"Could not reach GitHub: {exc}") from exc

    def _json(self, path: str) -> dict:
        try:
            return json.loads(self._get(path))
        except json.JSONDecodeError as exc:
            raise GitHubError("GitHub sent an unreadable response.") from exc

    @staticmethod
    def _run(data: dict) -> Run:
        return Run(id=data["id"], name=data.get("name") or "workflow", url=data["html_url"])

    def latest_failed_run(self, repository: str) -> Run | None:
        data = self._json(f"/repos/{repository}/actions/runs?status=failure&per_page=1")
        runs = data.get("workflow_runs", [])
        return self._run(runs[0]) if runs else None

    def get_run(self, repository: str, run_id: int) -> Run:
        return self._run(self._json(f"/repos/{repository}/actions/runs/{run_id}"))

    def failed_jobs(self, repository: str, run_id: int) -> list[Job]:
        data = self._json(f"/repos/{repository}/actions/runs/{run_id}/jobs?per_page=100")
        return [Job(id=j["id"], name=j["name"]) for j in data.get("jobs", [])
                if j.get("conclusion") in FAILED]

    def job_log(self, repository: str, job_id: int) -> str:
        data = self._get(f"/repos/{repository}/actions/jobs/{job_id}/logs")
        return data.decode("utf-8", errors="replace").lstrip("\ufeff")
