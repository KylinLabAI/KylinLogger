# test/

Centralized conformance suite — the executable contract for KylinLogger.

| Path | Purpose |
|---|---|
| `fixtures/` | canonical `conformance.json` — **the single cross-language contract** |

`scripts/build.py test` loads `fixtures/conformance.json`, validates it, and
injects it into every wrapper smoke via `KYLIN_CONF_*` (`KYLIN_CONF_SERVICE`,
`KYLIN_CONF_FIELDS`, `KYLIN_CONF_MASK`, `KYLIN_CONF_DENY_KEY`, `KYLIN_CONF_SECRET`)
— so all languages assert the **same** contract (envelope fields, service,
redaction) without a per-language JSON parser.

Testing runs through the single entry point (SSoT `kylin-sdk-architecture.md`):

```bash
# core unit tests + the listed bindings' smokes; --strict makes a missing
# toolchain fatal (CI always passes it)
python scripts/build.py test --lang rust,python --strict
```

Strategy and per-feature plan: `ta_solution.md`, `ta_plan.md`
(via `docs/engineering/` symlink). All test output goes to
`{system-user-temp}/kylinlogger/<run-id>/` — never the repo tree.
