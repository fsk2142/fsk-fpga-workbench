"""pyslang 12.3+ driver: availability guard, option probe and built-in diagnostics."""

from __future__ import annotations

import copy
from pathlib import Path
import re
import sys


STUBS_DIR = Path(__file__).resolve().parent / "stubs/amd"
_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)')

# Verified pyslang 12.3.0 warning option names (without the -W prefix).
CORE_PROBE_OPTIONS = [
    "width-trunc",
    "width-expand",
    "sign-conversion",
    "arith-op-mismatch",
    "sign-compare",
    "port-width-trunc",
    "port-width-expand",
    "port-coercion",
    "unconnected-input-port",
    "empty-input-connection",
    "empty-inout-connection",
    "unconnected-inout-port",
    "empty-output-connection",
    "case-redundant-default",
    "seq-no-match",
    "logical-op-parentheses",
]

SUPPRESS_OPTIONS = ["no-empty-output-connection", "no-case-redundant-default"]

# Optional runtime warning options: only enabled when the installed slang
# resolves the option name, so a future slang renaming cannot break startup.
OPTIONAL_RUNTIME_OPTIONS = [
    "range-width-oob",
    "inferred-latch",
    "shift-count-overflow",
    "signed-logical-shift",
]

PARAM_SWEEP_RE = re.compile(
    r"^(?:DEPTH|N|NUM_[A-Z0-9_]+|LANES|CHANNELS|BANKS|WAYS|ENTRIES)$"
)

# Warning options that map to built-in semantic rules M01-M06 (plus M14 range checks).
ENABLED_WARNING_OPTIONS = [
    "width-trunc",
    "sign-conversion",
    "arith-op-mismatch",
    "sign-compare",
    "port-width-trunc",
    "port-width-expand",
    "port-coercion",
    "unconnected-input-port",
    "empty-input-connection",
    "empty-inout-connection",
    "unconnected-inout-port",
    "seq-no-match",
    "logical-op-parentheses",
]

OPTION_RULE_MAP = {
    "width-trunc": "M01",
    "sign-conversion": "M02",
    "arith-op-mismatch": "M02",
    "sign-compare": "M02",
    "port-width-trunc": "M03",
    "port-width-expand": "M03",
    "port-coercion": "M03",
    "unconnected-input-port": "M04",
    "empty-input-connection": "M04",
    "empty-inout-connection": "M04",
    "unconnected-inout-port": "M04",
    "seq-no-match": "M06a",
    "logical-op-parentheses": "M06b",
    "range-width-oob": "M14",
    "shift-count-overflow": "M23a",
    "signed-logical-shift": "M23b",
}


def check_pyslang_availability() -> dict:
    """Return a structured availability result; never raises."""
    if sys.version_info < (3, 11):
        return {
            "available": False,
            "pyslang": None,
            "reason": f"需要 Python 3.11 或更新版本（当前 {sys.version.split()[0]}）。",
        }
    try:
        import pyslang
    except Exception as exc:  # pragma: no cover - depends on environment
        return {
            "available": False,
            "pyslang": None,
            "reason": f"未安装 pyslang: {exc}",
        }
    version = str(getattr(pyslang, "__version__", "") or "")
    match = re.match(r"(\d+)\.(\d+)", version)
    if not match or (int(match.group(1)), int(match.group(2))) < (12, 3):
        return {
            "available": False,
            "pyslang": None,
            "reason": f"pyslang 版本 {version or '未知'} 低于 12.3。",
        }
    return {"available": True, "pyslang": version, "reason": None}


def probe_warning_options() -> dict:
    """M06 startup probe: verify all whitelisted warning options resolve and set cleanly."""
    import pyslang

    sm = pyslang.SourceManager()
    de = pyslang.DiagnosticEngine(sm)
    missing = []
    for option in CORE_PROBE_OPTIONS:
        try:
            codes = list(de.findFromOptionName(option))
        except Exception:
            codes = []
        if not codes:
            missing.append(option)
    if missing:
        return {
            "ok": False,
            "reason": f"M06 选项探针失败：pyslang 无法识别选项 {', '.join(missing)}。",
        }
    try:
        errors = de.setWarningOptions(list(CORE_PROBE_OPTIONS) + list(SUPPRESS_OPTIONS))
    except Exception as exc:
        return {
            "ok": False,
            "reason": f"M06 选项探针失败：setWarningOptions 异常 {exc}。",
        }
    if len(errors) != 0:
        messages = []
        for err in errors:
            try:
                messages.append(de.formatMessage(err))
            except Exception:
                messages.append(str(err))
        return {
            "ok": False,
            "reason": "M06 选项探针失败：" + "; ".join(messages),
        }
    return {"ok": True, "reason": None}


def _runtime_warning_options(de) -> list[str]:
    options = list(ENABLED_WARNING_OPTIONS) + list(SUPPRESS_OPTIONS)
    for option in OPTIONAL_RUNTIME_OPTIONS:
        if option in options:
            continue
        try:
            if list(de.findFromOptionName(option)):
                options.append(option)
        except Exception:
            pass
    return options


def _strip_comments(text: str) -> str:
    return _COMMENT_RE.sub(lambda m: m.group(0) if m.group(0).startswith('"') else " ", text)


def _stub_module_map() -> dict[str, Path]:
    mapping = {}
    if not STUBS_DIR.is_dir():
        return mapping
    for path in sorted(STUBS_DIR.glob("*.sv")):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for name in re.findall(r"\bmodule\s+([A-Za-z_]\w*)", text):
            mapping[name] = path
    return mapping


_INCLUDE_RE = re.compile(r'`include\s+"([^"]+)"')
_STUB_SCAN_SUFFIXES = {".svh", ".vh", ".sv"}


def _select_stubs(sources: list[Path], incdirs=None) -> list[Path]:
    mapping = _stub_module_map()
    if not mapping:
        return []
    chunks = []
    seen = set()
    pending_includes = []
    incdir_paths = []
    for directory in incdirs or []:
        try:
            resolved = Path(directory).resolve()
        except OSError:
            continue
        if resolved.is_dir():
            incdir_paths.append(resolved)

    def add_file(path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen or not resolved.is_file():
            return
        seen.add(resolved)
        try:
            text = _strip_comments(resolved.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            return
        chunks.append(text)
        for include_name in _INCLUDE_RE.findall(text):
            pending_includes.append((include_name, resolved.parent))

    for path in sources:
        add_file(Path(path))
    for base in incdir_paths:
        for candidate in sorted(base.rglob("*")):
            if not candidate.is_file() or candidate.suffix.lower() not in _STUB_SCAN_SUFFIXES:
                continue
            add_file(candidate)
    while pending_includes:
        include_name, base = pending_includes.pop()
        for candidate in [base / include_name, *(inc / include_name for inc in incdir_paths)]:
            if candidate.is_file():
                add_file(candidate)
                break
    text = "\n".join(chunks)
    selected = []
    for name, stub_path in mapping.items():
        if re.search(rf"\b{re.escape(name)}\b", text):
            if stub_path not in selected:
                selected.append(stub_path)
    return sorted(selected)


def _diag_location(sm, location):
    if location is None:
        return None
    try:
        orig = sm.getFullyOriginalLoc(location)
        path = Path(sm.getFullPath(orig.buffer)).resolve()
        line = int(sm.getLineNumber(orig))
        col = int(sm.getColumnNumber(orig))
    except Exception:
        return None
    if line <= 0:
        return None
    return path, line, col


def _severity_is_error(de, diag, pyslang) -> bool:
    try:
        severity = de.getSeverity(diag.code, diag.location)
    except Exception:
        return False
    return severity in (pyslang.DiagnosticSeverity.Error, pyslang.DiagnosticSeverity.Fatal)


def _format_diag(de, diag) -> str:
    try:
        return str(de.formatMessage(diag))
    except Exception:
        return str(getattr(diag, "code", ""))


def _sweep_candidates(comp, sm, top) -> list[tuple[str, object]]:
    """Find up to 4 top-module integer/unsigned sweepable parameters."""
    import pyslang
    from pyslang.ast import InstanceBodySymbol, ParameterSymbol

    try:
        root = comp.getRoot()
    except Exception:
        return []
    nodes = []
    try:
        root.visit(lambda n: nodes.append(n))
    except Exception:
        return []
    bodies = []
    seen = set()
    for node in nodes:
        if not isinstance(node, InstanceBodySymbol):
            continue
        path = str(getattr(node, "hierarchicalPath", ""))
        if path and path not in seen:
            seen.add(path)
            bodies.append(node)
    target = None
    if top:
        for body in bodies:
            if str(getattr(body, "hierarchicalPath", "")) == str(top):
                target = body
                break
    if target is None:
        candidates = [
            body for body in bodies
            if str(getattr(body, "hierarchicalPath", ""))
            and not str(body.hierarchicalPath).startswith("$")
        ]
        candidates.sort(key=lambda b: str(b.hierarchicalPath).count("."))
        if candidates:
            target = candidates[0]
    if target is None:
        return []
    target_path = str(getattr(target, "hierarchicalPath", ""))
    params = []
    names = set()
    body_nodes = []
    try:
        target.visit(lambda n: body_nodes.append(n))
    except Exception:
        return []
    for node in body_nodes:
        if not isinstance(node, ParameterSymbol):
            continue
        name = str(getattr(node, "name", ""))
        if not PARAM_SWEEP_RE.match(name) or name in names:
            continue
        ps = getattr(node, "parentScope", None)
        ci = getattr(ps, "containingInstance", None) if ps is not None else None
        ci_path = str(getattr(ci, "hierarchicalPath", "")) if ci is not None else ""
        if ci_path and ci_path != target_path:
            continue
        ctype = getattr(getattr(node, "type", None), "canonicalType", None) or getattr(node, "type", None)
        if ctype is None:
            continue
        if (
            type(ctype).__name__ != "PredefinedIntegerType"
            and not getattr(ctype, "isPredefinedInteger", False)
        ):
            continue
        names.add(name)
        params.append((name, _diag_location(sm, getattr(node, "location", None))))
        if len(params) >= 4:
            break
    return params


def _sweep_params(closure, comp, sm, target_set, add_finding, initial_findings,
                  part_override, disable_amd_stubs) -> None:
    candidates = _sweep_candidates(comp, sm, closure.top)
    if not candidates:
        return
    initial_keys = {
        (f["rule_id"], str(Path(f["path"]).resolve()), f["line"], f["col"], f["reason"])
        for f in initial_findings
    }
    base_overrides = list(closure.param_overrides or [])
    for pname, param_loc in candidates:
        for value in (1, 3):
            overrides = [
                item for item in base_overrides
                if str(item).split("=", 1)[0].strip() != pname
            ]
            overrides.append(f"{pname}={value}")
            sub_closure = copy.copy(closure)
            sub_closure.param_overrides = overrides
            try:
                result = analyze_closure(
                    sub_closure,
                    part_override=part_override,
                    disable_amd_stubs=disable_amd_stubs,
                    sweep_params=False,
                    quick=True,
                )
            except Exception:
                continue
            if not result.get("available", False):
                continue
            new_m14 = []
            new_m05 = []
            for item in result.get("findings", []):
                key = (
                    item["rule_id"],
                    str(Path(item["path"]).resolve()),
                    item["line"],
                    item["col"],
                    item["reason"],
                )
                if key in initial_keys:
                    continue
                if item["rule_id"] == "M14":
                    new_m14.append(item)
                elif item["rule_id"] == "M05":
                    new_m05.append(item)
            errors = list(result.get("unresolved", []) or [])
            failed = bool(
                new_m14
                or new_m05
                or int(result.get("m05_count", 0) or 0) > 0
                or errors
            )
            if not failed:
                continue
            detail = ""
            loc = param_loc
            if new_m14:
                first = new_m14[0]
                detail = str(first.get("reason", ""))
                loc = (Path(first["path"]).resolve(), int(first["line"]), int(first["col"]))
            elif new_m05:
                first = new_m05[0]
                detail = str(first.get("reason", ""))
                loc = (Path(first["path"]).resolve(), int(first["line"]), int(first["col"]))
            elif errors:
                detail = str(errors[0])
            if loc is not None and Path(loc[0]).resolve() not in target_set:
                loc = param_loc
            reason = (
                f"参数边界扫描：覆盖 {pname}={value} 触发新错误"
                + (f"（{detail[:160]}）" if detail else "")
                + "；请检查参数极值下的位宽/generate 边界。"
            )
            add_finding("M28", loc, reason)


def analyze_closure(closure, part_override=None, disable_amd_stubs=False,
                    sweep_params=False, quick=False) -> dict:
    """Compile and lint one closure. Returns structured findings and status hints."""
    availability = check_pyslang_availability()
    if not availability["available"]:
        return {
            "available": False,
            "availability": {"pyslang": None, "reason": availability["reason"]},
            "findings": [],
            "unresolved": list(closure.unresolved),
            "missing_modules": [],
            "target_files": [Path(p).resolve() for p in closure.target_files],
        }
    probe = probe_warning_options()
    if not probe["ok"]:
        return {
            "available": False,
            "availability": {"pyslang": None, "reason": probe["reason"]},
            "findings": [],
            "unresolved": list(closure.unresolved),
            "missing_modules": [],
            "target_files": [Path(p).resolve() for p in closure.target_files],
        }

    import pyslang
    from pyslang.ast import Compilation, CompilationOptions
    from pyslang.syntax import SyntaxTree

    try:
        from . import ast_rules
    except ImportError:  # pragma: no cover - script mode
        import ast_rules

    target_files = [Path(p).resolve() for p in closure.target_files]
    target_set = set(target_files)
    unresolved = list(closure.unresolved)
    findings = []
    finding_keys = set()
    missing_modules = []

    def add_finding(rule_id, loc, reason, warning_level="serious", status="warning"):
        if loc is None:
            return
        path, line, col = loc
        if path not in target_set:
            return
        key = (rule_id, path, line, col, reason)
        if key in finding_keys:
            return
        finding_keys.add(key)
        findings.append({
            "rule_id": rule_id,
            "path": path,
            "line": line,
            "col": col,
            "reason": reason,
            "warning_level": warning_level,
            "status": status,
        })

    sources = [Path(p).resolve() for p in closure.sources]
    for source in sources:
        if not source.is_file():
            unresolved.append(f"编译源码文件不存在: '{source.as_posix()}'。")
    sources = [s for s in sources if s.is_file()]
    if not sources and not unresolved:
        unresolved.append("未找到可编译的 RTL 源文件。")

    use_stubs = bool(closure.use_amd_stubs) and not disable_amd_stubs
    stub_files = _select_stubs(sources, closure.incdirs) if use_stubs else []
    stub_set = {p.resolve() for p in stub_files}
    all_sources = sources + [p for p in stub_files if p not in sources]

    if not all_sources:
        return {
            "available": True,
            "availability": {"pyslang": availability["pyslang"], "reason": None},
            "findings": findings,
            "unresolved": unresolved,
            "missing_modules": missing_modules,
            "target_files": target_files,
        }

    sm = pyslang.SourceManager()
    for incdir in closure.incdirs:
        try:
            inc = Path(incdir).resolve()
            if inc.is_dir():
                sm.addUserDirectories(str(inc))
        except Exception:
            continue

    bag = pyslang.Bag()
    options = CompilationOptions()
    if closure.top:
        top_pattern = re.compile(rf"\bmodule\s+{re.escape(closure.top)}\b")
        top_present = False
        for source in sources:
            try:
                if top_pattern.search(_strip_comments(source.read_text(encoding="utf-8-sig", errors="replace"))):
                    top_present = True
                    break
            except OSError:
                continue
        if top_present:
            try:
                options.topModules = [closure.top]
            except Exception:
                pass
    if closure.param_overrides:
        try:
            options.paramOverrides = list(closure.param_overrides)
        except Exception:
            pass
    bag.compilationOptions = options

    pp = pyslang.parsing.PreprocessorOptions()
    pp.predefines = list(closure.defines or [])
    pp.additionalIncludePaths = [str(Path(p).resolve()) for p in closure.incdirs if Path(p).is_dir()]
    bag.preprocessorOptions = pp

    comp = Compilation(bag)
    loaded = 0
    for source in all_sources:
        try:
            tree = SyntaxTree.fromFile(str(source), sm, bag)
        except Exception as exc:
            if source in stub_set:
                continue
            unresolved.append(f"无法读取源码 '{source.as_posix()}': {exc}")
            continue
        comp.addSyntaxTree(tree)
        loaded += 1
    if loaded == 0:
        unresolved.append("没有成功加载任何语法树。")
        return {
            "available": True,
            "availability": {"pyslang": availability["pyslang"], "reason": None},
            "findings": findings,
            "unresolved": unresolved,
            "missing_modules": missing_modules,
            "target_files": target_files,
        }

    de = pyslang.DiagnosticEngine(sm)
    try:
        opt_errors = de.setWarningOptions(_runtime_warning_options(de))
    except Exception as exc:
        return {
            "available": False,
            "availability": {"pyslang": None, "reason": f"M06 运行时选项设置失败: {exc}"},
            "findings": findings,
            "unresolved": unresolved,
            "missing_modules": missing_modules,
            "target_files": target_files,
        }
    if len(opt_errors) != 0:
        messages = []
        for err in opt_errors:
            try:
                messages.append(de.formatMessage(err))
            except Exception:
                messages.append(str(err))
        return {
            "available": False,
            "availability": {"pyslang": None, "reason": "M06 运行时选项设置失败: " + "; ".join(messages)},
            "findings": findings,
            "unresolved": unresolved,
            "missing_modules": missing_modules,
            "target_files": target_files,
        }

    try:
        diagnostics = list(comp.getAllDiagnostics())
    except Exception as exc:
        unresolved.append(f"Slang 编译诊断生成失败: {exc}")
        diagnostics = []

    m05_count = 0
    unknown_module_code = pyslang.Diags.UnknownModule
    m14_error_codes = {}
    for code_name in ("ValueExceedsMaxBitWidth", "PackedTypeTooLarge", "RangeWidthOverflow"):
        code_value = getattr(pyslang.Diags, code_name, None)
        if code_value is not None:
            m14_error_codes[code_value] = code_name
    for diag in diagnostics:
        loc = _diag_location(sm, getattr(diag, "location", None))
        if loc is not None and loc[0] in stub_set:
            continue
        try:
            option = str(de.getOptionName(diag.code))
        except Exception:
            option = ""
        try:
            severity = de.getSeverity(diag.code, diag.location)
        except Exception:
            severity = None
        message = _format_diag(de, diag)
        is_error = (
            diag.code == unknown_module_code
            or severity in (pyslang.DiagnosticSeverity.Error, pyslang.DiagnosticSeverity.Fatal)
        )
        if is_error:
            if diag.code == unknown_module_code:
                name_match = re.search(r"unknown module\s+['\"]([^'\"]+)['\"]", message)
                missing_name = name_match.group(1) if name_match else message
                if missing_name not in missing_modules:
                    missing_modules.append(missing_name)
                where = f"{loc[0].as_posix()}:{loc[1]}" if loc else "未知位置"
                hint = ""
                mod_dir = getattr(closure, "module_dir", None)
                if mod_dir is not None and mod_dir.parent.is_dir():
                    sib_dir = mod_dir.parent / missing_name
                    if sib_dir.is_dir() and (sib_dir / ".fpga-workbench.json").is_file():
                        hint = f"；检测到同级模块目录 '{missing_name}'，请将其加入 .fpga-workbench.json 的 deps"
                    else:
                        mod_decl_re = re.compile(rf"\bmodule\s+{re.escape(missing_name)}\b")
                        for candidate in sorted(mod_dir.parent.iterdir(), key=lambda p: p.name.lower()):
                            if (
                                not candidate.is_dir()
                                or candidate.resolve() == mod_dir.resolve()
                                or not (candidate / ".fpga-workbench.json").is_file()
                            ):
                                continue
                            rtl_dir = candidate / "rtl"
                            if not rtl_dir.is_dir():
                                continue
                            found_in_sib = False
                            for sv in sorted(rtl_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
                                if not sv.is_file() or sv.suffix.lower() not in {".sv", ".v"}:
                                    continue
                                rel_parts = [p.lower() for p in sv.relative_to(rtl_dir).parts]
                                if any(p == "arch" or "_bak_" in p or "_archive" in p for p in rel_parts[:-1]):
                                    continue
                                stem = sv.stem.lower()
                                if stem.startswith("tb_") or stem.endswith(("_tb", "_stub")):
                                    continue
                                try:
                                    text = _strip_comments(sv.read_text(encoding="utf-8-sig", errors="replace"))
                                except OSError:
                                    continue
                                if mod_decl_re.search(text):
                                    found_in_sib = True
                                    break
                            if found_in_sib:
                                hint = (
                                    f"；检测到模块 '{missing_name}' 定义在同级模块目录 '{candidate.name}'，"
                                    f"请将 '{candidate.name}' 加入 .fpga-workbench.json 的 deps"
                                )
                                break
                unresolved.append(f"缺少模块/stub/dep: '{missing_name}'（{where}{hint}）。")
                if loc is not None:
                    if loc[0] in target_set:
                        add_finding("M05", loc, f"未知模块或缺少 stub/dep: '{missing_name}'（{message}）。")
                        m05_count += 1
            elif diag.code in m14_error_codes:
                m05_count += 1
                if loc is not None and loc[0] in target_set:
                    add_finding("M14", loc, f"{message}（Slang {m14_error_codes[diag.code]}）")
                else:
                    where = f"{loc[0].as_posix()}:{loc[1]}" if loc else "未知位置"
                    unresolved.append(
                        f"Slang 展开致命错误（{m14_error_codes[diag.code]}，{where}）：{message}"
                    )
            else:
                if loc is not None and loc[0] in target_set:
                    add_finding("M05", loc, f"Slang 解析/展开错误：{message}")
                    m05_count += 1
                else:
                    where = f"{loc[0].as_posix()}:{loc[1]}" if loc else "未知位置"
                    unresolved.append(f"Slang 解析/展开错误（{where}）：{message}")
            continue
        if severity is not None and severity in (
            pyslang.DiagnosticSeverity.Ignored,
            pyslang.DiagnosticSeverity.Note,
        ):
            continue
        rule_id = OPTION_RULE_MAP.get(option)
        if not rule_id:
            if diag.code in m14_error_codes:
                rule_id = "M14"
            else:
                continue
        if loc is not None and loc[0] in target_set:
            add_finding(rule_id, loc, f"{message}（Slang -W{option or rule_id}）")

    if m05_count == 0 and not unresolved:
        part = part_override if part_override is not None else closure.part
        try:
            ast_findings = ast_rules.run_ast_rules(
                comp, sm, target_files, part, de, manifest=closure.manifest,
                quick=quick,
            )
        except Exception as exc:
            unresolved.append(f"AST 规则执行异常: {type(exc).__name__}: {exc}")
            ast_findings = []
        for item in ast_findings:
            add_finding(
                item["rule_id"],
                (Path(item["path"]).resolve(), item["line"], item["col"]),
                item["reason"],
                warning_level=item.get("warning_level", "serious"),
                status=item.get("status", "warning"),
            )

    if sweep_params and m05_count == 0 and not unresolved:
        try:
            _sweep_params(
                closure, comp, sm, target_set, add_finding, list(findings),
                part_override, disable_amd_stubs,
            )
        except Exception:
            pass

    return {
        "available": True,
        "availability": {"pyslang": availability["pyslang"], "reason": None},
        "findings": findings,
        "unresolved": unresolved,
        "missing_modules": sorted(dict.fromkeys(missing_modules)),
        "target_files": target_files,
        "m05_count": m05_count,
    }
