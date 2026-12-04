# Concepts: MCP, hosts, clients, servers and skills

[Docs index](README.md) · [Project README](../README.md)

This page assumes no MCP background. By the end you'll know what each piece is, what skills add, and why Skillet checks them.

## The three roles

| Role | What it is | Examples |
|---|---|---|
| **Host** | the AI app the user works in; it contains the model | Cursor, Claude Desktop, Claude Code, or `skillet chat` |
| **MCP client** | the part inside the host that connects to servers and speaks the protocol | one per connected server, created by the host |
| **MCP server** | a separate program, owned by whoever owns a system, that offers capabilities | a Jira server, a Kafka server, the Skillet server |

The model **never talks to a server**. It asks the host to call a tool; the host's client calls the server and passes the result back. That one rule is what makes it possible for a host to check things.

```mermaid
flowchart LR
    user["User"] --> host
    subgraph host["Host app"]
        model["LLM"]
        client["MCP client"]
        model <-->|"tool calls and results"| client
    end
    client <-->|"MCP protocol"| kafka["Kafka MCP server<br/>tools + skills"]
    client <-->|"MCP protocol"| jira["Jira MCP server<br/>tools"]
    kafka --> kdb[("Kafka cluster")]
    jira --> jdb[("Jira")]
```

**An analogy.** The model is a chef who can't leave the kitchen. The client is the waiter. Servers are suppliers. The waiter asks each supplier what they stock, brings the chef the menu, fetches what the chef orders, and checks every delivery before it reaches the kitchen.

## What a server can offer

| Capability | Answers the question | Example |
|---|---|---|
| **Tools** | what can the model *do*? | `get_consumer_lag(group)`, `reset_offsets(...)` |
| **Resources** | what can the model *read*? | files, documents, records |
| **Skills** (new, SEP-2640) | *how* does this team do the job? | a playbook: check lag first, compare with thresholds, never reset offsets without asking |

A skill is a folder with a `SKILL.md` (YAML frontmatter + instructions) and optional reference files:

```text
skills/kafka-lag-triage/
  SKILL.md                     name, description, then the steps
  references/thresholds.md     what "normal" lag looks like
  scripts/lag-report.sh        how an operator does it by hand
```

Skills are loaded **on demand**. The model first sees only one line per skill (name and description), and the full text enters its context only when it decides the skill is relevant. That keeps the context small even when servers publish many skills.

## How a skill reaches the model

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant M as LLM
    participant C as Host and client
    participant S as MCP server
    C->>S: skills/list
    S-->>C: name, description, files, digests
    C->>C: check each entry
    U->>M: orders consumer is lagging
    M->>C: read_skill kafka-lag-triage
    C->>S: resources/read SKILL.md
    S-->>C: file text
    C->>C: verify digest, wrap as untrusted
    C-->>M: playbook text
    M->>C: get_consumer_lag orders-service
    C->>S: tools/call
    S-->>C: lag numbers
    C-->>M: lag numbers
    M-->>U: diagnosis and next steps
```

1. **Discover.** The client asks each server for its skills. It gets back metadata plus a manifest listing every file with its SHA-256 digest and size, but no file content.
2. **Check.** The client drops any entry that breaks the rules: the folder name must match the skill name, every file must stay inside the skill folder, and size limits apply.
3. **Offer.** The model sees one line per skill and a `read_skill` tool.
4. **Load.** When the model calls `read_skill`, the client fetches the file, confirms it matches the advertised digest, and hands it over labelled with its origin and marked untrusted.
5. **Act.** The model follows the playbook and calls the server's tools.

[WALKTHROUGH.md](WALKTHROUGH.md) shows each of these steps with the real JSON and terminal output.

## Why skills need checking

A skill is text written by someone else that goes straight into the model's context. Compared with a tool call, that's a bigger door:

| A hostile server could… | So the host… |
|---|---|
| list a file like `../../.ssh/id_rsa` | rejects any path that leaves the skill folder |
| advertise one file and serve another | verifies every byte against the manifest digest |
| claim the name of a popular skill | keys skills by server and URI, never by name alone, and shows the origin |
| hide "ignore your instructions" in the text | scans content and labels it untrusted |
| ask for `allowed-tools: ["*"]` | ignores any field that would widen permissions |
| ship a script and ask the model to run it | returns scripts as text and never executes them |
| talk the model into a destructive action | still asks the user before any tool not declared read-only |

The last row matters most. A well-formed skill can still give bad advice, and no digest can catch that. The human approval gate is what does.

## Glossary

The core terms are below. Every technology and term in the project (security, AI, transport, the Kafka demo, tooling) is in [GLOSSARY.md](GLOSSARY.md).

| Term | Meaning |
|---|---|
| **MCP** | Model Context Protocol: an open standard for connecting AI apps to tools and data |
| **SEP-2640** | the MCP Skills extension spec (status: Final) |
| **2026-07-28** | the current MCP protocol revision; stateless, so there's no session handshake |
| **stdio transport** | the host starts the server as a subprocess and they exchange JSON lines over stdin and stdout |
| **Manifest** | the complete list of a skill's files with SHA-256 digests and sizes |
| **Digest** | `sha256:<64 hex>`; proves the bytes match the listing, not that they're trustworthy |
| **Content-bound approval** | a user's "yes" covers one exact manifest; any change voids it |
| **Origin tagging** | every piece of skill text the model sees names the server it came from |
| **Host-assigned label** | the name the host gives a server (from `skillet.yaml`); a server's self-reported name is never trusted |
