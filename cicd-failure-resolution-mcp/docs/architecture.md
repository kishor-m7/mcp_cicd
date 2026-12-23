# Architecture

```mermaid
flowchart TD
    H["AI Host<br/>(AI application or MCP Inspector)"] --> C["MCP Client"]
    C <-->|"MCP Protocol (JSON-RPC 2.0) over STDIO"| S["Python MCP Server<br/>server.py"]
    S --> T1["analyze_pipeline_logs"]
    S --> T2["suggest_pipeline_fix"]
    S --> T3["classify_pipeline_failure"]
    S --> T4["get_failure_history"]
    S --> R["Resource<br/>cicd://failure-reports"]
    S --> P["Prompt<br/>troubleshoot_pipeline_failure"]
    S --> T5["analyze_github_run"]
    T5 -->|HTTPS, read only| G["GitHub Actions API"]
    T5 --> A
    T5 -->|insert| D
    T1 --> A["Rule-based analyzer<br/>analyzer.py"]
    T2 --> A
    T3 --> A
    T1 -->|insert| D[("SQLite<br/>failure_reports")]
    T4 -->|query| D
    R -->|query| D
    P -->|query| D
```

## Roles

| Part | Role |
|---|---|
| Host | The application the user works in. It owns the model and decides what may run. |
| Client | The connector inside the host. One client talks to one server. |
| Server | This project. It exposes tools, a resource and a prompt. |

## Layers

| Module | Responsibility |
|---|---|
| `server.py` | MCP registration, error mapping, STDIO entry point |
| `tools.py` | Input validation and orchestration; no MCP imports |
| `analyzer.py` | Rules, evidence, secret redaction, `LogAnalyzer` interface |
| `github.py` | Read-only GitHub Actions client |
| `database.py` | Parameterized SQL only |
| `models.py` | Pydantic types, which also produce the tool output schemas |
| `prompts.py` | Prompt text |

## How a request is processed

1. **Tool discovery.** The client sends `tools/list`; the server returns names,
   descriptions and JSON schemas generated from the Python type hints.
2. **Tool execution.** The client sends `tools/call` with a name and arguments.
3. **Processing.** The SDK validates argument types, `tools.py` validates
   values, the analyzer matches rules, and the database is read or written.
4. **Response delivery.** The result returns as text and as `structuredContent`.
   An expected error returns with `isError: true` and a readable message.

## Data model

`failure_reports(id, pipeline_name, job_name, failure_category, error_summary,
root_cause, recommended_fix, created_at)`. `recommended_fix` holds one step per
line; `created_at` is ISO 8601 in UTC.

## Classification

Each rule has a category and a priority. The highest-priority match wins and
ties go to the earlier line. Other categories are listed in `other_categories`.
Warning lines are counted but never decide the category. Confidence is a label
taken from the winning rule's priority, not a probability.

## Adding AI later

`PipelineTools` accepts any object implementing `LogAnalyzer.analyze`. A
model-backed analyzer can be passed in without changing the MCP layer. Note that
`suggest_pipeline_fix` also reads the rule table for its advice.
