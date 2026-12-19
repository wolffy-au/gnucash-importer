# Security Policy

## Supported Versions

`gnucash-importer` is pre-1.0. Releases are tagged `v$version` (see
[`RELEASE.md`](RELEASE.md)), but only the latest commit on `main` receives security
fixes; earlier tags are not patched.

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues,
discussions, or pull requests.**

Use GitHub's private vulnerability reporting for this repository:

1. Go to the **Security** tab of this repository.
2. Click **Report a vulnerability** under "Reporting".
3. Fill in as much detail as you can.

Alternatively, open a draft security advisory directly at
[Security → Advisories → New draft security advisory](../../security/advisories/new).

### What to include

- A description of the vulnerability and its potential impact.
- Steps to reproduce, or a proof-of-concept.
- The affected component (e.g. CSV parsing, duplicate detection, GnuCash file writing, a
  specific dependency) and, if known, the commit/tag.
- Any suggested mitigation.

### What to expect

- Acknowledgement as soon as reasonably possible, then an assessment and, if confirmed,
  a plan and rough timeline through the advisory thread.
- Credit in the published advisory, unless you prefer to remain anonymous.

Please allow reasonable time to investigate and fix an issue before public disclosure.

## Data handling

This tool handles personal financial data. By design:

- Bank exports and `.gnucash` books are **never committed** (see `.gitignore`); tests use
  only synthetic fixtures under `tests/fixtures/`.
- Writes are dry-run by default; the book is backed up before any `--apply`, and existing
  transactions and splits are never modified.
- AI-assisted categorisation is a planned feature, not yet implemented; it will send
  **only** transaction descriptions and account names to the model, never account numbers,
  balances or the book itself, and will show exactly what will be sent before the first
  call (see `AGENTS.md`).

If you find a path where real financial data could be logged, committed or transmitted
unexpectedly, report it as above.

## Dependency Vulnerabilities

Dependencies are monitored by Dependabot (`.github/dependabot.yml`), `pip-audit` in CI,
SonarQube/SonarCloud in CI (`.github/workflows/ci.yml`), Snyk locally
(`scripts/pre_push_checks.sh` runs `pip-audit`, `snyk test` and `snyk code test`), and the
`vulnerability-remediator` agent.
