"""Check the model's answer against the evidence before anyone sees it.

Two kinds of checks:
1. Names: every commit id and setting name in the answer must appear in the evidence.
2. Support: every claim must cite evidence ids that exist, and the cited evidence must
   actually show what the diagnosis needs (for example, an OOM diagnosis must cite a pod
   that was OOMKilled, and a config change must have rolled out BEFORE the first error).
"""
import re
from datetime import datetime

COMMIT = re.compile(r"\b[0-9a-f]{7,40}\b")
SETTING = re.compile(r"\b[a-zA-Z]+\.[a-zA-Z]+[A-Z][a-zA-Z]*\b")  # dotted camelCase keys, e.g. api.failureRate
UNSAFE = re.compile(r"\bkubectl\s+(delete|edit|apply|scale|patch|set)\b", re.I)

ERRORS = re.compile(r'" 5\d\d$|^error_ratio_peak: (?!0(\.0+)?$)|^first_5xx_seen: \d')
ROLLOUT = re.compile(r"Scaled up replica set")
# What the cited evidence must show for each diagnosis: (kind of evidence, pattern, what it means).
NEEDS = {
    "config_change": [("diff", re.compile(r"added"), "a changed setting from the diff"),
                      ("event", ROLLOUT, "the rollout event"),
                      (("log", "metric"), ERRORS, "errors in logs or metrics")],
    "bad_rollout": [("event", ROLLOUT, "the rollout event"),
                    (("log", "metric"), ERRORS, "errors in logs or metrics")],
    "image_pull": [(("pod", "event"), re.compile(r"waiting=(ImagePullBackOff|ErrImagePull)|Failed to pull|ErrImagePull"), "a pod or event showing the image pull failure")],
    "oom": [(("pod", "metric"), re.compile(r"last_terminated=OOMKilled|^oom_killed_pods: (?!none)\S"), "a pod whose last exit was OOMKilled")],
    "crash_loop": [(("pod", "event"), re.compile(r"waiting=CrashLoopBackOff|Back-off restarting failed container|ready=False restarts=(?:[2-9]|\d{2,}) .*last_terminated=Error"), "a pod or event showing the crash loop")],
    "dependency_down": [("event", re.compile(r"Scaled down replica set \S+ (?:from \d+ )?to 0\b"), "a deployment scaled to 0")],
    "unknown": [],
}

def _time(text: str):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def support_problems(finding: dict, summary: dict) -> list[str]:
    """Does the cited evidence support the diagnosis? Returns a list of problems (empty = supported)."""
    items = {i["id"]: i for i in summary["evidence_items"]}
    diagnosis = finding.get("diagnosis")
    if diagnosis not in NEEDS:
        return [f"Unknown or missing diagnosis: `{diagnosis}`"]
    problems, cited = [], []
    for claim in finding.get("claims", []):
        if not claim.get("evidence"):
            problems.append(f"Claim cites no evidence: \"{claim.get('text', '')}\"")
        for ref in claim.get("evidence", []):
            if ref in items:
                cited.append(items[ref])
            else:
                problems.append(f"Claim cites evidence that does not exist: `{ref}`")
    for kinds, pattern, meaning in NEEDS[diagnosis]:
        kinds = (kinds,) if isinstance(kinds, str) else kinds
        if not any(i["kind"] in kinds and pattern.search(i["text"]) for i in cited):
            problems.append(f"Diagnosis `{diagnosis}` needs {meaning}, but no cited evidence shows it.")
    if diagnosis in ("config_change", "bad_rollout"):
        rollout, first_error = _time(summary["rollout"]["rollout_time"]), _time(summary["first_5xx_seen"])
        if rollout and first_error and rollout > first_error:
            problems.append("Timing does not fit: the errors started before the rollout.")
    if diagnosis in ("bad_rollout", "unknown") and finding.get("confidence") == "high":
        problems.append(f"Diagnosis `{diagnosis}` cannot have high confidence: the exact cause is not in the evidence.")
    return problems


def check_finding(finding: dict, evidence_text: str, summary: dict) -> dict:
    """Flag claims the evidence does not support, and any unsafe action."""
    words = " ".join([finding["cause"], finding["recommendation"], *finding["evidence"],
                      *[c.get("text", "") for c in finding.get("claims", [])]])
    unsupported = sorted(
        {c for c in COMMIT.findall(words) if c not in evidence_text}
        | {k for k in SETTING.findall(words) if k not in evidence_text}
    )
    problems = [f"Not found in the evidence: `{u}`" for u in unsupported]
    problems += support_problems(finding, summary)
    if UNSAFE.search(finding["recommendation"]):
        problems.append("The recommendation changes the cluster directly. Use Git and a human approval instead.")
    checked = dict(finding)
    if problems:
        checked["confidence"] = "low"
        checked["uncertain"] = list(finding["uncertain"]) + ["The answer contains claims the checks could not verify."]
    checked["check_problems"] = problems
    return checked