# Skillet: run `make help` for the list of targets.
SHELL  := /bin/bash
PYTHON ?= $(shell for p in python3.13 python3.12 python3.11 python3; do command -v $$p >/dev/null && $$p -c 'import sys; sys.exit(sys.version_info < (3, 11))' && echo $$p && break; done)
VENV   := python/.venv
BIN    := $(VENV)/bin
MVN    ?= mvn
MVN_FLAGS ?= -B -q
ASK    ?= The orders-service consumer is lagging, what should I do?

.PHONY: help doctor setup java test test-python test-java conformance demo demo-live attacks console clean

help:  ## show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'

doctor:  ## check prerequisites and say how to fix anything missing
	@./scripts/doctor.sh

setup: $(BIN)/skillet  ## create python/.venv and install Skillet (editable) + test tools

$(BIN)/skillet: python/pyproject.toml
	@test -n "$(PYTHON)" || { echo "Python 3.11+ not found: brew install python@3.12"; exit 1; }
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/python -m pip install -e "python[dev]"
	@touch $@

java:  ## build the Java server jar (runs its unit tests)
	cd java && $(MVN) $(MVN_FLAGS) package

test: test-python test-java conformance  ## everything: Python tests, Java tests, cross-server conformance

test-python: setup  ## Python unit and attack tests
	cd python && $(abspath $(BIN))/pytest tests

test-java:  ## Java unit tests
	cd java && $(MVN) $(MVN_FLAGS) test

conformance: setup  ## same suite against the Python and Java servers (Java skipped if not built)
	cd python && $(abspath $(BIN))/pytest ../conformance -v

demo: setup  ## offline walkthrough with the scripted model (no Ollama needed)
	$(BIN)/skillet chat --llm scripted --yes-skills --ask "$(ASK)"

demo-live: setup  ## the same question answered by a local model through Ollama
	$(BIN)/skillet chat --yes-skills --ask "$(ASK)"

attacks: setup  ## show what the host accepts and rejects from the malicious server
	$(BIN)/skillet --servers kafka,evil inspect

console: setup  ## web console on http://localhost:8765 (catalog, conversation, attack lab, telemetry)
	$(BIN)/skillet --servers kafka,evil console

clean:  ## remove build outputs (keeps the virtualenv)
	rm -rf java/target python/.pytest_cache .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
