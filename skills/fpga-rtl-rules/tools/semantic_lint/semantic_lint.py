"""CLI entry point for the opt-in pyslang semantic lint engine (M01-M14)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys


try:
    from . import manifest_closure, slang_driver
except ImportError:  # pragma: no cover - direct script execution
    import manifest_closure
    import slang_driver


RULE_META = {
    "M01": {
        "title": "隐式位宽截断",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p05_div_round_sat.md",
    },
    "M02": {
        "title": "有符号/无符号算术混用",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p05_div_round_sat.md",
    },
    "M03": {
        "title": "端口位宽截断/扩展/强制转换",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p04_dsp_pipe.md",
    },
    "M04": {
        "title": "输入/双向端口未连接或空连接",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p02_skid_buffer.md",
    },
    "M05": {
        "title": "解析/展开错误与未知模块",
        "warning_level": "serious",
        "pattern_hint": "references/authoring.md",
    },
    "M06": {
        "title": "SVA 永假序列与逻辑运算符优先级",
        "warning_level": "serious",
        "pattern_hint": "references/rtl-review.md",
    },
    "M07": {
        "title": "复位分支清零未打包存储阵列",
        "warning_level": "serious",
        "pattern_hint": "references/amd-resources.md",
    },
    "M08": {
        "title": "异步复位寄存器吸收乘法器（MREG/PREG 退化）",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p04_dsp_pipe.md",
    },
    "M09": {
        "title": "同一信号多驱动",
        "warning_level": "serious",
        "pattern_hint": "references/rules/rtl-constructs.md",
    },
    "M10": {
        "title": "模块内组合逻辑环路",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M11": {
        "title": "AXI/AXIS valid 组合依赖 ready",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p02_skid_buffer.md",
    },
    "M12": {
        "title": "FSM 枚举不可达状态或陷阱态",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p06_stream_vs_axi_fsm.md",
    },
    "M13": {
        "title": "always_comb for 循环读写同一数组/向量（组合链）",
        "warning_level": "info",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M14": {
        "title": "$clog2 退化或非法参数位宽",
        "warning_level": "serious",
        "pattern_hint": "references/timing-and-architecture.md",
    },
}

WAIVER_RE = re.compile(r"//\s*WAIVE\[([^\]]+)\]\s*:\s*(.*)$")
NON_WAIVABLE = {"M05"}


def check_pyslang_availability() -> dict:
    """Indirection so unit tests can mock availability cleanly."""
    return slang_driver.check_pyslang_availability()


def _resolve_target(path) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = Path.cwd() / p
    return p.resolve()


def _determine_root(targets: list[Path], explicit_root) -> Path:
    if explicit_root is not None:
        r = Path(explicit_root)
        if not r.is_absolute():
            r = Path.cwd() / r
        return r.resolve()
    dirs = []
    for target in targets:
        try:
            resolved = _resolve_target(target)
            dirs.append(resolved if resolved.is_dir() else resolved.parent)
        except OSError:
            continue
    if not dirs:
        return Path.cwd().resolve()
    try:
        return Path(os.path.commonpath([str(d) for d in dirs])).resolve()
    except (ValueError, OSError):
        return Path.cwd().resolve()


def _report_path(path: Path, root: Path) -> str:
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


class WaiverIndex:
    def __init__(self):
        self._cache = {}

    def _lines(self, path: Path):
        key = str(path)
        if key not in self._cache:
            try:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
                self._cache[key] = text.splitlines()
            except OSError:
                self._cache[key] = []
        return self._cache[key]

    @staticmethod
    def _parse_comment(line: str):
        match = WAIVER_RE.search(line)
        if not match:
            return None
        reason = (match.group(2) or "").strip()
        if not reason or not any(ch.isalnum() for ch in reason):
            return None
        ids = set()
        for raw in re.split(r"[,;\s]+", match.group(1)):
            token = raw.strip().upper()
            if re.fullmatch(r"M\d{2}[A-Z]?", token):
                ids.add(token)
        if not ids:
            return None
        return ids, reason

    def reason_for(self, path: Path, line: int, rule_id: str):
        if rule_id in NON_WAIVABLE:
            return None
        lines = self._lines(path)
        if not lines or line < 1 or line > len(lines):
            return None
        # same line trailing comment
        parsed = self._parse_comment(lines[line - 1])
        if parsed and rule_id in parsed[0]:
            return parsed[1]
        # contiguous comment block immediately above
        idx = line - 2
        while idx >= 0:
            stripped = lines[idx].strip()
            if not stripped.startswith("//"):
                break
            parsed = self._parse_comment(stripped)
            if parsed and rule_id in parsed[0]:
                return parsed[1]
            idx -= 1
        return None


def _normalize_finding(item: dict, root: Path, waivers: WaiverIndex) -> dict:
    rule_id = item["rule_id"]
    meta = RULE_META.get(rule_id, {
        "title": rule_id,
        "warning_level": item.get("warning_level", "serious"),
        "pattern_hint": "references/semantic-checks.md",
    })
    warning_level = item.get("warning_level") or meta["warning_level"]
    status = item.get("status") or "warning"
    abs_path = Path(item["path"]).resolve()
    line = int(item["line"])
    col = int(item["col"])
    reason = str(item["reason"])
    waived = False
    waiver_reason = None
    if rule_id not in NON_WAIVABLE:
        waiver_reason = waivers.reason_for(abs_path, line, rule_id)
        if waiver_reason:
            waived = True
            status = "waived"
    finding = {
        "rule_id": rule_id,
        "title": meta["title"],
        "status": status,
        "warning_level": warning_level,
        "start": {"line": line, "col": col},
        "end": {"line": line, "col": col},
        "reason": reason,
        "pattern_hint": meta["pattern_hint"],
        "path": _report_path(abs_path, root),
        "abs_path": abs_path,
    }
    if waived:
        finding["waiver_reason"] = waiver_reason
    if waived and meta["warning_level"] == "serious":
        finding["warning_level"] = warning_level
    return finding


def _rule_status(findings: list[dict]) -> str:
    statuses = {f["status"] for f in findings}
    if "warning" in statuses or "unresolved" in statuses:
        return "warning"
    if "review" in statuses:
        return "review"
    if "waived" in statuses:
        return "waived"
    return "pass"


def _build_report(closures, args, root: Path, simulate_unavailable=False) -> dict:
    availability = {"pyslang": None, "python": sys.version.split()[0], "reason": None}
    if simulate_unavailable:
        availability["reason"] = "simulated unavailable"
        return _assemble_report(
            [], [], [], [], availability, root, [], status_override="unavailable"
        )

    early = check_pyslang_availability()
    if not early.get("available"):
        availability["reason"] = early.get("reason") or "pyslang 不可用"
        return _assemble_report([], [], [], [], availability, root, [], status_override="unavailable")
    availability["pyslang"] = early.get("pyslang")

    all_findings = []
    unresolved = []
    missing_modules = []
    target_files = []
    unavailable_reason = None
    seen_findings = set()

    for closure in closures:
        result = slang_driver.analyze_closure(
            closure,
            part_override=args.part,
            disable_amd_stubs=args.no_amd_stubs,
        )
        if not result.get("available", False):
            unavailable_reason = (result.get("availability") or {}).get("reason") or "pyslang 不可用"
            availability["pyslang"] = None
            availability["reason"] = unavailable_reason
            for p in result.get("target_files", []):
                if p not in target_files:
                    target_files.append(p)
            continue
        for p in result.get("target_files", []):
            if p not in target_files:
                target_files.append(p)
        for msg in result.get("unresolved", []):
            if msg not in unresolved:
                unresolved.append(msg)
        for name in result.get("missing_modules", []):
            if name not in missing_modules:
                missing_modules.append(name)
        for item in result.get("findings", []):
            key = (
                item["rule_id"],
                Path(item["path"]).resolve(),
                item["line"],
                item["col"],
                item["reason"],
            )
            if key in seen_findings:
                continue
            seen_findings.add(key)
            all_findings.append(item)

    if unavailable_reason is not None:
        return _assemble_report(
            all_findings, unresolved, missing_modules, target_files,
            availability, root, closures, status_override="unavailable",
        )

    return _assemble_report(
        all_findings, unresolved, missing_modules, target_files,
        availability, root, closures,
    )


def _assemble_report(
    raw_findings,
    unresolved,
    missing_modules,
    target_files,
    availability,
    root: Path,
    closures,
    status_override=None,
) -> dict:
    waivers = WaiverIndex()
    enriched = [_normalize_finding(item, root, waivers) for item in raw_findings]

    # include all target files even when they have no findings
    file_paths = {}
    for p in target_files:
        ap = Path(p).resolve()
        file_paths[_report_path(ap, root)] = ap
    for closure in closures or []:
        for p in closure.target_files:
            ap = Path(p).resolve()
            file_paths.setdefault(_report_path(ap, root), ap)

    file_records = []
    for rel in sorted(file_paths):
        rec_findings = [f for f in enriched if f["path"] == rel]
        rules = []
        by_rule = {}
        for f in rec_findings:
            by_rule.setdefault(f["rule_id"], []).append(f)
        for rule_id in sorted(by_rule):
            items = by_rule[rule_id]
            meta = RULE_META.get(rule_id, {
                "title": rule_id,
                "warning_level": "serious",
                "pattern_hint": "references/semantic-checks.md",
            })
            clean_items = []
            for f in items:
                clean_items.append({
                    "rule_id": f["rule_id"],
                    "status": f["status"],
                    "warning_level": f["warning_level"],
                    "start": f["start"],
                    "end": f["end"],
                    "reason": f["reason"],
                    "pattern_hint": f["pattern_hint"],
                    **({"waiver_reason": f["waiver_reason"]} if "waiver_reason" in f else {}),
                })
            rules.append({
                "rule_id": rule_id,
                "title": meta["title"],
                "warning_level": max(
                    (f["warning_level"] for f in items),
                    key=lambda lv: {"info": 0, "general": 1, "serious": 2}.get(lv, 1),
                ),
                "status": _rule_status(items),
                "pattern_hint": meta["pattern_hint"],
                "findings": clean_items,
            })
        file_records.append({
            "path": rel,
            "status": "checked" if status_override != "unavailable" else "skipped",
            "rules": rules,
            **({"reason": "pyslang 不可用"} if status_override == "unavailable" else {}),
        })

    active_serious = [
        f for f in enriched if f["status"] != "waived" and f["warning_level"] == "serious"
    ]
    active_review = [f for f in enriched if f["status"] == "review"]
    waived = [f for f in enriched if f["status"] == "waived"]
    active_info = [
        f for f in enriched
        if f["status"] != "waived" and f["status"] != "review" and f["warning_level"] == "info"
    ]

    if status_override == "unavailable":
        status = "unavailable"
    elif unresolved:
        status = "unresolved"
    elif active_serious:
        status = "fail"
    else:
        status = "pass"

    summary = {
        "files": len(file_records),
        "findings": len(enriched),
        "serious": len(active_serious),
        "review": len(active_review),
        "waived": len(waived),
        "info": len(active_info),
        "unresolved": len(unresolved),
        "missing_modules": len(missing_modules),
    }

    flat_findings = []
    for f in enriched:
        item = {
            "rule_id": f["rule_id"],
            "status": f["status"],
            "warning_level": f["warning_level"],
            "start": f["start"],
            "end": f["end"],
            "reason": f["reason"],
            "pattern_hint": f["pattern_hint"],
            "path": f["path"],
        }
        if "waiver_reason" in f:
            item["waiver_reason"] = f["waiver_reason"]
        flat_findings.append(item)

    return {
        "tool": "semantic_lint",
        "profile": "semantic",
        "schema_version": 1,
        "status": status,
        "availability": availability,
        "summary": summary,
        "unresolved": list(unresolved),
        "missing_modules": list(missing_modules),
        "findings": flat_findings,
        "files": file_records,
    }


def _exit_code_for(report: dict) -> int:
    status = report.get("status")
    if status == "unavailable":
        return 3
    if status == "unresolved":
        return 2
    if status == "fail":
        return 1
    return 0


def run_cli(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="可选 pyslang 12.3+ 语义静态检查（M01-M14）。"
    )
    parser.add_argument("targets", nargs="+", type=Path, help="模块目录、子系统目录或 .sv/.v 文件")
    parser.add_argument("--root", type=Path, default=None, help="报告相对路径基准（工程根）")
    parser.add_argument("--json", action="store_true", help="输出结构化 UTF-8 JSON")
    parser.add_argument("--no-amd-stubs", action="store_true", help="禁用内置 AMD XPM/UNISIM 桩")
    parser.add_argument("--part", default=None, help="覆盖 M08 Versal 判定使用器件型号")
    parser.add_argument("--simulate-unavailable", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    resolved_targets = [_resolve_target(t) for t in args.targets]
    root = _determine_root(args.targets, args.root)

    if args.simulate_unavailable:
        report = _build_report([], args, root, simulate_unavailable=True)
    else:
        closures = manifest_closure.collect_closures(resolved_targets, root=args.root)
        report = _build_report(closures, args, root)

    if args.json:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        pyslang_ver = report["availability"].get("pyslang")
        print(f"Semantic lint (pyslang {pyslang_ver or '不可用'}): {report['status'].upper()}")
        s = report["summary"]
        print(
            f"文件 {s['files']}，严重 {s['serious']}，待复查 {s['review']}，"
            f"已豁免 {s['waived']}，未解析 {s['unresolved']}。"
        )
        for f in report["findings"]:
            print(
                f"[{f['rule_id']}][{f['status']}] {f['path']}:{f['start']['line']}:{f['start']['col']} - {f['reason']}"
            )
        for msg in report["unresolved"]:
            print(f"[UNRESOLVED] {msg}")
        if report["availability"].get("reason"):
            print(f"[UNAVAILABLE] {report['availability']['reason']}")
    return _exit_code_for(report)


def main(argv=None) -> int:
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
