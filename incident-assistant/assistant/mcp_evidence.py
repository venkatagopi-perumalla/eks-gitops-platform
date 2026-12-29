"""Collect the evidence bundle through the MCP server, using LangGraph's MCP adapter."""
import json
import os
import sys

from langchain_mcp_adapters.client import MultiServerMCPClient
from mcp.client.stdio import get_default_environment


def _server_config() -> dict:
    """How to start the MCP server. The server gets a minimal environment (MCP's safe default),
    plus only the ASSISTANT_* settings. AWS keys, your admin KUBECONFIG and other secrets are not passed on."""
    env = get_default_environment()
    env.update({k: v for k, v in os.environ.items() if k.startswith("ASSISTANT_")})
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

    async def data(name: str):
        """Call one tool and read its JSON. If the tool failed, say which one and why, instead of a bare JSON error."""
        text = _text(await call(name))
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise RuntimeError(f"The MCP tool {name} did not return evidence: {text[:300] or '(empty reply)'}") from None

    diff = _text(await call("get_recent_changes"))
    return {
        "case": case,
        "alert": await data("get_alert"),
        "metrics": await data("get_metrics"),
        "events": await data("get_events"),
        "logs": await data("get_logs"),
        "change_diff": diff or None,
        "pods": await data("get_pod_status"),
        "previous_logs": await data("get_previous_logs"),
    }
