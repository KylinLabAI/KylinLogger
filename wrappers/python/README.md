# kylinlogger (Python wrapper)

Thin Python binding (glue only) over the KylinLogger core C ABI — see
[`../../wrappers/README.md`](../../wrappers/README.md) and
[`../../include/kylinlogger.h`](../../include/kylinlogger.h).

Zero-dependency: `ctypes` (stdlib) loads the core binary from the package-owned
bundle (`<package>/native/`, then the installed prefix's `lib/`/`bin/`). No
environment variable locates a module. No business logic lives here — all behavior
is in the Rust core.

```python
from kylinlogger import init
logger = init(service="my-service", level="info")
logger.info("component", "user updated", {"user_id": 42})
logger.flush()
```

Smoke test against the real core binary:

```bash
python scripts/build.py test --lang python --strict          # stages the core into the package bundle

# ...or by hand, after a build staged the core into wrappers/python/native/:
python wrappers/python/smoke.py
```
