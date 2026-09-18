# test/

Centralized conformance suite — the executable contract for KylinLogger.

| Path | Purpose |
|---|---|
| `fixtures/` | canonical `conformance.json` (golden inputs/outputs) |

Testing runs through the single engine (SSoT `kylin-sdk-architecture.md`):

```bash
scripts/build-script test --require core,py,rust   # core unit tests + wrapper smokes
```

Strategy and per-feature plan: `ta_solution.md`, `ta_plan.md`
(via `docs/engineering/` symlink). All test output goes to
`{system-user-temp}/kylinlogger/<run-id>/` — never the repo tree.
