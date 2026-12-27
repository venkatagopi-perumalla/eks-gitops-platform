"""The rules model and the checks on the other four scenario types, with small made-up bundles.

These bundles are synthetic test data, not real incidents. They check that each diagnosis is
supported by the right kind of evidence.
"""
import asyncio

import pytest

import assistant.graph as graph_module
from assistant.evidence import load_bundle
from assistant.models import RulesModel

POD = lambda name, **kw: {"pod": name, "image": kw.get("image", "shop:dev"), "phase": "Running", "ready": False,
                          "restarts": kw.get("restarts", 0), "waiting": kw.get("waiting", ""),
                          "last_terminated": kw.get("last", ""), "exit_code": kw.get("code", "")}

CASES = {
    "crash_loop": dict(pods=[POD("worker-7d9-x1", waiting="CrashLoopBackOff", last="Error", restarts=5)],
                       previous_logs=["worker-7d9-x1: ValueError: invalid literal for int() with base 10: 'abc'"]),
    "image_pull": dict(pods=[POD("api-5c4-z9", waiting="ImagePullBackOff", image="shop-api:does-not-exist")]),
    "oom": dict(pods=[POD("api-5c4-z9", waiting="CrashLoopBackOff", last="OOMKilled", code=137, restarts=3)]),
    "dependency_down": dict(events=[{"time": "2026-12-10T10:00:00Z", "source": "kubernetes", "object": "deployment/postgres",
                                     "reason": "ScalingReplicaSet", "message": "Scaled down replica set postgres-6b8 to 0 from 1"}]),
}


@pytest.mark.parametrize("diagnosis", CASES)
def test_each_scenario_type_is_diagnosed_with_supporting_evidence(diagnosis, monkeypatch):
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        b.update(events=[], logs=[], pods=[], previous_logs=[])
        b.update(CASES[diagnosis])
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    result = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))
    finding = result["finding"]
    assert finding["diagnosis"] == diagnosis
    assert finding["check_problems"] == []
    assert finding["claims"] and all(c["evidence"] for c in finding["claims"])


def test_no_errors_means_no_guessed_cause(monkeypatch):
    """A healthy cluster (error ratio 0, no 5xx) must not be blamed on the last rollout."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        b["metrics"].update(error_ratio_peak=0.0, first_5xx_seen="none in the last 30 minutes")
        b["logs"] = [line for line in b["logs"] if '" 5' not in line]
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    result = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))
    finding = result["finding"]
    assert finding["diagnosis"] == "unknown" and finding["confidence"] == "low"
    assert finding["check_problems"] == []


def test_errors_that_have_stopped_are_not_blamed_on_the_rollback(monkeypatch):
    """After a rollback the window still holds the old errors, but the error ratio is 0 now."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-with-diff")
        b["metrics"].update(error_ratio_now=0.0)
        b["logs"] = [line for line in b["logs"] if '" 5' not in line]
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    result = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-with-diff"}))
    finding = result["finding"]
    assert finding["diagnosis"] == "unknown" and "back to 0" in finding["cause"]
    assert finding["check_problems"] == []


def test_database_scaled_to_0_with_the_newer_event_wording(monkeypatch):
    """Newer Kubernetes writes "from 1 to 0". An older scale-up of postgres must not hide it."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        b.update(logs=[], pods=[], previous_logs=[], events=[
            {"time": "2026-12-10T09:00:00Z", "source": "kubernetes", "object": "deployment/postgres",
             "reason": "ScalingReplicaSet", "message": "Scaled up replica set postgres-84d from 0 to 1"},
            {"time": "2026-12-10T10:00:00Z", "source": "kubernetes", "object": "deployment/postgres",
             "reason": "ScalingReplicaSet", "message": "Scaled down replica set postgres-84d from 1 to 0"}])
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    result = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))
    assert result["finding"]["diagnosis"] == "dependency_down"
    assert result["finding"]["check_problems"] == []


def test_a_rolling_update_is_not_a_dependency_down(monkeypatch):
    """A rollout scales the old ReplicaSet to 0 but scales up a new one: that is a rollout, not an outage."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        b.update(pods=[], previous_logs=[], events=[
            {"time": "2026-12-10T10:00:00Z", "source": "kubernetes", "object": "deployment/api",
             "reason": "ScalingReplicaSet", "message": "Scaled up replica set api-new from 0 to 2"},
            {"time": "2026-12-10T10:00:30Z", "source": "kubernetes", "object": "deployment/api",
             "reason": "ScalingReplicaSet", "message": "Scaled down replica set api-old from 1 to 0"}])
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    result = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))
    assert result["finding"]["diagnosis"] != "dependency_down"


def test_a_crash_loop_is_found_between_back_offs(monkeypatch):
    """At the moment of collection the crashing pod may not be in back-off: restarts and the last exit still show it."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        b.update(events=[], logs=[], previous_logs=["worker-597-x1: ValueError: invalid literal for int() with base 10: 'abc'"],
                 pods=[POD("worker-597-x1", last="Error", restarts=4), POD("worker-5b5-old")])
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    result = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))
    finding = result["finding"]
    assert finding["diagnosis"] == "crash_loop" and finding["confidence"] == "high"
    assert finding["check_problems"] == []


def test_a_pod_that_recovered_is_not_the_crash_loop(monkeypatch):
    """The frontend restarted 6 times this morning but is ready now: the worker is the one crashing."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        recovered = POD("frontend-74f-jj", last="Error", restarts=6)
        recovered["ready"] = True
        b.update(events=[], logs=[], previous_logs=["worker-597-dz: ValueError: invalid literal for int() with base 10: 'abc'"],
                 pods=[recovered, POD("worker-597-dz", last="Error", restarts=4)])
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    finding = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))["finding"]
    assert finding["diagnosis"] == "crash_loop" and "frontend" not in finding["cause"]
    assert "'abc'" in finding["cause"] and finding["check_problems"] == []


def test_the_database_not_an_old_frontend_replica_set(monkeypatch):
    """An old, failed frontend ReplicaSet was scaled to 0 while the frontend kept running: the database is the one down."""
    def bundle(folder):
        b = load_bundle("fixtures/rca-001-no-diff")
        b.update(previous_logs=[], pods=[
            {"pod": "frontend-74f-jj", "image": "shop-frontend:dev", "phase": "Running", "ready": True, "restarts": 0,
             "waiting": "", "last_terminated": "", "exit_code": ""}], events=[
            {"time": "2026-12-27T12:57:40Z", "source": "kubernetes", "object": "deployment/frontend",
             "reason": "ScalingReplicaSet", "message": "Scaled down replica set frontend-568bc from 1 to 0"},
            {"time": "2026-12-27T13:40:30Z", "source": "kubernetes", "object": "deployment/postgres",
             "reason": "ScalingReplicaSet", "message": "Scaled down replica set postgres-84d79 from 1 to 0"}])
        return b

    monkeypatch.setattr(graph_module, "load_bundle", bundle)
    finding = asyncio.run(graph_module.build_graph(RulesModel()).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))["finding"]
    assert finding["diagnosis"] == "dependency_down" and "postgres" in finding["cause"]
    assert finding["check_problems"] == []
