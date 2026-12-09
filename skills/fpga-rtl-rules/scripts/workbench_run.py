"""Zero-leak unified runner for QuestaSim and Vivado under <subsystem>/build/."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from workbench_hygiene import load_manifest


DEFAULT_VIVADO_CANDIDATES = (
    Path(r"C:\AMDDesignTools\2025.2\Vivado\bin\vivado.bat"),
    Path(r"C:\Xilinx\Vivado\2025.2\bin\vivado.bat"),
)


def resolve_build_root(target: Path) -> Path:
    parent = target.parent
    pm = load_manifest(parent)
    if pm and pm.get("kind") == "subsystem":
        return parent / "build" / target.name
    raise ValueError(f"{target} 不在子系统 (kind=subsystem) 目录下，禁止在模块内创建 build/；请先建立子系统或移入子系统。")


def find_vivado(explicit: Path | None) -> str:
    if explicit:
        return str(explicit)
    env_vivado = os.environ.get("XILINX_VIVADO")
    if env_vivado:
        for rel in ("bin/vivado.bat", "bin/vivado"):
            cand = Path(env_vivado) / rel
            if cand.is_file():
                return str(cand)
    for cmd in ("vivado.bat", "vivado"):
        found = shutil.which(cmd)
        if found:
            return found
    for pattern in (r"C:\AMDDesignTools\*\Vivado\bin\vivado.bat", r"C:\Xilinx\Vivado\*\bin\vivado.bat"):
        matches = sorted(Path(pattern[:3]).glob(pattern[3:]), reverse=True)
        for cand in matches:
            if cand.is_file():
                return str(cand)
    raise FileNotFoundError("未找到 Vivado 可执行文件，请通过 --vivado 或 XILINX_VIVADO 指定。")


def find_pwsh() -> str:
    for cmd in ("pwsh", "powershell"):
        found = shutil.which(cmd)
        if found:
            return found
    raise FileNotFoundError("未找到 pwsh 或 powershell。")


def cmd_sim(args) -> int:
    target = args.target.resolve(strict=True)
    runner = target / "verif/run_all.ps1"
    if not runner.is_file():
        raise FileNotFoundError(f"未找到仿真入口: {runner}")
    pwsh = find_pwsh()
    return subprocess.run([pwsh, "-NoProfile", "-File", str(runner)], cwd=target, check=False).returncode


def cmd_synth(args) -> int:
    module = args.module.resolve(strict=True)
    tcl = module / "synth/run_synth.tcl"
    if not tcl.is_file():
        raise FileNotFoundError(f"未找到综合脚本: {tcl}")
    vivado = find_vivado(args.vivado)
    build_dir = resolve_build_root(module) / "synth"
    build_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["XILINX_LOCAL_USER_DATA"] = "NO"
    cmd = [
        vivado, "-mode", "batch", "-notrace",
        "-log", str(build_dir / "run_synth.log"),
        "-journal", str(build_dir / "run_synth.jou"),
        "-source", str(tcl),
    ]
    if args.part:
        cmd.extend(["-tclargs", args.part])
    return subprocess.run(cmd, cwd=build_dir, env=env, check=False).returncode


def cmd_board(args) -> int:
    board = args.board.resolve(strict=True)
    step_map = {
        "create": ("vivado", board / "prj/create_project.tcl", "run_create_project"),
        "bit": ("vivado", board / "prj/build_bit.tcl", "build_bit"),
        "synth": ("synth", board / "prj/run_board_synth.tcl", "run_board_synth"),
    }
    sub_name, tcl, log_stem = step_map[args.step]
    if not tcl.is_file():
        raise FileNotFoundError(f"未找到板级脚本: {tcl}")
    vivado = find_vivado(args.vivado)
    build_dir = resolve_build_root(board) / sub_name
    build_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["XILINX_LOCAL_USER_DATA"] = "NO"
    cmd = [
        vivado, "-mode", "batch", "-notrace",
        "-log", str(build_dir / f"{log_stem}.log"),
        "-journal", str(build_dir / f"{log_stem}.jou"),
        "-source", str(tcl),
    ]
    return subprocess.run(cmd, cwd=build_dir, env=env, check=False).returncode


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="零泄漏统一运行 QuestaSim / Vivado（产物隔离至 <subsystem>/build/）")
    sub = parser.add_subparsers(dest="stage", required=True)

    p_sim = sub.add_parser("sim", help="运行模块或板级联合仿真")
    p_sim.add_argument("target", type=Path)

    p_synth = sub.add_parser("synth", help="在 build/<mod>/synth/ 下零泄漏运行 OOC 综合")
    p_synth.add_argument("module", type=Path)
    p_synth.add_argument("--part", default=None)
    p_synth.add_argument("--vivado", type=Path, default=None)

    p_board = sub.add_parser("board", help="在 build/<board>/ 下零泄漏运行板级 Vivado 流程")
    p_board.add_argument("board", type=Path)
    p_board.add_argument("--step", choices=("create", "bit", "synth"), required=True)
    p_board.add_argument("--vivado", type=Path, default=None)

    args = parser.parse_args(argv)
    try:
        if args.stage == "sim":
            return cmd_sim(args)
        if args.stage == "synth":
            return cmd_synth(args)
        return cmd_board(args)
    except (OSError, FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
