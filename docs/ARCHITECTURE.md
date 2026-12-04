# Architecture

[Docs index](README.md) · [Project README](../README.md) · new to MCP? start with [CONCEPTS.md](CONCEPTS.md)

## Roles

| Role | In Skillet | Responsibility |
|---|---|---|
| **MCP server** | `skillet.server` (Python), `java/` (Spring Boot), `skillet.evil_server` | publishes skills (`skills/list`, `skills/get`), serves their files (`resources/read`), exposes tools |
| **MCP client** | `skillet.host.connection.ServerConnection` | one connection per server, named by a **host-assigned label** |
| **Host** | `skillet.host` + `skillet chat` | decides what the model may see: validates, approves, verifies, wraps, gates tools |
| **Model** | Ollama, any OpenAI-compatible API, or the scripted stand-in | reads the catalog, calls `read_skill`, follows the playbook, calls tools |

The model never talks to a server. It calls host tools, and the host decides whether and how to touch a server.

```mermaid
flowchart TB
    subgraph host["Host"]
        agent["agent.run_turn<br/>LLM tool loop"]
        router["ToolRouter<br/>read_skill, read_skill_file,<br/>server tools as server__tool"]
        loader["SkillHost"]
        registry[("registry<br/>key = server label + uri")]
        approvals[("approvals<br/>bound to manifest")]
        events[("EventLog<br/>JSON telemetry")]
        agent --> router --> loader
        loader --- registry
        loader --- approvals
        loader --- events
    end
    loader -->|"skills/list, skills/get,<br/>resources/read"| conn["ServerConnection<br/>official mcp Client"]
    router -->|"tools/list, tools/call"| conn
    conn -->|"stdio, 2026-07-28"| server["Skillet server"]
    server --> catalog["SkillCatalog<br/>scan, digest, validate"]
    catalog --> folder[("skills/")]
```

## Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant M as LLM
    participant H as SkillHost and router
    participant S as Skillet server
    H->>S: server/discover
    S-->>H: capabilities incl. io.modelcontextprotocol/skills
    H->>S: skills/list
    S-->>H: entries with full manifests
    H->>H: parse_entry each, register or reject
    U->>M: question
    Note over M: system prompt lists skills<br/>with server label and uri
    M->>H: read_skill(server, uri)
    H->>H: approval bound to manifest
    H->>S: resources/read SKILL.md
    S-->>H: bytes
    H->>H: size, sha256, frontmatter, guardrail
    H-->>M: mcp-skill block, origin tagged
    M->>H: kafka__get_consumer_lag
    H->>S: tools/call
    S-->>H: result
    H-->>M: result
    M-->>U: answer
```

On a verification failure, step 9 retries once: the host calls `skills/get`. If the manifest changed, it revokes the approval and asks again. Then it re-reads. A second failure refuses the load.

## Protocol revision 2026-07-28

Skillet targets the current MCP revision. It is stateless: there is no `initialize` handshake. The client calls `server/discover` once, then every request carries its own envelope in `params._meta`. This is what the official Python client sends, captured from a real session:

```json
{"jsonrpc":"2.0","id":2,"method":"skills/list","params":{"_meta":{
  "io.modelcontextprotocol/protocolVersion":"2026-07-28",
  "io.modelcontextprotocol/clientInfo":{"name":"mcp","version":"0.1.0"},
  "io.modelcontextprotocol/clientCapabilities":{}}}}
```

Every result carries `resultType`, cache hints (`ttlMs`, `cacheScope`) and the server identity in `_meta`. Both servers return the same error codes: `-32602` for an unknown skill or resource, `-32601` for an unknown method, `-32022` for an unsupported protocol version.

## Why the Java server speaks the wire protocol itself

The official Java SDK (2.2.0) has a fixed `ServerCapabilities` record and private request handlers, so a server built on it can neither advertise `io.modelcontextprotocol/skills` nor answer `skills/list`. Upstream work is in [java-sdk#1141](https://github.com/modelcontextprotocol/java-sdk/pull/1141) and #1214. Since 2026-07-28 is stateless, the server is small:

| Class | Job |
|---|---|
| `SkilletServerApplication` | Spring Boot wiring; stdout reserved for protocol (no banner, logs to stderr) |
| `SkilletProperties` | `skillet.skills-dir`, `skillet.kafka-fixture`, `skillet.name`, `skillet.page-size` |
| `SkillCatalog` | folder scan, SHA-256 manifests, name and limit checks, hidden-file and symlink rules |
| `Frontmatter` | SnakeYAML with `SafeConstructor` |
| `McpHandler` | envelope check, method dispatch, results, error codes |
| `StdioServer` | newline-delimited JSON-RPC, notifications ignored, parse errors answered |
| `KafkaSimulator` | the same fixture and results as the Python simulator |

The risk of hand-written protocol code is drift from the reference, and the conformance suite is the control for it. The official Python client drives both servers through the same assertions, and two tests require the Python and Java servers to publish identical catalogs and return identical tool results. That test caught a real difference during development: the error wording for failed tool calls.

## Data model

```text
SkillEntry
  uri          skill://kafka-lag-triage/SKILL.md      identity within a server
  frontmatter  verbatim YAML as JSON                  name, description, license, metadata, …
  resources    [SkillFile] | "dynamic"
SkillFile
  uri          skill://kafka-lag-triage/references/thresholds.md
  digest       sha256:<64 hex>
  size         bytes

Registry key   (server label, uri)                    never the name: names collide
Approval       (server label, uri) → frozenset{(uri, digest)}
```

## Configuration

`skillet.yaml` lists the servers the host may start. Commands run without a shell, from the folder that holds the file. A leading `python` means the interpreter running Skillet, so the active virtualenv is used. The host passes only a small environment allowlist to servers (`PATH`, `HOME`, `JAVA_HOME`, …), never its API keys.

## What is deliberately simple

- **stdio only.** Streamable HTTP adds auth and session concerns that don't change the skills logic.
- **Verified cache in memory.** The spec's disk-cache rules are listed in [SECURITY.md](SECURITY.md); a CLI host doesn't need them.
- **No `resources/directory/read`.** Manifests are complete, so the host never needs a directory listing for a non-dynamic skill.
