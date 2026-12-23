"""Protocol-level tests: in-memory client, plus a real STDIO subprocess."""

import json
import os
import sys

import pytest
from conftest import read_sample
from mcp import Client, StdioServerParameters

from cicd_mcp.database import DB_ENV_VAR
from cicd_mcp.server import RESOURCE_URI, create_server

pytestmark = pytest.mark.anyio

TOOL_NAMES = {
    "analyze_pipeline_logs", "suggest_pipeline_fix",
    "classify_pipeline_failure", "get_failure_history", "analyze_github_run",
}


@pytest.fixture
def server(tmp_path):
    return create_server(tmp_path / "server.db")


async def test_discovery(server):
    async with Client(server) as client:
        assert {t.name for t in (await client.list_tools()).tools} == TOOL_NAMES
        assert [str(r.uri) for r in (await client.list_resources()).resources] == [RESOURCE_URI]
        prompts = (await client.list_prompts()).prompts
        assert [p.name for p in prompts] == ["troubleshoot_pipeline_failure"]


async def test_all_tools_execute(server):
    async with Client(server) as client:
        analysis = await client.call_tool("analyze_pipeline_logs", {
            "pipeline_name": "web", "log_content": read_sample("test_failure.log")})
        assert analysis.structured_content["failure_category"] == "Test Failure"
        fix = await client.call_tool("suggest_pipeline_fix", {
            "failure_category": "Test Failure", "error_message": "AssertionError"})
        assert fix.structured_content["troubleshooting_steps"]
        kind = await client.call_tool(
            "classify_pipeline_failure", {"log_content": "Connection refused"})
        assert kind.structured_content["failure_category"] == "Infrastructure Failure"
        history = await client.call_tool("get_failure_history", {"pipeline_name": "web"})
        assert history.structured_content["count"] == 1


@pytest.mark.parametrize(("tool", "arguments", "message"), [
    ("analyze_pipeline_logs", {"pipeline_name": "web", "log_content": ""}, "must not be empty"),
    ("analyze_pipeline_logs", {"pipeline_name": "web"}, "log_content"),
    ("suggest_pipeline_fix", {"failure_category": "x", "error_message": "y"}, "Unknown failure"),
    ("get_failure_history", {"limit": 500}, "between 1 and 100"),
])
async def test_invalid_input_is_a_tool_error(server, tool, arguments, message):
    async with Client(server) as client:
        result = await client.call_tool(tool, arguments)
    assert result.is_error
    assert message in result.content[0].text


async def test_resource(server):
    async with Client(server) as client:
        await client.call_tool("analyze_pipeline_logs", {
            "pipeline_name": "web", "log_content": "SyntaxError: bad"})
        contents = (await client.read_resource(RESOURCE_URI)).contents[0]
    assert contents.mime_type == "application/json"
    assert json.loads(contents.text)["reports"][0]["pipeline_name"] == "web"


async def test_prompt(server):
    async with Client(server) as client:
        empty = await client.get_prompt("troubleshoot_pipeline_failure")
        await client.call_tool("analyze_pipeline_logs", {
            "pipeline_name": "web", "log_content": "SyntaxError: bad"})
        filled = await client.get_prompt(
            "troubleshoot_pipeline_failure", {"pipeline_name": "web"})
    assert "No stored reports" in empty.messages[0].content.text
    assert "SyntaxError: bad" in filled.messages[0].content.text


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_real_stdio_session(tmp_path, mode):
    """Launch the server as a subprocess, with both protocol generations."""
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "cicd_mcp.server"],
        env={**os.environ, DB_ENV_VAR: str(tmp_path / "stdio.db")},
    )
    async with Client(parameters, mode=mode) as client:
        assert {t.name for t in (await client.list_tools()).tools} == TOOL_NAMES
        result = await client.call_tool("analyze_pipeline_logs", {
            "pipeline_name": "web", "log_content": "SyntaxError: bad"})
    assert result.structured_content["report_id"] == 1
