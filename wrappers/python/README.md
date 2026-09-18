# kylinlogger (Python wrapper)

Thin Python binding (glue only) over the KylinLogger core C ABI — see
[`../../wrappers/README.md`](../../wrappers/README.md) and
[`../../include/kylinlogger.h`](../../include/kylinlogger.h).

Zero-dependency: `ctypes` (stdlib) loads the core binary at runtime
(`KYLINLOGGER_LIB` / `KYLINLOGGER_DIR`, else the repo build tree, else the OS
loader path). No business logic lives here — all behavior is in the Rust core.

```python
from kylinlogger import init
logger = init(service="my-service", level="info")
logger.info("component", "user updated", {"user_id": 42})
logger.flush()
```

Smoke test against the real core binary:

```bash
scripts/build-script build --release
python wrappers/python/smoke.py
```
