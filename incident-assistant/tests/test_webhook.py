"""The webhook: only firing alerts, each once, and only with the right token."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from assistant import webhook

FIRING = {"status": "firing", "labels": {"alertname": "ShopApiErrorBudgetFastBurn", "namespace": "shop"},
          "startsAt": "2026-12-29T10:00:00Z"}
TOKEN = "test-token-that-is-long-enough"


@pytest.fixture(autouse=True)
def tmp_alerts(tmp_path, monkeypatch):
    monkeypatch.setattr(webhook, "ALERTS", tmp_path / "alerts")
    monkeypatch.setattr(webhook, "jobs", webhook.queue.Queue())
    return tmp_path / "alerts"


def test_only_new_firing_alerts_are_saved(tmp_alerts):
    resolved = dict(FIRING, status="resolved")
    odd = dict(FIRING, labels={"alertname": "../../evil name"})
    saved = webhook.save_alerts({"alerts": [FIRING, resolved, odd]})
    assert [p.name for p in saved] == ["ShopApiErrorBudgetFastBurn-20261229T100000.json", "evilname-20261229T100000.json"]
    assert all(p.parent == tmp_alerts for p in saved)
    assert webhook.save_alerts({"alerts": [FIRING]}) == []  # the same alert again: not investigated twice


@pytest.fixture
def server():
    webhook.Handler.token = TOKEN
    srv = ThreadingHTTPServer(("127.0.0.1", 0), webhook.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def post(url, body, token=None):
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        return urllib.request.urlopen(request, timeout=5).status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_needs_the_token(server):
    assert post(f"{server}/alert", {"alerts": [FIRING]}) == 403
    assert post(f"{server}/alert", {"alerts": [FIRING]}, token="wrong-token-wrong-token") == 403
    assert post(f"{server}/other", {"alerts": [FIRING]}, token=TOKEN) == 403
    assert webhook.jobs.empty()


def test_accepts_and_queues_with_the_token(server):
    assert post(f"{server}/alert", {"alerts": [FIRING]}, token=TOKEN) == 202
    assert webhook.jobs.get_nowait().name == "ShopApiErrorBudgetFastBurn-20261229T100000.json"


def test_a_failed_investigation_leaves_a_note(tmp_alerts, monkeypatch):
    alert_file = webhook.save_alerts({"alerts": [FIRING]})[0]
    monkeypatch.setattr(webhook, "investigate", lambda f, m: (_ for _ in ()).throw(RuntimeError("AccessDenied")))
    webhook.jobs.put(alert_file)
    threading.Thread(target=webhook.worker, args=("rules",), daemon=True).start()
    note = alert_file.with_suffix(".failed.txt")
    for _ in range(50):
        if note.exists() and note.read_text():
            break
        threading.Event().wait(0.05)
    assert "AccessDenied" in note.read_text()