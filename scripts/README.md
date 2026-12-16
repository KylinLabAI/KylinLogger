# kylinlogger in-repo build script

The **single build entry point** shared by local + CI. The command an engineer runs locally is exactly what the CI runner runs
(ScriptContract §0 / §2; Engine §4.1). Path: `scripts/build.py`.

Architecture it builds (SSoT `kylin-sdk-architecture.md` §2): **one Rust core** (`core/`) exporting the C ABI
(`include/kylinlogger.h`) + **thin glue wrappers** (`wrappers/<lang>/`). All computation lives in the core; the wrappers
only convert types, own the handle lifecycle, and map error codes.

## Subcommands (ScriptContract §2; missing any of the six required is non-compliant — only `deps` is optional)

| Call | Purpose | Network |
|------|---------|:---:|
| `build.py build --platform <p> --version <v> [--lang …] [--strict]` | build the core and/or the bindings; artifacts land in `build/<p>/<c>/` | No |
| `build.py test [--lang …] [--version <v>] [--strict]` | the core's own tests + every binding's smoke, against the REAL core binary | No |
| `build.py clean[:artifact\|:obj\|:cache\|:all]` | graded cleanup | No |
| `build.py package --platform <p> --version <v> [--allow-cross] [--strict]` | collect + name-check the deliverables into `build/dist/` (delivery staging root) | No |
| `build.py publish --version <v> [--platform <p>] [--allow-cross] [--strict] [--kylinartifacts-dir DIR] [--notes-file PATH]` | publish every `build/dist/` asset to KylinArtifacts (the only step that necessarily touches the network) | Yes |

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

`LANGS = ("rust", "python", "node", "cpp", "dart", "kotlin", "go", "swift", "js-lite")`; `BUILD_ORDER = ["rust"]`
(the core is the native library every binding loads at runtime, so it is built first).

| `--lang` | `wrappers/` dir | Binding mechanism | Produces |
|---|---|---|---|
| `rust` | `rust/` (+ the core in `core/`) | `libloading` runtime load / direct crate | the **native core** package |
| `python` | `python/` | `ctypes` (stdlib) | `-python-any.tar.gz` |
| `node` | `ts/` | `koffi` (Node FFI) | `-ts-any.tar.gz` |
| `cpp` | `cpp/` | header-only RAII, links the C ABI | `-cplusplus-any.tar.gz` |
| `dart` | `dart/` | `dart:ffi` | `-dart-any.tar.gz` |
| `kotlin` | `kotlin/` **+** `java/` | Kotlin/JVM facade over `java.lang.foreign` | `-kotlin-any.tar.gz` **and** `-java-any.tar.gz` |
| `go` | `go/` | `cgo` | `-go-any.tar.gz` |
| `swift` | `swift/` | C interop (SwiftPM) | `-swift-any.tar.gz` |
| `js-lite` | `jslite/` | WASM linear-memory glue over the same C ABI | `-jslite-any.tar.gz` (carries `wasm/kylinlogger.wasm`) |

`jslite/` is declared now (TODO-002 ported the core to wasm32, TODO-003 shipped the
wrapper); see `wrappers/jslite/README.md`. `java` has no independent `--lang` entry — ScriptContract §3.1 requires it to be produced
by the `kotlin` module (a separate entry point would only produce a second class tree), and `--lang kotlin` therefore
verifies the Java binding too. `--lang cpp` produces the asset token **`cplusplus`** (never `-cpp-`, never `-c++-`).

**Verification level per `--lang`** (what `test` actually proves — no step is ever a silent pass):

| `--lang` | What `test` proves |
|---|---|
| `rust` | `cargo test` on the core **and** the Rust binding's runtime smoke |
| `python`, `node`, `dart` | a runtime smoke against the **REAL** core binary |
| `kotlin` | the **Java** binding's smoke (the JVM content §3.1 assigns to this module); the Kotlin facade on top of it is additionally compile-checked when `kotlinc` is present — `kotlinc` has no first-party CI provisioning action, so its absence is reported as an explicit `notice`, never counted as a pass |
| `cpp`, `go` | a compiled smoke (needs `cmake`+compiler / `go`+cgo C compiler) |
| `swift` | a compile check (`swift build` against the C ABI header) — there is no Swift smoke runner yet |
| `js-lite` | `node --test wrappers/jslite/test/offline.mjs`: WASM glue, no pure-JS fallback, and (under `--strict`) the real wasm32 core |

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
                                                     #   (lib/<os>/<arch>/ is OFF-CONTRACT — see the Known defect below)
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

**Thinness gate (SDK architecture §2 / Engine §11).** After staging, `package` opens every
`<product>-<version>-<language>-any.<ext>` wrapper and **fails closed** when it embeds the native core
(`bin|lib|native|symbols/<os>-<arch>/`, the segmented `…/<os>/<arch>/` spelling, a compiled
`.so`/`.dylib`/`.dll`/`.a`/`.lib` parked under an `<os>/<arch>` directory, or one sitting directly in a core
directory — `bin/libkylinlogger.so`) — or the core library **by name** anywhere in the archive
(`wrappers/python/libkylinlogger.so`, the shape a real regression takes, since that is where the binding's own files
live). Name-matching rather than extension-matching is what keeps an unrelated vendored helper
(`vendor/x64/helper.so`) clean. Prose is not a gate — the core is a
separate per-platform slice the consumer pulls, and only its wrapper may travel in a `<language>-any` package. The
gate is SDK-only by construction (it inspects only assets that carry BOTH a `<language>` segment and platform `any`),
so App assets and core slices are never opened. Tar and zip forms are both inspected (`.zip` per PackageConfig §5;
`.whl` / `.jar` per §7), and an uninspectable archive is fatal under `--strict`, never a silent pass. Symlinked and
`\`-separated entries are inspected too, so a core shipped as a symlink cannot walk past it. Both halves of an
`<os>/<arch>` path are required, so a wrapper vendoring a helper under an arch-named directory
(`vendor/x64/helper.so`) is not mistaken for an embedded core.

Scope: PackageConfig §6.3 also lets a *binding* carry its own prebuilt addon under `native/<os>-<arch>/`. Every
KylinLogger wrapper is pure FFI (ctypes / koffi) and ships no addon, so for this repo such content **is** the core;
a wrapper that started shipping its own would need an allow-list in the gate.

#### `publish` environment (ScriptContract §2.5)

`publish` is the ONLY network step and the ONLY publish endpoint; it attaches `--release-type` itself
(`-rcN` ⇒ `non-official`) so callers never pass it (Engine §4.4). It parses `<product>` / `<version>` / `<language>` /
`<platform>` out of EACH asset's own name (never from a `PRODUCT`-prefix filter) and drives
`kyart publish --product <p> --version <v> --platform <slot> --file <asset>`. The KylinArtifacts CLI is resolved from
`KYLINARTIFACTS_DIR`, else `$KYLIN_OPC_DIR/KylinArtifacts`, else auto-provisioned into `build/.cache/kylinartifacts`
— it is **not** a package-manager install. Missing CLI or missing assets ⇒ **hard failure**.

#### `publish` release note (ScriptContract §2.5 / §6.4)

The store keeps **one** release per `<product>-<version>` holding every platform's asset, so its body cannot be per-asset.
The note therefore has exactly **one** authoring path — the **annotated tag message** of `<version>`
(`git tag -l --format='%(contents)' "$TAG"`) — and `publish` attaches it to **every** asset command as `--notes`.
Without it the store writes its per-platform fallback (`kylinlogger <version> for <first platform>`) and never refreshes
it, so the release page advertises one platform and no changelog.

| Situation | Behaviour |
|---|---|
| annotated tag with a message | `--notes=<message>` on every asset (a signed tag's `-----BEGIN PGP SIGNATURE-----` armor is stripped first — it would otherwise become the store release body) (the `=` form, so a note starting with `-` is not read as an option); this script logs `<N-byte note from annotated tag <v>>` and never echoes the text (the KylinArtifacts CLI may, if a `gh release create/edit` fails) — it is attached once per asset |
| **lightweight** tag | refused **as the note source** — *"<v> is not an annotated tag in this checkout"* — and publish proceeds without `--notes`; the tag itself is never touched (re-creating a published tag is forbidden), and a commit message is never used as a changelog |
| tag absent from a **shallow** checkout | *"<v> is absent from this SHALLOW checkout …"* — remedy is fetching tags |
| no such tag in a full checkout | *"no tag <v> is present in this checkout"* — either it was never created (`git tag -a`) or this checkout did not fetch `refs/tags/`; both remedies are named |
| unreadable, empty message, no git | **LOUD warning naming which case it is**, then publish proceeds — the description must never block the artifacts |
| `--notes-file <path>` | the explicit override; a missing, unreadable or empty file is a **hard failure before anything uploads** |

The two "tag missing" rows are reported separately on purpose: one is a workflow bug and the other needs
`git tag -a`, so a single message would send each reader to the wrong fix (and re-creating a published tag is
forbidden either way). Whichever path produced it, the note is validated **before** the store is contacted — a NUL
byte or one over the `MAX_NOTES_BYTES` argv bound is a hard failure, because a note that cannot be passed as an argv
element would otherwise abort the run after the earlier assets are already on the release.

Resolving the note needs a **tagged** checkout. A checkout that never requests `refs/tags/<v>` — a sha checkout, or a
fetch that omits the tag ref, which is what `actions/checkout`'s default `fetch-depth: 1` does — leaves **no tag at
all**, and the note then degrades to the store's `<product> <version> for <first platform>` fallback. The Woodpecker
local backend clones in full (tags included), which is what CI uses; the in-repo GitHub track sets
`fetch-depth: 0` on its publish-job checkout. The script names which case it hit in its warning rather than guessing.

#### `publish` slot (`--platform`) — composite for language bindings

The store's `platform` field **is** the delivery slot, and it is also what the store derives the published asset name
from: `<product>-<version>-<platform>.<ext>`. A language binding is therefore addressed by the **composite slug**
`<language>-<platform>` (KylinArtifacts README: "SDK bindings use a composite slug"; its `publish.py` gate
`is_valid_platform()` accepts `any`, or `PLATFORM_RE = [a-z0-9+]+-[a-z0-9]+(?:-[a-z0-9+]+)*` — every segment admits
`+` EXCEPT the second, so `c++-any` parses but `python-c++` does not; the sibling SDK's publish forwards the same
remainder). So `kylinlogger-<v>-python-any.tar.gz` is published with `--platform python-any` and lands as
`kylinlogger-<v>-python-any.tar.gz`, while a native core keeps its own slug (`darwin-arm64`, `linux-x64`, …).

> Passing the bare `<platform>` (i.e. just `any`) for a binding collapses **every** language of one version onto ONE
> store asset — the first pre-release published 8 bindings and the store kept only `kylinlogger-v0.1.0-rc1-any.tar.gz`,
> silently losing 7 of them.

**Slot collisions are fatal, before any upload.** The store names an asset from the slot it is handed, so two staged
assets of the **same product** resolving to one slot means the second write replaces the first (and the store deletes
same-slot assets on re-publish) — a green pipeline with a lost deliverable. Every asset's slot is resolved first, and a
repeat fails. The collision key is `(product, slot)`: the store's identity is a `<product>-<version>` release holding
`<product>-<version>-<slot>` assets, so two products staged in one `build/dist/` address different releases.

**The C++ token is spelled `cplusplus`, never `c++`.** ScriptContract §3.1: `cpp` is only a CLI alias, "the asset token
is always `cplusplus`, never `c++`". `+` has to survive the store slot, the asset **filename**, the §8 filename gate, a
URL and a `gh release download --pattern` on every consumer path, and the narrowest grammar that satisfies all of them
is `[a-z0-9]+(-[a-z0-9]+)*` (PackageConfig §4.1). The store's own `PLATFORM_RE` would accept `c++-any`, but accepting
it is not the same as it being the registered spelling — and a `c++` asset that no consumer path spells the same way is
how `kylinlogger-v0.1.0-rc3-any.tar.gz` came to hold the C++ binding instead of its own slot. The same SDK must never
emit both `-cpp-any` and `-cplusplus-any`. A slot the store grammar cannot express is a **hard failure**, never a
rewritten slot: the bare `<platform>` is what every language shares, so absorbing the mismatch there would collapse the
bindings onto one store asset.

This script's local `STORE_SLOT_RE` mirrors the store's gate `is_valid_platform()` byte for byte (`any`, or a hyphenated
slug), so a language-less `-any` package is never mistaken for an inexpressible slot.

### Lightweight switches (keep the single entry cheap enough to run daily)

The entry point stays single — heavy steps are switched off by flags, never bypassed
by hand-running the toolchain:

| Switch | Effect | Controls |
|--------|--------|----------|
| `--dry-run` | print every command, execute nothing (zero side effects: no install/write/delete/network) | `run()` / `rmtree()` / `copy2()` / `ensure_layout()` / `cmd_package` staging |

The per-language steps here have no separate install / SDK-consumption / packaging
phase, so `--no-install` / `--no-sdk` / `--no-package` are deliberately **not**
generated (skill plan B5: switches per B3 resolution).

`dev` is the `sdk` form: it runs the `DEV_PLAN` build (`cargo build` into `build/<platform>/debug/obj`) and ends at the staged-artifact banner. This is a pure client SDK with no app or service to launch, so `DEV_PLAN.launch` is `None` by declaration.
### `--strict` two-tier semantics (ScriptContract §3.4)

| Mode | When toolchain missing | When a `<language>-any` wrapper cannot be opened | Usage |
|------|------------------------|------------------------------------------------|-------|
| default (local) | prints `skip [lang]`, continues with other languages | `Warning: … an uninspectable archive proves nothing`, continues | runs on any machine |
| `--strict` (CI) | **fatal error**, fails immediately | **fatal error** (the thinness gate proves nothing if it cannot look) | ensures CI is not "green but missing pieces" |

Under `--strict` an empty `build/<p>/<c>/{bin,lib,pkg}` is also a hard failure, and the tag == manifest gate above
becomes fatal instead of a warning. In every case `--strict` FAILS rather than passes — a SKIP must never masquerade
as a PASS.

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
│     ├─ lib/                           # app-owned native module bundle (paths from configs/module-contract.json;
│     │                                 #   wrappers resolve from their package, never from an env var)
│     ├─ stage/                         # install prefix: include/ + lib/<os>/<arch>/ (OFF-CONTRACT — see Known defect)
│     ├─ test/                          # every `test` subcommand's redirected working tree
│     └─ pkg/                           # the delivery-ready tarballs (output of `build`)
└─ dist/                                # SINGLE delivery-staging root: output of `package`, input of `publish`
```

There is no module-level `target/`, `dist/`, or `out/` in this repo — every toolchain output is redirected beneath `build/`.

## host → target matrix (Engine §3 · sole authority) and the producible gate

| Build host | Matrix envelope | KylinLogger producible |
|---|---|---|
| macOS | `darwin-arm64` `darwin-x64` `ios-*` `android-*` `linux-*` `ohos-arm64` `wasm32` | `darwin-arm64` `darwin-x64` `linux-*` `ios-arm64` `ios-sim-*` `android-arm64` `ohos-arm64` `wasm32` |
| Windows | `windows-x64` `android-*` `ohos-arm64` | `windows-x64` `ohos-arm64` `android-arm64` |
| Linux | `linux-x64` `linux-arm64` `android-*` `ohos-arm64` `wasm32` | `linux-x64` `linux-arm64` `android-arm64` `ohos-arm64` `wasm32` |

`PRODUCIBLE_SLUGS` is the intersection with what this repo actually produces. A
slug inside the envelope but outside it (e.g. `android-x64`) fails at argument
time with a one-line reason instead of mid-build at a missing linker (Engine §3
"fail fast, not deep"). `wasm32` is producible (its ASSET platform is `any`) and
`ios-sim-*` are producible build targets (merged into the `ios-arm64`
XCFramework, never a standalone asset); all three remain `BUILD_STAGE_ONLY` so
they cannot enter an asset name. `any` (the bindings) is host-independent and
never needs `--allow-cross`.

> **Known defect — the mobile core slices are mislabelled.** `ios-arm64` / `android-arm64` / `ohos-arm64` are declared
> producible and the **Woodpecker** CI builders have rows for them (the in-repo GitHub track's matrix is
> desktop-only), but `_rust_triple()` maps only `darwin-*` and `linux-*`, so
> `cargo build` runs with **no `--target`**: the core is compiled for the HOST triple and then staged under
> `lib/<mobile>/<arch>/`. A publish therefore ships a macOS dylib as `kylinlogger-<v>-android-arm64.tar.gz` and a
> Windows DLL as `…-ohos-arm64.tar.gz` — no CI step installs the three mobile triples and
> `_rust_triple()` returns `''` for them, so `cargo build` runs with **no `--target`** (the
> `aarch64-apple-darwin` / `x86_64-apple-darwin` steps that DO exist only serve the desktop darwin
> cross-builds). Fixing it means adding the three triples **and** their cross-linker wiring (NDK / OHOS sysroot,
> ci-workflow-creator Rule 23; iOS additionally builds `staticlib`, not `cdylib`), which changes what a live release
> pipeline produces — so it is deliberately **not** bundled with the packaging fixes. Until it lands, do not trust a
> published `-ios-arm64` / `-android-arm64` / `-ohos-arm64` slice.
>
> **Known defect — the core slice's internal layout is off-contract.** `_build_core_package` stages the library at
> `stage/lib/<os>/<arch>/`, while PackageConfig §6.1(2) / §6.2 require the uniform hyphenated `lib/<os>-<arch>/`
> (never `lib/x64/`, `lib/aarch64/`, `native/windows/x64/`). This affects **every** core slice, not only the mobile
> ones, and it is the shape the thinness gate treats as suspicious inside a wrapper. Fixing it changes the layout
> consumers find inside an already-published package, so it needs its own change with a consumer-side check
> (`kyart install` / the link step of anything consuming a slice) rather than a drive-by edit here.

CI runs one native runner per OS and covers the whole production matrix from there, so it always passes `--allow-cross`.

## KylinMask (one-way binary dependency)

The core's redaction sink delegates to the **published KylinMask binary package**, which is staged into the
app-owned bundle recorded in `configs/module-contract.json`; it is never built from source here. The package is consumed via the canonical KylinArtifacts
consumer flow, **not** by cloning the KylinArtifacts git repo or hand-copying a binary:

```bash
# kylinmask@v0.1.0-rc4 is declared in kylinartifacts.json (committed) and pinned by
# kylinartifacts.lock; `deps` restores it into vendor/kylinmask/ via `kyart`.
python scripts/build.py deps --kylinartifacts-dir <KylinArtifacts checkout>
```

A ready tree is skipped before any KyArt or Git process starts; when restore is needed it is ALWAYS
`kyart install --frozen`: the committed lock is the source of truth (a locked version is restored,
never auto-latest) and every entry is verified against `platforms[<os-arch>].sha256`. `--strict` additionally requires
the lock to already carry a row for this host's platform (offline CI); without it a missing platform row is appended
and verified. There is no repo-specific `pull-<sdk>.py` helper — one entry point, the script.

`test`/`build` stage that package from `vendor/kylinmask/` into the app-owned bundle. When it is absent the suite
prints a loud `!! ... redaction stays FAIL-CLOSED` and continues: **never** a raw fallback, never a source checkout —
which is why CI runs `deps` before its first `test`/`build`.

### Non-interactive bootstrap contract

`build`, `test`, `deps` and bootstrap entries use the same lock-verified
readiness gate from [`with_git_env.py`](with_git_env.py). A proven tree prints `==> deps already satisfy kylinlogger kylinartifacts.lock; skip kyart install` and starts no KyArt or Git process; a cold or mismatched tree restores with
`kyart install --frozen` through a process-scoped empty `credential.helper`.
`--force-install` overrides readiness, `--skip-install` is a hard skip without
the gate, and their combination fails closed. KyArt output is captured,
redacted before replay and written as a sanitized failure artifact under
`$TMPDIR/kylinlogger/bootstrap-logs/` (never inside the repo). CI direct
Git/KyArt steps run through `scripts/with_git_env.py` and keep the existing
`GIT_CONFIG_*` token rewrite; no global helper is written.

`KYLIN_ALLOW_GUI_CRED=1` is the documented private-mirror opt-out. It only
removes static empty helpers; non-GUI config such as `url.*.insteadOf` token
rewrites is preserved, and no token is ever placed in argv, logs or artifacts.
The shared rationale is contract-level and lives in the
[non-interactive dependency bootstrap best practice](../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/non-interactive-dependency-bootstrap-keychain-popups.md).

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

## Publish-contract gates (Kylin SDK Architecture §7 / §8)

`package` refuses any single delivery-ready asset larger than **2 GiB**
(`MAX_ASSET_BYTES` / `assert_asset_size()`). The guard is part of
`collect_delivery_assets()`, the collection path `cmd_package` uses, so every
asset staged into `build/dist/` is checked before `publish` can attach it to a
release. A refusal logs the measured byte count through the script's existing
`log()` channel and then fails closed via `fail()` (stderr, exit 1); a pass is
logged the same way. `test/unit/test_sdk_contract.py` asserts the limit, the
refusal and that the collection path itself is gated.

`kylinartifacts.lock` is a committed resolution, not a host-dependent guess: schema 2.0.0 records the policy
(`platform: auto`), and the resolution proof is a 64-hex sha256 per platform slot under `platforms`. A platform the
lock does not cover is APPENDED and verified by `kyart install --frozen` on that OS (each runner contributes its own
key, so one lock serves the whole matrix), and `--strict` refuses a lock that does not already carry this host's row.
CI therefore restores the dependency with the frozen `python scripts/build.py deps` entry point on every builder.
The declaration in `kylinartifacts.json` is additive-only — `kyart` tolerates unknown future fields and preserves the
committed pin, which the unit suite verifies statically against the `deps` wiring.

`include/kylinlogger.h` declares `KYLOGGER_ABI_VERSION_MAJOR` and pins the handle
threading convention; any change to an existing exported signature requires a
major bump plus a new reviewed case-set version. Adding a length-carrying string
entry point is such a contract change and is deliberately not smuggled in as a
silent signature edit.

## wasm32 core target

`wasm32` is a **build-stage** slug in `BUILD_STAGE_ONLY` but is now also a
member of `PRODUCIBLE_SLUGS`, so the single build entry can produce the browser
core:

```bash
python scripts/build.py build   --platform wasm32 --lang rust --strict --allow-cross
python scripts/build.py package --platform wasm32 --strict --allow-cross
```

`_rust_triple("wasm32")` resolves `wasm32-unknown-unknown` and `_build_core()`
compiles the **same** Rust core (no pure-language reimplementation). WASM has no
os/arch, so the publishable asset is addressed as `any`
(`<product>-<version>-any.tar.gz`, containing `lib/wasm32/kylinlogger.wasm`);
the build-stage slug never enters an asset name. Host-only seams are cfg-gated
in `core/` — see [`core/README.md`](../core/README.md).
`test/unit/test_wasm_target.py` freezes the registration and the cfg seams.

## js-lite browser binding (`--lang js-lite`)

`js-lite` is a real `--lang` value now (see `LANGS`, `LANG_BINDINGS` and
`TEST_STEPS`). `build --lang js-lite --strict` compiles the **same** Rust core
for wasm32 and stages `wrappers/jslite/` + `wasm/kylinlogger.wasm` into
`kylinlogger-<version>-jslite-any.tar.gz`; `test --lang js-lite --strict` runs
the script-owned `node --test wrappers/jslite/test/offline.mjs` gate. Under
`--strict` it **fails** unless a real wasm32 core was built first
(`build --platform wasm32 --lang rust --strict`), so the real-core case is never
silently skipped; any `--lang` list that includes `js-lite` under `--strict`
(such as `--lang all`) therefore has that prerequisite. Non-strict runs still
execute the synthetic glue fixture with a loud warning.
`wrappers/jslite/package.json` is included in the version-consistency gate, and
`test/` / `tests/` are excluded from published wrapper bytes.

The wrapper has **no pure-JS fallback**: a missing, unloadable or incomplete
WASM core is a hard error (Architecture §2). The browser asset lives under
`wasm/`, so the `<language>-any` thin-wrapper gate sees no native core library
in `lib/<os>-<arch>/`.

## iOS simulator slices and the XCFramework

`ios-sim-arm64` (`aarch64-apple-ios-sim`) and `ios-sim-x64`
(`x86_64-apple-ios`) are now producible build targets and are registered in
`PRODUCIBLE_SLUGS`, but remain in `BUILD_STAGE_ONLY`: building one produces a
static archive under `build/<slug>/<config>/slices/` and **no standalone
asset** — `asset_name()` still refuses to put a simulator slug in a filename.

`build --platform ios-arm64 --lang rust --strict --allow-cross` builds the
device slice plus both simulator slices and calls
`_assemble_ios_xcframework()`: the two simulator archives are merged with
`lipo`, then `xcodebuild -create-xcframework` writes
`stage/xcframework/KylinLogger.xcframework` so `_tar_tree` ships the bundle
**inside** the single `...-ios-arm64.tar.gz` asset. A missing required slice or
a missing `xcodebuild`/`lipo` is a hard failure — a device-only XCFramework can
never be published as complete. `.github/workflows/e2e-verify.yml`'s
`ios-slices` cell only asserts the produced asset; it does not inline the Apple
toolchain commands.
