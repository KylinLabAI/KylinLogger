# test/

Centralized conformance suite — the executable contract for KylinLogger.

| Path | Purpose |
|---|---|
| `fixtures/` | canonical `conformance.json` (golden inputs/outputs per category E1–E11) |
| `runners/` | per-language runners for the **legacy** adapters (`adapters/*`), being retired |

The **current** architecture (SSoT `kylin-sdk-architecture.md`) tests through the
single engine instead:

```bash
scripts/build-script test --require core,py,rust   # core unit tests + wrapper smokes
```

Strategy and per-feature plan: `ta_solution.md`, `ta_plan.md`
(via `docs/engineering/` symlink). All test output goes to
`{system-user-temp}/kylinlogger/<run-id>/` — never the repo tree.
