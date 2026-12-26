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