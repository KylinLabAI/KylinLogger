# adapters/

Thin per-language adapters, each an independent package wrapping the product's
existing logger (contract §7 primary SDK) and implementing the KylinLogger
modules from `core_module_design.md`.

| Adapter | Wraps | Modules implemented |
|---|---|---|
| `ts/` | pino 9.x | adapter, envelope, level-gate, trace-context, device-id, async-queue, redaction-sink, destinations, path-resolver |
| `python/` | loguru 0.7.x | same module set, Python-native |

Rules:

- Each adapter is standalone — no cross-adapter runtime dependency.
- Redaction is always delegated to KylinMask `logger-v1`; never a local
  deny-list (see AGENTS.md).
- KylinMask is consumed binary-only from KylinArtifacts via the gitignored
  `vendor/kylinmask/` cache (`python tools/build.py kylinmask-pull`) — never a
  source checkout; see tools/README.md.
- Shared canonical fixtures live in `test/fixtures/`; both adapters keep them
  green.
