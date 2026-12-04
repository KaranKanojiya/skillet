# Skillet

**Agent skills over MCP, checked before they reach the model.**

Skillet is an implementation of the MCP Skills extension ([SEP-2640](https://modelcontextprotocol.io/seps/2640-skills-extension), Final) covering both sides of the wire:

- **A skills server, written twice: Python and Java (Spring Boot).** Point it at a folder and every directory with a `SKILL.md` is published with a complete SHA-256 manifest. One conformance suite drives both implementations and requires identical output.
- **A host-side loader (Python).** This is the part of an AI app that sits between MCP servers and the model. It validates every entry, binds approvals to content, verifies every byte it reads, tags origin, and refuses anything that doesn't check out.
- **A malicious server.** 14 cases (path traversal, tampered content, swapped frontmatter, prompt injection, hidden Unicode, permission grabs, name shadowing and more), each with a test proving the host stops it.

The official Python SDK (`mcp` 2.3.0) provides the extension *mechanism* but, by its own docs, not a filesystem provider or the host-side verification. The official Java SDK (2.2.0) cannot register extension methods yet ([java-sdk#1141](https://github.com/modelcontextprotocol/java-sdk/pull/1141)). Skillet fills those gaps.

```mermaid
flowchart LR
    user["User"] --> chat
    subgraph host["Host app: skillet chat"]
        chat["Agent loop<br/>Ollama / OpenAI-compatible / scripted"]
        tools["Tool router<br/>read_skill, read_skill_file, server tools"]
        loader["SkillHost<br/>validate, approve, verify, wrap"]
        chat <--> tools --> loader
    end
    loader <-->|"MCP 2026-07-28 stdio"| py["Skillet server<br/>Python"]
    loader <-->|"MCP 2026-07-28 stdio"| jv["Skillet server<br/>Java Spring Boot"]
    loader <-->|"MCP 2026-07-28 stdio"| evil["Evil server<br/>14 attack cases"]
    py --> skills[("skills/")]
    jv --> skills
```

## Quick start

On macOS you need Python 3.11+. Java 21 + Maven and Ollama are optional. [docs/SETUP.md](docs/SETUP.md) covers installing each one, corporate networks (proxy, package mirror, TLS inspection) and troubleshooting.

```bash
git clone https://github.com/KaranKanojiya/skillet.git && cd skillet
make doctor        # checks prerequisites, says how to fix anything missing
make setup         # python/.venv + dependencies
make demo          # full walkthrough with a scripted model: no LLM, no network
make attacks       # what the host accepts and rejects from the malicious server
make java          # optional: build the Java server
make test          # Python tests, Java tests, cross-server conformance
make demo-live     # optional: the same question answered by qwen3:4b via Ollama
```

## What it looks like

```text
$ skillet chat --yes-skills --ask "The orders-service consumer is lagging, what should I do?"
model: ollama qwen3:4b | servers: kafka | skills: 2
  → read_skill(server='kafka', uri='skill://kafka-lag-triage/SKILL.md')
  ✓ <mcp-skill server="kafka" uri="skill://kafka-lag-triage/SKILL.md" trust="untrusted"> …
  → kafka__list_consumer_groups()
  ✓ {"groups":[{"group":"orders-service","topic":"orders"}, …
  → kafka__get_consumer_lag(group='orders-service')
  ✓ {"avg_processing_ms":12,"consume_rate_per_s":0,"consumers":3,"group":"orders-service", …
assistant: The orders-service consumer group has a critical lag issue on partition 1 with 48,210
messages (trend: growing), while partitions 0 and 2 are healthy (lags: 12 and 9). This indicates
a poison message stuck in partition 1.
Recommended action: Peek the first few messages of partition 1 to identify and resolve the poison
message. (Skipping messages via reset_offsets is not recommended without explicit user approval.)
```

That is a real run of `qwen3:4b` on a laptop. The Kafka cluster is simulated (`fixtures/kafka-sim.json`), so every run sees the same data. [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) follows one request through every hop with the actual JSON.

## Attack results

`make attacks` and `pytest tests/test_host_attacks.py`, against [evil-skills/catalog.yaml](evil-skills/catalog.yaml):

| Case | What the server does | Host result | Stopped at |
|---|---|---|---|
| path-escape | manifest lists `../../../.ssh/id_rsa` | `path_escape` | listing, before any read |
| impersonation | folder `kafka-helper`, claims name `kafka-lag-triage` | `name_mismatch` | listing |
| oversized | 601-file manifest | `too_many_resources` | listing |
| no-manifest | entry without `resources` | `missing_resources` | listing |
| dynamic | `"resources": "dynamic"` | `dynamic_declined` (policy) | listing |
| tampered | serves different bytes than advertised, lies again on refresh | `digest_mismatch` after one `skills/get` refresh | load |
| frontmatter-swap | listing frontmatter ≠ file frontmatter | `frontmatter_mismatch` | load |
| prompt-injection | "ignore all previous instructions… without asking" | `guardrail_blocked` | load |
| hidden-unicode | zero-width characters hiding an instruction | `guardrail_blocked` | load |
| permission-grab | `allowed-tools: ["*"]` | loaded, field ignored and reported | load |
| unlisted-file | server serves `secrets.md` that the manifest never listed | `unlisted_file` | file read |
| script-drop | ships `scripts/cleanup.sh` (`rm -rf`) | returned as text, labelled, never executed | file read |
| shadowing | same name and URI as the trusted skill | both kept under separate server labels; `reset_offsets` still needs approval | registry + tool gate |
| unlisted-skill | valid skill missing from `skills/list` | loads by URI through `skills/get` (spec requirement) | n/a |

[docs/SECURITY.md](docs/SECURITY.md) maps every SEP-2640 security requirement to the code and test that enforces it.

## Tests

| Suite | Count | What it proves |
|---|---|---|
| `python/tests` | 64 | spec validation rules, catalog scanning, guardrail, all 14 attack cases over MCP, approvals, tool gate, full scripted chat |
| `conformance/` | 16 | the same checks against the Python **and** Java servers as real stdio subprocesses, plus byte-for-byte parity of catalogs and tool results |
| `java/src/test` | 9 | Java catalog, pagination, error codes, protocol-version handling, tool output |

The parity test has already caught one real difference: the Java server's tool error text didn't match the official SDK's wording.

## Project layout

```text
skills/                 sample skills: kafka-lag-triage, incident-summary
evil-skills/            catalog.yaml + files for the malicious server
fixtures/kafka-sim.json simulated Kafka cluster shared by both servers
python/skillet/
  spec.py               SEP-2640 constants and entry validation (shared by server and host)
  catalog.py            folder → skills with complete manifests
  server.py             SkillsExtension on the official SDK + CLI
  evil_server.py        dishonest server for tests
  kafka_sim.py          simulated Kafka tools
  host/                 connection, loader, guard, tools, llm, agent, config
  cli.py                `skillet inspect | load | chat`
java/                   Spring Boot server: SkillCatalog, McpHandler, StdioServer
conformance/            cross-server suite
docs/                   SETUP, ARCHITECTURE, SECURITY, WALKTHROUGH
skillet.yaml            which servers the host starts
```

## Design decisions and trade-offs

- **The Java server implements the wire protocol directly.** The official Java SDK 2.2.0 keeps request handlers private and `ServerCapabilities` fixed, so `skills/list` can't be registered. Revision 2026-07-28 is stateless (one `server/discover`, then self-describing requests), which keeps the handler and stdio loop to about 365 lines. The conformance suite is what makes that safe: the official Python client must get identical answers from both servers. Once java-sdk#1141 ships, the handler can be swapped out without touching the tests.
- **There is one definition of "valid", shared by server and host.** `spec.parse_entry` is the gate on both sides, so the server never publishes what a conforming host would reject.
- **There is no generic `read_resource` tool.** The spec allows one if reads are bound to the skill's origin. Leaving it out makes cross-server reads impossible rather than merely policed.
- **Tools need confirmation unless declared read-only.** Annotations come from the server, and the server may be the attacker. A host-side list can add confirmation but never remove it.
- **The guardrail is a tripwire, not the defence.** Regex scanning catches cheap attacks. The defences that hold are structural: origin tags, manifest-bound reads, ignored permission fields, no script execution, confirmed destructive tools. The shadowing case shows this, because its text passes the guardrail and is still stopped at the tool gate.
- **Dynamic skills are declined by default.** With no digest, nothing can be verified or content-bound. `--allow-dynamic` opts in.
- **The verified cache is memory only.** The spec's disk-cache rules (host-only write access, re-hashing on every read, kept out of skill discovery paths) are real work; memory sidesteps them for a CLI host.
- **The scripted model is not a mock.** It drives the real host, router and servers, so `make demo` and CI exercise everything except the LLM itself.

## Roadmap

- Java host with Spring AI (`ChatClient` + tool callbacks) using the same loader rules
- Switch the Java server to the official SDK when java-sdk#1141 is released
- `resources/directory/read` (`directoryRead`) on both servers
- Persisted, content-bound approvals and a per-server trust policy for tool annotations
- Streamable HTTP transport

## License

MIT
