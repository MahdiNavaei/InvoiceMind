import json

import httpx
import pytest

from app.services.local_inference import LocalInferenceError, invoke_local_invoice_model


class StreamResponse:
    def __init__(self, body, *, status=200):
        self.body = body
        self.headers = {"content-length": str(len(body))}
        self.status = status
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def raise_for_status(self):
        if self.status >= 400: raise httpx.HTTPStatusError("bad", request=httpx.Request("POST", "http://localhost"), response=httpx.Response(self.status))
    def iter_bytes(self): yield self.body


class ClientStub:
    def __init__(self, body, seen):
        self.body, self.seen = body, seen
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def stream(self, method, url, **kwargs):
        self.seen.update(method=method, url=url, payload=kwargs["json"])
        return StreamResponse(self.body)


def invoke(monkeypatch, body, *, model="qwen-local", cap=1000):
    seen = {}
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: (seen.update(client=kwargs) or ClientStub(body, seen)))
    result = invoke_local_invoice_model(provider="ollama", base_url="http://127.0.0.1:11434",
        model=model, pages=[{"page":1,"text":"Total: 1.00 USD"}], timeout_seconds=4,
        max_input_chars=1000, max_response_bytes=cap)
    return result, seen


def test_model_request_is_loopback_and_uses_strict_json_schema(monkeypatch):
    body = json.dumps({"model":"qwen-local","done":True,"response":'{"vendor_name": null}'}).encode()
    (result, details), seen = invoke(monkeypatch, body)
    assert result == {"vendor_name": None}
    assert details["model"] == "qwen-local"
    assert seen["url"] == "http://127.0.0.1:11434/api/generate"
    assert seen["client"]["trust_env"] is False
    assert seen["client"]["follow_redirects"] is False
    assert seen["payload"]["format"]["additionalProperties"] is False
    assert seen["payload"]["stream"] is False


@pytest.mark.parametrize("url", ["https://example.com", "http://user@localhost:11434", "http://localhost:11434?x=1"])
def test_non_local_model_endpoints_are_rejected_without_request(url):
    with pytest.raises(LocalInferenceError, match="endpoint_must_be_local_loopback"):
        invoke_local_invoice_model(provider="ollama",base_url=url,model="local",
            pages=[{"page":1,"text":"Total: 1"}],timeout_seconds=1,max_input_chars=1000,max_response_bytes=1000)


def test_model_output_must_be_valid_json(monkeypatch):
    body = json.dumps({"model":"local","done":True,"response":"not json"}).encode()
    with pytest.raises(LocalInferenceError, match="response_not_json"):
        invoke(monkeypatch, body, model="local")


def test_model_response_is_size_capped(monkeypatch):
    body = json.dumps({"model":"local","done":True,"response":"x" * 200}).encode()
    with pytest.raises(LocalInferenceError, match="response_too_large"):
        invoke(monkeypatch, body, model="local", cap=50)


def test_model_must_finish_and_match_requested_identity(monkeypatch):
    for response, reason in [
        ({"model":"local","done":False,"response":"{}"}, "response_incomplete"),
        ({"model":"other","done":True,"response":"{}"}, "identity_mismatch"),
    ]:
        with pytest.raises(LocalInferenceError, match=reason):
            invoke(monkeypatch, json.dumps(response).encode(), model="local")
