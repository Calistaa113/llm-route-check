# llm-route-check

Verify that an OpenAI-compatible LLM endpoint **actually answers** — not
just that it lists models.

A model appearing in `GET /v1/models` proves nothing. In practice,
gateways list models that return `402` (no credit), `403` (blocked),
`429` (queue full), `503` (upstream down), or `200` with empty content
because a reasoning model burned the whole token budget thinking.
`llm-route-check` sends one tiny real chat completion per model and
reports the measured result.

Zero dependencies: Python 3.10+ standard library only. Your API key is
read from an environment variable, never from the command line, and is
never printed.

## Install

```bash
pip install llm-route-check        # once published to PyPI
# or run from a clone:
git clone https://github.com/Calistaa113/llm-route-check
cd llm-route-check
pip install -e .
```

## Usage

List the catalog only:

```bash
export LLM_API_KEY="your-key"
llm-route-check --base-url https://api.example.com/v1
```

Ping specific models with a real chat call (repeat `--model`):

```bash
llm-route-check --base-url https://api.example.com/v1 \
  --model some-model --model another-model
```

Example output:

```text
catalog: HTTP 200 in 0.841s, 1 model(s)
  - deepseek-v4.1-flash
[OK ] deepseek-v4.1-flash: HTTP 200 in 3.08s -> 'OK'
[FAIL] glm-5.4: HTTP 400 in 1.218s
       {"code":"model_not_supported","message":"Only deepseek-v4.1-flash is supported in the MVP"}
```

Machine-readable output and CI-friendly exit codes
(`0` = every pinged model answered, `1` = at least one failed):

```bash
llm-route-check --base-url https://api.example.com/v1 \
  --model some-model --json
```

Options: `--prompt`, `--max-tokens` (default 512; raise it for reasoning
models), `--timeout`, `--api-key-env` (default `LLM_API_KEY`).

## Why

This tool exists because maintaining many model gateways taught one
lesson repeatedly: **catalog presence never proves a model is callable
or free.** Every route in our stack is verified with a real chat call
before it is trusted, and this is that check, packaged.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests run against a local mock gateway — no network, no API key.

## License

MIT. See [LICENSE](LICENSE).
