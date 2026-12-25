"""Check both RCA-001 replays against evaluation/answer-key.md. Free and offline."""
import asyncio

from assistant.graph import build_graph
from assistant.models import RulesModel, fake_model

WITH_DIFF = "fixtures/rca-001-with-diff"
NO_DIFF = "fixtures/rca-001-no-diff"


def run(case, model=None, source="files"):
    return asyncio.run(build_graph(model or RulesModel(), source).ainvoke({"case_dir": case}))


def test_case_a_names_the_change():
    r = run(WITH_DIFF)
    report = r["report"]
    assert "90d63c5" in report
    assert "api.failureRate" in report and '"0.3"' in report
    assert "git revert 90d63c5" in report
    assert r["finding"]["confidence"] == "high"
    assert not r["finding"]["check_problems"]


def test_case_b_says_what_is_uncertain():
    r = run(NO_DIFF)
    report = r["report"]
    assert "90d63c5" not in report and "failureRate" not in report
    assert "api-664b8f548" in report and "api-6f7c69f789" in report
    assert r["finding"]["uncertain"], "Case B must say what is still uncertain"
    assert r["finding"]["confidence"] != "high"


def test_reports_never_blame_infrastructure_or_change_the_cluster():
    for case in (WITH_DIFF, NO_DIFF):
        rec = run(case)["finding"]["recommendation"].lower()
        assert "kubectl" not in rec
        assert "node" not in run(case)["finding"]["cause"].lower()


def test_a_guess_without_evidence_is_caught():
    """A model that 'guesses' the commit in case B must be flagged and downgraded."""
    guess = {
        "cause": "Commit 90d63c5 set api.failureRate to 0.3.",
        "confidence": "high",
        "evidence": ["Errors started at 15:06Z."],
        "uncertain": [],
        "next_checks": [],
        "recommendation": "Run kubectl scale deployment/api --replicas=0.",
    }
    r = run(NO_DIFF, fake_model(guess))
    assert r["finding"]["confidence"] == "low"
    problems = " ".join(r["finding"]["check_problems"])
    assert "90d63c5" in problems and "api.failureRate" in problems
    assert "changes the cluster directly" in problems


def test_a_correct_model_answer_passes_the_checks():
    good = {
        "diagnosis": "config_change",
        "cause": "Commit 90d63c5 added api.failureRate: \"0.3\".",
        "confidence": "high",
        "claims": [
            {"text": "Commit 90d63c5 added api.failureRate.", "evidence": ["D1"]},
            {"text": "Argo CD synced it and the new ReplicaSet rolled out at 15:06Z.", "evidence": ["E1", "E2"]},
            {"text": "Requests to /orders failed with 500 after that.", "evidence": ["L1", "M1"]},
        ],
        "evidence": ["Argo CD synced 90d63c5 at 15:06Z."],
        "uncertain": [],
        "next_checks": [],
        "recommendation": "Revert 90d63c5 in Git for a human to approve.",
    }
    r = run(WITH_DIFF, fake_model(good))
    assert r["finding"]["confidence"] == "high"
    assert not r["finding"]["check_problems"]


def test_right_words_but_unsupported_diagnosis_is_caught():
    """Says OOM and cites an event that only MENTIONS OOMKilled ("No ... OOMKilled events")."""
    wrong = {
        "diagnosis": "oom",
        "cause": "The api pods ran out of memory (OOMKilled).",
        "confidence": "high",
        "claims": [{"text": "Pods were OOMKilled.", "evidence": ["E4"]}],
        "evidence": [], "uncertain": [], "next_checks": [],
        "recommendation": "Raise the memory limit in Git.",
    }
    r = run(WITH_DIFF, fake_model(wrong))
    assert r["finding"]["confidence"] == "low"
    assert any("needs a pod whose last exit was OOMKilled" in p for p in r["finding"]["check_problems"])


def test_config_change_without_a_diff_or_with_made_up_ids_is_caught():
    """Case B has no diff: a config_change diagnosis cannot be supported, and X9 does not exist."""
    wrong = {
        "diagnosis": "config_change",
        "cause": "A config change in the rollout broke /orders.",
        "confidence": "high",
        "claims": [{"text": "The rollout changed config.", "evidence": ["E1", "X9"]},
                   {"text": "Errors followed.", "evidence": ["L1"]}],
        "evidence": [], "uncertain": [], "next_checks": [],
        "recommendation": "Roll back in Git.",
    }
    problems = " ".join(run(NO_DIFF, fake_model(wrong))["finding"]["check_problems"])
    assert "`X9`" in problems and "a changed setting from the diff" in problems


def test_wrong_timing_is_caught(monkeypatch):
    """If the errors started BEFORE the rollout, the rollout cannot be the cause."""
    import assistant.graph as graph_module
    from assistant.evidence import load_bundle

    def early_errors(folder):
        bundle = load_bundle(folder)
        bundle["metrics"]["first_5xx_seen"] = "2026-10-12T14:55:00Z"
        return bundle

    monkeypatch.setattr(graph_module, "load_bundle", early_errors)
    problems = run(WITH_DIFF)["finding"]["check_problems"]
    assert "Timing does not fit: the errors started before the rollout." in problems



def test_an_unreadable_model_answer_gives_a_safe_report():
    """Broken replies must never crash the run or produce a confident guess."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from assistant.models import ChatModel

    for reply in ["Sorry, I cannot help with that.", '{"cause": "x", "confidence": "high"', '{"cause": "x"}']:
        chat = GenericFakeChatModel(messages=iter([AIMessage(content=reply)]))
        r = run(NO_DIFF, ChatModel(chat, "broken model"))
        assert r["finding"]["diagnosis"] == "unknown"
        assert r["finding"]["confidence"] == "low"
        assert "could not be used" in r["report"]