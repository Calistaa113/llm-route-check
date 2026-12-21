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
