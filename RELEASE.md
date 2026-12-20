# Release Process

How to cut a release of `gnucash-importer`, end to end. Adapted from sdd-cash-manager's
process (itself from frictionless-architect) to a trunk-based, solo-maintainer repo:
`main` is the only long-lived branch. The `release-runner` agent executes this document
step by step.

## Versioning model

- **The version lives in `pyproject.toml`** (`[project] version`), and `commitizen`
  owns it: `[tool.commitizen]` has `version_provider = "pep621"`,
  `tag_format = "v$version"`. Never hand-edit the version, `CHANGELOG.md` or a `v*` tag.
- **Bump size** is computed from the Conventional Commit history since the last tag
  (`fix:` → patch, `feat:` → minor, `feat!:` / `BREAKING CHANGE:` → major).
- `cz bump --changelog` writes the version into `pyproject.toml`, creates/updates
  `CHANGELOG.md`, makes a bump commit and a tag. The tag is created on the release
  branch, so it is deleted and re-created on `main` after the PR merge (§4, §7).

## Branch model

- Feature work on `feature/**`, fixes on `bugfix/**`, branched from `main`; CI runs on
  their PRs against `main`.
- **Releases go through a `release/v<X.Y.Z>` branch and a PR into `main`.** `main` only
  changes via PR, and a **human** reviews and merges it with a **rebase merge** (the
  only method this repository allows; not squash, which would collapse the bump commit
  into the rest of the branch). Tags are created on `main`, after that merge.

## Preconditions

- Working tree clean, no untracked files that belong in the release.
- On `main`, up to date with `origin/main`, CI green.
- Every commit since the last tag follows Conventional Commits. Verify with the
  `commit-auditor` agent first.
- **No real financial data** (CSV exports, `.gnucash` books, `rules.json`) in the tree
  or history. `git ls-files | grep -Ei '\.(csv|gnucash)$'` must show only
  `tests/fixtures/` files with synthetic data.

## Steps

### 1. Sync and branch

```bash
git fetch origin
git checkout main && git pull --ff-only origin main
git checkout -b release/v<X.Y.Z>     # version from `cz bump --dry-run` (§3)
```

### 2. Security: no unresolved high/critical vulnerabilities

```bash
poetry export -f requirements.txt --without-hashes --all-groups -o build/reqs.txt
poetry run pip-audit -r build/reqs.txt --no-deps --disable-pip
snyk test --package-manager=poetry --severity-threshold=high     # local only; needs SNYK_TOKEN
snyk code test --severity-threshold=high
gh api repos/{owner}/{repo}/dependabot/alerts --paginate -X GET -f state=open
gh api repos/{owner}/{repo}/code-scanning/alerts --paginate -X GET -f state=open   # if enabled
```

If SonarCloud is configured for the repo (`.sonarlint/connectedMode.json`), also confirm
there are no `OPEN` issues on `main`. If anything is not clean, dispatch
`vulnerability-remediator` / `quality-uplift`.

### 3. Refresh documentation and specs

- `docs-uplift`: docstrings, README, `AGENTS.md`, and any diagrams.
- `spec-alignment`: spec-vs-code gap check (report only; action material findings).

Commit anything regenerated: `git commit -am "docs: refresh docs and specs pre-release"`.

### 4. Bump the version and update the changelog (on the release branch)

```bash
poetry run cz bump --dry-run --changelog   # confirm the computed version
poetry run cz bump --changelog             # pyproject.toml, CHANGELOG.md, bump commit, tag
git tag -d v<X.Y.Z>                        # drop the branch-side tag; re-created on main (§7)
```

Review the generated `CHANGELOG.md` entry first (`--increment MINOR` for the first
release).

**First release at the existing version** (no `v*` tags yet and `pyproject.toml` already
holds the version): do not bump. Generate the changelog for the whole history instead,
titled with that version, and commit it as `bump: release version <X.Y.Z>`:

```bash
poetry run cz changelog --unreleased-version "v<X.Y.Z>"
git add CHANGELOG.md && git commit -m "bump: release version <X.Y.Z>"
```

Create no tag on the branch; §7 tags `main` after the merge.

### 5. Run the full quality gate

```bash
bash scripts/pre_push_checks.sh
```

Run once, here, after §3 and §4, so it validates the exact commit that is pushed and
tagged. Dependency bumps are deliberate (`poetry update`); the gate only checks that
`poetry.lock` is in sync.

### 6. Open the release PR (human merge gate)

```bash
git push -u origin release/v<X.Y.Z>    # never force
gh pr create --base main --head release/v<X.Y.Z> --title "bump: version <A> → <X.Y.Z>"
```

Wait until every check is resolved and green, then **stop**. A human reviews and merges
(rebase merge). Never `gh pr merge`, merge locally, or push to `main`.

### 7. Tag `main` after the merge

```bash
gh pr view --json state,mergedAt   # must be MERGED
git fetch origin
git tag -a v<X.Y.Z> -m "bump: version <A> → <X.Y.Z>" origin/main
git merge-base --is-ancestor v<X.Y.Z> origin/main && echo ok
git push origin v<X.Y.Z>           # push only the tag
```

### 8. Create the GitHub release

Build the wheel from a clean copy of the tag on the container filesystem, not from the
workspace in place, and attach it, so a machine without repo access can `uv tool
install` it (`dist/` is gitignored). This also guarantees the wheel holds only what is
in the tag, and sidesteps `poetry build`'s `[Errno 1] Operation not permitted` on a
Windows-mounted workspace (the same `chmod` limitation AGENTS.md documents under "Known
environment quirks"):

```bash
BUILD="$(mktemp -d)"
mkdir "$BUILD/src"
git archive v<X.Y.Z> | tar -x -C "$BUILD/src"
(cd "$BUILD/src" && uv build --wheel --out-dir "$BUILD/dist")
gh release create v<X.Y.Z> --verify-tag --title "v<X.Y.Z>" \
  --notes "<notes from CHANGELOG.md>" "$BUILD"/dist/*.whl
```

Then delete the merged `release/v<X.Y.Z>` branch (`pr-wrapup` skill).

## Not yet configured

**Package publishing.** There is no PyPI project or release workflow; this is a locally
run tool. There is still no PyPI publishing: releases stop after step 8 (tag + GitHub
release), with the wheel attached to the GitHub release as the only artifact.
