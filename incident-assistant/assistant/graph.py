"""The investigation as a LangGraph workflow: each step is a node, run in order."""
import json
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from assistant.checks import check_finding
from assistant.evidence import load_bundle
from assistant.redact import redact
from assistant.report import to_markdown
from assistant.signals import summarise


class State(TypedDict, total=False):
    case_dir: str
    bundle: dict
    summary: dict
    redactions: int
    finding: dict
    report: str


def build_graph(model, source: str = "files"):
    """source = "files" reads the folder directly; "mcp" asks the MCP evidence server."""

    async def load_evidence(state: State) -> State:
        if source == "mcp":
            from assistant.mcp_evidence import load_bundle_via_mcp

            return {"bundle": await load_bundle_via_mcp(Path(state["case_dir"]).name)}
        return {"bundle": load_bundle(state["case_dir"])}

    def find_signals(state: State) -> State:
        return {"summary": summarise(state["bundle"])}

    def reason(state: State) -> State:
        # Redaction runs FIRST: the model only ever sees the cleaned summary.
        clean, removed = redact(state["summary"])
        return {"finding": model.analyse(clean), "redactions": removed}

    def check_claims(state: State) -> State:
        evidence_text = json.dumps(state["bundle"]) + json.dumps(state["summary"])
        return {"finding": check_finding(state["finding"], evidence_text, state["summary"])}

    def write_report(state: State) -> State:
        return {"report": to_markdown(state["summary"], state["finding"], model.name, state.get("redactions", 0))}

    g = StateGraph(State)
    for name, fn in [("load_evidence", load_evidence), ("find_signals", find_signals), ("reason", reason),
                     ("check_claims", check_claims), ("write_report", write_report)]:
        g.add_node(name, fn)
    g.add_edge(START, "load_evidence")
    g.add_edge("load_evidence", "find_signals")
    g.add_edge("find_signals", "reason")
    g.add_edge("reason", "check_claims")
    g.add_edge("check_claims", "write_report")
    g.add_edge("write_report", END)
    return g.compile()