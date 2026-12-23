# Academic assignment documentation

> **Check this structure against your brief.** The project request mentioned
> "five assignment tasks" but did not list them. The five headings below are an
> assumption based on a typical MCP assignment and the reference project.

## Task 1: Understand MCP fundamentals

The Model Context Protocol is an open standard for connecting AI applications to
external capabilities. Without it, each application needs its own integration
for each system. With it, a system is wrapped once as a server that any
compatible client can discover and use.

- **Host:** the AI application. **Client:** its connector to one server.
  **Server:** the program offering capabilities.
- **Tools** perform actions the model can request. **Resources** are data the
  application can read. **Prompts** are templates the user selects.
- **Transports:** STDIO for local processes, Streamable HTTP for remote ones.

## Task 2: Define the problem and design the solution

**Problem.** Developers lose time reading long pipeline logs to learn why a
build, test or deployment failed, and the same failures recur.

**Objectives.** Detect errors, classify them, show evidence, suggest next steps,
and keep a searchable history, with no paid API.

**Design.** A layered Python MCP server with a rule engine and SQLite. See
[architecture.md](architecture.md).

**Why rules?** They are free, repeatable, testable and explainable: every result
names the rule and line that produced it. The cost is that unfamiliar errors are
reported as Unknown Failure.

## Task 3: Implement the MCP server

| Feature | Name | Code |
|---|---|---|
| Tool 1 | `analyze_pipeline_logs` | `tools.py`, `analyzer.py` |
| Tool 2 | `suggest_pipeline_fix` | `tools.py` |
| Tool 3 | `classify_pipeline_failure` | `tools.py` |
| Tool 4 | `get_failure_history` | `tools.py`, `database.py` |
| Extra tool | `analyze_github_run` | `github.py` |
| Resource | `cicd://failure-reports` | `server.py` |
| Prompt | `troubleshoot_pipeline_failure` | `prompts.py` |

The current SDK (2.x) renamed `FastMCP` to `MCPServer`. The decorator style is
the same, so this project meets the FastMCP requirement through its successor.

**Safety.** Log text is only matched against regular expressions and never
executed. SQL values are bound parameters. Common credential formats are masked
before storage. The prompt tells the AI client to treat log text as data.

## Task 4: Test and verify

- 89 pytest cases passed on Python 3.11, 3.12 and 3.13 (Linux), using temporary
  databases, including real STDIO subprocess sessions in both protocol styles.
- MCP Inspector 2.20.0: discovery, all four tools, the resource and the prompt
  succeeded. Evidence is in [`screenshots/`](../screenshots/README.md).
- The screenshots predate the fifth tool, `analyze_github_run`, which was
  tested with a simulated GitHub server.
- Not tested: a real GitHub repository, Windows, and connection to a commercial AI host.

## Task 5: Document and evaluate

Usage is in the [README](../README.md), and protocol messages are in
[mcp_communication.md](mcp_communication.md).

**Evaluation.** The system meets the functional goals for the listed error
types. Its accuracy on real-world logs has not been measured: the sample logs
were written for this project, so passing on them shows the rules work as
designed, not how often they are right in practice.
