# -*- coding: utf-8 -*-
"""用途：面向 AI 与工程师的一条龙 RTL 闭环门禁（fsk_wb.py gate）。

一步串联：可选 tidy --apply -> core（含 20 条硬件红线）+ habits + 自动探测 pyslang 语义检查，
按 P0 硬件红线 / P1 语义缺陷 / P2 命名与习惯 / P3 残余排版分层输出，严格防假通过。
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys


SKILL = Path(__file__).resolve().parents[1]
TIDY = SKILL / "tools/format_tidy"
CHECK_DIR = TIDY / "fpga_rtl_format_check"
CHECK = CHECK_DIR / "fpga_rtl_format_check_all.py"
CLEANUP = TIDY / "fpga_rtl_format_cleanup/fpga_rtl_format_cleanup.py"
SEMANTIC_LINT = SKILL / "tools/semantic_lint/semantic_lint.py"

if str(CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(CHECK_DIR))

from fpga_rtl_format_common import HABITS_RULES, HW_CRITICAL_RULES  # noqa: E402

HW_CRITICAL_SET = frozenset(HW_CRITICAL_RULES)
HABITS_SET = frozenset(HABITS_RULES)

HW_PATTERN_HINTS = {
    "R09": "references/rules/rtl-constructs.md",
    "R16": "references/rules/rtl-constructs.md",
    "R18": "references/patterns/p06_stream_vs_axi_fsm.md",
    "O02": "references/patterns/p02_skid_buffer.md",
    "V27": "references/profiles/cdc_rdc_xpm.md",
    "V28": "references/timing-and-architecture.md",
    "V29a": "references/rules/rtl-constructs.md",
    "V29b": "references/rules/rtl-constructs.md",
    "V30a": "references/rules/rtl-constructs.md",
    "V30b": "references/rules/rtl-constructs.md",
    "V30c": "references/rules/rtl-constructs.md",
    "V30d": "references/rules/rtl-constructs.md",
    "V31": "references/rules/rtl-constructs.md",
    "V32a": "references/profiles/cdc_rdc_xpm.md",
    "V32b": "references/profiles/cdc_rdc_xpm.md",
    "V33": "references/patterns/p05_div_round_sat.md",
    "V34": "references/patterns/p05_div_round_sat.md",
    "V35a": "references/patterns/p11_multiclock_reset_seq_rdc.md",
    "V35b": "references/patterns/p11_multiclock_reset_seq_rdc.md",
    "V35c": "references/patterns/p11_multiclock_reset_seq_rdc.md",
}

# 与默认 tidy --apply（不含 EXPLICIT_ONLY 的 R03/V34）严格一致，避免 [tidy] 提示与行为错位。
AUTO_TIDY_RULES = frozenset({
    "N6", "R02", "R06", "R07", "R08", "R22", "R23", "R24", "R26", "R27",
    "R28", "R29", "R33", "R34", "R41", "R43", "R44", "R46", "R59", "R60",
    "R61", "R63", "V15", "V16a", "V16b", "V25",
})


def _py(script, args):
    return [sys.executable, "-X", "utf8", "-B", str(script), *map(str, args)]


def _run_json(script, args):
    proc = subprocess.run(
        _py(script, args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    data = None
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            data = None
    return proc.returncode, data, proc.stderr.strip()


def _nearest_manifest_dir(path: Path, stop_root: Path | None):
    cur = path.parent if path.is_file() else path
    try:
        cur = cur.resolve()
        stop = stop_root.resolve() if stop_root is not None else None
    except OSError:
        return None
    while True:
        if (cur / ".fpga-workbench.json").is_file():
            return cur
        if (stop is not None and cur == stop) or (cur / ".git").exists() or cur.parent == cur:
            break
        cur = cur.parent
    return None


def _semantic_targets_for_changed(checked_files: set[str], base_root: Path, stop_root: Path | None) -> list[Path]:
    targets = []
    seen = set()
    for rel in sorted(checked_files):
        full = (base_root / rel) if not Path(rel).is_absolute() else Path(rel)
        mod_root = _nearest_manifest_dir(full, stop_root)
        cand = mod_root or full
        key = str(cand.resolve()) if cand.exists() else str(cand)
        if key not in seen:
            seen.add(key)
            targets.append(cand)
    return targets


def run_gate(target: Path | None, *, root: Path | None = None, do_fix: bool = False,
             changed: bool = False, no_semantic: bool = False, quick: bool = False):
    effective_root = root if root is not None else (
        target if (target is not None and target.is_dir()) else (target.parent if target is not None else Path.cwd())
    )
    root_args = ["--root", str(root)] if root is not None else (["--root", str(effective_root)] if changed else [])
    changed_args = ["--changed"] if changed else []
    target_args = [str(target)] if target is not None else []

    gate_errors = []
    tidy_info = {"applied": False, "returncode": 0, "summary": ""}
    if do_fix:
        proc = subprocess.run(
            _py(CLEANUP, ["--apply", *changed_args, *root_args, *target_args]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        tidy_info = {
            "applied": True,
            "returncode": proc.returncode,
            "summary": lines[-1] if lines else (proc.stderr.strip() or ""),
        }
        if proc.returncode != 0:
            gate_errors.append(f"tidy --apply 执行失败（exit={proc.returncode}）：{tidy_info['summary']}")

    buckets = {
        "P0_hw_critical": [],
        "P1_semantic": [],
        "P2_habits": [],
        "P3_style": [],
    }
    core_incomplete = []
    habits_review_count = 0
    checked_files = set()

    # Single merged --profile gate pass (CORE + HABITS) avoids spawning two subprocesses & duplicate port indexing.
    rc, rep, err = _run_json(CHECK, ["--profile", "gate", "--json", *changed_args, *root_args, *target_args])
    if not isinstance(rep, dict):
        gate_errors.append(f"check --profile gate 输出无法解析（exit={rc}）：{err or 'empty stdout'}")
    else:
        for rec in rep.get("files", []) or []:
            rec_status = rec.get("status")
            fpath = rec.get("path", "-")
            if rec_status == "unresolved":
                gate_errors.append(f"文件级未解析（{fpath}）：{rec.get('reason') or '无法读取或解析源码'}")
                continue
            if rec_status != "checked":
                continue
            checked_files.add(fpath)
            for rule in rec.get("rules", []) or []:
                rid = rule.get("rule_id", "?")
                is_habit = rid in HABITS_SET
                for finding in rule.get("findings", []) or []:
                    if finding.get("status") == "waived":
                        continue
                    line_no = (finding.get("start") or {}).get("line", 1)
                    reason = finding.get("reason", "")
                    if finding.get("warning_level") == "serious":
                        entry = {
                            "path": fpath,
                            "rule_id": rid,
                            "line": line_no,
                            "reason": reason,
                        }
                        if rid in HW_CRITICAL_SET:
                            entry["pattern_hint"] = HW_PATTERN_HINTS.get(rid, "references/rules/rtl-constructs.md")
                            buckets["P0_hw_critical"].append(entry)
                        elif is_habit:
                            buckets["P2_habits"].append(entry)
                        else:
                            entry["auto_tidyable"] = rid in AUTO_TIDY_RULES
                            buckets["P3_style"].append(entry)
                    elif finding.get("status") in {"review", "unresolved"}:
                        if not is_habit:
                            core_incomplete.append({
                                "path": fpath,
                                "rule_id": rid,
                                "line": line_no,
                                "status": finding.get("status"),
                                "reason": reason,
                            })
                        else:
                            habits_review_count += 1

    if not checked_files:
        gate_errors.append("未命中任何 FSK 自有 RTL 文件（checked_files=0，可能路径错误或缺少 Author : FSK），禁止判 PASS。")

    semantic_status = "skipped"
    semantic_unresolved = []
    if not no_semantic and checked_files and SEMANTIC_LINT.is_file():
        sem_targets = (
            _semantic_targets_for_changed(checked_files, effective_root, root)
            if changed
            else ([target] if target is not None else [effective_root])
        )
        sem_statuses = []
        seen_sem = set()
        for sem_tgt in sem_targets:
            sem_args = ["--json", *root_args]
            if quick:
                sem_args.append("--quick")
            sem_args.append(str(sem_tgt))
            sem_rc, sem_rep, sem_err = _run_json(SEMANTIC_LINT, sem_args)
            if sem_rc == 3:
                sem_statuses.append("unavailable")
                continue
            if isinstance(sem_rep, dict):
                st = sem_rep.get("status", "unknown")
                sem_statuses.append(st)
                for msg in (sem_rep.get("unresolved") or []):
                    if msg not in semantic_unresolved:
                        semantic_unresolved.append(msg)
                for finding in sem_rep.get("findings", []) or []:
                    if finding.get("warning_level") != "serious" or finding.get("status") == "waived":
                        continue
                    item = {
                        "path": finding.get("path", "-"),
                        "rule_id": finding.get("rule_id", "?"),
                        "line": (finding.get("start") or {}).get("line", 1),
                        "reason": finding.get("reason", ""),
                        "pattern_hint": finding.get("pattern_hint", "references/semantic-checks.md"),
                    }
                    dedup_key = (item["path"], item["rule_id"], item["line"], item["reason"])
                    if dedup_key not in seen_sem:
                        seen_sem.add(dedup_key)
                        buckets["P1_semantic"].append(item)
            else:
                err_tag = f"error(exit={sem_rc})"
                sem_statuses.append(err_tag)
                gate_errors.append(f"semantic_lint 执行异常（{sem_tgt}，{err_tag}）：{sem_err or 'invalid json'}")
        if not sem_statuses:
            semantic_status = "skipped"
        elif any(s.startswith("error(") for s in sem_statuses):
            semantic_status = next(s for s in sem_statuses if s.startswith("error("))
        elif "fail" in sem_statuses:
            semantic_status = "fail"
        elif "unresolved" in sem_statuses:
            semantic_status = "unresolved"
        elif all(s == "unavailable" for s in sem_statuses):
            semantic_status = "unavailable"
        else:
            semantic_status = "pass"

    counts = {k: len(v) for k, v in buckets.items()}
    total_serious = sum(counts.values())
    semantic_ok = semantic_status in {"pass", "skipped", "unavailable"}
    passed = (
        bool(checked_files)
        and total_serious == 0
        and len(core_incomplete) == 0
        and len(gate_errors) == 0
        and semantic_ok
    )
    return {
        "tool": "fsk_wb_gate",
        "target": str(target) if target is not None else str(effective_root),
        "changed_only": changed,
        "passed": passed,
        "checked_files": len(checked_files),
        "tidy": tidy_info,
        "semantic_status": semantic_status,
        "semantic_unresolved": semantic_unresolved,
        "gate_errors": gate_errors,
        "core_incomplete": core_incomplete,
        "habits_review_count": habits_review_count,
        "counts": {
            **counts,
            "core_incomplete": len(core_incomplete),
            "gate_errors": len(gate_errors),
            "total": total_serious,
        },
        "findings": buckets,
    }


def _render_text(report: dict):
    c = report["counts"]
    status = "PASS" if report["passed"] else "FAIL"
    print(
        f"[GATE {status}] checked={report['checked_files']} "
        f"P0_hw={c['P0_hw_critical']} P1_sem={c['P1_semantic']} "
        f"P2_habits={c['P2_habits']} P3_style={c['P3_style']} "
        f"core_incomplete={c['core_incomplete']} errors={c['gate_errors']} "
        f"(semantic={report['semantic_status']})"
    )
    if report["tidy"]["applied"]:
        print(f"  [tidy] {report['tidy']['summary']}")
    for err in report["gate_errors"]:
        print(f"  [GATE_ERROR] {err}")
    for bucket_name, label in (
        ("P0_hw_critical", "P0 硬件红线"),
        ("P1_semantic", "P1 语义缺陷"),
        ("P2_habits", "P2 命名与习惯"),
        ("P3_style", "P3 残余排版"),
    ):
        items = report["findings"][bucket_name]
        if not items:
            continue
        print(f"\n== {label} ({len(items)}) ==")
        for item in items[:30]:
            hint = f"  [{item['pattern_hint']}]" if item.get("pattern_hint") else ""
            tidy_tag = " [tidy]" if item.get("auto_tidyable") else ""
            print(f"  {item['path']}:{item['line']} [{item['rule_id']}]{tidy_tag} {item['reason']}{hint}")
        if len(items) > 30:
            print(f"  ... 其余 {len(items) - 30} 条已省略，传 --json 查看全量明细。")
    if report["core_incomplete"]:
        print(f"\n== core 待确认/未解析 ({len(report['core_incomplete'])}) ==")
        for item in report["core_incomplete"][:20]:
            print(f"  {item['path']}:{item['line']} [{item['rule_id']}:{item['status']}] {item['reason']}")
    if report["semantic_unresolved"]:
        print(f"\n== 语义未解析 ({len(report['semantic_unresolved'])}) ==")
        for msg in report["semantic_unresolved"][:5]:
            print(f"  - {msg}")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="FSK FPGA 一条龙 RTL 闭环门禁（tidy + hw/core + habits + 自动 semantic）",
        allow_abbrev=False,
    )
    parser.add_argument("target", nargs="?", type=Path, help="目标 RTL 文件、模块目录或子系统目录（--changed 时可省略）")
    parser.add_argument("--root", type=Path, help="工程根目录")
    parser.add_argument("--fix", action="store_true", help="检查前先运行 tidy --apply 自动修正机械格式")
    parser.add_argument("--changed", action="store_true", help="仅整理与检查 Git 工作区中新增或修改的自有 RTL 文件")
    parser.add_argument("--no-semantic", action="store_true", help="跳过可选 pyslang 语义检查")
    parser.add_argument("--quick", action="store_true", help="语义检查使用 --quick 快速单轮模式")
    parser.add_argument("--json", action="store_true", help="输出结构化 UTF-8 JSON")
    args = parser.parse_args(argv)
    if args.target is None and not args.changed:
        parser.error("请指定目标路径，或传入 --changed 仅检查 Git 改动文件。")
    report = run_gate(
        args.target,
        root=args.root,
        do_fix=args.fix,
        changed=args.changed,
        no_semantic=args.no_semantic,
        quick=args.quick,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _render_text(report)
    if report["passed"]:
        return 0
    return 2 if report["checked_files"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
