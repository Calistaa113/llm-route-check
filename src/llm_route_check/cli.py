"""Check whether an OpenAI-compatible LLM endpoint really works.

A model appearing in ``GET /v1/models`` does not prove it is callable,
free, or even alive. This tool was born from maintaining a dozen model
gateways where catalogs routinely lied: models listed but returning
402 (no credit), 403 (blocked), 429 (queue full) or 503 (upstream down).

``llm-route-check`` sends one tiny real chat completion per model and
reports the measured result: HTTP status, latency, reply preview and
token usage. No dependencies beyond the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_PROMPT = "Reply with exactly: OK"


def _request(url: str, api_key: str | None, payload: dict | None, timeout: float):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "llm-route-check/0.1.0")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, time.monotonic() - started, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        return exc.code, time.monotonic() - started, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, time.monotonic() - started, f"{type(exc).__name__}: {exc}"


def list_models(base_url: str, api_key: str | None, timeout: float) -> dict:
    status, elapsed, body = _request(
        base_url.rstrip("/") + "/models", api_key, None, timeout
    )
    result = {"status": status, "elapsed_s": round(elapsed, 3), "models": []}
    if status == 200:
        try:
            data = json.loads(body)
            result["models"] = [m.get("id") for m in data.get("data", [])]
        except json.JSONDecodeError:
            result["error"] = "models response was not valid JSON"
    else:
        result["error"] = body[:300]
    return result


def ping_model(
    base_url: str,
    api_key: str | None,
    model: str,
    prompt: str,
    max_tokens: int,
    timeout: float,
) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
    }
    status, elapsed, body = _request(
        base_url.rstrip("/") + "/chat/completions", api_key, payload, timeout
    )
    result = {
        "model": model,
        "status": status,
        "elapsed_s": round(elapsed, 3),
        "ok": False,
    }
    if status == 200:
        try:
            data = json.loads(body)
            message = data["choices"][0]["message"]
            content = message.get("content") or ""
            result["ok"] = bool(content.strip())
            result["reply_preview"] = content.strip()[:120]
            result["usage"] = data.get("usage")
            if not result["ok"]:
                result["error"] = (
                    "HTTP 200 but empty content "
                    "(reasoning models may need a larger --max-tokens)"
                )
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            result["error"] = "chat response did not match the OpenAI shape"
    else:
        result["error"] = body[:300]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="llm-route-check",
        description=(
            "Verify OpenAI-compatible LLM routes with a real chat call. "
            "A catalog listing never proves a model is callable."
        ),
    )
    parser.add_argument(
        "--base-url",
        required=True,
        help="API base URL, e.g. https://api.example.com/v1",
    )
    parser.add_argument(
        "--api-key-env",
        default="LLM_API_KEY",
        help="Environment variable holding the API key (default: LLM_API_KEY). "
        "The key is never taken from the command line.",
    )
    parser.add_argument(
        "--model",
        action="append",
        default=[],
        help="Model id to ping. Repeat for several models. "
        "Omit to only list the catalog.",
    )
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--json", action="store_true", help="Emit JSON only.")
    args = parser.parse_args(argv)

    api_key = os.environ.get(args.api_key_env) or None
    report: dict = {"base_url": args.base_url}
    report["catalog"] = list_models(args.base_url, api_key, args.timeout)
    report["pings"] = [
        ping_model(
            args.base_url, api_key, model, args.prompt, args.max_tokens, args.timeout
        )
        for model in args.model
    ]

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        catalog = report["catalog"]
        print(
            f"catalog: HTTP {catalog['status']} in {catalog['elapsed_s']}s, "
            f"{len(catalog['models'])} model(s)"
        )
        for model_id in catalog["models"]:
            print(f"  - {model_id}")
        if catalog.get("error"):
            print(f"  error: {catalog['error']}")
        for ping in report["pings"]:
            mark = "OK " if ping["ok"] else "FAIL"
            line = (
                f"[{mark}] {ping['model']}: HTTP {ping['status']} "
                f"in {ping['elapsed_s']}s"
            )
            if ping.get("reply_preview"):
                line += f" -> {ping['reply_preview']!r}"
            print(line)
            if ping.get("error"):
                print(f"       {ping['error']}")

    if args.model:
        return 0 if all(p["ok"] for p in report["pings"]) else 1
    return 0 if report["catalog"]["status"] == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
