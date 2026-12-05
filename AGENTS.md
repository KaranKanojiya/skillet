# AGENTS.md: Skillet

Context for AI coding agents (Cursor, Claude Code, Codex and others) working in this repo. Humans start at [README.md](README.md).

## What this project is

Skillet implements the **MCP Skills extension (SEP-2640)** on MCP revision **2026-07-28**: servers publish *skills* (folders with a `SKILL.md` playbook and supporting files) next to their tools, and AI apps load them only when needed. Skills are text from someone else that goes straight into a model's context, so Skillet's focus is the **host side**: checking every skill before the model sees it.

It has four parts:

| Part | Where | What it does |
|---|---|---|
| Skills server, Python | `python/skillet/server.py` | publishes every folder under `skills/` with a complete SHA-256 manifest, on the official `mcp` SDK 2.3.0 |
| Skills server, Java | `java/` (Spring Boot 4.1, Java 21) | the same server written against the wire protocol directly (the Java SDK can't register extension methods yet) |
| Host loader | `python/skillet/host/` | the gatekeeper inside the AI app: validates listings, binds approvals to exact content, verifies every byte, wraps text with its origin, refuses anything that doesn't check out |
| Malicious server | `python/skillet/evil_server.py` + `evil-skills/` | 14 attack cases, each with a test proving the host stops it |

Plus `skillet chat` (a small AI app over the host) and `skillet console` (a local web console). No database, no Docker, no cloud account. The Kafka cluster the tools talk to is simulated from `fixtures/kafka-sim.json`, so runs are repeatable. All data is synthetic.

## How a request flows

1. `skillet chat` (or the console) starts the servers listed in `skillet.yaml` as **stdio subprocesses**: `kafka` (Python), `kafka-java` (Java, needs `make java`), `evil` (attack cases).
2. The host calls `server/discover`, then `skills/list` on each server. `SkillHost` validates every entry with `spec.parse_entry` (the same function the server uses), so bad entries (path escapes, name mismatches, oversized or missing manifests, dynamic skills) are **rejected before any file is read**, with a reason code.
3. The model (Ollama `qwen3:4b-instruct`, any OpenAI-compatible API, or the **scripted** offline model) sees accepted skills and asks for them through the host's tools: `read_skill`, `read_skill_file`, and the servers' own tools prefixed with the server name (for example `kafka__get_consumer_lag`). The model never talks to a server directly.
4. Loading a skill needs approval bound to its exact content (or `--yes-skills`). The host reads the file, checks it against the SHA-256 manifest (one `skills/get` refresh on mismatch), checks listing frontmatter against file frontmatter, runs a pattern guardrail (prompt injection, hidden Unicode), and wraps the text as `<mcp-skill server=... uri=... trust="untrusted">`.
5. Tool calls need confirmation unless the server declares them read-only. A host-side list can add confirmation but never remove it. Scripts shipped in skills are returned as text and never executed. `allowed-tools` in frontmatter is ignored and reported.
6. Structured telemetry events record decisions and reasons, never skill content.

## Repository map

```text
skills/                    sample skills: kafka-lag-triage, incident-summary
evil-skills/               catalog.yaml (expected result per attack) + files for the malicious server
fixtures/kafka-sim.json    simulated Kafka cluster shared by both servers
python/skillet/
  spec.py                  SEP-2640 constants and entry validation, shared by server and host
  catalog.py               folder → skills with complete manifests
  frontmatter.py           SKILL.md frontmatter parsing
  server.py                SkillsExtension on the official SDK + CLI entry
  evil_server.py           dishonest server for tests and demos
  kafka_sim.py             simulated Kafka tools
  host/                    connection, loader (SkillHost), guard, tools (router), llm, agent loop, config, events
  console/                 Starlette app + SSE, session (connections, approvals, attack lab), static page
  cli.py                   skillet inspect | load | chat | console
python/tests/              pytest: spec, catalog, guardrail, all attacks over MCP, scripted chat, console
java/src/main/java/dev/skillet/server/   SkillCatalog, McpHandler, StdioServer, KafkaSimulator, Frontmatter, Json
conformance/               one suite run against the Python and Java servers as real subprocesses, plus parity checks
skillet.yaml               which servers the host can start
docs/                      CONCEPTS, SETUP, WALKTHROUGH, CONSOLE, REFERENCE, ARCHITECTURE, SECURITY, GLOSSARY
scripts/doctor.sh          prerequisite checker
```

## Commands

Everything goes through the Makefile (`make help` lists targets).

```bash
make doctor        # prerequisites and how to fix them
make setup         # python/.venv with Skillet (editable) + test tools; needs Python 3.11+
make demo          # full walkthrough with the scripted model: no LLM, no network
make attacks       # what the host accepts and rejects from the malicious server
make console       # web console on http://localhost:8765 (binds 127.0.0.1 only)
make demo-live     # the same question answered by qwen3:4b-instruct through Ollama
make java          # build java/target/skillet-server.jar (runs Java tests)
make test          # Python tests, Java tests, cross-server conformance
make clean         # remove build outputs (keeps the virtualenv)
```

Direct CLI: `python/.venv/bin/skillet --servers kafka,evil inspect`, `skillet chat --llm scripted --yes-skills --ask "..."`. Model settings: `SKILLET_MODEL`, `OLLAMA_HOST`, `SKILLET_BASE_URL` + `SKILLET_API_KEY` for OpenAI-compatible APIs.

CI (`.github/workflows/ci.yml`): Java build and tests, Python unit and attack tests, conformance against both servers, and the offline demo.

## Rules for changes

- **Server and host share one definition of "valid".** Validation lives in `spec.py`; change it there, never in only one side.
- **Python and Java servers must give identical answers.** Any change to listing, manifests, errors or tool output goes into both servers, and `make conformance` must pass (it compares catalogs and tool results byte for byte, including error wording).
- **New attack cases** go into `evil-skills/catalog.yaml` with their expected result, plus files under `evil-skills/files/`. The tests and the console's attack lab both read the expected results from that file.
- **The guardrail is a tripwire, not the defence.** Don't weaken the structural defences (origin tags, manifest-bound reads, ignored permission fields, no script execution, confirmed destructive tools) in favour of more regexes.
- **Never execute skill content.** Scripts in skills are returned as labelled text only.
- **No generic `read_resource` tool.** Reads stay bound to a skill's origin server.
- **No secrets in code.** API keys come from environment variables. The console loads no external scripts.
- **Synthetic data only.** No real company names, hosts, tickets or credentials in skills, fixtures or docs.
- Keep docs in step: CLI and settings in `docs/REFERENCE.md`, security requirement → code → test mapping in `docs/SECURITY.md`, console flows in `docs/CONSOLE.md`.
- Mermaid in docs: short ids with quoted labels, no reserved words as node ids, no `;` in sequence-diagram messages.

## Gotchas

- The scripted model is not a mock: it drives the real host, router and servers, so `make demo` and CI exercise everything except the LLM.
- The Java server shows as unavailable in the console until `make java` has built the jar.
- The plain `qwen3:4b` Ollama tag is a thinking-only build (much slower); the default is `qwen3:4b-instruct`.
- The verified cache is in memory only, on purpose.
- Dynamic skills (no digest) are declined unless `--allow-dynamic` is passed.

## Read more

| Topic | File |
|---|---|
| MCP, hosts, clients, servers and skills from scratch | [docs/CONCEPTS.md](docs/CONCEPTS.md) |
| Install, corporate proxy and mirrors, model choice per Mac memory | [docs/SETUP.md](docs/SETUP.md) |
| One request through every hop with real JSON | [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) |
| Web console step by step | [docs/CONSOLE.md](docs/CONSOLE.md) |
| Commands, settings, reason codes | [docs/REFERENCE.md](docs/REFERENCE.md) |
| Components and why the Java server is built this way | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Every SEP-2640 security requirement mapped to code and test | [docs/SECURITY.md](docs/SECURITY.md) |
| Terms | [docs/GLOSSARY.md](docs/GLOSSARY.md) |
