# kylinlogger (Python wrapper)

Thin Python binding (glue only) over the KylinLogger core C ABI — see
[`../../wrappers/README.md`](../../wrappers/README.md) and
[`../../include/kylinlogger.h`](../../include/kylinlogger.h).

Zero-dependency: `ctypes` (stdlib) loads the core binary at runtime in the
`KYLINLOGGER_LIB` (library file) → `KYLINLOGGER_DIR[/lib]` → OS-loader order. There
is no in-tree fallback path: the repo's single artifact root is `build/`, whose name
is host-dependent, so `scripts/build.py` supplies the variables. No business logic
lives here — all behavior is in the Rust core.

```python
from kylinlogger import init
logger = init(service="my-service", level="info")
logger.info("component", "user updated", {"user_id": 42})
logger.flush()
```

Smoke test against the real core binary:

```bash
python scripts/build.py test --lang python --strict          # the engine exports the env

# ...or by hand, with the directory `build` printed (no in-tree fallback exists):
KYLINLOGGER_DIR=<repo>/build/<os>-<arch>/release python wrappers/python/smoke.py
```
