"""Resolve the compilation closure for semantic lint targets.

Precedence (strict):
1. ``manifest.semantic`` explicit declaration
2. ``manifest.deps`` topological derivation
3. ``rtl/*.sv`` fallback
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re


MANIFEST_NAME = ".fpga-workbench.json"
RTL_SUFFIXES = {".sv", ".v"}
HEADER_SUFFIXES = {".svh", ".vh", ".inc"}
DEFAULT_DEFINES = ["SYNTHESIS"]
_IMPORT_RE = re.compile(r"\bimport\s+([A-Za-z_]\w*)\s*::")
_QUALIFIED_PKG_RE = re.compile(r"\b([A-Za-z_]\w*)\s*::")
_NON_PACKAGE_SCOPES = frozenset({"std", "local", "super", "this", "uvm_pkg"})
_PACKAGE_RE = re.compile(r"\bpackage\s+([A-Za-z_]\w*)\b")
_SV_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)')


@dataclass
class Closure:
    """One compilation unit and the set of files that may emit findings."""

    target: Path
    module_dir: Path | None
    manifest: dict = field(default_factory=dict)
    sources: list[Path] = field(default_factory=list)
    target_files: list[Path] = field(default_factory=list)
    incdirs: list[Path] = field(default_factory=list)
    defines: list[str] = field(default_factory=lambda: list(DEFAULT_DEFINES))
    top_params: dict = field(default_factory=dict)
    param_overrides: list[str] = field(default_factory=list)
    use_amd_stubs: bool = True
    unresolved: list[str] = field(default_factory=list)
    top: str | None = None
    part: str | None = None
    mode: str = "standalone"

    @property
    def target_set(self) -> set[Path]:
        return {p.resolve() for p in self.target_files}


def load_manifest(directory: Path) -> dict:
    path = directory / MANIFEST_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def find_manifest_ancestor(target: Path, root: Path | None = None) -> tuple[Path | None, dict]:
    """Locate the nearest ancestor directory holding a manifest."""
    target = target.resolve()
    start = target if target.is_dir() else target.parent
    limit = root.resolve() if root is not None else None
    for cur in (start, *start.parents):
        if limit is not None and cur != limit and not cur.is_relative_to(limit):
            break
        if (cur / MANIFEST_NAME).is_file():
            return cur, load_manifest(cur)
        if limit is not None and cur == limit:
            break
    return None, {}


def _strip_comments(text: str) -> str:
    return _SV_COMMENT_RE.sub(lambda m: m.group(0) if m.group(0).startswith('"') else " ", text)


def _is_excluded_part(part: str) -> bool:
    low = part.lower()
    return low == "arch" or "_bak_" in low or low.startswith("_bak_") or "_archive" in low


def _is_excluded_file(path: Path) -> bool:
    if path.suffix.lower() not in RTL_SUFFIXES:
        return True
    stem = path.stem.lower()
    return stem.startswith("tb_") or stem.endswith("_tb") or stem.endswith("_stub")


def _iter_rtl_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    found = []
    for path in sorted(directory.rglob("*"), key=lambda p: p.as_posix().lower()):
        if not path.is_file():
            continue
        try:
            rel_parts = path.relative_to(directory).parts
        except ValueError:
            continue
        if any(_is_excluded_part(part) for part in rel_parts[:-1]):
            continue
        if _is_excluded_file(path):
            continue
        found.append(path.resolve())
    return found


def _split_packages(files: list[Path]) -> list[Path]:
    packages = [p for p in files if p.stem.lower().endswith("_pkg")]
    rest = [p for p in files if not p.stem.lower().endswith("_pkg")]
    return packages + rest


def _unique_paths(paths) -> list[Path]:
    seen = set()
    result = []
    for p in paths:
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp in seen:
            continue
        seen.add(rp)
        result.append(rp)
    return result


def _read_text(path: Path) -> str:
    try:
        return _strip_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        return ""


def _declared_packages(files: list[Path]) -> set[str]:
    names = set()
    for path in files:
        names.update(_PACKAGE_RE.findall(_read_text(path)))
    return names


def _imported_packages(files: list[Path]) -> set[str]:
    names = set()
    for path in files:
        text = _read_text(path)
        names.update(_IMPORT_RE.findall(text))
        for scope in _QUALIFIED_PKG_RE.findall(text):
            if scope not in _NON_PACKAGE_SCOPES:
                names.add(scope)
    return names


def _rglob_files_for_dep(dep_dir: Path) -> list[Path]:
    rtl_dir = dep_dir / "rtl"
    base = rtl_dir if rtl_dir.is_dir() else dep_dir
    return _split_packages(_iter_rtl_files(base))


def _validate_semantic(semantic, mod_dir: Path) -> tuple[dict, list[str]]:
    errors: list[str] = []
    if not isinstance(semantic, dict):
        return {}, ["manifest.semantic 必须是 JSON 对象。"]

    def string_list(key: str, default=None):
        if key not in semantic or semantic.get(key) is None:
            return list(default) if default is not None else []
        value = semantic.get(key)
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            errors.append(f"manifest.semantic.{key} 必须是字符串列表。")
            return []
        return list(value)

    packages = string_list("packages")
    sources = string_list("sources")
    incdirs = string_list("incdirs")
    defines = string_list("defines", DEFAULT_DEFINES) if "defines" in semantic and semantic.get("defines") is not None else list(DEFAULT_DEFINES)

    top_params = semantic.get("top_params", {})
    if top_params is None:
        top_params = {}
    if not isinstance(top_params, dict) or not all(
        isinstance(k, str) and isinstance(v, (str, int)) and not isinstance(v, bool)
        for k, v in top_params.items()
    ):
        errors.append("manifest.semantic.top_params 必须是 string -> string|int 的映射。")
        top_params = {}
    else:
        top_params = dict(top_params)

    use_amd_stubs = semantic.get("use_amd_stubs", True)
    if not isinstance(use_amd_stubs, bool):
        errors.append("manifest.semantic.use_amd_stubs 必须是布尔值。")
        use_amd_stubs = True

    rules = None
    if "rules" in semantic and semantic.get("rules") is not None:
        raw_rules = semantic.get("rules")
        if isinstance(raw_rules, str):
            tokens = [tok.strip() for tok in re.split(r"[,\s]+", raw_rules) if tok.strip()]
            if tokens:
                rules = tokens
        elif isinstance(raw_rules, list) and all(
            isinstance(item, str) and item.strip() for item in raw_rules
        ):
            rules = list(raw_rules)
        else:
            errors.append("manifest.semantic.rules 必须是字符串列表或逗号分隔字符串。")

    resolved_packages = []
    for item in packages:
        path = (mod_dir / item).resolve()
        if not path.is_file():
            errors.append(f"manifest.semantic.packages 声明的文件不存在: '{item}'。")
        else:
            resolved_packages.append(path)
    resolved_sources = []
    for item in sources:
        path = (mod_dir / item).resolve()
        if not path.is_file():
            errors.append(f"manifest.semantic.sources 声明的文件不存在: '{item}'。")
        else:
            resolved_sources.append(path)
    resolved_incdirs = []
    for item in incdirs:
        path = (mod_dir / item).resolve()
        if not path.is_dir():
            errors.append(f"manifest.semantic.incdirs 声明的目录不存在: '{item}'。")
        else:
            resolved_incdirs.append(path)

    return {
        "packages": _unique_paths(resolved_packages),
        "sources": _unique_paths(resolved_sources),
        "incdirs": _unique_paths(resolved_incdirs),
        "defines": list(dict.fromkeys(defines)),
        "top_params": top_params,
        "use_amd_stubs": use_amd_stubs,
        "rules": rules,
    }, errors


def _sibling_package_files(mod_dir: Path, target_files: list[Path], already: list[Path]) -> list[Path]:
    imports = _imported_packages(target_files) - _declared_packages(already + target_files)
    if not imports:
        return []
    parent = mod_dir.parent
    if not parent.is_dir():
        return []
    extra = []
    for sibling in sorted(parent.iterdir(), key=lambda p: p.name.lower()):
        if not sibling.is_dir() or sibling.resolve() == mod_dir.resolve():
            continue
        rtl_dir = sibling / "rtl"
        if not rtl_dir.is_dir():
            continue
        pkg_files = [p for p in _iter_rtl_files(rtl_dir) if p.stem.lower().endswith("_pkg")]
        if not pkg_files:
            continue
        declared = _declared_packages(pkg_files)
        if declared & imports:
            extra.extend(pkg_files)
    return _unique_paths(extra)


def _semantic_closure(mod_dir: Path, manifest: dict, semantic) -> Closure:
    values, errors = _validate_semantic(semantic, mod_dir)
    incdirs = list(values.get("incdirs", []))
    sources = list(values.get("packages", [])) + list(values.get("sources", []))
    for path in sources:
        if path.parent not in incdirs:
            incdirs.append(path.parent)
    for default_dir in (mod_dir / "rtl", mod_dir):
        if default_dir.is_dir() and default_dir not in incdirs:
            incdirs.append(default_dir)
    params = values.get("top_params", {}) or {}
    overrides = [f"{k}={v}" for k, v in params.items()]
    return Closure(
        target=mod_dir,
        module_dir=mod_dir,
        manifest=manifest,
        sources=_unique_paths(sources),
        target_files=_unique_paths(sources),
        incdirs=_unique_paths(incdirs),
        defines=values.get("defines", list(DEFAULT_DEFINES)),
        top_params=params,
        param_overrides=overrides,
        use_amd_stubs=values.get("use_amd_stubs", True),
        unresolved=errors,
        top=manifest.get("top") if isinstance(manifest.get("top"), str) else None,
        part=manifest.get("part") if isinstance(manifest.get("part"), str) else None,
        mode="semantic",
    )


def _apply_semantic_overrides(base: Closure, mod_dir: Path, semantic) -> Closure:
    values, errors = _validate_semantic(semantic, mod_dir)
    base.unresolved = list(base.unresolved) + list(errors)
    incdirs = list(base.incdirs)
    for directory in values.get("incdirs", []):
        if directory not in incdirs:
            incdirs.append(directory)
    for default_dir in (mod_dir / "rtl", mod_dir):
        if default_dir.is_dir() and default_dir not in incdirs:
            incdirs.append(default_dir)
    base.incdirs = _unique_paths(incdirs)
    base.defines = values.get("defines", list(DEFAULT_DEFINES))
    params = values.get("top_params", {}) or {}
    base.top_params = params
    base.param_overrides = [f"{k}={v}" for k, v in params.items()]
    base.use_amd_stubs = values.get("use_amd_stubs", True)
    return base


def _module_rtl_target(mod_dir: Path) -> list[Path]:
    rtl_dir = mod_dir / "rtl"
    if rtl_dir.is_dir():
        return _split_packages(_iter_rtl_files(rtl_dir))
    direct = [p for p in sorted(mod_dir.glob("*"), key=lambda p: p.name.lower())
              if p.is_file() and not _is_excluded_file(p)]
    return _split_packages(_unique_paths(direct))


def _deps_closure(mod_dir: Path, manifest: dict) -> Closure:
    errors: list[str] = []
    dep_packages: list[Path] = []
    dep_rest: list[Path] = []
    incdirs: list[Path] = []

    deps = manifest.get("deps") or []
    if not isinstance(deps, list):
        errors.append("manifest.deps 必须是字符串列表。")
        deps = []

    def collect_dep(dep_item, parent_dir: Path, stack: set[Path]):
        if not isinstance(dep_item, str) or not dep_item.strip():
            errors.append(f"manifest.deps 含非法依赖项: {dep_item!r}。")
            return
        raw = Path(dep_item)
        if raw.is_absolute():
            candidates = [raw.resolve()]
        else:
            candidates = [(parent_dir / raw).resolve()]
            # Bare sibling module name under the subsystem root (e.g. "c2d_pkg").
            if ".." not in raw.parts and not dep_item.strip().startswith((".", "/", "\\")):
                sibling = (parent_dir.parent / raw).resolve()
                if sibling not in candidates:
                    candidates.append(sibling)
        dep_dir = next((cand for cand in candidates if cand.exists()), None)
        if dep_dir is None:
            errors.append(f"manifest.deps 声明的依赖路径不存在: '{dep_item}'（相对 {parent_dir.as_posix()}）。")
            return
        if dep_dir in stack:
            return
        next_stack = set(stack)
        next_stack.add(dep_dir)
        if dep_dir.is_file():
            if dep_dir.suffix.lower() in HEADER_SUFFIXES:
                if dep_dir.parent not in incdirs:
                    incdirs.append(dep_dir.parent)
                return
            if _is_excluded_file(dep_dir):
                return
            target = dep_rest if not dep_dir.stem.lower().endswith("_pkg") else dep_packages
            if dep_dir not in target:
                target.append(dep_dir)
            incdirs.append(dep_dir.parent)
            return
        if not dep_dir.is_dir():
            errors.append(f"manifest.deps 依赖不是目录或文件: '{dep_item}'。")
            return
        if dep_dir in visited_deps:
            return
        visited_deps.add(dep_dir)
        dep_manifest = load_manifest(dep_dir)
        nested = dep_manifest.get("deps") or []
        if isinstance(nested, list):
            for sub in nested:
                collect_dep(sub, dep_dir, next_stack)
        files = _rglob_files_for_dep(dep_dir)
        for path in files:
            bucket = dep_packages if path.stem.lower().endswith("_pkg") else dep_rest
            if path not in bucket:
                bucket.append(path)
            if path.parent not in incdirs:
                incdirs.append(path.parent)
        rtl_dir = dep_dir / "rtl"
        if rtl_dir.is_dir() and rtl_dir not in incdirs:
            incdirs.append(rtl_dir)

    visited_deps = set()
    for dep_item in deps:
        collect_dep(dep_item, mod_dir, set())

    target_files = _module_rtl_target(mod_dir)
    sibling_packages = _sibling_package_files(mod_dir, target_files, dep_packages + dep_rest)
    target_packages = [p for p in target_files if p.stem.lower().endswith("_pkg")]
    target_rest = [p for p in target_files if not p.stem.lower().endswith("_pkg")]

    for path in target_files:
        if path.parent not in incdirs:
            incdirs.append(path.parent)
    for default_dir in (mod_dir / "rtl", mod_dir):
        if default_dir.is_dir() and default_dir not in incdirs:
            incdirs.append(default_dir)

    sources = _unique_paths(dep_packages + sibling_packages + target_packages + dep_rest + target_rest)
    return Closure(
        target=mod_dir,
        module_dir=mod_dir,
        manifest=manifest,
        sources=sources,
        target_files=_unique_paths(target_files),
        incdirs=_unique_paths(incdirs),
        defines=list(DEFAULT_DEFINES),
        use_amd_stubs=True,
        unresolved=errors,
        top=manifest.get("top") if isinstance(manifest.get("top"), str) else None,
        part=manifest.get("part") if isinstance(manifest.get("part"), str) else None,
        mode="deps",
    )


def _fallback_closure(mod_dir: Path, manifest: dict) -> Closure:
    target_files = _module_rtl_target(mod_dir)
    sibling_packages = _sibling_package_files(mod_dir, target_files, [])
    target_packages = [p for p in target_files if p.stem.lower().endswith("_pkg")]
    target_rest = [p for p in target_files if not p.stem.lower().endswith("_pkg")]
    incdirs = []
    for path in target_files + sibling_packages:
        if path.parent not in incdirs:
            incdirs.append(path.parent)
    for default_dir in (mod_dir / "rtl", mod_dir):
        if default_dir.is_dir() and default_dir not in incdirs:
            incdirs.append(default_dir)
    sources = _unique_paths(sibling_packages + target_packages + target_rest)
    return Closure(
        target=mod_dir,
        module_dir=mod_dir,
        manifest=manifest,
        sources=sources,
        target_files=_unique_paths(target_files),
        incdirs=_unique_paths(incdirs),
        defines=list(DEFAULT_DEFINES),
        use_amd_stubs=True,
        top=manifest.get("top") if isinstance(manifest.get("top"), str) else None,
        part=manifest.get("part") if isinstance(manifest.get("part"), str) else None,
        mode="fallback",
    )


def resolve_module_closure(mod_dir: Path, manifest: dict | None = None) -> Closure:
    mod_dir = mod_dir.resolve()
    if manifest is None:
        manifest = load_manifest(mod_dir)
    if isinstance(manifest.get("semantic"), dict):
        semantic = manifest["semantic"]
        if not semantic.get("packages") and not semantic.get("sources"):
            if manifest.get("deps"):
                base = _deps_closure(mod_dir, manifest)
            else:
                base = _fallback_closure(mod_dir, manifest)
            return _apply_semantic_overrides(base, mod_dir, semantic)
        return _semantic_closure(mod_dir, manifest, semantic)
    if "semantic" in manifest and manifest.get("semantic") is not None and not isinstance(manifest.get("semantic"), dict):
        closure = _fallback_closure(mod_dir, manifest)
        closure.unresolved.append("manifest.semantic 必须是 JSON 对象。")
        return closure
    deps = manifest.get("deps")
    if deps:
        return _deps_closure(mod_dir, manifest)
    return _fallback_closure(mod_dir, manifest)


def _standalone_file_closure(files: list[Path]) -> Closure:
    given = _unique_paths(files)
    errors = []
    for path in given:
        if not path.is_file():
            errors.append(f"目标源码文件不存在: '{path.as_posix()}'。")
    existing = [p for p in given if p.is_file()]
    sibling_pkgs = []
    for directory in sorted({p.parent for p in existing}, key=lambda p: p.as_posix().lower()):
        for candidate in sorted(directory.glob("*_pkg.sv"), key=lambda p: p.name.lower()):
            if candidate.is_file():
                sibling_pkgs.append(candidate.resolve())
    packages = [p for p in existing if p.stem.lower().endswith("_pkg")]
    rest = [p for p in existing if not p.stem.lower().endswith("_pkg")]
    sources = _unique_paths(packages + sibling_pkgs + rest)
    incdirs = _unique_paths(p.parent for p in sources)
    return Closure(
        target=given[0] if given else Path("."),
        module_dir=None,
        manifest={},
        sources=sources,
        target_files=existing,
        incdirs=incdirs,
        defines=list(DEFAULT_DEFINES),
        use_amd_stubs=True,
        unresolved=errors,
        mode="standalone_file",
    )


def _standalone_dir_closure(directory: Path, manifest: dict) -> Closure:
    target_files = _module_rtl_target(directory)
    sibling_packages = _sibling_package_files(directory, target_files, [])
    target_packages = [p for p in target_files if p.stem.lower().endswith("_pkg")]
    target_rest = [p for p in target_files if not p.stem.lower().endswith("_pkg")]
    incdirs = _unique_paths([p.parent for p in target_files + sibling_packages] + [directory / "rtl", directory])
    closure = Closure(
        target=directory,
        module_dir=directory if manifest else None,
        manifest=manifest,
        sources=_unique_paths(sibling_packages + target_packages + target_rest),
        target_files=_unique_paths(target_files),
        incdirs=[p for p in incdirs if p.is_dir()],
        defines=list(DEFAULT_DEFINES),
        use_amd_stubs=True,
        top=manifest.get("top") if isinstance(manifest.get("top"), str) else None,
        part=manifest.get("part") if isinstance(manifest.get("part"), str) else None,
        mode="standalone_dir",
    )
    if not closure.sources:
        closure.unresolved.append(f"目标目录未找到可编译的 RTL 文件: '{directory.as_posix()}'。")
    return closure


def _module_children(directory: Path) -> list[Path]:
    children = []
    if not directory.is_dir():
        return children
    for child in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        data = load_manifest(child)
        if data.get("kind") == "module":
            children.append(child)
    return children


def collect_closures(targets: list[Path], root: Path | None = None) -> list[Closure]:
    """Expand CLI targets into one or more compilation closures."""
    root = root.resolve() if root is not None else None
    closures: list[Closure] = []
    file_groups: dict[tuple, list[Path]] = {}
    ordered_files: list[Path] = []
    explicit_dirs: list[Path] = []

    for raw in targets:
        target = Path(raw)
        if not target.is_absolute():
            target = (Path.cwd() / target)
        target = target.resolve()
        if not target.exists():
            closures.append(Closure(
                target=target,
                module_dir=None,
                unresolved=[f"目标不存在: '{target.as_posix()}'。"],
                mode="missing",
            ))
            continue
        if target.is_file():
            ordered_files.append(target)
            manifest_dir, manifest = find_manifest_ancestor(target, root)
            key = ("module", manifest_dir) if manifest_dir and manifest.get("kind") == "module" else ("standalone", target.parent)
            file_groups.setdefault(key, []).append(target)
        elif target.is_dir():
            explicit_dirs.append(target)

    for key, files in file_groups.items():
        kind, directory = key
        if kind == "module":
            closure = resolve_module_closure(directory)
            explicit = set(_unique_paths(files))
            closure.target_files = [p for p in _unique_paths(files) if p.is_file()]
            closure.target = files[0]
            # Ensure explicitly requested files are compiled even if outside rtl/ conventions.
            for path in explicit:
                if path not in closure.sources and path.is_file() and not _is_excluded_file(path):
                    closure.sources.append(path)
            closure.sources = _unique_paths(closure.sources)
            closures.append(closure)
        else:
            closures.append(_standalone_file_closure(files))

    for target in explicit_dirs:
        manifest = load_manifest(target)
        kind = manifest.get("kind")
        if kind == "module":
            closures.append(resolve_module_closure(target, manifest))
            continue
        if kind == "board_prj":
            closures.append(_standalone_dir_closure(target, manifest))
            continue
        children = _module_children(target)
        if kind == "subsystem" or children:
            if children:
                for child in children:
                    closures.append(resolve_module_closure(child))
            else:
                closure = _standalone_dir_closure(target, manifest)
                closures.append(closure)
            continue
        if (target / "rtl").is_dir() or any(
            p.is_file() and p.suffix.lower() in RTL_SUFFIXES and not _is_excluded_file(p)
            for p in target.iterdir()
        ):
            closures.append(_standalone_dir_closure(target, manifest))
            continue
        children = _module_children(target)
        if children:
            for child in children:
                closures.append(resolve_module_closure(child))
        else:
            closure = _standalone_dir_closure(target, manifest)
            closures.append(closure)

    return closures


def resolve_closure(target: Path, root: Path | None = None) -> Closure:
    """Resolve a single module directory, source file or standalone directory."""
    target = Path(target).resolve()
    if target.is_file():
        manifest_dir, manifest = find_manifest_ancestor(target, root)
        if manifest_dir and manifest.get("kind") == "module":
            closure = resolve_module_closure(manifest_dir, manifest)
            closure.target_files = [target]
            closure.target = target
            if target not in closure.sources and not _is_excluded_file(target):
                closure.sources.append(target)
            closure.sources = _unique_paths(closure.sources)
            return closure
        return _standalone_file_closure([target])
    manifest = load_manifest(target)
    if manifest or (target / MANIFEST_NAME).is_file():
        if manifest.get("kind") == "module":
            return resolve_module_closure(target, manifest)
        if manifest.get("kind") == "subsystem":
            children = _module_children(target)
            if children:
                return resolve_module_closure(children[0])
    return _standalone_dir_closure(target, manifest)
