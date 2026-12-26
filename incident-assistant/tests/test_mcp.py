"""The MCP evidence server must give exactly the same evidence as reading the files."""
import asyncio

from assistant.evidence import load_bundle
from assistant.mcp_evidence import load_bundle_via_mcp
from tests.test_rca001 import NO_DIFF, WITH_DIFF, run


def test_mcp_returns_the_same_evidence():
    for case in (WITH_DIFF, NO_DIFF):
        name = case.split("/")[-1]
        assert asyncio.run(load_bundle_via_mcp(name)) == load_bundle(case)


def test_reports_are_the_same_through_mcp():
    for case in (WITH_DIFF, NO_DIFF):
        assert run(case, source="mcp")["report"] == run(case)["report"]


def test_settings_reach_the_server_but_secrets_do_not(monkeypatch):
    from assistant.mcp_evidence import _server_config

    monkeypatch.setenv("ASSISTANT_LIVE", "1")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "do-not-pass")
    monkeypatch.setenv("KUBECONFIG", "C:/admin/config")
    env = _server_config()["evidence"]["env"]
    assert env["ASSISTANT_LIVE"] == "1"
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "KUBECONFIG" not in env  # the admin login never reaches the server