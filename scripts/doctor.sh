#!/usr/bin/env bash
# Checks every prerequisite for Skillet and says how to fix what is missing.
# Safe to run any time; it changes nothing.
set -uo pipefail

cd "$(dirname "$0")/.."
ok=0; warn=0; fail=0
pass() { printf '  \033[32m✓\033[0m %s\n' "$1"; ok=$((ok+1)); }
soft() { printf '  \033[33m!\033[0m %s\n      → %s\n' "$1" "$2"; warn=$((warn+1)); }
hard() { printf '  \033[31m✗\033[0m %s\n      → %s\n' "$1" "$2"; fail=$((fail+1)); }

echo "System"
if [[ "$(uname -s)" == "Darwin" ]]; then pass "macOS $(sw_vers -productVersion) on $(uname -m)"; else soft "Not macOS ($(uname -s))" "Linux works too; the docs assume macOS + Homebrew"; fi
if command -v brew >/dev/null 2>&1; then pass "Homebrew $(brew --version | head -1 | awk '{print $2}')"; else soft "Homebrew not found" "https://brew.sh (or install Python, Java, Maven and Ollama another way)"; fi

echo "Python (required)"
PY=""
for candidate in "${PYTHON:-}" python3.13 python3.12 python3.11 python3; do
  [[ -z "$candidate" ]] && continue
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then PY="$candidate"; break; fi
done
if [[ -n "$PY" ]]; then pass "$PY → $($PY --version 2>&1)"; else hard "Python 3.11+ not found" "brew install python@3.12"; fi
if [[ -x python/.venv/bin/python ]]; then
  if python/.venv/bin/python -c 'import skillet, mcp' 2>/dev/null; then pass "virtualenv python/.venv with skillet + mcp installed"; else hard "python/.venv exists but packages are missing" "make setup"; fi
else soft "virtualenv not created yet" "make setup"; fi

echo "Java (optional: only for the Java server and its conformance tests)"
if command -v java >/dev/null 2>&1; then
  jv=$(java -version 2>&1 | head -1 | sed -E 's/.*version "([0-9]+).*/\1/')
  if [[ "$jv" =~ ^[0-9]+$ && "$jv" -ge 21 ]]; then pass "Java $jv"; else hard "Java $jv is too old" "brew install openjdk@21 (then follow brew's PATH hint)"; fi
else soft "java not found" "brew install openjdk@21"; fi
if command -v mvn >/dev/null 2>&1; then pass "$(mvn -v 2>/dev/null | head -1)"; else soft "mvn not found" "brew install maven"; fi
if [[ -f java/target/skillet-server.jar ]]; then pass "Java server built (java/target/skillet-server.jar)"; else soft "Java server not built" "make java"; fi

echo "Ollama (optional: only for live chat; everything else runs offline)"
MODEL="${SKILLET_MODEL:-qwen3:4b-instruct}"
if command -v ollama >/dev/null 2>&1; then
  pass "ollama installed"
  host="${OLLAMA_HOST:-http://localhost:11434}"; [[ "$host" == http* ]] || host="http://$host"
  if tags=$(curl -s --max-time 3 "$host/api/tags"); then
    pass "Ollama answering at $host"
    if grep -q "\"$MODEL\"" <<<"$tags"; then pass "model $MODEL downloaded"; else soft "model $MODEL not downloaded" "ollama pull $MODEL"; fi
  else soft "Ollama is not running" "brew services start ollama   (or run: ollama serve)"; fi
else soft "ollama not found" "brew install ollama   (or use: skillet chat --llm scripted)"; fi

echo
echo "Result: $ok ok, $warn optional/fixable, $fail blocking"
[[ $fail -eq 0 ]]
