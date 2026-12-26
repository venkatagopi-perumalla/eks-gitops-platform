"""Command line: python -m assistant.cli --case fixtures/rca-001-with-diff"""
import argparse
import asyncio
import json
from pathlib import Path

from assistant.graph import build_graph
from assistant.models import RulesModel


def pick_model(name: str):
    if name == "bedrock":
        from assistant.models import bedrock_model

        return bedrock_model()
    return RulesModel()


def investigate(case: str, out_dir: str, model: str = "rules", source: str = "files") -> Path:
    """Run the workflow on one case and save the report (.md) and the finding as data (.json)."""
    graph = build_graph(pick_model(model), source=source)
    result = asyncio.run(graph.ainvoke({"case_dir": case}))
    out = Path(out_dir) / f"{Path(case).name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(result["report"], encoding="utf-8")
    # The finding as data, with the cited evidence and ALL the evidence it saw, so every run can be
    # re-checked later and the scoring script can check the diagnosis and the cited evidence.
    cited = {ref for claim in result["finding"].get("claims", []) for ref in claim.get("evidence", [])}
    data = {"finding": result["finding"],
            "cited_evidence": [i for i in result["summary"]["evidence_items"] if i["id"] in cited],
            "all_evidence": result["summary"]["evidence_items"]}
    out.with_suffix(".json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Report written: {out}  (confidence: {result['finding']['confidence']})")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate an incident and write a Markdown report.")
    parser.add_argument("--case", required=True, help="Folder with the evidence files")
    parser.add_argument("--out", default="reports", help="Folder for the report")
    parser.add_argument("--model", default="rules", choices=["rules", "bedrock"], help="Which brain to use")
    parser.add_argument("--source", default="files", choices=["files", "mcp"], help="Read evidence directly or through MCP")
    args = parser.parse_args()
    investigate(args.case, args.out, args.model, args.source)


if __name__ == "__main__":
    main()