"""Sandboxed RTL single-point mutation sampler (standard library only).

Scans synthesizable SystemVerilog, masks comments/strings so mutations never
touch documentation or parameters, generates five classes of single-point
hardware mutants, samples them deterministically with capped critical-operator
priority and round-robin non-critical classes, and executes each mutant through
a user supplied simulation command inside an isolated sandbox directory:

* ``work_dir/mutated_rtl/<rtl_file_name>`` is the only RTL copy written.
* ``work_dir`` and slot paths are resolved to absolute paths before execution
  and reporting; ``--sim-cmd`` runs with the resolved ``work_dir`` as cwd.
* The original target RTL file is never modified (SHA256 verified unchanged).
* Timed-out simulations reclaim the whole process tree on Windows/POSIX.
* No file deletion API is used anywhere in this module.

Output is a structured JSON report with ``KILLED`` / ``SURVIVED`` / ``TIMEOUT``
statuses, kill rates and optional gate exit codes (``--min-kill-rate`` and
``--strict-critical``); ``critical_kill_rate`` is ``null`` when no critical
candidate exists.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
from pathlib import Path
import random
import re
import signal
import subprocess
import sys


TOOL_NAME = "workbench_rtl_mutator"

MUT_DROP_RST = "MUT_DROP_RST"
MUT_DROP_STALL_GUARD = "MUT_DROP_STALL_GUARD"
MUT_BOUNDARY_OP = "MUT_BOUNDARY_OP"
MUT_LOGIC_OP = "MUT_LOGIC_OP"
MUT_CONST_FLIP = "MUT_CONST_FLIP"

CRITICAL_OPERATORS = (MUT_DROP_RST, MUT_DROP_STALL_GUARD)
NON_CRITICAL_OPERATORS = (MUT_BOUNDARY_OP, MUT_LOGIC_OP, MUT_CONST_FLIP)
ALL_OPERATORS = CRITICAL_OPERATORS + NON_CRITICAL_OPERATORS

DEFAULT_MAX_MUTANTS = 12
DEFAULT_SEED = 42
DEFAULT_TIMEOUT = 60

_RESET_IDENT_RE = re.compile(
    r"(?:^|_)(?:rst|reset|areset|rstn|resetn|arst)(?:_|$|\d)", re.I
)
_STALL_TERM_RE = re.compile(r"(?:^|_)(?:t?ready|stall)(?:_|$)", re.I)
_STALL_AND_RE = re.compile(
    r"&&\s*(?P<term>\([ \t]*[!~]?[ \t]*[A-Za-z_]\w*[ \t]*\)|[!~]?[ \t]*[A-Za-z_]\w*)"
    r"(?![\w(\[.])"
)
_BOUNDARY_OP_RE = re.compile(r">=|<=|==|!=|>|<")
_LOGIC_OP_RE = re.compile(r"&&|\|\|")
_CONST_RE = re.compile(r"(?i)\b1'b[01]\b")
_SKIP_KEYWORD_RE = re.compile(r"\b(?:localparam|parameter|typedef|import)\b")
_IF_RE = re.compile(r"\bif\b")
_FOR_WHILE_RE = re.compile(r"\b(?:for|while)\b")
_BLOCKING_ASSIGN_RE = re.compile(r"(?<![<>=!+\-*/%&|^~])=(?!=)")

_BOUNDARY_FLIP = {
    ">=": ">",
    "<=": "<",
    "==": "!=",
    "!=": "==",
    ">": ">=",
    "<": "<=",
}


class MutatorError(RuntimeError):
    """Raised for configuration, scanning or execution errors."""


def mask_source(text: str) -> str:
    """Return a same-length copy with comments and string literals blanked."""
    chars = list(text)
    length = len(text)
    index = 0
    state = "code"
    while index < length:
        ch = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                chars[index] = " "
                chars[index + 1] = " "
                index += 2
                state = "line_comment"
                continue
            if ch == "/" and nxt == "*":
                chars[index] = " "
                chars[index + 1] = " "
                index += 2
                state = "block_comment"
                continue
            if ch == '"':
                chars[index] = " "
                index += 1
                state = "string"
                continue
            index += 1
            continue
        if state == "line_comment":
            if ch in "\r\n":
                state = "code"
                index += 1
                continue
            chars[index] = " "
            index += 1
            continue
        if state == "block_comment":
            if ch == "*" and nxt == "/":
                chars[index] = " "
                chars[index + 1] = " "
                index += 2
                state = "code"
                continue
            if ch in "\r\n":
                index += 1
                continue
            chars[index] = " "
            index += 1
            continue
        if state == "string":
            if ch == "\\" and index + 1 < length:
                chars[index] = " "
                if text[index + 1] not in "\r\n":
                    chars[index + 1] = " "
                index += 2
                continue
            if ch == '"':
                chars[index] = " "
                index += 1
                state = "code"
                continue
            if ch in "\r\n":
                state = "code"
                index += 1
                continue
            chars[index] = " "
            index += 1
            continue
    return "".join(chars)


def _skip_spans(masked: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _SKIP_KEYWORD_RE.finditer(masked):
        start = match.start()
        if any(span_start <= start < span_end for span_start, span_end in spans):
            continue
        semicolon = masked.find(";", match.end())
        end = semicolon + 1 if semicolon != -1 else len(masked)
        spans.append((start, end))
    return spans


def _in_spans(position: int, spans) -> bool:
    return any(start <= position < end for start, end in spans)


def _overlaps(start: int, end: int, spans) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end in spans)


def _find_if_conditions(masked: str):
    """Yield ``(if_start, open_paren, close_paren, condition_text)``."""
    results = []
    length = len(masked)
    for match in _IF_RE.finditer(masked):
        cursor = match.end()
        while cursor < length and masked[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= length or masked[cursor] != "(":
            continue
        depth = 0
        scan = cursor
        while scan < length:
            ch = masked[scan]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    results.append(
                        (match.start(), cursor, scan, masked[cursor + 1 : scan])
                    )
                    break
            scan += 1
    return results


def _adjust_ternary_condition_start(masked: str, start: int, question_pos: int) -> int:
    """Skip a leading LHS assignment operator (``=`` or ``<=``) in a statement."""
    depth = 0
    index = start
    while index < question_pos:
        ch = masked[index]
        if ch == "(":
            depth += 1
            index += 1
            continue
        if ch == ")":
            if depth > 0:
                depth -= 1
            index += 1
            continue
        if depth == 0:
            if ch == "=":
                prev = masked[index - 1] if index > 0 else ""
                nxt = masked[index + 1] if index + 1 < len(masked) else ""
                if nxt != "=" and prev not in "<>=!":
                    return index + 1
            if (
                ch == "<"
                and index + 1 < question_pos
                and masked[index + 1] == "="
                and (index == 0 or masked[index - 1] not in "<>=-")
            ):
                return index + 2
        index += 1
    return start


def _ternary_condition_start(masked: str, question_pos: int) -> int:
    depth = 0
    index = question_pos - 1
    length = len(masked)
    statement_start = 0
    needs_adjust = True
    while index >= 0:
        ch = masked[index]
        if ch == ")":
            depth += 1
            index -= 1
            continue
        if ch == "(":
            if depth > 0:
                depth -= 1
                index -= 1
                continue
            statement_start = index + 1
            needs_adjust = False
            break
        if depth == 0:
            if ch in ";{},?:\r\n":
                statement_start = index + 1
                break
            if ch == "=":
                prev = masked[index - 1] if index > 0 else ""
                nxt = masked[index + 1] if index + 1 < length else ""
                if nxt != "=" and prev not in "<>!=":
                    statement_start = index + 1
                    needs_adjust = False
                    break
            if ch.isalpha() or ch == "_":
                word_end = index
                word_start = index
                while word_start - 1 >= 0 and (
                    masked[word_start - 1].isalnum() or masked[word_start - 1] == "_"
                ):
                    word_start -= 1
                word = masked[word_start : word_end + 1]
                if word in {
                    "begin",
                    "end",
                    "assign",
                    "if",
                    "else",
                    "always",
                    "always_ff",
                    "always_comb",
                    "always_latch",
                    "return",
                    "case",
                }:
                    statement_start = index + 1
                    break
                index = word_start - 1
                continue
        index -= 1
    if needs_adjust:
        statement_start = _adjust_ternary_condition_start(
            masked, statement_start, question_pos
        )
    return statement_start


def _comparison_context_spans(masked: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    header_spans: list[tuple[int, int]] = []
    for _if_start, open_paren, close_paren, _condition in _find_if_conditions(masked):
        spans.append((open_paren + 1, close_paren))
        header_spans.append((open_paren, close_paren + 1))
    for match in re.finditer(r"\bassign\b", masked):
        semicolon = masked.find(";", match.end())
        end = semicolon + 1 if semicolon != -1 else len(masked)
        spans.append((match.start(), end))
    for match in re.finditer(r"\?", masked):
        start = _ternary_condition_start(masked, match.start())
        if start < match.start():
            spans.append((start, match.start()))
    # for/while 条件与过程块阻塞赋值 '=' 右侧表达式同样允许比较边界变异
    for match in _FOR_WHILE_RE.finditer(masked):
        cursor = match.end()
        while cursor < len(masked) and masked[cursor] in " \t\r\n":
            cursor += 1
        if cursor >= len(masked) or masked[cursor] != "(":
            continue
        depth = 0
        scan = cursor
        while scan < len(masked):
            ch = masked[scan]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    spans.append((cursor + 1, scan))
                    header_spans.append((cursor, scan + 1))
                    break
            scan += 1
    for match in _BLOCKING_ASSIGN_RE.finditer(masked):
        pos = match.start()
        if any(hs <= pos < he for hs, he in header_spans):
            continue
        depth = 0
        scan = match.end()
        end = len(masked)
        while scan < len(masked):
            ch = masked[scan]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    end = scan
                    break
                depth -= 1
            elif ch == ";" and depth == 0:
                end = scan
                break
            scan += 1
        if match.end() < end:
            spans.append((match.end(), end))
    return spans


def _in_ternary_true_branch(masked: str, offset: int) -> bool:
    """Return True if ``offset`` sits after an unmatched ``?`` in the same statement."""
    depth = 0
    colon_balance = 0
    scan = offset - 1
    while scan >= 0:
        ch = masked[scan]
        if ch in ")]}":
            depth += 1
        elif ch in "([{":
            if depth == 0:
                return False
            depth -= 1
        elif depth == 0:
            if ch == ";":
                return False
            if ch == ":":
                colon_balance += 1
            elif ch == "?":
                if colon_balance == 0:
                    return True
                colon_balance -= 1
        scan -= 1
    return False


def _is_case_label_constant(masked: str, start: int, end: int) -> bool:
    """Detect ``1'b0:`` or constants inside a comma separated case label list."""
    if _in_ternary_true_branch(masked, start):
        return False
    index = end
    length = len(masked)
    while index < length and masked[index] in " \t\r\n":
        index += 1
    if index < length and masked[index] == ":":
        return True
    if index >= length or masked[index] != ",":
        return False
    scan = index
    depth = 0
    while scan < length:
        ch = masked[scan]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                return False
            depth -= 1
        elif depth == 0:
            if ch == ":":
                return True
            if ch in ";?=":
                return False
        scan += 1
    return False


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for index, ch in enumerate(text):
        if ch == "\n":
            starts.append(index + 1)
    return starts


def _line_number(starts: list[int], offset: int) -> int:
    return bisect.bisect_right(starts, offset)


def _has_reset_identifier(condition: str) -> bool:
    for ident in re.findall(r"[A-Za-z_]\w*", condition):
        if _RESET_IDENT_RE.search(ident):
            return True
    return False


def _has_stall_term(term: str) -> bool:
    for ident in re.findall(r"[A-Za-z_]\w*", term):
        if _STALL_TERM_RE.search(ident):
            return True
    return False


def _operator_boundary_ok(masked: str, pos: int, operator: str) -> bool:
    prev = masked[pos - 1] if pos > 0 else ""
    nxt = masked[pos + len(operator)] if pos + len(operator) < len(masked) else ""
    if operator == ">=":
        if prev in "<>=-+" or nxt == "=":
            return False
    elif operator == "<=":
        if prev in "<>=-+" or nxt == "=":
            return False
    elif operator == "==":
        if prev == "=" or nxt == "=" or prev == "!":
            return False
    elif operator == "!=":
        if prev == "=" or nxt == "=":
            return False
    elif operator == ">":
        if prev in "<>=-" or nxt in "<>=":
            return False
    elif operator == "<":
        if prev in "<>=-" or nxt in "<>=":
            return False
    return True


def scan_mutants(text: str) -> list[dict]:
    """Generate all single-point mutation candidates with source offsets."""
    masked = mask_source(text)
    skip_spans = _skip_spans(masked)
    starts = _line_starts(text)
    context_spans = _comparison_context_spans(masked)
    candidates: list[dict] = []
    seen = set()

    def add_candidate(operator: str, start: int, end: int, before: str, after: str):
        if start < 0 or end <= start or end > len(text):
            return
        if _overlaps(start, end, skip_spans) or _in_spans(start, skip_spans):
            return
        key = (operator, start, end, after)
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "operator": operator,
                "line": _line_number(starts, start),
                "start": start,
                "end": end,
                "before": before,
                "after": after,
            }
        )

    # 1) MUT_DROP_RST: reset condition inside if (...) replaced with 1'b0.
    for if_start, open_paren, close_paren, condition in _find_if_conditions(masked):
        if _in_spans(if_start, skip_spans):
            continue
        if not _has_reset_identifier(condition):
            continue
        end = close_paren + 1
        add_candidate(
            MUT_DROP_RST,
            if_start,
            end,
            text[if_start:end],
            "if (1'b0)",
        )

    # 2) MUT_DROP_STALL_GUARD: ready/stall guarded && term -> 1'b1.
    for match in _STALL_AND_RE.finditer(masked):
        term = match.group("term")
        if not _has_stall_term(term):
            continue
        start = match.start()
        end = match.end()
        if _in_spans(start, skip_spans):
            continue
        add_candidate(
            MUT_DROP_STALL_GUARD,
            start,
            end,
            text[start:end],
            "&& 1'b1",
        )

    # 3) MUT_BOUNDARY_OP: comparisons only (never nonblocking 'q <= d;').
    for match in _BOUNDARY_OP_RE.finditer(masked):
        operator = match.group(0)
        pos = match.start()
        if _in_spans(pos, skip_spans):
            continue
        if not _operator_boundary_ok(masked, pos, operator):
            continue
        if operator in {">=", "<=", ">", "<"}:
            if not _in_spans(pos, context_spans):
                continue
        else:
            # '=='/'!=' are comparison tokens without assignment ambiguity,
            # but still avoid declarations/parameters (already skipped).
            if not _operator_boundary_ok(masked, pos, operator):
                continue
        after = _BOUNDARY_FLIP[operator]
        add_candidate(MUT_BOUNDARY_OP, pos, pos + len(operator), operator, after)

    # 4) MUT_LOGIC_OP: && <-> ||.
    for match in _LOGIC_OP_RE.finditer(masked):
        pos = match.start()
        if _in_spans(pos, skip_spans):
            continue
        operator = match.group(0)
        after = "||" if operator == "&&" else "&&"
        add_candidate(MUT_LOGIC_OP, pos, pos + 2, operator, after)

    # 5) MUT_CONST_FLIP: 1'b1 <-> 1'b0，跳过 case 标签常量避免重复标签。
    for match in _CONST_RE.finditer(masked):
        pos = match.start()
        if _in_spans(pos, skip_spans):
            continue
        if _is_case_label_constant(masked, pos, match.end()):
            continue
        token = match.group(0)
        flipped = token[:-1] + ("0" if token[-1] == "1" else "1")
        add_candidate(MUT_CONST_FLIP, pos, match.end(), token, flipped)

    candidates.sort(key=lambda item: (item["start"], item["end"], item["operator"]))
    return candidates


def select_mutants(candidates: list[dict], max_mutants: int, seed: int) -> list[dict]:
    """Stratified deterministic sample with capped critical-operator priority."""
    if max_mutants <= 0:
        return []
    groups: dict[str, list[dict]] = {op: [] for op in ALL_OPERATORS}
    for candidate in candidates:
        groups.setdefault(candidate["operator"], []).append(candidate)
    rng = random.Random(seed)
    for operator in ALL_OPERATORS:
        rng.shuffle(groups.get(operator, []))

    selected: list[dict] = []
    slots = int(max_mutants)

    def fill_round_robin(operators, limit: int):
        nonlocal slots
        indexes = {op: 0 for op in operators}
        added = 0
        progressed = True
        while slots > 0 and progressed and added < limit:
            progressed = False
            for operator in operators:
                if slots <= 0 or added >= limit:
                    break
                bucket = groups.get(operator, [])
                index = indexes[operator]
                if index < len(bucket):
                    selected.append(bucket[index])
                    indexes[operator] = index + 1
                    slots -= 1
                    added += 1
                    progressed = True

    critical_limit = min(int(max_mutants), max(2, int(max_mutants) // 2))
    fill_round_robin(CRITICAL_OPERATORS, critical_limit)
    fill_round_robin(NON_CRITICAL_OPERATORS, slots)
    return selected


def _manifest_kind(path: Path) -> str | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get("kind"), str):
        return data["kind"].strip().lower()
    return None


def resolve_work_dir(rtl_path: Path, work_dir: Path | None) -> Path:
    if work_dir is not None:
        return Path(work_dir).resolve()
    rtl = Path(rtl_path).resolve()
    if rtl.parent.name.lower() != "rtl":
        raise MutatorError(
            "未提供 --work-dir，且目标 RTL 不位于 <subsystem>/<mod>/rtl/；"
            "请显式传入 --work-dir 以避免在受控目录写入临时产物。"
        )
    module_dir = rtl.parent.parent
    subsystem_dir = module_dir.parent
    module_manifest = module_dir / ".fpga-workbench.json"
    subsystem_manifest = subsystem_dir / ".fpga-workbench.json"
    if (
        subsystem_dir == module_dir
        or _manifest_kind(module_manifest) != "module"
        or _manifest_kind(subsystem_manifest) != "subsystem"
    ):
        raise MutatorError(
            "未提供 --work-dir，且目标目录缺少模块 kind=module 或子系统 kind=subsystem 的 "
            ".fpga-workbench.json 严格清单；请显式传入 --work-dir 指定隔离沙箱目录。"
        )
    return (subsystem_dir / "build" / module_dir.name / "verif" / "mutate").resolve()


def split_command(template: str) -> list[str]:
    """Split a command template without shell=True, preserving Windows paths."""
    tokens: list[str] = []
    current: list[str] = []
    quote = None
    index = 0
    length = len(template)
    while index < length:
        ch = template[index]
        if quote is not None:
            if ch == "\\" and index + 1 < length and template[index + 1] == quote:
                current.append(quote)
                index += 2
                continue
            if ch == quote:
                quote = None
                index += 1
                continue
            current.append(ch)
            index += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            index += 1
            continue
        if ch.isspace():
            if current:
                tokens.append("".join(current))
                current = []
            index += 1
            continue
        if ch == "\\" and index + 1 < length and template[index + 1] in ("'", '"'):
            current.append(template[index + 1])
            index += 2
            continue
        current.append(ch)
        index += 1
    if quote is not None:
        raise MutatorError("--sim-cmd 引号未闭合。")
    if current:
        tokens.append("".join(current))
    return tokens


def build_sim_argv(template: str, mutated_file: Path, work_dir: Path) -> list[str]:
    tokens = split_command(template)
    if not tokens:
        raise MutatorError("--sim-cmd 为空，无法执行仿真。")
    argv = []
    for token in tokens:
        argv.append(
            token.replace("{mutated_file}", str(mutated_file)).replace(
                "{work_dir}", str(work_dir)
            )
        )
    return argv


def _read_text_exact(path: Path) -> str:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return handle.read()


def _write_text_exact(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _summarize_output(stdout: str, stderr: str) -> str:
    text = (stderr or "").strip() or (stdout or "").strip()
    return " ".join(text.split())[:400]


def _run_sim(argv: list[str], work_dir: Path, timeout: int):
    """Return ``(status, returncode, output_summary)``."""
    popen_kwargs = {
        "shell": False,
        "cwd": str(work_dir),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
    except OSError as exc:
        raise MutatorError(
            f"无法启动仿真命令 {argv[0] if argv else ''}：{exc}"
        ) from exc
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (OSError, ProcessLookupError):
                try:
                    proc.kill()
                except OSError:
                    pass
        try:
            stdout, stderr = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
        proc.wait()
        return "TIMEOUT", None, _summarize_output(stdout, stderr)
    proc.wait()
    status = "OK" if proc.returncode == 0 else "FAIL"
    return status, proc.returncode, _summarize_output(stdout, stderr)


def _public_mutant(mutant: dict, status: str, returncode) -> dict:
    return {
        "id": mutant.get("id"),
        "operator": mutant["operator"],
        "line": mutant["line"],
        "before": mutant["before"],
        "after": mutant["after"],
        "status": status,
        "returncode": returncode,
    }


def _build_report(
    *,
    rtl_path: Path,
    work_dir: Path | None,
    baseline_passed,
    total_candidates: int,
    selected: list[dict],
    mutant_entries: list[dict],
    sha_before: str,
    sha_after: str,
    seed: int,
    max_mutants: int,
    dry_run: bool,
) -> dict:
    killed = sum(1 for item in mutant_entries if item["status"] == "KILLED")
    survived = sum(1 for item in mutant_entries if item["status"] == "SURVIVED")
    timeout_count = sum(1 for item in mutant_entries if item["status"] == "TIMEOUT")
    selected_count = len(selected)
    evaluated = killed + survived + timeout_count
    kill_rate = (killed / evaluated) if evaluated else 0.0
    critical = [
        item
        for item in mutant_entries
        if item["operator"] in CRITICAL_OPERATORS
    ]
    critical_total = len(critical)
    critical_killed = sum(1 for item in critical if item["status"] == "KILLED")
    critical_kill_rate = (
        critical_killed / critical_total if critical_total else None
    )
    return {
        "tool": TOOL_NAME,
        "rtl_file": str(rtl_path),
        "work_dir": str(work_dir) if work_dir is not None else None,
        "baseline_passed": baseline_passed,
        "total_candidates": total_candidates,
        "selected_count": selected_count,
        "killed": killed,
        "survived": survived,
        "timeout": timeout_count,
        "kill_rate": kill_rate,
        "critical_total": critical_total,
        "critical_killed": critical_killed,
        "critical_kill_rate": critical_kill_rate,
        "mutants": mutant_entries,
        "seed": seed,
        "max_mutants": max_mutants,
        "dry_run": dry_run,
        "rtl_sha256_before": sha_before,
        "rtl_sha256_after": sha_after,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="安全沙箱 RTL 单点变异抽检器（标准库零依赖）",
        allow_abbrev=False,
    )
    parser.add_argument("rtl_file", type=Path, help="目标 RTL 文件（.sv/.v）")
    parser.add_argument("--dry-run", action="store_true", help="仅扫描并列出抽样变异体，不运行仿真")
    parser.add_argument("--sim-cmd", default=None, help="仿真命令模板，支持 {mutated_file} 与 {work_dir}")
    parser.add_argument("--work-dir", type=Path, default=None, help="隔离沙箱目录")
    parser.add_argument("--max-mutants", type=int, default=DEFAULT_MAX_MUTANTS, help="抽样变异体上限（默认 12）")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="确定性抽样种子（默认 42）")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="单个变异体仿真超时秒数（默认 60）")
    parser.add_argument("--min-kill-rate", type=float, default=None, help="杀伤率门禁下限（如 0.85）")
    parser.add_argument("--strict-critical", action="store_true", help="任一关键变异体存活则退出码 1")
    parser.add_argument("--json", action="store_true", help="输出 UTF-8 JSON")
    parser.add_argument("-o", "--output", type=Path, default=None, help="将 JSON 报告写入文件")
    return parser


def _render_text(report: dict, dry_run: bool) -> None:
    if dry_run:
        print(
            f"[RTL 变异抽检] 候选={report['total_candidates']} "
            f"抽样={report['selected_count']}（dry-run，未运行仿真）"
        )
        for item in report["mutants"]:
            print(
                f"{item['id']} {item['operator']} L{item['line']}: "
                f"{item['before']} -> {item['after']}"
            )
        return
    critical_rate = report["critical_kill_rate"]
    critical_text = "N/A" if critical_rate is None else f"{critical_rate:.3f}"
    print(
        f"[RTL 变异抽检] 基线={'PASS' if report['baseline_passed'] else 'FAIL'} "
        f"候选={report['total_candidates']} 抽样={report['selected_count']} "
        f"KILLED={report['killed']} SURVIVED={report['survived']} "
        f"TIMEOUT={report['timeout']} 杀伤率={report['kill_rate']:.3f} "
        f"关键杀伤率={critical_text}"
    )
    for item in report["mutants"]:
        print(
            f"- {item['id']} {item['operator']} L{item['line']} "
            f"[{item['status']}] rc={item['returncode']}"
        )


def _emit_json(report: dict, args) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output is not None:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with open(output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.write("\n")
    if args.json:
        if hasattr(sys.stdout, "reconfigure"):
            try:
                sys.stdout.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
        print(text)


def _validate_rtl_path(path: Path) -> None:
    if not path.is_file():
        raise MutatorError(f"目标 RTL 文件不存在：{path}")
    if path.suffix.lower() not in {".sv", ".v"}:
        raise MutatorError(f"目标文件必须是 .sv 或 .v：{path}")


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    rtl_path = Path(args.rtl_file).resolve()
    try:
        _validate_rtl_path(rtl_path)
        if args.dry_run:
            if args.work_dir is not None:
                work_dir = Path(args.work_dir).resolve()
            else:
                try:
                    work_dir = resolve_work_dir(rtl_path, None)
                except MutatorError:
                    work_dir = None
        else:
            work_dir = resolve_work_dir(rtl_path, args.work_dir)
        if not args.dry_run and not args.sim_cmd:
            raise MutatorError("非 --dry-run 模式必须提供 --sim-cmd。")
        if args.timeout <= 0:
            raise MutatorError("--timeout 必须为正整数。")
        if args.max_mutants < 0:
            raise MutatorError("--max-mutants 不能为负数。")
        original_text = _read_text_exact(rtl_path)
        sha_before = _sha256(rtl_path)
        candidates = scan_mutants(original_text)
        selected = select_mutants(candidates, args.max_mutants, args.seed)
        for index, mutant in enumerate(selected, start=1):
            mutant["id"] = f"M{index:03d}"

        if args.dry_run:
            entries = [
                _public_mutant(mutant, "DRY_RUN", None) for mutant in selected
            ]
            report = _build_report(
                rtl_path=rtl_path,
                work_dir=work_dir.resolve() if work_dir is not None else None,
                baseline_passed=None,
                total_candidates=len(candidates),
                selected=selected,
                mutant_entries=entries,
                sha_before=sha_before,
                sha_after=sha_before,
                seed=args.seed,
                max_mutants=args.max_mutants,
                dry_run=True,
            )
            if not args.json:
                _render_text(report, True)
            _emit_json(report, args)
            return 0

        work_dir = work_dir.resolve()
        slot_dir = (work_dir / "mutated_rtl").resolve()
        slot_dir.mkdir(parents=True, exist_ok=True)
        slot_file = (slot_dir / rtl_path.name).resolve()
        if slot_file == rtl_path:
            raise MutatorError(f"目标 RTL 位于沙箱槽位路径，拒绝原地覆写：{slot_file}")

        _write_text_exact(slot_file, original_text)
        baseline_argv = build_sim_argv(args.sim_cmd, slot_file, work_dir)
        baseline_status, baseline_rc, baseline_detail = _run_sim(
            baseline_argv, work_dir, args.timeout
        )
        if baseline_status != "OK":
            entries = [
                _public_mutant(mutant, "NOT_RUN", None) for mutant in selected
            ]
            report = _build_report(
                rtl_path=rtl_path,
                work_dir=work_dir,
                baseline_passed=False,
                total_candidates=len(candidates),
                selected=selected,
                mutant_entries=entries,
                sha_before=sha_before,
                sha_after=_sha256(rtl_path),
                seed=args.seed,
                max_mutants=args.max_mutants,
                dry_run=False,
            )
            if not args.json:
                _render_text(report, False)
            _emit_json(report, args)
            detail = f"；摘要：{baseline_detail}" if baseline_detail else ""
            print(
                f"[ERROR] 基线冒烟失败（status={baseline_status}, rc={baseline_rc}）"
                f"{detail}，拒绝计算变异杀伤率。",
                file=sys.stderr,
            )
            return 2

        entries: list[dict] = []
        for mutant in selected:
            mutated_text = (
                original_text[: mutant["start"]]
                + mutant["after"]
                + original_text[mutant["end"] :]
            )
            _write_text_exact(slot_file, mutated_text)
            sim_argv = build_sim_argv(args.sim_cmd, slot_file, work_dir)
            status, returncode, _detail = _run_sim(
                sim_argv, work_dir, args.timeout
            )
            if status == "TIMEOUT":
                mapped = "TIMEOUT"
            elif status == "FAIL":
                mapped = "KILLED"
            else:
                mapped = "SURVIVED"
            entries.append(_public_mutant(mutant, mapped, returncode))

        sha_after = _sha256(rtl_path)
        if sha_after != sha_before:
            raise MutatorError(
                "检测到目标 RTL 文件 SHA256 发生变化，变异器必须只读原始真源。"
            )
        report = _build_report(
            rtl_path=rtl_path,
            work_dir=work_dir,
            baseline_passed=True,
            total_candidates=len(candidates),
            selected=selected,
            mutant_entries=entries,
            sha_before=sha_before,
            sha_after=sha_after,
            seed=args.seed,
            max_mutants=args.max_mutants,
            dry_run=False,
        )
        if not args.json:
            _render_text(report, False)
        _emit_json(report, args)
    except MutatorError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"[ERROR] 变异抽检失败：{exc}", file=sys.stderr)
        return 2

    exit_code = 0
    if report["total_candidates"] == 0:
        if args.min_kill_rate is not None:
            print(
                "[WARN] 未扫描到任何可变异的候选点，--min-kill-rate 门禁不适用（按通过处理）。",
                file=sys.stderr,
            )
    elif args.min_kill_rate is not None and report["kill_rate"] < args.min_kill_rate:
        exit_code = 1
    if args.strict_critical:
        critical_survivors = [
            item
            for item in report["mutants"]
            if item["operator"] in CRITICAL_OPERATORS
            and item["status"] != "KILLED"
        ]
        if critical_survivors:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
