"""Score reports against evaluation/scenarios.json and print a Markdown results table.

  python -m evaluation.score --report reports/rca-001-no-diff.md --scenario rca-001-no-diff
  python -m evaluation.score --runs evaluation/runs.csv   (written by evaluation/runs.py)

A report passes only if ALL of these hold:
- the diagnosis type is the expected one,
- the claims cite the kinds of evidence this scenario needs (from the .json saved next to the report),
- the assistant's own checks found no problems,
- the keyword rules pass (a quick extra check, not the main one).
"""
import argparse
import csv
import json
import sys
from pathlib import Path

SCENARIOS = json.loads((Path(__file__).parent / "scenarios.json").read_text(encoding="utf-8"))


def score(report_path: str, scenario: str) -> dict:
    rules = SCENARIOS[scenario]
    text = Path(report_path).read_text(encoding="utf-8").lower()
    data = json.loads(Path(report_path).with_suffix(".json").read_text(encoding="utf-8"))
    finding = data["finding"]
    cited_kinds = {item["kind"] for item in data["cited_evidence"]}
    problems = []
    if finding.get("diagnosis") != rules["diagnosis"]:
        problems.append(f"diagnosis was {finding.get('diagnosis')}, expected {rules['diagnosis']}")
    problems += [f"no cited {' or '.join(group)} evidence" for group in rules["must_cite"] if not cited_kinds & set(group)]
    problems += [f"check failed: {p}" for p in finding.get("check_problems", [])]
    problems += [f"missing words: {' or '.join(g)}" for g in rules["must"] if not any(w.lower() in text for w in g)]
    problems += [f"said: {w}" for w in rules["must_not"] if w.lower() in text]
    return {"passed": not problems, "problems": problems}


def table(index_csv: str) -> str:
    """Two tables: every run, then assisted versus manual per scenario. All times start when the incident was ready."""
    from evaluation.runs import durations

    runs = []
    with open(index_csv, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["status"] != "done":
                continue  # aborted or unfinished runs are not scored
            run = json.loads((Path(row["run_dir"]) / "run.json").read_text(encoding="utf-8"))
            run.update(durations(run))
            if run["mode"] == "assisted":
                result = score(run["report"], run["scenario"])
                run["passed"], run["problems"] = result["passed"], "; ".join(result["problems"]) or "-"
            else:
                run["passed"], run["problems"] = run["correct"], f"you said {run['manual_diagnosis']}"
            runs.append(run)
    show = lambda v: "-" if v is None or v == "" else v
    lines = ["| Run | Scenario | Mode | Model | Correct | Report generation (min) | Review (min) "
             "| Time to decision (min) | Your verdict | Notes |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        lines.append(f"| `{r['run_id']}` | {r['scenario']}. {SCENARIOS[r['scenario']]['title']} | {r['mode']} | {show(r['model'])} "
                     f"| {'yes' if r['passed'] else 'no'} | {show(r['report_generation'])} | {show(r['review'])} "
                     f"| {show(r['time_to_decision'])} | {show(r.get('verdict'))} | {r['problems']} |")
    lines += ["", "| Scenario | Assisted runs | Assisted, average time to decision (min) | Manual runs "
              "| Manual, average time to decision (min) |", "|---|---|---|---|---|"]
    for scenario in sorted({r["scenario"] for r in runs}):
        cells = []
        for mode in ("assisted", "manual"):
            times = [r["time_to_decision"] for r in runs if r["scenario"] == scenario and r["mode"] == mode]
            cells += [str(len(times)), f"{sum(times) / len(times):.1f}" if times else "-"]
        lines.append(f"| {scenario}. {SCENARIOS[scenario]['title']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(description="Score incident reports.")
    p.add_argument("--report")
    p.add_argument("--scenario")
    p.add_argument("--runs", help="evaluation/runs.csv, written by evaluation/runs.py")
    p.add_argument("--strict", action="store_true", help="Exit with code 1 if the report does not pass (for CI).")
    a = p.parse_args()
    if a.runs:
        print(table(a.runs))
        return
    result = score(a.report, a.scenario)
    print(json.dumps(result, indent=2))
    if a.strict and not result["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()