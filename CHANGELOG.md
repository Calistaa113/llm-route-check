# Changelog

## 0.2.0 — 2026-12-21

- Anthropic-format endpoints: `--format anthropic` pings `/v1/messages`
  with `x-api-key` + `anthropic-version` headers.
- Multi-provider runs: `--config routes.json` checks every route in one
  invocation, with per-route name, key env var, format and models.
- 8 tests (mock OpenAI + Anthropic gateways, config runs).

## 0.1.0 — 2026-12-21

- First release: catalog listing plus real-chat ping for
  OpenAI-compatible endpoints, JSON output, CI-friendly exit codes.
