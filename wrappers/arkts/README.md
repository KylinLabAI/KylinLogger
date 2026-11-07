# wrappers/arkts — ArkTS (HarmonyOS / OpenHarmony) binding

Thin ArkTS wrapper over the KylinLogger core C ABI. Glue only (SSoT
`kylin-sdk-architecture.md` §4): the ArkTS facade converts types and maps error
codes to exceptions, a small NAPI bridge forwards every call to
`libkylinlogger.so`, and the Rust core owns all behaviour.

```
wrappers/arkts/
  build-profile.json5            project (products + module list)
  hvigorfile.ts                  project (appTasks)
  hvigor/hvigor-config.json5     hvigor modelVersion
  oh-package.json5               project package
  AppScope/                      app scope required by the project model
  kylinlogger/                   the HAR module
    build-profile.json5          externalNativeOptions -> CMakeLists.txt
    hvigorfile.ts                module (harTasks)
    oh-package.json5             @kylinlab/kylinlogger
    Index.ets                    public entry (re-exports the facade)
    src/main/module.json5        type: har
    src/main/ets/KylinLogger.ets ArkTS facade (Logger, init, coreVersion, ...)
    src/main/cpp/napi_init.cpp   NAPI bridge over the 12 exported C ABI functions
                                 (`free_string` stays internal: the bridge frees
                                 the only owned string it returns)
    src/main/cpp/CMakeLists.txt  builds libkylinlogger_napi.so
    src/main/cpp/types/...       index.d.ts for the bridge
    src/main/cpp/libs/arm64-v8a/ core .so drop point (git-ignored)
```

## Prerequisites

- DevEco Studio with the HarmonyOS/OpenHarmony SDK (API 21 / 6.0.1 verified).
- Rust target `aarch64-unknown-linux-ohos` (`rustup target add aarch64-unknown-linux-ohos`).
- `OHOS_SDK_ROOT` pointing at the SDK's `native` parent, e.g.
  `C:\Program Files\Huawei\DevEco Studio\sdk\default\openharmony`.

## Build the core slice

```
python scripts/build.py --config release build --lang rust --platform ohos-arm64 --allow-cross
```

On Windows the script drives DevEco's `native/llvm/bin/clang.exe` with
`--target=aarch64-linux-ohos` and `--sysroot=<sdk>/native/sysroot` through
`CARGO_ENCODED_RUSTFLAGS`, so SDK paths containing spaces work. The staged
artifact is `build/ohos-arm64/release/lib/libkylinlogger.so`.

## Build the HAR

Point CMake at the staged core, then assemble the library module from this
directory (`hvigorw` ships inside DevEco Studio at
`tools/hvigor/bin/hvigorw.bat`):

```
set KYLINLOGGER_OHOS_LIB=<repo>\build\ohos-arm64\release\lib\libkylinlogger.so
hvigorw assembleHar --mode module -p module=kylinlogger@default -p buildMode=release --no-daemon
```

The HAR lands in `kylinlogger/build/default/outputs/default/kylinlogger.har`.
hvigor packages the shared dependencies under `package/libs/arm64-v8a/`:
`libkylinlogger_napi.so` (this bridge), `libkylinlogger.so` (the core) and
`libc++_shared.so`. The core travels with the HAR because CMake links it as a
shared dependency, so a consumer does not have to supply it separately.

## Usage

```ts
import { init, coreVersion, propagationHeader } from '@kylinlab/kylinlogger';

const logger = init({ service: 'demo', level: 'info', dest: 'file,console' });
logger.info('app', 'started', { pid: 1 });
logger.child('worker').debug('loop', 'tick');
logger.withTrace('trace-1', 'span-1', () => logger.warn('app', 'slow'));
logger.flush();
logger.close();
```

## Run on a device

`hdc list targets` must show a HarmonyOS device or emulator. The sample app is
not part of this plan phase; routing the facade to a device is the residual item
tracked in `test/e2e/baseline.md`.

## Limits

- `abiFilters` is `arm64-v8a` only: the OHOS device and emulator slices expected
  by the SDK are `arm64-v8a`; no x86_64 OHOS core slice is produced on this host.
- The bridge exposes `queueDropped` as a `number` (double): exact up to 2^53.
- Handles are NAPI externals; callers own them and must call `close()`/`destroy`
  exactly once.
