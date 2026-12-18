# Pull Request

## Summary

<!-- One or two sentences: what is changing and why. "Closes #NN" for any issue. -->

## What changed / approach

<!-- Concrete bullets of the actual change. -->

## Test plan

<!-- What was actually run and its result, not what should be run. -->

- [ ] `bash scripts/pre_commit_checks.sh` passes
- [ ] `bash scripts/pre_push_checks.sh` passes (80% coverage gate, pip-audit)
- [ ] New/changed behaviour has positive and negative tests in `tests/test_<module>.py`
- [ ] No real bank exports or `.gnucash` files committed (synthetic fixtures only)
- [ ] CI green

## Follow-ups (not in this PR)

<!-- Anything explicitly deferred. Delete if none. -->
