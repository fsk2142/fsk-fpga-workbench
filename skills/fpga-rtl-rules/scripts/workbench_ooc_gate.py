"""Vivado 2025.2 OOC quantified gate helpers (standard library only).

This module implements the quantitative checks used by
``fsk_wb.py doc update-synth --ooc-gate``:

* dual-stage timing calibration (N_green / N_red + WNS window)
* joint Control Set assessment (6-level priority)
* high fanout report parsing (XML with text fallback)
* RDA complexity parsing (leaf instance activation)
* ``manifest.expected_resources`` checks

Every function is pure standard library and never imports pyslang.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


VERSAL_PREFIXES = (
    "xcvc", "xcvm", "xcvp", "xcvh", "xcve", "xcvr", "xcvs",
    "xqvc", "xqvm", "xqvp", "xqvh", "xqve", "xqvr", "xqvs",
)
USPLUS_PREFIXES = (
    "xcku", "xcvu", "xczu", "xcau",
    "xqku", "xqvu", "xqzu", "xqau",
)
SEVEN_SERIES_PREFIXES = ("xc7", "xa7", "xq7")

SPEED_FACTORS = {1: 1.18, 2: 1.00, 3: 0.90}

FAMILY_CALIBRATION = {
    "7series": {
        "t_fixed_impl": 0.80,
        "t_lvl_green": 0.58,
        "t_lvl_red": 0.52,
        "calibrated": True,
        "provisional": False,
    },
    "ultrascale_plus": {
        "t_fixed_impl": 0.55,
        "t_lvl_green": 0.39,
        "t_lvl_red": 0.34,
        "calibrated": True,
        "provisional": False,
    },
    "versal": {
        "t_fixed_impl": 0.50,
        "t_lvl_green": 0.33,
        "t_lvl_red": 0.28,
        "calibrated": False,
        "provisional": True,
    },
}

HIGH_FANOUT_WARN = 200
HIGH_FANOUT_HIGH = 1000
RDA_LEAF_ACTIVATION = 15000
LOW_LOAD_BEL_THRESHOLD = 8


def classify_device_family(part: str) -> tuple[str, int]:
    """Return ``(family, speed_grade)`` for a Vivado part string."""
    text = str(part or "").strip().lower()
    base = text.split()[0] if text else ""
    family = "7series"
    if base.startswith(VERSAL_PREFIXES):
        family = "versal"
    elif base.startswith(USPLUS_PREFIXES):
        family = "ultrascale_plus"
    elif base.startswith(SEVEN_SERIES_PREFIXES):
        family = "7series"
    speed = 2
    for token in base.split("-")[1:]:
        match = re.match(r"^([123])([a-z]*)$", token)
        if match:
            speed = int(match.group(1))
            break
    return family, speed


def _to_float(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if math.isnan(float(value)):
            return None
        return float(value)
    text = str(value).strip().strip("`")
    if not text or text.lower() in {"na", "n/a", "-", "none", "nan"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _to_int(value):
    number = _to_float(value)
    if number is None:
        return None
    try:
        return int(number)
    except (TypeError, ValueError, OverflowError):
        return None


def evaluate_timing_calibration(part, t_clk_ns, wns_ns, logic_levels) -> dict:
    """Evaluate the dual-stage timing calibration formula for one module."""
    family, speed_grade = classify_device_family(part)
    cfg = FAMILY_CALIBRATION[family]
    k_spd = SPEED_FACTORS[speed_grade]
    t_clk = _to_float(t_clk_ns)
    if t_clk is None or t_clk <= 0:
        t_clk = 8.0
    wns = _to_float(wns_ns)
    levels = _to_int(logic_levels)
    if levels is None:
        levels = 0
    n_green = max(
        1,
        int(math.floor((t_clk - cfg["t_fixed_impl"] * k_spd) / (cfg["t_lvl_green"] * k_spd))),
    )
    n_red = max(
        1,
        int(math.floor((t_clk - cfg["t_fixed_impl"] * k_spd) / (cfg["t_lvl_red"] * k_spd))),
    )
    wns_green = min(2.50, max(0.50, 0.20 * t_clk))
    wns_yellow = min(1.50, max(0.30, 0.12 * t_clk))
    reasons = []
    if wns is None:
        verdict = "WARN"
        reasons.append("缺少 WNS（无法完成时序量化校准）")
    elif wns < 0.0:
        verdict = "FAIL"
        reasons.append(f"WNS {wns:.3f} ns 为负")
    elif wns < 0.10 * t_clk and levels > n_red:
        verdict = "FAIL"
        reasons.append(
            f"WNS {wns:.3f} ns < {0.10 * t_clk:.3f} ns 且逻辑级数 {levels} > N_red {n_red}"
        )
    elif wns >= wns_green and levels <= n_green:
        verdict = "PASS"
    else:
        verdict = "WARN"
        if wns < wns_green:
            reasons.append(f"WNS {wns:.3f} ns < WNS_green {wns_green:.2f} ns")
        if levels > n_green:
            reasons.append(f"逻辑级数 {levels} > N_green {n_green}")
    return {
        "part": str(part or ""),
        "family": family,
        "speed_grade": speed_grade,
        "k_spd": k_spd,
        "t_clk_ns": t_clk,
        "wns_ns": wns,
        "logic_levels": levels,
        "t_fixed_impl": cfg["t_fixed_impl"],
        "t_lvl_green": cfg["t_lvl_green"],
        "t_lvl_red": cfg["t_lvl_red"],
        "n_green": n_green,
        "n_red": n_red,
        "wns_green": wns_green,
        "wns_yellow": wns_yellow,
        "calibrated": cfg["calibrated"],
        "provisional": cfg["provisional"],
        "verdict": verdict,
        "reasons": reasons,
    }


def evaluate_control_sets(part, total_ffs, device_sites, unique_cs, low_load_cs) -> dict:
    """Evaluate Control Set pressure using the 6-level priority formula."""
    family, speed_grade = classify_device_family(part)
    ffs = max(0, _to_int(total_ffs) or 0)
    sites = _to_float(device_sites) or 0.0
    unique = max(0, _to_int(unique_cs) or 0)
    low_load = max(0, _to_int(low_load_cs) or 0)
    if low_load > unique:
        low_load = unique
    avg_ff_cs = (ffs / unique) if unique > 0 else 0.0
    rho_low = (100.0 * low_load / unique) if unique > 0 else 0.0
    r_dev = (100.0 * unique / sites) if sites > 0 else 0.0
    exempt = False
    verdict = "PASS"
    reason = ""
    if r_dev >= 15.0:
        verdict = "FAIL"
        reason = f"控制集占器件容量 r_dev={r_dev:.2f}% >= 15.0%"
    elif ffs <= 0 and unique > 16:
        verdict = "WARN"
        exempt = False
        reason = "未能解析 FF 总数（total_ffs<=0），无法判定小规模豁免"
    elif ffs < 256 or unique <= 16:
        verdict = "PASS"
        exempt = True
        reason = "小规模设计豁免（FF<256 或唯一控制集<=16）"
    elif (
        (ffs >= 1024 and avg_ff_cs < 8.0 and rho_low > 60.0)
        or unique > max(32, 0.08 * ffs)
    ):
        verdict = "FAIL"
        if unique > max(32, 0.08 * ffs):
            reason = f"唯一控制集 {unique} > max(32, 0.08×FF={max(32, 0.08 * ffs):.1f})"
        else:
            reason = (
                f"FF {ffs} 且平均每控制集 FF {avg_ff_cs:.2f} < 8 且低负载控制集占比 {rho_low:.1f}% > 60%"
            )
    elif r_dev >= 7.5:
        verdict = "WARN"
        reason = f"控制集占器件容量 r_dev={r_dev:.2f}% >= 7.5%"
    elif (avg_ff_cs < 16.0 and rho_low > 50.0) or avg_ff_cs < 12.0:
        verdict = "WARN"
        if avg_ff_cs < 12.0:
            reason = f"平均每控制集 FF {avg_ff_cs:.2f} < 12.0"
        else:
            reason = f"平均每控制集 FF {avg_ff_cs:.2f} < 16 且低负载占比 {rho_low:.1f}% > 50%"
    else:
        verdict = "PASS"
        reason = "控制集压力在建议范围内"
    return {
        "part": str(part or ""),
        "family": family,
        "speed_grade": speed_grade,
        "total_ffs": ffs,
        "device_sites": sites,
        "unique_cs": unique,
        "low_load_cs": low_load,
        "unique_control_sets": unique,
        "low_load_control_sets": low_load,
        "avg_ff_cs": avg_ff_cs,
        "avg_ff_per_cs": avg_ff_cs,
        "rho_low": rho_low,
        "rho_low_pct": rho_low,
        "r_dev": r_dev,
        "r_dev_pct": r_dev,
        "exempt": exempt,
        "verdict": verdict,
        "reason": reason,
    }


_UTIL_ROW_RE = re.compile(r"^\|\s*([^|]+?)\s*\|(.*)$")


def _parse_utilization_text(text: str) -> dict:
    """Extract used/available numbers for registers and slices/LUTs."""
    used_ff = 0
    avail_luts = 0
    device_sites = 0
    for line in text.splitlines():
        match = _UTIL_ROW_RE.match(line.strip())
        if not match:
            continue
        label = re.sub(r"\*+$", "", match.group(1).strip())
        low = label.lower()
        rest = match.group(2)
        cells = [c.strip() for c in rest.split("|")]
        nums = []
        for cell in cells:
            cell = cell.replace(",", "")
            if re.fullmatch(r"\d+", cell):
                nums.append(int(cell))
        if not nums:
            continue
        if low in ("slice registers", "clb registers", "registers") or (
            "register" in low and used_ff == 0
        ):
            used_ff = nums[0]
        elif low in ("slice", "clb") or low.endswith(" slices"):
            device_sites = max(nums)
        elif low in ("slice luts", "clb luts", "slice luts (logic)", "clb luts (logic)"):
            avail_luts = max(nums)
    if device_sites <= 0 and avail_luts > 0:
        # 每个 Slice 含 4 个 LUT（7-Series/UltraScale+ 通用估算）
        device_sites = max(1, avail_luts // 4)
    return {
        "used_ff": used_ff,
        "avail_luts": avail_luts,
        "device_sites": device_sites,
    }


def _parse_control_sets_text(text: str) -> dict:
    unique_match = re.search(r"Number of unique control sets:\s*(\d+)", text, re.I)
    unique = int(unique_match.group(1)) if unique_match else None
    low_load = 0
    row_count = 0
    lines = text.splitlines()
    # 1) Detailed Control Set Information table with "Bel Load Count" header.
    bel_col = None
    slice_col = None
    for idx, line in enumerate(lines):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        lowered = [c.lower() for c in cells]
        if any("bel load count" in c for c in lowered):
            bel_col = next(i for i, c in enumerate(lowered) if "bel load count" in c)
            slice_col = next((i for i, c in enumerate(lowered) if "slice load count" in c), None)
            data_started = False
            for row_line in lines[idx + 1 :]:
                stripped = row_line.strip()
                if not stripped:
                    # 明细表开始后遇到空行即结束，避免后续无关管道表虚增行数/低负载数
                    if data_started:
                        break
                    continue
                if not stripped.startswith("|"):
                    if stripped.startswith(("+", "-", "=")):
                        continue
                    break
                row = [c.strip() for c in stripped.strip("|").split("|")]
                if len(row) <= bel_col:
                    continue
                if any("bel load count" in c.lower() for c in row):
                    continue
                bel = _to_int(row[bel_col].replace(",", ""))
                if bel is None:
                    continue
                row_count += 1
                data_started = True
                if bel <= LOW_LOAD_BEL_THRESHOLD:
                    low_load += 1
            break
    if unique is None:
        unique = row_count or 0
    if row_count > 0 and low_load == 0:
        # 没有统计到低负载时，若存在全部为低负载的明细表仍按阈值计算
        low_load = 0
    return {
        "unique_cs": unique,
        "low_load_cs": low_load,
        "row_count": row_count,
    }


def parse_control_sets_report(reports_dir, util_path, part) -> dict:
    """Parse ``control_sets.rpt`` + ``utilization.rpt`` and evaluate the gate."""
    reports_dir = Path(reports_dir)
    cs_path = reports_dir / "control_sets.rpt"
    util_path = Path(util_path) if util_path is not None else reports_dir / "utilization.rpt"
    if not cs_path.is_file():
        return {
            "available": False,
            "verdict": "SKIP",
            "reason": "缺少 control_sets.rpt",
            "part": str(part or ""),
            "unique_cs": 0,
            "unique_control_sets": 0,
            "low_load_cs": 0,
            "total_ffs": 0,
            "device_sites": 0,
            "exempt": False,
        }
    cs_text = cs_path.read_text(encoding="utf-8-sig", errors="replace")
    cs_info = _parse_control_sets_text(cs_text)
    util_info = {"used_ff": 0, "avail_luts": 0, "device_sites": 0}
    if util_path.is_file():
        util_info = _parse_utilization_text(
            util_path.read_text(encoding="utf-8-sig", errors="replace")
        )
    result = evaluate_control_sets(
        part,
        util_info["used_ff"],
        util_info["device_sites"],
        cs_info["unique_cs"],
        cs_info["low_load_cs"],
    )
    result.update({
        "available": True,
        "control_sets_report": str(cs_path),
        "utilization_report": str(util_path) if util_path.is_file() else None,
    })
    return result


def _local_name(tag: str) -> str:
    return str(tag or "").split("}")[-1].strip().lower()


def _xml_fields(elem) -> dict:
    fields = {}
    for key, value in elem.attrib.items():
        fields[_local_name(key)] = str(value).strip()
    for child in list(elem):
        name = _local_name(child.tag)
        if len(list(child)) == 0:
            text = (child.text or "").strip()
            if text and name not in fields:
                fields[name] = text
    return fields


_FANOUT_KEYS = (
    "fanout", "fanout_count", "total_fanout", "load_count", "loads",
    "number_of_loads", "net_fanout", "terminal_count", "sinks",
)
_NAME_KEYS = ("name", "net", "net_name", "netname", "signal", "signal_name", "full_name")


def _pick_number(fields: dict, keys) -> int | None:
    for key in keys:
        if key in fields:
            val = _to_int(str(fields[key]).replace(",", ""))
            if val is not None:
                return val
    return None


def _pick_name(fields: dict) -> str:
    for key in _NAME_KEYS:
        val = fields.get(key)
        if val:
            return str(val).strip()
    return ""


def _parse_xml_nets(path: Path) -> list[tuple[str, int]]:
    found: dict[str, int] = {}

    def record(name: str, fanout: int):
        if not name:
            return
        if name not in found or fanout > found[name]:
            found[name] = fanout

    try:
        root = ET.parse(str(path)).getroot()
    except Exception:
        return []
    elements = list(root.iter())
    # Strategy A: attribute / child-field rows.
    for elem in elements:
        fields = _xml_fields(elem)
        fanout = _pick_number(fields, _FANOUT_KEYS)
        name = _pick_name(fields)
        if fanout is not None and name:
            record(name, fanout)
    # Strategy B: header + data rows (table/tr/td, th/td, row/cell).
    for elem in elements:
        children = [c for c in list(elem) if len(list(c)) > 0]
        if len(children) < 2:
            continue
        row_tags = {_local_name(c.tag) for c in children}
        if len(row_tags) != 1:
            continue
        rows = []
        for child in children:
            cells = [((cell.text or "").strip()) for cell in list(child)]
            if cells:
                rows.append(cells)
        if len(rows) < 2:
            continue
        header = [c.strip().lower().replace(" ", "_") for c in rows[0]]
        if not any(k == h or k in h for h in header for k in _FANOUT_KEYS):
            continue
        fan_col = next(
            (i for i, h in enumerate(header)
             if any(k == h or k in h for k in _FANOUT_KEYS)),
            None,
        )
        name_col = next(
            (i for i, h in enumerate(header)
             if any(k == h or h.endswith(k) for k in _NAME_KEYS)),
            0,
        )
        if fan_col is None:
            continue
        for row in rows[1:]:
            if max(fan_col, name_col) >= len(row):
                continue
            fanout = _to_int(row[fan_col].replace(",", ""))
            if fanout is None:
                continue
            record(row[name_col], fanout)
    return sorted(found.items(), key=lambda item: (-item[1], item[0]))


_RPT_NET_RE = re.compile(
    r"^\|\s*([^|]+?)\s*\|\s*([\d,]+)\s*\|", re.M
)
_RPT_KEY_RE = re.compile(
    r"(?:net|signal|name)\s*[:=]\s*([^\s,;]+).*?(?:fanout|loads?)\s*[:=]\s*([\d,]+)",
    re.I,
)


def _parse_text_nets(path: Path) -> list[tuple[str, int]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    found: dict[str, int] = {}

    def record(name: str, fanout: int):
        name = name.strip()
        if not name:
            return
        if name not in found or fanout > found[name]:
            found[name] = fanout

    # 1) Pipe table with header containing Net / Fanout.
    for idx, line in enumerate(lines):
        if "|" not in line:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        lowered = [c.lower() for c in cells]
        if not any("fanout" in c or "load" in c for c in lowered):
            continue
        if not any("net" in c or "signal" in c or "name" in c for c in lowered):
            continue
        fan_col = next(i for i, c in enumerate(lowered) if "fanout" in c or "load" in c)
        name_col = next(
            (i for i, c in enumerate(lowered) if "net" in c or "signal" in c or "name" in c),
            0,
        )
        for row_line in lines[idx + 1 :]:
            stripped = row_line.strip()
            if not stripped.startswith("|"):
                if stripped and not stripped.startswith(("+", "-", "=")):
                    break
                continue
            row = [c.strip() for c in stripped.strip("|").split("|")]
            if max(fan_col, name_col) >= len(row):
                continue
            fanout = _to_int(row[fan_col].replace(",", ""))
            if fanout is None:
                continue
            record(row[name_col], fanout)
        break
    # 2) Key-value style lines.
    for match in _RPT_KEY_RE.finditer(text):
        fanout = _to_int(match.group(2).replace(",", ""))
        if fanout is not None:
            record(match.group(1), fanout)
    # 3) Two-column generic fallback: name + integer.
    if not found:
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith(("+", "-", "=", "#", "|")):
                continue
            match = re.match(
                r"^([A-Za-z_\\/][\w./\[\]\\$]*)\s+(\d+)(?:\s+.*)?$", stripped
            )
            if match:
                record(match.group(1), int(match.group(2)))
    return sorted(found.items(), key=lambda item: (-item[1], item[0]))


_CLK_RST_TOKEN_RE = re.compile(
    r"^(?:clk|clock|rst|reset|arst|areset|aresetn|srst|srstn|arstn|nrst|rstn|resetn)(?:_n|n|_?\d+)?$"
)


def _is_clock_or_reset(name: str) -> bool:
    low = str(name or "").lower()
    if not low:
        return False
    # Token/word-boundary matching only: raw substring checks wrongly matched
    # names such as "first_data" ("rst" substring) and "burst_en" ("rst").
    for token in re.split(r"[^a-z0-9]+", low):
        if token and _CLK_RST_TOKEN_RE.match(token):
            return True
    return False


def parse_high_fanout(reports_dir) -> dict:
    """Parse ``high_fanout.xml`` (preferred) or ``high_fanout.rpt``."""
    reports_dir = Path(reports_dir)
    xml_path = reports_dir / "high_fanout.xml"
    rpt_path = reports_dir / "high_fanout.rpt"
    source = None
    nets: list[tuple[str, int]] = []
    if xml_path.is_file():
        nets = _parse_xml_nets(xml_path)
        if nets:
            source = "xml"
    if not nets and rpt_path.is_file():
        nets = _parse_text_nets(rpt_path)
        if nets:
            source = "rpt"
    if source is None and not xml_path.is_file() and not rpt_path.is_file():
        return {
            "available": False,
            "source": None,
            "nets": [],
            "warn": [],
            "high": [],
            "warn_nets": [],
            "high_nets": [],
            "max_fanout": 0,
            "verdict": "SKIP",
            "reason": "缺少 high_fanout.xml / high_fanout.rpt",
        }
    net_list = []
    warn_list = []
    high_list = []
    max_fanout = 0
    for name, fanout in nets:
        excluded = _is_clock_or_reset(name)
        entry = {
            "name": name,
            "fanout": fanout,
            "excluded": excluded,
            "severity": "OK",
        }
        if not excluded:
            if fanout > max_fanout:
                max_fanout = fanout
            if fanout > HIGH_FANOUT_HIGH:
                entry["severity"] = "HIGH"
                high_list.append({"name": name, "fanout": fanout})
            elif fanout > HIGH_FANOUT_WARN:
                entry["severity"] = "WARN"
                warn_list.append({"name": name, "fanout": fanout})
        net_list.append(entry)
    if high_list:
        verdict = "FAIL"
    elif warn_list:
        verdict = "WARN"
    else:
        verdict = "PASS"
    return {
        "available": True,
        "source": source,
        "nets": net_list,
        "warn": warn_list,
        "high": high_list,
        "warn_nets": warn_list,
        "high_nets": high_list,
        "max_fanout": max_fanout,
        "verdict": verdict,
        "thresholds": {"warn": HIGH_FANOUT_WARN, "high": HIGH_FANOUT_HIGH},
        "reason": (
            f"HIGH 高扇出 net {len(high_list)} 条（>{HIGH_FANOUT_HIGH}）"
            if high_list
            else (
                f"WARN 高扇出 net {len(warn_list)} 条（>{HIGH_FANOUT_WARN}）"
                if warn_list
                else "无高扇出风险"
            )
        ),
    }


def parse_rda_complexity(reports_dir) -> dict:
    """Parse ``rda_complexity.rpt`` (Rent / Average Fanout gated by leaf count)."""
    path = Path(reports_dir) / "rda_complexity.rpt"
    if not path.is_file():
        return {
            "available": False,
            "leaf_instances": None,
            "rent_exponent": None,
            "average_fanout": None,
            "active": False,
            "verdict": "SKIP",
            "alerts": [],
            "reason": "缺少 rda_complexity.rpt",
        }
    text = path.read_text(encoding="utf-8-sig", errors="replace")

    def grab(label_re: str):
        match = re.search(label_re, text, re.I)
        if not match:
            return None
        value = match.group(1).replace(",", "")
        return _to_float(value)

    leaf = grab(r"Leaf\s+(?:Instance|Cell)s?(?:\s+Count)?\s*[:|]\s*([\d,]+)")
    if leaf is None:
        leaf = grab(r"Leaf\s+(?:Instance|Cell)s?\s+Count\s*[:|]?\s*([\d,]+)")
    if leaf is None:
        match = re.search(r"^\|\s*Leaf\s+(?:Instance|Cell)s?(?:\s+Count)?\s*\|\s*([\d,]+)\s*\|", text, re.I | re.M)
        if match:
            leaf = _to_float(match.group(1).replace(",", ""))
    rent = grab(r"Rent\s+Exponent\s*[:|]\s*([\d.]+)")
    if rent is None:
        match = re.search(r"^\|\s*Rent\s+Exponent\s*\|\s*([\d.]+)\s*\|", text, re.I | re.M)
        if match:
            rent = _to_float(match.group(1))
    avg_fanout = grab(r"Average\s+Fanout\s*[:|]\s*([\d.]+)")
    if avg_fanout is None:
        match = re.search(r"^\|\s*Average\s+Fanout\s*\|\s*([\d.]+)\s*\|", text, re.I | re.M)
        if match:
            avg_fanout = _to_float(match.group(1))
    leaf_int = int(leaf) if leaf is not None else None
    active = bool(leaf_int is not None and leaf_int > RDA_LEAF_ACTIVATION)
    alerts = []
    verdict = "PASS"
    if active:
        if rent is not None and rent > 0.85:
            verdict = "FAIL"
            alerts.append(f"Rent Exponent {rent:.2f} > 0.85（leaf={leaf_int}）")
        elif rent is not None and rent > 0.65:
            verdict = "WARN"
            alerts.append(f"Rent Exponent {rent:.2f} > 0.65（leaf={leaf_int}）")
        if avg_fanout is not None and avg_fanout > 4.0:
            if verdict == "PASS":
                verdict = "WARN"
            alerts.append(f"Average Fanout {avg_fanout:.2f} > 4.0（leaf={leaf_int}）")
    elif leaf_int is not None:
        verdict = "PASS"
    else:
        verdict = "SKIP"
    return {
        "available": True,
        "leaf_instances": leaf_int,
        "rent_exponent": rent,
        "average_fanout": avg_fanout,
        "active": active,
        "verdict": verdict,
        "alerts": alerts,
        "reason": (
            "；".join(alerts)
            if alerts
            else (
                f"leaf={leaf_int} <= {RDA_LEAF_ACTIVATION}，复杂度阈值未激活"
                if leaf_int is not None
                else "无法解析复杂度指标"
            )
        ),
    }


def evaluate_expected_resources(manifest, util) -> list[str]:
    """Check optional ``manifest.expected_resources`` minimums against ``util``."""
    manifest = manifest or {}
    util = util or {}
    expected = manifest.get("expected_resources")
    if not isinstance(expected, dict):
        return []
    violations: list[str] = []
    mapping = {
        "bram_min": "bram",
        "uram_min": "uram",
        "dsp_min": "dsp",
    }
    for key, util_key in mapping.items():
        if key not in expected or expected.get(key) is None:
            continue
        min_val = _to_float(expected.get(key))
        if min_val is None:
            continue
        actual_raw = util.get(util_key)
        actual = _to_float(actual_raw)
        resource = util_key.upper()
        if actual is None:
            violations.append(
                f"expected_resources.{key}={min_val:g} 未满足：{resource} 实测值缺失或不可解析（{actual_raw!r}）"
            )
        elif actual < min_val:
            violations.append(
                f"expected_resources.{key}={min_val:g} 未满足：{resource} 实测 {actual:g}"
            )
    return violations


def _parse_util_dict_from_report(path: Path) -> dict:
    if not path.is_file():
        return {"lut": "-", "ff": "-", "latch": "-", "bram": "-", "dsp": "-", "uram": "-"}
    text = path.read_text(encoding="utf-8-sig", errors="replace")

    def metric(labels):
        for label in labels:
            match = re.search(
                rf"\|\s*{re.escape(label)}\s*\|\s*(\d+(?:\.\d+)?)\s*\|", text
            )
            if match:
                return match.group(1)
        return "-"

    return {
        "lut": metric(("Slice LUTs*", "Slice LUTs", "CLB LUTs*", "CLB LUTs")),
        "ff": metric(("Slice Registers", "CLB Registers")),
        "latch": metric(("Register as Latch",)),
        "bram": metric(("Block RAM Tile",)),
        "dsp": metric(("DSPs", "DSP")),
        "uram": metric(("URAM", "URAM288")),
    }


def _parse_timing_dict_from_report(path: Path) -> dict | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    match = re.search(
        r"Design Timing Summary.*?[-]+\s*\n\s*([-+]?\d+(?:\.\d+)?|NA)\s+"
        r"([-+]?\d+(?:\.\d+)?|NA)\s+(\d+|NA)\s+(\d+|NA)\s+"
        r"([-+]?\d+(?:\.\d+)?|NA)\s+([-+]?\d+(?:\.\d+)?|NA)\s+(\d+|NA)\s+(\d+|NA)",
        text,
        re.DOTALL,
    )
    if not match:
        return None
    wns = match.group(1)
    levels = re.findall(r"Logic Levels:\s*(\d+)", text)
    max_levels = str(max(map(int, levels))) if levels else "-"
    return {"wns": wns, "levels": max_levels}


def _load_manifest(module_dir: Path) -> dict:
    path = module_dir / ".fpga-workbench.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _tightest_clock_ns(manifest: dict) -> float:
    clocks = manifest.get("clocks")
    periods = []
    if isinstance(clocks, dict):
        for value in clocks.values():
            num = _to_float(value)
            if num is not None and num > 0:
                periods.append(num)
    return min(periods) if periods else 8.0


def evaluate_module_ooc(
    module=None,
    reports_dir=None,
    manifest=None,
    timing=None,
    util=None,
    log_path=None,
    part=None,
    t_clk_ns=None,
) -> dict:
    """Aggregate all OOC quantified gates for one module.

    ``module`` may be the module directory; ``reports_dir`` defaults to
    ``<module>/synth/reports``.  ``timing`` / ``util`` accept the dicts
    returned by ``workbench_doc.parse_timing_report`` and
    ``workbench_doc.parse_utilization_report``.
    """
    module_dir = Path(module).resolve() if module is not None else None
    if reports_dir is None:
        if module_dir is not None:
            reports_dir = module_dir / "synth/reports"
        else:
            raise ValueError("evaluate_module_ooc 需要 module 或 reports_dir")
    reports_dir = Path(reports_dir)
    if manifest is None:
        manifest = _load_manifest(module_dir) if module_dir is not None else {}
    if part is None:
        part = manifest.get("part") or ""
    if t_clk_ns is None:
        t_clk_ns = _tightest_clock_ns(manifest)

    util_path = reports_dir / "utilization.rpt"
    tim_path = reports_dir / "timing_summary.rpt"
    if util is None:
        util = _parse_util_dict_from_report(util_path)
    if timing is None:
        timing = _parse_timing_dict_from_report(tim_path)

    # Timing calibration
    if timing:
        wns = timing.get("wns")
        levels = timing.get("levels")
        if levels in (None, "-", ""):
            rda_levels = 0
            rda_json = reports_dir / "rda_logic_levels.json"
            if rda_json.is_file():
                try:
                    payload = json.loads(rda_json.read_text(encoding="utf-8-sig"))
                    max_lvl = 0

                    def scan(obj):
                        nonlocal max_lvl
                        if isinstance(obj, dict):
                            for k, v in obj.items():
                                if isinstance(k, str) and re.fullmatch(r"\d+", k.strip()):
                                    try:
                                        if int(v) > 0:
                                            max_lvl = max(max_lvl, int(k.strip()))
                                    except (TypeError, ValueError):
                                        pass
                                else:
                                    scan(v)
                        elif isinstance(obj, list):
                            for item in obj:
                                scan(item)

                    scan(payload)
                    rda_levels = max_lvl
                except (OSError, ValueError):
                    rda_levels = 0
            levels = rda_levels
        timing_result = evaluate_timing_calibration(part, t_clk_ns, wns, levels or 0)
    else:
        timing_result = {
            "part": str(part or ""),
            "family": classify_device_family(part)[0],
            "verdict": "SKIP",
            "calibrated": classify_device_family(part)[0] != "versal",
            "provisional": classify_device_family(part)[0] == "versal",
            "reasons": ["缺少 timing_summary.rpt"],
        }

    # Control sets
    cs_result = parse_control_sets_report(reports_dir, util_path, part)
    if (
        cs_result.get("available")
        and cs_result.get("total_ffs", 0) == 0
        and util.get("ff") not in (None, "-", "")
    ):
        # utilization.rpt 未按预期列布局时，用已解析的 FF 指标重算一次
        ffs = _to_int(str(util.get("ff")).replace(",", "")) or 0
        if ffs > 0 and cs_result.get("unique_cs", 0) >= 0:
            cs_result = evaluate_control_sets(
                part,
                ffs,
                cs_result.get("device_sites", 0),
                cs_result.get("unique_cs", 0),
                cs_result.get("low_load_cs", 0),
            )
            cs_result["available"] = True

    high_fanout = parse_high_fanout(reports_dir)
    rda_complexity = parse_rda_complexity(reports_dir)
    expected_violations = evaluate_expected_resources(manifest, util)

    summary_parts: list[str] = []
    alerts: list[str] = []
    verdicts: list[str] = []

    if timing_result.get("verdict") not in (None, "SKIP"):
        verdicts.append(timing_result["verdict"])
        parts = [
            f"时序校准 {timing_result['verdict']}（家族 `{timing_result.get('family')}`，"
            f"k_spd={timing_result.get('k_spd')}，N_green={timing_result.get('n_green')}，"
            f"N_red={timing_result.get('n_red')}，WNS `{timing.get('wns') if timing else '-'}`）"
        ]
        if timing_result.get("provisional"):
            parts.append("Versal 参数为 provisional 未标定")
        summary_parts.append("；".join(parts))
        if timing_result["verdict"] == "FAIL":
            alerts.append("时序校准 FAIL: " + "；".join(timing_result.get("reasons", [])))
    if cs_result.get("verdict") not in (None, "SKIP"):
        verdicts.append(cs_result["verdict"])
        summary_parts.append(
            f"Control Set 门禁 {cs_result['verdict']}（唯一控制集 `{cs_result.get('unique_cs', 0)}`，"
            f"r_dev={cs_result.get('r_dev', 0.0):.2f}%，平均FF/CS={cs_result.get('avg_ff_cs', 0.0):.2f}，"
            f"低负载占比={cs_result.get('rho_low', 0.0):.1f}%，"
            f"{'豁免' if cs_result.get('exempt') else cs_result.get('reason', '')}）"
        )
        if cs_result["verdict"] == "FAIL":
            alerts.append(f"Control Set FAIL: {cs_result.get('reason')}")
    if high_fanout.get("verdict") not in (None, "SKIP"):
        verdicts.append(high_fanout["verdict"])
        summary_parts.append(
            f"高扇出门禁 {high_fanout['verdict']}（max_fanout=`{high_fanout.get('max_fanout', 0)}`，"
            f"WARN={len(high_fanout.get('warn', []))}，HIGH={len(high_fanout.get('high', []))}，"
            f"源={high_fanout.get('source')}）"
        )
        if high_fanout.get("high"):
            alerts.append(
                "高扇出 HIGH net: "
                + ", ".join(f"{n['name']}({n['fanout']})" for n in high_fanout["high"][:5])
            )
    if rda_complexity.get("verdict") not in (None, "SKIP"):
        verdicts.append(rda_complexity["verdict"])
        summary_parts.append(
            f"复杂度门禁 {rda_complexity['verdict']}（leaf=`{rda_complexity.get('leaf_instances')}`，"
            f"Rent=`{rda_complexity.get('rent_exponent')}`，AverageFanout=`{rda_complexity.get('average_fanout')}`，"
            f"{'激活' if rda_complexity.get('active') else '未激活'}）"
        )
        if rda_complexity.get("verdict") == "FAIL":
            alerts.append("复杂度 FAIL: " + "；".join(rda_complexity.get("alerts", [])))
    if expected_violations:
        verdicts.append("FAIL")
        summary_parts.append("期望资源门禁 FAIL：" + "；".join(expected_violations))
        alerts.extend(expected_violations)

    if "FAIL" in verdicts:
        verdict = "FAIL"
    elif "WARN" in verdicts:
        verdict = "WARN"
    elif verdicts:
        verdict = "PASS"
    else:
        verdict = "SKIP"

    return {
        "part": str(part or ""),
        "t_clk_ns": t_clk_ns,
        "verdict": verdict,
        "timing": timing_result,
        "control_sets": cs_result,
        "high_fanout": high_fanout,
        "rda_complexity": rda_complexity,
        "expected_resources": expected_violations,
        "summary_parts": summary_parts,
        "alerts": alerts,
        "reports_dir": str(reports_dir),
    }


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="OOC 量化门禁评估（标准库零依赖）")
    parser.add_argument("module", nargs="?", help="模块目录（含 synth/reports）")
    parser.add_argument("--reports-dir", type=Path, default=None)
    parser.add_argument("--part", default=None)
    parser.add_argument("--clock-ns", type=float, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.module and not args.reports_dir:
        parser.error("需要 module 目录或 --reports-dir")
    result = evaluate_module_ooc(
        module=args.module,
        reports_dir=args.reports_dir,
        part=args.part,
        t_clk_ns=args.clock_ns,
    )
    if args.json:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"OOC gate: {result['verdict']}")
        for part_text in result["summary_parts"]:
            print(f"- {part_text}")
        for alert in result["alerts"]:
            print(f"[ALERT] {alert}")
    if result["verdict"] == "FAIL":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
