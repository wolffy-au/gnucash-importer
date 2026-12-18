---
name: pr-preflight
description: 'Pre-flight checklist for a branch about to become a PR — refresh docs/wiki/diagrams against the real diff, run an autofix pass, confirm the quality/security/commit gates, open the PR as a draft, then watch CI and fix failures before marking it ready for human review. Use for "get this ready for a PR", "preflight this branch", "/pr-preflight".'
allowed-tools: Bash(gh pr create:*)
---

# pr-preflight

Run this on a `feature/**` / `bugfix/**` branch once the code changes are done, before
opening (or pushing further commits to) its PR. It is the mirror image of `pr-wrapup`:
that skill cleans up *after* a PR lands; this one gets a branch *into* PR-worthy shape
first. Narrower than a full release gate (`RELEASE.md`) — scoped to this branch's own
diff, not the whole repo — and lighter than the `scripts/*_weekly.sh` audits, which
review the whole codebase/history on a schedule with a human picking findings.

Nothing here is destructive and everything stays on the current branch: no merges, no
pushes to `main`, no issue/PR state changes. Commit as you go, in focused
Conventional Commits (`commit-message` skill ruleset) — don't bundle the whole preflight
into one commit.

Inputs: nothing required. Optionally a base ref to diff against (default: where the
branch forked from `main`, via `git merge-base HEAD origin/main`).

## 1. Scope the diff

```bash
git fetch origin main
BASE="$(git merge-base HEAD origin/main)"
git diff --stat "$BASE"...HEAD
git log --oneline "$BASE"..HEAD
```

Everything below is scoped to the files this range touches — this is a preflight for
*this branch's* change, not a repo-wide sweep. If the branch is still mid-work (code
changes clearly unfinished), say so and stop; don't run the rest against a half-built
diff.

## 2. Autofix pass

Run the project's own autofix tools over the touched files before any manual review, so
style/lint noise doesn't show up as review comments:

```bash
bash scripts/pre_commit_checks.sh
```

This runs `ruff check --fix`, mypy and the unit suite
(`AGENTS.md` → Commands). It also checks that `poetry.lock` is in sync with `pyproject.toml`
(it never updates the lock). If it reports fixes applied, re-stage and
commit them as their own `style:`/`fix:` commit before continuing. `pre-commit run
--all-files` is the faster equivalent of the hook-level checks CI runs.

For a deeper pass than the lint-level autofix — reuse/simplification/efficiency cleanups
and correctness bugs in the diff itself — run the `code-review` skill with `--fix` scoped
to this branch's diff (this is the `/autofix-pr`-style step: no such slash command exists
in this repo today, so `code-review --fix` is the closest equivalent; if one gets
added later, prefer it here instead):

```text
/code-review --fix HEAD
```

Review what it changed before committing — `--fix` applies findings to the working tree,
it doesn't commit for you.

## 3. Refresh documentation and diagrams for what this branch touched

Scoped versions of the checks `docs_audit_weekly.sh` and `wiki_audit_weekly.sh` run on a
schedule for the whole repo — here, pointed only at this branch's diff:

- **Docstrings / README / feature guides / `AGENTS.md`**: if the diff adds or changes
  public functions, classes, routes, or user-facing behaviour, check their docstrings and
  any prose docs that describe them are still accurate. Use the `docs-uplift` agent,
  scoped to the touched paths (`git diff --name-only "$BASE"...HEAD`), rather than letting
  it sweep the whole repo:
  > "Review only these files for doc drift: `<paths>`. Follow your Steps 2-6."
- **Diagrams**: if the diff touches `architecture/model/` (elements/relationships/views)
  or changes something the model depicts (a router, service, data object, bounded
  context, requirement or spec), update the model YAML (`model-archimate`) and run
  `scripts/model.sh all`, then confirm `scripts/model.sh render --check` passes. Never
  leave stale `.svg`/`.puml`/`.xml` committed alongside changed source; CI fails on it.
  Other PlantUML in the docs goes through `diagram-plantuml`.
- **Wiki**: if the diff touches a file or doc a `wiki/sources.yaml` topic sources from,
  run the `wiki-librarian` skill on just that topic (not a full repo rebuild) so `wiki/`
  doesn't go stale the moment this PR merges. Skip entirely if nothing touched sources a
  topic.

Commit regenerated artefacts separately from the autofix commit, e.g.
`docs: refresh docs/diagrams for <this change>`.

## 4. Spec and model check

- If the branch implements or changes behaviour a spec under `specs/**` describes, confirm
  the spec still matches (or update it) — this is `spec-alignment`'s check, scoped to the
  one spec this branch is for rather than the whole tree.
- If the branch makes a load-bearing choice (new dependency, new architectural boundary,
  a reversal of a prior decision), record it in the feature's `plan.md` / `research.md`
  and, where it changes structure, in `architecture/model/`, rather than leaving it only
  in the code.

## 5. Commit message check

```bash
poetry run python scripts/check_commit_messages.py --range "$BASE"..HEAD
```

Fixes what `commit_audit_weekly.sh` / `commit-auditor` would otherwise flag after the
fact. Reword any non-conforming commit now, while the branch is still yours to rewrite —
`pr-wrapup` and the repo's own hooks assume this is already clean by the time a PR opens.

## 6. Quality and security spot-check

Not a substitute for CI or the weekly `quality_audit_weekly.sh` / `vuln_audit_weekly.sh`
sweeps — just enough to not open a PR with an obvious, already-known issue:

```bash
poetry run ruff check .
poetry run mypy .
gh api repos/{owner}/{repo}/dependabot/alerts --jq '[.[] | select(.state=="open")]'
```

If this surfaces something non-trivial to fix (a real Sonar-style smell, an open
advisory), don't fix it inline here — hand it to `quality-uplift` / `vulnerability-remediator`
and note the follow-up in the PR description rather than scope-creeping the branch.

## 7. Final gate, push, and open the PR as a draft

```bash
bash scripts/pre_push_checks.sh
git push origin HEAD
gh pr create --base main --fill --draft   # or update the existing PR
```

If `pre_push_checks.sh` fails, fix and re-run — don't push a red branch. This is the
only point in this skill that runs the full gate locally. Open as a **draft**: the PR
exists so CI runs against it, but it isn't yet asking anyone for review — that only
happens once §8 is clean.

## 8. Watch CI and fix before requesting review

```bash
gh pr checks --watch
```

CI (`.github/workflows/ci.yml`) re-runs the same suite `pre_push_checks.sh` just ran
locally, plus pre-commit, the architecture-model check, SonarQube and CodeQL. Snyk is not in CI;
`pre_push_checks.sh` already ran it. Don't re-run
`pre_push_checks.sh` (or `pre_commit_checks.sh`) again in this loop — it's slow (behave,
coverage pytest) and CI is about to tell you the same thing. For any failing check:

```bash
gh run view --log-failed
```

Fix the cause on this branch with the narrowest tool that confirms the fix — re-run just
the specific failing check locally (e.g. `poetry run pytest <failing test file>`,
`poetry run ruff check <file>`) rather than the whole gate — then commit (small, focused
— same Conventional Commits discipline as everywhere else in this skill), push, and
re-watch CI. Repeat until green. Only fall back to a full local `pre_push_checks.sh` run
if CI itself is flaking in a way that makes watching it unproductive.

Stop and hand back instead of looping forever if a failure is genuinely outside this
skill's remit (unrelated flake, missing secret, a fix that would need a major/breaking
dependency bump) — report it in the PR description rather than forcing a fix.

Once every check is green, mark the PR ready for human review:

```bash
gh pr ready
```

This is the point the branch is actually asking someone to look at it. Before this,
nothing here requests review.

## Guardrails

- Everything stays on the current branch; never touch `main` directly from here.
- Scope every check to this branch's diff (`git merge-base HEAD origin/main`), not the
  whole repo — that's what the weekly audits and `RELEASE.md`'s release gate are for.
- Commit in small, focused Conventional Commits as each step finishes, not one giant
  "preflight" commit.
- If a step surfaces something bigger than this branch's scope (a repo-wide doc gap, a
  structural refactor idea, a vulnerability in an unrelated dependency), note it as a
  follow-up rather than pulling it into this PR.
- Don't push and open the PR (§7) until §§2-6 are clean.
- `pre_push_checks.sh` runs once, in §7, before the first push. The §8 fix/push/re-watch
  loop checks only the specific thing that failed, not the whole gate again — CI already
  reruns it in full.
- The PR opens as a **draft** and only gets marked ready (§8) once CI is green — never
  call `gh pr ready` while a check is still red or hasn't run yet.
- Never merge; `pr-preflight`'s job ends at `gh pr ready` — the merge decision stays human.
