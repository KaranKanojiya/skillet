# Glossary

[Docs index](README.md) · [Project README](../README.md)

Every technology and term used in Skillet, in plain words, with where it shows up in this project. For the ideas behind MCP and skills, start with [CONCEPTS.md](CONCEPTS.md).

**Sections:** [MCP and skills](#mcp-and-skills) · [Security](#security) · [AI and LLMs](#ai-and-llms) · [Protocol and transport](#protocol-and-transport) · [The Kafka demo](#the-kafka-demo) · [Platform and tooling](#platform-and-tooling)

## MCP and skills

| Term | What it means | In this project |
|---|---|---|
| **MCP** | Model Context Protocol: an open standard for connecting AI apps to tools, data and skills | everything |
| **Host** | The AI app the user works in; it contains the model | `skillet chat`, the console |
| **MCP client** | The part of the host that connects to one server | `ServerConnection` |
| **MCP server** | A program that offers tools, resources and skills | Python, Java and evil servers |
| **Tool** | A function a server exposes for the model to call | `get_consumer_lag`, `reset_offsets` |
| **Resource** | Data a server exposes for reading, addressed by URI | every skill file |
| **Agent Skills** | An open format for packaging know-how as a folder of instructions and files | the sample skills |
| **Skill** | A folder with a `SKILL.md` playbook plus optional reference files | `skills/kafka-lag-triage/` |
| **SKILL.md** | The skill's main file: YAML frontmatter, then instructions | read by `read_skill` |
| **Frontmatter** | The YAML block between `---` lines at the top of `SKILL.md` | `name`, `description`, `license` |
| **SEP-2640** | The MCP Skills extension specification (status: Final) | what Skillet implements |
| **SEP-2133** | MCP's extension mechanism, which lets servers add methods | how the Python server adds `skills/list` |
| **`skills/list` / `skills/get`** | List a server's skills / fetch one skill's entry by URI | both servers |
| **`resources/read`** | Read one file by URI | fetching `SKILL.md` and supporting files |
| **Manifest** | The complete list of a skill's files with SHA-256 digests and sizes | in every `skills/list` entry |
| **Progressive disclosure** | Showing the model one line per skill and loading full text only when needed | catalog lines + `read_skill` |
| **Registry** | The host's table of accepted skills, keyed by (server label, URI) | `SkillHost.registry` |
| **Conformance test** | One test suite run against several implementations to prove they behave the same | `conformance/`, Python vs Java |
| **Parity** | Two implementations giving identical results | identical catalogs and tool outputs |

## Security

| Term | What it means | In this project |
|---|---|---|
| **Untrusted input** | Content from a party you don't control; it must not be obeyed blindly | all skill content |
| **Origin tagging** | Labelling content with where it came from | `<mcp-skill server="…" trust="untrusted">` |
| **SHA-256 digest** | A fingerprint of a file's bytes; any change gives a different digest | verifying every file read |
| **Content-bound approval** | A user's yes covers one exact manifest; any change voids it | `ApprovalStore` |
| **Prompt injection** | Text that tries to make a model ignore its instructions | the `prompt-injection` attack case |
| **Guardrail** | A check that blocks unsafe content or actions | pattern scan in `guard.py`; tool confirmation |
| **Path traversal** | Using `../` to reach files outside an allowed folder | the `path-escape` attack case |
| **Shadowing / impersonation** | Publishing something under a trusted name to be picked instead | the `shadowing` and `impersonation` cases |
| **Permission widening** | Content asking for more rights than it should have | `allowed-tools: ["*"]`, ignored |
| **Confused deputy** | A trusted component tricked into acting for an attacker | why skill files can only be read from their own server |
| **Host-assigned label** | The host's own name for a server; a server's self-reported name is never trusted | labels in `skillet.yaml` |
| **Telemetry** | Structured events recording decisions and reasons, never content | `EventLog`, Telemetry tab |
| **Attack lab** | Running every malicious case and comparing results with expectations | console tab, `test_console.py` |

## AI and LLMs

| Term | What it means | In this project |
|---|---|---|
| **LLM** | Large language model, used through an API | `skillet chat`, console |
| **Ollama** | Runs open models locally over HTTP | `localhost:11434` |
| **qwen3:4b-instruct** | Qwen3, 4 billion parameters, instruct build | default model |
| **Thinking model** | A model that writes long reasoning before answering; plain `qwen3:4b` is one (30-80 s per call) | why the default is the instruct build |
| **Tool calling** | The model asks the host to run a function and gets the result | `read_skill`, `kafka__get_consumer_lag` |
| **Agent loop** | Model → tool call → result → model, until it answers | `host/agent.py` |
| **Token** | The unit models read and bill: roughly 4 characters | shown after each answer |
| **Context window** | How much text a model considers at once | `num_ctx: 8192` |
| **System prompt** | Standing instructions for the model, including the skill catalog | `agent.py` |
| **Scripted model** | A deterministic stand-in for an LLM, so demos and CI run without one | `--llm scripted` |
| **OpenAI-compatible API** | The `/chat/completions` format many providers accept (OpenAI, Gemini, vLLM) | `--llm openai` |

## Protocol and transport

| Term | What it means | In this project |
|---|---|---|
| **JSON-RPC 2.0** | A simple request/response format in JSON; MCP is built on it | every message |
| **stdio transport** | The host starts the server as a subprocess and they exchange JSON lines | how all servers are connected |
| **Protocol revision 2026-07-28** | The current MCP version; stateless, with a per-request envelope | both servers |
| **`server/discover`** | The call where a client learns a server's capabilities | first call on every connection |
| **Envelope (`_meta`)** | Protocol version, client info and capabilities sent with every request | checked by the Java server |
| **Server-Sent Events (SSE)** | A one-way event stream from server to browser | the console's live timeline |

## The Kafka demo

| Term | What it means | In this project |
|---|---|---|
| **Kafka** | A distributed log for streaming events between services | simulated in `fixtures/kafka-sim.json` |
| **Topic / partition** | A named stream / one ordered slice of it | `orders`, partitions 0-2 |
| **Consumer group** | A set of consumers sharing a topic's partitions | `orders-service` |
| **Offset** | A record's position in a partition | `1882041` |
| **Consumer lag** | How far a group is behind the newest record | 48,210 on partition 1 |
| **Poison message** | A record that can't be processed and blocks its partition | offset 1882041 |
| **Dead-letter** | Moving an unprocessable record aside so processing can continue | the recommended action |

## Platform and tooling

| Term | What it means | In this project |
|---|---|---|
| **Python MCP SDK** | The official Python library for MCP | `mcp==2.3.0` |
| **Java 21 / Spring Boot** | Language and framework of the Java server | `java/` |
| **Jackson / SnakeYAML** | Java libraries for JSON / YAML (SnakeYAML in safe mode) | Java server |
| **Starlette / uvicorn** | Python web framework / server, already part of the MCP SDK | the console |
| **pytest / JUnit** | Python / Java test frameworks | `python/tests`, `java/src/test` |
| **GitHub Actions** | CI that runs the tests on every push | `.github/workflows/ci.yml` |
| **Headless Chrome** | Chrome without a window, used for screenshots | `docs/images/` |
