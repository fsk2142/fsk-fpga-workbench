# -*- coding: utf-8 -*-
"""用途：检查 V22b 非打拍寄存器禁止滥用 _r/_rr 后缀，输出可定位的源码诊断。"""

from bisect import bisect_right
from collections import defaultdict
import re

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import processes, writes
from fpga_rtl_format_check_layout_r59 import ASSIGN
from fpga_rtl_format_check_naming_v22 import DECLARATION, SINGLE_BIT_RANGE, family


RULE_ID = "V22b"
TITLE = "非打拍寄存器禁止滥用 _r 后缀"
CATEGORY = "naming"
COVERAGE = "partial"

R_SUFFIX_RE = re.compile(r"_r{1,2}$")
_CONST_ATOM = r"(?:'[01xXzZ]|\d+(?:'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+)?|[A-Z][A-Z0-9_]*)"
LITERAL_RE = re.compile(
    r"^(?:'[01xXzZ]|\d+(?:'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+)?)$"
)
CONST_REPL_RE = re.compile(
    rf"^\{{[ \t]*[^{{}}\r\n]+[ \t]*\{{[ \t]*{_CONST_ATOM}[ \t]*\}}[ \t]*\}}$"
)
CONST_CAST_RE = re.compile(
    rf"^(?:\d+|[A-Za-z_]\w*)\s*'\s*\(\s*{_CONST_ATOM}\s*\)$"
)
ALL_CAPS_CONST_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
NEXT_STATE_RE = re.compile(r"(?:^(?:nxt|next)_|_(?:nxt|next)$)", re.I)
SIMPLE_SIG_RE = re.compile(
    r"^\(?\s*([A-Za-z_]\w*)(?:\s*\[([^\]\r\n]+)\])?(?:\.[A-Za-z_]\w*)?\s*\)?$"
)
_CONST_IDX_RE = re.compile(r"^[\dA-Z_+\-*/()\s]+$")
_DET_ATTR = r"\(\*(?:[^*\r\n]|\*(?!\)))*\*\)"
REG_DECLARATION = re.compile(
    rf"^[ \t]*(?:{_DET_ATTR}[ \t]*)*"
    r"(?:"
    r"(?:wire|logic|reg|bit|int|integer|byte|shortint|longint)\b[ \t]+(?:(?:signed|unsigned)[ \t]+)?"
    r"(?P<width>(?:\[[^\]\r\n]+\][ \t]*)*)"
    r"|"
    r"(?P<custom>(?:[A-Za-z_]\w*::)?[A-Za-z_]\w*_t)[ \t]+"
    r"(?P<cwidth>(?:\[[^\]\r\n]+\][ \t]*)*)"
    r")"
    r"(?P<name>[A-Za-z_]\w*)(?P<unpacked>(?:[ \t]*\[[^\]\r\n]+\])*)[ \t]*(?:;|=(?!=))",
    re.M,
)
UNPACKED_DECL_HEAD_RE = re.compile(
    rf"(?:^|[,;(])[ \t\r\n]*(?:{_DET_ATTR}[ \t\r\n]*)*"
    r"(?:(?:input|output|inout|var|static|automatic)[ \t]+)*"
    r"(?:(?:wire|logic|reg|bit|int|integer|byte|shortint|longint)\b[ \t]*(?:(?:signed|unsigned)[ \t]+)?"
    r"|(?:[A-Za-z_]\w*::)?[A-Za-z_]\w*_t[ \t]+)"
    r"(?:\[[^\]\r\n]+\][ \t]*)*"
)
_NEXT_PORT_DECL_RE = re.compile(
    rf"\s*(?:{_DET_ATTR}\s*)*(?:(?:input|output|inout|var|static|automatic|wire|logic|reg|bit|int|integer|byte|shortint|longint)\b|(?:[A-Za-z_]\w*::)?[A-Za-z_]\w*_t\s+[A-Za-z_]\w*)"
)
_DECLARATOR_UNPACKED_RE = re.compile(r"^\s*([A-Za-z_]\w*)[ \t]*\[[^\]\r\n]+\]")
_SUBPROG_SPAN_RE = re.compile(r"(?ms)^[ \t]*(?:(?:automatic|static)[ \t]+)?(function|task)\b.*?\bend\1\b")
PROTO_PREFIX_RE = re.compile(r"^(?:i_|o_|io_|s_axi_|m_axi_|s_axil_|m_axil_|s_axis_|m_axis_)")
DATA_STEM_RE = re.compile(r"(?:_data|_tdata|_byte|_payload|_word|_pkt|_frame|_pixel|_img)$")


def _collect_unpacked_arrays(code, units):
    """收集模块体及 ANSI 端口表内所有未打包数组名（支持逗号并列多数组声明）。"""
    subprog_spans = [(m.start(), m.end()) for m in _SUBPROG_SPAN_RE.finditer(code)]
    arrays = defaultdict(set)
    n = len(code)
    for hm in UNPACKED_DECL_HEAD_RE.finditer(code):
        if any(a <= hm.start() < b for a, b in subprog_spans):
            continue
        pos = hm.end()
        paren = bracket = brace = 0
        seg_start = pos
        while pos <= n:
            ch = code[pos] if pos < n else ";"
            if ch == "(":
                paren += 1
            elif ch == ")":
                if paren == 0 and bracket == 0 and brace == 0:
                    seg = code[seg_start:pos]
                    if dm := _DECLARATOR_UNPACKED_RE.match(seg):
                        arrays[bisect_right(units, seg_start + dm.start(1))].add(dm.group(1))
                    break
                if paren > 0:
                    paren -= 1
            elif ch == "[":
                bracket += 1
            elif ch == "]":
                if bracket > 0:
                    bracket -= 1
            elif ch == "{":
                brace += 1
            elif ch == "}":
                if brace > 0:
                    brace -= 1
            elif paren == 0 and bracket == 0 and brace == 0:
                if ch == ";":
                    seg = code[seg_start:pos]
                    if dm := _DECLARATOR_UNPACKED_RE.match(seg):
                        arrays[bisect_right(units, seg_start + dm.start(1))].add(dm.group(1))
                    break
                if ch == ",":
                    seg = code[seg_start:pos]
                    if dm := _DECLARATOR_UNPACKED_RE.match(seg):
                        arrays[bisect_right(units, seg_start + dm.start(1))].add(dm.group(1))
                    if _NEXT_PORT_DECL_RE.match(code, pos + 1):
                        break
                    seg_start = pos + 1
            pos += 1
    return arrays


def _match_simple_sig(rhs, unpacked_arrays=None):
    """匹配纯信号、位切片([hi:lo]/[base+:w])或打包常量下标([0]/[PARAM-1])；拒绝运行期动态数组读及未打包存储阵列读。"""
    m = SIMPLE_SIG_RE.fullmatch(rhs)
    if not m:
        return None
    ident, idx = m.group(1), m.group(2)
    if idx is None:
        return ident
    if unpacked_arrays and ident in unpacked_arrays:
        return None
    idx = idx.strip()
    if ":" in idx:
        return ident
    if not re.search(r"[a-z]", idx) and _CONST_IDX_RE.fullmatch(idx):
        return ident
    return None


def _extract_rhs(code, rhs_start, boundary):
    semi = code.find(";", rhs_start, boundary)
    if semi == -1:
        return ""
    return " ".join(code[rhs_start:semi].split())


def _norm_stem(name):
    s = PROTO_PREFIX_RE.sub("", name)
    s = re.sub(r"(?:_stage\d+_d|_r+|_d|_c)$", "", s)
    return s.replace("_", "").lower()


def _stems_compatible(target_name, src_name):
    t = _norm_stem(target_name)
    s = _norm_stem(src_name)
    if not t or not s:
        return False
    return t == s or s.endswith(t) or t.endswith(s)


def _is_self_shift_concat(name, rhs):
    """匹配 {name[...], src} 或 {src, name[...]} 自移位拼接。"""
    if not (rhs.startswith("{") and rhs.endswith("}")):
        return False
    inner = rhs[1:-1].strip()
    esc = re.escape(name)
    return bool(re.search(rf"\b{esc}\s*\[[^\]\r\n]+\]", inner))


def _is_element_self_shift(name, lhs_text, rhs):
    """匹配 name[k] <= name[k-1] 形式的逐位自移位。"""
    esc = re.escape(name)
    if not re.search(rf"\b{esc}\s*\[", lhs_text):
        return False
    return bool(re.fullmatch(rf"{esc}\s*\[\s*[^\]\r\n]+\s*\]", rhs))


def _collect_signal_drives(source):
    units = [unit.start(1) for unit in source.units]
    unpacked_arrays = _collect_unpacked_arrays(source.code, units)
    comb_assign = set()
    for assignment in ASSIGN.finditer(source.code):
        left = re.fullmatch(
            r"[ \t]*assign[ \t]+([A-Za-z_]\w*)[ \t]*",
            source.code[assignment.start():assignment.start(1)],
        )
        if left:
            comb_assign.add((bisect_right(units, assignment.start()), left[1]))

    comb_proc = set()
    clocked_writes = defaultdict(list)
    inline_nba = re.compile(
        r"(?:\belse\s+if\s*\([^()\r\n]*\)|\bif\s*\([^()\r\n]*\)|\belse\b)[ \t]+"
        r"(?P<target>[A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\]|[ \t]*\.[ \t]*[A-Za-z_]\w*)*[ \t]*<="
    )
    inline_blocking = re.compile(
        r"(?:\belse\s+if\s*\([^()\r\n]*\)|\bif\s*\([^()\r\n]*\)|\belse\b)[ \t]+"
        r"(?P<target>[A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\]|[ \t]*\.[ \t]*[A-Za-z_]\w*)*[ \t]*=(?!=)"
    )
    for opening, end in processes(source):
        if end is None:
            continue
        scope = bisect_right(units, opening.start())
        is_clocked = opening[1] == "always_ff" or bool(
            re.search(r"\balways\s*@\s*\(\s*(?:posedge|negedge)\b", opening[0])
        )
        seen_rhs = set()
        for name, operator, target_start, rhs_start, local in writes(source, opening, end):
            if local:
                continue
            if not is_clocked:
                comb_proc.add((scope, name))
                continue
            if operator != "<=":
                continue
            lhs_text = source.code[target_start:rhs_start]
            rhs = _extract_rhs(source.code, rhs_start, end)
            if rhs:
                seen_rhs.add(rhs_start)
                clocked_writes[scope, name].append((lhs_text, rhs))
        if is_clocked:
            for m in inline_nba.finditer(source.code, opening.end(), end):
                rhs_start = m.end()
                if rhs_start in seen_rhs:
                    continue
                name = m.group("target")
                lhs_text = source.code[m.start("target"):rhs_start]
                rhs = _extract_rhs(source.code, rhs_start, end)
                if rhs:
                    clocked_writes[scope, name].append((lhs_text, rhs))
        else:
            for m in inline_blocking.finditer(source.code, opening.end(), end):
                comb_proc.add((scope, m.group("target")))
    return units, comb_assign, comb_proc, clocked_writes, unpacked_arrays


def _is_member_write(name, lhs_text):
    """匹配 name.field <= ... 形式的结构体成员局部写入。"""
    esc = re.escape(name)
    return bool(re.search(rf"\b{esc}(?:\s*\[[^\]\r\n]+\])*\s*\.", lhs_text))


def _classify_write(name, lhs_text, rhs, unpacked_arrays=None):
    if _is_member_write(name, lhs_text):
        return "expr", f"{lhs_text.strip()} {rhs}"
    if LITERAL_RE.fullmatch(rhs) or CONST_REPL_RE.fullmatch(rhs) or CONST_CAST_RE.fullmatch(rhs):
        return "const", rhs
    if _is_self_shift_concat(name, rhs) or _is_element_self_shift(name, lhs_text, rhs):
        return "self_shift", rhs
    ident = _match_simple_sig(rhs, unpacked_arrays=unpacked_arrays)
    if ident is not None:
        if ALL_CAPS_CONST_RE.fullmatch(ident):
            return "const", ident
        if NEXT_STATE_RE.search(ident):
            return "next_state", ident
        if ident == name:
            return "self_hold", ident
        return "single_copy", ident
    return "expr", rhs


def check(source):
    """拦截非打拍寄存器滥用 _r/_rr 后缀（FSK 单一语义口径）。"""
    units, comb_assign, comb_proc, clocked_writes, unpacked_arrays = _collect_signal_drives(source)
    for declaration in REG_DECLARATION.finditer(source.code):
        name = declaration["name"]
        if not R_SUFFIX_RE.search(name):
            continue
        scope = bisect_right(units, declaration.start("name"))
        has_clocked = (scope, name) in clocked_writes
        if (scope, name) in comb_assign:
            if has_clocked:
                yield Finding(
                    *declaration.span("name"),
                    f"`{name}` 同时存在时序赋值与组合 assign 驱动（多驱动冲突），非纯打拍寄存器，禁止使用 `_r` 后缀，请排查多驱动并改用裸语义名。",
                )
            else:
                yield Finding(
                    *declaration.span("name"),
                    f"`{name}` 由组合 assign 驱动而非时序打拍寄存器，禁止使用 `_r` 后缀，请改用裸语义名。",
                )
            continue
        if (scope, name) in comb_proc:
            if has_clocked:
                yield Finding(
                    *declaration.span("name"),
                    f"`{name}` 同时存在时序赋值与组合过程驱动（多驱动冲突），非纯打拍寄存器，禁止使用 `_r` 后缀，请排查多驱动并改用裸语义名。",
                )
            else:
                yield Finding(
                    *declaration.span("name"),
                    f"`{name}` 在组合过程中赋值而非时序打拍寄存器，禁止使用 `_r` 后缀，请改用裸语义名。",
                )
            continue
        if not has_clocked:
            continue

        entries = clocked_writes[scope, name]
        scope_arrays = unpacked_arrays.get(scope)
        kinds = defaultdict(list)
        for lhs_text, rhs in entries:
            kind, detail = _classify_write(name, lhs_text, rhs, unpacked_arrays=scope_arrays)
            kinds[kind].append(detail)

        if kinds["self_shift"] and not kinds["expr"] and not kinds["next_state"]:
            continue

        if kinds["next_state"]:
            src = kinds["next_state"][0]
            yield Finding(
                *declaration.span("name"),
                f"`{name}` 采样次态变量 `{src}`，属于独立状态寄存器而非信号打拍副本；请去掉 `_r` 后缀改用裸语义名。",
            )
            continue

        if kinds["expr"]:
            snippet = kinds["expr"][0][:48]
            yield Finding(
                *declaration.span("name"),
                f"`{name}` 由运算/表达式驱动（如 `{snippet}`），属于独立功能寄存器而非信号打拍副本；"
                "请去掉 `_r` 后缀改用裸语义名（或若确属特殊例外请加 `// WAIVE[V22b]:`）。",
            )
            continue

        if not kinds["single_copy"]:
            # 仅存在常量/枚举状态/自保持赋值，不含上游信号采样
            yield Finding(
                *declaration.span("name"),
                f"`{name}` 仅被常量或枚举状态赋值，属于独立状态/标志寄存器而非打拍副本；请去掉 `_r` 后缀改用裸语义名。",
            )
            continue

        ranges = re.findall(r"\[[^\]]+\]", declaration["width"] or "")
        is_single_bit = (
            not declaration["custom"]
            and not declaration["unpacked"]
            and all(SINGLE_BIT_RANGE.fullmatch(item) for item in ranges)
        )
        stem = family(name)
        is_data_stem = bool(DATA_STEM_RE.search(stem))
        upstreams = list(dict.fromkeys(kinds["single_copy"]))

        if not is_single_bit or is_data_stem:
            # 同词根多位打拍已由 V22 报告；此处捕获跨词根/异前缀多位数据错用 _r
            if not (
                not declaration["custom"]
                and not declaration["unpacked"]
                and len(upstreams) == 1
                and family(upstreams[0], source=True) == stem
            ):
                yield Finding(
                    *declaration.span("name"),
                    f"多位/数据信号 `{name}` 采样 `{upstreams[0]}`，数据/地址打拍请改用 `_d` 后缀，"
                    "若为独立寄存器请去掉 `_r` 使用裸语义名。",
                )
            continue

        if all(_stems_compatible(name, src) for src in upstreams):
            continue

        yield Finding(
            *declaration.span("name"),
            f"`{name}` 采样不同词根信号 `{upstreams[0]}`，非同信号打拍副本；"
            "请改用同词根打拍名或去掉 `_r` 使用裸语义名（确属特殊例外请加 `// WAIVE[V22b]:`）。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
