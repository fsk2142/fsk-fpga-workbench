# -*- coding: utf-8 -*-
"""用途：为 RTL 检查器提供源码、坐标和统一报告。"""

import argparse
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import gzip
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile
from functools import lru_cache


HOME = Path(__file__).resolve().parents[1]
PROJECT_ROOT = HOME.parent.parent
EXTENSIONS = {".sv", ".svh", ".v", ".vh"}
COMMENT_TAGS = frozenset({
    "INST", "IO", "CFG", "REG", "FSM", "CDC", "TIMING", "PIPE", "MEM",
    "PROTO", "RST", "SAFE", "CTRL", "DATA", "ASSUME", "ASSERT", "NOTE",
})
BLOCKING_COMMENT_TAGS = frozenset({"TODO", "FIXME", "NEC", "HACK", "TEMP", "DEBUG", "XXX"})
COMMENT_TAG_RE = re.compile(r"^//[ \t]*([A-Z]{2,10}): (\S.*)$")
HW_CRITICAL_RULES = tuple(
    "R09 R16 R18 O02 V27 V28 V29a V29b V30a V30b V30c V30d V31 V32a V32b V33 V34 V35a V35b V35c".split()
)
HW_BOUNDED_WAIVABLE = frozenset("R09 R18 O02 V27 V28 V32b V33 V34".split())
CORE_STYLE_RULES = tuple(
    "R01 R02 R03 R04 R05 R06 R07 R08 R19 R22 R23 R24 R25 R26 R27 R28 R29 R30 R32 R33 R34 "
    "R41 R43 R44 R46 R48 R49 R51 R52 R53 R59 R60 R61 R62 R63 "
    "V1 V2 V3 V5 V6 V7 V10 V10b V13 V15 V16a V16b V18 V25 N1 N2 N3 N4 N5 N6".split()
)
CORE_RULES = HW_CRITICAL_RULES + CORE_STYLE_RULES
HABITS_RULES = tuple(
    "P1 V9 V12 V14 V17 V20a V20b V21 V22 V22b V22c V23 V24 V26a V26b "
    "R15 R17 R40a R40b R40c R40d R57 R65 F1 F2 O01".split()
)
RULE_GROUPS = {
    "V16": ("V16a", "V16b"),
    "V20": ("V20a", "V20b"),
    "V26": ("V26a", "V26b"),
    "V29": ("V29a", "V29b"),
    "V30": ("V30a", "V30b", "V30c", "V30d"),
    "V32": ("V32a", "V32b"),
    "V35": ("V35a", "V35b", "V35c"),
    "R40": ("R40a", "R40b", "R40c", "R40d"),
}
WAIVABLE_RULES = frozenset(HABITS_RULES) | HW_BOUNDED_WAIVABLE


def normalize_rule_id(raw):
    token = str(raw).strip()
    return token[:1].upper() + token[1:].lower() if token else ""


def expand_rule_ids(raw_ids):
    """展开 CLI 父组别名为原子子规则 ID（如 V30 -> V30a/b/c/d），去重保序。"""
    result = []
    for item in raw_ids:
        rid = normalize_rule_id(item)
        if not rid:
            continue
        for target in RULE_GROUPS.get(rid, (rid,)):
            if target not in result:
                result.append(target)
    return result
EXCLUDED = {".git", ".xil", ".tmp", "build", "ip", "sim", "verif", "selftest", "tools", "sch",
            "logs", "reports", "archive", "_bak", "_baseline", "_scratch", "work", ".format-tidy",
            "vendor", "third_party", "third-party", "generated",
            "tb", "testbench", "testbenches", "tests", "backup", "backups",
            "fpga_rtl_format_check", "fpga_rtl_format_cleanup"}
PROTECTED = re.compile(
    r'(?P<directive>^[ \t]*\x60(?:define|undef|include|ifdef|ifndef|elsif|else|endif|resetall|timescale|default_nettype|pragma|line|begin_keywords|end_keywords)\b'
    r'(?:[^\r\n]*\\\r?\n)*[^\r\n]*)'
    r'|(?P<comment>//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z))'
    r'|(?P<string>"(?:\\[\s\S]|[^"\\\r\n])*(?:"|(?=\r?$)))'
    r'|(?P<escaped>\\[^\s]+)', re.M)
DIRECTIVE = re.compile(r"^\s*\x60(\w+)(?:[ \t]+([^\r\n]*))?")
INLINE_WAIVER = re.compile(r"^//[ \t]*WAIVE\[([^\]]+)\]: (\S.*)$")
_TRANSLATE_OFF_RE = re.compile(r"(?://|/\*)\s*(?:synopsys|synthesis|pragma)\s+translate_off\b", re.I)
_TRANSLATE_ON_RE = re.compile(r"(?://|/\*)\s*(?:synopsys|synthesis|pragma)\s+translate_on\b", re.I)


def sim_only_spans(source):
    """返回仅仿真/形式验证区域（`ifndef SYNTHESIS、`ifdef SIM*、`ifdef FORMAL、translate_off）字符区间列表。"""
    spans = []
    stack = []
    open_start = None
    translate_start = None

    for region in source.regions:
        if region.lastgroup == "comment":
            txt = region.group(0)
            if translate_start is None and _TRANSLATE_OFF_RE.search(txt):
                translate_start = region.start()
            elif translate_start is not None and _TRANSLATE_ON_RE.search(txt):
                spans.append((translate_start, region.end()))
                translate_start = None
            continue
        if region.lastgroup != "directive":
            continue
        m = DIRECTIVE.match(region.group(0))
        if not m:
            continue
        name = m.group(1)
        arg = (m.group(2) or "").strip().split()[0] if (m.group(2) or "").strip() else ""
        was_sim = any(flag for _, flag in stack)
        if name == "ifndef":
            if arg == "SYNTHESIS":
                stack.append(("ifndef_synth", True))
            else:
                stack.append(("other", False))
        elif name == "ifdef":
            if arg == "SYNTHESIS":
                stack.append(("ifdef_synth", False))
            elif arg in {"SIMULATION", "FORMAL"} or arg.startswith("SIM_"):
                stack.append(("ifdef_sim", True))
            else:
                stack.append(("other", False))
        elif name == "else":
            if stack:
                kind, _ = stack[-1]
                if kind == "ifndef_synth":
                    stack[-1] = (kind, False)
                elif kind == "ifdef_synth":
                    stack[-1] = (kind, True)
                elif kind == "ifdef_sim":
                    stack[-1] = (kind, False)
        elif name == "elsif":
            if stack:
                is_sim = arg in {"SIMULATION", "FORMAL"} or arg.startswith("SIM_")
                stack[-1] = ("elsif", is_sim)
        elif name == "endif":
            if stack:
                stack.pop()
        now_sim = any(flag for _, flag in stack)
        if not was_sim and now_sim:
            open_start = region.start()
        elif was_sim and not now_sim and open_start is not None:
            spans.append((open_start, region.end()))
            open_start = None

    if open_start is not None:
        spans.append((open_start, len(source.text)))
    if translate_start is not None:
        spans.append((translate_start, len(source.text)))
    return spans


def in_spans(pos, spans):
    return any(a <= pos < b for a, b in spans)


@dataclass(frozen=True)
class Finding:
    start: int
    end: int
    reason: str
    status: str = "warning"
    level: str | None = "serious"
    byte_range: tuple[int, int] | None = None


class Source:
    """缓存同一份源码的原文、屏蔽视图和坐标索引。"""

    def __init__(self, raw, suffix, filename=None):
        self.raw = raw
        self.path = Path(filename).resolve() if filename and Path(filename).is_absolute() else None
        self.filename = Path(filename).name if filename else None
        self.fixed_instance_ports = None
        self.parameterized_instance_ports = None
        self.input_instance_ports = None
        self.project_root = None
        self.dependency_paths = ()
        self.selected_rules = frozenset()
        self._inline_waivers = None
        self.suffix = suffix.lower()
        self.sv = self.suffix in {".sv", ".svh"}
        self.fragment = self.suffix in {".svh", ".vh"}
        self.bom = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
        self.encoding_error = None
        try:
            self.text = raw[self.bom:].decode("utf-8")
        except UnicodeDecodeError as error:
            self.encoding_error = self.bom + error.start
            self.text = raw[self.bom:].decode("utf-8", errors="replace")
        self.starts = [0, *(m.end() for m in re.finditer(r"\r\n|\n|\r", self.text))]
        limits = [*self.starts, len(self.text)]
        self.lines = [self.text[a:b] for a,b in zip(limits,limits[1:]) if a<b]
        self.byte_starts = [self.bom]
        for line in self.lines:
            self.byte_starts.append(self.byte_starts[-1] + len(line.encode("utf-8")))
        self.regions = list(PROTECTED.finditer(self.text))
        masked = list(self.text)
        header_limit = len(self.text)
        for region in self.regions:
            for i in range(*region.span()):
                if masked[i] not in "\r\n":
                    masked[i] = " "
        self.code = "".join(masked)
        self.code_lines = [self.code[a:b] for a,b in zip(limits,limits[1:]) if a<b]
        for region in self.regions:
            if region.lastgroup != "comment":
                header_limit = region.start()
                break
        first = re.search(r"\S", self.code)
        if first:
            header_limit = min(header_limit, first.start())
        self.header_limit = header_limit
        header = self.text[:header_limit]
        authors = re.findall(r"^[ \t]*(?://|\*|/\*)[ \t]*Author[ \t]*:[ \t]*(.*?)[ \t]*(?://|\*/)?[ \t]*$",
                             re.sub(r"\r\n|\r", "\n", header), re.M)
        self.eligible = authors == ["FSK"]
        self.has_conditional = any(re.match(r"\s*\x60if(?:def|ndef)\b", m[0]) for m in self.regions if m.lastgroup == "directive")
        self.units = list(re.finditer(
            r"^[ \t]*(?:(?:macro)?module|package|interface)[ \t]+(?:(?:automatic|static)[ \t]+)?([A-Za-z_]\w*)\b",
            self.code,
            re.M,
        ))
        self.comments = [m for m in self.regions if m.lastgroup == "comment"]
        block_comment_rows = set()
        for comment in self.comments:
            if comment[0].startswith("/*"):
                c_start = self.point(comment.start())["line"] - 1
                c_end = self.point(comment.end())["line"] - 1
                block_comment_rows.update(range(c_start, c_end + 1))
        self.boxes = []
        for i in range(1, len(self.lines) - 1):
            if i - 1 in block_comment_rows or i in block_comment_rows or i + 1 in block_comment_rows:
                continue
            top, title, bottom = (x.rstrip("\r\n") for x in self.lines[i-1:i+2])
            label = re.fullmatch(r"//[ \t]+(.+?)[ \t]*//[ \t]*", title)
            if label and all(re.fullmatch(r"//=+//[ \t]*", x) for x in (top, bottom)):
                self.boxes.append((i, label[1].strip()))

    def point(self, offset):
        line = bisect_right(self.starts, offset)
        return {"line": line, "column": offset - self.starts[line - 1] + 1}

    def bytes_at(self, offset):
        i = bisect_right(self.starts, offset)-1
        return self.byte_starts[i] + len(self.text[self.starts[i]:offset].encode("utf-8"))

    def line(self, index, reason, status="warning", level="serious"):
        start = self.starts[index]
        return Finding(start, start + len(self.lines[index].rstrip("\r\n")), reason, status, level)

    def find(self, pattern, reason, flags=re.M, group=0):
        for match in re.finditer(pattern, self.code, flags):
            yield Finding(*match.span(group), reason)

    def uncertain(self, reason, start=0):
        return Finding(start, start, reason, "unresolved", None)

    def inline_waivers(self):
        """解析行内或紧邻上方的 // WAIVE[RULE_ID]: <具体理由> 块/组级例外标记。"""
        if self._inline_waivers is None:
            from .layout import processes

            proc_ranges = {}
            for opening, end in processes(self):
                if end is not None:
                    start_row = self.point(opening.start())["line"] - 1
                    end_row = self.point(end)["line"] - 1
                    proc_ranges[start_row] = end_row

            waivers = {}
            for comment in self.comments:
                match = INLINE_WAIVER.match(comment[0])
                if not match:
                    continue
                reason = (match[2] or "").strip()
                if not reason or not any(char.isalnum() for char in reason):
                    continue
                row = self.point(comment.start())["line"] - 1
                is_standalone = not self.text[self.starts[row]:comment.start()].strip()
                if not is_standalone:
                    covered = (row,)
                else:
                    target_row = row + 1
                    while target_row < len(self.lines):
                        ln = self.lines[target_row].strip()
                        code_ln = self.code_lines[target_row].strip()
                        if not ln or ln.startswith(("//====", "//----", "`")):
                            target_row = len(self.lines)
                            break
                        if code_ln and not re.fullmatch(r"(?:\(\*.*?\*\)[ \t]*)+", code_ln):
                            break
                        target_row += 1
                    if target_row >= len(self.lines):
                        continue
                    if re.match(r"(?:(?:macro)?module|package|interface)\b", self.code_lines[target_row].lstrip()):
                        continue
                    if target_row in proc_ranges:
                        end_row = proc_ranges[target_row]
                    else:
                        stripped = self.code_lines[target_row].lstrip()
                        end_row = None
                        for kw, end_kw in (("generate", "endgenerate"), ("function", "endfunction"), ("task", "endtask")):
                            if re.match(rf"{kw}\b", stripped):
                                end_row = target_row
                                for r in range(target_row + 1, len(self.code_lines)):
                                    if re.match(rf"\s*{end_kw}\b", self.code_lines[r]):
                                        end_row = r
                                        break
                                break
                        if end_row is None:
                            end_row = target_row
                            while end_row + 1 < len(self.lines):
                                nxt_raw = self.lines[end_row + 1].strip()
                                nxt_code = self.code_lines[end_row + 1].strip()
                                if not nxt_raw or nxt_raw.startswith(("//====", "//----", "`")):
                                    break
                                if re.match(
                                    r"(?:always(?:_ff|_comb|_latch)?|generate|function|task|"
                                    r"end(?:module|package|interface|generate|function|task))\b",
                                    nxt_code,
                                ):
                                    break
                                end_row += 1
                    covered = range(row + 1, end_row + 1)

                for raw_id in match[1].split(","):
                    token = raw_id.strip()
                    if re.fullmatch(r"[A-Za-z]\d+[a-z]?", token):
                        rid = token[:1].upper() + token[1:].lower()
                        for cov_row in covered:
                            waivers.setdefault((cov_row, rid), reason)
            self._inline_waivers = waivers
        return self._inline_waivers


@lru_cache(maxsize=1)
def load_rules():
    """按文件名动态发现规则，目录整体移动后仍可加载。

    分类前缀有六个：`layout` / `naming` / `placement` / `construct` / `review` /
    **`other`**。最后那个是 2026-11-21 加的：`format_tidy/scripts/` 里有一批审计脚本
    （输入端口带默认值、运行期乘除、死 net、未连接输入…）既不属于排版也不属于命名，
    但它们同样能被机械判定，所以收进规则目录而不是留在外面变成一次性脚本。
    见 `format_tidy/scripts/ARCHIVE.md`。
    """
    found = {}
    for path in sorted(HOME.glob("fpga_rtl_format_check_*.py")):
        if not re.fullmatch(
                r"fpga_rtl_format_check_"
                r"(layout|naming|placement|construct|review|other)_[a-z]\d+[a-z]?",
                path.stem):
            continue
        module = importlib.import_module(path.stem)
        if module.RULE_ID in found:
            raise ValueError(f"规则编号重复：{module.RULE_ID}")
        found[module.RULE_ID] = module
    return found


def inspect(source, rule):
    if not source.eligible:
        return {"rule_id": rule.RULE_ID, "status": "not_applicable", "findings": []}
    if source.encoding_error is not None and rule.RULE_ID != "R01":
        findings = [source.uncertain("文件编码无效，无法可靠定位本规则。")]
    elif source.fragment and getattr(rule, "COMPLETE_UNIT", False):
        return {"rule_id": rule.RULE_ID, "status": "not_applicable", "findings": []}
    else:
        try:
            findings = list(rule.check(source))
        except Exception as error:
            findings = [source.uncertain(f"检查器异常：{type(error).__name__}：{error}")]
    waived = 0
    waivable_rule = (
        (rule.RULE_ID in WAIVABLE_RULES)
        or (rule.RULE_ID not in CORE_RULES and getattr(rule, "CATEGORY", "") not in {"layout", "placement"})
    )
    if findings and waivable_rule:
        waivers = source.inline_waivers()
        if waivers:
            kept = []
            for item in findings:
                if item.status == "warning" and (source.point(item.start)["line"] - 1, rule.RULE_ID) in waivers:
                    waived += 1
                else:
                    kept.append(item)
            findings = kept
    items = []
    for item in findings:
        entry = {"status": item.status, "warning_level": item.level, "reason": item.reason,
                 "start": source.point(item.start), "end": source.point(item.end)}
        if item.byte_range is not None:
            entry["byte_range"] = list(item.byte_range)
        elif source.encoding_error is None:
            entry["byte_range"] = [source.bytes_at(item.start), source.bytes_at(item.end)]
        elif rule.RULE_ID == "R01":
            entry["byte_range"] = [source.encoding_error, source.encoding_error + 1]
        items.append(entry)
    statuses = {item.status for item in findings}
    status = next((state for state in ("warning", "unresolved", "review", "advisory", "info", "not_applicable")
                   if state in statuses), "pass")
    result = {"rule_id": rule.RULE_ID, "title": rule.TITLE, "category": rule.CATEGORY, "coverage": rule.COVERAGE,
              "status": status, "findings": items}
    if waived:
        result["waived"] = waived
    return result


def candidates(paths):
    result = set()
    for path in paths:
        if not path.exists():
            raise ValueError(f"路径不存在：{path}")
        if path.is_file():
            result.add(path.resolve())
            continue
        for base, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d.lower() not in EXCLUDED and not d.lower().startswith(("_bak_", "_archive")))
            result.update((Path(base) / name).resolve() for name in names if Path(name).suffix.lower() in EXTENSIONS)
    return sorted(result)


def changed_files(root):
    """收集根目录下 Git 状态为新增或修改的现有文件路径。"""
    root = Path(root).resolve()
    top = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if top.returncode != 0:
        raise ValueError(f"无法获取 Git 仓库根目录：{top.stderr.strip() or root}")
    toplevel = Path(top.stdout.strip()).resolve()
    status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain=v1", "-z", "-uall", "--", "."],
        capture_output=True, check=False,
    )
    if status.returncode != 0:
        raise ValueError(f"无法获取 Git 变更列表：{status.stderr.decode('utf-8', 'replace').strip()}")
    tokens = status.stdout.split(b"\0")
    result = []
    seen = set()
    index = 0
    while index < len(tokens):
        entry = tokens[index]
        index += 1
        if not entry:
            continue
        text = entry.decode("utf-8", errors="surrogateescape")
        if len(text) < 4:
            continue
        code, rel = text[:2], text[3:]
        if code[0] in {"R", "C"} or code[1] in {"R", "C"}:
            if index < len(tokens):
                index += 1
        if code[0] == "D" or code[1] == "D":
            continue
        candidate = (toplevel / rel).resolve()
        if candidate.is_file() and candidate not in seen:
            seen.add(candidate)
            result.append(candidate)
    return sorted(result)


def report_path(path, root):
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:
        return path.as_posix()


def module_roots(root):
    """旧版 design_modules.json 清单已废止，统一基于目录扫描与 .fpga-workbench.json。"""
    return ()


def protocol_port_prefixes(root=None):
    """协议接口端口的前缀清单，可选从 .fpga-workbench.json 的 protocol_port_prefixes 读取。"""
    default = ("s_axi_", "m_axi_", "s_axil_", "m_axil_", "s_axis_", "m_axis_")
    inventory = (root if root is not None else PROJECT_ROOT) / ".fpga-workbench.json"
    if not inventory.is_file():
        return default
    try:
        data = json.loads(inventory.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default
    declared = data.get("protocol_port_prefixes")
    if not declared:
        return default
    return tuple(str(item).strip() for item in declared if str(item).strip()) or default


def project_context(root, explicit_root):
    """返回检查/整理使用的工程根。"""
    return root


def scan_root(paths, explicit_root):
    """计算报告相对路径的基准，检查和整理使用同样的选择逻辑。"""
    if explicit_root is not None:
        return explicit_root.resolve()
    if paths:
        return Path(os.path.commonpath([p.resolve() if p.is_dir() else p.resolve().parent for p in paths]))
    return Path.cwd()


def in_check_scope(path, relative_path, library=(), *, project_root=PROJECT_ROOT, include_stub=False):
    if path.suffix.lower() not in EXTENSIONS or (not include_stub and "_stub" in path.stem.lower()):
        return False
    if path.is_relative_to(project_root):
        parts = path.relative_to(project_root).parts
    else:
        parts = Path(relative_path).parts
    if any(part.lower() in EXCLUDED or part.lower().startswith(("_bak_", "_archive")) for part in parts):
        return False
    if library and not any(path.is_relative_to(folder) for folder in library):
        return False
    return True


def port_index_sources(paths):
    """只读端口依赖，非 FSK 的模块声明同样可作为绑定依据。"""
    for path in paths:
        if path.suffix.lower() not in {".v", ".sv"}:
            continue
        try:
            source = Source(path.read_bytes(), path.suffix, path.name)
        except OSError:
            continue
        if source.encoding_error is None:
            yield source


def run(argv=None, single=None):
    parser = argparse.ArgumentParser(description="检查 FSK 自有 RTL 的编写风格并输出 UTF-8 JSON。")
    parser.add_argument("paths", nargs="*", type=Path, help="源码文件或目录")
    parser.add_argument("--root", type=Path, help="报告相对路径的基准，也是默认扫描位置")
    parser.add_argument("--rule", action="append", help="只运行所选规则，可重复指定")
    parser.add_argument("--profile", choices=("hw", "core", "habits", "gate", "full"), help="选择硬件红线(hw)、核心门禁(core)、编写习惯(habits)、合并门禁(gate=core+habits)或完整检查(full)")
    parser.add_argument("--json", action="store_true", help="向标准输出写 JSON，仅显式指定 --output 时保存报告")
    parser.add_argument("--output", type=Path, help="指定报告文件，库内默认使用 logs，跨工程使用扫描根下的 build/tmp/format_tidy")
    parser.add_argument("--waivers", type=Path, help="已确认的局部例外 JSON 文件")
    parser.add_argument("--cache", action="store_true", help="使用 logs 中的内容校验快照")
    parser.add_argument("--changed", action="store_true", help="只检查 Git 工作区中新增或修改的库内 RTL 文件")
    args = parser.parse_args(argv)
    if args.profile and (single or args.rule):
        parser.error("--profile 与显式规则选择不能同时使用。")
    if args.output and (args.output.suffix.lower() != ".json" or (args.waivers and args.output.resolve() == args.waivers.resolve())):
        parser.error("报告路径须为独立的 .json 文件。")
    try:
        root = scan_root(args.paths, args.root)
    except ValueError:
        parser.error("多个盘符的源码没有共同相对路径基准，请指定 --root。")
    rules = load_rules()
    profile = "selected" if single or args.rule else args.profile or "full"
    if single:
        ids = expand_rule_ids([single])
    elif args.rule:
        ids = expand_rule_ids(args.rule)
    else:
        ids = list(
            HW_CRITICAL_RULES if profile == "hw"
            else CORE_RULES if profile == "core"
            else HABITS_RULES if profile == "habits"
            else (CORE_RULES + HABITS_RULES) if profile == "gate"
            else rules
        )
    active_ids = frozenset(ids)
    unknown = set(ids) - rules.keys()
    if unknown:
        parser.error(f"未知规则：{', '.join(sorted(unknown))}")
    try:
        root = root.resolve()
        project = project_context(root, args.root is not None)
        library = module_roots(project)
        if args.changed:
            changed = changed_files(root)
            if args.paths:
                allowed = set(candidates(args.paths))
                changed = [p for p in changed if p in allowed]
            paths = [p for p in changed if in_check_scope(p, report_path(p, root), library, project_root=project)]
        else:
            paths = candidates(args.paths or library or [root])
        waivers = read_waivers(args.waivers, rules)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.error(str(error))
    local_library = project == PROJECT_ROOT and (project / "format_tidy/design_modules.json").is_file()
    log_dir = HOME / "logs" if local_library else root / "build/tmp/format_tidy"
    snapshot = log_dir / ".snapshot.json.gz"
    fixed_ports = input_ports = parameterized_ports = None
    dependency_paths = ()
    if {"V21", "O02", "R65"} & active_ids:
        dependency_roots = library or ([root] if args.root is not None else [])
        project_paths = candidates(dependency_roots) if dependency_roots and (args.paths or args.changed) else []
        index_candidates = set(paths)
        index_candidates.update(p for p in project_paths if p.is_relative_to(project))
        dependency_paths = tuple(sorted(p for p in index_candidates
                                        if in_check_scope(p, report_path(p, root), library, project_root=project,
                                                          include_stub=bool({"O02", "R65"} & active_ids))))
    if {"V21", "O02"} & active_ids:
        port_sources = list(port_index_sources(p for p in dependency_paths if "_stub" not in p.stem.lower()))
        if "V21" in active_ids:
            from .layout import index_instance_ports
            from fpga_rtl_format_check_construct_v21 import index_parameterized_ports
            fixed_ports, _ = index_instance_ports(port_sources)
            parameterized_ports = index_parameterized_ports(port_sources)
        if "O02" in active_ids:
            from fpga_rtl_format_check_other_o02 import index_input_ports
            input_ports = index_input_ports(port_sources)
    signature, previous = load_snapshot(snapshot, root, ids, waivers, (fixed_ports, input_ports, parameterized_ports),
                                        project=project, dependency_paths=dependency_paths) if args.cache else ("", {})
    report = {"schema_version": 1, "profile": profile, "rules": ids,
              "checker_signature": checker_signature(), "files": []}
    counts = Counter()
    for path in paths:
        record = {"path": report_path(path, root), "rules": []}
        report["files"].append(record)
        if not in_check_scope(path, record["path"], library, project_root=project):
            record.update(status="skipped", reason="扩展名或源码来源不在检查范围。")
        else:
            try:
                raw = path.read_bytes()
            except OSError as error:
                record.update(status="unresolved", reason=f"读取失败：{error.strerror}")
            else:
                digest = hashlib.sha256(raw).hexdigest()
                prior = previous.get(record["path"], {})
                if prior.get("sha256") == digest and prior.get("status") == "checked":
                    record.update(prior, cached=True)
                    counts["cached"] += 1
                    for result in record["rules"]:
                        counts.update(item["warning_level"] or item["status"] for item in result["findings"])
                elif not (source := Source(raw, path.suffix, path)).eligible:
                    record.update(status="skipped", reason="文件头必须具有唯一且完全匹配的 Author : FSK。")
                else:
                    source.project_root = project
                    source.selected_rules = active_ids
                    source.dependency_paths = dependency_paths
                    source.fixed_instance_ports = fixed_ports
                    source.parameterized_instance_ports = parameterized_ports
                    source.input_instance_ports = input_ports
                    record.update(status="checked", language="IEEE 1800-2017" if source.sv else "IEEE 1364-2001",
                                  sha256=digest)
                    for id in ids:
                        siblings = getattr(rules[id], "ALIASES", ())
                        if siblings and active_ids.issuperset(siblings):
                            record["rules"].append({"rule_id": id, "status": "not_applicable", "covered_by": list(siblings), "findings": []})
                            continue
                        result = inspect(source, rules[id])
                        record["rules"].append(result)
                        for item in result["findings"]:
                            key = (record["path"], id, item["start"]["line"], record["sha256"])
                            if item["warning_level"] == "serious" and key in waivers:
                                item["warning_level"] = "general"
                                item["exception"] = waivers[key]
                    for result in record["rules"]:
                        counts.update(item["warning_level"] or item["status"] for item in result["findings"])
        counts[record["status"]] += 1
    if not counts["checked"] and not args.changed:
        counts["unresolved"] += 1
        report["reason"] = "没有找到符合作者及范围条件的 RTL 文件。"
    for key in ("checked", "skipped", "serious", "general", "unresolved", "review", "advisory", "info"):
        counts.setdefault(key, 0)
    report["summary"] = dict(counts)
    if counts["serious"]:
        report["verdict"] = "needs_changes"
    elif counts["unresolved"] or counts["review"]:
        report["verdict"] = "incomplete"
    else:
        report["verdict"] = "pass"
    output = args.output
    if not args.json and output is None:
        output = log_dir / f"rtl_check_{datetime.now(timezone.utc):%Y%m%dT%H%M%S_%fZ}.json"
    if output is not None:
        save_json(output, report)
    if args.cache:
        eligible = {
            entry["path"]: entry for entry in report["files"]
            if entry["status"] == "checked" and not any(
                item["reason"].startswith("检查器异常") for rule in entry["rules"] for item in rule["findings"])
        }
        save_json(snapshot, {"signature": signature, "files": eligible}, compressed=True)
    if args.json:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"已检查 {counts['checked']}，跳过 {counts['skipped']}，严重 {counts['serious']}，"
              f"一般 {counts['general']}，待确认 {counts['review'] + counts['unresolved']}，提示 {counts['advisory']}。")
        print(f"报告：{output}")
    return 2 if report["verdict"] == "incomplete" else 1 if counts["serious"] else 0


def save_json(output, data, compressed=False):
    """在同目录生成报告并原子替换目标文件。"""
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as handle:
        temp = Path(handle.name)
    opener = gzip.open if compressed else open
    try:
        with opener(temp, "wt", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=None if compressed else 2)
            handle.write("\n")
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def checker_signature():
    """记录检查实现版本，供报告和快照判断证据是否过期。"""
    digest = hashlib.sha256()
    scripts = [*HOME.glob("fpga_rtl_format_check_*.py"), *Path(__file__).parent.glob("*.py")]
    for script in sorted(scripts):
        digest.update(script.relative_to(HOME).as_posix().encode("utf-8") + b"\0")
        digest.update(script.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def load_snapshot(path, root, ids, waivers, fixed_ports=None, *, project=None, dependency_paths=()):
    """源码内容之外按检查器版本、选择范围和例外失效。"""
    identity = [str(root.resolve()), str(project), ids, sorted(waivers.items()), fixed_ports]
    if "P1" in ids:
        identity.append(protocol_port_prefixes(project))
    if {"R65", "O02"}.intersection(ids):
        identity.append(load_rules()["R65"].cache_signature(project, dependency_paths=dependency_paths))
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    digest.update(checker_signature().encode("ascii"))
    signature = digest.hexdigest()
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            previous = json.load(handle)
        if previous.get("signature") == signature and isinstance(previous.get("files"), dict):
            return signature, previous["files"]
    except (OSError, ValueError, EOFError, AttributeError):
        pass
    return signature, {}


def read_waivers(path, rules):
    """例外绑定文件哈希、行和规则，变更后自动失效。"""
    if path is None:
        return {}
    entries = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, list):
        raise ValueError("例外文件须为 JSON 数组。")
    result = {}
    for entry in entries:
        if (not isinstance(entry, dict) or entry.get("rule_id") not in rules
                or not isinstance(entry.get("path"), str) or Path(entry["path"]).is_absolute()
                or type(entry.get("line")) is not int or entry["line"] <= 0
                or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256")))
                or not isinstance(entry.get("reason"), str) or not entry["reason"].strip()
                or not isinstance(entry.get("basis"), str) or not entry["basis"].strip()):
            raise ValueError("例外须包含有效相对路径、rule_id、line、sha256、reason 和 basis。")
        key = (entry["path"], entry["rule_id"], entry["line"], entry["sha256"])
        if key in result:
            raise ValueError("例外重复。")
        result[key] = {k: entry[k] for k in ("reason", "basis")}
    return result
