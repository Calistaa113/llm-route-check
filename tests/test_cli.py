"""Tests run against a local mock gateway; no network or key needed."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from llm_route_check.cli import list_models, main, ping_model


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass

    def _send(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/models":
            self._send(200, {"data": [{"id": "good-model"}, {"id": "dead-model"}]})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if payload.get("model") == "good-model":
            self._send(
                200,
                {
                    "choices": [{"message": {"content": "OK"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 1},
                },
            )
        elif payload.get("model") == "empty-model":
            self._send(200, {"choices": [{"message": {"content": ""}}]})
        else:
            self._send(402, {"error": {"code": "payment_required"}})


@pytest.fixture(scope="module")
def base_url():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


def test_catalog_lists_models(base_url):
    result = list_models(base_url, None, timeout=5)
    assert result["status"] == 200
    assert result["models"] == ["good-model", "dead-model"]


def test_ping_ok(base_url):
    result = ping_model(base_url, None, "good-model", "hi", 16, timeout=5)
    assert result["ok"] is True
    assert result["reply_preview"] == "OK"


def test_catalog_presence_does_not_mean_callable(base_url):
    # dead-model is in the catalog but returns 402 when actually called.
    result = ping_model(base_url, None, "dead-model", "hi", 16, timeout=5)
    assert result["ok"] is False
    assert result["status"] == 402


def test_empty_content_is_not_ok(base_url):
    result = ping_model(base_url, None, "empty-model", "hi", 16, timeout=5)
    assert result["ok"] is False
    assert "empty content" in result["error"]


def test_main_exit_codes(base_url, capsys):
    assert main(["--base-url", base_url, "--model", "good-model"]) == 0
    assert main(["--base-url", base_url, "--model", "dead-model"]) == 1
    assert main(["--base-url", base_url]) == 0
    capsys.readouterr()


def test_anthropic_ping(base_url, monkeypatch):
    # The mock only implements OpenAI shapes; point the Anthropic ping at
    # it to prove the request is built and failures are reported, then
    # verify parsing against a dedicated handler below.
    from llm_route_check.cli import ping_model_anthropic

    result = ping_model_anthropic(base_url, None, "good-model", "hi", 16, timeout=5)
    assert result["status"] in (200, 402, 404)


class AnthropicHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        assert self.headers.get("anthropic-version") == "2023-06-01"
        body = json.dumps({
            "content": [{"type": "text", "text": "OK"}],
            "usage": {"input_tokens": 5, "output_tokens": 1},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_anthropic_messages_shape():
    from llm_route_check.cli import ping_model_anthropic

    server = HTTPServer(("127.0.0.1", 0), AnthropicHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1"
        result = ping_model_anthropic(url, "k", "some-model", "hi", 16, timeout=5)
        assert result["ok"] is True
        assert result["reply_preview"] == "OK"
    finally:
        server.shutdown()


def test_config_file(base_url, tmp_path, capsys):
    config = tmp_path / "routes.json"
    config.write_text(json.dumps({"routes": [
        {"name": "mock", "base_url": base_url, "models": ["good-model"]},
        {"name": "mock2", "base_url": base_url, "models": ["dead-model"]},
    ]}))
    assert main(["--config", str(config)]) == 1  # one route fails
    out = capsys.readouterr().out
    assert "== mock (openai) ==" in out
    assert "== mock2 (openai) ==" in out
