"""Build-time helper for the single consumer-side module contract.

The table lives in ``configs/module-contract.json`` (the single source of truth
required by dependency-library-module-management.md §5). This module only reads
and applies it; it never discovers modules by scanning a library path.
"""

from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACT_PATH = REPO_ROOT / "configs" / "module-contract.json"
VENDOR_MASK = REPO_ROOT / "vendor" / "kylinmask"
# The `logger-v1` profile is KylinLogger's own consumer configuration — the
# KylinMask package ships only the engine binary and the profile schema.
PROFILE_PATH = REPO_ROOT / "configs" / "profiles" / "logger-v1.json"
REQUIRED_FIELDS = (
    "module_id",
    "origin",
    "version_pin",
    "platform_slices",
    "language_binding",
    "native_file_names",
    "dev_materialization_path",
    "build_stage_path",
    "install_path",
    "runtime_resolver",
    "integrity_proof",
)

def load_contract(path: Path | None = None) -> dict:
    """Load and structurally validate the committed module table."""
    source = path or CONTRACT_PATH
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("cannot read module contract %s: %s" % (source, exc)) from exc
    modules = data.get("modules")
    if not isinstance(modules, list) or not modules:
        raise ValueError("module contract: modules must be a non-empty list")
    for module in modules:
        missing = [field for field in REQUIRED_FIELDS if not module.get(field)]
        if missing:
            raise ValueError("module contract: %s is missing %s" % (
                module.get("module_id", "<unknown>"), ", ".join(missing)))
        names = module["native_file_names"]
        required_keys = {str(slice_).split("-", 1)[0] for slice_ in module["platform_slices"]}
        missing_keys = [key for key in required_keys if not names.get(key)]
        if missing_keys:
            raise ValueError("module contract: %s native_file_names lacks %s" % (
                module["module_id"], ", ".join(sorted(missing_keys))))
    return data


def module_by_id(module_id: str, path: Path | None = None) -> dict:
    for module in load_contract(path)["modules"]:
        if module["module_id"] == module_id:
            return module
    raise ValueError("module contract: unknown module %r" % module_id)


def host_platform_slug() -> str:
    """Host os-arch slug; this is build-time platform detection, not a module locator."""
    system = platform.system().lower()
    arch = platform.machine().lower()
    if system == "windows":
        os_key = "windows"
    elif system == "darwin":
        os_key = "darwin"
    elif system == "linux":
        os_key = "linux"
    else:
        raise ValueError("unsupported host OS for module staging: %s" % system)
    arch_key = "x64" if arch in ("x86_64", "amd64") else "arm64" if arch in ("aarch64", "arm64") else ""
    if not arch_key:
        raise ValueError("unsupported host architecture for module staging: %s" % arch)
    return "%s-%s" % (os_key, arch_key)


def os_key_for(slug: str) -> str:
    return slug.split("-", 1)[0]


def native_file_name(module_id: str, slug: str, path: Path | None = None) -> str | None:
    """Return the native file for a platform slice, or None when unsupported."""
    return module_by_id(module_id, path)["native_file_names"].get(os_key_for(slug))


def bundle_dir(root: Path, slug: str) -> Path:
    """Runtime module directory of an app-owned build bundle."""
    return root / ("bin" if os_key_for(slug) == "windows" else "lib")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _find_materialized_mask(slug: str) -> Path | None:
    name = native_file_name("kylinmask", slug)
    if not name:
        return None
    candidates = [
        VENDOR_MASK / "lib" / slug / name,
        VENDOR_MASK / slug / "lib" / name,
        VENDOR_MASK / "lib" / name,
    ]
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def stage_modules(root: Path, slug: str, core_lib: Path | None = None,
                  require_mask: bool = False) -> dict:
    """Stage every declared runtime module into the app-owned build bundle.

    Returns the staged paths. A missing/empty required module is a hard error;
    the KylinMask package is optional by declared product contract (the sink
    stays fail-closed when it is absent), unless ``require_mask`` is set.
    """
    if core_lib is not None and (not core_lib.is_file() or core_lib.stat().st_size == 0):
        raise FileNotFoundError(missing_module_message("kylinlogger", bundle_dir(root, slug) / core_lib.name))
    staged = {"root": root, "bundle_dir": bundle_dir(root, slug), "modules": {}}
    if core_lib is not None:
        target = staged["bundle_dir"] / core_lib.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(core_lib.read_bytes())
        staged["modules"]["kylinlogger"] = {
            "path": target,
            "sha256": sha256_file(target),
            "expected": bundle_dir(root, slug) / core_lib.name,
        }
    mask = _find_materialized_mask(slug)
    mask_name = native_file_name("kylinmask", slug)
    expected = VENDOR_MASK / "lib" / slug / (mask_name or "<no-slice>")
    if mask is None:
        if require_mask:
            raise FileNotFoundError(missing_module_message("kylinmask", expected))
        return staged
    target = staged["bundle_dir"] / mask.name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(mask.read_bytes())
    staged["modules"]["kylinmask"] = {
        "path": target,
        "sha256": sha256_file(target),
        "expected": target,
    }
    profile = PROFILE_PATH
    if profile.is_file():
        # Bundle root copy (dev/build tree) AND module-directory copy: the
        # published slice nests modules at lib/<os>/<arch>/, so the core must
        # find the profile next to itself as well as at the install prefix.
        profiles = []
        for target in (root / "share" / "kylinmask" / "logger-v1.json",
                       staged["bundle_dir"] / "share" / "kylinmask" / "logger-v1.json"):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(profile.read_bytes())
            profiles.append(target)
        staged["profile"] = profiles[0]
        staged["profiles"] = profiles
    return staged


def missing_module_message(module_id: str, expected: Path) -> str:
    return ("%s_unavailable: %s not found under the app bundle at %s; materialize it with "
            "'python scripts/build.py deps --kylinartifacts-dir <store checkout>' and rebuild"
            % (module_id, expected.name, expected.parent))
