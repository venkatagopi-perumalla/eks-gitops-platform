"""Record one timed scenario run (Days 14 and 15). Called step by step by scenarios/run.ps1.

Both modes start the clock at the same moment: when the incident is READY to investigate
(after the fault is injected and the symptoms have had time to show). Setup time is recorded
but never counted.

  assisted: ready -> report ready -> you finish reviewing (and give a verdict)
  manual:   ready -> you record your diagnosis (BEFORE the answer key is shown)

Every run gets its own folder, reports/runs/<run-id>/, so repeat runs never overwrite each other.
"""
import argparse
import csv
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from evaluation.score import SCENARIOS

RUNS_DIR = Path("reports/runs")
INDEX = Path("evaluation/runs.csv")
DIAGNOSES = ["config_change", "bad_rollout", "crash_loop", "image_pull", "oom", "dependency_down", "unknown"]
FIELDS = ["run_id", "scenario", "mode", "model", "status", "setup_started_utc", "ready_utc",
          "report_ready_utc", "decided_utc", "verdict", "manual_diagnosis", "run_dir"]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def new_run_id(scenario: str, mode: str, now: str) -> str:
    """Time + scenario + mode + 8 random hex characters: two runs never get the same id."""
    stamp = now[:19].replace("-", "").replace(":", "")
    return f"{stamp}Z-s{scenario}-{mode}-{uuid.uuid4().hex[:8]}"


def _path(run_id: str) -> Path:
    return RUNS_DIR / run_id / "run.json"


def load(run_id: str) -> dict:
    return json.loads(_path(run_id).read_text(encoding="utf-8"))


def save(run: dict) -> None:
    _path(run["run_id"]).write_text(json.dumps(run, indent=2), encoding="utf-8")
    rows = []
    if INDEX.exists():
        with open(INDEX, encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["run_id"] != run["run_id"]]
    rows.append({k: run.get(k, "") for k in FIELDS})
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    with open(INDEX, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def start(scenario: str, mode: str, model: str, now: str | None = None) -> dict:
    """Before the fault is injected. The folder is created with exist_ok=False: never reused."""
    if scenario not in SCENARIOS:
        raise SystemExit(f"Unknown scenario: {scenario}")
    now = now or utc_now()
    run_id = new_run_id(scenario, mode, now)
    folder = RUNS_DIR / run_id
    folder.mkdir(parents=True, exist_ok=False)
    run = {"run_id": run_id, "scenario": scenario, "mode": mode, "model": model if mode == "assisted" else "",
           "status": "setting up", "setup_started_utc": now, "run_dir": str(folder)}
    save(run)
    return run


def mark_ready(run_id: str, now: str | None = None) -> dict:
    """The fault is in and the symptoms are showing: BOTH modes start the clock here."""
    run = load(run_id)
    run.update(status="investigating", ready_utc=now or utc_now())
    save(run)
    return run


def assist(run_id: str, case: str = "live", source: str = "mcp", now: str | None = None) -> dict:
    """Assisted mode: run the assistant and record when its report is ready."""
    from assistant.cli import investigate

    run = load(run_id)
    report = investigate(case, run["run_dir"], run["model"] or "rules", source)
    run.update(report=str(report), evidence_json=str(report.with_suffix(".json")),
               report_ready_utc=now or utc_now(), status="reviewing")
    save(run)
    return run


def review(run_id: str, verdict: str, notes: str = "", now: str | None = None) -> dict:
    """Assisted mode: you have finished reviewing the report. `now` is the moment you said so."""
    if verdict not in ("agree", "partly", "disagree"):
        raise ValueError("verdict must be agree, partly or disagree")
    run = load(run_id)
    run.update(decided_utc=now or utc_now(), verdict=verdict, review_notes=notes, status="done")
    save(run)
    return run


def manual(run_id: str, diagnosis: str, cause: str, now: str | None = None) -> dict:
    """Manual mode: save your diagnosis FIRST, then compare it with the answer key."""
    if diagnosis not in DIAGNOSES:
        raise ValueError(f"diagnosis must be one of {DIAGNOSES}")
    run = load(run_id)
    run.update(decided_utc=now or utc_now(), manual_diagnosis=diagnosis, manual_cause=cause)
    save(run)  # saved before the answer key is looked at
    expected = SCENARIOS[run["scenario"]]["diagnosis"]
    run.update(answer_key_diagnosis=expected, correct=diagnosis == expected, status="done")
    save(run)
    return run


def abort(run_id: str, reason: str) -> None:
    run = load(run_id)
    run.update(status="aborted", abort_reason=reason)
    save(run)


def minutes(start: str, end: str) -> float | None:
    if not start or not end:
        return None
    t = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
    return round((t(end) - t(start)).total_seconds() / 60, 1)


def durations(run: dict) -> dict:
    """Every duration starts at ready_utc. setup_started_utc is never used."""
    return {
        "report_generation": minutes(run.get("ready_utc"), run.get("report_ready_utc")),
        "review": minutes(run.get("report_ready_utc"), run.get("decided_utc")),
        "time_to_decision": minutes(run.get("ready_utc"), run.get("decided_utc")),
    }


def _ask(prompt: str, choices: list[str]) -> str:
    while True:
        answer = input(f"{prompt} ({' / '.join(choices)}): ").strip()
        if answer in choices:
            return answer


def main() -> None:
    p = argparse.ArgumentParser(description="Record one timed scenario run.")
    sub = p.add_subparsers(dest="step", required=True)
    s = sub.add_parser("start")
    s.add_argument("--scenario", required=True)
    s.add_argument("--mode", required=True, choices=["assisted", "manual"])
    s.add_argument("--model", default="rules", choices=["rules", "bedrock"])
    for name in ("ready", "assist", "review", "manual", "abort"):
        sp = sub.add_parser(name)
        sp.add_argument("--run", required=True)
        if name == "assist":
            sp.add_argument("--case", default="live")
            sp.add_argument("--source", default="mcp", choices=["files", "mcp"])
        if name == "abort":
            sp.add_argument("--reason", default="the fault could not be injected")
    a = p.parse_args()

    if a.step == "start":
        print(start(a.scenario, a.mode, a.model)["run_id"])  # the script captures this id
    elif a.step == "ready":
        mark_ready(a.run)
        print("Incident ready: the clock has started.")
    elif a.step == "assist":
        print(assist(a.run, a.case, a.source)["report"])
    elif a.step == "review":
        input("Review the report. Press Enter as soon as you have decided whether you agree: ")
        decided = utc_now()  # the moment you pressed Enter, not after you typed the verdict
        verdict = _ask("Your verdict", ["agree", "partly", "disagree"])
        notes = input("One line of notes (optional): ")
        run = review(a.run, verdict, notes, decided)
        print(f"Saved. Time to decision: {durations(run)['time_to_decision']} min")
    elif a.step == "manual":
        print("Investigate now with your usual tools. The answer key stays hidden until you have saved.")
        input("Press Enter as soon as you have a diagnosis: ")
        decided = utc_now()
        diagnosis = _ask("Diagnosis type", DIAGNOSES)
        cause = input("The cause in one line: ")
        run = manual(a.run, diagnosis, cause, decided)
        print(f"Saved. Time to decision: {durations(run)['time_to_decision']} min")
        print(f"Answer key: {run['answer_key_diagnosis']}. You were {'right' if run['correct'] else 'wrong'}.")
    elif a.step == "abort":
        abort(a.run, a.reason)


if __name__ == "__main__":
    main()