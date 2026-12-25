"""Stable command-line entry for FSK Workbench and its standalone RTL skill."""

import argparse
import json
from pathlib import Path
import subprocess
import sys


SKILL = Path(__file__).resolve().parents[1]
WORKBENCH_ROOT = SKILL.parents[1]
TIDY = SKILL / "tools/format_tidy"
CHECK_DIR = TIDY / "fpga_rtl_format_check"
CHECK = CHECK_DIR / "fpga_rtl_format_check_all.py"
CLEANUP = TIDY / "fpga_rtl_format_cleanup/fpga_rtl_format_cleanup.py"
SEMANTIC_LINT = SKILL / "tools/semantic_lint/semantic_lint.py"


def python_command(script, args):
    return [sys.executable, "-X", "utf8", "-B", str(script), *map(str, args)]


def _semantic_profile_tail(tail):
    """Strip `--profile semantic` (or `--profile=semantic`) and signal routing."""
    filtered = []
    routed = False
    index = 0
    while index < len(tail):
        token = tail[index]
        if token == "--profile=semantic":
            routed = True
            index += 1
            continue
        if token == "--profile" and index + 1 < len(tail) and tail[index + 1] == "semantic":
            routed = True
            index += 2
            continue
        filtered.append(token)
        index += 1
    return filtered if routed else None


def _workbench_version() -> str:
    version = "unknown"
    for candidate in (WORKBENCH_ROOT / "plugin.json", WORKBENCH_ROOT / "package.json"):
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8-sig"))
                if data.get("version"):
                    version = str(data["version"])
                    break
            except (OSError, ValueError):
                pass
    sig12 = "unknown"
    try:
        sys.path.insert(0, str(CHECK_DIR))
        from fpga_rtl_format_common import checker_signature
        sig12 = checker_signature()[:12]
    except ImportError:
        pass
    except Exception as exc:
        print(f"[WARN] 无法计算 checker 签名: {exc}", file=sys.stderr)
    return f"{version} (checker {sig12})"


def main(argv=None):
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="FSK FPGA Workbench", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"fsk_wb {_workbench_version()}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", add_help=False, help="检查 RTL，支持 hw、core、habits、full 和 semantic")
    commands.add_parser("tidy", add_help=False, help="预演或应用支持的格式整理")
    commands.add_parser("gate", add_help=False, help="一条龙 RTL 闭环门禁（可选 --fix 机修 + hw/core + habits + 自动 semantic）")
    commands.add_parser("new", add_help=False, help="从模板创建模块、子系统或板级工程")
    commands.add_parser("doc", add_help=False, help="受控更新验证/综合/实现/快照/踩坑文档")
    commands.add_parser("doctor", add_help=False, help="执行 D1–D7（+ 可选 D8 语义检查）规范与刚性骨架门禁巡检")
    commands.add_parser("clean", add_help=False, help="安全清理 build/ 与 EDA 可再生残留")
    commands.add_parser("init-skeleton", add_help=False, help="按刚性骨架补齐缺失目录与标准文档")
    commands.add_parser("run", add_help=False, help="零泄漏统一运行仿真/综合/板级工程")
    commands.add_parser("wave-slice", add_help=False, help="将失败时刻附近的 VCD/WLF 波形切片为事件时间 JSON")
    commands.add_parser("mutate", add_help=False, help="在隔离沙箱内执行 RTL 单点变异抽检")
    status = commands.add_parser("status", help="只读扫描模块及已有证据")
    status.add_argument("root", type=Path, nargs="?", default=Path.cwd(), help="模块或子系统根目录")
    status.add_argument("--json", action="store_true", help="输出 UTF-8 JSON")
    core = status.add_mutually_exclusive_group()
    core.add_argument("--core-report", type=Path, help="与该工程根对应的 core JSON 报告")
    core.add_argument("--check", action="store_true", help="即时运行一次只读 core 与 habits 检查")

    if args and args[0] in {"check", "tidy", "gate", "new", "doc", "doctor", "clean", "init-skeleton", "run", "wave-slice", "mutate"}:
        command, *tail = args
        scripts = {
            "check": CHECK,
            "tidy": CLEANUP,
            "gate": SKILL / "scripts/workbench_gate.py",
            "new": SKILL.parent / "fpga-module-scaffold/scripts/scaffold_module.py",
            "doc": SKILL / "scripts/workbench_doc.py",
            "doctor": SKILL / "scripts/workbench_doctor.py",
            "clean": SKILL / "scripts/workbench_clean.py",
            "init-skeleton": SKILL / "scripts/workbench_skeleton.py",
            "run": SKILL / "scripts/workbench_run.py",
            "wave-slice": SKILL / "scripts/workbench_vcd_slicer.py",
            "mutate": SKILL / "scripts/workbench_rtl_mutator.py",
        }
        if command == "check":
            semantic_tail = _semantic_profile_tail(tail)
            if semantic_tail is not None:
                return subprocess.run(python_command(SEMANTIC_LINT, semantic_tail), check=False).returncode
        script = scripts[command]
        if command == "new" and not script.is_file():
            parser.error("new 需要安装同级 fpga-module-scaffold，或直接运行该 Skill 的 scaffold_module.py。")
        return subprocess.run(python_command(script, tail), check=False).returncode

    options = parser.parse_args(args)
    sys.dont_write_bytecode = True
    from workbench_status import collect, render

    try:
        report = collect(options.root, options.core_report, options.check)
        render(report, options.json)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
