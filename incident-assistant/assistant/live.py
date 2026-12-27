"""Live, READ-ONLY evidence from a Kubernetes cluster (kind on Days 11-12, EKS on Day 18).

Two locks: every kubectl call uses the assistant's OWN login file (ASSISTANT_KUBECONFIG, made on
Day 10 from a short-lived token for the read-only ServiceAccount), never your admin login, and
the code only allows the verbs "get" and "logs". Metrics and logs come
from Prometheus and Loki when their URLs are set, with kubectl as the fallback.
"""
import difflib
import json
import os
import re
import subprocess
from datetime import datetime, timezone

from assistant import observability

NAMESPACE = os.environ.get("ASSISTANT_NAMESPACE", "shop")
SELECTOR = os.environ.get("ASSISTANT_SELECTOR", "app.kubernetes.io/name=api")
READ_VERBS = ("get", "logs")
FALLBACKS: list[str] = []  # notes when Loki or Prometheus could not be used
REQUEST = re.compile(r'"(?P<req>[A-Z]+ \S+ HTTP/[\d.]+)" (?P<status>\d{3})')


def kubectl(*args: str) -> str:
    """Run one read-only kubectl command with the assistant's own login file, and return its output."""
    if not args or args[0] not in READ_VERBS:
        raise PermissionError(f"Not allowed: kubectl {' '.join(args)}")
    login = os.environ.get("ASSISTANT_KUBECONFIG", "")
    if not os.path.isfile(login):
        raise PermissionError("Set ASSISTANT_KUBECONFIG to the assistant's own read-only login file (Day 10). "
                              "The admin login is never used.")
    cmd = ["kubectl", f"--kubeconfig={login}", *args, "-n", NAMESPACE]
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=60).stdout


def get_events() -> list[dict]:
    items = json.loads(kubectl("get", "events", "-o", "json"))["items"]
    events = [
        {
            "time": e.get("lastTimestamp") or e.get("eventTime") or e["metadata"]["creationTimestamp"],
            "source": "kubernetes",
            "object": f"{e['involvedObject']['kind'].lower()}/{e['involvedObject']['name']}",
            "reason": e.get("reason", ""),
            "message": e.get("message", ""),
        }
        for e in items
    ]
    return sorted(events, key=lambda e: e["time"])[-50:]


def get_logs() -> list[str]:
    """Access-log lines from Loki when it is reachable; otherwise from kubectl logs."""
    if os.environ.get("ASSISTANT_LOKI_URL"):
        try:
            return observability.loki_logs(os.environ["ASSISTANT_LOKI_URL"])
        except Exception as exc:  # fall back, and say so in the metrics source
            FALLBACKS.append(f"Loki not reachable ({type(exc).__name__}); logs from kubectl")
    return kubectl_logs()


def kubectl_logs() -> list[str]:
    """Access-log lines in the same shape as the fixtures: time pod "METHOD /route HTTP/1.1" status."""
    try:
        out = kubectl("logs", "-l", SELECTOR, "--prefix", "--timestamps", "--since=30m", "--tail=500", "--max-log-requests=10")
    except subprocess.CalledProcessError as exc:
        # Some pods have no logs yet (for example stuck in ImagePullBackOff): keep what the others printed.
        out = exc.stdout or ""
        FALLBACKS.append("some pods had no logs yet (for example a container that never started)")
    lines = []
    for raw in out.splitlines():
        m = re.match(r"^\[pod/(?P<pod>[^/\]]+)/[^\]]+\] (?P<time>\S+) (?P<rest>.*)$", raw)
        r = REQUEST.search(m["rest"]) if m else None
        if m and r:
            lines.append(f'{m["time"][:19]}Z {m["pod"]} "{r["req"]}" {r["status"]}')
    return lines


def _flatten_template(rs: dict) -> list[str]:
    """The parts of a pod template that usually change: image, env and resources, as YAML-like lines."""
    lines = []
    for c in rs["spec"]["template"]["spec"]["containers"]:
        lines += [f"{c['name']}:", f"  image: {c.get('image', '')}"]
        if c.get("env"):
            lines.append("  env:")
            lines += [f"    {e['name']}: {json.dumps(e.get('value', '(from a secret or field)'))}" for e in c["env"]]
        for kind, values in (c.get("resources") or {}).items():
            lines.append(f"  {kind}:")
            lines += [f"    {k}: {v}" for k, v in values.items()]
    return lines


def get_recent_changes() -> str:
    """Compare the newest two ReplicaSets: what changed in the pod template in the last rollout."""
    items = json.loads(kubectl("get", "replicasets", "-l", SELECTOR, "-o", "json"))["items"]
    rev = lambda rs: int(rs["metadata"].get("annotations", {}).get("deployment.kubernetes.io/revision", 0))
    items.sort(key=rev)
    if len(items) < 2:
        return ""
    old, new = items[-2], items[-1]
    owner = new["metadata"].get("ownerReferences", [{}])[0].get("name", "deployment")
    body = difflib.unified_diff(_flatten_template(old), _flatten_template(new),
                                f"a/deployment/{owner}", f"b/deployment/{owner}", lineterm="")
    body = list(body)
    if not body:
        return ""
    header = [f"commit {rev(new)}",
              f"Date:   {new['metadata']['creationTimestamp']}",
              f"Subject: deployment/{owner} rolled out {new['metadata']['name']} (was {old['metadata']['name']})", ""]
    return "\n".join(header + body) + "\n"


def get_metrics(logs: list[str]) -> dict:
    """Prometheus when it is reachable; otherwise an estimate from the access logs and pod status."""
    if os.environ.get("ASSISTANT_PROM_URL"):
        try:
            return observability.prometheus_metrics(os.environ["ASSISTANT_PROM_URL"])
        except Exception as exc:
            FALLBACKS.append(f"Prometheus not reachable ({type(exc).__name__}); metrics estimated from logs")
    metrics = estimate_metrics(logs)
    if FALLBACKS:
        metrics["source"] += " | " + "; ".join(FALLBACKS)
    return metrics


def estimate_metrics(logs: list[str]) -> dict:
    """Without Prometheus, work out the error ratio from the sampled access logs, and restarts from the pods."""
    statuses = [(line.split()[0], line.rsplit(" ", 1)[-1]) for line in logs]
    errors = [t for t, s in statuses if s.startswith("5")]
    pods = json.loads(kubectl("get", "pods", "-l", SELECTOR, "-o", "json"))["items"]
    restarts = sum(cs.get("restartCount", 0) for p in pods for cs in p.get("status", {}).get("containerStatuses", []))
    return {
        "source": "kubectl (access logs and pod status); Prometheus not used",
        "error_ratio_peak": round(len(errors) / len(statuses), 3) if statuses else 0.0,
        "first_5xx_seen": min(errors) if errors else "none in the last 30 minutes",
        "p95_latency": "not collected",
        "pod_restarts": f"{restarts} restarts in total" if restarts else "no restarts",
    }


def get_pod_status() -> list[dict]:
    """Every pod in the namespace: phase, readiness, restarts, why it is waiting, and how it last stopped."""
    pods = json.loads(kubectl("get", "pods", "-o", "json"))["items"]
    status = []
    for p in pods[:30]:
        for c in p.get("status", {}).get("containerStatuses", [])[:1]:
            waiting = c.get("state", {}).get("waiting", {})
            last = c.get("lastState", {}).get("terminated", {})
            status.append({
                "pod": p["metadata"]["name"], "image": c.get("image", ""), "phase": p["status"].get("phase", ""),
                "ready": c.get("ready", False), "restarts": c.get("restartCount", 0),
                "waiting": waiting.get("reason", ""), "last_terminated": last.get("reason", ""),
                "exit_code": last.get("exitCode", ""),
            })
    return status


def _useful(out: str) -> list[str]:
    """Log lines, without kubectl's own "unable to retrieve container logs" message."""
    return [line for line in out.splitlines() if line.strip() and "unable to retrieve container logs" not in line]


def get_previous_logs(pods: list[dict]) -> list[str]:
    """The last lines a container printed before it restarted (shows why it crashed).
    If the previous container's logs are already gone, use the current container: in a crash loop
    it fails the same way within seconds."""
    lines = []
    # Only pods that are unhealthy NOW: a pod that restarted earlier but is ready again is not the incident.
    for p in [p for p in pods if p["restarts"] and not p["ready"]][:5]:
        found = []
        for args in (("logs", p["pod"], "--previous", "--tail=20"), ("logs", p["pod"], "--tail=20")):
            try:
                found = _useful(kubectl(*args))
            except subprocess.CalledProcessError:
                found = []
            if found:
                break
        lines += [f"{p['pod']}: {line}" for line in found]
    return lines


def get_alert() -> dict:
    """The alert from Alertmanager (Day 16), or a manual investigation request."""
    path = os.environ.get("ASSISTANT_ALERT_JSON")
    if path:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"labels": {"alertname": "ManualInvestigation", "namespace": NAMESPACE}, "startsAt": now, "status": "firing"}
