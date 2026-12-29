"""Turn raw evidence into facts: which routes fail, what rolled out, what changed."""
import re

LOG_LINE = re.compile(r'^(?P<time>\S+) (?P<pod>\S+) "(?P<method>[A-Z]+) (?P<route>\S+) HTTP/[\d.]+" (?P<status>\d{3})')


def route_summary(logs: list[str]) -> dict:
    """Count requests and 5xx errors per route, from the log lines."""
    routes: dict[str, dict] = {}
    for line in logs:
        m = LOG_LINE.match(line)
        if not m:
            continue
        r = routes.setdefault(m["route"], {"requests": 0, "errors_5xx": 0, "pods": set()})
        r["requests"] += 1
        if m["status"].startswith("5"):
            r["errors_5xx"] += 1
            r["pods"].add(m["pod"])
    return {
        route: {"requests": v["requests"], "errors_5xx": v["errors_5xx"], "pods_with_errors": sorted(v["pods"])}
        for route, v in routes.items()
    }


def rollout_summary(events: list[dict]) -> dict:
    """Find the ReplicaSets that were scaled up and down, and any Argo CD sync."""
    new_rs = old_rs = rollout_time = revision = None
    for e in events:
        msg = e.get("message", "")
        if m := re.search(r"Scaled up replica set (\S+)", msg):
            new_rs, rollout_time = m[1], e["time"]
        elif m := re.search(r"Scaled down replica set (\S+)", msg):
            old_rs = m[1]
        elif e.get("source") == "argocd" and (m := re.search(r"revision (\w+)", msg)):
            revision = m[1]
    return {"new_replicaset": new_rs, "old_replicaset": old_rs, "rollout_time": rollout_time, "synced_revision": revision}


def diff_summary(diff: str | None) -> dict | None:
    """Read a Git diff: the commit, its subject, and each added setting as a dotted key."""
    if not diff:
        return None
    commit = re.search(r"^commit (\w+)", diff, re.M)
    subject = re.search(r"^Subject: (.+)$", diff, re.M)
    files = re.findall(r"^\+\+\+ b/(.+)$", diff, re.M)
    added, stack = [], []
    for line in diff.splitlines():
        if line.startswith(("+++", "---", "@@", "diff ", "index ")) or not line[:1] in "+ ":
            continue
        text = line[1:]
        if not text.strip():
            continue
        indent = len(text) - len(text.lstrip())
        key, _, value = text.strip().partition(":")
        stack = [(i, k) for i, k in stack if i < indent]
        stack.append((indent, key))
        if line.startswith("+") and value.strip():
            added.append(f"{'.'.join(k for _, k in stack)}: {value.strip()}")
    return {
        "commit": commit[1][:7] if commit else None,
        "subject": subject[1] if subject else None,
        "files": files,
        "added_settings": added,
    }


def evidence_items(bundle: dict, change: dict | None) -> list[dict]:
    """Number every piece of evidence (A1, M1, E1, L1, D1, P1, V1) so each claim can cite it."""
    items = []
    add = lambda prefix, kind, text: items.append(
        {"id": f"{prefix}{sum(i['kind'] == kind for i in items) + 1}", "kind": kind, "text": text})
    a = bundle["alert"]
    add("A", "alert", f"Alert {a['labels']['alertname']} firing since {a['startsAt']}")
    for key in ("error_ratio_peak", "error_ratio_now", "first_5xx_seen", "p95_latency", "pod_restarts", "oom_killed_pods"):
        if key in bundle["metrics"] or key not in ("oom_killed_pods", "error_ratio_now"):
            add("M", "metric", f"{key}: {bundle['metrics'].get(key, 'not collected')}")
    for e in bundle["events"]:
        add("E", "event", f"{e['time']} {e['object']} {e['reason']}: {e['message']}")
    for line in bundle["logs"][:50]:
        add("L", "log", line)
    for setting in (change or {}).get("added_settings", []):
        add("D", "diff", f"commit {change['commit']} added {setting} in {', '.join(change['files'])}")
    for p in bundle.get("pods", []):
        add("P", "pod", " ".join(f"{k}={v}" for k, v in p.items() if v not in (None, "")))
    for line in bundle.get("previous_logs", [])[:20]:
        add("V", "previous_log", line)
    return items


def summarise(bundle: dict) -> dict:
    change = diff_summary(bundle["change_diff"])
    return {
        "case": bundle["case"],
        "alert": bundle["alert"]["labels"]["alertname"],
        "alert_started": bundle["alert"]["startsAt"],
        "error_ratio_peak": bundle["metrics"]["error_ratio_peak"],
        "error_ratio_now": bundle["metrics"].get("error_ratio_now"),  # only from Prometheus
        "first_5xx_seen": bundle["metrics"]["first_5xx_seen"],
        "latency": bundle["metrics"]["p95_latency"],
        "restarts": bundle["metrics"]["pod_restarts"],
        "routes": route_summary(bundle["logs"]),
        "rollout": rollout_summary(bundle["events"]),
        "change": change,
        "pods": bundle.get("pods", []),
        "evidence_items": evidence_items(bundle, change),
    }