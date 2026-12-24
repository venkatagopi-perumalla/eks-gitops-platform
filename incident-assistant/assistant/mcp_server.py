"""MCP server: exposes the incident evidence as READ-ONLY tools.

Today it reads the fixture folders. On Day 11 the same tools read a live kind cluster.
Run it on its own to test:  python -m assistant.mcp_server
"""
import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

FIXTURES = (Path(__file__).resolve().parent.parent / "fixtures").resolve()
mcp = FastMCP("incident-evidence")


def _case_dir(case: str) -> Path:
    """Only folders directly inside fixtures/ are allowed: no '..', no other paths."""
    folder = (FIXTURES / case).resolve()
    if folder.parent != FIXTURES or not folder.is_dir():
        raise ValueError(f"Unknown case: {case}")
    return folder


@mcp.tool()
def list_cases() -> str:
    """List the incident cases that have evidence (JSON list)."""
    return json.dumps(sorted(p.name for p in FIXTURES.iterdir() if p.is_dir()))


@mcp.tool()
def get_alert(case: str) -> str:
    """The alert that fired (JSON)."""
    return (_case_dir(case) / "alert.json").read_text(encoding="utf-8")


@mcp.tool()
def get_metrics(case: str) -> str:
    """Error ratio, latency and restarts around the incident (JSON)."""
    return (_case_dir(case) / "metrics.json").read_text(encoding="utf-8")


@mcp.tool()
def get_events(case: str) -> str:
    """Kubernetes and Argo CD events around the incident (JSON list)."""
    return (_case_dir(case) / "events.json").read_text(encoding="utf-8")


@mcp.tool()
def get_logs(case: str) -> str:
    """Application log lines around the incident (JSON list)."""
    text = (_case_dir(case) / "logs.txt").read_text(encoding="utf-8")
    return json.dumps([line for line in text.splitlines() if line and not line.startswith("#")])


@mcp.tool()
def get_pod_status(case: str) -> str:
    """Pod phase, readiness, restarts, waiting reason and last exit reason (JSON list)."""
    path = _case_dir(case) / "pods.json"
    return path.read_text(encoding="utf-8") if path.exists() else "[]"


@mcp.tool()
def get_previous_logs(case: str) -> str:
    """Log lines from containers before they restarted (JSON list)."""
    path = _case_dir(case) / "previous_logs.txt"
    return json.dumps(path.read_text(encoding="utf-8").splitlines() if path.exists() else [])


@mcp.tool()
def get_recent_changes(case: str) -> str:
    """The Git diff of the most recent change, or an empty string if none is available."""
    diff = _case_dir(case) / "change.diff"
    return diff.read_text(encoding="utf-8") if diff.exists() else ""


if __name__ == "__main__":
    mcp.run(transport="stdio")