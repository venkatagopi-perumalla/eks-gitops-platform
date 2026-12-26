"""The scoring script must pass good reports and fail wrong ones, even when they use the right words."""
import json

from assistant.models import fake_model
from evaluation.score import score
from tests.test_rca001 import NO_DIFF, WITH_DIFF, run


def save(tmp_path, name, result):
    """Save a report and its JSON the same way the command line does."""
    report = tmp_path / f"{name}.md"
    report.write_text(result["report"], encoding="utf-8")
    cited = {ref for c in result["finding"].get("claims", []) for ref in c.get("evidence", [])}
    report.with_suffix(".json").write_text(json.dumps({
        "finding": result["finding"],
        "cited_evidence": [i for i in result["summary"]["evidence_items"] if i["id"] in cited]}), encoding="utf-8")
    return str(report)


def test_both_rca001_reports_pass(tmp_path):
    assert score(save(tmp_path, "a", run(WITH_DIFF)), "rca-001-with-diff")["passed"]
    assert score(save(tmp_path, "b", run(NO_DIFF)), "rca-001-no-diff")["passed"]


def test_right_words_wrong_diagnosis_fails(tmp_path):
    """Mentions 90d63c5, api.failureRate and git revert, but diagnoses OOM from the wrong evidence."""
    wrong = {"diagnosis": "oom", "cause": "Commit 90d63c5 set api.failureRate; pods were OOMKilled.",
             "confidence": "high", "claims": [{"text": "OOMKilled", "evidence": ["E4"]}],
             "evidence": [], "uncertain": [], "next_checks": [], "recommendation": "git revert 90d63c5 in Git."}
    result = score(save(tmp_path, "w", run(WITH_DIFF, fake_model(wrong))), "rca-001-with-diff")
    assert not result["passed"]
    assert "diagnosis was oom, expected config_change" in result["problems"]
    assert "no cited diff evidence" in result["problems"]