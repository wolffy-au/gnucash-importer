# Development Guidelines

Orients agents and people doing **development work on this repo**. To run the tool, read
[`README.md`](README.md). Tooling (devcontainer, pre-commit, Claude agents/skills, release
process) is adapted from [sdd-cash-manager](https://github.com/wolffy-au/sdd-cash-manager),
scaled down: this is a small single-purpose CLI, not a layered product.

## What this is

CLI that reads a bank CSV export, categorises each transaction (explicit rules first, AI
fallback with confidence scores and human approval), skips duplicates, reconciles balances,
and writes into a GnuCash book. Local, single-user: no API, no database, no web UI.

## Active Technologies

- Python 3.12 (`>=3.12,<3.13`), Poetry. `defusedxml` reads the book's accounts (`book.py`:
  streaming, read-only, plain or gzip XML). `gnewcash` was dropped entirely (not a
  dependency): it can't load books with lots (pbromwelljr/gnewcash#49), and its own writer
  would have rewritten every transaction in the book rather than appending; the write path
  uses a minimal, purpose-built writer instead (see `specs/002-mvp-import-reconcile/research.md`).
- Tests: `pytest` + `pytest-cov` (80% gate in CI). Lint/types: `ruff`, `mypy` (strict).
- Security: `pip-audit` (CI), Snyk (local), Dependabot, SonarQube/SonarCloud (CI).
- Process: Spec Kit (`.specify/`, `speckit-*` skills), Claude Code agents/skills, commitizen.

## Project Structure

```text
src/gnucash_importer/   # cli, parsers/, book, duplicate, import_write, reconcile, mapping,
                        # summary, models, errors
tests/                  # one test_<module>.py per module, positive + negative cases
tests/fixtures/         # SYNTHETIC data only
scripts/                # pre_commit_checks.sh, pre_push_checks.sh, check_commit_messages.py
specs/                  # Spec Kit feature specs (001-bank-csv-parser, 002-mvp-import-reconcile,
                        # 003-imbalance-adjustment, 004-transfers-and-rules)
.claude/                # tracked agents/ and skills/ (everything else there is local)
.specify/               # Spec Kit: memory/ and speckit.lock tracked, scaffolding regenerated
```

## Commands

```bash
poetry install --all-groups          # project + every dependency group
poetry run pytest                    # full suite with coverage
bash scripts/pre_commit_checks.sh    # fast gate: lock sync, ruff, mypy, pytest
bash scripts/pre_push_checks.sh      # full gate: + 80% coverage, no-financial-data check, pip-audit, Snyk
pre-commit run --all-files           # the hook-level checks CI runs
```

`scripts/pre_commit_checks.sh` never updates `poetry.lock`; it fails if the lock is out of
sync with `pyproject.toml`. Run `poetry lock` (or `poetry update <pkg>`) deliberately.

**Snyk runs locally only** (needs `SNYK_TOKEN` in the environment or the gitignored `.env`);
the gate skips it with a warning when no token is set.

## Hard rules

- **Never commit real financial data**: bank exports, `.gnucash` books, `rules.toml`. Tests use
  synthetic fixtures. `.gitignore` and `pre_push_checks.sh` enforce this; do not weaken either.
- **Writes are dry-run by default.** The book is backed up before any `--apply`, and existing
  transactions are never modified.
- **AI categorisation** sends only transaction descriptions and account names, never account
  numbers, balances or the book, and shows the payload before the first call.
- **Poetry only** for dependencies.
- Duplicate detection groups by `(amount, date, normalised description)`, is count-aware
  (two real identical purchases are legitimate) and compares against the book, not just
  the batch. Use the bank's transaction id when present. A row matching an existing,
  `online_id`-free split's date and description but not its amount classifies as
  `AMOUNT_MISMATCH`; it is only ever corrected in place, and only with `import`'s opt-in
  `--allow-imbalance-adjustment --apply`, never written as a separate new transaction.

## Conventions

- **Conventional Commits**, enforced by commitizen and `scripts/check_commit_messages.py`
  (scopes in `.claude/skills/commit-message/references/standard.md`). Use the
  `commit-message` skill, and `commit-auditor` before a PR. `cz bump --changelog` owns the
  version, `CHANGELOG.md` and tags (`v$version`).
- **Branching:** trunk-based. `main` only changes via PR; work on `feature/**` or
  `bugfix/**` (Spec Kit: `feature/NNN-short-name`). Releases go through `release/vX.Y.Z` and a
  human-merged PR ([`RELEASE.md`](RELEASE.md)).
- **Rebase merges only, never a merge commit.** The repo is configured for rebase merging; a
  two-parent merge commit on `main` (even a content-only no-op one) violates that and must be
  undone. Landing another branch's work on `main` directly (not through a GitHub-merged PR):
  rebase or fast-forward onto `main`'s tip, never `git merge --no-ff`.
- Tests: one `tests/test_<module>.py` per module, positive and negative cases.
- Feature work may be spec-driven: `speckit-specify` → `speckit-plan` → `speckit-tasks` →
  `speckit-implement`, against `.specify/memory/constitution.md`. During
  `speckit-implement`, tasks marked [P] may be run in parallel by subagents, each limited to
  its task's files; the main session checks their work and runs the gate before the next task.
- Specs and plans carry PlantUML UML diagrams: consider all 14 UML types per feature and
  record which are used ([`specs/TECHNICAL.md`](specs/TECHNICAL.md#uml-diagrams-in-specs)).
- Before a PR run the `pr-preflight` skill; after it merges, `pr-wrapup`.

## Known environment quirks

- **drvfs/9p workspace, `chmod`/`chown` → EPERM:** when the devcontainer workspace is
  bind-mounted from a Windows drive, chmod fails (git lockfiles, `sed -i`,
  `specify integration upgrade`). Prefix a genuinely failing command with `sudo`.
  `post-create.sh` relocates `.git/hooks` to the container filesystem for this reason.

## Skills & agents

Catalogued in [`.claude/skills/README.md`](.claude/skills/README.md) and
[`.claude/agents/README.md`](.claude/agents/README.md). Some were ported with infrastructure
this repo does not have (ArchiMate model, wiki, behave); they are marked **dormant** there.
Release procedure: [`RELEASE.md`](RELEASE.md). Security policy: [`SECURITY.md`](SECURITY.md).
