"""Collect the evidence bundle through the MCP server, using LangGraph's MCP adapter."""
import json
import os
import sys

from langchain_mcp_adapters.client import MultiServerMCPClient
from mcp.client.stdio import get_default_environment


def _server_config() -> dict:
    """How to start the MCP server. The server gets a minimal environment (MCP's safe default),
    plus only the ASSISTANT_* settings and KUBECONFIG. AWS keys and other secrets are not passed on."""
    env = get_default_environment()
    env.update({k: v for k, v in os.environ.items() if k.startswith("ASSISTANT_") or k == "KUBECONFIG"})
    return {"evidence": {"command": sys.executable, "args": ["-m", "assistant.mcp_server"], "transport": "stdio", "env": env}}


def _text(result) -> str:
    """MCP tools return a list of content blocks; join their text."""
    if isinstance(result, str):
        return result
    return "".join(block.get("text", "") for block in result if isinstance(block, dict))


async def load_bundle_via_mcp(case: str) -> dict:
    client = MultiServerMCPClient(_server_config())
    tools = {t.name: t for t in await client.get_tools()}
    call = lambda name: tools[name].ainvoke({"case": case})
    diff = _text(await call("get_recent_changes"))
    return {
        "case": case,
        "alert": json.loads(_text(await call("get_alert"))),
        "metrics": json.loads(_text(await call("get_metrics"))),
        "events": json.loads(_text(await call("get_events"))),
        "logs": json.loads(_text(await call("get_logs"))),
        "change_diff": diff or None,
        "pods": json.loads(_text(await call("get_pod_status"))),
        "previous_logs": json.loads(_text(await call("get_previous_logs"))),
    }