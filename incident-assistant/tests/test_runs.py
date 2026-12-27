"""Timed runs: both modes start when the incident is ready, and every run keeps its own files."""
import csv
import json
import uuid

import pytest

from evaluation import runs
from evaluation.score import table

SETUP, READY = "2026-12-14T10:00:00.000000Z", "2026-12-14T10:05:00.000000Z"  # 5 minutes of setup


@pytest.fixture(autouse=True)
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(runs, "INDEX", tmp_path / "runs.csv")
    return tmp_path


def assisted_run(report_at, decided_at, verdict="agree"):
    run = runs.start("rca-001-no-diff", "assisted", "rules", now=SETUP)
    runs.mark_ready(run["run_id"], now=READY)
    runs.assist(run["run_id"], case="fixtures/rca-001-no-diff", source="files", now=report_at)
    return runs.review(run["run_id"], verdict, now=decided_at)


def test_setup_time_is_excluded_from_both_modes():
    a = runs.durations(assisted_run("2026-12-14T10:05:30.000000Z", "2026-12-14T10:08:30.000000Z"))
    assert a == {"report_generation": 0.5, "review": 3.0, "time_to_decision": 3.5}  # not 8.5

    m = runs.start("rca-001-no-diff", "manual", "rules", now=SETUP)
    runs.mark_ready(m["run_id"], now=READY)
    m = runs.manual(m["run_id"], "bad_rollout", "the new ReplicaSet broke /orders", now="2026-12-14T10:17:00.000000Z")
    assert runs.durations(m)["time_to_decision"] == 12.0  # not 17.0
    assert m["correct"] is True and m["model"] == ""


def test_running_the_same_scenario_twice_keeps_both_runs(tmp_runs):
    first = assisted_run("2026-12-14T10:05:30.000000Z", "2026-12-14T10:08:30.000000Z", "agree")
    second = assisted_run("2026-12-14T10:06:00.000000Z", "2026-12-14T10:07:00.000000Z", "disagree")
    assert first["run_id"] != second["run_id"]  # same start second, still different ids
    for run, verdict in ((first, "agree"), (second, "disagree")):
        folder = tmp_runs / "runs" / run["run_id"]
        assert (folder / "rca-001-no-diff.md").exists() and (folder / "rca-001-no-diff.json").exists()
        assert json.loads((folder / "run.json").read_text())["verdict"] == verdict
    with open(tmp_runs / "runs.csv", newline="") as f:
        assert [r["run_id"] for r in csv.DictReader(f)] == [first["run_id"], second["run_id"]]
    out = table(str(tmp_runs / "runs.csv"))
    assert first["run_id"] in out and second["run_id"] in out
    assert "| rca-001-no-diff. RCA-001 replay without the Git diff | 2 | 2.8 | 0 | - |" in out


def test_a_run_folder_is_never_reused(monkeypatch):
    ids = {runs.new_run_id("1", "assisted", SETUP) for _ in range(1000)}
    assert len(ids) == 1000
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=7))  # force the same id twice
    runs.start("1", "assisted", "rules", now=SETUP)
    with pytest.raises(FileExistsError):
        runs.start("1", "assisted", "rules", now=SETUP)


def test_manual_diagnosis_is_saved_before_the_answer_key(monkeypatch):
    run = runs.start("2", "manual", "", now=SETUP)
    runs.mark_ready(run["run_id"], now=READY)
    saved = []
    real_save = runs.save
    monkeypatch.setattr(runs, "save", lambda r: (saved.append(dict(r)), real_save(r)))
    runs.manual(run["run_id"], "oom", "memory, I think", now="2026-12-14T10:15:00.000000Z")
    assert saved[0]["manual_diagnosis"] == "oom" and "answer_key_diagnosis" not in saved[0]
    assert saved[-1]["answer_key_diagnosis"] == "crash_loop" and saved[-1]["correct"] is False


def test_aborted_runs_are_not_scored(tmp_runs):
    run = runs.start("3", "assisted", "rules", now=SETUP)
    runs.abort(run["run_id"], "helm upgrade failed")
    assert run["run_id"] not in table(str(tmp_runs / "runs.csv"))


def test_each_run_keeps_all_the_evidence_it_saw():
    run = assisted_run("2026-12-14T10:05:30.000000Z", "2026-12-14T10:08:30.000000Z")
    data = json.loads(open(run["evidence_json"]).read())
    assert {i["id"] for i in data["cited_evidence"]} <= {i["id"] for i in data["all_evidence"]}
    assert len(data["all_evidence"]) > len(data["cited_evidence"])