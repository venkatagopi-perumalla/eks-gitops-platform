"""Live collection, tested offline with saved kubectl output (no cluster needed)."""
import json

import pytest

from assistant import live
from assistant.signals import diff_summary

RS = lambda name, rev, env, mem: {
    "metadata": {"name": name, "creationTimestamp": "2026-12-10T10:00:00Z",
                 "annotations": {"deployment.kubernetes.io/revision": str(rev)},
                 "ownerReferences": [{"name": "api"}]},
    "spec": {"template": {"spec": {"containers": [
        {"name": "api", "image": "shop-api:dev", "env": env, "resources": {"limits": {"memory": mem}}}]}}},
}
FAKE = {
    ("get", "replicasets"): {"items": [
        RS("api-664b8f548", 3, [{"name": "FAILURE_RATE", "value": "0.3"}], "256Mi"),
        RS("api-6f7c69f789", 2, [{"name": "FAILURE_RATE", "value": "0"}], "256Mi")]},
    ("get", "events"): {"items": [{"lastTimestamp": "2026-12-10T10:00:05Z", "involvedObject": {"kind": "Deployment", "name": "api"},
                                   "reason": "ScalingReplicaSet", "message": "Scaled up replica set api-664b8f548 to 1"}]},
    ("get", "pods"): {"items": [{"status": {"containerStatuses": [{"restartCount": 0}]}}]},
}
LOGS = ('[pod/api-664b8f548-a1/api] 2026-12-10T10:01:00.123456789Z INFO:     10.244.0.1:5000 - "GET /orders HTTP/1.1" 500 Internal Server Error\n'
        '[pod/api-664b8f548-a1/api] 2026-12-10T10:01:01.000000000Z INFO:     10.244.0.1:5001 - "GET /health HTTP/1.1" 200 OK\n'
        '[pod/api-664b8f548-a1/api] 2026-12-10T10:01:02.000000000Z some other log line\n')


@pytest.fixture
def fake_kubectl(monkeypatch):
    # Ignore Prometheus/Loki settings left in your PowerShell window: these tests use fake kubectl only.
    monkeypatch.delenv("ASSISTANT_PROM_URL", raising=False)
    monkeypatch.delenv("ASSISTANT_LOKI_URL", raising=False)
    def run(*args):
        if args[0] == "logs":
            return LOGS
        return json.dumps(FAKE[(args[0], args[1])])
    monkeypatch.setattr(live, "kubectl", run)


def test_only_read_verbs_are_allowed():
    for verb in ("delete", "apply", "scale", "edit", "exec"):
        with pytest.raises(PermissionError):
            live.kubectl(verb, "pods")


def test_rollout_diff_names_the_changed_setting(fake_kubectl):
    change = diff_summary(live.get_recent_changes())
    assert change["commit"] == "3"
    assert change["added_settings"] == ['api.env.FAILURE_RATE: "0.3"']


def test_logs_and_metrics_have_the_fixture_shape(fake_kubectl):
    logs = live.get_logs()
    assert logs == ['2026-12-10T10:01:00Z api-664b8f548-a1 "GET /orders HTTP/1.1" 500',
                    '2026-12-10T10:01:01Z api-664b8f548-a1 "GET /health HTTP/1.1" 200']
    m = live.get_metrics(logs)
    assert m["error_ratio_peak"] == 0.5 and m["first_5xx_seen"] == "2026-12-10T10:01:00Z"


def test_live_is_off_unless_turned_on(monkeypatch):
    from assistant import mcp_server

    monkeypatch.setattr(mcp_server, "LIVE", False)  # even if ASSISTANT_LIVE=1 is set in your window
    with pytest.raises(ValueError, match="Live collection is off"):
        mcp_server.get_alert("live")


POD = lambda name, **kw: {"metadata": {"name": name}, "status": {"phase": "Running", "containerStatuses": [
    {"image": "shop-worker:dev", "ready": False, "restartCount": kw.get("restarts", 0),
     "state": {"waiting": {"reason": kw["waiting"]}} if kw.get("waiting") else {"running": {}},
     "lastState": {"terminated": {"reason": kw["last"], "exitCode": kw.get("code", 1)}} if kw.get("last") else {}}]}}


def test_pod_status_and_previous_logs(monkeypatch):
    pods = {"items": [POD("worker-7d9-x1", waiting="CrashLoopBackOff", last="Error", restarts=4), POD("api-664b8f548-a1")]}
    calls = []

    def run(*args):
        calls.append(args)
        if args[0] == "logs":
            return "ValueError: invalid literal for int() with base 10: 'abc'\n"
        return json.dumps(pods)

    monkeypatch.setattr(live, "kubectl", run)
    status = live.get_pod_status()
    assert status[0]["waiting"] == "CrashLoopBackOff" and status[0]["last_terminated"] == "Error"
    assert live.get_previous_logs(status) == ["worker-7d9-x1: ValueError: invalid literal for int() with base 10: 'abc'"]
    assert ("logs", "worker-7d9-x1", "--previous", "--tail=20") in calls  # only the pod that restarted


def test_uses_only_its_own_login_file(tmp_path, monkeypatch):
    """No login file: refused. With one: --kubeconfig is used, never --as or the admin login."""
    monkeypatch.delenv("ASSISTANT_KUBECONFIG", raising=False)
    with pytest.raises(PermissionError, match="own read-only login file"):
        live.kubectl("get", "pods")

    login = tmp_path / "assistant-kubeconfig.yaml"
    login.write_text("apiVersion: v1\nkind: Config\n")
    monkeypatch.setenv("ASSISTANT_KUBECONFIG", str(login))
    seen = []
    monkeypatch.setattr(live.subprocess, "run",
                        lambda cmd, **kw: seen.append(cmd) or type("R", (), {"stdout": "{}"})())
    live.kubectl("get", "pods")
    assert seen[0][:2] == ["kubectl", f"--kubeconfig={login}"]
    assert not any(part.startswith("--as") or part.startswith("--context") for part in seen[0])


def test_previous_logs_only_from_pods_that_are_unhealthy_now(monkeypatch):
    """A pod that crashed this morning but is ready again must not crowd out the pod that is crashing now."""
    recovered = POD("frontend-74f-jj", last="Error", restarts=6)
    recovered["status"]["containerStatuses"][0]["ready"] = True
    pods = {"items": [recovered, POD("worker-597-dz", last="Error", restarts=4)]}
    calls = []

    def run(*args):
        calls.append(args)
        return "ValueError: invalid literal for int() with base 10: 'abc'\n" if args[0] == "logs" else json.dumps(pods)

    monkeypatch.setattr(live, "kubectl", run)
    assert live.get_previous_logs(live.get_pod_status()) == ["worker-597-dz: ValueError: invalid literal for int() with base 10: 'abc'"]
    assert not any("frontend-74f-jj" in c for c in calls)


def test_falls_back_to_current_logs_when_previous_logs_are_gone(monkeypatch):
    """kubectl can answer "unable to retrieve container logs" for the previous container: use the current one."""
    pods = {"items": [POD("worker-597-v9", last="Error", restarts=4)]}

    def run(*args):
        if args[0] == "logs" and "--previous" in args:
            return "unable to retrieve container logs for containerd://8cc5a20d\n"
        if args[0] == "logs":
            return "ValueError: invalid literal for int() with base 10: 'abc'\n"
        return json.dumps(pods)

    monkeypatch.setattr(live, "kubectl", run)
    assert live.get_previous_logs(live.get_pod_status()) == ["worker-597-v9: ValueError: invalid literal for int() with base 10: 'abc'"]


def test_logs_survive_pods_that_never_started(monkeypatch):
    """kubectl logs fails when one pod is stuck in ImagePullBackOff: keep the other pods' lines, do not crash."""
    import subprocess

    def run(*args):
        if args[0] == "logs":
            raise subprocess.CalledProcessError(1, "kubectl", output=LOGS,
                                                stderr='container "api" is waiting to start: trying and failing to pull image')
        return json.dumps(FAKE[(args[0], args[1])])

    monkeypatch.setattr(live, "kubectl", run)
    monkeypatch.setattr(live, "FALLBACKS", [])
    monkeypatch.delenv("ASSISTANT_PROM_URL", raising=False)
    monkeypatch.delenv("ASSISTANT_LOKI_URL", raising=False)
    assert len(live.get_logs()) == 2
    assert "never started" in live.FALLBACKS[0]
