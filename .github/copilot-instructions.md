# Copilot instructions: Skillet

Full project context (request flow, repository map, commands, gotchas) is in [AGENTS.md](../AGENTS.md) at the repository root. Read it before larger changes.

Skillet implements the MCP Skills extension (SEP-2640) on MCP revision 2026-07-28: a skills server written twice (Python in `python/skillet/server.py`, Java 21 Spring Boot in `java/`), a host-side loader that checks every skill before the model sees it (`python/skillet/host/`), a malicious server with 14 attack cases (`evil-skills/`), `skillet chat` and a local web console. No database or Docker; Kafka is simulated from `fixtures/kafka-sim.json`.

Build and test: `make setup`, `make test` (Python tests, Java tests, cross-server conformance), `make demo` (offline, scripted model), `make attacks`.

Rules to follow and to check in reviews:

- Validation lives in `python/skillet/spec.py` and is shared by server and host; never change it on one side only.
- The Python and Java servers must give identical answers; `make conformance` compares them byte for byte, including error wording.
- New attack cases go into `evil-skills/catalog.yaml` with their expected result; tests and the console read it from there.
- Never execute skill content; scripts are returned as labelled text only. No generic `read_resource` tool.
- Tools need confirmation unless the server declares them read-only; host-side lists may add confirmation, never remove it.
- The regex guardrail is a tripwire, not the defence; don't weaken the structural checks (manifests, origin tags, content-bound approvals).
- All data is synthetic; no secrets in code (API keys from environment variables); the console loads no external scripts.
- Validate external input, escape output, use HTTPS for remote calls, no `eval`/`exec`/`pickle`.
- Keep `docs/` (especially `docs/SECURITY.md` and `docs/REFERENCE.md`) and `AGENTS.md` in step with behaviour changes.
