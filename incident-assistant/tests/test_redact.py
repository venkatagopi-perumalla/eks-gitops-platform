"""Secrets must be removed before the model sees the evidence."""
import asyncio
import json

import assistant.graph as graph_module
from assistant.evidence import load_bundle
from assistant.models import fake_model
from assistant.redact import redact_text


def test_common_secrets_are_removed():
    text = ("password=hunter2 DB_PASSWORD: s3cret token=abc.def Bearer eyJhbGciOi.x.y "
            "key AKIAABCDEFGHIJKLMNOP mail gopi@example.com "
            "postgresql://shop:local-dev-only@postgres:5432/shop")
    cleaned, count = redact_text(text)
    for secret in ["hunter2", "s3cret", "abc.def", "eyJhbGciOi", "AKIAABCDEFGHIJKLMNOP", "gopi@example.com", "local-dev-only"]:
        assert secret not in cleaned
    assert count >= 7


def test_normal_evidence_is_left_alone():
    text = 'commit 90d63c5 api.failureRate: "0.3" "GET /orders HTTP/1.1" 500 api-664b8f548'
    assert redact_text(text) == (text, 0)


def test_the_model_never_sees_a_secret(monkeypatch):
    def leaky_bundle(folder):
        bundle = load_bundle(folder)
        bundle["logs"].append('2026-10-12T15:20:17Z api-664b8f548-a1 "GET /orders?password=hunter2 HTTP/1.1" 500')
        return bundle

    monkeypatch.setattr(graph_module, "load_bundle", leaky_bundle)
    answer = {"cause": "c", "confidence": "low", "evidence": [], "uncertain": ["u"], "next_checks": [], "recommendation": "r"}
    model = fake_model(answer)
    seen = []
    original = model.analyse
    model.analyse = lambda summary: seen.append(json.dumps(summary)) or original(summary)

    result = asyncio.run(graph_module.build_graph(model).ainvoke({"case_dir": "fixtures/rca-001-no-diff"}))
    assert "hunter2" not in seen[0]
    assert result["redactions"] >= 1


def test_quoted_secrets_and_secrets_in_keys_are_removed():
    from assistant.redact import redact

    data = {"logs": ['DB_PASSWORD: "hunter2"', "password='s3cret' token=\"abc.def\""],
            "routes": {"/orders?password=hunter2&page=2": {"requests": 1}}}
    clean, count = redact(data)
    text = json.dumps(clean)
    for secret in ["hunter2", "s3cret", "abc.def"]:
        assert secret not in text
    assert clean["logs"][0] == "DB_PASSWORD: [REDACTED]"
    assert "/orders?password=[REDACTED]&page=2" in clean["routes"]
    assert count == 4   