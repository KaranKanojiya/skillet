# Setup: prerequisites and running Skillet on a Mac

[Docs index](README.md) · [Project README](../README.md)

**On this page:** [1. Prerequisites](#1-prerequisites) · [2. Install](#2-install) · [3. Build and verify](#3-build-and-verify) · [4. Choosing the model](#4-choosing-the-model) · [5. Corporate networks](#5-corporate-networks) · [6. Troubleshooting](#6-troubleshooting)

This page gets Skillet running on any Mac: personal laptops, and company laptops behind a proxy or an internal package mirror. Run `make doctor` at any point. It checks everything below and prints the fix for anything missing.

## 1. Prerequisites

| Tool | Version | Needed for | Install |
|---|---|---|---|
| macOS | 13 or newer, Apple Silicon or Intel | everything | n/a |
| Homebrew | any | installing the rest | [brew.sh](https://brew.sh) |
| Python | **3.11+** (tested on 3.12 and 3.13) | servers, host, tests: **required** | `brew install python@3.12` |
| Java (JDK) | **21+** | Java server and its conformance tests: optional | `brew install openjdk@21` |
| Maven | 3.8+ | building the Java server: optional | `brew install maven` |
| Ollama | recent (tested on 0.40) | live chat with a local model: optional | `brew install ollama` |
| Model | `qwen3:4b-instruct` (about 2.5 GB) | live chat: optional | `ollama pull qwen3:4b-instruct` |

No Docker is needed: the servers run as local processes. Without a model, Skillet uses under 0.5 GB of RAM and about 300 MB of disk. The local model adds 3.9 GB of RAM and 2.5 GB of disk, so plan for 8 GB of RAM (16 GB is more comfortable). Measured figures are in the [README](../README.md#requirements-and-token-usage).

**Without Java or Ollama, everything still runs.** The Java conformance tests are skipped when the jar isn't built, and `make demo` uses a scripted model that needs no LLM.

## 2. Install

```bash
# Python (required)
brew install python@3.12

# Java server (optional)
brew install openjdk@21 maven
# brew prints a PATH line for openjdk@21; add it to ~/.zshrc, for example:
echo 'export PATH="/opt/homebrew/opt/openjdk@21/bin:$PATH"' >> ~/.zshrc && source ~/.zshrc

# Local model (optional)
brew install ollama
brew services start ollama        # or run `ollama serve` in a separate terminal
ollama pull qwen3:4b-instruct
```

Use `qwen3:4b-instruct`, not plain `qwen3:4b`: the plain tag now resolves to a thinking-only build whose reasoning can't be switched off, which makes each answer take 30-80 s instead of about 3 s.

## 3. Build and verify

```bash
git clone https://github.com/KaranKanojiya/skillet.git
cd skillet
make doctor      # everything green or "optional"?
make setup       # creates python/.venv and installs dependencies (pinned mcp==2.3.0)
make java        # optional
make test        # Python tests, Java tests, conformance across both servers
make demo        # offline walkthrough
make demo-live   # needs Ollama + qwen3:4b-instruct
make console     # web console on http://localhost:8765
```

To run commands without `make`, activate the virtualenv first:

```bash
source python/.venv/bin/activate
skillet inspect
skillet --servers kafka,evil inspect
skillet load kafka skill://kafka-lag-triage/SKILL.md --file references/thresholds.md
skillet chat                       # interactive; type "exit" to quit
```

The `skillet` command looks for `skillet.yaml` in the current folder and its parents, so run it from inside the repository.

## 4. Choosing the model

| Option | How | Notes |
|---|---|---|
| Local, default | `skillet chat` | Ollama at `http://localhost:11434`, model `qwen3:4b-instruct` |
| Another local model | `SKILLET_MODEL=gpt-oss:20b skillet chat` | any Ollama model with tool calling |
| Remote Ollama | `OLLAMA_HOST=http://gpu-box:11434 skillet chat` | Skillet refuses plain HTTP to non-local hosts; put remote Ollama behind HTTPS |
| Gemini | `SKILLET_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai SKILLET_MODEL=gemini-2.5-flash SKILLET_API_KEY=… skillet chat --llm openai` | key from Google AI Studio |
| OpenAI or any compatible API | `SKILLET_BASE_URL=https://api.openai.com/v1 SKILLET_MODEL=… SKILLET_API_KEY=… skillet chat --llm openai` | |
| No model | `skillet chat --llm scripted` | replays the Kafka walkthrough deterministically |

API keys are read from the environment only. They are never written to files or logs. Don't put them in `skillet.yaml`.

The first answer from a local model can take up to a minute while Ollama loads it into memory. Later answers are faster.

### Which model for your Mac's memory

| Your RAM | Model | Memory while loaded | Status |
|---|---|---|---|
| 8 GB | `qwen3:1.7b`, or `--llm scripted` (no model) | about 2.5 GB (estimate) | untested here; tool calls are less reliable |
| **16 GB** | **`qwen3:4b-instruct`** (default) | **3.9 GB** (measured) | the live results in the README use it |
| 24-32 GB | `qwen3:8b` | about 6.5 GB (estimate) | untested here |
| 36 GB+ | `gpt-oss:20b` or `qwen3:14b` | about 11-14 GB (estimate) | untested here |

Without a model, Skillet uses under 0.5 GB, so `make demo` and the tests run on any Mac. Avoid the plain `qwen3:4b` tag (thinking-only, 30-80 s per answer).

### Switching models

`ollama pull <model>` downloads a model once for the whole Mac; every project shares it, and pulling doesn't switch anything. Choosing the model is per project:

| Scope | How |
|---|---|
| one run | `SKILLET_MODEL=qwen3:1.7b make demo-live`, or `skillet chat --model qwen3:1.7b` |
| one terminal window | `export SKILLET_MODEL=qwen3:1.7b`, then normal commands |
| every terminal | add `export SKILLET_MODEL=qwen3:1.7b` to `~/.zshrc`; delete the line to go back to the default |

To free the model's memory right away: `ollama stop qwen3:4b-instruct`. Otherwise Ollama unloads it 5 minutes after the last answer.

## 5. Corporate networks

Company laptops often route traffic through a proxy, rewrite TLS with a company certificate, or require an internal package mirror (for example Artifactory or Nexus). Skillet needs network access only during setup: `pip install`, the Maven build, and `ollama pull`. Running the servers, the host and the tests is entirely local.

### pip (Python packages)

The error `CERTIFICATE_VERIFY_FAILED` or a timeout on `pip install` means pip can't reach pypi.org directly. Pick one fix:

```bash
# (a) Use your company's PyPI mirror for this install only
PIP_INDEX_URL="https://<your-mirror>/api/pypi/<repo>/simple" make setup

# (b) Store the mirror permanently (keep credentials out of the repository)
python3 -m pip config set global.index-url "https://<your-mirror>/api/pypi/<repo>/simple"

# (c) Keep pypi.org but trust the company's root certificate
export PIP_CERT=/path/to/company-root-ca.pem
make setup
```

pip reads `PIP_INDEX_URL`, `PIP_CERT`, `HTTPS_PROXY` and `~/.config/pip/pip.conf` automatically, so the `make` targets need no changes. If your mirror needs a user and token, put them in `pip.conf` or the environment, never in this repository.

### Maven (Java server)

Maven reads `~/.m2/settings.xml`. Behind a mirror, add one entry like this:

```xml
<mirrors>
  <mirror>
    <id>company-mirror</id>
    <mirrorOf>*</mirrorOf>
    <url>https://<your-mirror>/maven-central</url>
  </mirror>
</mirrors>
```

If your `settings.xml` points at a mirror you can only reach on VPN, either connect to VPN for the first build, or build offline once the dependencies are cached:

```bash
make java MVN_FLAGS="-B -q -o"     # -o = offline, uses ~/.m2/repository only
```

### Ollama

`ollama pull` uses `HTTPS_PROXY` if it's set in the environment the Ollama server runs in. For `brew services`, set it with `launchctl setenv HTTPS_PROXY http://proxy:port`, then restart Ollama. If pulls are blocked entirely, use `skillet chat --llm scripted` or a remote model (section 4).

### Proxies and localhost

If you set `HTTP_PROXY`, also set `NO_PROXY=localhost,127.0.0.1` so calls to Ollama on your own machine don't go through the proxy.

## 6. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `error: externally-managed-environment` | installing into Homebrew's Python | use `make setup` (it creates a virtualenv) |
| `No matching distribution found for mcp==2.3.0` | Python older than 3.10, or a mirror missing the package | use Python 3.11+; ask for `mcp` to be added to the mirror |
| `ModuleNotFoundError: skillet` | virtualenv not active | `source python/.venv/bin/activate` or use `make` targets |
| `skillet.yaml not found` | running outside the repository | `cd` into the repository |
| `cannot reach http://localhost:11434` | Ollama not running | `brew services start ollama` or `ollama serve` |
| `model "qwen3:4b-instruct" not found` | model not pulled | `ollama pull qwen3:4b-instruct` |
| Answers take 30-80 s | using the thinking-only `qwen3:4b` build | switch to `qwen3:4b-instruct` |
| Conformance tests show `skipped` for Java | jar not built or `java` not on PATH | `make java`; check `java -version` says 21+ |
| `'java' is not on PATH` from `skillet --servers kafka-java` | same | install JDK 21 and fix PATH (section 2) |
| Maven `Could not resolve dependencies` | no route to Maven Central or your mirror | VPN, a mirror in `settings.xml`, or `-o` with a warm cache |
| `Load skill …? [no terminal: declined]` | approval prompt with no interactive terminal | add `--yes-skills` (demo only) |
| First live answer takes about a minute | model loading into memory | normal; later answers are faster |
