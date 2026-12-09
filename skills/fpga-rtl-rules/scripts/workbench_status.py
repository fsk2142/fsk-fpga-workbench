"""Inventory marked modules and report current or previously collected evidence."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from fsk_wb import CHECK, CHECK_DIR, python_command
from workbench_hygiene import compute_rtl_sha256

sys.path.insert(0, str(CHECK_DIR))
from fpga_rtl_format_common import (
    CORE_RULES, EXCLUDED, EXTENSIONS, HABITS_RULES, Source, checker_signature, in_check_scope, module_roots,
)


MARKER = ".fpga-workbench.json"
NON_MODULE_DIRS = EXCLUDED | {".agents", ".dsh", ".codex", "spec", "synth", "node_modules", "__pycache__"}
PRIMARY_CLOCK = re.compile(r"^[ \t]*create_clock(?=[ \t]+\S)", re.MULTILINE)
TCL_CONTINUATION = re.compile(r"\\\n[ \t]*")


def linked(path):
    if path.is_symlink():
        return True
    if sys.platform == "win32":
        return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def walk(root, excluded):
    for base, dirs, names in os.walk(root):
        folder = Path(base)
        dirs[:] = sorted(name for name in dirs
                         if name.lower() not in excluded and not name.lower().startswith(("_bak_", "_archive"))
                         and not linked(folder / name))
        yield folder, sorted(names)


def _has_matching_sha256(module, files):
    expected = compute_rtl_sha256(module / "rtl", short=True)
    if expected == "0" * 12:
        return False
    for rel in files:
        p = module / rel
        if p.is_file():
            m = re.search(r"rtl_sha256:\s*([0-9a-fA-F]{12,64})", p.read_text(encoding="utf-8-sig", errors="replace"))
            if m and m.group(1)[:12].lower() == expected.lower():
                return True
    return False


def evidence(module, directory, document, extensions, latest_rtl):
    folder = module / directory
    result = {"path": None, "status": "no_evidence", "artifacts": []}
    if not folder.is_dir() or linked(folder):
        return result
    doc = folder / document
    if doc.is_file() and not linked(doc):
        result["path"] = f"{directory}/{document}"
        contents = doc.read_text(encoding="utf-8-sig", errors="replace")
        result["status"] = "not_run" if "未运行" in contents else "documented"
    candidates = [folder]
    reports = folder / "reports"
    if reports.is_dir() and not linked(reports):
        candidates.append(reports)
    artifacts = sorted(
        p for d in candidates for p in d.iterdir()
        if p.suffix.lower() in extensions and p.is_file() and not linked(p) and p.stat().st_size
    )
    if artifacts:
        result["artifacts"] = [p.relative_to(module).as_posix() for p in artifacts]
        if _has_matching_sha256(module, ("spec/lint.md", f"{directory}/{document}")):
            result["status"] = "evidence_present"
        else:
            result["status"] = ("possibly_stale" if max(p.stat().st_mtime_ns for p in artifacts) < latest_rtl
                                else "evidence_present")
    return result


def xdc_primary_clocks(module, root, issues):
    """Count visible create_clock declarations per file without evaluating Tcl."""
    synth = module / "synth"
    if not synth.is_dir() or linked(synth):
        return None
    files = []
    for path in sorted(synth.iterdir()):
        if path.suffix.lower() != ".xdc" or not path.is_file() or linked(path):
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as error:
            issues.append({"path": path.relative_to(root).as_posix(), "reason": str(error)})
            continue
        commands = TCL_CONTINUATION.sub(" ", text)
        files.append({"path": path.relative_to(module).as_posix(), "count": len(PRIMARY_CLOCK.findall(commands))})
    return {"count": sum(item["count"] for item in files), "files": files} if files else None


def read_profile(root, path, live, profile="core"):
    expected_rules = list(HABITS_RULES if profile == "habits" else CORE_RULES)
    if live:
        command = python_command(CHECK, ("--profile", profile, "--root", root, "--json", root))
        output = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
        if not output.stdout.strip():
            raise ValueError(output.stderr.strip() or f"{profile} 检查未返回报告。")
        report = json.loads(output.stdout)
    elif path:
        report = json.loads(path.read_text(encoding="utf-8-sig"))
    else:
        return None
    if (not isinstance(report, dict) or report.get("schema_version") != 1 or report.get("profile") != profile
            or report.get("rules") != expected_rules or not isinstance(report.get("files"), list)):
        raise ValueError(f"{profile} 报告结构、规则集或 profile 与当前 Workbench 不匹配。")
    if report.get("checker_signature") != checker_signature():
        return {}, True
    records = {}
    for item in report["files"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or item["path"] in records:
            raise ValueError(f"{profile} 报告包含无效或重复的文件记录。")
        records[item["path"]] = item
    return records, False


def read_core(root, path, live):
    return read_profile(root, path, live, "core")


def core_status(root, rtl, report, library, expected_rules=CORE_RULES):
    if report is None:
        return {"status": "not_checked"}
    records, outdated = report
    if outdated:
        return {"status": "stale", "reason": "checker_changed"}
    checked = serious = review = 0
    stale = missing = False
    for path in rtl:
        name = path.relative_to(root).as_posix()
        if not in_check_scope(path, name, library, project_root=root):
            continue
        record = records.get(name, {})
        raw = path.read_bytes()
        if not record.get("sha256"):
            if Source(raw, path.suffix, path).eligible:
                missing = True
            continue
        if sha256(raw).hexdigest() != record["sha256"]:
            stale = True
            continue
        entries = record.get("rules")
        if (record.get("status") != "checked" or not isinstance(entries, list)
                or any(not isinstance(rule, dict) for rule in entries)
                or [rule.get("rule_id") for rule in entries] != list(expected_rules)):
            missing = True
            continue
        checked += 1
        for rule in entries:
            findings = rule.get("findings")
            if not isinstance(findings, list) or any(not isinstance(item, dict) for item in findings):
                missing = True
                continue
            for finding in findings:
                serious += finding.get("warning_level") == "serious"
                review += finding.get("status") in {"review", "unresolved"}
    if stale:
        status = "stale"
    elif serious:
        status = "needs_changes"
    elif missing or not checked:
        status = "incomplete"
    elif review:
        status = "pending"
    else:
        status = "pass"
    return {"status": status, "checked": checked, "serious": serious, "review": review}


def collect(root, core_report=None, live=False):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"扫描根必须为目录：{root}")
    records = read_core(root, core_report, live)
    habits_records = read_profile(root, None, live, "habits") if live else None
    library = module_roots(root) if (records is not None or habits_records is not None) else ()
    result = {"schema_version": 1, "root": str(root), "modules": [], "issues": []}
    for module, names in walk(root, NON_MODULE_DIRS | {"rtl"}):
        if MARKER not in names or linked(module / MARKER):
            continue
        name = module.relative_to(root).as_posix()
        try:
            metadata = json.loads((module / MARKER).read_text(encoding="utf-8-sig"))
            if not isinstance(metadata, dict):
                raise ValueError("模块标记必须是 JSON 对象。")
        except (OSError, ValueError) as error:
            result["issues"].append({"path": name, "reason": str(error)})
            continue
        if metadata.get("kind") == "board_prj":
            rtl_root = module / "rtl"
            board_rtl = []
            if rtl_root.is_dir() and not linked(rtl_root):
                board_rtl = [
                    folder / file for folder, names in walk(rtl_root, EXCLUDED)
                    for file in names if Path(file).suffix.lower() in EXTENSIONS
                    and (folder / file).is_file() and not linked(folder / file)
                ]
            board_sha = compute_rtl_sha256(rtl_root, short=True) if board_rtl else None
            result.setdefault("board_projects", []).append({
                "path": name,
                "top": metadata.get("top"),
                "part": metadata.get("part"),
                "spec": metadata.get("spec"),
                "rtl_files": len(board_rtl),
                "rtl_sha256": board_sha,
                "verification": {"status": "evidence_present" if _has_matching_sha256(module, ("verif/verif.md",)) else "stale_or_not_run"},
                "implementation": {"status": "evidence_present" if _has_matching_sha256(module, ("doc/impl.md",)) else "stale_or_not_run"},
            })
            continue
        if metadata.get("kind") != "module":
            continue
        rtl_root = module / "rtl"
        rtl = []
        if rtl_root.is_dir() and not linked(rtl_root):
            rtl = [folder / file for folder, names in walk(rtl_root, EXCLUDED)
                   for file in names if Path(file).suffix.lower() in EXTENSIONS
                   and (folder / file).is_file() and not linked(folder / file)]
        latest = max((p.stat().st_mtime_ns for p in rtl), default=0)
        declared = metadata.get("clocks")
        clocking = "unknown"
        if metadata.get("is_package"):
            clocking = "package"
        elif isinstance(declared, (dict, list)) and declared:
            clocking = "single_clock" if len(declared) == 1 else "multi_clock"
        cdc = module / "synth/report_cdc.tcl"
        result["modules"].append({
            "path": name, "rtl_files": len(rtl), "clocking": clocking,
            "xdc_primary_clocks": xdc_primary_clocks(module, root, result["issues"]) if clocking == "unknown" else None,
            "cdc_script": cdc.is_file() and not linked(cdc.parent) and not linked(cdc),
            "verification": evidence(module, "verif", "verif.md", {".log", ".rpt", ".ucdb", ".wlf"}, latest),
            "synthesis": evidence(module, "synth", "synth.md", {".log", ".rpt", ".dcp"}, latest),
            "core": core_status(root, rtl, records, library, CORE_RULES),
            "habits": core_status(root, rtl, habits_records, library, HABITS_RULES),
        })
    return result


def render(result, as_json):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"已扫描 {len(result['modules'])} 个模块：{result['root']}")
    print("模块\tRTL\t时钟\tXDC 主时钟声明\tCDC 脚本\t验证证据\t综合证据\tcore\thabits")
    for entry in result["modules"]:
        xdc = entry["xdc_primary_clocks"]
        print(entry["path"], entry["rtl_files"], entry["clocking"],
              xdc["count"] if xdc is not None else "-",
              "yes" if entry["cdc_script"] else "-", entry["verification"]["status"],
              entry["synthesis"]["status"], entry["core"]["status"],
              entry["habits"]["status"], sep="\t")
    if result["modules"] and all(
        entry["core"]["status"] == "not_checked" and entry["habits"]["status"] == "not_checked"
        for entry in result["modules"]
    ):
        print("提示：core/habits 列需加 --check 才会实时检查。")
    for issue in result["issues"]:
        print(f"{issue['path']}：{issue['reason']}")
