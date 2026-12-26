"""Prometheus and Loki collection, tested against a small fake HTTP server (no cluster needed)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from assistant import live, observability

T0 = 1796202000  # a fixed time, in seconds


class FakeBackend(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)["query"][0]
        if url.path == "/loki/api/v1/query_range":
            data = {"resultType": "streams", "result": [{"stream": {"pod": "api-664b8f548-a1"}, "values": [
                [str((T0 + 5) * 10**9), 'INFO: 10.0.0.1 - "GET /orders HTTP/1.1" 500'],
                [str(T0 * 10**9), 'INFO: 10.0.0.1 - "GET /health HTTP/1.1" 200']]}]}
        elif "OOMKilled" in query:
            data = {"result": [{"metric": {"pod": "api-664b8f548-a1"}, "values": [[T0, "1"]]}]}
        elif "restarts" in query:
            data = {"result": [{"metric": {}, "values": [[T0, "3"]]}]}
        elif "histogram_quantile" in query:
            data = {"result": [{"metric": {}, "values": [[T0, "0.12"], [T0 + 30, "0.40"]]}]}
        else:  # error ratio: a short blip, back to 0, then the real incident
            data = {"result": [{"metric": {}, "values": [[T0 - 90, "0.05"], [T0 - 60, "0"], [T0, "0"],
                                                         [T0 + 30, "0.25"], [T0 + 60, "0.31"]]}]}
        body = json.dumps({"status": "success", "data": data}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def backend():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeBackend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_prometheus_metrics(backend):
    m = observability.prometheus_metrics(backend)
    assert m["source"] == "Prometheus"
    assert m["error_ratio_peak"] == 0.31
    assert m["error_ratio_now"] == 0.31  # still failing at the end of the window
    assert m["first_5xx_seen"] == "2026-12-02T09:00:30Z"
    assert m["p95_latency"] == "max 0.400s in the last 30 minutes"
    assert m["pod_restarts"] == "3 restarts in the last 30 minutes"
    assert m["oom_killed_pods"] == "api-664b8f548-a1"


def test_loki_logs_are_sorted_and_in_fixture_shape(backend):
    assert observability.loki_logs(backend) == [
        '2026-12-02T09:00:00Z api-664b8f548-a1 "GET /health HTTP/1.1" 200',
        '2026-12-02T09:00:05Z api-664b8f548-a1 "GET /orders HTTP/1.1" 500']


def test_only_the_two_query_endpoints_are_allowed():
    with pytest.raises(PermissionError):
        observability._get("http://127.0.0.1:1", "/api/v1/admin/tsdb/delete_series", {})


def test_falls_back_to_kubectl_and_says_so(monkeypatch):
    monkeypatch.setenv("ASSISTANT_PROM_URL", "http://127.0.0.1:1")  # nothing listens here
    monkeypatch.setattr(live, "FALLBACKS", [])
    monkeypatch.setattr(live, "kubectl", lambda *a: json.dumps({"items": []}))
    m = live.get_metrics(['2026-12-02T09:40:05Z api-1 "GET /orders HTTP/1.1" 500'])
    assert m["error_ratio_peak"] == 1.0
    assert "Prometheus not reachable" in m["source"]