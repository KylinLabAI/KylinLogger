# test/tools — shared harness helpers

Shared, test-only helpers used by more than one suite. Deliberately free of
production code and of per-suite duplication
(`test-automation-guide.md` §2).

**Status: intentionally empty.** The reusable harness that exists today lives in
`test/e2e/lib/` (`runner.py`, `normalize`) because it is E2E-specific; shared
cross-suite fixtures live in `test/fixtures/conformance.json`. Neither is moved
here by a standards-alignment task — moving them would churn every sample app's
import path without changing behaviour. This folder is the landing place for the
next genuinely shared helper.
