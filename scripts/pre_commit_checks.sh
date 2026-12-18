#!/bin/bash
# Fast gate. Never updates poetry.lock: fails if it is out of sync (run `poetry lock` deliberately).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
export PATH="$HOME/.local/bin:$PATH"

run_quiet() {
    echo "."
    local label="$1"; shift
    local output
    output=$("$@" 2>&1) || {
        echo "❌ $label failed:"
        echo "$output"
        exit 1
    }
}

run_quiet "poetry lock check" poetry check --lock
run_quiet "poetry install"    poetry install --all-groups --no-interaction
run_quiet "ruff check"        poetry run ruff check src/ tests/ --fix
run_quiet "ruff format"       poetry run ruff format src/ tests/
run_quiet "mypy"              poetry run mypy src/
run_quiet "pytest"            poetry run pytest

echo "✅ Pre-commit checks completed."
echo "Run scripts/pre_push_checks.sh before opening a PR."
