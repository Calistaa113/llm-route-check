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


def _request(url, api_key, payload, timeout, headers=None, bearer=True):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "llm-route-check/0.2.0")
    if api_key and bearer:
        req.add_header("Authorization", f"Bearer {api_key}")
    for name, value in (headers or {}).items():
        req.add_header(name, value)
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


def _anthropic_headers(api_key):
    headers = {"anthropic-version": "2023-06-01"}
    if api_key:
        headers["x-api-key"] = api_key
    return headers


def list_models_anthropic(base_url, api_key, timeout):
    status, elapsed, body = _request(
        base_url.rstrip("/") + "/models", api_key, None, timeout,
        headers=_anthropic_headers(api_key), bearer=False,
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


def ping_model_anthropic(base_url, api_key, model, prompt, max_tokens, timeout):
    """Ping an Anthropic-format /messages endpoint (some gateways only
    serve chat there; their OpenAI surface may be blocked or absent)."""
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    status, elapsed, body = _request(
        base_url.rstrip("/") + "/messages", api_key, payload, timeout,
        headers=_anthropic_headers(api_key), bearer=False,
    )
    result = {"model": model, "status": status,
              "elapsed_s": round(elapsed, 3), "ok": False}
    if status == 200:
        try:
            data = json.loads(body)
            text = "".join(
                block.get("text", "")
                for block in data.get("content", [])
                if block.get("type") == "text"
            )
            result["ok"] = bool(text.strip())
            result["reply_preview"] = text.strip()[:120]
            result["usage"] = data.get("usage")
            if not result["ok"]:
                result["error"] = "HTTP 200 but no text content block"
        except (json.JSONDecodeError, AttributeError, TypeError):
            result["error"] = "messages response did not match the Anthropic shape"
    else:
        result["error"] = body[:300]
    return result


def check_route(base_url, api_key, models, fmt, prompt, max_tokens, timeout):
    if fmt == "anthropic":
        catalog = list_models_anthropic(base_url, api_key, timeout)
        pings = [ping_model_anthropic(base_url, api_key, m, prompt,
                                      max_tokens, timeout) for m in models]
    else:
        catalog = list_models(base_url, api_key, timeout)
        pings = [ping_model(base_url, api_key, m, prompt,
                            max_tokens, timeout) for m in models]
    return {"base_url": base_url, "format": fmt,
            "catalog": catalog, "pings": pings}


def load_config(path):
    """Config: {"routes": [{"name", "base_url", "api_key_env",
    "format": "openai"|"anthropic", "models": [...]}]}"""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    routes = data.get("routes")
    if not isinstance(routes, list) or not routes:
        raise ValueError("config must contain a non-empty 'routes' list")
    for route in routes:
        if not route.get("base_url"):
            raise ValueError("every route needs a base_url")
        if route.get("format", "openai") not in ("openai", "anthropic"):
            raise ValueError(f"unknown format: {route.get('format')!r}")
    return routes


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
        help="API base URL, e.g. https://api.example.com/v1 "
        "(not needed with --config)",
    )
    parser.add_argument(
        "--format",
        choices=["openai", "anthropic"],
        default="openai",
        help="Wire format: OpenAI /chat/completions (default) or "
        "Anthropic /messages.",
    )
    parser.add_argument(
        "--config",
        help="JSON file with a 'routes' list to check many providers "
        "in one run. Each route: name, base_url, api_key_env, "
        "format, models.",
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

    if args.config:
        try:
            routes = load_config(args.config)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            parser.error(f"bad config: {exc}")
    elif args.base_url:
        routes = [{
            "name": args.base_url,
            "base_url": args.base_url,
            "api_key_env": args.api_key_env,
            "format": args.format,
            "models": args.model,
        }]
    else:
        parser.error("either --base-url or --config is required")

    reports = []
    for route in routes:
        api_key = os.environ.get(route.get("api_key_env") or "LLM_API_KEY") or None
        report = check_route(
            route["base_url"], api_key, route.get("models") or [],
            route.get("format", "openai"), args.prompt,
            args.max_tokens, args.timeout,
        )
        report["name"] = route.get("name") or route["base_url"]
        reports.append(report)

    if args.json:
        print(json.dumps(reports if args.config else reports[0], indent=2))
    else:
        for report in reports:
            if args.config:
                print(f"== {report['name']} ({report['format']}) ==")
            catalog = report["catalog"]
            print(
                f"catalog: HTTP {catalog['status']} in "
                f"{catalog['elapsed_s']}s, {len(catalog['models'])} model(s)"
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

    pinged = [p for r in reports for p in r["pings"]]
    if pinged:
        return 0 if all(p["ok"] for p in pinged) else 1
    return 0 if all(r["catalog"]["status"] == 200 for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
