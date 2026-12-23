# CICD Failure Resolution Agent

An MCP server that reads CI/CD pipeline logs, finds errors, classifies the
failure, shows the matching lines and recommends troubleshooting steps.

The analysis is **rule-based** (regular expressions). It does not use an LLM and
needs no API key for pasted logs. Fetching logs from GitHub needs your own token. An AI client connected over MCP can explain the results.

## Problem statement

Developers waste time reading long pipeline logs to find why a build, test or
deployment failed.

## Objectives

- Find errors and warnings quickly, with line-numbered evidence.
- Classify failures consistently.
- Recommend practical next steps.
- Keep a searchable history of failures.

## Proposed solution

Expose log analysis through the Model Context Protocol, so any compatible client
can discover and use it. Store each detected failure in SQLite.

## Features

- Five tools, one resource, one prompt.
- Fetches and analyzes failed GitHub Actions runs from your repositories.
- Categories: Build, Dependency, Test, Configuration, Deployment,
  Infrastructure and Unknown Failure.
- Recognizes `ModuleNotFoundError`, `ImportError`, `SyntaxError`,
  `AssertionError`, pytest failures, npm and pip install failures, Docker build
  errors, permission denied, connection refused, deployment timeouts, crash
  loops, missing settings and exhausted runner resources.
- Masks common credential formats before returning or storing text.

## Technology stack

Python 3.11+, MCP Python SDK 2.x (`MCPServer`, formerly `FastMCP`), Pydantic,
SQLite, pytest, uv, MCP Inspector, Mermaid.

## Architecture

```mermaid
flowchart TD
    H["AI Host"] --> C["MCP Client"]
    C <-->|"MCP Protocol (JSON-RPC)"| S["Python MCP Server"]
    S --> T1["analyze_pipeline_logs"]
    S --> T2["suggest_pipeline_fix"]
    S --> T3["classify_pipeline_failure"]
    S --> T4["get_failure_history"]
    T1 --> D[("SQLite Database")]
    T4 --> D
```

The host runs a client, the client discovers the server's tools and calls them,
and the server processes each request and returns a structured response. Details
are in [docs/architecture.md](docs/architecture.md).

## Project structure

```text
cicd-failure-resolution-mcp/
├── src/cicd_mcp/    __init__, server, tools, analyzer, github, database, models, prompts
├── tests/           conftest, test_analyzer, test_database, test_tools, test_server, test_github
├── sample_logs/     build, dependency, test, deployment
├── data/            SQLite database is created here
├── docs/            architecture, mcp_communication, academic_assignment
├── screenshots/     MCP Inspector captures
├── pyproject.toml, uv.lock, requirements.txt, .python-version
└── README.md, LICENSE, .gitignore
```

## Installation (Windows PowerShell)

These commands have not been run on Windows; the project was tested on Linux.

### 1. Check what you have

```powershell
py -0p
uv --version
node --version
git --version
```

Any Python from 3.11 works (tested: 3.11, 3.12, 3.13). MCP Inspector 2.20.0
needs Node.js `^22.23.4`, `^24.22.1` or `>=26.12.1`.

### 2. Install uv if missing

```powershell
winget install --id=astral-sh.uv -e
```

Open a new PowerShell window afterwards.

### 3. Create the environment and install dependencies

```powershell
Expand-Archive .\CICD_Failure_Resolution_Agent_MCP.zip -DestinationPath .
cd .\cicd-failure-resolution-mcp
uv sync
```

`.python-version` selects 3.12, and uv downloads it if needed. To use another
installed version, run `uv sync --python 3.13` and add `--python 3.13` to later
`uv run` commands.

### Alternative: venv and pip

```powershell
py -3 -m venv .venv
Set-ExecutionPolicy -Scope Process RemoteSigned
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e . --no-deps
pytest
```

## Running the MCP server

```powershell
uv run python -m cicd_mcp.server
```

*(On Windows with Application Control / Smart App Control enabled, running via
`python -m cicd_mcp.server` avoids unsigned `.venv\Scripts\*.exe` script
wrappers that may be blocked with `os error 4551`.)*

The server waits for JSON-RPC on stdin, so it appears idle. That is normal.
Stop it with `Ctrl+C`. Logs go to stderr.

Reports are stored in `data\failure_reports.db`. To choose another file:

```powershell
$env:CICD_MCP_DB_PATH = "$HOME\cicd-demo.db"
```

To add it to a desktop AI host that uses an `mcpServers` config (not tested):

```json
{
  "mcpServers": {
    "cicd": {
      "command": "uv",
      "args": ["--directory", "C:\\path\\to\\cicd-failure-resolution-mcp", "run", "python", "-m", "cicd_mcp.server"]
    }
  }
}
```

## Tools

| Tool | Inputs | Returns | Saves |
|---|---|---|---|
| `analyze_pipeline_logs` | `pipeline_name`, `log_content`, `job_name?` | category, confidence, evidence, warnings, root cause, fix steps | yes, if errors are found |
| `suggest_pipeline_fix` | `failure_category`, `error_message` | root causes, steps, explanation, note on mismatch | no |
| `classify_pipeline_failure` | `log_content` | category, confidence, matched rules, evidence | no |
| `get_failure_history` | `pipeline_name?`, `failure_category?`, `limit=10` | count and reports, newest first | no |

Categories may be written as `Test Failure`, `test` or `test_failure`.
`pipeline_name` in history is a case-insensitive partial match. `limit` is 1 to
100. Logs are limited to 1,000,000 characters.

`analyze_github_run` (`repository`, `run_id?`) fetches up to five failed jobs of
a GitHub Actions run, analyzes them and saves reports.

## Analyzing your own GitHub repository

1. On GitHub create a fine-grained personal access token (Settings, Developer
   settings). Select only your repositories and set **Actions: Read-only**.
2. Provide the token either in PowerShell or in a local `.env` file (copied
   from `.env.example`, which is gitignored):

```powershell
$env:GITHUB_TOKEN = Read-Host "Paste token"
```

### Option A: Run directly from the terminal (no sample data)

Pass your repository name, GitHub URL, or a specific GitHub Actions run URL:

```powershell
uv run python -m cicd_mcp.cli https://github.com/OWNER/REPO
# or a specific failed run URL:
uv run python -m cicd_mcp.cli https://github.com/OWNER/REPO/actions/runs/123456789
# or run interactively (prompts for URL and hidden token if not set):
uv run python -m cicd_mcp.cli
# view saved real-repo reports from data\failure_reports.db:
uv run python -m cicd_mcp.cli --history
```

*(This avoids Windows Application Control `os error 4551` on generated `.exe`
shims; you can also invoke `.\.venv\Scripts\python.exe -m cicd_mcp.cli ...`
directly.)*

### Option B: Run via MCP Inspector or an MCP client

```powershell
$inspector = "@modelcontextprotocol/inspector@2.20.0"
npx -y $inspector --cli -e "GITHUB_TOKEN=$env:GITHUB_TOKEN" uv run python -m cicd_mcp.server --method tools/call --tool-name analyze_github_run --tool-arg repository=https://github.com/OWNER/REPO
```

Add `run_id=123456789` after `repository=...` to pick a run (or pass the full
`https://github.com/OWNER/REPO/actions/runs/123456789` URL). For the web UI,
drop `--cli` and everything from `--method` onwards.

Never commit the token or paste it into a chat. Logs are processed on your
computer; reports are stored locally in `data\failure_reports.db`. Analyzing a
run again adds new reports.

## Resource

`cicd://failure-reports` returns the 100 newest reports as JSON.

## Prompt

`troubleshoot_pipeline_failure` (optional `pipeline_name`) embeds up to five
recent reports and asks the AI client to explain causes, steps and uncertainty.

## MCP Inspector

From the project folder:

```powershell
npx -y "@modelcontextprotocol/inspector@2.20.0" uv run cicd-mcp
```

Open the URL it prints (it contains a session token), then:

1. Switch the server on; the status should read **Connected**.
2. **Tools:** confirm five tools. Run `analyze_pipeline_logs` with
   `pipeline_name` = `web-api` and the text of
   `sample_logs\dependency_failure.log` (use the enlarge icon on `log_content`
   to paste several lines). Expect `Dependency Failure`.
3. Run `suggest_pipeline_fix` (`Test Failure`, `AssertionError`),
   `classify_pipeline_failure` (`connection refused`) and `get_failure_history`.
4. **Resources:** open `failure_reports`.
5. **Prompts:** get `troubleshoot_pipeline_failure`.

To copy a log to the clipboard:
`Get-Content .\sample_logs\dependency_failure.log -Raw | Set-Clipboard`

Command-line mode, for single-line inputs (PowerShell mangles multi-line
arguments to `npx`):

```powershell
$inspector = "@modelcontextprotocol/inspector@2.20.0"
npx -y $inspector --cli uv run cicd-mcp --method tools/list
npx -y $inspector --cli uv run cicd-mcp --method tools/call --tool-name classify_pipeline_failure --tool-arg "log_content=connection refused"
npx -y $inspector --cli uv run cicd-mcp --method resources/read --uri cicd://failure-reports
npx -y $inspector --cli uv run cicd-mcp --method prompts/get --prompt-name troubleshoot_pipeline_failure
```

## Testing

```powershell
uv run pytest -v
```

Result on Linux: **89 passed** on Python 3.11, 3.12 and 3.13.

## Example

Input: `analyze_pipeline_logs` with `sample_logs/dependency_failure.log`.
Output (shortened):

```json
{
  "failure_category": "Dependency Failure",
  "confidence": "high",
  "error_summary": "2026-12-21T11:02:13Z [test] ModuleNotFoundError: No module named 'requests'",
  "root_cause": "A Python module needed by the job is not installed in the environment running it.",
  "matched_rules": ["python-module-not-found", "python-import-error"],
  "report_id": 1,
  "analysis_method": "rule-based"
}
```

| Sample log | Category | Main rule |
|---|---|---|
| build_failure.log | Build Failure | python-syntax-error |
| dependency_failure.log | Dependency Failure | python-module-not-found |
| test_failure.log | Test Failure | assertion-failure |
| deployment_failure.log | Deployment Failure | deployment-timeout |

## MCP communication lifecycle

Connect, discover (`tools/list`), call (`tools/call`), respond, close. The
2026-07-28 specification removed the `initialize` handshake; older clients still
use it and this server supports both. See
[docs/mcp_communication.md](docs/mcp_communication.md).

## Traditional API vs MCP

| Aspect | Traditional API (such as REST) | MCP |
|---|---|---|
| Designed for | Programs written against its documentation | AI applications discovering capabilities |
| Discovery | Optional, for example via OpenAPI | Built in: `tools/list`, `resources/list`, `prompts/list` |
| Format | Varies per API | JSON-RPC 2.0 with a shared schema |
| Integration | Usually custom code per API | One client works with any compatible server |
| Local use | Needs a listening port | STDIO child process |

MCP does not replace APIs; a server often wraps one.

## Publishing to GitHub

Create an empty repository on GitHub, then:

```powershell
git init
git add .
git commit -m "CICD Failure Resolution Agent"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
git push -u origin main
```

## Limitations

- Only known patterns are recognized; others become Unknown Failure.
- One primary cause per log; real failures can have several.
- Text such as a test named `test_permission_denied` can cause a false match.
- Log lines that echo script text can cause false matches.
- Accuracy has not been measured on real pipeline logs.
- Secret masking is best effort. Do not rely on it for sensitive logs.
- Local single-user STDIO only, with no authentication.
- History has no automatic cleanup.

## Future enhancements

- AI-backed `LogAnalyzer` for unknown failures.
- Fetch logs from GitLab CI or Jenkins (GitHub Actions is supported).
- User-defined rules in a configuration file.
- Group recurring failures and record which fix worked.
- Streamable HTTP transport with authentication.

## License

MIT. Replace the copyright holder in `LICENSE` with your name if required.
