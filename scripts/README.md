# kylinlogger in-repo build script

The **single build entry point** shared by local + CI. The command an engineer runs locally is exactly what the CI runner runs
(ScriptContract §0 / §2; Engine §4.1). Path: `scripts/build.py`.

Architecture it builds (SSoT `kylin-sdk-architecture.md` §2): **one Rust core** (`core/`) exporting the C ABI
(`include/kylinlogger.h`) + **thin glue wrappers** (`wrappers/<lang>/`). All computation lives in the core; the wrappers
only convert types, own the handle lifecycle, and map error codes.

## Subcommands (ScriptContract §2; missing any one is non-compliant)

| Call | Purpose | Network |
|------|---------|:---:|
| `build.py build --platform <p> --version <v> [--lang …] [--strict]` | build the core and/or the bindings; artifacts land in `build/<p>/<c>/` | No |
| `build.py test [--lang …] [--version <v>] [--strict]` | the core's own tests + every binding's smoke, against the REAL core binary | No |
| `build.py clean[:artifact\|:obj\|:cache\|:all]` | graded cleanup | No |
| `build.py package --platform <p> --version <v> [--allow-cross]` | collect + name-check the deliverables into `build/dist/` (delivery staging root) | No |
| `build.py publish --version <v> [--platform <p>] [--allow-cross] [--strict] [--kylinartifacts-dir DIR]` | publish every `build/dist/` asset to KylinArtifacts (the only step that necessarily touches the network) | Yes |

## Parameters (ScriptContract §3)

| Parameter | Rule | Anchor |
|-----------|------|--------|
| `--lang` | language subset; full value set: ScriptContract §3.1; the value → asset-token mapping in this section is the sole authority (copy: `app-release-build-script-creator/references/lang-token-map.md`) | §3.1 |
| `--platform` | `any` or `<os>-<arch>`; defaults to the **host-native** target when omitted — CI's `build`/`package` steps pin it explicitly, while `test` runs host-native and `publish` reads the already-staged `build/dist/`; anything outside the set errors directly, no silent downgrade | §3.2 |
| `--version` | CI passes an exact v-prefixed version, strictly consistent with the source tag; when omitted, read the repo package manifest (a `dev` fallback is an anti-pattern) | §3.3 |
| `--strict` | **required for CI**: missing toolchain = fatal; also makes the tag == manifest gate fatal; local best-effort (prints `skip [lang]`) | §3.4 |
| `--allow-cross` | `build`/`package` open non-host-native targets within the Engine §3 matrix. **Never required for `--platform any`** (host-independent, nothing to cross-compile). `publish` only reads the already-staged `build/dist/` (no cross-compile), so it accepts `--allow-cross` but does not act on it | §3.2 |

`--config {debug,release,relwithdebinfo,minsizerel}` (OutputFolder §3.3, default `release`) is a global option.
Rust has no fine-grained configs, so only `debug` is unoptimized.

### Declared `--lang` set (this repo)

`LANGS = ("rust", "python", "node", "cpp", "dart", "kotlin", "go", "swift")`; `BUILD_ORDER = ["rust"]`
(the core is the native library every binding loads at runtime, so it is built first).

| `--lang` | `wrappers/` dir | Binding mechanism | Produces |
|---|---|---|---|
| `rust` | `rust/` (+ the core in `core/`) | `libloading` runtime load / direct crate | the **native core** package |
| `python` | `python/` | `ctypes` (stdlib) | `-python-any.tar.gz` |
| `node` | `ts/` | `koffi` (Node FFI) | `-ts-any.tar.gz` |
| `cpp` | `cpp/` | header-only RAII, links the C ABI | `-c++-any.tar.gz` |
| `dart` | `dart/` | `dart:ffi` | `-dart-any.tar.gz` |
| `kotlin` | `kotlin/` **+** `java/` | Kotlin/JVM facade over `java.lang.foreign` | `-kotlin-any.tar.gz` **and** `-java-any.tar.gz` |
| `go` | `go/` | `cgo` | `-go-any.tar.gz` |
| `swift` | `swift/` | C interop (SwiftPM) | `-swift-any.tar.gz` |

`jslite/` is **not declared**: it needs a WASM core build and the core spawns a drain thread, so it cannot ship yet
(`wrappers/jslite/README.md`). `java` has no independent `--lang` entry — ScriptContract §3.1 requires it to be produced
by the `kotlin` module (a separate entry point would only produce a second class tree), and `--lang kotlin` therefore
verifies the Java binding too. `--lang cpp` produces the asset token **`c++`** (never `-cpp-`).

**Verification level per `--lang`** (what `test` actually proves — no step is ever a silent pass):

| `--lang` | What `test` proves |
|---|---|
| `rust` | `cargo test` on the core **and** the Rust binding's runtime smoke |
| `python`, `node`, `dart` | a runtime smoke against the **REAL** core binary |
| `kotlin` | the **Java** binding's smoke (the JVM content §3.1 assigns to this module); the Kotlin facade on top of it is additionally compile-checked when `kotlinc` is present — `kotlinc` has no first-party CI provisioning action, so its absence is reported as an explicit `notice`, never counted as a pass |
| `cpp`, `go` | a compiled smoke (needs `cmake`+compiler / `go`+cgo C compiler) |
| `swift` | a compile check (`swift build` against the C ABI header) — there is no Swift smoke runner yet |

Any repo-added `skip` (missing wrapper directory, `Package.swift`, `cmake`, `javac`, …) is **fatal under `--strict`**
as well: CI may never be green while a declared piece is unverified.

**Static checks (deliberate scope).** The contract has no `lint` subcommand — static checks belong to `test` — but
this repo's `test` carries **no** `cargo fmt --check` / `cargo clippy -D warnings` gate: the existing tree does not
currently satisfy either (rustfmt re-formats ~2 files; clippy reports 17 pre-existing lints), so adding them would make
CI red for reasons unrelated to any change. Enforcing them is a separate, tracked cleanup; until then the core's
compilation + 19 unit tests are the static/unit evidence, and `AGENTS.md`'s clippy bar stays a manual developer rule.

### Asset naming (PackageConfig §2)

```
kylinlogger-<version>-<platform>.tar.gz              # the native core: lib/<os>/<arch>/ + include/ + kylinlogger.json
kylinlogger-<version>-<language>-any.tar.gz          # a binding: wrappers/<name>/ + include/ + kylinlogger.json
```

`<version>` is the EXACT v-prefixed version (`v0.1.0` / `v0.1.0-rc1`), `<platform>` is `any` or `<os>-<arch>` with arch
tokens `x64` / `arm64` only (never `amd64`). A staged file that already carries the canonical name is copied **verbatim**
by `package`, so a binding is never renamed down to the App form.

#### In-package metadata (`kylinlogger.json`, PackageConfig §6.1 / §6.6)

Both assets carry a `kylinlogger.json` at the package root:
`{ product, version, platforms[], files[{path, sha256}], dependencies[] }`. It is written **last**, so `files[]` covers
every other staged file and excludes the manifest itself (`platforms` is an array; a binding passes `["any"]`).

`dependencies` is the package's own **runtime** requirement list, sourced from this repo's `kylinartifacts.json` and
reduced to `{product, version}`. The placement keys `platform` / `link` / `link_mode` are the CONSUMER's decision and
never travel inside the package. KylinLogger declares `kylinmask` because the redaction sink loads it at runtime — so a
consumer declares only `kylinlogger` and `kyart install` resolves the whole closure (linking `vendor/kylinmask` beside
`vendor/kylinlogger`). A package with no runtime requirement omits the field.

#### `--version` manifest resolution (ScriptContract §3.3)

With `--version` omitted the script probes the repo's **own** manifests and takes the first compliant, `v`-normalized
hit. KylinLogger's canonical version lives in **`core/Cargo.toml`**, and the root **`VERSION`** file mirrors it (the
plain-version-file tier). Because this SDK ships one manifest per language, `EXTRA_VERSION_MANIFESTS` also declares
`wrappers/rust/Cargo.toml`, `wrappers/ts/package.json`, `wrappers/python/pyproject.toml`,
`wrappers/python/kylinlogger/__init__.py` (its `__version__` ships inside the package) and
`wrappers/dart/pubspec.yaml`. Nothing available → **hard failure** (never a silent `dev`).

> **Bump them together.** A release must bump the root `VERSION` file **and every one of those manifests** — they are
> all compared by the gate below, so a single stale binding manifest fails the run under `--strict` instead of shipping
> a package whose contents contradict its tag.

#### Tag == manifest gate (Engine §3 / ScriptContract §3.3)

When `--version` IS supplied (CI always forwards the source tag), the script compares it against **every** declared
manifest (the core **and** all five per-language wrapper declarations): the release core of the tag (`v0.1.0-rc1` →
`0.1.0`) must equal the release core each manifest declares.
A mismatch is a **warning** locally and **fatal** under `--strict` — so CI fails a drifting tag while a developer
mid-bump is not blocked. This is why the root `VERSION` file and **every** declared manifest must be bumped together
(the full list is in the section above). The gate lives in the script; the workflow YAML never inlines a version
comparison.

#### `package` sources (`PACKAGE_SOURCES` = `("pkg",)`, OutputFolder §0)

KylinLogger wraps every deliverable into `pkg/` as `<product>-<version>[-<language>]-<platform>.tar.gz`, so only `pkg/`
is delivery-ready. Collecting `bin`/`lib` would publish the intermediate `.dll` / `.dylib` / `.so` / `.lib` as assets.

#### `publish` environment (ScriptContract §2.5)

`publish` is the ONLY network step and the ONLY publish endpoint; it attaches `--release-type` itself
(`-rcN` ⇒ `non-official`) so callers never pass it (Engine §4.4). It parses `<product>` / `<version>` / `<language>` /
`<platform>` out of EACH asset's own name (never from a `PRODUCT`-prefix filter) and drives
`kyart publish --product <p> --version <v> --platform <slot> --file <asset>`. The KylinArtifacts CLI is resolved from
`KYLINARTIFACTS_DIR`, else `$KYLIN_OPC_DIR/KylinArtifacts`, else auto-provisioned into `build/.cache/kylinartifacts`
— it is **not** a package-manager install. Missing CLI or missing assets ⇒ **hard failure**.

#### `publish` slot (`--platform`) — composite for language bindings

The store's `platform` field **is** the delivery slot, and it is also what the store derives the published asset name
from: `<product>-<version>-<platform>.<ext>`. A language binding is therefore addressed by the **composite slug**
`<language>-<platform>` (KylinArtifacts README: "SDK bindings use a composite slug"; its `publish.py: PLATFORM_RE`
accepts `any` or a hyphenated slug; the sibling SDK's publish forwards the same remainder). So
`kylinlogger-<v>-python-any.tar.gz` is published with `--platform python-any` and lands as
`kylinlogger-<v>-python-any.tar.gz`, while a native core keeps its own slug (`darwin-arm64`, `linux-x64`, …).

> Passing the bare `<platform>` (i.e. just `any`) for a binding collapses **every** language of one version onto ONE
> store asset — the first pre-release published 8 bindings and the store kept only `kylinlogger-v0.1.0-rc1-any.tar.gz`,
> silently losing 7 of them.

**Known gap — the `c++` token.** The store's slot grammar (`[a-z0-9]+(-[a-z0-9]+)*`) cannot express `c++`, so that one
binding is published under the bare `any` slot with a **loud warning** instead of inventing a `cpp-any` synonym (the
`--lang` → token table forbids it). Resolve it either by extending the store's slot grammar or by shipping the
header-only C++ wrapper inside the native core packages (the fleet's existing pattern).

### `--strict` two-tier semantics (ScriptContract §3.4)

| Mode | When toolchain missing | Usage |
|------|------------------------|-------|
| default (local) | prints `skip [lang]`, continues with other languages | runs on any machine |
| `--strict` (CI) | **fatal error**, fails immediately | ensures CI is not "green but missing pieces" |

### `clean` gradient (OutputFolder §6.2)

| Form | Action | Clears `build/.cache` |
|------|--------|:---:|
| `clean` (default) | `rm -rf build/<p>/<c>` | **No** |
| `clean:artifact` | clears `bin` / `lib` / `pkg` / `stage` / `build/dist` (delivery staging root) | **No** |
| `clean:obj` | clears `obj` / `gen` | **No** |
| `clean:cache` | `rm -rf build/.cache` | Yes (only this tier, and explicit) |
| `clean:all` | `rm -rf build` | Yes (full restart) |

> Red line: the default `clean` **must not** delete `build/.cache`, otherwise every clean triggers a full re-download of dependencies.

## Output layout (OutputFolder §0 / §2)

```
build/
├─ .cache/<tool>/                      # dependency cache: the only directory that should be cached by default
│                                      # (npm/ , pub/ , go-build/ — the toolchain caches this script redirects)
├─ host/<config>/{obj,bin}             # build-machine tools (used during cross-compilation)
└─ <platform>/<config>/{gen,obj,lib,bin,stage,test,pkg}
│     ├─ obj/cargo/                     # CARGO_TARGET_DIR — the Rust core's intermediates
│     ├─ lib/                           # the native library FILE (KYLINLOGGER_LIB = lib/<name>;
│     │                                 #   KYLINLOGGER_DIR = this <config> root — the two forms
│     │                                 #   the wrappers probe, both set by `build` (printed) and `test`)
│     ├─ stage/                         # install prefix: include/ + lib/<os>/<arch>/
│     ├─ test/                          # every `test` subcommand's redirected working tree
│     └─ pkg/                           # the delivery-ready tarballs (output of `build`)
└─ dist/                                # SINGLE delivery-staging root: output of `package`, input of `publish`
```

There is no module-level `target/`, `dist/`, or `out/` in this repo — every toolchain output is redirected beneath `build/`.

## host → target matrix (Engine §3 · sole authority) and the producible gate

| Build host | Matrix envelope | KylinLogger producible |
|---|---|---|
| macOS | `darwin-arm64` `darwin-x64` `ios-*` `android-*` `linux-*` `ohos-arm64` `wasm32` | `darwin-arm64` `darwin-x64` `linux-*` |
| Windows | `windows-x64` `android-*` `ohos-arm64` | `windows-x64` |
| Linux | `linux-x64` `linux-arm64` `android-*` `ohos-arm64` `wasm32` | `linux-x64` `linux-arm64` |

`PRODUCIBLE_SLUGS` is the intersection with what this repo actually ships. A slug inside the envelope but outside it
(e.g. `ios-arm64`, `android-x64`) fails at argument time with a one-line reason instead of mid-build at a missing linker
(Engine §3 "fail fast, not deep"). `any` (the bindings) is host-independent and never needs `--allow-cross`.
CI runs one native runner per OS and covers the whole production matrix from there, so it always passes `--allow-cross`.

## KylinMask (one-way binary dependency)

The core's redaction sink delegates to the **published KylinMask binary package** (`KYLINMASK_DIR` / `KYLINMASK_LIB` /
`KYLINMASK_PROFILE`); it is never built from source here. The package is consumed via the canonical KylinArtifacts
consumer flow, **not** by cloning the KylinArtifacts git repo or hand-copying a binary:

```bash
# Declares kylinmask@v0.1.0-rc1 in kylinartifacts.json (committed) and installs it
# into vendor/kylinmask/ via `kyart` (artifact-cli), writing kylinartifacts.lock.
python scripts/pull-kylinmask.py            # dev
python scripts/pull-kylinmask.py --frozen    # dev / single-platform CI (strict, lock-pinned)
```

`test`/`build` export that env contract when a package is present in `vendor/kylinmask/` (or `KYLINMASK_DIR`). When it
is absent the suite prints a loud `!! KylinMask package absent — redaction stays FAIL-CLOSED` and continues: **never** a
raw fallback, never a source checkout. There is deliberately no extra `build.py` subcommand for this — the contract has
exactly five; consumption is a separate `kyart` step so `build`/`test` stay network-free (ScriptContract §5).

## Cross-language conformance

`test` loads `test/fixtures/conformance.json`, validates it (9 envelope fields, service, redaction mask + deny key),
and injects it into **every** binding smoke as `KYLIN_CONF_*`. One contract, validated identically in every language.

## CI wiring (Engine §4.1 / §6.1)

The workflow YAML only does thin orchestration: triggers, matrix→script-parameter mapping, secrets, publish glue.
Every build/test/package/publish step is a single script call carrying `--strict`; the YAML contains **no**
`cargo build` / `npm` / `javac` / `cmake` / `go` / `swift` command.

## Repo-specific implementation status

`run_step()` is **filled** for this repo (the scaffold's placeholder is gone). Every `--lang` has a real build step and
a test step at the verification level tabled above; a binding whose toolchain is genuinely unavailable prints a loud
`skip` and continues locally, and is **fatal** under `--strict` (which every CI call carries).
`build` / `test` / `clean` / `package` / `publish` themselves are the scaffold's implementations —
`package` keeps compound extensions intact (`.tar.gz` never collapses to `.gz`) and `publish` already drives the
KylinArtifacts CLI.
