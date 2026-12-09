"""Safely clean regenerable build and EDA runtime artifacts."""

import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import sys


PROTECTED_FILES = {".gitkeep"}
PROTECTED_EXTENSIONS = {
    ".sv", ".svh", ".v", ".vh", ".vhd", ".vhdl", ".xdc", ".tcl", ".do", ".ps1", ".py",
    ".md", ".bit", ".ltx", ".rpt", ".json", ".docx", ".pdf", ".xlsx",
}
HUMAN_PROTECTED_EXTENSIONS = PROTECTED_EXTENSIONS - {".json"}
DOC_ONLY_PROTECTED_EXTENSIONS = {".md", ".docx", ".pdf", ".xlsx"}
CONTROLLED_SOURCE_SUBTREES = {"rtl", "spec", "doc", "ref", "xdc", "bit"}
QUESTA_WORK_MARKERS = {"_info", "_vmake"}
QUESTA_WORK_SUFFIXES = {".qdb", ".qtl", ".qpg"}

REMOVABLE_DIRS = {
    "build", ".xil", ".vivado-ai", ".format-tidy",
    "work", "xsim.dir", "covstore", "cov_work",
}

REMOVABLE_FILES = {
    "dfx_runtime.txt", "modelsim.ini", "modelsim_local.ini",
    "modelsim_work.ini", "transcript", "vsim.wlf",
}

REMOVABLE_EXTENSIONS = {".log", ".jou", ".ucdb", ".wlf", ".pb", ".dmp", ".qdb", ".qtl", ".qpg"}


def _is_rebuildable_vivado_prj_dir(path: Path) -> bool:
    """Only treat prj/<name>/ as cleanable if it has .xpr AND sibling create_project.tcl."""
    if path.parent.name.lower() != "prj":
        return False
    if not (path.parent / "create_project.tcl").is_file():
        return False
    return any(path.glob("*.xpr"))


def _under_controlled_source_subtree(path: Path, root: Path) -> bool:
    if root.name.lower() in CONTROLLED_SOURCE_SUBTREES:
        return True
    try:
        rel_parts = path.relative_to(root).parts[:-1]
    except ValueError:
        return False
    return any(part.lower() in CONTROLLED_SOURCE_SUBTREES for part in rel_parts)


def _dir_has_extensions(path: Path, extensions: set[str], max_depth: int | None = None) -> bool:
    for base, dirs, files in os.walk(path, followlinks=False):
        rel = Path(base).relative_to(path)
        depth = 0 if rel == Path(".") else len(rel.parts)
        for name in files:
            if Path(name).suffix.lower() in extensions:
                return True
        if max_depth is not None and depth >= max_depth:
            dirs[:] = []
    return False


def _is_questa_work_dir(path: Path) -> bool:
    try:
        entries = list(path.iterdir())
    except OSError:
        return False
    if not entries:
        return True
    for item in entries:
        low = item.name.lower()
        if low in QUESTA_WORK_MARKERS or low.startswith("_lib") or item.suffix.lower() in QUESTA_WORK_SUFFIXES:
            return True
    return False


def _is_root_or_module_build_dir(path: Path, root: Path) -> bool:
    return path.parent == root or (path.parent / ".fpga-workbench.json").is_file()


def _classify_removable_dir(entry: Path, root: Path) -> tuple[bool, str | None]:
    low = entry.name.lower()
    if _under_controlled_source_subtree(entry, root):
        return False, "位于受控源码/文档目录内，禁止整目录删除"
    if low == "build":
        if not _is_root_or_module_build_dir(entry, root):
            return False, "非子系统/模块根下的 build 目录，禁止整目录删除"
        if _dir_has_extensions(entry, DOC_ONLY_PROTECTED_EXTENSIONS, max_depth=1):
            return False, "build 目录顶层含文档文件（.md/.docx/.pdf/.xlsx），请移出后再清理"
        return True, None
    if low == "work":
        if _dir_has_extensions(entry, PROTECTED_EXTENSIONS):
            return False, "work 目录内含受保护源码/文档文件，禁止整目录删除"
        if not _is_questa_work_dir(entry):
            return False, "work 目录缺少 QuestaSim 编译库特征（_info/.qdb），禁止误删"
        return True, None
    if low.startswith("vivado_proj") or _is_rebuildable_vivado_prj_dir(entry):
        if _dir_has_extensions(entry, DOC_ONLY_PROTECTED_EXTENSIONS, max_depth=1):
            return False, "Vivado 工程目录顶层含文档文件，请移出后再清理"
        return True, None
    if _dir_has_extensions(entry, HUMAN_PROTECTED_EXTENSIONS):
        return False, "目录内含受保护源码/文档文件，禁止整目录删除"
    return True, None


def scan_clean_targets(root: Path) -> tuple[list[Path], list[dict]]:
    """Collect cleanable paths and skipped protected dirs under root."""
    root = root.resolve(strict=True)
    targets = []
    skipped = []

    def _walk(directory: Path):
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for entry in entries:
            if entry.is_symlink():
                continue
            low = entry.name.lower()
            if entry.is_dir():
                if low in {".git", ".agents", ".dsh", ".codex", "node_modules"}:
                    continue
                if low in REMOVABLE_DIRS or low.startswith("vivado_proj") or _is_rebuildable_vivado_prj_dir(entry):
                    allowed, reason = _classify_removable_dir(entry, root)
                    if allowed:
                        targets.append(entry)
                    else:
                        skipped.append({
                            "path": entry.relative_to(root).as_posix(),
                            "reason": reason,
                        })
                    continue
                _walk(entry)
            elif entry.is_file():
                # Never touch protected source/doc/report extensions unless explicitly .backup.*
                if ".backup." in low and (low.endswith(".log") or low.endswith(".jou")):
                    targets.append(entry)
                    continue
                if low in PROTECTED_FILES or entry.suffix.lower() in PROTECTED_EXTENSIONS:
                    continue
                if (
                    low in REMOVABLE_FILES
                    or entry.suffix.lower() in REMOVABLE_EXTENSIONS
                    or (entry.suffix.lower() == ".log" and low in {"vivado.log", "run_create_project.log", "build_bit.log"})
                ):
                    targets.append(entry)

    _walk(root)
    return targets, skipped


def find_clean_targets(root: Path):
    """Collect cleanable directories and files under root without descending into matched dirs."""
    targets, _skipped = scan_clean_targets(root)
    return targets


def _handle_remove_readonly(func, path, exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        raise


def run_clean(root: Path, apply: bool = False, as_json: bool = False) -> int:
    targets, skipped = scan_clean_targets(root)
    removed = []
    errors = []

    if apply:
        for item in targets:
            try:
                if item.is_dir():
                    shutil.rmtree(item, onerror=_handle_remove_readonly)
                elif item.is_file():
                    os.chmod(item, stat.S_IWRITE)
                    item.unlink()
                removed.append(item)
            except OSError as exc:
                errors.append({"path": str(item), "error": str(exc)})

    payload = {
        "root": str(root.resolve()),
        "mode": "apply" if apply else "dry-run",
        "count": len(targets),
        "targets": [p.relative_to(root.resolve()).as_posix() for p in targets],
        "removed": [p.relative_to(root.resolve()).as_posix() for p in removed],
        "skipped": skipped,
        "errors": errors,
    }

    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        action = "已清理" if apply else "预演待清理"
        print(f"[{action}] {len(targets)} 项（根目录：{root.resolve()}）")
        for rel in payload["targets"]:
            print(f"  - {rel}")
        for item in skipped:
            print(f"[跳过] {item['path']}：{item['reason']}")
        if errors:
            for err in errors:
                print(f"  ! 删除失败 {err['path']}: {err['error']}", file=sys.stderr)
    return 1 if errors else 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="安全清理 build/ 与 EDA 可再生残留")
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd(), help="子系统或模块根目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="仅预演将要删除的项（默认）")
    mode.add_argument("--apply", action="store_true", help="实际执行删除")
    parser.add_argument("--json", action="store_true", help="输出 UTF-8 JSON")
    args = parser.parse_args(argv)
    return run_clean(args.root, apply=args.apply, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
