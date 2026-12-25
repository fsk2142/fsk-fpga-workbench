"""CLI entry point for the opt-in pyslang semantic lint engine.

Covers M01-M29 (37 atomic rules after splitting M06/M17/M19/M23/M27/M29).
"""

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
    "M06a": {
        "title": "SVA 永假序列（seq-no-match）",
        "warning_level": "serious",
        "pattern_hint": "references/rtl-review.md",
    },
    "M06b": {
        "title": "逻辑运算符优先级歧义（logical-op-parentheses）",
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
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M14": {
        "title": "$clog2 退化或非法参数位宽",
        "warning_level": "serious",
        "pattern_hint": "references/timing-and-architecture.md",
    },
    "M15": {
        "title": "预综合加权组合逻辑深度超阈值",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M16": {
        "title": "时序模块输出端口组合逻辑锥过深",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M17a": {
        "title": "非循环 32 位 int/integer 参与硬件下标或比较",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M17b": {
        "title": "宽向量非常量动态桶形移位（>=64 bit）",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p01_binary_tree.md",
    },
    "M18": {
        "title": "异步时钟域未同步跨时钟域路径",
        "warning_level": "serious",
        "pattern_hint": "references/profiles/cdc_rdc_xpm.md",
    },
    "M19a": {
        "title": "多比特总线违规标注 ASYNC_REG（非 Gray 指针）",
        "warning_level": "serious",
        "pattern_hint": "references/profiles/cdc_rdc_xpm.md",
    },
    "M19b": {
        "title": "组合逻辑直接驱动 ASYNC_REG 同步器首级（CDC-10）",
        "warning_level": "serious",
        "pattern_hint": "references/profiles/cdc_rdc_xpm.md",
    },
    "M19c": {
        "title": "源寄存器扇出至同目的域多条 ASYNC_REG 同步链（CDC-11）",
        "warning_level": "serious",
        "pattern_hint": "references/profiles/cdc_rdc_xpm.md",
    },
    "M20": {
        "title": "复位域交叉（RDC）",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p11_multiclock_reset_seq_rdc.md",
    },
    "M21": {
        "title": "异步复位信号由组合逻辑生成（毛刺风险）",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p11_multiclock_reset_seq_rdc.md",
    },
    "M22": {
        "title": "always_comb 未覆盖赋值路径推断锁存器",
        "warning_level": "serious",
        "pattern_hint": "references/rules/rtl-constructs.md",
    },
    "M23a": {
        "title": "移位量超过操作数位宽（shift-count-overflow）",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p05_div_round_sat.md",
    },
    "M23b": {
        "title": "有符号向量误用逻辑右移（signed-logical-shift）",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p05_div_round_sat.md",
    },
    "M23c": {
        "title": "无符号表达式与常量恒真/恒假比较",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p05_div_round_sat.md",
    },
    "M24": {
        "title": "拼接/移位自定宽上下文进位丢失",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p05_div_round_sat.md",
    },
    "M25": {
        "title": "组合 ready/tready 输出未与复位门控",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p02_skid_buffer.md",
    },
    "M26": {
        "title": "大阵列组合异步读且未声明分布式 RAM",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p03_bram_prefetch.md",
    },
    "M27a": {
        "title": "接口端口未声明 modport",
        "warning_level": "serious",
        "pattern_hint": "references/rules/rtl-constructs.md",
    },
    "M27b": {
        "title": "可综合 RTL 跨实例层次引用",
        "warning_level": "serious",
        "pattern_hint": "references/rules/rtl-constructs.md",
    },
    "M28": {
        "title": "参数边界极值扫描触发隐藏错误",
        "warning_level": "serious",
        "pattern_hint": "references/timing-and-architecture.md",
    },
    "M29a": {
        "title": "内部子模块使用 inout 双向端口",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p17_io_debounce_obs.md",
    },
    "M29b": {
        "title": "内部子模块用三态 z 字面量驱动赋值/返回右值",
        "warning_level": "serious",
        "pattern_hint": "references/patterns/p17_io_debounce_obs.md",
    },
}

SEMANTIC_RULE_GROUPS = {
    "M06": ("M06a", "M06b"),
    "M17": ("M17a", "M17b"),
    "M19": ("M19a", "M19b", "M19c"),
    "M23": ("M23a", "M23b", "M23c"),
    "M27": ("M27a", "M27b"),
    "M29": ("M29a", "M29b"),
}

WAIVER_RE = re.compile(r"//\s*WAIVE\[([^\]]+)\]\s*:\s*(.*)$")
NON_WAIVABLE = {"M05"}


def _normalize_semantic_rule_id(raw: str) -> str:
    token = str(raw).strip()
    if not token:
        return ""
    return token[:1].upper() + token[1:].lower()


def _parse_rules_filter(raw):
    """Normalize a CLI / manifest rule filter into a set of atomic rule IDs (or None)."""
    if raw is None:
        return None
    if isinstance(raw, str):
        tokens = [tok for tok in re.split(r"[,\s]+", raw.strip()) if tok]
    elif isinstance(raw, (list, tuple, set)):
        tokens = [str(tok) for tok in raw]
    else:
        raise ValueError("--rules / manifest.semantic.rules 必须是规则 ID 列表或逗号分隔字符串")
    if not tokens:
        return None
    selected = set()
    for token in tokens:
        stripped = str(token).strip()
        if not stripped:
            continue
        if stripped.upper() in ("ALL", "*"):
            return None
        value = _normalize_semantic_rule_id(stripped)
        if not re.fullmatch(r"M\d{2}[a-z]?", value):
            raise ValueError(f"非法语义规则 ID: {token!r}（示例：M01,M15,M19a）")
        if value in SEMANTIC_RULE_GROUPS:
            selected.update(SEMANTIC_RULE_GROUPS[value])
            continue
        if value not in RULE_META:
            raise ValueError(
                f"非法语义规则 ID: {token!r}（未知规则 {value}，可用范围 M01-M29 及其原子子规则）"
            )
        selected.add(value)
    return selected or None


def _resolve_rules_filter(args, closures):
    raw = getattr(args, "rules", None)
    if raw is not None:
        return _parse_rules_filter(raw)
    for closure in closures or []:
        manifest = getattr(closure, "manifest", None)
        if not isinstance(manifest, dict):
            continue
        semantic = manifest.get("semantic")
        if isinstance(semantic, dict) and semantic.get("rules") is not None:
            return _parse_rules_filter(semantic.get("rules"))
    return None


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
    _BLOCK_HEAD_RE = re.compile(
        r"^[ \t]*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)[ \t]*)*"
        r"(always_ff|always_comb|always_latch|always|generate|assign|(?:(?:virtual|static|automatic)[ \t]+)*(?:function|task))\b"
    )
    _BEGIN_END_TOK_RE = re.compile(r"\b(?:begin|end)\b")
    _STRING_LIT_RE = re.compile(r'"(?:\\.|[^"\\])*"')

    def __init__(self):
        self._cache = {}
        self._block_cache = {}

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
            token = _normalize_semantic_rule_id(raw)
            if re.fullmatch(r"M\d{2}[a-z]?", token):
                ids.add(token)
        if not ids:
            return None
        return ids, reason

    def _above_waivers(self, lines: list[str], start_idx: int) -> dict[str, str]:
        """Collect all // WAIVE[Mxx]: comments in the contiguous comment/attribute block above start_idx (0-based)."""
        found: dict[str, str] = {}
        idx = start_idx - 1
        while idx >= 0:
            stripped = lines[idx].strip()
            if stripped.startswith("//"):
                parsed = self._parse_comment(stripped)
                if parsed:
                    for rid in parsed[0]:
                        found.setdefault(rid, parsed[1])
                idx -= 1
                continue
            if stripped.startswith("(*") and stripped.endswith("*)") and ";" not in stripped:
                idx -= 1
                continue
            break
        return found

    @classmethod
    def _strip_code(cls, line: str) -> str:
        return cls._STRING_LIT_RE.sub('""', line).split("//", 1)[0]

    def _block_waivers(self, path: Path):
        key = str(path)
        if key in self._block_cache:
            return self._block_cache[key]
        lines = self._lines(path)
        blocks = []
        n = len(lines)
        i = 0
        while i < n:
            code_line = self._strip_code(lines[i])
            m = self._BLOCK_HEAD_RE.match(code_line)
            if not m:
                i += 1
                continue
            waivers = self._above_waivers(lines, i)
            if not waivers:
                i += 1
                continue
            head_kw = m.group(1).split()[-1]
            start_line = i + 1
            end_line = start_line
            if head_kw == "assign":
                # Contiguous assign group (blank line, comment, or non-assign terminates group)
                j = i
                in_stmt = False
                while j < n:
                    raw = lines[j].strip()
                    if not raw or raw.startswith("//"):
                        break
                    c = self._strip_code(lines[j])
                    if not in_stmt:
                        if not re.match(r"^[ \t]*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)[ \t]*)*assign\b", c):
                            break
                        in_stmt = True
                    end_line = j + 1
                    if ";" in c:
                        in_stmt = False
                    j += 1
            elif head_kw in ("generate", "function", "task"):
                end_kw = f"end{head_kw}"
                end_re = re.compile(rf"\b{end_kw}\b")
                j = i
                while j < n:
                    c = self._strip_code(lines[j])
                    if end_re.search(c):
                        end_line = j + 1
                        break
                    j += 1
                else:
                    end_line = n
            else:
                # always* block: track begin/end nesting; for single-statement if/else without begin, include trailing else clause
                depth = 0
                saw_begin = False
                j = i
                while j < n:
                    c = self._strip_code(lines[j])
                    for tok in self._BEGIN_END_TOK_RE.finditer(c):
                        if tok.group(0) == "begin":
                            depth += 1
                            saw_begin = True
                        else:
                            depth -= 1
                    if saw_begin and depth <= 0:
                        end_line = j + 1
                        break
                    if not saw_begin and ";" in c:
                        end_line = j + 1
                        # Peek ahead for chained else / else if belonging to the same single-statement always*
                        k = j + 1
                        while k < n and not lines[k].strip():
                            k += 1
                        if k < n and re.match(r"^[ \t]*else\b", self._strip_code(lines[k])):
                            j = k
                            continue
                        break
                    j += 1
                else:
                    end_line = n
            blocks.append((start_line, end_line, waivers))
            i += 1
        self._block_cache[key] = blocks
        return blocks

    def reason_for(self, path: Path, line: int, rule_id: str):
        if rule_id in NON_WAIVABLE:
            return None
        lines = self._lines(path)
        if not lines or line < 1 or line > len(lines):
            return None
        # 1) Same line trailing comment (kept for backward compatibility)
        parsed = self._parse_comment(lines[line - 1])
        if parsed and rule_id in parsed[0]:
            return parsed[1]
        # 2) Contiguous comment block immediately above the finding line
        above = self._above_waivers(lines, line - 1)
        if rule_id in above:
            return above[rule_id]
        # 3) Enclosing always*/generate/function/task block-level // WAIVE[Mxx]: header
        for start_line, end_line, waivers in self._block_waivers(path):
            if start_line <= line <= end_line and rule_id in waivers:
                return waivers[rule_id]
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
    try:
        active_rules = _resolve_rules_filter(args, closures)
    except ValueError as exc:
        return _assemble_report(
            [], [str(exc)], [], [], availability, root, closures, status_override="unresolved"
        )

    for closure in closures:
        result = slang_driver.analyze_closure(
            closure,
            part_override=args.part,
            disable_amd_stubs=args.no_amd_stubs,
            sweep_params=bool(getattr(args, "sweep_params", False))
            and not bool(getattr(args, "quick", False)),
            quick=bool(getattr(args, "quick", False)),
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
            if active_rules is not None and item["rule_id"] not in active_rules:
                continue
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
        description="可选 pyslang 12.3+ 语义静态检查（M01-M29）。"
    )
    parser.add_argument("targets", nargs="+", type=Path, help="模块目录、子系统目录或 .sv/.v 文件")
    parser.add_argument("--root", type=Path, default=None, help="报告相对路径基准（工程根）")
    parser.add_argument("--json", action="store_true", help="输出结构化 UTF-8 JSON")
    parser.add_argument("--no-amd-stubs", action="store_true", help="禁用内置 AMD XPM/UNISIM 桩")
    parser.add_argument("--part", default=None, help="覆盖 M08 Versal 判定使用器件型号")
    parser.add_argument(
        "--quick",
        action="store_true",
        help="快速模式：跳过 M15/M16/M18-M20/M25 与参数边界扫描等慢速扩展检查",
    )
    parser.add_argument(
        "--rules",
        default=None,
        help="仅运行指定语义规则（逗号分隔，如 M01,M15；也可在 manifest.semantic.rules 配置）",
    )
    parser.add_argument(
        "--sweep-params",
        action="store_true",
        help="按需启用 M28：对顶层整数参数注入 {1, 3} 极值重新展开",
    )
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
