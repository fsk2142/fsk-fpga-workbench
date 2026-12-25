"""Deterministic workspace hygiene & rigid-schema gate audit (D1–D7, optional D8 semantic)."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

from fsk_wb import CHECK, SEMANTIC_LINT, python_command
from workbench_hygiene import (
    DATED_MD_RE,
    FUZZY_SCRIPT_NAMES,
    LINE_LIMITS,
    MARKER,
    REQUIRED_HEADINGS,
    RTL_EXTENSIONS,
    TEMP_DIR_NAMES,
    TEMP_EXTENSIONS,
    TEMP_FILE_NAMES,
    compute_rtl_sha256,
    count_revision_rows,
    find_abs_windows_paths,
    find_broken_md_links,
    has_diagram_block,
    is_sim_stub_name,
    load_manifest,
    resolve_dep_dir,
)
from workbench_schema import (
    BOARD_REQUIRED_DIRS,
    BOARD_REQUIRED_DOC_FILES,
    BOARD_REQUIRED_FILES,
    BOARD_REQUIRED_PRJ_FILES,
    BOARD_REQUIRED_SUBDIRS,
    BOARD_REQUIRED_VERIF_FILES,
    BOARD_RUNTIME_DIRS,
    GITKEEP,
    GIT_META_FILES,
    MODULE_OPTIONAL_RTL_SUBDIRS,
    MODULE_REQUIRED_DIRS,
    MODULE_REQUIRED_FILES,
    MODULE_REQUIRED_SPEC_FILES,
    MODULE_REQUIRED_SUBDIRS,
    MODULE_RUNTIME_DIRS,
    SUBSYSTEM_REQUIRED_DIRS,
    SUBSYSTEM_REQUIRED_FILES,
    SUBSYSTEM_RUNTIME_DIRS,
    module_allowed_verif_files,
    module_required_synth_files,
    module_required_verif_files,
)


def _add_issue(issues, code, severity, path, message):
    issues.append({
        "code": code,
        "severity": severity,
        "path": path,
        "message": message,
    })


def _check_temp_and_naming(directory: Path, root: Path, issues):
    for entry in sorted(directory.rglob("*"), key=lambda p: p.as_posix().lower()):
        if entry.is_symlink():
            continue
        rel = entry.relative_to(root).as_posix()
        parts_low = [p.lower() for p in entry.relative_to(root).parts]
        if "build" in parts_low or ".git" in parts_low:
            continue
        if entry.name == GITKEEP:
            continue
        low = entry.name.lower()
        if entry.is_dir():
            if low in TEMP_DIR_NAMES or low.startswith("vivado_proj"):
                _add_issue(issues, "D1", "ERROR", rel, f"存在未清理的临时目录 '{entry.name}'，请移至 build/ 或执行 clean。")
        elif entry.is_file():
            if (
                (entry.name.startswith("_") and entry.name != "__init__.py" and not entry.name.startswith("_keep"))
                or low in FUZZY_SCRIPT_NAMES
                or "_old." in low
                or "_tmp." in low
                or "_bak." in low
                or entry.suffix.lower() in TEMP_EXTENSIONS
                or ".backup." in low
                or low in TEMP_FILE_NAMES
            ):
                _add_issue(issues, "D1", "ERROR", rel, f"受控目录存在临时/模糊命名或可再生文件 '{entry.name}'。")


def _check_markdown_health(md_path: Path, root: Path, issues):
    rel = md_path.relative_to(root).as_posix()
    if DATED_MD_RE.search(md_path.name):
        _add_issue(issues, "D2", "ERROR", rel, f"存在带日期过程流水账文档 '{md_path.name}'。")
    try:
        text = md_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        _add_issue(issues, "D2", "ERROR", rel, f"无法读取文档: {exc}")
        return
    lines = text.splitlines()
    limit = LINE_LIMITS.get(md_path.name)
    if limit and len(lines) > limit:
        _add_issue(issues, "D2", "WARN", rel, f"文档共 {len(lines)} 行，超过 {limit} 行红线。")
    required = REQUIRED_HEADINGS.get(md_path.name)
    if required:
        missing = [h for h in required if h not in text]
        if missing:
            _add_issue(issues, "D2", "ERROR", rel, f"缺少标准标题 {missing}。")
    if md_path.name == "spec.md":
        if not has_diagram_block(text):
            _add_issue(issues, "D2", "ERROR", rel, "spec.md 缺少功能框架图代码块（```mermaid 或 ```text）。")
        if "| 版本 |" not in text:
            _add_issue(issues, "D2", "ERROR", rel, "spec.md 修订历史缺少 '| 版本 |' 表格。")
        elif count_revision_rows(text) > 12:
            _add_issue(issues, "D2", "WARN", rel, "spec.md 修订历史超过 12 条，请保持精简。")
        abs_paths = find_abs_windows_paths(text)
        if abs_paths:
            _add_issue(issues, "D2", "ERROR", rel, f"spec.md 禁止包含本机绝对路径: '{abs_paths[0]}'。")
    if md_path.name == "README.md" and md_path.parent.name.endswith("_top_prj"):
        for req in ("## 1.", "## 2.", "## 3.", "| 版本 |"):
            if req not in text:
                _add_issue(issues, "D2", "ERROR", rel, f"板级 README.md 缺少 '{req}'。")
    for broken in find_broken_md_links(md_path):
        _add_issue(issues, "D2", "ERROR", rel, f"Markdown 相对链接断链: '{broken}'。")


def _join_rel(prefix: str, child: str) -> str:
    return child if prefix in ("", ".") else f"{prefix}/{child}"


XPM_SCOPED_MAXDELAY_MACROS = ("xpm_fifo_async", "xpm_fifo_axis", "xpm_cdc_gray", "xpm_cdc_handshake")

_SV_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)')


def _strip_sv_comments(text: str) -> str:
    return _SV_COMMENT_RE.sub(" ", text)


def _strip_tcl_comments(text: str) -> str:
    joined = re.sub(r"\\\r?\n[ \t]*", " ", text)
    lines = []
    for ln in joined.splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        stripped = re.sub(r";[ \t]*#.*$", "", ln).strip()
        if stripped:
            lines.append(stripped)
    return "\n".join(lines)


DEP_CYCLE_MAX_DEPTH = 32
DFV_DIRS = ("scripts", "models", "vectors")
_ACTIVE_RTL_SUFFIXES = {".sv", ".v"}


def _active_rtl_files(rtl_dir: Path) -> list[Path]:
    """Synthesizable .sv/.v files under rtl/ (skip arch/, backups, stubs and tb files)."""
    if not rtl_dir.is_dir():
        return []
    files = []
    for src in sorted(rtl_dir.rglob("*")):
        if not src.is_file() or src.name == GITKEEP:
            continue
        if src.suffix.lower() not in _ACTIVE_RTL_SUFFIXES:
            continue
        rel_parts = [p.lower() for p in src.relative_to(rtl_dir).parts[:-1]]
        if any(
            p == "arch" or "_bak_" in p or p.startswith("_bak_") or "_archive" in p
            for p in rel_parts
        ):
            continue
        stem = src.stem.lower()
        if stem.startswith("tb_") or stem.endswith(("_tb", "_stub")):
            continue
        if is_sim_stub_name(src.name):
            continue
        files.append(src)
    return files


def _dir_has_files_ignoring_gitkeep(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    for entry in directory.rglob("*"):
        if entry.is_file() and entry.name != GITKEEP:
            return True
    return False


def _dfv_dirs_empty(mod_dir: Path) -> bool:
    verif_dir = mod_dir / "verif"
    return not any(
        _dir_has_files_ignoring_gitkeep(verif_dir / name) for name in DFV_DIRS
    )


def _verif_passes(verif_md: Path) -> bool:
    if not verif_md.is_file():
        return False
    try:
        text = verif_md.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False
    return bool(re.search(r"\*\*结论\*\*：\s*PASS\b", text))


def _check_package_consistency(mod_dir: Path, rel_mod: str, manifest: dict,
                               rtl_dir: Path, issues):
    """Verify is_package metadata against kind/rtl declarations, or suggest it."""
    marker_rel = _join_rel(rel_mod, MARKER)
    if manifest.get("is_package"):
        expected_names = []
        for candidate in (mod_dir.name, manifest.get("top")):
            if isinstance(candidate, str) and candidate.strip():
                value = candidate.strip()
                if value not in expected_names:
                    expected_names.append(value)
        if expected_names:
            pkg_re = re.compile(
                r"\bpackage\s+(?:(?:automatic|static)\s+)?(?:%s)\s*;"
                % "|".join(re.escape(name) for name in expected_names)
            )
        else:
            pkg_re = re.compile(
                r"\bpackage\s+(?:(?:automatic|static)\s+)?[A-Za-z_]\w*\s*;"
            )
        declared = False
        for src in _active_rtl_files(rtl_dir):
            try:
                text = _strip_sv_comments(src.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                continue
            if pkg_re.search(text):
                declared = True
                break
        if not declared:
            expected = " / ".join(expected_names) or mod_dir.name
            _add_issue(
                issues,
                "D5",
                "ERROR",
                marker_rel,
                f"is_package=true 但 rtl/ 下活动 .sv/.v 源码未找到 'package {expected};' 声明。",
            )
        if manifest.get("clocks"):
            _add_issue(
                issues,
                "D5",
                "WARN",
                marker_rel,
                "纯包模块 is_package=true 与非空 clocks 并存，包不应声明时钟域。",
            )
        synth_wrapper = manifest.get("synth_wrapper")
        if isinstance(synth_wrapper, str) and synth_wrapper.strip():
            candidates = [
                mod_dir / "synth" / synth_wrapper,
                mod_dir / synth_wrapper,
            ]
            if not any(candidate.is_file() for candidate in candidates):
                _add_issue(
                    issues,
                    "D5",
                    "ERROR",
                    marker_rel,
                    f"manifest.synth_wrapper 声明的文件不存在：'{synth_wrapper}'（已查 synth/ 与模块根目录）。",
                )
        return

    if not rtl_dir.is_dir():
        return
    top_rtl = [
        p for p in sorted(rtl_dir.iterdir())
        if p.is_file()
        and p.name != GITKEEP
        and p.suffix.lower() in _ACTIVE_RTL_SUFFIXES
        and not is_sim_stub_name(p.name)
    ]
    if not top_rtl or not all(p.stem.lower().endswith("_pkg") for p in top_rtl):
        return
    combined = []
    for path in top_rtl:
        try:
            combined.append(
                _strip_sv_comments(path.read_text(encoding="utf-8-sig", errors="replace"))
            )
        except OSError:
            continue
    joined = "\n".join(combined)
    if (
        re.search(
            r"\bpackage\s+(?:(?:automatic|static)\s+)?[A-Za-z_]\w*\s*;", joined
        )
        and not re.search(r"\bmodule\s+[A-Za-z_]\w*\b", joined)
    ):
        _add_issue(
            issues,
            "D5",
            "WARN",
            marker_rel,
            'rtl/ 顶层仅包含 *_pkg.sv 且只有 package 声明无 module 声明，请补设 "is_package": true。',
        )


def _dep_display_name(dep_dir: Path, root: Path) -> str:
    try:
        return dep_dir.relative_to(root).as_posix()
    except ValueError:
        return dep_dir.name or dep_dir.as_posix()


def _cycle_dedup_key(cycle_nodes: list[Path], root: Path):
    display_keys = [_dep_display_name(item, root) for item in cycle_nodes]
    if not display_keys:
        return ()
    min_pos = min(range(len(cycle_nodes)), key=lambda k: display_keys[k])
    return tuple(cycle_nodes[min_pos:] + cycle_nodes[:min_pos])


def _check_dep_cycles(start_dirs: list[Path], root: Path, issues):
    """DFS manifest.deps cycles; missing dep directories are skipped silently."""
    starts = []
    seen_starts = set()
    for start in start_dirs:
        try:
            resolved = Path(start).resolve()
        except OSError:
            continue
        if resolved in seen_starts:
            continue
        seen_starts.add(resolved)
        starts.append(resolved)
    if not starts:
        return

    reported = set()
    visiting = set()
    visited = set()

    def visit(current: Path, path: list[Path], depth: int):
        if depth > DEP_CYCLE_MAX_DEPTH:
            return
        visiting.add(current)
        path.append(current)
        manifest = load_manifest(current) or {}
        deps = manifest.get("deps") or []
        if isinstance(deps, list):
            for dep in deps:
                dep_dir = resolve_dep_dir(current, dep)
                if dep_dir is None:
                    continue
                if not (dep_dir / MARKER).is_file():
                    continue
                try:
                    dep_dir = dep_dir.resolve()
                except OSError:
                    continue
                if dep_dir in visiting:
                    try:
                        idx = path.index(dep_dir)
                    except ValueError:
                        idx = 0
                    cycle = path[idx:] + [dep_dir]
                    nodes = _cycle_dedup_key(cycle[:-1], root)
                    if nodes in reported:
                        continue
                    reported.add(nodes)
                    display = " -> ".join(
                        _dep_display_name(item, root) for item in cycle
                    )
                    start_rel = _dep_display_name(path[idx], root)
                    _add_issue(
                        issues,
                        "D5",
                        "ERROR",
                        _join_rel(start_rel, MARKER),
                        f"manifest.deps 存在循环依赖：{display}；请打破依赖环。",
                    )
                    continue
                if dep_dir in visited:
                    continue
                visit(dep_dir, path, depth + 1)
        path.pop()
        visiting.discard(current)
        visited.add(current)

    for start in starts:
        if start in visited:
            continue
        visit(start, [], 0)


def _split_tcl_tokens(line: str) -> list[str]:
    tokens = []
    buf = []
    i = 0
    n = len(line)
    square = 0
    brace = 0
    in_quote = False
    while i < n:
        ch = line[i]
        if in_quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(line[i + 1])
                i += 2
                continue
            if ch == '"':
                in_quote = False
            i += 1
            continue
        if ch == '"' and square == 0 and brace == 0:
            in_quote = True
            buf.append(ch)
        elif ch == "[":
            square += 1
            buf.append(ch)
        elif ch == "]":
            square = max(0, square - 1)
            buf.append(ch)
        elif ch == "{":
            brace += 1
            buf.append(ch)
        elif ch == "}":
            brace = max(0, brace - 1)
            buf.append(ch)
        elif ch.isspace() and square == 0 and brace == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
        i += 1
    if buf:
        tokens.append("".join(buf))
    return tokens


def _normalize_xdc_expr(expr: str) -> str:
    text = str(expr).replace("{", "").replace("}", "").replace('"', "")
    return " ".join(text.split())


def _extract_delay_target(tokens: list[str]) -> str:
    idx = 1
    n = len(tokens)
    while idx < n:
        tok = tokens[idx].strip()
        if tok in ("-clock", "-reference_pin"):
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        if tok.startswith("[") and re.search(r"\bget_[A-Za-z0-9_]+\b", tok):
            return _normalize_xdc_expr(tok)
        idx += 1
    return ""


def _extract_delay_clock(tokens: list[str]) -> str:
    for idx, tok in enumerate(tokens[1:], start=1):
        if tok == "-clock" and idx + 1 < len(tokens):
            norm = _normalize_xdc_expr(tokens[idx + 1])
            m = re.match(r"^\[\s*get_clocks\s+(.+?)\s*\]$", norm)
            if m:
                inner = m.group(1).strip()
                if not inner.startswith("-"):
                    return inner
            return norm
    return ""


def _audit_whole_clock_false_path(line: str, rel_xdc: str, issues):
    if re.search(r"-(?:rise_from|fall_from|rise_to|fall_to|through)\b", line):
        return
    if re.search(r"\bget_(?:ports|pins|cells)\b", line):
        return
    if (
        re.search(r"-from\s+\[\s*get_clocks\b", line)
        and re.search(r"-to\s+\[\s*get_clocks\b", line)
    ):
        _add_issue(
            issues,
            "D4",
            "INFO",
            rel_xdc,
            "set_false_path 对整对时钟施加裸虚路径（-from [get_clocks ...] 到 -to [get_clocks ...]）；"
            "请核实是否为同源时钟误写，或对多比特 CDC 改用 set_max_delay -datapath_only + set_bus_skew 限偏斜。",
        )


def _extract_xdc_path_key(tokens: list[str]) -> tuple[str, str, str]:
    """提取 XDC 路径约束的 (-from, -to, -through) 归一化键，用于配对校验。"""
    from_parts, to_parts, through_parts = [], [], []
    idx = 1
    n = len(tokens)
    while idx < n:
        tok = tokens[idx].strip()
        if tok in ("-from", "-rise_from", "-fall_from") and idx + 1 < n:
            from_parts.append(_normalize_xdc_expr(tokens[idx + 1]))
            idx += 2
            continue
        if tok in ("-to", "-rise_to", "-fall_to") and idx + 1 < n:
            to_parts.append(_normalize_xdc_expr(tokens[idx + 1]))
            idx += 2
            continue
        if tok in ("-through", "-rise_through", "-fall_through") and idx + 1 < n:
            through_parts.append(_normalize_xdc_expr(tokens[idx + 1]))
            idx += 2
            continue
        idx += 1
    return (
        "|".join(sorted(from_parts)),
        "|".join(sorted(to_parts)),
        "|".join(sorted(through_parts)),
    )


def _extract_mcp_multiplier(tokens: list[str]) -> int | None:
    idx = 1
    n = len(tokens)
    while idx < n:
        tok = tokens[idx].strip()
        if tok in ("-from", "-rise_from", "-fall_from", "-to", "-rise_to", "-fall_to",
                   "-through", "-rise_through", "-fall_through", "-comment"):
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        if re.fullmatch(r"\d+", tok):
            return int(tok)
        idx += 1
    return None


def _iter_tcl_commands(active: str):
    """合并反斜杠续行与花括号/方括号跨行命令，并按顶层 ';' 拆分为独立 Tcl 命令。"""
    joined = re.sub(r"\\\r?\n", " ", active)
    square = 0
    brace = 0
    in_quote = False
    escaped = False
    buf = []
    for ch in joined:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            continue
        if ch == '"' and brace == 0:
            in_quote = not in_quote
            buf.append(ch)
            continue
        if not in_quote:
            if ch == "{":
                brace += 1
            elif ch == "}":
                brace = max(0, brace - 1)
            elif brace == 0:
                if ch == "[":
                    square += 1
                elif ch == "]":
                    square = max(0, square - 1)
                elif (ch == ";" or ch == "\n") and square == 0:
                    cmd = "".join(buf).strip()
                    if cmd:
                        yield cmd
                    buf = []
                    continue
        buf.append(" " if ch in "\r\n" else ch)
    cmd = "".join(buf).strip()
    if cmd:
        yield cmd


def _audit_xdc_multicycle_paths(active: str, rel_xdc: str, scope_label: str, issues):
    """按 (-from, -to, -through) 路径键逐条校验 set_multicycle_path -setup/-hold 配对及 -start/-end 一致性。"""
    groups = {}
    for line in _iter_tcl_commands(active):
        tokens = _split_tcl_tokens(line)
        if not tokens or tokens[0] != "set_multicycle_path":
            continue
        key = _extract_xdc_path_key(tokens)
        is_hold = "-hold" in tokens[1:]
        is_setup = "-setup" in tokens[1:] or not is_hold
        ref = "start" if "-start" in tokens[1:] else ("end" if "-end" in tokens[1:] else "default")
        mult = _extract_mcp_multiplier(tokens)
        entry = groups.setdefault(key, {"setups": [], "holds": []})
        if is_hold:
            entry["holds"].append((ref, mult))
        if is_setup:
            entry["setups"].append((ref, mult))

    for key, entry in groups.items():
        need_hold = [item for item in entry["setups"] if item[1] is None or item[1] > 1]
        if not need_hold:
            continue
        path_desc = "/".join(p for p in key if p) or "未限定路径"
        if not entry["holds"]:
            _add_issue(
                issues,
                "D4",
                "ERROR",
                rel_xdc,
                f"{scope_label} XDC 对路径（{path_desc}）设置了 set_multicycle_path -setup 但缺少同路径配对 -hold（TIMING-29），"
                "会导致保持沿右移并引发布线拥塞。",
            )
            continue
        # SDC/Vivado 默认：-setup 默认 -end，-hold 默认 -start。
        # 同频标准：-setup [-end] N 配 -hold [-start] (N-1)；
        # 跨频合法：-setup -start 配 -hold -start（快到慢）或 -setup -end 配 -hold -end（慢到快）。
        # 反向组合 -setup -start 配 -hold -end 为典型参考沿反转错误。
        hold_eff_refs = {"end" if ref == "end" else "start" for ref, _ in entry["holds"]}
        hold_mults = [mult for _, mult in entry["holds"] if mult is not None]
        for setup_ref, setup_mult in need_hold:
            setup_eff = "start" if setup_ref == "start" else "end"
            if setup_eff == "start" and "start" not in hold_eff_refs:
                _add_issue(
                    issues,
                    "D4",
                    "WARN",
                    rel_xdc,
                    f"{scope_label} XDC 对路径（{path_desc}）的 set_multicycle_path -setup -start "
                    "配对了 -hold -end（参考沿反转，TIMING-29），请核对快慢时钟域方向与 report_methodology。",
                )
                break
            if setup_mult is not None and hold_mults and (setup_mult - 1) not in hold_mults:
                got = ", ".join(str(m) for m in sorted(set(hold_mults)))
                _add_issue(
                    issues,
                    "D4",
                    "WARN",
                    rel_xdc,
                    f"{scope_label} XDC 对路径（{path_desc}）的 set_multicycle_path -setup {setup_mult} "
                    f"配对 -hold {got}（标准同频应为 {setup_mult - 1}，TIMING-29），若非跨频比路径请修正或核查 report_methodology。",
                )
                break


def _extract_tcl_clock_names(expr: str) -> set[str]:
    names = set()
    for m in re.finditer(r"\[get_clocks\b([^\[\]]*)\]", expr):
        body = m.group(1)
        if "-of_objects" in body:
            continue
        tokens = _split_tcl_tokens(body)
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok.startswith("-"):
                i += 2 if tok in ("-filter", "-regexp", "-nocase") else 1
                continue
            cleaned = tok.strip("{}\"'")
            for sub in cleaned.split():
                if sub and not sub.startswith("-"):
                    names.add(sub)
            i += 1
    return names


def _classify_board_async_maxdelay(active: str) -> tuple[str, tuple[str, str] | None]:
    """区分板级 XDC 中确凿跨组覆盖的 TIMING-24（confirmed）与无法静态证明跨组的同文件共存（possible）。"""
    async_groups_list: list[list[set[str]]] = []
    max_delay_cmds: list[str] = []
    for line in _iter_tcl_commands(active):
        if re.search(r"\bset_clock_groups\b[^\n]*-async(?:hronous)?\b", line):
            tokens = _split_tcl_tokens(line)
            groups: list[set[str]] = []
            i = 1
            while i < len(tokens):
                if tokens[i] == "-group" and i + 1 < len(tokens):
                    clks = _extract_tcl_clock_names(tokens[i + 1])
                    if not clks:
                        bare = tokens[i + 1].strip("{}\"'")
                        if bare and not bare.startswith("["):
                            clks = set(bare.split())
                    if clks:
                        groups.append(clks)
                    i += 2
                    continue
                i += 1
            if len(groups) >= 2:
                async_groups_list.append(groups)
        elif re.search(r"\bset_max_delay\b[^\n]*-datapath_only\b", line):
            max_delay_cmds.append(line)

    for cmd in max_delay_cmds:
        tokens = _split_tcl_tokens(cmd)
        from_clks = set()
        to_clks = set()
        i = 1
        while i < len(tokens):
            if tokens[i] == "-from" and i + 1 < len(tokens):
                from_clks |= _extract_tcl_clock_names(tokens[i + 1])
                i += 2
            elif tokens[i] == "-to" and i + 1 < len(tokens):
                to_clks |= _extract_tcl_clock_names(tokens[i + 1])
                i += 2
            else:
                i += 1
        if not from_clks or not to_clks:
            continue
        for groups in async_groups_list:
            from_g = {idx for idx, g in enumerate(groups) if g & from_clks}
            to_g = {idx for idx, g in enumerate(groups) if g & to_clks}
            if from_g and to_g and any(fi != ti for fi in from_g for ti in to_g):
                c1 = sorted(from_clks)[0]
                c2 = sorted(to_clks)[0]
                return "confirmed", (c1, c2)
    return "possible", None


def _check_board_xdc_audit(board_dir: Path, root: Path, issues):
    xdc_dir = board_dir / "xdc"
    if not xdc_dir.is_dir():
        return
    for xdc_path in sorted(xdc_dir.glob("*.xdc")):
        if not xdc_path.is_file():
            continue
        try:
            active = _strip_tcl_comments(
                xdc_path.read_text(encoding="utf-8-sig", errors="replace")
            )
        except OSError:
            continue
        rel_xdc = xdc_path.relative_to(root).as_posix()
        active_joined = re.sub(r"\\\r?\n", " ", active)
        has_async_groups = bool(re.search(r"\bset_clock_groups\b[^\n]*-async(?:hronous)?\b", active_joined))
        has_max_delay_dp = bool(re.search(r"\bset_max_delay\b[^\n]*-datapath_only\b", active_joined))
        has_false_path = bool(re.search(r"\bset_false_path\b", active_joined))
        if has_async_groups and has_max_delay_dp:
            kind, pair = _classify_board_async_maxdelay(active)
            if kind == "confirmed" and pair is not None:
                _add_issue(
                    issues,
                    "D4",
                    "ERROR",
                    rel_xdc,
                    f"板级 XDC 的 set_max_delay -datapath_only（{pair[0]} -> {pair[1]}）跨接了 "
                    "set_clock_groups -asynchronous 隔离的时钟组，前者会被最高优先级静默覆盖（TIMING-24），"
                    "请拆分为路径级 set_false_path 或核查 report_exceptions -ignored。",
                )
            else:
                _add_issue(
                    issues,
                    "D4",
                    "INFO",
                    rel_xdc,
                    "板级 XDC 同时包含 set_clock_groups -asynchronous 与未显式指明跨组时钟的 set_max_delay -datapath_only，"
                    "请确认两者作用于不同时钟对并通过 report_exceptions -ignored 复核（TIMING-24）。",
                )
        elif has_false_path and has_max_delay_dp:
            _add_issue(
                issues,
                "D4",
                "INFO",
                rel_xdc,
                "板级 XDC 同时包含 set_false_path 与 set_max_delay -datapath_only，"
                "请通过 report_exceptions -ignored 核实不存在同路径覆写（TIMING-24）。",
            )
        _audit_xdc_multicycle_paths(active, rel_xdc, "板级", issues)
        delay_groups = {}
        for line in active.splitlines():
            tokens = _split_tcl_tokens(line)
            if not tokens:
                continue
            cmd = tokens[0]
            if cmd in ("set_input_delay", "set_output_delay"):
                if len(tokens) < 2:
                    continue
                target_expr = _extract_delay_target(tokens)
                if not target_expr:
                    continue
                clock_expr = _extract_delay_clock(tokens)
                edge = "fall" if "-clock_fall" in tokens[1:] else "rise"
                flags = delay_groups.setdefault(
                    (cmd, target_expr, clock_expr, edge),
                    {"max": False, "min": False, "default": False},
                )
                has_max = "-max" in tokens[1:]
                has_min = "-min" in tokens[1:]
                if has_max:
                    flags["max"] = True
                if has_min:
                    flags["min"] = True
                if not has_max and not has_min:
                    flags["default"] = True
            elif cmd == "set_false_path":
                _audit_whole_clock_false_path(line, rel_xdc, issues)
        for (cmd, target_expr, clock_expr, edge), flags in delay_groups.items():
            if flags["default"]:
                continue
            if flags["max"] != flags["min"]:
                configured = "-max" if flags["max"] else "-min"
                missing = "-min" if flags["max"] else "-max"
                clk_part = f"（时钟 {clock_expr}）" if clock_expr else ""
                edge_part = "下降沿（-clock_fall）" if edge == "fall" else "上升沿"
                _add_issue(
                    issues,
                    "D4",
                    "WARN",
                    rel_xdc,
                    f"{cmd} 对目标 {target_expr}{clk_part} 的{edge_part}约束只写了 {configured} 缺少 {missing}；"
                    "请同时写 -max/-min，或省略两者使用默认双沿约束。",
                )
        edge_groups = {}
        for cmd, target_expr, clock_expr, edge in delay_groups:
            edge_groups.setdefault((cmd, target_expr, clock_expr), set()).add(edge)
        for (cmd, target_expr, clock_expr), edges in edge_groups.items():
            clk_part = f"（时钟 {clock_expr}）" if clock_expr else ""
            if "fall" in edges and "rise" not in edges:
                _add_issue(
                    issues,
                    "D4",
                    "WARN",
                    rel_xdc,
                    f"{cmd} 对 DDR 目标 {target_expr}{clk_part} 仅写了 -clock_fall 下降沿约束却缺少对应上升沿约束；"
                    "DDR 端口须配齐上升/下降沿各 -max/-min 共 4 条约束。",
                )


def _lint_table_has_unchecked_or_pending(lint_raw: str) -> bool:
    for line in lint_raw.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3 or not cells[0].startswith("RTL "):
            continue
        if "未检查" in cells[1] or "待确认" in cells[1]:
            return True
        if re.search(r"待确认\s*[1-9]\d*", cells[2]):
            return True
    return False


def _check_part_doc_consistency(doc_path: Path, rel_doc: str, manifest_part: str | None, issues):
    if not doc_path.is_file():
        return
    text = doc_path.read_text(encoding="utf-8-sig", errors="replace")
    if re.search(r"\*\*结论\*\*：\s*未运行\b", text):
        return
    m_part = re.search(r"\*\*器件\*\*：\s*`([^`]+)`", text)
    if not m_part:
        return
    doc_part = m_part.group(1).strip()
    if doc_part == "未声明":
        if manifest_part:
            _add_issue(
                issues,
                "D5",
                "WARN",
                rel_doc,
                f"报告未声明目标器件，与 manifest.part '{manifest_part}' 不一致，请重跑 doc update-synth。",
            )
    elif manifest_part and doc_part != manifest_part:
        _add_issue(issues, "D5", "WARN", rel_doc, f"报告器件 '{doc_part}' 与 manifest.part '{manifest_part}' 不一致。")


def _check_module(mod_dir: Path, root: Path, issues, rtl_index: dict, dfv_sink=None):
    rel_mod = mod_dir.relative_to(root).as_posix()
    manifest = load_manifest(mod_dir)
    if not manifest:
        _add_issue(issues, "D5", "ERROR", rel_mod, "缺少或无法解析 .fpga-workbench.json。")
        return

    # D5: Manifest fields
    is_pkg = bool(manifest.get("is_package"))
    for field in ("top", "spec", "part"):
        if not manifest.get(field):
            _add_issue(issues, "D5", "ERROR", _join_rel(rel_mod, MARKER), f"缺少 '{field}' 字段。")
    if not is_pkg and not manifest.get("clocks"):
        _add_issue(issues, "D5", "ERROR", _join_rel(rel_mod, MARKER), "非包模块必须声明 'clocks'。")

    # D1: Rigid top-level directories & files (MISSING + EXTRA)
    allowed_dirs = set(MODULE_REQUIRED_DIRS) | set(MODULE_RUNTIME_DIRS)
    allowed_files = set(MODULE_REQUIRED_FILES) | set(GIT_META_FILES)
    for req_dir in MODULE_REQUIRED_DIRS:
        if not (mod_dir / req_dir).is_dir():
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, req_dir), f"MISSING：缺少必选标准目录 '{req_dir}/'。")
    for req_sub in MODULE_REQUIRED_SUBDIRS:
        if not (mod_dir / req_sub).is_dir():
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, req_sub), f"MISSING：缺少必选子目录 '{req_sub}/'。")

    for item in mod_dir.iterdir():
        if item.is_dir() and item.name not in allowed_dirs:
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, item.name), f"EXTRA：模块目录不允许的非标准子目录 '{item.name}'。")
        elif item.is_file() and item.name not in allowed_files:
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, item.name), f"EXTRA：模块根目录不允许的散落文件 '{item.name}'。")

    _check_temp_and_naming(mod_dir, root, issues)

    # D2: spec/ rigid 4-piece check
    spec_dir = mod_dir / "spec"
    if spec_dir.is_dir():
        present = {p.name for p in spec_dir.iterdir() if p.is_file()}
        for req in MODULE_REQUIRED_SPEC_FILES:
            if req not in present:
                _add_issue(issues, "D2", "ERROR", _join_rel(rel_mod, f"spec/{req}"), f"MISSING：缺少标准文档 '{req}'。")
        for extra in sorted(present - set(MODULE_REQUIRED_SPEC_FILES)):
            _add_issue(issues, "D2", "ERROR", _join_rel(rel_mod, f"spec/{extra}"), f"EXTRA：spec/ 不允许非标准文件 '{extra}'。")
        for sub in sorted(p for p in spec_dir.iterdir() if p.is_dir()):
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, f"spec/{sub.name}"), f"EXTRA：spec/ 不允许子目录 '{sub.name}'。")
        for md in sorted(spec_dir.glob("*.md")):
            _check_markdown_health(md, root, issues)
        lint_path = spec_dir / "lint.md"
        if lint_path.is_file():
            lint_raw = lint_path.read_text(encoding="utf-8-sig", errors="replace")
            if re.search(r"\*\*总结论\*\*：\s*PASS\b", lint_raw) and _lint_table_has_unchecked_or_pending(lint_raw):
                _add_issue(
                    issues,
                    "D2",
                    "ERROR",
                    _join_rel(rel_mod, "spec/lint.md"),
                    "lint.md 总结论为 PASS 但存在未检查项或待确认项，请补齐检查或改判 PARTIAL。",
                )

    # D4: rtl/ check + SSOT index (only optional rtl/arch/ subdir allowed)
    rtl_dir = mod_dir / "rtl"
    if rtl_dir.is_dir():
        for sub in sorted(p for p in rtl_dir.iterdir() if p.is_dir()):
            if sub.name not in MODULE_OPTIONAL_RTL_SUBDIRS:
                _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, f"rtl/{sub.name}"), f"EXTRA：rtl/ 不允许非标准子目录 '{sub.name}'（仅按需允许 arch/）。")
        for src in sorted(rtl_dir.rglob("*")):
            if not src.is_file() or src.name == GITKEEP:
                continue
            rel_src = src.relative_to(root).as_posix()
            if is_sim_stub_name(src.name):
                _add_issue(issues, "D4", "ERROR", rel_src, f"仿真桩 '{src.name}' 不得放在 rtl/ 中。")
            if src.suffix.lower() in {".sv", ".svh"}:
                rel_in_rtl = src.relative_to(rtl_dir).parts
                if "arch" not in [p.lower() for p in rel_in_rtl]:
                    rtl_index.setdefault(src.name, []).append(rel_src)

    _check_package_consistency(mod_dir, rel_mod, manifest, rtl_dir, issues)

    # D4: synth/ rigid check (1 module 1 XDC + required files + reports/)
    synth_dir = mod_dir / "synth"
    if synth_dir.is_dir():
        synth_wrapper = manifest.get("synth_wrapper")
        allowed_sv = {Path(synth_wrapper).name} if synth_wrapper else set()
        for req_file in module_required_synth_files(mod_dir.name, manifest):
            if not (synth_dir / req_file).is_file():
                _add_issue(issues, "D4", "ERROR", _join_rel(rel_mod, f"synth/{req_file}"), f"MISSING：缺少必选综合文件 '{req_file}'。")
        for item in sorted(synth_dir.iterdir()):
            if item.is_dir() and item.name != "reports":
                _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, f"synth/{item.name}"), f"EXTRA：synth/ 不允许子目录 '{item.name}'。")
            elif item.is_file():
                if item.name == GITKEEP:
                    continue
                if item.suffix.lower() == ".xdc" and item.stem != mod_dir.name:
                    _add_issue(issues, "D4", "ERROR", item.relative_to(root).as_posix(), f"EXTRA：孤儿或非主模块 XDC '{item.name}'。")
                if item.suffix.lower() in {".sv", ".v"} and item.name not in allowed_sv:
                    _add_issue(issues, "D4", "ERROR", item.relative_to(root).as_posix(), f"EXTRA：synth/ 不允许未登记 RTL '{item.name}'。")
                if item.suffix.lower() == ".rpt":
                    _add_issue(issues, "D1", "ERROR", item.relative_to(root).as_posix(), "EXTRA：原始报告必须归档至 synth/reports/，禁止散落在 synth/ 根目录。")
        if (synth_dir / "synth.md").is_file():
            _check_markdown_health(synth_dir / "synth.md", root, issues)
            _check_part_doc_consistency(synth_dir / "synth.md", _join_rel(rel_mod, "synth/synth.md"), manifest.get("part"), issues)
        tcl_path = synth_dir / "run_synth.tcl"
        if tcl_path.is_file():
            tcl_active = _strip_tcl_comments(tcl_path.read_text(encoding="utf-8-sig", errors="replace"))
            if "-mode out_of_context" not in tcl_active:
                _add_issue(issues, "D4", "ERROR", _join_rel(rel_mod, "synth/run_synth.tcl"), "run_synth.tcl 缺少 synth_design -mode out_of_context。")
        if not manifest.get("is_package"):
            xdc_path = synth_dir / f"{mod_dir.name}.xdc"
            if xdc_path.is_file():
                xdc_active = _strip_tcl_comments(xdc_path.read_text(encoding="utf-8-sig", errors="replace"))
                rel_xdc = xdc_path.relative_to(root).as_posix()
                if re.search(r"\b(?:PACKAGE_PIN|IOSTANDARD|LOC)\b", xdc_active):
                    _add_issue(issues, "D4", "ERROR", rel_xdc, "模块 XDC 只允许时钟约束，禁止 PACKAGE_PIN / IOSTANDARD / LOC。")
                if "create_clock" not in xdc_active:
                    _add_issue(issues, "D4", "ERROR", rel_xdc, "模块 XDC 缺少 create_clock 约束。")
                has_async_groups = bool(re.search(r"\bset_clock_groups\b[^\n]*-async(?:hronous)?\b", xdc_active))
                has_max_delay_dp = bool(re.search(r"\bset_max_delay\b[^\n]*-datapath_only\b", xdc_active))
                if has_async_groups and has_max_delay_dp:
                    _add_issue(
                        issues,
                        "D4",
                        "ERROR",
                        rel_xdc,
                        "模块 XDC 同时包含 set_clock_groups -asynchronous 与 set_max_delay -datapath_only，"
                        "前者优先级最高会静默覆盖多比特 CDC 偏斜上限（TIMING-24），请拆分为路径级 set_false_path 或隔离时钟对作用域。",
                    )
                if has_async_groups and rtl_dir.is_dir():
                    xpm_hits = set()
                    for src in sorted(rtl_dir.rglob("*")):
                        if not src.is_file() or src.suffix.lower() not in {".sv", ".v", ".svh"}:
                            continue
                        rel_parts = [p.lower() for p in src.relative_to(rtl_dir).parts]
                        dir_parts = rel_parts[:-1]
                        if any(
                            p == "arch" or "_bak_" in p or p.startswith("_bak_") or "_archive" in p
                            for p in dir_parts
                        ):
                            continue
                        stem = src.stem.lower()
                        if stem.startswith("tb_") or stem.endswith(("_tb", "_stub", "_probe", "_tb_cov")):
                            continue
                        try:
                            src_text = _strip_sv_comments(src.read_text(encoding="utf-8-sig", errors="replace"))
                        except OSError:
                            continue
                        for macro in XPM_SCOPED_MAXDELAY_MACROS:
                            if re.search(rf"\b{macro}\b", src_text):
                                xpm_hits.add(macro)
                    if xpm_hits:
                        clocks = manifest.get("clocks") or {}
                        manifest_clk_cnt = len(clocks) if isinstance(clocks, dict) else 0
                        xdc_clk_cnt = len(re.findall(r"\bcreate_clock\b", xdc_active))
                        clk_cnt = max(manifest_clk_cnt, xdc_clk_cnt)
                        xpm_list = ", ".join(sorted(xpm_hits))
                        _add_issue(
                            issues,
                            "D4",
                            "ERROR" if clk_cnt <= 2 else "WARN",
                            rel_xdc,
                            f"模块 RTL 例化 XPM 宏（{xpm_list}）且 XDC 使用 set_clock_groups -asynchronous；"
                            "XPM 内部 Scoped XDC 的 set_max_delay -datapath_only 会被最高优先级静默覆盖（TIMING-24），"
                            "请改用路径级 set_false_path 隔离其余单比特异步路径。",
                        )
                _audit_xdc_multicycle_paths(xdc_active, rel_xdc, "模块", issues)
                clocks = manifest.get("clocks") or {}
                if isinstance(clocks, dict) and clocks:
                    for line in xdc_active.splitlines():
                        if "create_clock" not in line:
                            continue
                        m_per = re.search(r"-period\s+([\d.]+)", line)
                        m_port = re.search(r"\[get_ports\s+[\{\"]?([A-Za-z_]\w*)[\}\"]?\s*\]", line)
                        if m_per and m_port and m_port.group(1) in clocks:
                            port = m_port.group(1)
                            try:
                                if abs(float(m_per.group(1)) - float(clocks[port])) > 1e-6:
                                    _add_issue(
                                        issues,
                                        "D4",
                                        "ERROR",
                                        rel_xdc,
                                        f"XDC 周期 {m_per.group(1)} 与 manifest clocks['{port}']={clocks[port]} 不一致。",
                                    )
                            except (TypeError, ValueError):
                                pass

    # D4: verif/ rigid check
    verif_dir = mod_dir / "verif"
    if verif_dir.is_dir():
        for req_file in module_required_verif_files(mod_dir.name):
            if not (verif_dir / req_file).is_file():
                _add_issue(issues, "D4", "ERROR", _join_rel(rel_mod, f"verif/{req_file}"), f"MISSING：缺少必选仿真文件 '{req_file}'。")
        allowed_root_files = module_allowed_verif_files(mod_dir.name)
        allowed_subdirs = {"cases", "models", "scripts", "vectors"}
        for item in sorted(verif_dir.iterdir()):
            if item.is_dir() and item.name not in allowed_subdirs:
                _add_issue(issues, "D1", "ERROR", _join_rel(rel_mod, f"verif/{item.name}"), f"EXTRA：verif/ 不允许非标准子目录 '{item.name}'。")
            elif item.is_file() and item.name not in allowed_root_files and item.name != GITKEEP:
                _add_issue(
                    issues,
                    "D4",
                    "WARN",
                    item.relative_to(root).as_posix(),
                    f"EXTRA：verif/ 根部存在非入口文件 '{item.name}'，请归入 cases/、models/、scripts/ 或 vectors/。",
                )
        if (verif_dir / "verif.md").is_file():
            _check_markdown_health(verif_dir / "verif.md", root, issues)
        # Anti-false-pass static checks on verif/ HDL & run.do
        run_do = verif_dir / "run.do"
        if run_do.is_file():
            do_txt = run_do.read_text(encoding="utf-8-sig", errors="replace")
            has_err_trap = bool(re.search(r"\bonerror\b", do_txt)) or (
                bool(re.search(r"\bcatch\b", do_txt)) and bool(re.search(r"\bquit\b[^\n]*-code\s+[1-9]", do_txt))
            )
            if not has_err_trap:
                _add_issue(
                    issues,
                    "D4",
                    "WARN",
                    run_do.relative_to(root).as_posix(),
                    "run.do 缺少 onerror 或 catch+非零 quit 退出码传播，仿真出错时可能返回 0 造成假通过。",
                )
        for vfile in sorted(verif_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
            if not vfile.is_file() or vfile.suffix.lower() not in {".sv", ".svh", ".v", ".vh"}:
                continue
            rel_v = vfile.relative_to(root).as_posix()
            raw_v = vfile.read_bytes()
            if raw_v.startswith(b"\xef\xbb\xbf"):
                _add_issue(issues, "D4", "ERROR", rel_v, "验证源码包含 UTF-8 BOM（QuestaSim vlog 首行会报错），请改为无 BOM UTF-8。")
            txt_v = raw_v[3:].decode("utf-8", errors="replace") if raw_v.startswith(b"\xef\xbb\xbf") else raw_v.decode("utf-8", errors="replace")
            seen_default_bin = False
            seen_posedge_eq = False
            for idx_ln, ln in enumerate(txt_v.splitlines(), 1):
                code_ln = re.sub(r"//.*", "", ln)
                if not seen_default_bin and re.search(r"\bbins\s+\w+\s*=\s*default\b", code_ln):
                    _add_issue(
                        issues,
                        "D4",
                        "ERROR",
                        rel_v,
                        f"L{idx_ln}: 禁止 `bins ... = default`（QuestaSim 中 default 不建覆盖仓，易导致覆盖率空洞失真），请显式列举合法值。",
                    )
                    seen_default_bin = True
                if not seen_posedge_eq and re.search(r"@\s*\(\s*posedge\s+[^)]+\)\s*[A-Za-z_]\w*(?:\[[^\]]+\])?\s*=(?!=)", code_ln):
                    _add_issue(
                        issues,
                        "D4",
                        "ERROR",
                        rel_v,
                        f"L{idx_ln}: 禁止在 DUT 采样同一 posedge 用阻塞赋值 `=` 驱动输入信号（delta-cycle 竞争），请改用 `<=`、negedge 或 clocking 块。",
                    )
                    seen_posedge_eq = True
                if seen_default_bin and seen_posedge_eq:
                    break

    # D4: DFV independent golden model/vector dirs (jointly checked)
    if not is_pkg:
        verif_dir = mod_dir / "verif"
        verif_md = verif_dir / "verif.md"
        if _dfv_dirs_empty(mod_dir) and _verif_passes(verif_md):
            if dfv_sink is not None:
                dfv_sink.append(mod_dir.name)
            else:
                _add_issue(
                    issues,
                    "D4",
                    "INFO",
                    _join_rel(rel_mod, "verif/verif.md"),
                    "verif/scripts、verif/models、verif/vectors 三目录全空且验证结论为 PASS；"
                    "建议沉淀独立参考模型（verif/models/）或静态金标向量（verif/vectors/），避免仅靠同构自证。",
                )

    # D6: Evidence freshness via RTL SHA256
    lint_md = spec_dir / "lint.md"
    if lint_md.is_file() and rtl_dir.is_dir():
        expected_hash = compute_rtl_sha256(rtl_dir, short=True)
        lint_text = lint_md.read_text(encoding="utf-8-sig", errors="replace")
        m_hash = re.search(r"rtl_sha256:\s*([0-9a-fA-F]{12,64})", lint_text)
        if not m_hash:
            _add_issue(issues, "D6", "WARN", _join_rel(rel_mod, "spec/lint.md"), "未记录 rtl_sha256，请运行 fsk_wb.py doc sync-lint <mod> --check。")
        elif m_hash.group(1)[:12].lower() != expected_hash.lower():
            _add_issue(
                issues,
                "D6",
                "WARN",
                _join_rel(rel_mod, "spec/lint.md"),
                f"RTL 已变更（当前 {expected_hash} != 记录 {m_hash.group(1)[:12]}），证据可能过期。",
            )


def _check_board_prj(board_dir: Path, root: Path, issues, rtl_index: dict):
    rel_b = board_dir.relative_to(root).as_posix()
    manifest = load_manifest(board_dir)
    if not manifest:
        _add_issue(issues, "D5", "ERROR", rel_b, "缺少 .fpga-workbench.json。")
        return
    for field in ("top", "part", "spec"):
        if not manifest.get(field):
            _add_issue(issues, "D5", "ERROR", _join_rel(rel_b, MARKER), f"板级工程缺少 '{field}' 字段。")
    if manifest.get("is_package"):
        _add_issue(
            issues,
            "D5",
            "ERROR",
            _join_rel(rel_b, MARKER),
            "仅 kind=module 的纯包模块允许设置 is_package: true。",
        )

    for req_file in BOARD_REQUIRED_FILES:
        if not (board_dir / req_file).is_file():
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_b, req_file), f"MISSING：缺少板级必选文件 '{req_file}'。")
    for req_dir in BOARD_REQUIRED_DIRS:
        if not (board_dir / req_dir).is_dir():
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_b, req_dir), f"MISSING：缺少板级必选目录 '{req_dir}/'。")
    for req_sub in BOARD_REQUIRED_SUBDIRS:
        if not (board_dir / req_sub).is_dir():
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_b, req_sub), f"MISSING：缺少板级必选子目录 '{req_sub}/'。")

    allowed_dirs = set(BOARD_REQUIRED_DIRS) | set(BOARD_RUNTIME_DIRS)
    allowed_files = set(BOARD_REQUIRED_FILES) | set(GIT_META_FILES)
    for item in board_dir.iterdir():
        if item.is_dir() and item.name not in allowed_dirs:
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_b, item.name), f"EXTRA：板级工程不允许的目录 '{item.name}'。")
        elif item.is_file() and item.name not in allowed_files:
            _add_issue(issues, "D1", "ERROR", _join_rel(rel_b, item.name), f"EXTRA：板级根目录不允许的文件 '{item.name}'。")

    _check_temp_and_naming(board_dir, root, issues)
    ref_dir = board_dir / "ref"
    if ref_dir.is_dir():
        for md in sorted(ref_dir.glob("*.md")):
            _check_markdown_health(md, root, issues)

    for req_prj in BOARD_REQUIRED_PRJ_FILES:
        if not (board_dir / "prj" / req_prj).is_file():
            _add_issue(issues, "D4", "ERROR", _join_rel(rel_b, f"prj/{req_prj}"), f"MISSING：缺少板级脚本 '{req_prj}'。")
    for req_verif in BOARD_REQUIRED_VERIF_FILES:
        if not (board_dir / "verif" / req_verif).is_file():
            _add_issue(issues, "D4", "ERROR", _join_rel(rel_b, f"verif/{req_verif}"), f"MISSING：缺少板级仿真文件 '{req_verif}'。")

    _check_board_xdc_audit(board_dir, root, issues)

    if (board_dir / "README.md").is_file():
        _check_markdown_health(board_dir / "README.md", root, issues)
    doc_dir = board_dir / "doc"
    if doc_dir.is_dir():
        present = {p.name for p in doc_dir.iterdir() if p.is_file()}
        for req_doc in BOARD_REQUIRED_DOC_FILES:
            if req_doc not in present:
                _add_issue(issues, "D2", "ERROR", _join_rel(rel_b, f"doc/{req_doc}"), f"MISSING：缺少板级标准文档 '{req_doc}'。")
        for extra in sorted(present - set(BOARD_REQUIRED_DOC_FILES)):
            _add_issue(issues, "D2", "ERROR", _join_rel(rel_b, f"doc/{extra}"), f"EXTRA：板级 doc/ 不允许非标准文件 '{extra}'。")
        for md in sorted(doc_dir.glob("*.md")):
            _check_markdown_health(md, root, issues)

    rtl_dir = board_dir / "rtl"
    board_rtl_files = []
    if rtl_dir.is_dir():
        for src in sorted(rtl_dir.rglob("*")):
            if src.is_file() and src.suffix.lower() in RTL_EXTENSIONS:
                board_rtl_files.append(src)
                if src.suffix.lower() in {".sv", ".svh"}:
                    rtl_index.setdefault(src.name, []).append(src.relative_to(root).as_posix())

    _check_part_doc_consistency(board_dir / "doc/impl.md", _join_rel(rel_b, "doc/impl.md"), manifest.get("part"), issues)
    if board_rtl_files:
        expected_hash = compute_rtl_sha256(rtl_dir, short=True)
        for doc_rel in ("verif/verif.md", "doc/impl.md"):
            doc_path = board_dir / doc_rel
            if not doc_path.is_file():
                continue
            doc_text = doc_path.read_text(encoding="utf-8-sig", errors="replace")
            if re.search(r"\*\*结论\*\*：\s*未运行\b", doc_text):
                continue
            m_hash = re.search(r"rtl_sha256:\s*([0-9a-fA-F]{12,64})", doc_text)
            if not m_hash:
                _add_issue(issues, "D6", "WARN", _join_rel(rel_b, doc_rel), "板级证据未记录 rtl_sha256。")
            elif m_hash.group(1)[:12].lower() != expected_hash.lower():
                _add_issue(
                    issues,
                    "D6",
                    "WARN",
                    _join_rel(rel_b, doc_rel),
                    f"板级 RTL 已变更（当前 {expected_hash} != 记录 {m_hash.group(1)[:12]}），证据可能过期。",
                )


def _semantic_module_dirs(root: Path, manifest: dict) -> list[Path]:
    kind = manifest.get("kind") if manifest else None
    if kind == "module":
        return [root]
    if kind == "board_prj":
        return [root] if (root / "rtl").is_dir() else []
    modules = []
    if not root.is_dir():
        return modules
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        child_manifest = load_manifest(child) or {}
        if child_manifest.get("kind") == "module":
            modules.append(child)
    return modules


def _run_semantic_checks(root: Path, manifest: dict, issues):
    for mod_dir in _semantic_module_dirs(root, manifest):
        try:
            rel_mod = mod_dir.relative_to(root).as_posix()
        except ValueError:
            rel_mod = mod_dir.as_posix()
        try:
            proc = subprocess.run(
                python_command(SEMANTIC_LINT, ("--json", "--root", root, mod_dir)),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        except OSError as exc:
            _add_issue(issues, "D8", "WARN", rel_mod, f"semantic lint 无法启动：{exc}")
            continue
        report = None
        if proc.stdout.strip():
            try:
                report = json.loads(proc.stdout)
            except ValueError:
                report = None
        status = report.get("status") if isinstance(report, dict) else None
        if proc.returncode == 3 or status == "unavailable":
            reason = ""
            if isinstance(report, dict):
                reason = str((report.get("availability") or {}).get("reason") or "")
            reason = reason or "pyslang 未安装或版本低于 12.3"
            _add_issue(
                issues,
                "D8",
                "WARN",
                rel_mod,
                f"semantic lint 不可用：{reason}（未假装 PASS，请修复环境后重跑）。",
            )
            continue
        if proc.returncode == 2 or status == "unresolved":
            details = []
            if isinstance(report, dict):
                details.extend(str(item) for item in (report.get("unresolved") or []) if item)
                missing = [str(item) for item in (report.get("missing_modules") or []) if item]
                joined = " ".join(details)
                for name in missing:
                    if name not in joined:
                        details.append(f"缺少模块: {name}")
            detail = "；".join(details[:4]) or "存在未解析模块或依赖缺失"
            _add_issue(issues, "D8", "WARN", rel_mod, f"semantic lint 未解析（unresolved）：{detail}")
        if not isinstance(report, dict):
            if proc.returncode != 2 and status != "unresolved":
                _add_issue(issues, "D8", "WARN", rel_mod, f"semantic lint 输出无法解析（exit={proc.returncode}），已跳过。")
            continue
        for record in report.get("files", []) or []:
            rec_path = record.get("path") or rel_mod
            for rule in record.get("rules", []) or []:
                rule_id = rule.get("rule_id", "?")
                for finding in rule.get("findings", []) or []:
                    line = (finding.get("start") or {}).get("line", 1)
                    reason = finding.get("reason", "")
                    if finding.get("warning_level") == "serious" and finding.get("status") != "waived":
                        _add_issue(
                            issues,
                            "D8",
                            "ERROR",
                            rec_path,
                            f"[semantic:{rule_id}] L{line}: {reason}",
                        )
                    elif finding.get("status") == "review":
                        _add_issue(
                            issues,
                            "D8",
                            "INFO",
                            rec_path,
                            f"[semantic:{rule_id}] L{line}: {reason}",
                        )


def _render_text_issues(issues: list[dict], verbose: bool = False):
    """输出文本模式巡检明细：ERROR/WARN 全量逐行输出，INFO 默认按规则标签聚合。"""
    actionable = [i for i in issues if i["severity"] != "INFO"]
    info_items = [i for i in issues if i["severity"] == "INFO"]
    for i in actionable:
        print(f"[{i['code']}][{i['severity']}] {i['path']} - {i['message']}")
    if not info_items:
        return
    if verbose:
        for i in info_items:
            print(f"[{i['code']}][{i['severity']}] {i['path']} - {i['message']}")
        return
    grouped = {}
    ungrouped = []
    for i in info_items:
        m_tag = re.match(r"^\[([^\]]+)\]", i["message"])
        if m_tag:
            key = (i["code"], m_tag.group(1))
            entry = grouped.setdefault(key, {"count": 0, "files": set()})
            entry["count"] += 1
            entry["files"].add(i["path"])
        else:
            ungrouped.append(i)
    for i in ungrouped:
        print(f"[{i['code']}][{i['severity']}] {i['path']} - {i['message']}")
    if grouped:
        total_grouped = sum(v["count"] for v in grouped.values())
        for (code, tag), meta in sorted(grouped.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
            print(f"[{code}][INFO] [{tag}] x{meta['count']}（涉及 {len(meta['files'])} 个文件）")
        print(f"提示：以上 {total_grouped} 条 INFO 告警已按规则聚合，传 --verbose 展开逐行明细。")


def run_doctor(root: Path, strict: bool = False, as_json: bool = False, skip_core: bool = False,
               semantic: bool = False, verbose: bool = False) -> int:
    root = root.resolve(strict=True)
    issues = []
    rtl_index = {}
    checked_containers = []
    dfv_empty_modules = []
    manifest = load_manifest(root)

    if manifest and manifest.get("kind") == "module":
        checked_containers.append(root)
        _check_module(root, root, issues, rtl_index)
    elif manifest and manifest.get("kind") == "board_prj":
        checked_containers.append(root)
        _check_board_prj(root, root, issues, rtl_index)
    else:
        if not manifest or manifest.get("kind") != "subsystem":
            _add_issue(issues, "D5", "ERROR", ".", "子系统根目录缺少有效的 .fpga-workbench.json (kind=subsystem)。")
        elif manifest.get("is_package"):
            _add_issue(
                issues,
                "D5",
                "ERROR",
                MARKER,
                "仅 kind=module 的纯包模块允许设置 is_package: true。",
            )
        for req_file in SUBSYSTEM_REQUIRED_FILES:
            if not (root / req_file).is_file():
                _add_issue(issues, "D1", "ERROR", req_file, f"MISSING：缺少子系统必选文件 '{req_file}'。")
        for req_dir in SUBSYSTEM_REQUIRED_DIRS:
            if not (root / req_dir).is_dir():
                _add_issue(issues, "D1", "ERROR", req_dir, f"MISSING：缺少子系统必选目录 '{req_dir}/'。")
        aux_dirs = set(SUBSYSTEM_REQUIRED_DIRS) | set(SUBSYSTEM_RUNTIME_DIRS)
        allowed_root_files = set(SUBSYSTEM_REQUIRED_FILES) | set(GIT_META_FILES)
        for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if item.is_symlink():
                continue
            if item.is_file():
                if item.name not in allowed_root_files:
                    _add_issue(issues, "D1", "ERROR", item.name, f"EXTRA：子系统根目录不允许的散落文件 '{item.name}'。")
                elif item.name.endswith(".md"):
                    _check_markdown_health(item, root, issues)
            elif item.is_dir():
                if item.name in aux_dirs or item.name in {".git", ".agents", ".dsh", ".codex"}:
                    if item.name == "scripts":
                        _check_temp_and_naming(item, root, issues)
                    if item.name == "ref":
                        for md in sorted(item.glob("*.md")):
                            _check_markdown_health(md, root, issues)
                    continue
                sub_m = load_manifest(item)
                if sub_m and sub_m.get("kind") == "module":
                    checked_containers.append(item)
                    _check_module(item, root, issues, rtl_index, dfv_sink=dfv_empty_modules)
                elif sub_m and sub_m.get("kind") == "board_prj":
                    checked_containers.append(item)
                    _check_board_prj(item, root, issues, rtl_index)
                else:
                    _add_issue(issues, "D1", "ERROR", item.name, f"EXTRA：未受控或未登记的子目录 '{item.name}'。")

    if dfv_empty_modules:
        _add_issue(
            issues,
            "D4",
            "INFO",
            ".",
            "子系统内以下模块 verif/scripts、verif/models、verif/vectors 三目录全空："
            + "、".join(dfv_empty_modules)
            + "；请为关键模块沉淀独立参考模型或静态金标向量，避免仅靠同构自证。",
        )

    _check_dep_cycles(checked_containers, root, issues)

    # D3: SSOT duplicate RTL check
    for filename, paths in sorted(rtl_index.items()):
        if len(paths) > 1:
            _add_issue(issues, "D3", "ERROR", paths[0], f"违反 SSOT：发现重复 RTL '{filename}' 存在于 {paths}。")

    parent = root.parent
    if parent.is_dir() and parent != root:
        sibling_rtl = set()
        for sib in parent.iterdir():
            if not sib.is_dir() or sib == root:
                continue
            sib_m = load_manifest(sib)
            if sib_m and sib_m.get("kind") == "subsystem":
                for mod in sib.iterdir():
                    if mod.is_dir() and (mod / "rtl").is_dir():
                        for s in (mod / "rtl").rglob("*"):
                            if s.is_file() and s.suffix.lower() in {".sv", ".svh"}:
                                sibling_rtl.add(s.name)
        for filename, paths in sorted(rtl_index.items()):
            if filename in sibling_rtl:
                for p in paths:
                    if "_top_prj/" in p or p.startswith("rtl/"):
                        _add_issue(issues, "D3", "ERROR", p, f"板级工程存在兄弟子系统 RTL 镜像拷贝 '{filename}'。")

    # D7: RTL core (hw-critical + core style) & habits check
    if not skip_core:
        hw_critical = frozenset({
            "R09", "R16", "R18", "O02", "V27", "V28", "V29a", "V29b",
            "V30a", "V30b", "V30c", "V30d", "V31", "V32a", "V32b",
            "V33", "V34", "V35a", "V35b", "V35c",
        })
        for profile in ("core", "habits"):
            proc = subprocess.run(
                python_command(CHECK, ("--profile", profile, "--root", root, "--json", root)),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            if proc.stdout.strip():
                rep = json.loads(proc.stdout)
                for rec in rep.get("files", []):
                    if rec.get("status") != "checked":
                        continue
                    for rule in rec.get("rules", []):
                        rid = rule.get("rule_id")
                        tag = "hw" if (profile == "core" and rid in hw_critical) else profile
                        for f in rule.get("findings", []):
                            if f.get("warning_level") == "serious":
                                _add_issue(
                                    issues,
                                    "D7",
                                    "ERROR",
                                    rec.get("path", "-"),
                                    f"[{tag}:{rid}] L{f.get('start', {}).get('line', 1)}: {f.get('reason', '')}",
                                )
                            elif f.get("status") in {"review", "unresolved"}:
                                _add_issue(
                                    issues,
                                    "D7",
                                    "WARN" if profile == "core" else "INFO",
                                    rec.get("path", "-"),
                                    f"[{tag}:{rid}] L{f.get('start', {}).get('line', 1)}: {f.get('reason', '')}",
                                )

    if semantic:
        _run_semantic_checks(root, manifest, issues)

    errors = sum(1 for i in issues if i["severity"] == "ERROR")
    warnings = sum(1 for i in issues if i["severity"] == "WARN")
    infos = sum(1 for i in issues if i["severity"] == "INFO")
    passed = errors == 0 and (not strict or warnings == 0)

    if as_json:
        print(json.dumps({
            "root": str(root),
            "passed": passed,
            "errors": errors,
            "warnings": warnings,
            "infos": infos,
            "issues": issues,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"Doctor 巡检：{root}")
        print(f"结果：{'PASS' if passed else 'FAIL'}（ERROR={errors}, WARN={warnings}, INFO={infos}）")
        _render_text_issues(issues, verbose=verbose)

    return 0 if passed else 1


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="执行 D1–D7（+ 可选 D8 语义检查）规范与刚性骨架门禁巡检")
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd(), help="子系统、模块或板级工程根目录")
    parser.add_argument("--strict", action="store_true", help="WARN 也视为失败退出")
    parser.add_argument("--json", action="store_true", help="输出 UTF-8 JSON")
    parser.add_argument("--skip-core", action="store_true", help="跳过 D7 RTL core 静态检查")
    parser.add_argument("--semantic", action="store_true", help="可选启用 pyslang 语义检查（D8，需 pyslang 12.3+）")
    parser.add_argument("--verbose", action="store_true", help="文本模式下展开全部逐行 INFO 明细（默认按规则聚合）")
    args = parser.parse_args(argv)
    return run_doctor(
        args.root,
        strict=args.strict,
        as_json=args.json,
        skip_core=args.skip_core,
        semantic=args.semantic,
        verbose=args.verbose,
    )


if __name__ == "__main__":
    raise SystemExit(main())
