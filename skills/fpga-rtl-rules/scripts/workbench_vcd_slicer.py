"""Failed-waveform event-time slicer (standard library only).

Converts a VCD (or QuestaSim WLF via ``wlfman filter`` + ``wlf2vcd``) around a
failure timestamp into a compact, token-budgeted JSON document with:

* ``initial_state`` reconstructed from the last steady value before the window
* deduplicated transition ``events`` inside ``[window_start, window_end]``
* hard budget trimming that always emits valid JSON (signals first by debug
  priority, then events farthest from ``fail_time``) and sets ``truncated``.

The module never imports third-party packages and never deletes files; WLF
window artifacts are overwritten in fixed slots inside ``--work-dir`` (or in
``wave_slice_<pid>`` under a ``build/`` path, otherwise under the system temp
directory). The minimum token budget is 60 tokens.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


TOOL_NAME = "workbench_vcd_slicer"
DEFAULT_PRE = 150
DEFAULT_POST = 50
DEFAULT_MAX_SIGNALS = 12
DEFAULT_MAX_TOKENS = 400
MIN_MAX_TOKENS = 60
TOKENS_PER_CHAR = 4

_BIT_VALUE_RE = re.compile(r"^[01xXzZ_]+$")
_REAL_VALUE_RE = re.compile(
    r"^[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|nan|inf)$", re.I
)
_VEC_ATTACHED_RE = re.compile(r"^([bB][01xXzZ_]+)(.+)$")
_REAL_ATTACHED_RE = re.compile(
    r"^([rR][+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|nan|inf))(.+)$",
    re.I,
)

PRIORITY_ERROR = 0
PRIORITY_STATE = 1
PRIORITY_HANDSHAKE = 2
PRIORITY_CLOCK_RESET = 3
PRIORITY_OTHER = 4

_ERROR_RE = re.compile(r"err|fail|timeout|ovf|udf|stall|wdog", re.I)
_STATE_RE = re.compile(r"state|fsm", re.I)
_HANDSHAKE_RE = re.compile(r"valid|ready|last|sof|eol|fire", re.I)
_CLOCK_RESET_RE = re.compile(r"rst|clk", re.I)


class SlicerError(RuntimeError):
    """Raised for invalid input, parsing failures or missing Questa tools."""


class VcdParseError(SlicerError):
    """Raised when a VCD file is malformed or contains no declarations."""


def _compact_json(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def estimate_tokens(payload) -> int:
    text = payload if isinstance(payload, str) else _compact_json(payload)
    return int(math.ceil(len(text) / TOKENS_PER_CHAR))


def _apply_token_estimate(payload: dict) -> int:
    """Keep ``estimated_tokens`` consistent with the emitted compact JSON."""
    payload["estimated_tokens"] = 0
    for _ in range(32):
        tokens = estimate_tokens(payload)
        if payload["estimated_tokens"] == tokens:
            return tokens
        payload["estimated_tokens"] = tokens
    return int(payload["estimated_tokens"])


def signal_priority(name: str, leaf: str | None = None) -> int:
    target = str(leaf if leaf else name or "").lower()
    if _ERROR_RE.search(target):
        return PRIORITY_ERROR
    if _STATE_RE.search(target):
        return PRIORITY_STATE
    if _HANDSHAKE_RE.search(target):
        return PRIORITY_HANDSHAKE
    if _CLOCK_RESET_RE.search(target):
        return PRIORITY_CLOCK_RESET
    return PRIORITY_OTHER


def _leaf_name(full_name: str) -> str:
    return full_name.rsplit(".", 1)[-1]


def _match_pattern(pattern: str, full_name: str, leaf: str) -> bool:
    pat = str(pattern or "").strip()
    if not pat:
        return False
    if "[" in pat and pat.endswith("]"):
        # Allow ``data[7:0]`` style pattern to match either full or leaf name.
        pass
    candidates = {full_name.lower(), leaf.lower()}
    pat_low = pat.lower()
    for cand in candidates:
        if fnmatch.fnmatchcase(cand, pat_low):
            return True
        if pat_low in cand:
            return True
    return False


def _select_signals(declarations, patterns, max_signals: int, max_tokens: int):
    """Return selected signal tuples ``(name, sym_id, priority)``."""
    unique = []
    seen = set()
    for entry in declarations:
        name = entry["name"]
        if name in seen:
            continue
        seen.add(name)
        unique.append(entry)
    if patterns:
        selected = [
            entry
            for entry in unique
            if any(
                _match_pattern(pat, entry["name"], entry.get("leaf", _leaf_name(entry["name"])))
                for pat in patterns
            )
        ]
    else:
        indexed = list(enumerate(unique))
        indexed.sort(
            key=lambda item: (
                signal_priority(item[1]["name"], item[1].get("leaf")),
                item[0],
            )
        )
        selected = [entry for _, entry in indexed]
    # Reserve a small amount of budget: never select more than max_signals.
    limit = max(0, int(max_signals))
    return selected[:limit]


def _iter_vcd_tokens(path: Path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            for token in stripped.split():
                yield token


def _format_bits(raw: str) -> str:
    bits = str(raw or "").strip()
    if not bits:
        return "b"
    if any(ch in bits.lower() for ch in ("x", "z")):
        return "b" + bits
    try:
        return hex(int(bits, 2))
    except ValueError:
        return "b" + bits


def last_vcd_timestamp(path: Path) -> int:
    """Return the last real ``#<time>`` timestamp outside header/comments."""
    last = None
    header_done = False
    awaiting_enddef = False
    in_comment = False
    with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            tokens = stripped.split()
            if in_comment:
                if "$end" in tokens:
                    in_comment = False
                continue
            if not header_done:
                if "$comment" in tokens:
                    idx = tokens.index("$comment")
                    if "$end" not in tokens[idx + 1 :]:
                        in_comment = True
                    continue
                if "$enddefinitions" in tokens:
                    idx = tokens.index("$enddefinitions")
                    if "$end" in tokens[idx + 1 :]:
                        header_done = True
                    else:
                        awaiting_enddef = True
                    continue
                if awaiting_enddef and "$end" in tokens:
                    header_done = True
                    awaiting_enddef = False
                continue
            if "$comment" in tokens:
                idx = tokens.index("$comment")
                if "$end" not in tokens[idx + 1 :]:
                    in_comment = True
                continue
            match = re.match(r"^#(\d+)(?:\s|$)", stripped)
            if match:
                last = int(match.group(1))
    return 0 if last is None else last


def parse_vcd(
    path: Path,
    *,
    fail_time: int,
    pre: int,
    post: int,
    max_signals: int = DEFAULT_MAX_SIGNALS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    signal_patterns=None,
    source_override: str | None = None,
) -> dict:
    """Parse ``path`` and produce the sized, budgeted slicer payload."""
    path = Path(path)
    if int(pre) < 0 or int(post) < 0:
        raise SlicerError("--pre 与 --post 不能为负数。")
    if int(max_tokens) < MIN_MAX_TOKENS:
        raise SlicerError(f"--max-tokens 最小为 {MIN_MAX_TOKENS} tokens。")
    window_start = max(0, int(fail_time) - int(pre))
    window_end = int(fail_time) + int(post)
    patterns = [p.strip() for p in (signal_patterns or []) if str(p).strip()]

    tokens = _iter_vcd_tokens(path)
    timescale = ""
    scope_stack: list[str] = []
    declarations: list[dict] = []
    symbols: dict[str, list[dict]] = {}

    selected_names: list[str] = []
    selected_priority: dict[str, int] = {}
    sym_to_selected: dict[str, list[str]] = {}
    selection_done = False

    state: dict[str, str] = {}
    pre_state: dict[str, str] = {}
    initial_frozen = False
    initial_snapshot: dict[str, str] = {}

    events: list[dict] = []
    pending_time = None
    pending_changes: dict[str, str] = {}
    pending_prev: dict[str, str] = {}

    current_time = 0
    stopped = False

    def finalize_selection():
        nonlocal selection_done, selected_names
        if selection_done:
            return
        selection_done = True
        if not declarations:
            raise VcdParseError(f"VCD 文件未包含任何 $var 信号声明：{path}")
        chosen = _select_signals(declarations, patterns, max_signals, max_tokens)
        selected_names = [entry["name"] for entry in chosen]
        for entry in chosen:
            selected_priority[entry["name"]] = signal_priority(
                entry["name"], entry.get("leaf")
            )
            sym_to_selected.setdefault(entry["sym_id"], []).append(entry["name"])

    def flush_pending():
        nonlocal pending_time, pending_changes, pending_prev
        if pending_time is None:
            return
        changes = {
            name: value
            for name, value in pending_changes.items()
            if pending_prev.get(name) != value
        }
        if changes:
            events.append({"t": pending_time, "changes": changes})
        pending_time = None
        pending_changes = {}
        pending_prev = {}

    def record_change(sym_id: str, value: str):
        nonlocal initial_frozen, initial_snapshot, pending_time
        finalize_selection()
        names = sym_to_selected.get(sym_id)
        if not names:
            return
        if current_time < window_start:
            for name in names:
                state[name] = value
                pre_state[name] = value
            return
        if current_time > window_end:
            return
        if not initial_frozen:
            initial_frozen = True
            initial_snapshot = dict(pre_state)
        for name in names:
            prev = state.get(name)
            if prev != value:
                if pending_time is None or pending_time != current_time:
                    flush_pending()
                    pending_time = current_time
                if name not in pending_prev:
                    pending_prev[name] = prev
                pending_changes[name] = value
            state[name] = value

    def _consume_symbol_id(label: str) -> str:
        sym = next(tokens, None)
        if sym is None:
            raise VcdParseError(f"VCD {label}变更缺少 symbol ID")
        if sym.startswith("#") or sym.startswith("$"):
            raise VcdParseError(
                f"VCD {label}变更缺少 symbol ID（疑似误吞时间戳或指令：{sym}）"
            )
        return sym

    def _validate_symbol_id(sym: str, label: str) -> str:
        if not sym or sym.startswith("#") or sym.startswith("$"):
            raise VcdParseError(f"VCD {label}变更含非法 symbol ID：{sym!r}")
        return sym

    def process_change_token(token: str):
        if not token:
            return
        head = token[0]
        if head in "01xXzZ":
            if len(token) < 2:
                raise VcdParseError(f"VCD 标量变更缺少 symbol ID：{token}")
            record_change(token[1:], head.lower())
            return
        if head in "bB":
            stripped = token[1:]
            if _BIT_VALUE_RE.fullmatch(stripped):
                raw_bits = stripped
                sym = _consume_symbol_id("向量")
            else:
                attached = _VEC_ATTACHED_RE.match(token)
                if attached:
                    raw_bits = attached.group(1)[1:]
                    sym = _validate_symbol_id(attached.group(2), "向量")
                else:
                    raise VcdParseError(f"VCD 向量变更含非法值：{token}")
            if not raw_bits or not _BIT_VALUE_RE.fullmatch(raw_bits):
                raise VcdParseError(f"VCD 向量变更含非法值：{token}")
            record_change(sym, _format_bits(raw_bits))
            return
        if head in "rR":
            stripped = token[1:]
            if _REAL_VALUE_RE.fullmatch(stripped):
                raw_real = stripped
                sym = _consume_symbol_id("实数")
            else:
                attached = _REAL_ATTACHED_RE.match(token)
                if attached:
                    raw_real = attached.group(1)[1:]
                    sym = _validate_symbol_id(attached.group(2), "实数")
                else:
                    raise VcdParseError(f"VCD 实数变更含非法值：{token}")
            if not _REAL_VALUE_RE.fullmatch(raw_real):
                raise VcdParseError(f"VCD 实数变更含非法值：{token}")
            record_change(sym, raw_real)
            return
        raise VcdParseError(f"无法识别的 VCD 值变更 token：{token}")

    def consume_until_end(collect: list | None = None):
        while True:
            tok = next(tokens, None)
            if tok is None:
                return
            if tok == "$end":
                return
            if collect is not None:
                collect.append(tok)

    def process_change_block():
        while True:
            tok = next(tokens, None)
            if tok is None:
                return
            if tok == "$end":
                return
            if tok.startswith("$"):
                # Nested dump directives are not expected; skip to their $end.
                consume_until_end()
                continue
            process_change_token(tok)

    for token in tokens:
        if stopped:
            break
        if token.startswith("$"):
            directive = token.lower()
            if directive == "$timescale":
                values: list[str] = []
                consume_until_end(values)
                timescale = " ".join(values)
            elif directive == "$scope":
                values = []
                consume_until_end(values)
                if values:
                    scope_stack.append(values[-1])
            elif directive == "$upscope":
                consume_until_end()
                if scope_stack:
                    scope_stack.pop()
            elif directive == "$var":
                values = []
                consume_until_end(values)
                if len(values) >= 4:
                    try:
                        width = int(values[1])
                    except ValueError:
                        width = 1
                    sym_id = values[2]
                    ref = values[3] + "".join(values[4:])
                    full_name = ".".join([*scope_stack, ref])
                    entry = {
                        "name": full_name,
                        "leaf": ref,
                        "sym_id": sym_id,
                        "width": width,
                        "type": values[0],
                    }
                    declarations.append(entry)
                    symbols.setdefault(sym_id, []).append(entry)
            elif directive in {"$dumpvars", "$dumpall", "$dumpon", "$dumpoff"}:
                finalize_selection()
                process_change_block()
            elif directive == "$comment":
                consume_until_end()
            elif directive == "$enddefinitions":
                finalize_selection()
            elif directive == "$end":
                continue
            else:
                consume_until_end()
            continue

        if token.startswith("#"):
            try:
                new_time = int(token[1:])
            except ValueError as exc:
                raise VcdParseError(f"非法 VCD 时间戳：{token}") from exc
            if new_time > window_end:
                # All later timestamps are outside the window.
                flush_pending()
                stopped = True
                break
            current_time = new_time
            continue

        if not selection_done:
            finalize_selection()
        process_change_token(token)

    if not selection_done:
        finalize_selection()
    flush_pending()

    if not initial_frozen:
        initial_snapshot = dict(pre_state)

    initial_state = {
        name: initial_snapshot.get(name, "x") for name in selected_names
    }
    ordered_events = sorted(events, key=lambda item: item["t"])

    payload = {
        "tool": TOOL_NAME,
        "source": str(path) if source_override is None else str(source_override),
        "timescale": timescale,
        "fail_time": int(fail_time),
        "window": [window_start, window_end],
        "signals": list(selected_names),
        "initial_state": initial_state,
        "events": ordered_events,
        "truncated": False,
        "estimated_tokens": 0,
    }
    return _fit_budget(
        payload,
        selected_priority,
        int(max_tokens),
        int(fail_time),
    )


def _fit_budget(
    payload: dict,
    signal_priorities: dict[str, int],
    max_tokens: int,
    fail_time: int,
) -> dict:
    """Trim signals then far events until the compact JSON fits the budget."""
    _apply_token_estimate(payload)
    if payload["estimated_tokens"] <= max_tokens:
        return payload

    payload["truncated"] = True
    _apply_token_estimate(payload)
    signals = list(payload["signals"])
    initial = dict(payload["initial_state"])
    events = list(payload["events"])

    index_of = {name: idx for idx, name in enumerate(signals)}
    drop_order = sorted(
        signals,
        key=lambda name: (
            signal_priorities.get(name, PRIORITY_OTHER),
            index_of[name],
        ),
        reverse=True,
    )

    def drop_signal(name: str) -> None:
        nonlocal signals, events
        if name in signals:
            signals.remove(name)
        initial.pop(name, None)
        trimmed_events = []
        for event in events:
            changes = {
                key: value
                for key, value in event["changes"].items()
                if key != name
            }
            if changes:
                trimmed_events.append({"t": event["t"], "changes": changes})
        events = trimmed_events
        payload["signals"] = list(signals)
        payload["initial_state"] = {n: initial[n] for n in signals if n in initial}
        payload["events"] = events
        _apply_token_estimate(payload)

    # 1) Trim lowest-priority signals, keeping at least the top-priority one.
    for name in drop_order:
        if payload["estimated_tokens"] <= max_tokens or len(signals) <= 1:
            break
        drop_signal(name)

    # 2) Still over budget: drop events farthest from fail_time.
    if payload["estimated_tokens"] > max_tokens and events:
        removal_order = sorted(
            range(len(events)),
            key=lambda idx: (abs(events[idx]["t"] - fail_time), events[idx]["t"]),
            reverse=True,
        )

        def events_after_removing(count: int):
            removed = set(removal_order[:count])
            return [
                {"t": event["t"], "changes": dict(event["changes"])}
                for idx, event in enumerate(events)
                if idx not in removed
            ]

        low = 0
        high = len(events)
        while low < high:
            mid = (low + high) // 2
            payload["events"] = events_after_removing(mid)
            _apply_token_estimate(payload)
            if payload["estimated_tokens"] <= max_tokens:
                high = mid
            else:
                low = mid + 1
        payload["events"] = events_after_removing(low)
        _apply_token_estimate(payload)

    # 3) Last resort for extremely small budgets: drop remaining signals.
    if payload["estimated_tokens"] > max_tokens:
        for name in list(signals):
            if payload["estimated_tokens"] <= max_tokens:
                break
            drop_signal(name)

    # 4) Absolute floor: shorten the source path before giving up on the budget.
    if payload["estimated_tokens"] > max_tokens:
        source_text = str(payload.get("source", ""))
        for candidate in (Path(source_text).name, ""):
            if payload["estimated_tokens"] <= max_tokens:
                break
            if len(candidate) >= len(source_text):
                continue
            payload["source"] = candidate
            _apply_token_estimate(payload)

    payload["truncated"] = True
    return payload


def _probe_tool_paths(exe_name: str, questa_bin=None) -> list[Path]:
    exe = exe_name if exe_name.lower().endswith(".exe") else exe_name + ".exe"
    candidates: list[Path] = []
    if questa_bin:
        base = Path(questa_bin)
        if base.is_file():
            if base.name.lower() in (exe_name.lower(), f"{exe_name.lower()}.exe"):
                candidates.append(base)
            else:
                candidates.append(base.parent / exe)
                candidates.append(base.parent / exe_name)
        else:
            candidates.append(base / exe)
            candidates.append(base / exe_name)
    env_home = os.environ.get("QUESTA_HOME")
    if env_home:
        home = Path(env_home)
        candidates.append(home / "win64" / exe)
        candidates.append(home / "win64" / exe_name)
        candidates.append(home / exe)
        candidates.append(home / exe_name)
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        candidates.append(Path(directory) / exe)
        candidates.append(Path(directory) / exe_name)
    default_dir = Path(r"C:\questasim64_2024.1\win64")
    candidates.append(default_dir / exe)
    candidates.append(default_dir / exe_name)
    return candidates


def find_questa_tool(exe_name: str, questa_bin=None) -> Path | None:
    seen = set()
    for candidate in _probe_tool_paths(exe_name, questa_bin):
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _run_external(command: list[str], label: str) -> None:
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise SlicerError(f"无法启动 {label}：{exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise SlicerError(
            f"{label} 执行失败（退出码 {proc.returncode}）：{detail[:400]}"
        )


def _default_wlf_work_dir(input_file: Path) -> Path:
    resolved = Path(input_file).resolve()
    if any(part.lower() == "build" for part in resolved.parts):
        return resolved.parent / f"wave_slice_{os.getpid()}"
    return (
        Path(tempfile.gettempdir())
        / "fsk_wb_wave_slice"
        / f"run_{os.getpid()}"
    )


def slice_wlf(
    input_file: Path,
    *,
    fail_time: int | None,
    pre: int,
    post: int,
    work_dir: Path | None,
    questa_bin=None,
    max_signals: int = DEFAULT_MAX_SIGNALS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    signal_patterns=None,
    auto_window: bool = True,
) -> dict:
    input_file = Path(input_file)
    if not input_file.is_file():
        raise SlicerError(f"输入波形文件不存在：{input_file}")
    if int(pre) < 0 or int(post) < 0:
        raise SlicerError("--pre 与 --post 不能为负数。")
    if int(max_tokens) < MIN_MAX_TOKENS:
        raise SlicerError(f"--max-tokens 最小为 {MIN_MAX_TOKENS} tokens。")
    wlfman = find_questa_tool("wlfman", questa_bin)
    wlf2vcd = find_questa_tool("wlf2vcd", questa_bin)
    if wlfman is None or wlf2vcd is None:
        missing = []
        if wlfman is None:
            missing.append("wlfman.exe")
        if wlf2vcd is None:
            missing.append("wlf2vcd.exe")
        raise SlicerError(
            "未找到 QuestaSim 工具 "
            + " / ".join(missing)
            + "；请通过 --questa-bin、QUESTA_HOME/win64、PATH 或默认安装目录提供。"
        )
    slot_dir = (
        Path(work_dir) if work_dir is not None else _default_wlf_work_dir(input_file)
    )
    slot_dir.mkdir(parents=True, exist_ok=True)
    window_wlf = slot_dir / "window.wlf"
    window_vcd = slot_dir / "window.vcd"

    if fail_time is None:
        _run_external(
            [str(wlf2vcd), "-quiet", "-o", str(window_vcd), str(input_file)],
            "wlf2vcd",
        )
        fail_time = last_vcd_timestamp(window_vcd)

    window_start = max(0, int(fail_time) - int(pre))
    window_end = int(fail_time) + int(post)
    _run_external(
        [
            str(wlfman),
            "filter",
            "-begin",
            str(window_start),
            "-end",
            str(window_end),
            "-o",
            str(window_wlf),
            str(input_file),
        ],
        "wlfman filter",
    )
    _run_external(
        [str(wlf2vcd), "-quiet", "-o", str(window_vcd), str(window_wlf)],
        "wlf2vcd",
    )
    return parse_vcd(
        window_vcd,
        fail_time=fail_time,
        pre=pre,
        post=post,
        max_signals=max_signals,
        max_tokens=max_tokens,
        signal_patterns=signal_patterns,
        source_override=str(input_file),
    )


def resolve_window(
    fail_time: int,
    pre: int | None,
    post: int | None,
    clk_period: int,
) -> tuple[int, int, int]:
    """Return ``(effective_pre, effective_post, window_start)``."""
    eff_pre = pre
    eff_post = post
    if eff_pre is None:
        eff_pre = 15 * clk_period if clk_period and clk_period > 0 else DEFAULT_PRE
    if eff_post is None:
        eff_post = 5 * clk_period if clk_period and clk_period > 0 else DEFAULT_POST
    if int(eff_pre) < 0 or int(eff_post) < 0:
        raise SlicerError("--pre 与 --post 不能为负数。")
    return (
        int(eff_pre),
        int(eff_post),
        max(0, int(fail_time) - int(eff_pre)),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="将失败时刻附近的 VCD/WLF 波形切片为受 Token 预算控制的事件时间 JSON（标准库零依赖）",
        allow_abbrev=False,
    )
    parser.add_argument("input_file", type=Path, help="输入波形路径（.vcd 或 .wlf）")
    parser.add_argument("--fail-time", type=int, default=None, help="失败时刻（省略取最后一个时间戳）")
    parser.add_argument("--clk-period", type=int, default=0, help="时钟周期；>0 且未显式给 pre/post 时自动取 15P/5P")
    parser.add_argument("--pre", type=int, default=None, help="窗口前扩展时间（非负，默认 150 或无 clk 时 150）")
    parser.add_argument("--post", type=int, default=None, help="窗口后扩展时间（非负，默认 50 或无 clk 时 50）")
    parser.add_argument("--signals", default=None, help="逗号分隔信号名/子串/glob 过滤")
    parser.add_argument("--max-signals", type=int, default=DEFAULT_MAX_SIGNALS, help="最多保留信号数（默认 12）")
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help=f"Token 硬预算（默认 {DEFAULT_MAX_TOKENS}，最小 {MIN_MAX_TOKENS} tokens）",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="WLF 窗口固定槽位目录（省略时 build/ 内用同目录 wave_slice_<pid>，否则用系统临时目录）",
    )
    parser.add_argument("--questa-bin", type=Path, default=None, help="QuestaSim 可执行文件或目录")
    parser.add_argument("-o", "--output", type=Path, default=None, help="同时写入 JSON 文件")
    parser.add_argument("--json", action="store_true", help="输出 UTF-8 JSON（默认即输出 JSON）")
    return parser


def _emit(result: dict, output: Path | None) -> int:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            try:
                sys.stdout.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
        text = _compact_json(result)
        if output is not None:
            output = Path(output)
            output.parent.mkdir(parents=True, exist_ok=True)
            with open(output, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.write("\n")
        print(text)
    except OSError as exc:
        print(f"[ERROR] 输出波形切片失败：{exc}", file=sys.stderr)
        return 2
    return 0


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    input_file = Path(args.input_file)
    if not input_file.is_file():
        print(f"[ERROR] 输入波形文件不存在：{input_file}", file=sys.stderr)
        return 2
    if args.max_tokens < MIN_MAX_TOKENS:
        print(
            f"[ERROR] --max-tokens 最小为 {MIN_MAX_TOKENS} tokens（当前 {args.max_tokens}）。",
            file=sys.stderr,
        )
        return 2
    patterns = None
    if args.signals is not None:
        patterns = [part.strip() for part in args.signals.split(",") if part.strip()]
        if not patterns:
            patterns = None

    try:
        eff_pre, eff_post, _ = resolve_window(
            args.fail_time if args.fail_time is not None else 0,
            args.pre,
            args.post,
            args.clk_period,
        )
        is_wlf = input_file.suffix.lower() == ".wlf"
        if is_wlf:
            if args.fail_time is None:
                fail_time = None
            else:
                fail_time = args.fail_time
            result = slice_wlf(
                input_file,
                fail_time=fail_time,
                pre=eff_pre,
                post=eff_post,
                work_dir=args.work_dir,
                questa_bin=args.questa_bin,
                max_signals=args.max_signals,
                max_tokens=args.max_tokens,
                signal_patterns=patterns,
            )
        else:
            fail_time = args.fail_time
            if fail_time is None:
                fail_time = last_vcd_timestamp(input_file)
                eff_pre, eff_post, _ = resolve_window(
                    fail_time, args.pre, args.post, args.clk_period
                )
            result = parse_vcd(
                input_file,
                fail_time=fail_time,
                pre=eff_pre,
                post=eff_post,
                max_signals=args.max_signals,
                max_tokens=args.max_tokens,
                signal_patterns=patterns,
            )
    except SlicerError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"[ERROR] 波形切片失败：{exc}", file=sys.stderr)
        return 2

    return _emit(result, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
