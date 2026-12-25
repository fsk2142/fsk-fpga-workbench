"""Initialize missing rigid skeleton directories (.gitkeep) and baseline docs without overwriting."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys

from workbench_hygiene import load_manifest
from workbench_schema import (
    BOARD_REQUIRED_DIRS,
    BOARD_REQUIRED_DOC_FILES,
    BOARD_REQUIRED_SUBDIRS,
    GITKEEP,
    MODULE_REQUIRED_DIRS,
    MODULE_REQUIRED_SPEC_FILES,
    MODULE_REQUIRED_SUBDIRS,
    SUBSYSTEM_REQUIRED_DIRS,
)


def _ensure_dir(directory: Path, created: list[str], root: Path, dry_run: bool):
    if not directory.is_dir():
        created.append(directory.relative_to(root).as_posix() + "/")
        if not dry_run:
            directory.mkdir(parents=True, exist_ok=True)
        has_files = False
    else:
        has_files = any(directory.iterdir())
    if not has_files:
        keep = directory / GITKEEP
        if not keep.exists():
            created.append(keep.relative_to(root).as_posix())
            if not dry_run:
                keep.write_text("", encoding="utf-8")


def _ensure_file(path: Path, content: str, created: list[str], root: Path, dry_run: bool):
    if path.exists():
        return
    created.append(path.relative_to(root).as_posix())
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def _doc_stub(name: str, doc_name: str) -> str:
    today = date.today().isoformat()
    if doc_name == "spec.md":
        return (
            f"# {name} — 模块设计规格\n\n"
            f"- **顶层模块**：`{name}` ｜ **版本**：`v1.0` ｜ **状态**：`draft` ｜ **更新日期**：{today}\n"
            f"- **RTL 源码**：`rtl/{name}.sv`\n\n"
            "## 1. 功能与范围\n\n待补充。\n\n"
            "## 2. 功能框架与子模块\n\n"
            "```mermaid\nflowchart LR\n    IN[\"输入\"] --> CORE[\"" + name + "\"] --> OUT[\"输出\"]\n```\n\n"
            "## 3. 时钟与复位\n\n待补充。\n\n"
            "## 4. 参数与 R65 守卫\n\n无。\n\n"
            "## 5. 顶层接口\n\n待补充。\n\n"
            "## 6. 协议、状态机与关键时序\n\n待补充。\n\n"
            "## 7. 设计边界与未覆盖项\n\n待补充。\n\n"
            "## 8. 修订历史\n\n| 版本 | 日期 | 变更摘要 |\n| --- | --- | --- |\n| v1.0 | " + today + " | 初版规格建立 |\n"
        )
    if doc_name == "pitfalls.md":
        return f"# {name} — 踩坑与防复发备忘\n\n（仅记录仍有效的硬件/仿真坑点、反直觉约束及未关闭限制；篇幅保持 ≤120 行。）\n"
    if doc_name == "lint.md":
        return (
            f"# {name} — 质量快照\n\n"
            f"- **总结论**：未运行 ｜ **更新日期**：{today} ｜ `rtl_sha256: pending`\n\n"
            "| 检查项 | 结论 | 关键指标 | 工具 | 证据 |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| RTL 格式与硬件门禁 (`core`) | 未运行 | - | fsk_wb | [rtl/](../rtl/) |\n"
            "| RTL 习惯 (`habits`) | 未运行 | - | fsk_wb | [rtl/](../rtl/) |\n"
            "| 功能仿真 | 未运行 | - | QuestaSim | [verif.md](../verif/verif.md) |\n"
            "| 覆盖率 | 未运行 | - | vcover | [verif.md](../verif/verif.md) |\n"
            "| OOC 综合与时序 | 未运行 | - | Vivado | [synth.md](../synth/synth.md) |\n"
            "| CDC 检查 | 未运行 | - | Vivado | [synth.md](../synth/synth.md) |\n"
        )
    if doc_name == "verif.md":
        return (
            f"# {name} — 验证与覆盖率报告\n\n- **结论**：未运行 ｜ **日期**：{today} ｜ **工具**：QuestaSim\n\n"
            "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n## 4. 关键验证场景\n\n## 5. 验证边界与未覆盖项\n"
        )
    if doc_name == "synth.md":
        return (
            f"# {name} — OOC 综合与时序报告\n\n- **结论**：未运行 ｜ **日期**：{today} ｜ **工具**：Vivado\n\n"
            "## 1. 复现命令\n\n## 2. 资源与时序汇总\n\n## 3. CDC 与告警说明\n\n## 4. 阶段限制\n"
        )
    if doc_name == "impl.md":
        return (
            f"# {name} — 板级综合与实现基线\n\n- **结论**：未运行\n\n"
            "## 1. 复现命令\n\n## 2. 资源与布线后时序汇总\n\n## 3. 交付产物\n"
        )
    if doc_name == "board_bringup.md":
        return (
            f"# {name} — 上板指南与实测基线\n\n"
            "## 1. 硬件连接与上电\n\n## 2. 上板实测脚本与结果基线\n\n## 3. 接口与配置注意事项\n"
        )
    if doc_name == "README.md":
        return f"# {name}\n\n## 1. 功能框架与工程组成\n\n## 2. 常用命令\n\n## 3. 修订历史\n\n| 版本 | 日期 | 变更摘要 |\n| --- | --- | --- |\n| v1.0 | {today} | 初版建立 |\n"
    if doc_name == "HANDOFF.md":
        return f"# {name} 工程交接\n\n- **更新日期**：{today}\n"
    return ""


def _init_module(mod_dir: Path, root: Path, created: list[str], dry_run: bool):
    for d in MODULE_REQUIRED_DIRS:
        _ensure_dir(mod_dir / d, created, root, dry_run)
    for sd in MODULE_REQUIRED_SUBDIRS:
        _ensure_dir(mod_dir / sd, created, root, dry_run)
    for sf in MODULE_REQUIRED_SPEC_FILES:
        _ensure_file(mod_dir / "spec" / sf, _doc_stub(mod_dir.name, sf), created, root, dry_run)
    _ensure_file(mod_dir / "verif/verif.md", _doc_stub(mod_dir.name, "verif.md"), created, root, dry_run)
    _ensure_file(mod_dir / "synth/synth.md", _doc_stub(mod_dir.name, "synth.md"), created, root, dry_run)


def _init_board(board_dir: Path, root: Path, created: list[str], dry_run: bool):
    _ensure_file(board_dir / "README.md", _doc_stub(board_dir.name, "README.md"), created, root, dry_run)
    for d in BOARD_REQUIRED_DIRS:
        _ensure_dir(board_dir / d, created, root, dry_run)
    for sd in BOARD_REQUIRED_SUBDIRS:
        _ensure_dir(board_dir / sd, created, root, dry_run)
    for df in BOARD_REQUIRED_DOC_FILES:
        _ensure_file(board_dir / "doc" / df, _doc_stub(board_dir.name, df), created, root, dry_run)
    _ensure_file(board_dir / "verif/verif.md", _doc_stub(board_dir.name, "verif.md"), created, root, dry_run)


def run_init_skeleton(root: Path, dry_run: bool = False, as_json: bool = False) -> int:
    root = root.resolve(strict=True)
    manifest = load_manifest(root)
    if not manifest:
        raise ValueError(f"缺少有效的 .fpga-workbench.json: {root}")
    created: list[str] = []
    kind = manifest.get("kind")
    if kind == "module":
        _init_module(root, root, created, dry_run)
    elif kind == "board_prj":
        _init_board(root, root, created, dry_run)
    elif kind == "subsystem":
        _ensure_file(root / "README.md", _doc_stub(root.name, "README.md"), created, root, dry_run)
        _ensure_file(root / "HANDOFF.md", _doc_stub(root.name, "HANDOFF.md"), created, root, dry_run)
        for d in SUBSYSTEM_REQUIRED_DIRS:
            _ensure_dir(root / d, created, root, dry_run)
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.is_symlink():
                continue
            cm = load_manifest(child)
            if not cm:
                continue
            if cm.get("kind") == "module":
                _init_module(child, root, created, dry_run)
            elif cm.get("kind") == "board_prj":
                _init_board(child, root, created, dry_run)
    else:
        raise ValueError(f"不支持的 kind: {kind}")

    if as_json:
        print(json.dumps({
            "root": str(root),
            "mode": "dry-run" if dry_run else "apply",
            "count": len(created),
            "created": created,
        }, ensure_ascii=False, indent=2))
    else:
        tag = "预演待补齐" if dry_run else "已补齐"
        print(f"[{tag}] {len(created)} 项（根目录：{root}）")
        for rel in created:
            print(f"  + {rel}")
    return 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="按刚性骨架补齐缺失目录(.gitkeep)与标准文档")
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd(), help="子系统、模块或板级工程根目录")
    parser.add_argument("--dry-run", action="store_true", help="仅预演将补齐的项")
    parser.add_argument("--json", action="store_true", help="输出 UTF-8 JSON")
    args = parser.parse_args(argv)
    try:
        return run_init_skeleton(args.root, dry_run=args.dry_run, as_json=args.json)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
