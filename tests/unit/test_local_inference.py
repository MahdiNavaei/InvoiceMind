import json

import httpx
import pytest

from app.services.local_inference import LocalInferenceError, invoke_local_invoice_model


def test_model_request_is_loopback_and_uses_strict_json_schema(monkeypatch):
    seen = {}

    def fake_post(url, *, json, timeout, follow_redirects):
        seen.update(url=url, payload=json, timeout=timeout, redirects=follow_redirects)
        return httpx.Response(
            200,
            json={"model": "test-local-model", "done": True, "response": '{"vendor_name": null}'},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result, details = invoke_local_invoice_model(
        provider="ollama",
        base_url="http://127.0.0.1:11434",
        model="qwen-local",
        pages=[{"page": 1, "text": "Total: 1.00 USD"}],
        timeout_seconds=4,
        max_input_chars=1000,
    )
    assert result == {"vendor_name": None}
    assert details["model"] == "test-local-model"
    assert seen["url"] == "http://127.0.0.1:11434/api/generate"
    assert seen["timeout"] == 4
    assert seen["redirects"] is False
    assert seen["payload"]["format"]["additionalProperties"] is False
    assert seen["payload"]["stream"] is False


@pytest.mark.parametrize("url", ["https://example.com", "http://user@localhost:11434", "http://localhost:11434?x=1"])
def test_non_local_model_endpoints_are_rejected_without_request(url):
    with pytest.raises(LocalInferenceError, match="endpoint_must_be_local_loopback"):
        invoke_local_invoice_model(
            provider="ollama",
            base_url=url,
            model="local",
            pages=[{"page": 1, "text": "Total: 1"}],
            timeout_seconds=1,
            max_input_chars=1000,
        )


def test_model_output_must_be_valid_json(monkeypatch):
    def fake_post(url, **kwargs):
        return httpx.Response(
            200,
            json={"model": "local", "done": True, "response": "not json"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(LocalInferenceError, match="response_not_json"):
        invoke_local_invoice_model(
            provider="ollama",
            base_url="http://localhost:11434",
            model="local",
            pages=[{"page": 1, "text": "Total: 1"}],
            timeout_seconds=1,
            max_input_chars=1000,
        )
