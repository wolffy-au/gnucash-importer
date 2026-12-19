#!/bin/bash
# Adapted from sdd-cash-manager: Poetry, AI CLIs, Spec Kit, PlantUML, Snyk, SonarQube deps, git hooks.
set -euo pipefail

# Needed before any git call below on 9p/drvfs-mounted workspaces
# ("dubious ownership"); postStartCommand runs too late on first boot.
git config --global --replace-all --fixed-value safe.directory "$(pwd)" "$(pwd)"

git config --global --replace-all --fixed-value safe.directory "$(pwd)/.claude/worktrees/*" "$(pwd)/.claude/worktrees/*"

WORKSPACE_DIR="$(pwd)"
export PATH="$HOME/.local/bin:$PATH"

# Prints the latest release tag of a GitHub repo, or nothing.
github_latest_release_tag() {
    local repo="$1"
    curl -fsSL --proto "=https" --proto-redir "=https" "https://api.github.com/repos/$repo/releases/latest" | jq -er '.tag_name'
}

run_command() {
    local output exit_code=0
    output=$(eval "$*" 2>&1) || exit_code=$?
    if [[ $exit_code -ne 0 ]]; then
        echo -e "\033[0;31m[ERROR] Command failed ($exit_code): $*\033[0m" >&2
        echo -e "\033[0;31m$output\033[0m" >&2
        exit "$exit_code"
    fi
}

echo "🐍 Installing UV and Poetry..."
run_command "pip install uv poetry poetry-plugin-export"

echo "🤖 Installing Copilot CLI..."
run_command "npm install -g @github/copilot@latest"

echo "🤖 Installing Claude CLI..."
run_command "curl -fsSL https://claude.ai/install.sh | bash"

echo "🤖 Installing herdr..."
run_command "curl -fsSL https://herdr.dev/install.sh | sh"

echo "🧩 Installing Spec Kit (Specify CLI)..."
SPEC_KIT_TAG=$(github_latest_release_tag "github/spec-kit") || SPEC_KIT_TAG=""
if [[ -z "$SPEC_KIT_TAG" ]]; then
    echo "⚠️  Could not resolve latest spec-kit release — falling back to main"
    run_command "uv tool install --force specify-cli --from git+https://github.com/github/spec-kit.git"
else
    run_command "uv tool install --force specify-cli --from git+https://github.com/github/spec-kit.git@${SPEC_KIT_TAG}"
fi

# Scaffolding (.specify/templates, scripts, integrations, .claude/skills/speckit-*) is
# git-ignored and regenerated here. .specify/speckit.lock pins the version; hand-owned
# .specify/memory/ is never touched. sudo sidesteps drvfs chmod EPERM on Windows mounts.
SPECKIT_MANIFEST="$WORKSPACE_DIR/.specify/integrations/speckit.manifest.json"
LOCK_FILE="$WORKSPACE_DIR/.specify/speckit.lock"
LOCKED_VERSION=$(jq -r '.speckit_version // "none"' "$LOCK_FILE" 2>/dev/null || echo "none")
rm -rf /tmp/speckit-memory.bak
cp -r "$WORKSPACE_DIR/.specify/memory" /tmp/speckit-memory.bak 2>/dev/null || true
if [[ -f "$SPECKIT_MANIFEST" ]]; then
    sudo env PATH="$PATH" HOME="$HOME" specify integration upgrade claude --script sh --force \
        || echo "⚠️  'specify integration upgrade' did not complete cleanly — run 'specify integration status'."
else
    sudo env PATH="$PATH" HOME="$HOME" specify init --here --force --non-interactive --ignore-agent-tools \
        --integration claude || echo "⚠️  'specify init' did not complete cleanly."
fi
if [[ -d /tmp/speckit-memory.bak ]] && ! diff -rq /tmp/speckit-memory.bak "$WORKSPACE_DIR/.specify/memory" >/dev/null 2>&1; then
    cp -rf /tmp/speckit-memory.bak/. "$WORKSPACE_DIR/.specify/memory/"
    echo "ℹ️  Restored hand-owned .specify/memory/."
fi
NEW_VERSION=$(jq -r '.version // "none"' "$SPECKIT_MANIFEST" 2>/dev/null || echo "none")
if [[ "$NEW_VERSION" != "none" && "$NEW_VERSION" != "$LOCKED_VERSION" ]]; then
    mkdir -p "$(dirname "$LOCK_FILE")"
    jq -n --arg v "$NEW_VERSION" '{speckit_version: $v, integration: "claude"}' > "$LOCK_FILE"
    echo "⚠️  Spec Kit version changed: ${LOCKED_VERSION} → ${NEW_VERSION}. Review and commit .specify/speckit.lock."
    [[ -n "${CI:-}" ]] && exit 1
fi

echo "🌱 Installing PlantUML..."
run_command "sudo apt-get update"
run_command "sudo apt-get install -y plantuml"
run_command "sudo curl -L https://github.com/plantuml/plantuml/releases/latest/download/plantuml.jar -o /usr/share/plantuml/plantuml.jar"

echo "🛠️ Installing commitizen..."
run_command "pip install commitizen"

echo "🔍 Installing SonarQube Scanner dependencies (Java)..."
run_command "sudo apt-get install -y default-jre"

echo "🔒 Installing Snyk CLI..."
# --allow-scripts: Snyk's postinstall fetches the CLI binary (npm >= 11 skips scripts by default).
run_command "npm install -g --bin-links=true --allow-scripts=snyk snyk@latest"

echo "📦 Installing project dependencies (all groups; never updates poetry.lock)..."
run_command "poetry check --lock"
run_command "poetry install --all-groups --no-interaction"

echo "🪝 Installing git hooks..."
# On drvfs/9p mounts chmod on .git/hooks fails; relocate hooks to the container
# filesystem via symlink (a symlink needs no chmod).
if [[ ! -L .git/hooks ]]; then
    NATIVE_HOOKS_DIR="$HOME/.cache/git-hooks/gnucash-importer"
    run_command "mkdir -p \"$(dirname "$NATIVE_HOOKS_DIR")\""
    run_command "rm -rf \"$NATIVE_HOOKS_DIR\""
    run_command "mv .git/hooks \"$NATIVE_HOOKS_DIR\""
    run_command "ln -s \"$NATIVE_HOOKS_DIR\" .git/hooks"
fi
run_command "poetry run pre-commit install --hook-type pre-commit --hook-type pre-push --hook-type commit-msg"

echo "✅ Setup completed."
