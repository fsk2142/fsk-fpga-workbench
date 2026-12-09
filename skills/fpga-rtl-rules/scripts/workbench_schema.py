"""Single-source rigid skeleton schema for subsystem, module, and board_prj."""

from pathlib import Path


GITKEEP = ".gitkeep"
GIT_META_FILES = (".gitignore", ".gitattributes")

# Subsystem
SUBSYSTEM_REQUIRED_FILES = (".fpga-workbench.json", "README.md", "HANDOFF.md")
SUBSYSTEM_REQUIRED_DIRS = ("ref", "scripts")
SUBSYSTEM_RUNTIME_DIRS = ("build",)

# Module
MODULE_REQUIRED_FILES = (".fpga-workbench.json",)
MODULE_REQUIRED_DIRS = ("rtl", "spec", "verif", "synth")
MODULE_REQUIRED_SUBDIRS = (
    "verif/cases",
    "verif/models",
    "verif/scripts",
    "verif/vectors",
    "synth/reports",
)
MODULE_OPTIONAL_RTL_SUBDIRS = ("arch",)
MODULE_REQUIRED_SPEC_FILES = ("spec.md", "pitfalls.md", "lint.md")
MODULE_RUNTIME_DIRS = ()

# Board project
BOARD_REQUIRED_FILES = (".fpga-workbench.json", "README.md")
BOARD_REQUIRED_DIRS = ("rtl", "xdc", "prj", "verif", "doc", "ref", "bit")
BOARD_REQUIRED_SUBDIRS = (
    "verif/cases",
    "verif/models",
    "verif/host",
    "doc/reports",
)
BOARD_REQUIRED_PRJ_FILES = ("rtl_sources.tcl", "create_project.tcl", "build_bit.tcl", "run_vivado.ps1")
BOARD_REQUIRED_VERIF_FILES = ("run.do", "run_all.ps1", "verif.md")
BOARD_REQUIRED_DOC_FILES = ("impl.md", "board_bringup.md", "pitfalls.md")
BOARD_RUNTIME_DIRS = ()


def module_required_verif_files(name: str) -> tuple[str, ...]:
    return (
        f"tb_{name}.sv",
        f"tb_{name}_cov.sv",
        "run.do",
        "run_all.ps1",
        "verif.md",
    )


def module_allowed_verif_files(name: str) -> set[str]:
    return set(module_required_verif_files(name)) | {f"{name}_tb_common.svh"}


def module_required_synth_files(name: str, manifest: dict | None) -> tuple[str, ...]:
    files = ["run_synth.tcl", "run_synth.ps1", "synth.md"]
    is_pkg = bool((manifest or {}).get("is_package"))
    if not is_pkg:
        files.append(f"{name}.xdc")
    clocks = (manifest or {}).get("clocks")
    if isinstance(clocks, dict) and len(clocks) > 1:
        files.append("report_cdc.tcl")
    return tuple(files)
