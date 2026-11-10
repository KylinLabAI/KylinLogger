# test/integration — component / API interaction suite

Peer suite for tests that cross a component boundary but still run against the
locally built `build/` tree (no published artifacts, no devices).

**Status: intentionally empty.** KylinLogger's integration behaviour is currently
exercised by the per-language wrapper smokes and the cross-language conformance
fixture in `test/fixtures/conformance.json`, both driven by the single build
entry:

```bash
python3 scripts/build.py test --lang rust,python,node --strict
```

This folder exists so a future integration test lands in its own named suite
instead of being mixed into `test/unit/` or `test/e2e/`
(`test-automation-guide.md` §2). No runner is registered until a test exists —
an empty suite is declared here rather than silently reported as passing.
