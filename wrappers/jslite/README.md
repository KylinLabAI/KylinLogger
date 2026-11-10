# wrappers/jslite — browser / js-lite wrapper (WASM)

A thin ESM wrapper over the **WASM build of the same Rust core**. It contains
only string marshalling into the module's linear memory, handle lifecycle and
C-ABI error-code → `KylinLoggerError` mapping. All logging behaviour lives in
`core/` (`kylin-sdk-architecture.md` §2 / §4).

**No pure-JS fallback.** `loadCore()` throws `KylinLoggerError` when the WASM URL
is missing, the bytes cannot be fetched/instantiated, or the module does not
export `memory` plus all 13 symbols of the stable C ABI declared in
`include/kylinlogger.h`. A missing or unloadable native core is a hard error,
never a cue to reimplement core logic in JavaScript.

## Public surface

```js
import { loadCore } from '@kylinlab/kylinlogger-jslite';

const core = await loadCore({ wasmUrl: './wasm/kylinlogger.wasm' });
console.log(core.version(), core.propagationHeader(), core.nativeLoaded);
const logger = core.create({ service: 'my-app', level: 'info' });
logger.log('info', 'component', 'hello', { user_id: 42 });
logger.flush();
logger.destroy();
```

`loadCore()` also accepts a precompiled `WebAssembly.Module`, an injectable
`fetchImpl` and an `imports` object for offline/test hosts. `KylinLoggerCore`
offers `version`, `propagationHeader`, `create`, `withTrace` and `nativeLoaded`;
`KylinLoggerHandle` offers `log`, `setLevel`, `child`, `flush`, `queueDropped`
and `destroy`.

Strings are UTF-8 encoded with an explicit NUL terminator into a reserved 64 KiB
linear-memory page (ABI v1 uses `const char*`). This is type conversion only —
no logging policy. Inputs above the arena size are a hard error.

## Asset and versioning

`package.json` declares the `browser` (and `node`) export condition and carries
the same version as the core. `scripts/build.py --lang js-lite` stages this
wrapper plus `wasm/kylinlogger.wasm` (compiled from the SAME Rust core) into
`kylinlogger-<version>-jslite-any.tar.gz`; WASM is platform-independent, so the
asset is addressed as `any` (Architecture §3). The `test/` folder is excluded
from published bytes.

## Offline verification

```bash
python3 scripts/build.py test --lang js-lite --strict
```

That script-owned gate runs `node --test wrappers/jslite/test/offline.mjs`:
native-load assertion, C ABI identity, create/use/destroy lifecycle, UTF-8
string marshalling, and hard-failure on a missing/unloadable/incomplete core.
Under `--strict` the gate **refuses to run** unless a real
`build/wasm32/<config>/lib/kylinlogger.wasm` exists (produced by
`build --platform wasm32 --lang rust --strict`), so the real-core case can
never be silently skipped. It then exercises the same public API against the
**real** WASM bytes. There is no npm `test` script in the published package —
`test/` is excluded from the asset; `build.py` is the single entry point.

`test/e2e/samples/sampleMacWasmTest/` is the CLI-first browser sample: it
resolves only the installed published asset through an import map, emits a
canonical `results` payload plus a separate environment report, and returns
exit 0/1/2. `.github/workflows/e2e-verify.yml`'s `e2e-web` job drives it under
`--strict`.

## Known limitations / follow-ups

- The wasm32 core currently has no browser host clock or sink: `std::fs` and
  `SystemTime` compile but `log()` traps in a bare `wasm32-unknown-unknown`
  runtime. The offline E2E therefore exercises the string-free C ABI subset
  (identity + lifecycle); the full shared C01..C09 case set needs a
  host-provided clock/sink (TODO-001 / a follow-up core task).
- A true headless-browser run across Chromium, Firefox and WebKit (Playwright)
  still needs browser provisioning; this task delivers the app + the
  script-owned strict CI cell, not a triggered CI run or a published release.
- Shared reviewed goldens and byte-identical cross-language parity for the
  browser cell are part of the E2E-matrix work, not this wrapper.
