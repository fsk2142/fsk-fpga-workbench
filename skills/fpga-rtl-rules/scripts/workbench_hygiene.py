"""Shared workspace hygiene, SHA256, manifest, and Markdown link helpers."""

from hashlib import sha256
import json
from pathlib import Path
import re

from workbench_schema import (
    BOARD_REQUIRED_DIRS,
    BOARD_REQUIRED_DOC_FILES,
    BOARD_REQUIRED_FILES,
    BOARD_RUNTIME_DIRS,
    GITKEEP,
    MODULE_REQUIRED_DIRS,
    MODULE_REQUIRED_FILES,
    MODULE_REQUIRED_SPEC_FILES,
    MODULE_RUNTIME_DIRS,
    SUBSYSTEM_REQUIRED_DIRS,
    SUBSYSTEM_REQUIRED_FILES,
    SUBSYSTEM_RUNTIME_DIRS,
)


MARKER = ".fpga-workbench.json"
RTL_EXTENSIONS = {".sv", ".svh", ".v", ".vh"}
NON_DIR_DEP_SUFFIXES = {".svh", ".vh", ".sv", ".v", ".inc"}

SUBSYSTEM_FILES = set(SUBSYSTEM_REQUIRED_FILES)
SUBSYSTEM_AUX_DIRS = set(SUBSYSTEM_REQUIRED_DIRS) | set(SUBSYSTEM_RUNTIME_DIRS)

MODULE_FILES = set(MODULE_REQUIRED_FILES)
MODULE_DIRS = set(MODULE_REQUIRED_DIRS) | set(MODULE_RUNTIME_DIRS)
MODULE_SPEC_FILES = set(MODULE_REQUIRED_SPEC_FILES)

BOARD_FILES = set(BOARD_REQUIRED_FILES)
BOARD_DIRS = set(BOARD_REQUIRED_DIRS) | set(BOARD_RUNTIME_DIRS)
BOARD_DOC_FILES = set(BOARD_REQUIRED_DOC_FILES)

DATED_MD_RE = re.compile(r"202\d[_-]\d{2}(?:[_-]\d{2})?")
FUZZY_SCRIPT_NAMES = {"comp.py", "tmp.py", "temp.py", "test1.py", "test2.py", "old.py"}
SIM_STUB_NAMES = {"glbl.v"}
SIM_STUB_PREFIXES = ("xpm_", "xilinx7_prim", "ultrascale_prim")
TEMP_EXTENSIONS = {".log", ".jou", ".dcp", ".ucdb", ".wlf", ".pb", ".dmp", ".wdb", ".qdb", ".qtl", ".qpg"}
TEMP_DIR_NAMES = {".xil", ".vivado-ai", ".format-tidy", "work", "xsim.dir", "covstore", "cov_work"}
TEMP_FILE_NAMES = {"dfx_runtime.txt", "modelsim.ini", "modelsim_local.ini", "modelsim_work.ini", "transcript"}

MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`]*`")

LINE_LIMITS = {
    "lint.md": 25,
    "pitfalls.md": 120,
}

REQUIRED_HEADINGS = {
    "spec.md": ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8."),
    "lint.md": ("# ",),
    "verif.md": ("## 1.", "## 2.", "## 3.", "## 4.", "## 5."),
    "synth.md": ("## 1.", "## 2.", "## 3.", "## 4."),
    "impl.md": ("## 1.", "## 2.", "## 3."),
    "board_bringup.md": ("## 1.", "## 2.", "## 3."),
}

DIAGRAM_RE = re.compile(r"```(?:mermaid|text)\b", re.IGNORECASE)
WIN_ABS_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s`\"')]+")


def has_diagram_block(text: str) -> bool:
    return bool(DIAGRAM_RE.search(text))


def find_abs_windows_paths(text: str) -> list[str]:
    stripped = CODE_FENCE_RE.sub("", text)
    return WIN_ABS_PATH_RE.findall(stripped)


def count_revision_rows(text: str) -> int:
    """Count data rows under '## 8. 修订历史' or '## 3. 修订历史'."""
    m = re.search(r"^##\s+[38]\.\s*修订历史\s*$", text, re.MULTILINE)
    if not m:
        return 0
    tail = text[m.end():]
    nxt = re.search(r"^##\s+", tail, re.MULTILINE)
    section = tail[:nxt.start()] if nxt else tail
    rows = [ln for ln in section.splitlines() if ln.strip().startswith("|")]
    return max(0, len(rows) - 2)


def load_manifest(directory: Path):
    marker = directory / MARKER
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def resolve_dep_dir(mod_dir: Path, dep: str) -> Path | None:
    """Resolve a ``manifest.deps`` entry to an existing directory, or ``None``.

    Mirrors ``manifest_closure.py`` semantics: non-directory file suffixes are
    skipped, the module-local path is tried first, and bare relative names fall
    back to a sibling directory under ``mod_dir.parent`` (e.g. ``"c2d_pkg"``).
    """
    if not isinstance(dep, str):
        return None
    text = dep.strip()
    if not text:
        return None
    raw = Path(text)
    if raw.suffix.lower() in NON_DIR_DEP_SUFFIXES:
        return None
    try:
        if raw.is_absolute():
            candidate = raw.resolve()
            return candidate if candidate.is_dir() else None
        candidate = (mod_dir / raw).resolve()
        if candidate.is_dir():
            return candidate
        if ".." not in raw.parts and not text.startswith((".", "/", "\\")):
            sibling = (mod_dir.parent / raw).resolve()
            if sibling.is_dir():
                return sibling
    except OSError:
        return None
    return None


def find_nearest_container(path: Path, stop_root: Path):
    """Walk upward from path to stop_root to find nearest .fpga-workbench.json container."""
    current = path if path.is_dir() else path.parent
    stop_resolved = stop_root.resolve()
    while True:
        data = load_manifest(current)
        if data is not None:
            return current, data
        if current.resolve() == stop_resolved or current.parent == current:
            return None, None
        current = current.parent


def compute_rtl_sha256(rtl_dir: Path, short: bool = False) -> str:
    """Deterministic SHA256 over all .sv/.svh/.v files under rtl_dir."""
    if not rtl_dir.is_dir():
        return "0" * (12 if short else 64)
    digest = sha256()
    files = sorted(
        (p for p in rtl_dir.rglob("*") if p.is_file() and p.suffix.lower() in RTL_EXTENSIONS),
        key=lambda p: p.relative_to(rtl_dir).as_posix(),
    )
    for file_path in files:
        rel = file_path.relative_to(rtl_dir).as_posix().encode("utf-8")
        digest.update(rel + b"\0")
        digest.update(file_path.read_bytes())
        digest.update(b"\0")
    hex_digest = digest.hexdigest()
    return hex_digest[:12] if short else hex_digest


def find_broken_md_links(md_path: Path):
    """Return list of broken relative link targets in a Markdown file."""
    try:
        text = md_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    stripped = CODE_FENCE_RE.sub("", text)
    stripped = INLINE_CODE_RE.sub("", stripped)
    broken = []
    for raw_target in MD_LINK_RE.findall(stripped):
        target = raw_target.strip()
        if not target or target.startswith(("#", "http://", "https://", "mailto:", "file://", "conversation://")):
            continue
        target = target.split("#", 1)[0].strip()
        if not target:
            continue
        resolved = (md_path.parent / target).resolve()
        if not resolved.exists():
            broken.append(target)
    return broken


def is_sim_stub_name(filename: str) -> bool:
    low = filename.lower()
    return low in SIM_STUB_NAMES or "_stub" in low or low.startswith(SIM_STUB_PREFIXES)


def _collect_upstream_rtl_names(subsystem_root: Path):
    names = set()
    for child in subsystem_root.iterdir():
        if not child.is_dir():
            continue
        manifest = load_manifest(child)
        if manifest and manifest.get("kind") == "module" and (child / "rtl").is_dir():
            for src in (child / "rtl").rglob("*"):
                if src.is_file() and src.suffix.lower() in {".sv", ".svh"}:
                    names.add(src.name)
    # Also check sibling subsystems under parent (e.g. ethernet/ when checking camera_2d/)
    parent = subsystem_root.parent
    if parent.is_dir() and parent != subsystem_root:
        for sibling in parent.iterdir():
            if not sibling.is_dir() or sibling == subsystem_root:
                continue
            sib_manifest = load_manifest(sibling)
            if sib_manifest and sib_manifest.get("kind") == "subsystem":
                for child in sibling.iterdir():
                    if child.is_dir() and (child / "rtl").is_dir():
                        for src in (child / "rtl").rglob("*"):
                            if src.is_file() and src.suffix.lower() in {".sv", ".svh"}:
                                names.add(src.name)
    return names


def check_single_file_hygiene(root: Path, target: Path):
    """Fast single-file hygiene check for PostToolUse hook.

    Returns list of dicts: {"rule": "W01".."W05", "line": 1, "reason": "..."}
    """
    findings = []
    if not target.is_file():
        return findings

    try:
        rel = target.relative_to(root)
    except ValueError:
        return findings

    parts_lower = [p.lower() for p in rel.parts]
    if "build" in parts_lower or "_archive" in parts_lower:
        return findings

    name = target.name
    if name == GITKEEP:
        return findings
    low_name = name.lower()
    parent_low = target.parent.name.lower()

    # W02: Temp / fuzzy / backup files outside build/
    if (
        (name.startswith("_") and name != "__init__.py" and not name.startswith("_keep"))
        or low_name in FUZZY_SCRIPT_NAMES
        or "_old." in low_name
        or "_tmp." in low_name
        or "_bak." in low_name
        or target.suffix.lower() in TEMP_EXTENSIONS
        or ".backup." in low_name
        or low_name in TEMP_FILE_NAMES
    ):
        findings.append({
            "rule": "W02",
            "line": 1,
            "reason": f"禁止在受控目录放置临时/模糊命名或可再生文件 '{name}'，请移入 build/tmp/ 或使用规范全称。",
        })

    container, manifest = find_nearest_container(target, root)
    kind = manifest.get("kind") if manifest else None

    # W01: Non-whitelist or dated .md in spec/ or doc/
    if target.suffix.lower() == ".md":
        if DATED_MD_RE.search(name):
            findings.append({
                "rule": "W01",
                "line": 1,
                "reason": f"禁止新建带日期的过程流水账文档 '{name}'，请更新现有标准文档或调用 fsk_wb.py doc。",
            })
        elif parent_low == "spec" and kind == "module" and name not in MODULE_SPEC_FILES:
            findings.append({
                "rule": "W01",
                "line": 1,
                "reason": f"模块 spec/ 仅允许 {sorted(MODULE_SPEC_FILES)}，禁止新建 '{name}'。",
            })
        elif parent_low == "doc" and kind == "board_prj" and name not in BOARD_DOC_FILES:
            findings.append({
                "rule": "W01",
                "line": 1,
                "reason": f"板级 doc/ 仅允许 {sorted(BOARD_DOC_FILES)}，禁止新建 '{name}'。",
            })
        elif kind == "subsystem" and target.parent == container and name not in SUBSYSTEM_FILES:
            findings.append({
                "rule": "W01",
                "line": 1,
                "reason": f"子系统根目录仅允许 README.md 与 HANDOFF.md，禁止新建 '{name}'。",
            })

    # W04: Line limits and required headings for controlled markdown
    if target.suffix.lower() == ".md" and parent_low in {"spec", "verif", "synth", "doc"}:
        try:
            lines = target.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            lines = []
        limit = LINE_LIMITS.get(name)
        if limit and len(lines) > limit:
            findings.append({
                "rule": "W04",
                "line": limit + 1,
                "reason": f"文档 '{name}' 当前 {len(lines)} 行，超过 {limit} 行红线，请精简并保持覆盖写。",
            })
        required = REQUIRED_HEADINGS.get(name)
        if required:
            text_joined = "\n".join(lines)
            missing = [h for h in required if h not in text_joined]
            if missing:
                findings.append({
                    "rule": "W04",
                    "line": 1,
                    "reason": f"文档 '{name}' 缺少标准标题 {missing}，请按统一模板补全或使用 fsk_wb.py doc。",
                })
            if name == "spec.md":
                if not has_diagram_block(text_joined):
                    findings.append({
                        "rule": "W04",
                        "line": 1,
                        "reason": "spec.md 必须包含功能框架图代码块（```mermaid 或 ```text）。",
                    })
                if "| 版本 |" not in text_joined:
                    findings.append({
                        "rule": "W04",
                        "line": 1,
                        "reason": "spec.md 第 8 节修订历史缺少 '| 版本 |' 精简表格。",
                    })
                elif count_revision_rows(text_joined) > 12:
                    findings.append({
                        "rule": "W04",
                        "line": 1,
                        "reason": "spec.md 修订历史超过 12 条，请保持精简只留关键版本里程碑。",
                    })
                abs_paths = find_abs_windows_paths(text_joined)
                if abs_paths:
                    findings.append({
                        "rule": "W04",
                        "line": 1,
                        "reason": f"spec.md 禁止出现本机绝对路径 {abs_paths[0]}，请改用相对路径。",
                    })

    # W05: Simulation stubs inside rtl/
    if "rtl" in parts_lower and is_sim_stub_name(name):
        findings.append({
            "rule": "W05",
            "line": 1,
            "reason": f"仿真桩 '{name}' 不得放在 rtl/ 中，请移至 verif/models/ 或 scripts/sim_stubs/。",
        })

    # W03: Board project RTL mirror check
    if kind == "board_prj" and "rtl" in parts_lower and target.suffix.lower() in {".sv", ".svh"}:
        sub_container, _ = find_nearest_container(container.parent, root)
        sub_root = sub_container if sub_container else root
        upstream = _collect_upstream_rtl_names(sub_root)
        if name in upstream:
            findings.append({
                "rule": "W03",
                "line": 1,
                "reason": f"禁止向板级工程 rtl/ 拷贝上游模块源码 '{name}'，请在 prj/rtl_sources.tcl 用相对路径引用。",
            })

    return findings
