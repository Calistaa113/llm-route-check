# Contributing

Issues and pull requests are welcome.

- Keep the zero-dependency rule: standard library only at runtime.
- Never accept an API key on the command line or print one in output.
- Add a test against the local mock gateway for every behavior change;
  tests must not need network access or a real key.
- Run `pytest` before opening a pull request.

Good first contributions: support for Anthropic-format `/v1/messages`
endpoints, a `--repeat` latency mode, and provider quirks documented
from real checks (status codes, empty-content reasoning models, and so
on).
