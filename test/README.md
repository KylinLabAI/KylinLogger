# test/

Centralized conformance suite — the executable contract for KylinLogger.

Every test belongs to a named suite. Suite directories are **peers** under
`test/`; each non-empty suite has its own runner entry
(`test-automation-guide.md` §2). Empty suites are declared below with their
current status rather than being given a fake runner.

| Suite | Path | What it covers | Runner entry | Platforms / devices |
|---|---|---|---|---|
| Unit | `test/unit/` | published-contract regressions: C ABI surface, manifest/lock, asset-size gate | `python3 -m unittest discover -s test/unit -v` | any host, offline |
| Integration | `test/integration/` | component / API interactions against the local `build/` tree | `python3 scripts/build.py test --lang rust,python,node --strict` | any host, offline (suite currently empty — see its README) |
| E2E | `test/e2e/` | external-consumer sample apps against **published** artifacts | `test/e2e/run-core.sh` (see `test/e2e/README.md`) | PR offline layer, plus `-rcN` / nightly device cells |
| Shared fixtures | `test/fixtures/` | canonical `conformance.json` — **the single cross-language contract** | consumed by `scripts/build.py test` | n/a |
| Shared helpers | `test/tools/` | harness / shared assertion libraries | n/a until a shared helper exists | n/a |
| Performance | — | **Omitted**: no load/soak SLO is defined for the SDK yet; see `test/e2e/README.md` | — | — |

The `performance/` suite is deliberately not created and is recorded here as a
justified omission rather than an unreported gap. `test/integration/` and
`test/tools/` are declared with their current empty status so no suite silently
appears to have run.

`scripts/build.py test` loads `fixtures/conformance.json`, validates it, and
injects it into every wrapper smoke via `KYLIN_CONF_*` (`KYLIN_CONF_SERVICE`,
`KYLIN_CONF_FIELDS`, `KYLIN_CONF_MASK`, `KYLIN_CONF_DENY_KEY`, `KYLIN_CONF_SECRET`)
— so all languages assert the **same** contract (envelope fields, service,
redaction) without a per-language JSON parser.

`test/unit/test_non_interactive_git_env.py` is the committed hermetic gate for
the non-interactive dependency-bootstrap contract. `scripts/build.py test`
executes it unconditionally and fails loud when the case file is missing; the
`python3 -m unittest discover -s test/unit -v` form above is the local
suite-level runner.

Testing runs through the single entry point (SSoT `kylin-sdk-architecture.md`):

```bash
# core unit tests + the listed bindings' smokes; --strict makes a missing
# toolchain fatal (CI always passes it)
python scripts/build.py test --lang rust,python --strict
```

Strategy and per-feature plan: `ta_solution.md`, `ta_plan.md`
(via `docs/engineering/` symlink). All test output goes to
`{system-user-temp}/kylinlogger/<run-id>/` — never the repo tree.
