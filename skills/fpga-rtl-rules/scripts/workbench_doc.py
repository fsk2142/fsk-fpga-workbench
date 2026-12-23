"""Controlled document generators and updaters for module & board docs."""

import argparse
from datetime import date
import json
from pathlib import Path
import re
import subprocess
import sys

from fsk_wb import CHECK, python_command
from workbench_hygiene import compute_rtl_sha256, load_manifest


def _extract_util_metric(text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        pattern = re.compile(rf"\|\s*{re.escape(label)}\s*\|\s*(\d+(?:\.\d+)?)\s*\|")
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def parse_utilization_report(path: Path):
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return {
        "lut": _extract_util_metric(text, ("Slice LUTs*", "Slice LUTs", "CLB LUTs*", "CLB LUTs")) or "-",
        "ff": _extract_util_metric(text, ("Slice Registers", "CLB Registers")) or "-",
        "latch": _extract_util_metric(text, ("Register as Latch",)) or "-",
        "bram": _extract_util_metric(text, ("Block RAM Tile",)) or "-",
        "dsp": _extract_util_metric(text, ("DSPs", "DSP")) or "-",
    }


def parse_timing_report(path: Path):
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    match = re.search(
        r"Design Timing Summary.*?[-]+\s*\n\s*([-+]?\d+(?:\.\d+)?|NA)\s+"
        r"([-+]?\d+(?:\.\d+)?|NA)\s+(\d+|NA)\s+(\d+|NA)\s+"
        r"([-+]?\d+(?:\.\d+)?|NA)\s+([-+]?\d+(?:\.\d+)?|NA)\s+(\d+|NA)\s+(\d+|NA)"
        r"(?:\s+([-+]?\d+(?:\.\d+)?|NA)\s+([-+]?\d+(?:\.\d+)?|NA)\s+(\d+|NA)\s+(\d+|NA))?",
        text,
        re.DOTALL,
    )
    if not match:
        return None
    wns, tns, s_fail, s_tot, whs, ths, h_fail, h_tot, wpws, tpws, pw_fail, pw_tot = match.groups()
    levels = re.findall(r"Logic Levels:\s*(\d+)", text)
    max_levels = str(max(map(int, levels))) if levels else "-"
    return {
        "wns": wns,
        "tns": tns,
        "setup_fail": s_fail,
        "setup_tot": s_tot,
        "whs": whs,
        "ths": ths,
        "hold_fail": h_fail,
        "hold_tot": h_tot,
        "wpws": wpws or "-",
        "tpws": tpws or "-",
        "pw_fail": pw_fail or "0",
        "pw_tot": pw_tot or "-",
        "levels": max_levels,
    }


def parse_synth_log_counts(path: Path):
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    matches = re.findall(
        r"(\d+)\s+Warnings?,\s*(\d+)\s+Critical Warnings?\s+and\s+(\d+)\s+Errors?\s+encountered",
        text,
        re.IGNORECASE,
    )
    if not matches:
        return None
    warn, cw, err = matches[-1]
    return {"warnings": warn, "critical_warnings": cw, "errors": err}


def parse_drc_report(path: Path):
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    counts = {"error": 0, "critical": 0, "warning": 0, "advisory": 0}
    for sev, cnt in re.findall(
        r"^\|\s*[A-Z0-9_-]+\s*\|\s*(Error|Critical Warning|Warning|Advisory)\s*\|[^|]+\|\s*(\d+)\s*\|$",
        text,
        re.MULTILINE | re.IGNORECASE,
    ):
        key = sev.strip().lower()
        n = int(cnt)
        if key == "error":
            counts["error"] += n
        elif key == "critical warning":
            counts["critical"] += n
        elif key == "warning":
            counts["warning"] += n
        elif key == "advisory":
            counts["advisory"] += n
    return counts


_OOC_BLOCKING_IDS = frozenset({
    "LUTLP-1", "TIMING-14", "TIMING-17", "TIMING-20", "TIMING-23", "TIMING-24", "TIMING-27", "TIMING-47",
    "CDC-1", "CDC-4", "CDC-7", "CDC-10", "CDC-11", "CDC-12", "CDC-13",
    "REQP-1839", "REQP-1840",
})
_OOC_ADVISORY_IDS = frozenset({
    "CDC-6", "SYNTH-6", "SYNTH-11", "SYNTH-12", "SYNTH-13",
    "DPIP-1", "DPOP-1", "DPOP-2", "PDRC-153", "ULMTCS-1",
})
_OOC_CRITICAL_IDS = _OOC_BLOCKING_IDS | _OOC_ADVISORY_IDS


def parse_ooc_audit_findings(reports_dir: Path, log_path: Path | None) -> dict:
    """非破坏性解析增强 OOC 审计报告及 run_synth.log 中的硬核流水退化告警。"""
    summary_parts: list[str] = []
    alerts: list[str] = []
    detail: dict = {
        "max_logic_level": None,
        "unique_control_sets": None,
        "uram_no_pipe": 0,
        "bram_no_oreg": 0,
        "dsp_no_mreg_or_preg": 0,
        "xpm_missing_count": 0,
        "has_raw_error_line": False,
        "blocking_rule_hits": {},
        "critical_rule_hits": {},
    }

    # 1. rda_logic_levels.json (report_design_analysis -logic_level_distribution -json)
    rda_json = reports_dir / "rda_logic_levels.json"
    if rda_json.is_file():
        try:
            payload = json.loads(rda_json.read_text(encoding="utf-8-sig"))
            max_lvl = None
            def _scan_levels(obj):
                nonlocal max_lvl
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if isinstance(k, str) and re.fullmatch(r"\d+", k.strip()):
                            try:
                                cnt = int(v)
                            except (TypeError, ValueError):
                                cnt = 0
                            if cnt > 0:
                                lvl = int(k.strip())
                                max_lvl = lvl if max_lvl is None else max(max_lvl, lvl)
                        elif isinstance(k, str) and re.fullmatch(r"(\d+)\s*-\s*(\d+)", k.strip()):
                            m_rng = re.fullmatch(r"(\d+)\s*-\s*(\d+)", k.strip())
                            try:
                                cnt = int(v)
                            except (TypeError, ValueError):
                                cnt = 0
                            if cnt > 0 and m_rng:
                                lvl = int(m_rng.group(2))
                                max_lvl = lvl if max_lvl is None else max(max_lvl, lvl)
                        else:
                            _scan_levels(v)
                elif isinstance(obj, list):
                    for item in obj:
                        _scan_levels(item)
            _scan_levels(payload)
            if max_lvl is not None:
                detail["max_logic_level"] = max_lvl
                summary_parts.append(f"最大逻辑级数分布上限 {max_lvl} 级（[rda_logic_levels.json](reports/rda_logic_levels.json)）")
        except (OSError, ValueError):
            pass

    # 2. control_sets.rpt
    cs_path = reports_dir / "control_sets.rpt"
    if cs_path.is_file():
        cs_text = cs_path.read_text(encoding="utf-8-sig", errors="replace")
        m_cs = re.search(r"Number of unique control sets:\s*(\d+)", cs_text, re.I)
        if m_cs:
            detail["unique_control_sets"] = int(m_cs.group(1))
            summary_parts.append(f"唯一控制集 {m_cs.group(1)} 个（[control_sets.rpt](reports/control_sets.rpt)）")

    # 3. methodology.rpt & drc.rpt critical rule IDs
    for rpt_name in ("methodology.rpt", "drc.rpt"):
        rpt_path = reports_dir / rpt_name
        if not rpt_path.is_file():
            continue
        rpt_text = rpt_path.read_text(encoding="utf-8-sig", errors="replace")
        for rule_id, cnt in re.findall(
            r"^\|\s*([A-Z]+-\d+)\s*\|\s*(?:Error|Critical Warning|Warning)\s*\|[^|]+\|\s*(\d+)\s*\|$",
            rpt_text,
            re.M | re.I,
        ):
            rid = rule_id.upper()
            n = int(cnt)
            if rid in _OOC_CRITICAL_IDS and n > 0:
                detail["critical_rule_hits"][rid] = detail["critical_rule_hits"].get(rid, 0) + n
                if rid in _OOC_BLOCKING_IDS:
                    detail["blocking_rule_hits"][rid] = detail["blocking_rule_hits"].get(rid, 0) + n
    if detail["blocking_rule_hits"]:
        blk_str = ", ".join(f"`{k}`×{v}" for k, v in sorted(detail["blocking_rule_hits"].items()))
        summary_parts.append(f"阻断级 Methodology/DRC 违例（判 FAIL）：{blk_str}")
        alerts.append(f"阻断级违例 {blk_str}")
    advisory_hits = {k: v for k, v in detail["critical_rule_hits"].items() if k not in _OOC_BLOCKING_IDS}
    if advisory_hits:
        adv_str = ", ".join(f"`{k}`×{v}" for k, v in sorted(advisory_hits.items()))
        summary_parts.append(f"Methodology/DRC 告警命中：{adv_str}")
        alerts.append(f"Methodology/DRC 告警 {adv_str}")

    # 4. run_synth.log hidden hard-block pipeline degradation ([Synth 8-6057]/[Synth 8-7052]/DSP MREG=0|PREG=0)
    if log_path is not None and log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8-sig", errors="replace")
        detail["has_raw_error_line"] = bool(re.search(r"^\s*ERROR:", log_text, re.M))
        uram_cnt = len(re.findall(r"\[Synth 8-6057\]", log_text))
        bram_cnt = len(re.findall(r"\[Synth 8-7052\]", log_text))
        dsp_no_pipe = 0
        in_dsp_table = False
        for ln in log_text.splitlines():
            if "DSP: Preliminary Mapping Report" in ln:
                in_dsp_table = True
                continue
            if in_dsp_table:
                if ln.startswith("Report ") or (ln.strip() and not ln.startswith(("|", "+", "-"))):
                    in_dsp_table = False
                    continue
                if ln.startswith("|"):
                    cells = [c.strip() for c in ln.strip("|").split("|")]
                    # Columns: Module Name | Mapping | A Size | B Size | C Size | D Size | P Size | AREG | BREG | CREG | DREG | ADREG | MREG | PREG
                    if len(cells) >= 14 and cells[12].isdigit() and cells[13].isdigit():
                        if cells[12] == "0" or cells[13] == "0":
                            dsp_no_pipe += 1
        detail["uram_no_pipe"] = uram_cnt
        detail["bram_no_oreg"] = bram_cnt
        detail["dsp_no_mreg_or_preg"] = dsp_no_pipe
        xpm_missing_cnt = len(re.findall(r"\[Synth 8-439\][^\n]*\bxpm_[a-z0-9_]+\b", log_text, re.I))
        detail["xpm_missing_count"] = xpm_missing_cnt
        if xpm_missing_cnt:
            alerts.append(
                f"[Synth 8-439] XPM 未识别（判 FAIL，请确认 `auto_detect_xpm` 与工具库配置）×{xpm_missing_cnt}"
            )
            summary_parts.append(
                f"[Synth 8-439] XPM 未识别（判 FAIL，请确认 `auto_detect_xpm` 与工具库配置）×{xpm_missing_cnt}"
            )
        elif detail["has_raw_error_line"] and parse_synth_log_counts(log_path) is None:
            alerts.append("综合日志检测到未完成汇总前的 `ERROR:` 错误行（判 FAIL）")
            summary_parts.append("综合日志检测到未完成汇总前的 `ERROR:` 错误行（判 FAIL）")
        if uram_cnt:
            alerts.append(f"[Synth 8-6057] URAM 无流水×{uram_cnt}")
        if bram_cnt:
            alerts.append(f"[Synth 8-7052] BRAM 未吸收输出寄存器×{bram_cnt}")
        if dsp_no_pipe:
            alerts.append(f"DSP48 映射 MREG=0 或 PREG=0×{dsp_no_pipe}")
        if uram_cnt or bram_cnt or dsp_no_pipe:
            summary_parts.append(
                f"硬核流水日志扫描：URAM无流水 `{uram_cnt}` / BRAM缺OREG `{bram_cnt}` / DSP缺MREG|PREG `{dsp_no_pipe}`"
            )

    detail["summary_parts"] = summary_parts
    detail["alerts"] = alerts
    detail["has_any"] = bool(summary_parts)
    return detail


def _clock_desc(module: Path, manifest: dict | None) -> str:
    clocks = (manifest or {}).get("clocks")
    if isinstance(clocks, dict) and clocks:
        return "、".join(f"`{k}` ({v} ns)" for k, v in clocks.items())
    if (manifest or {}).get("is_package"):
        return "无（纯 SystemVerilog 包，综合包装仅作语法/可综合检查）"
    return "按模块 XDC 约束"


def cmd_update_synth(args) -> int:
    module = args.module.resolve(strict=True)
    manifest = load_manifest(module) or {}
    reports_dir = module / "synth/reports"
    util_path = reports_dir / "utilization.rpt"
    tim_path = reports_dir / "timing_summary.rpt"
    cdc_path = reports_dir / "cdc.rpt"

    util = parse_utilization_report(util_path)
    timing = parse_timing_report(tim_path)
    rtl_hash = compute_rtl_sha256(module / "rtl", short=True)
    part = args.part or manifest.get("part") or "未声明"
    top = manifest.get("top") or module.name
    run_date = args.date or date.today().isoformat()
    tool = args.tool or "Vivado 2025.2"
    clocks = args.clocks or _clock_desc(module, manifest)

    log_path = getattr(args, "log", None) or (module.parent / "build" / module.name / "synth/run_synth.log")
    log_counts = parse_synth_log_counts(log_path)
    ooc_audit = parse_ooc_audit_findings(reports_dir, log_path)
    if ooc_audit["alerts"]:
        print(f"[WARN] OOC 左移审计发现需核查项: {'; '.join(ooc_audit['alerts'])}", file=sys.stderr)

    out_path = module / "synth/synth.md"
    preserved_synth = _extract_tail_sections(out_path, ("## 3. CDC 与告警说明", "## 4. 阶段限制"))

    is_pkg = bool(manifest.get("is_package"))
    if util_path.is_file():
        rtl_dir = module / "rtl"
        latest_rtl = max((p.stat().st_mtime_ns for p in rtl_dir.rglob("*") if p.is_file()), default=0) if rtl_dir.is_dir() else 0
        if latest_rtl and util_path.stat().st_mtime_ns < latest_rtl:
            print(f"[WARN] {util_path} 早于 RTL 修改时间，请重新运行 synth/run_synth.ps1。", file=sys.stderr)
        cmd_match = re.search(r"^\|\s*Command\s*:\s*report_utilization\s+-file\s+(.+)$", util_path.read_text(encoding="utf-8-sig", errors="replace"), re.M)
        if cmd_match:
            cmd_target = cmd_match.group(1).strip().replace("\\", "/")
            expected_prefix = str((module / "synth/reports").resolve()).replace("\\", "/")
            if not cmd_target.lower().startswith(expected_prefix.lower()):
                print(f"[WARN] {util_path} Command 路径指向当前模块之外: {cmd_target}", file=sys.stderr)

    has_log_err = (
        bool(log_counts and int(log_counts["errors"]) > 0)
        or (log_counts is None and bool(ooc_audit.get("has_raw_error_line")))
    )
    has_ooc_block = bool(ooc_audit["blocking_rule_hits"]) or bool(ooc_audit.get("xpm_missing_count"))
    if util is None or (timing is None and not is_pkg):
        err_cnt = log_counts["errors"] if log_counts else "-"
        cw_cnt = log_counts["critical_warnings"] if log_counts else "-"
        warn_cnt = log_counts["warnings"] if log_counts else "-"
        if has_log_err or has_ooc_block:
            status = "FAIL"
            res_val = "-"
            tim_val = "-"
            gate_val = f"`{err_cnt} / {cw_cnt} / {warn_cnt} / -`"
        else:
            status = "未运行"
            res_val = "未运行"
            tim_val = "未运行"
            gate_val = "未运行"
    elif is_pkg and timing is None:
        err_cnt = log_counts["errors"] if log_counts else "-"
        cw_cnt = log_counts["critical_warnings"] if log_counts else "-"
        warn_cnt = log_counts["warnings"] if log_counts else "-"
        status = "PASS" if (not has_log_err and not has_ooc_block) else "FAIL"
        res_val = f"`{util['lut']} / {util['ff']} / {util['latch']} / {util['bram']} / {util['dsp']}`"
        tim_val = "-"
        gate_val = f"`{err_cnt} / {cw_cnt} / {warn_cnt} / -`"
    else:
        fail_total = 0
        for key in ("setup_fail", "hold_fail", "pw_fail"):
            if timing[key].isdigit():
                fail_total += int(timing[key])
        err_cnt = log_counts["errors"] if log_counts else "-"
        cw_cnt = log_counts["critical_warnings"] if log_counts else "-"
        warn_cnt = log_counts["warnings"] if log_counts else "-"
        status = "PASS" if (fail_total == 0 and not has_log_err and not has_ooc_block) else "FAIL"
        res_val = f"`{util['lut']} / {util['ff']} / {util['latch']} / {util['bram']} / {util['dsp']}`"
        tim_val = (
            f"`{timing['wns']} / {timing['tns']} / {timing['whs']} / {timing['ths']} / "
            f"{timing['wpws']} / {timing['levels']}`"
        )
        gate_val = f"`{err_cnt} / {cw_cnt} / {warn_cnt} / {fail_total} ({timing['setup_tot']})`"

    existing_sec3 = preserved_synth.get("## 3. CDC 与告警说明", "")
    existing_body = re.sub(r"^## 3\. CDC 与告警说明\s*", "", existing_sec3).strip()
    if existing_body and not any(ph in existing_body for ph in ("未运行", "待运行", "待补充")):
        cleaned_body = re.sub(r"(?:\r?\n)*-\s*\*\*OOC 左移审计\*\*：[^\n]*", "", existing_body).strip()
        sec3_block = f"## 3. CDC 与告警说明\n\n{cleaned_body}"
    else:
        if cdc_path.is_file():
            cdc_note = "多时钟域模块，详见 [cdc.rpt](reports/cdc.rpt)。"
        elif isinstance(manifest.get("clocks"), dict) and len(manifest["clocks"]) > 1:
            cdc_note = "多时钟域模块，需执行 `synth/report_cdc.tcl` 并补充说明。"
        elif is_pkg:
            cdc_note = "纯 SystemVerilog 包，无跨时钟域路径。"
        else:
            cdc_note = "单时钟域，无跨时钟域路径。"
        sec3_block = f"## 3. CDC 与告警说明\n\n{cdc_note}"
    if ooc_audit["summary_parts"]:
        sec3_block += "\n\n- **OOC 左移审计**：" + "；".join(ooc_audit["summary_parts"]) + "。"

    util_link = "[utilization.rpt](reports/utilization.rpt)" if (reports_dir / "utilization.rpt").is_file() else "-"
    tim_link = "[timing_summary.rpt](reports/timing_summary.rpt)" if (reports_dir / "timing_summary.rpt").is_file() else "-"

    content = (
        f"# {module.name} — OOC 综合与时序报告\n\n"
        f"- **结论**：{status} ｜ **日期**：{run_date} ｜ **工具**：{tool} ｜ `rtl_sha256: {rtl_hash}`\n"
        f"- **器件**：`{part}` ｜ **顶层**：`{top}` ｜ **时钟约束**：{clocks}\n\n"
        "## 1. 复现命令\n\n"
        "```powershell\n"
        "pwsh -NoProfile -File synth/run_synth.ps1\n"
        "```\n\n"
        "## 2. 资源与时序汇总\n\n"
        "| 类别 | 指标 | 实测值 | 原始报告 |\n"
        "| --- | --- | --- | --- |\n"
        f"| 资源 | LUT / FF / Latch / BRAM / DSP | {res_val} | {util_link} |\n"
        f"| 时序 | WNS / TNS / WHS / THS / WPWS / 逻辑级数 | {tim_val} | {tim_link} |\n"
        f"| 门禁 | Error / Critical Warning / Warning / Failing Endpoints | {gate_val} | - |\n\n"
        f"{sec3_block}\n\n"
        "## 4. 阶段限制\n\n"
        "- 当前数据为独立 OOC 综合后估算，不含器件管脚约束、外部 I/O 延迟及布局布线结果。\n"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8", newline="\n")
    print(f"Updated {out_path}")
    return 0


def cmd_update_impl(args) -> int:
    board = args.board.resolve(strict=True)
    manifest = load_manifest(board) or {}
    reports_dir = board / "doc/reports"
    util_path = reports_dir / "utilization_impl.rpt"
    tim_path = reports_dir / "timing_summary_impl.rpt"
    drc_path = reports_dir / "drc_impl.rpt"
    clk_int_path = reports_dir / "clock_interaction_impl.rpt"
    chk_tim_path = reports_dir / "check_timing_impl.rpt"

    util = parse_utilization_report(util_path)
    timing = parse_timing_report(tim_path)
    drc = parse_drc_report(drc_path)
    rtl_hash = compute_rtl_sha256(board / "rtl", short=True)
    part = args.part or manifest.get("part") or "未声明"
    top = manifest.get("top") or board.name
    run_date = args.date or date.today().isoformat()
    tool = args.tool or "Vivado 2025.2"
    clocks = args.clocks or _clock_desc(board, manifest)

    out_path = board / "doc/impl.md"
    preserved = _extract_tail_sections(out_path, ("## 3. 交付产物",))

    if util is None or timing is None:
        status = "未运行"
        res_val = "未运行"
        tim_val = "未运行"
        chk_val = "未运行"
    else:
        fail_total = 0
        for key in ("setup_fail", "hold_fail", "pw_fail"):
            if timing[key].isdigit():
                fail_total += int(timing[key])
        drc_err = drc["error"] if drc else 0
        status = "PASS" if (fail_total == 0 and drc_err == 0) else "FAIL"
        res_val = f"`{util['lut']} / {util['ff']} / {util['latch']} / {util['bram']} / {util['dsp']}`"
        tim_val = f"`{timing['wns']} / {timing['tns']} / {timing['whs']} / {timing['ths']} / {timing['wpws']}`"
        if drc:
            chk_val = f"`{drc['error']} / {drc['critical']} / {drc['warning']}`"
        else:
            chk_val = "`- / - / -`"

    util_link = "[utilization_impl.rpt](reports/utilization_impl.rpt)" if util_path.is_file() else "-"
    tim_link = "[timing_summary_impl.rpt](reports/timing_summary_impl.rpt)" if tim_path.is_file() else "-"
    chk_links = []
    if drc_path.is_file():
        chk_links.append("[drc_impl.rpt](reports/drc_impl.rpt)")
    if clk_int_path.is_file():
        chk_links.append("[clock_interaction_impl.rpt](reports/clock_interaction_impl.rpt)")
    if chk_tim_path.is_file():
        chk_links.append("[check_timing_impl.rpt](reports/check_timing_impl.rpt)")
    chk_link_str = " · ".join(chk_links) if chk_links else "-"

    sec3 = preserved.get(
        "## 3. 交付产物",
        f"## 3. 交付产物\n\n- 比特流：`bit/{top}.bit`\n- 调试探针：`bit/{top}.ltx`",
    )

    content = (
        f"# {board.name} — 板级综合与实现基线\n\n"
        f"- **结论**：{status} ｜ **日期**：{run_date} ｜ **工具**：{tool} ｜ `rtl_sha256: {rtl_hash}`\n"
        f"- **器件**：`{part}` ｜ **顶层**：`{top}` ｜ **主时钟**：{clocks}\n\n"
        "## 1. 复现命令\n\n"
        "```powershell\n"
        "pwsh -NoProfile -File prj/run_vivado.ps1 -Step create\n"
        "pwsh -NoProfile -File prj/run_vivado.ps1 -Step bit\n"
        "```\n\n"
        "## 2. 资源与布线后时序汇总\n\n"
        "| 类别 | 指标 | 实测值 | 原始报告 |\n"
        "| --- | --- | --- | --- |\n"
        f"| 资源 | LUT / FF / Latch / BRAM / DSP | {res_val} | {util_link} |\n"
        f"| 时序 | WNS / TNS / WHS / THS / WPWS | {tim_val} | {tim_link} |\n"
        f"| 检查 | DRC (Error / Critical / Warning) / 时钟交互 / check_timing | {chk_val} | {chk_link_str} |\n\n"
        f"{sec3}\n"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8", newline="\n")
    print(f"Updated {out_path}")
    return 0


def _extract_tail_sections(md_path: Path, markers: tuple[str, ...]):
    if not md_path.is_file():
        return {}
    text = md_path.read_text(encoding="utf-8-sig", errors="replace")
    result = {}
    for idx, marker in enumerate(markers):
        pos = text.find(marker)
        if pos < 0:
            continue
        end = len(text)
        for nxt in markers[idx + 1 :]:
            npos = text.find(nxt, pos + len(marker))
            if npos >= 0:
                end = min(end, npos)
        result[marker] = text[pos:end].strip()
    return result


def cmd_update_verif(args) -> int:
    module = args.module.resolve(strict=True)
    summary_path = args.summary
    if summary_path is None:
        summary_path = module.parent / "build" / module.name / "verif/summary.json"
    rtl_hash = compute_rtl_sha256(module / "rtl", short=True)
    verif_md = module / "verif/verif.md"
    preserved = _extract_tail_sections(verif_md, ("## 4. 关键验证场景", "## 5. 验证边界与未覆盖项"))

    if summary_path.is_file():
        try:
            data = json.loads(summary_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{summary_path} 不是有效的 JSON 文件: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{summary_path} 根节点不是 JSON 对象，无法解析仿真结果。")
        status = data.get("status", "PASS")
        run_date = data.get("date", date.today().isoformat())
        tool = data.get("tool", "QuestaSim 2024.1 / vcover 2024.02")
        benches = data.get("benches", [])
        if not isinstance(benches, list) or any(not isinstance(b, dict) for b in benches):
            raise ValueError(f"{summary_path} 的 benches 字段必须为对象数组。")
        func_cov = data.get("functional_coverage", "-")
        code_cov = data.get("structural_coverage", "-")
    else:
        status = "未运行"
        run_date = date.today().isoformat()
        tool = "QuestaSim"
        benches = [
            {"name": f"tb_{module.name}", "status": "未运行", "checks": "-", "errors": "-", "warnings": "-"},
            {"name": f"tb_{module.name}_cov", "status": "未运行", "checks": "-", "errors": "-", "warnings": "-"},
        ]
        func_cov = "未运行"
        code_cov = "未运行"

    rows = []
    for b in benches:
        rows.append(
            f"| `{b.get('name', '-')}` | {b.get('status', '-')} | {b.get('checks', '-')} | "
            f"{b.get('errors', '-')} | {b.get('warnings', '-')} |"
        )
    bench_table = "\n".join(rows) if rows else "| - | 未运行 | - | - | - |"

    sec4 = preserved.get(
        "## 4. 关键验证场景",
        "## 4. 关键验证场景\n\n| 通路 / 场景 | 核心验收点 |\n| --- | --- |\n| 主功能与边界 | 复位、正常传输、反压与错误恢复 |",
    )
    sec5 = preserved.get(
        "## 5. 验证边界与未覆盖项",
        "## 5. 验证边界与未覆盖项\n\n- 模块级独立仿真使用 BFM/模型端点，真实器件管脚与板级外设行为留待板级工程验证。",
    )

    content = (
        f"# {module.name} — 验证与覆盖率报告\n\n"
        f"- **结论**：{status} ｜ **日期**：{run_date} ｜ **工具**：{tool} ｜ `rtl_sha256: {rtl_hash}`\n\n"
        "## 1. 复现命令\n\n"
        "```powershell\n"
        "pwsh -NoProfile -File verif/run_all.ps1\n"
        "```\n\n"
        "产物（`work/`、日志、UCDB 与 `summary.json`）默认写入 `../build/"
        f"{module.name}/verif/`。\n\n"
        "## 2. 仿真结果\n\n"
        "| 顶层 TB | 结论 | 检查项数 / 向量 | Errors | Warnings |\n"
        "| --- | --- | --- | ---: | ---: |\n"
        f"{bench_table}\n\n"
        "## 3. 覆盖率汇总\n\n"
        f"- **功能覆盖**：{func_cov}\n"
        f"- **结构覆盖**：{code_cov}\n\n"
        f"{sec4}\n\n"
        f"{sec5}\n"
    )
    verif_md.parent.mkdir(parents=True, exist_ok=True)
    verif_md.write_text(content, encoding="utf-8", newline="\n")
    print(f"Updated {verif_md}")
    return 0


def _parse_verif_snapshot(verif_md: Path):
    if not verif_md.is_file():
        return "未运行", "未运行", "未运行", "QuestaSim"
    text = verif_md.read_text(encoding="utf-8-sig", errors="replace")
    if "未运行" in text.splitlines()[0:6]:
        return "未运行", "未运行", "未运行", "QuestaSim"
    m_st = re.search(r"\*\*结论\*\*：\s*([^\s｜]+)", text)
    status = m_st.group(1) if m_st else "documented"
    m_tool = re.search(r"\*\*工具\*\*：\s*([^｜\n]+)", text)
    tool = m_tool.group(1).strip() if m_tool else "QuestaSim"
    m_fc = re.search(r"\*\*功能覆盖\*\*：\s*(.+)", text)
    fc = m_fc.group(1).strip() if m_fc else "-"
    m_sc = re.search(r"\*\*结构覆盖\*\*：\s*(.+)", text)
    sc = m_sc.group(1).strip() if m_sc else "-"
    cov_summary = f"功能 {fc}" if sc == "-" else f"功能 {fc} · 结构 {sc}"
    return status, cov_summary, tool, status


def _parse_synth_snapshot(synth_md: Path):
    if not synth_md.is_file():
        return "未运行", "未运行", "Vivado"
    text = synth_md.read_text(encoding="utf-8-sig", errors="replace")
    m_st = re.search(r"\*\*结论\*\*：\s*([^\s｜]+)", text)
    status = m_st.group(1) if m_st else "documented"
    m_tool = re.search(r"\*\*工具\*\*：\s*([^｜\n]+)", text)
    tool = m_tool.group(1).strip() if m_tool else "Vivado"
    m_res = re.search(r"\|\s*资源\s*\|\s*[^|]+\|\s*([^|]+)\|", text)
    m_tim = re.search(r"\|\s*时序\s*\|\s*[^|]+\|\s*([^|]+)\|", text)
    res = m_res.group(1).strip().strip("`") if m_res else "-"
    tim = m_tim.group(1).strip().strip("`") if m_tim else "-"
    if status == "未运行":
        return "未运行", "未运行", tool
    res_parts = [p.strip() for p in res.split("/")]
    lut_str = res_parts[0] if len(res_parts) >= 1 and res_parts[0] else "-"
    ff_str = res_parts[1] if len(res_parts) >= 2 and res_parts[1] else "-"
    tim_parts = [p.strip() for p in tim.split("/")]
    wns_str = tim_parts[0] if len(tim_parts) >= 1 and tim_parts[0] else "-"
    return status, f"LUT/FF {lut_str}/{ff_str} · WNS {wns_str}", tool


def _run_rtl_profile(module: Path, profile: str) -> tuple[str, str]:
    proc = subprocess.run(
        python_command(CHECK, ("--profile", profile, "--root", module.parent, "--json", module / "rtl")),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if not proc.stdout.strip():
        return "未检查", "-"
    rep = json.loads(proc.stdout)
    files = [f for f in rep.get("files", []) if f.get("status") == "checked"]
    serious = sum(
        1
        for f in files
        for r in f.get("rules", [])
        for item in r.get("findings", [])
        if item.get("warning_level") == "serious"
    )
    review = sum(
        1
        for f in files
        for r in f.get("rules", [])
        for item in r.get("findings", [])
        if item.get("status") in {"review", "unresolved"}
    )
    if serious:
        status = "FAIL"
    elif review:
        status = "待确认"
    else:
        status = "PASS"
    return status, f"严重 {serious} / 待确认 {review}（{len(files)} 文件）"


def cmd_sync_lint(args) -> int:
    module = args.module.resolve(strict=True)
    manifest = load_manifest(module) or {}
    rtl_hash = compute_rtl_sha256(module / "rtl", short=True)
    core_status, core_metric = "未检查", "-"
    habits_status, habits_metric = "未检查", "-"
    if args.check and (module / "rtl").is_dir():
        core_status, core_metric = _run_rtl_profile(module, "core")
        habits_status, habits_metric = _run_rtl_profile(module, "habits")

    v_status, cov_summary, v_tool, _ = _parse_verif_snapshot(module / "verif/verif.md")
    s_status, s_metric, s_tool = _parse_synth_snapshot(module / "synth/synth.md")
    clocks = manifest.get("clocks") or {}
    if manifest.get("is_package"):
        cdc_status, cdc_metric = "N/A", "纯包无时钟"
    elif isinstance(clocks, dict) and len(clocks) > 1:
        cdc_status = "PASS" if (module / "synth/reports/cdc.rpt").is_file() else "待运行"
        cdc_metric = "见 cdc.rpt" if cdc_status == "PASS" else "多时钟需跑 report_cdc.tcl"
    else:
        cdc_status, cdc_metric = "N/A", "单时钟域"

    rtl_checks = (core_status, habits_status)
    overall = "PASS"
    if any(x == "FAIL" for x in (*rtl_checks, v_status, s_status)):
        overall = "FAIL"
    elif any(x not in {"PASS", "N/A"} for x in (*rtl_checks, v_status, s_status)):
        overall = "PARTIAL"
    if "未运行" in (v_status, s_status) or "未检查" in rtl_checks:
        overall = "PARTIAL"

    content = (
        f"# {module.name} — 质量快照\n\n"
        f"- **总结论**：{overall} ｜ **更新日期**：{date.today().isoformat()} ｜ `rtl_sha256: {rtl_hash}`\n\n"
        "| 检查项 | 结论 | 关键指标 | 工具 | 证据 |\n"
        "| --- | --- | --- | --- | --- |\n"
        f"| RTL 格式 (`core`) | {core_status} | {core_metric} | fsk_wb | [rtl/](../rtl/) |\n"
        f"| RTL 习惯 (`habits`) | {habits_status} | {habits_metric} | fsk_wb | [rtl/](../rtl/) |\n"
        f"| 功能仿真 | {v_status} | 双 TB 回归 | {v_tool} | [verif.md](../verif/verif.md) |\n"
        f"| 覆盖率 | {v_status} | {cov_summary} | vcover | [verif.md](../verif/verif.md) |\n"
        f"| OOC 综合与时序 | {s_status} | {s_metric} | {s_tool} | [synth.md](../synth/synth.md) |\n"
        f"| CDC 检查 | {cdc_status} | {cdc_metric} | {s_tool} | [synth.md](../synth/synth.md) |\n"
    )
    out = module / "spec/lint.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8", newline="\n")
    print(f"Updated {out}")
    return 0


def _target_doc(target: Path, filename: str) -> Path:
    manifest = load_manifest(target) or {}
    sub = "doc" if manifest.get("kind") == "board_prj" else "spec"
    return target / sub / filename


def cmd_add_change(args) -> int:
    target = args.target.resolve(strict=True)
    manifest = load_manifest(target) or {}
    is_board = manifest.get("kind") == "board_prj"
    path = (target / "README.md") if is_board else (target / "spec/spec.md")
    if not path.is_file():
        raise FileNotFoundError(f"未找到目标文档: {path}")
    text = path.read_text(encoding="utf-8-sig")
    row_date = args.date or date.today().isoformat()
    version = args.version or "v1.1"
    summary = args.summary or (f"{args.topic}（{args.reason}）" if args.topic and args.reason else args.topic or "-")
    row = f"| {version} | {row_date} | {summary} |"

    sec_heading = "## 3. 修订历史" if is_board else "## 8. 修订历史"
    if sec_heading not in text:
        if not text.endswith("\n"):
            text += "\n"
        text += f"\n{sec_heading}\n\n| 版本 | 日期 | 变更摘要 |\n| --- | --- | --- |\n{row}\n"
    else:
        if not text.endswith("\n"):
            text += "\n"
        text += f"{row}\n"

    if not is_board:
        text = re.sub(r"\*\*版本\*\*：`[^`]+`", f"**版本**：`{version}`", text, count=1)
        text = re.sub(r"\*\*更新日期\*\*：[0-9-]+", f"**更新日期**：{row_date}", text, count=1)

    path.write_text(text, encoding="utf-8", newline="\n")
    from workbench_hygiene import count_revision_rows
    if count_revision_rows(text) > 12:
        print(f"WARNING: {path} 修订历史已超过 12 条，建议保持精简。", file=sys.stderr)
    print(f"Appended revision {version} to {path}")
    return 0


def cmd_add_pitfall(args) -> int:
    target = args.target.resolve(strict=True)
    path = _target_doc(target, "pitfalls.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        path.write_text(f"# {target.name} — 踩坑与防复发备忘\n\n", encoding="utf-8", newline="\n")
    text = path.read_text(encoding="utf-8-sig")
    nums = [int(m) for m in re.findall(r"^### P(\d+)\.", text, re.MULTILINE)]
    next_id = max(nums, default=0) + 1
    entry = (
        f"### P{next_id}. {args.title}\n"
        f"- **现象**：{args.symptom}\n"
        f"- **根因**：{args.cause}\n"
        f"- **约束**：{args.rule}\n\n"
    )
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(entry)
    total_lines = len(path.read_text(encoding="utf-8").splitlines())
    if total_lines > 120:
        print(f"WARNING: {path} 已达 {total_lines} 行（建议 ≤120 行），请清理已失效条目。", file=sys.stderr)
    print(f"Appended P{next_id} to {path}")
    return 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="受控更新模块/板级标准文档")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_synth = sub.add_parser("update-synth", help="解析综合报告并覆写 synth/synth.md")
    p_synth.add_argument("module", type=Path)
    p_synth.add_argument("--part", default=None)
    p_synth.add_argument("--tool", default=None)
    p_synth.add_argument("--clocks", default=None)
    p_synth.add_argument("--date", default=None)
    p_synth.add_argument("--log", type=Path, default=None)

    p_impl = sub.add_parser("update-impl", help="解析板级实现报告并覆写 doc/impl.md")
    p_impl.add_argument("board", type=Path)
    p_impl.add_argument("--part", default=None)
    p_impl.add_argument("--tool", default=None)
    p_impl.add_argument("--clocks", default=None)
    p_impl.add_argument("--date", default=None)

    p_verif = sub.add_parser("update-verif", help="读取 summary.json 并覆写 verif/verif.md")
    p_verif.add_argument("module", type=Path)
    p_verif.add_argument("--summary", type=Path, default=None)

    p_lint = sub.add_parser("sync-lint", help="汇总质量快照并覆写 spec/lint.md")
    p_lint.add_argument("module", type=Path)
    p_lint.add_argument("--check", action="store_true", help="实时运行 core 与 habits 检查")

    p_chg = sub.add_parser("add-change", help="向 spec.md 第8节(或板级 README.md 第3节)追加精简修订历史")
    p_chg.add_argument("target", type=Path)
    p_chg.add_argument("--version", default="v1.1")
    p_chg.add_argument("--summary", default=None)
    p_chg.add_argument("--topic", default=None)
    p_chg.add_argument("--reason", default=None)
    p_chg.add_argument("--impact", default=None)
    p_chg.add_argument("--date", default=None)

    p_pit = sub.add_parser("add-pitfall", help="追加一条踩坑备忘到 pitfalls.md")
    p_pit.add_argument("target", type=Path)
    p_pit.add_argument("--title", required=True)
    p_pit.add_argument("--symptom", required=True)
    p_pit.add_argument("--cause", required=True)
    p_pit.add_argument("--rule", required=True)

    args = parser.parse_args(argv)
    dispatch = {
        "update-synth": cmd_update_synth,
        "update-impl": cmd_update_impl,
        "update-verif": cmd_update_verif,
        "sync-lint": cmd_sync_lint,
        "add-change": cmd_add_change,
        "add-pitfall": cmd_add_pitfall,
    }
    try:
        return dispatch[args.subcommand](args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
