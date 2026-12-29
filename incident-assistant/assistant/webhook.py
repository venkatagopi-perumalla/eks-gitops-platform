"""Receive Alertmanager webhooks and write one report per firing alert.

  python -m assistant.webhook --port 8085

Alertmanager posts to http://host.docker.internal:8085/alert from inside kind.
It only writes reports: it never changes the cluster, Git or anything else.
"""
import argparse
import hmac
import json
import os
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ALERTS = Path("reports/alerts")
MAX_BODY = 1_000_000  # 1 MB is far more than any Alertmanager message
jobs: "queue.Queue[Path]" = queue.Queue()


def save_alerts(payload: dict) -> list[Path]:
    """Save each NEW firing alert as its own JSON file. Resolved alerts and repeats are ignored."""
    ALERTS.mkdir(parents=True, exist_ok=True)
    saved = []
    for alert in payload.get("alerts", []):
        if alert.get("status") != "firing":
            continue
        name = re.sub(r"[^A-Za-z0-9_-]", "", alert.get("labels", {}).get("alertname", "alert")) or "alert"
        stamp = re.sub(r"[^0-9T]", "", alert.get("startsAt", ""))[:15] or "nostart"
        path = ALERTS / f"{name}-{stamp}.json"
        if path.exists():
            continue  # Alertmanager repeats a firing alert; investigate each one once
        path.write_text(json.dumps(alert, indent=2), encoding="utf-8")
        saved.append(path)
    return saved


def investigate(alert_file: Path, model_name: str = "rules") -> Path:
    """Run the normal workflow on the live cluster, with this alert as the report's alert."""
    from assistant.cli import investigate as run

    os.environ["ASSISTANT_ALERT_JSON"] = str(alert_file.resolve())
    return run("live", str(alert_file.with_suffix("")), model_name, "mcp")


def authorised(header: str | None, token: str) -> bool:
    return bool(header) and hmac.compare_digest(header, f"Bearer {token}")


class Handler(BaseHTTPRequestHandler):
    token = ""

    def _answer(self, code: int) -> None:
        self.send_response(code)
        self.end_headers()

    def do_POST(self):
        if self.path != "/alert" or not authorised(self.headers.get("Authorization"), self.token):
            return self._answer(403)
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._answer(413)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._answer(400)
        for path in save_alerts(payload):
            jobs.put(path)
        self._answer(202)  # answer at once; the investigation runs in the background

    def log_message(self, fmt, *args):
        print("webhook:", fmt % args)


def worker(model_name: str) -> None:
    while True:
        alert_file = jobs.get()
        try:
            investigate(alert_file, model_name)
        except Exception as exc:  # keep the server running, and leave a note next to the alert
            note = alert_file.with_suffix(".failed.txt")
            note.write_text(f"The investigation failed: {type(exc).__name__}: {exc}\n", encoding="utf-8")
            print("Investigation failed:", exc)


def main() -> None:
    p = argparse.ArgumentParser(description="Start an investigation for each firing Alertmanager alert.")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8085)
    p.add_argument("--model", default="rules", choices=["rules", "bedrock"])
    a = p.parse_args()
    Handler.token = os.environ.get("ASSISTANT_WEBHOOK_TOKEN", "")
    if len(Handler.token) < 20:
        raise SystemExit("Set ASSISTANT_WEBHOOK_TOKEN to a long random string (20+ characters) first.")
    threading.Thread(target=worker, args=(a.model,), daemon=True).start()
    print(f"Listening on http://{a.host}:{a.port}/alert  (Ctrl+C to stop)")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()