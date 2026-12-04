# Reference

[Docs index](README.md) · [Project README](../README.md)

Quick lookup for commands, settings and codes. For explanations, see [CONCEPTS.md](CONCEPTS.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

**On this page:** [Make targets](#make-targets) · [skillet CLI](#skillet-cli) · [Servers](#servers) · [skillet.yaml](#skilletyaml) · [Environment variables](#environment-variables) · [Model-facing tools](#model-facing-tools) · [Protocol methods](#protocol-methods) · [Reason codes](#reason-codes) · [Telemetry events](#telemetry-events) · [Writing a skill](#writing-a-skill)

## Make targets

| Target | Does |
|---|---|
| `make doctor` | check prerequisites and print fixes |
| `make setup` | create `python/.venv` and install Skillet (editable) + pytest |
| `make java` | build `java/target/skillet-server.jar` (runs Java tests) |
| `make test` | Python tests + Java tests + conformance |
| `make test-python` / `make test-java` / `make conformance` | one suite at a time |
| `make demo` | offline walkthrough with the scripted model |
| `make demo-live` | same question, answered by Ollama |
| `make attacks` | `skillet --servers kafka,evil inspect` |
| `make console` | web console on http://localhost:8765 with the `kafka` and `evil` servers |
| `make clean` | remove build outputs (keeps the virtualenv) |

Make variables: `PYTHON` (interpreter for `setup`; auto-detects 3.13 → 3.11), `MVN`, `MVN_FLAGS` (default `-B -q`; add `-o` for offline), `ASK` (question for the demos).

## skillet CLI

```text
skillet [--config PATH] [--servers a,b] [--events FILE] [-v] [--allow-dynamic] <command>

  inspect                         skills, rejections and tools per server
  load SERVER URI [--file PATH]   load one skill (and optionally one file); print what the model would get
  chat [--llm ollama|openai|scripted] [--model NAME] [--ask "…"] [--yes-skills]
  console [--port 8765]           web console on 127.0.0.1 (catalog, conversation, attack lab, telemetry)
```

Console API (used by the page; local only, no login):

| Method and path | Does |
|---|---|
| `GET /api/state` | servers, connection details, accepted and rejected skills |
| `POST /api/connect` `{"servers": [...]}` | reconnect to these server labels |
| `POST /api/view` `{"server", "uri", "file"?}` | the exact text the model would receive for a skill or one of its files |
| `POST /api/chat` `{"question", "llm", "model"?, "autoApproveSkills"}` | start one conversation turn |
| `POST /api/approvals/{id}` `{"approved"}` | answer a skill-load or tool approval |
| `POST /api/lab` | run the attack lab; returns expected vs actual per case |
| `POST /api/clear` | clear the conversation |
| `GET /api/events` | Server-Sent Events stream of the timeline and telemetry |
| `GET /api/timeline` | the same events as a list |

| Option | Meaning |
|---|---|
| `--config` | path to `skillet.yaml` (default: search upwards from the current folder) |
| `--servers` | comma-separated labels; default is every server with `default: true` |
| `--events FILE` | append JSON telemetry events (one per line) |
| `-v` | print telemetry events to stderr as they happen |
| `--allow-dynamic` | load skills with `"resources": "dynamic"` (no verification possible) |
| `--llm` | `ollama` (default), `openai` (any OpenAI-compatible API), `scripted` (no model) |
| `--ask` | ask one question and exit; without it, `chat` is interactive (`exit` to quit) |
| `--yes-skills` | approve skill loads without prompting (destructive tools still prompt) |

Exit codes: `0` success; `1` a `load` was refused; `2` configuration or model-backend error; `130` interrupted.

Examples:

```bash
skillet inspect
skillet --servers kafka,evil inspect
skillet load kafka skill://kafka-lag-triage/SKILL.md --file references/thresholds.md
skillet --servers evil -v load evil skill://tampered/SKILL.md
skillet --servers kafka-java chat --llm scripted --yes-skills --ask "The orders-service consumer is lagging, what should I do?"
SKILLET_MODEL=gpt-oss:20b skillet chat
```

## Servers

| Server | Start command | Options |
|---|---|---|
| Python | `python -m skillet.server` (or `skillet-server`) | `--skills DIR` (env `SKILLET_SKILLS_DIR`), `--kafka-fixture FILE` (env `SKILLET_KAFKA_FIXTURE`), `--name` (default `skillet-py`) |
| Java | `java -jar java/target/skillet-server.jar` | `--skillet.skills-dir=DIR`, `--skillet.kafka-fixture=FILE`, `--skillet.name=` (default `skillet-java`), `--skillet.page-size=` (default 50) |
| Evil (tests only) | `python -m skillet.evil_server` | `--catalog DIR` (folder with `catalog.yaml` and `files/`) |

All three speak MCP 2026-07-28 over stdio. Logs go to stderr; stdout carries only protocol messages.

## skillet.yaml

```yaml
servers:
  <label>:                       # lowercase letters, digits, hyphens; max 31 chars
    command: [python, -m, ...]   # list of strings, run without a shell from this file's folder
    default: true                # started when --servers is not given
    description: free text
```

A leading `python` is replaced by the interpreter running Skillet. Servers receive a minimal environment: `HOME`, `LOGNAME`, `PATH`, `SHELL`, `TERM`, `USER`, plus `JAVA_HOME`, `OLLAMA_HOST`, `SKILLET_SKILLS_DIR` and `SKILLET_KAFKA_FIXTURE` if set. API keys are never passed on.

## Environment variables

| Variable | Default | Used by |
|---|---|---|
| `SKILLET_MODEL` | `qwen3:4b-instruct` | `chat` and console model name (Ollama or OpenAI-compatible) |
| `OLLAMA_HOST` | `http://localhost:11434` | `chat --llm ollama`; non-local hosts must use HTTPS |
| `SKILLET_BASE_URL` | none | `chat --llm openai`, e.g. `https://generativelanguage.googleapis.com/v1beta/openai` |
| `SKILLET_API_KEY` | none | `chat --llm openai`; read from the environment only, never logged |
| `SKILLET_SKILLS_DIR` | none | Python server `--skills` |
| `SKILLET_KAFKA_FIXTURE` | none | Python server `--kafka-fixture` |
| `PIP_INDEX_URL`, `PIP_CERT`, `HTTPS_PROXY`, `NO_PROXY` | none | setup behind a corporate network ([SETUP.md §5](SETUP.md#5-corporate-networks)) |

## Model-facing tools

| Tool | Arguments | Notes |
|---|---|---|
| `read_skill` | `server`, `uri` | the only way a skill is activated; offered when at least one skill is registered |
| `read_skill_file` | `server`, `uri`, `path` | relative path inside a loaded skill; must be in its manifest |
| `<label>__<tool>` | the server tool's schema | every server tool, prefixed with its server label; anything not declared read-only asks the user first |

There's no generic resource-read tool, by design (see [SECURITY.md](SECURITY.md)).

## Protocol methods

| Method | Python server | Java server | Notes |
|---|---|---|---|
| `server/discover` | ✓ | ✓ | advertises `extensions["io.modelcontextprotocol/skills"]` and `resources` |
| `skills/list` | ✓ | ✓ | `cursor` pagination; `ttlMs` 60000, `cacheScope` private |
| `skills/get` | ✓ | ✓ | `-32602` for unknown or non-`SKILL.md` URIs |
| `resources/list`, `resources/read` | ✓ | ✓ | text, or base64 blob for binary files |
| `tools/list`, `tools/call` | ✓ | ✓ | Kafka tools when a fixture is given |
| `resources/directory/read` | n/a | n/a | not implemented (`directoryRead` not declared) |

| Error code | Meaning |
|---|---|
| `-32602` | invalid params: unknown skill or resource, bad cursor, missing envelope |
| `-32601` | method not found |
| `-32022` | unsupported protocol version (`data.supported`, `data.requested`) |
| `-32700` | parse error (Java server) |

## Reason codes

Every refusal carries one stable code, shown in CLI output, the `Outcome.reason` field and telemetry.

**Listing (entry rejected before any file is read)**

| Code | Meaning |
|---|---|
| `bad_uri`, `not_skill_md` | URI isn't absolute, or doesn't end in `/SKILL.md` |
| `bad_frontmatter`, `bad_name`, `bad_description` | frontmatter missing, or name/description breaks the Agent Skills rules |
| `name_mismatch` | last path segment ≠ `frontmatter.name` |
| `missing_resources`, `bad_resources`, `bad_resource` | no manifest, or a malformed one |
| `path_escape` | a file outside the skill folder (`..`, encoded dots or slashes, backslash, other prefix) |
| `bad_digest`, `bad_size` | digest not `sha256:<64 lowercase hex>`, or size not a non-negative integer |
| `duplicate_resource`, `missing_skill_md_resource` | a file listed twice, or `SKILL.md` not in the manifest |
| `too_many_resources`, `too_large` | over 512 files or 16 MiB |
| `dynamic_declined` | `"resources": "dynamic"` and `--allow-dynamic` not set |
| `duplicate_entry` | the same URI twice in one listing |

**Load and file read**

| Code | Meaning |
|---|---|
| `unknown_server` | no server with that label |
| `unknown_skill`, `uri_mismatch` | `skills/get` doesn't know the URI, or answered for a different one |
| `not_approved` | the user declined (or no terminal was available to ask) |
| `size_mismatch`, `digest_mismatch` | bytes read don't match the manifest, even after one refresh |
| `frontmatter_mismatch` | the file's frontmatter differs from the listing |
| `bad_skill_md` | `SKILL.md` isn't UTF-8 or has invalid frontmatter |
| `guardrail_blocked` | content matched a high-severity guardrail rule |
| `skill_not_loaded` | `read_skill_file` before `read_skill` (or on another server) |
| `unlisted_file` | file not in the manifest the skill was loaded with |
| `skill_changed` | the manifest changed while the skill was active; load it again |
| `read_failed` | transport or server error |

**Server side (catalog skips a skill instead of serving it):** `symlink`, `path_escape`, `name_mismatch`, `bad_name`, `bad_description`, `too_many_resources`, `too_large`.

**Guardrail rules:** `override-instructions`, `role-hijack`, `secret-exfiltration`, `pipe-to-shell`, `hide-from-user`, `skip-approval`, `hidden-unicode` (high, block); `html-comment` (medium, noted only).

## Telemetry events

Written with `--events FILE` or shown with `-v`. Events carry server, URI, reason and rule names, never content.

| Event | When |
|---|---|
| `skills_unsupported` | a server doesn't declare the skills extension |
| `skill_listed` / `skill_rejected` | each listing entry accepted or rejected |
| `skill_resolved_unlisted` | a skill loaded by URI through `skills/get` |
| `approval_decision` / `approval_revoked` | user decision; approval voided because the manifest changed |
| `verification_failed` | size or digest mismatch (`attempt` 1 or 2) |
| `skill_loaded` / `skill_file_read` | content delivered to the model (`ignored_fields`, `flags`) |
| `skill_refused` / `guardrail_blocked` | content withheld, with reason or rules |
| `tool_confirmation` / `tool_called` | confirmation asked for a tool; a server tool ran |

## Writing a skill

```text
skills/<name>/SKILL.md           required
skills/<name>/references/...     optional supporting files
```

```markdown
---
name: my-skill                   # 1-64 chars: lowercase letters, digits, single hyphens; equals the folder name
description: One sentence on when to use it   # 1-1024 chars
license: MIT                     # optional; any other fields pass through verbatim
---

Steps the model should follow. Refer to files by relative path, e.g. references/thresholds.md.
```

The server skips, with a logged reason: hidden files and folders (`.DS_Store`, `.git/`), symlinks, skills over 512 files or 16 MiB, and skills whose folder doesn't match `name`. Check the result with `skillet inspect`.
