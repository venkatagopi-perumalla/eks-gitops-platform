"""Read-only queries to Prometheus and Loki over HTTP (Day 11).

You start the port-forwards yourself; the assistant only sends GET requests to the two
query endpoints below. Any other path is refused.
"""
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ALLOWED_PATHS = ("/api/v1/query_range", "/loki/api/v1/query_range")
NAMESPACE = os.environ.get("ASSISTANT_NAMESPACE", "shop")
REQUEST = re.compile(r'"(?P<req>[A-Z]+ \S+ HTTP/[\d.]+)" (?P<status>\d{3})')

# The same error-ratio expression as the SLO rule (helm/shop/templates/prometheusrule.yaml),
# so the alert and the assistant measure exactly the same thing. The app groups status codes
# ("5xx"), and the ServiceMonitor adds the label service="api".
# "or vector(0)" turns "no 5xx series" (pods that never failed) into 0, so the assistant sees when the errors have stopped.
QUERIES = {
    "error_ratio": os.environ.get(
        "ASSISTANT_PROM_ERROR_RATIO",
        f'(sum(rate(http_requests_total{{namespace="{NAMESPACE}", service="api", status="5xx"}}[5m])) or vector(0))'
        f' / sum(rate(http_requests_total{{namespace="{NAMESPACE}", service="api"}}[5m]))'),
    "p95_latency": os.environ.get(
        "ASSISTANT_PROM_P95",
        f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{namespace="{NAMESPACE}", service="api"}}[5m])))'),
    "restarts": f'sum(increase(kube_pod_container_status_restarts_total{{namespace="{NAMESPACE}"}}[30m]))',
    "oom": f'max by (pod) (kube_pod_container_status_last_terminated_reason{{namespace="{NAMESPACE}",reason="OOMKilled"}})',
}
LOKI_QUERY = os.environ.get("ASSISTANT_LOKI_QUERY", f'{{namespace="{NAMESPACE}", app="api"}}')
LOKI_POD_LABEL = os.environ.get("ASSISTANT_LOKI_POD_LABEL", "pod")


def _get(base: str, path: str, params: dict) -> dict:
    if path not in ALLOWED_PATHS:
        raise PermissionError(f"Not allowed: {path}")
    url = base.rstrip("/") + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=20) as response:
        body = json.load(response)
    if body.get("status") != "success":
        raise RuntimeError(f"Query failed: {body}")
    return body["data"]


def _window(minutes: int = 30) -> tuple[datetime, datetime]:
    end = datetime.now(timezone.utc)
    return end - timedelta(minutes=minutes), end


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _series(base: str, query: str) -> list[dict]:
    start, end = _window()
    return _get(base, "/api/v1/query_range",
                {"query": query, "start": start.timestamp(), "end": end.timestamp(), "step": "30s"})["result"]


def prometheus_metrics(base: str) -> dict:
    """Error ratio over time, p95 latency, restarts and OOM kills from Prometheus."""
    points = sorted((float(t), float(v)) for s in _series(base, QUERIES["error_ratio"]) for t, v in s["values"] if v != "NaN")
    # When did the CURRENT errors start? Take the start of the latest run of errors, so an earlier,
    # unrelated blip (for example while pods were starting) is not mistaken for the incident start.
    run_start = latest_run = None
    for t, v in points:
        if v > 0:
            run_start = t if run_start is None else run_start
            latest_run = run_start
        else:
            run_start = None
    p95 = [float(v) for s in _series(base, QUERIES["p95_latency"]) for _, v in s["values"] if v != "NaN"]
    restarts = [float(v) for s in _series(base, QUERIES["restarts"]) for _, v in s["values"]]
    oom = sorted({s["metric"].get("pod", "?") for s in _series(base, QUERIES["oom"]) if any(float(v) == 1 for _, v in s["values"])})
    return {
        "source": "Prometheus",
        "error_ratio_peak": round(max((v for _, v in points), default=0.0), 3),
        "error_ratio_now": round(points[-1][1], 3) if points else 0.0,
        "first_5xx_seen": _iso(latest_run) if latest_run else "none in the last 30 minutes",
        "p95_latency": f"max {max(p95):.3f}s in the last 30 minutes" if p95 else "no data",
        "pod_restarts": f"{max(restarts):.0f} restarts in the last 30 minutes" if restarts and max(restarts) else "no restarts",
        "oom_killed_pods": ", ".join(oom) or "none",
    }


def loki_logs(base: str, limit: int = 1000) -> list[str]:
    """Access-log lines from Loki, in the same shape as the fixtures."""
    start, end = _window()
    data = _get(base, "/loki/api/v1/query_range", {
        "query": LOKI_QUERY, "start": int(start.timestamp() * 1e9), "end": int(end.timestamp() * 1e9),
        "limit": limit, "direction": "forward"})
    lines = []
    for stream in data["result"]:
        pod = stream["stream"].get(LOKI_POD_LABEL, "unknown-pod")
        for ts, line in stream["values"]:
            r = REQUEST.search(line)
            if r:
                lines.append((int(ts), f'{_iso(int(ts) / 1e9)} {pod} "{r["req"]}" {r["status"]}'))
    return [text for _, text in sorted(lines)]