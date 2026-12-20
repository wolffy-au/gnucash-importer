#!/bin/bash
# Full gate: fast gate + coverage floor + dependency audit + local-only Snyk scans.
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

run_quiet "pre-commit checks" bash scripts/pre_commit_checks.sh
run_quiet "pytest (coverage >= 80%)" poetry run pytest --cov-fail-under=80

# No real financial data may be tracked (synthetic fixtures live in tests/fixtures/).
echo "."
leaked=$(git ls-files | grep -Ei '\.(gnucash|csv|qif|ofx|qfx)$' | grep -v '^tests/fixtures/' || true)
if [[ -n "$leaked" ]]; then
    echo "❌ Possible real financial data is tracked:"; echo "$leaked"; exit 1
fi

# A real categorisation rules file must never be tracked either (AGENTS.md Hard rules).
# Matched by exact name, not extension, so the shipped src/gnucash_importer/formats.toml
# (a default format definition, not a user's rules) is never caught by this check.
leaked_rules=$(git ls-files | grep -Ei '(^|/)rules\.toml$' | grep -v '^tests/fixtures/' || true)
if [[ -n "$leaked_rules" ]]; then
    echo "❌ Possible real categorisation rules file is tracked:"; echo "$leaked_rules"; exit 1
fi

# Dependency audit against the lock (also runs in CI).
mkdir -p build
run_quiet "poetry export" poetry export -f requirements.txt --without-hashes --all-groups -o build/requirements.txt
run_quiet "pip-audit"     poetry run pip-audit -r build/requirements.txt --no-deps --disable-pip

# Snyk runs here, not in CI. SNYK_TOKEN comes from the environment or the gitignored .env.
echo "."
if [[ -z "${SNYK_TOKEN:-}" && -f .env ]]; then
    SNYK_TOKEN="$(grep -m1 '^SNYK_TOKEN=' .env | cut -d= -f2- | tr -d "\"'")"
    export SNYK_TOKEN
fi
if [[ -z "${SNYK_TOKEN:-}" ]]; then
    echo "⚠️  SNYK_TOKEN not set: skipping Snyk scans (set it in the environment or .env)."
else
    run_quiet "snyk auth" snyk auth "$SNYK_TOKEN"
    SNYK_ARGS=(--severity-threshold=high)
    run_quiet "snyk open-source" snyk test --package-manager=poetry "${SNYK_ARGS[@]}"
    run_quiet "snyk code"        snyk code test "${SNYK_ARGS[@]}"
fi

echo "✅ Pre-push checks completed."
