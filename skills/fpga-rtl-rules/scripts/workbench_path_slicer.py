"""Critical path RTL slicer (standard library only).

Reads ``crit_paths.tsv`` (plus optional ``high_fanout.xml``/``.rpt``) and emits
a compact ``crit_slice.json`` whose size is kept within ``<= 600`` tokens
(estimated as ``ceil(len(json_text) / 3.5)``).
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys

try:
    from . import workbench_ooc_gate as _gate
except ImportError:  # pragma: no cover - script mode
    import workbench_ooc_gate as _gate


MAX_TOKENS = 600
WINDOW_RADIUS = 4
TOKENS_PER_CHAR = 3.5


def estimate_tokens(value) -> int:
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, separators=(",", ":")
    )
    return int(math.ceil(len(text) / TOKENS_PER_CHAR))


def _split_tsv_line(line: str) -> list[str]:
    if "\t" in line:
        return [cell.strip() for cell in line.split("\t")]
    return [cell.strip() for cell in re.split(r"\s{2,}", line.strip())]


def _norm_key(key: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", key.strip().upper()).strip("_")


def _parse_int(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "")
    if not text or text.lower() in {"-", "na", "n/a", "none"}:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _parse_float(value):
    if value is None:
        return None
    text = str(value).strip().strip("`")
    if not text or text.lower() in {"-", "na", "n/a", "none"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _read_crit_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    header = [_norm_key(c) for c in _split_tsv_line(lines[0])]
    rows: list[dict] = []
    for line in lines[1:]:
        if line.lstrip().startswith("#"):
            continue
        cells = _split_tsv_line(line)
        if len(cells) < len(header):
            cells += [""] * (len(header) - len(cells))
        row = {}
        for idx, key in enumerate(header):
            if key:
                row[key] = cells[idx] if idx < len(cells) else ""
        # Skip separator / header repeats
        if all(re.fullmatch(r"[-: ]*", str(v)) for v in row.values()):
            continue
        rows.append(row)
    return rows


def _row_get(row: dict, *names):
    for name in names:
        if name in row and str(row[name]).strip() != "":
            return row[name]
    for key, value in row.items():
        for name in names:
            if key.endswith(name) and str(value).strip() != "":
                return value
    return None


def _resolve_rtl_path(file_name: str, crit_path: Path, base_dir: Path | None = None) -> Path | None:
    raw = str(file_name or "").strip().strip('"')
    if not raw:
        return None
    raw = raw.replace("\\", "/")
    candidates = []
    candidate = Path(raw)
    if candidate.is_absolute():
        candidates.append(candidate)
    else:
        for anchor in [crit_path.parent, crit_path.parent.parent, Path.cwd()]:
            candidates.append(anchor / raw)
        if base_dir is not None:
            candidates.append(Path(base_dir) / raw)
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def _parse_primitives(value) -> dict[str, int]:
    counts: dict[str, int] = {}
    text = str(value or "").strip()
    if not text:
        return counts
    # Normalize common formats: LUT6:4, 4xLUT6, LUT6=4, 4×LUT6
    for part in re.split(r"[,;+]", text):
        token = part.strip()
        if not token:
            continue
        match = re.match(r"^([A-Za-z][\w]*)\s*[:=]\s*(\d+)$", token)
        if not match:
            match = re.match(r"^(\d+)\s*[x×]\s*([A-Za-z][\w]*)$", token)
            if match:
                counts[match.group(2)] = counts.get(match.group(2), 0) + int(match.group(1))
                continue
            match = re.match(r"^([A-Za-z][\w]*)\s*[x×]\s*(\d+)$", token)
            if match:
                counts[match.group(1)] = counts.get(match.group(1), 0) + int(match.group(2))
                continue
            continue
        counts[match.group(1)] = counts.get(match.group(1), 0) + int(match.group(2))
    return counts


_PRIMITIVE_KEY_RE = re.compile(
    r"^(?:LUT\d*|CARRY\d*|FD\w*|DSP\w*|BRAM\w*|URAM\w*|MUX\w*|SRL\w*|RAMB\w*|RAM\w*|IOB\w*)$"
)


def _format_primitives(counts: dict[str, int]) -> str:
    if not counts:
        return ""
    order = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return " + ".join(f"{count}×{name}" for name, count in order)


def _primitive_counts_for_row(row: dict) -> dict[str, int]:
    counts: dict[str, int] = {}
    raw = _row_get(row, "PRIMITIVES", "PRIMITIVE_COUNTS", "PRIMITIVE_COUNT", "CELLS", "CELL_TYPES")
    if raw:
        counts = _parse_primitives(raw)
    for key, value in row.items():
        if _PRIMITIVE_KEY_RE.match(key):
            num = _parse_int(value)
            if num:
                counts[key] = counts.get(key, 0) + num
    return counts


def _classification_family_threshold(part: str | None) -> float:
    if not part:
        return 25.0
    family, _speed = _gate.classify_device_family(part)
    if family in ("ultrascale_plus", "versal"):
        return 50.0
    return 25.0


def _logic_percent(row: dict) -> float | None:
    pct = _parse_float(_row_get(row, "LOGIC_PCT", "LOGIC_PERCENT", "LOGIC_PERCENTAGE", "LOGIC_PERC"))
    if pct is not None:
        return pct
    logic_delay = _parse_float(_row_get(row, "LOGIC_DELAY", "LOGIC_DELAY_NS"))
    total_delay = _parse_float(_row_get(row, "TOTAL_DELAY", "DATAPATH_DELAY", "PATH_DELAY"))
    if logic_delay is not None and total_delay is not None and total_delay > 0:
        return 100.0 * logic_delay / total_delay
    return None


def _pattern_hint(classification: str, primitives: dict[str, int], has_high_fanout: bool) -> str:
    if any("DSP" in name.upper() for name in primitives):
        return "p04_dsp_pipe.md"
    if classification == "NET_OR_FANOUT_BOUND" or has_high_fanout:
        return "p07_mem_banking_fanout.md"
    return "p01_binary_tree.md"


def _read_snippet(path: Path, start: int, end: int, max_line_chars: int = 120) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []
    if not lines:
        return []
    start = max(1, start)
    end = min(len(lines), end)
    result = []
    for line_no in range(start, end + 1):
        text = lines[line_no - 1].rstrip()
        if len(text) > max_line_chars:
            text = text[: max_line_chars - 1] + "…"
        result.append(f"{line_no}: {text}")
    return result


def _merge_windows(entries: list[dict], radius: int) -> list[dict]:
    """Merge overlapping ±radius windows per file; aggregate primitive counts."""
    by_file: dict[str, list[dict]] = {}
    for entry in entries:
        by_file.setdefault(entry["_file_key"], []).append(entry)
    merged: list[dict] = []
    for file_key, items in by_file.items():
        items.sort(key=lambda item: item["line"])
        current = None
        for item in items:
            start = max(1, item["line"] - radius)
            end = item["line"] + radius
            if current is None:
                current = {
                    "file": item["file"],
                    "_file_key": file_key,
                    "_path": item["_path"],
                    "path": item["_path"],
                    "lines": [item["line"]],
                    "start": start,
                    "end": end,
                    "primitives": dict(item["primitives"]),
                    "classification": item["classification"],
                    "pattern_hint": item["pattern_hint"],
                    "slack": item["slack"],
                    "logic_levels": item["logic_levels"],
                    "logic_pct": item["logic_pct"],
                    "has_high_fanout": item["has_high_fanout"],
                    "entries": [item],
                }
            elif start <= current["end"] + 1:
                current["end"] = max(current["end"], end)
                current["lines"].append(item["line"])
                for name, count in item["primitives"].items():
                    current["primitives"][name] = current["primitives"].get(name, 0) + count
                if item["slack"] is not None and (
                    current["slack"] is None or item["slack"] < current["slack"]
                ):
                    current["slack"] = item["slack"]
                if item["logic_levels"] is not None and (
                    current["logic_levels"] is None
                    or item["logic_levels"] > current["logic_levels"]
                ):
                    current["logic_levels"] = item["logic_levels"]
                if item["logic_pct"] is not None and (
                    current["logic_pct"] is None or item["logic_pct"] > current["logic_pct"]
                ):
                    current["logic_pct"] = item["logic_pct"]
                current["has_high_fanout"] = current["has_high_fanout"] or item["has_high_fanout"]
                current["entries"].append(item)
                current["pattern_hint"] = _pattern_hint(
                    current["classification"], current["primitives"], current["has_high_fanout"]
                )
            else:
                merged.append(current)
                current = {
                    "file": item["file"],
                    "_file_key": file_key,
                    "_path": item["_path"],
                    "path": item["_path"],
                    "lines": [item["line"]],
                    "start": start,
                    "end": end,
                    "primitives": dict(item["primitives"]),
                    "classification": item["classification"],
                    "pattern_hint": item["pattern_hint"],
                    "slack": item["slack"],
                    "logic_levels": item["logic_levels"],
                    "logic_pct": item["logic_pct"],
                    "has_high_fanout": item["has_high_fanout"],
                    "entries": [item],
                }
        if current is not None:
            merged.append(current)
    merged.sort(
        key=lambda item: (
            item["slack"] if item["slack"] is not None else float("inf"),
            item["file"],
            item["lines"][0],
        )
    )
    return merged


def _serialize(payload: dict, max_tokens: int) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    while estimate_tokens(text) > max_tokens:
        # Safety net: progressively shorten the longest string fields.
        candidates = []

        def walk(obj, parent=None, key=None):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    walk(v, obj, k)
            elif isinstance(obj, list):
                for idx, v in enumerate(obj):
                    walk(v, obj, idx)
            elif isinstance(obj, str) and len(obj) > 24:
                candidates.append((len(obj), parent, key))

        walk(payload)
        if not candidates:
            break
        _, parent, key = max(candidates, key=lambda item: item[0])
        value = parent[key]
        parent[key] = value[: max(8, len(value) - 16)]
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return text


def build_crit_slice(
    crit_paths,
    high_fanout=None,
    *,
    part: str | None = None,
    base_dir: Path | None = None,
    max_tokens: int = MAX_TOKENS,
) -> dict:
    """Build a token-bounded critical path slice dictionary."""
    crit_path = Path(crit_paths)
    rows = _read_crit_rows(crit_path)
    high_info = None
    if high_fanout is not None:
        hf_path = Path(high_fanout)
        if hf_path.is_dir():
            high_info = _gate.parse_high_fanout(hf_path)
        elif hf_path.is_file():
            high_info = _gate.parse_high_fanout(hf_path.parent)
        if high_info is not None and not high_info.get("available"):
            high_info = None
    if high_info is None:
        sibling = crit_path.parent
        if (sibling / "high_fanout.xml").is_file() or (sibling / "high_fanout.rpt").is_file():
            candidate = _gate.parse_high_fanout(sibling)
            if candidate.get("available"):
                high_info = candidate
    high_nets = list((high_info or {}).get("high", []) or []) + list((high_info or {}).get("warn", []) or [])
    high_net_names = {entry["name"].lower() for entry in high_nets}
    high_net_lookup = {entry["name"].lower(): entry["fanout"] for entry in high_nets}

    threshold = _classification_family_threshold(part)
    entries: list[dict] = []
    for row in rows:
        file_name = _row_get(row, "FILE_NAME", "SOURCE_FILE", "RTL_FILE", "FILE", "FILENAME")
        line_no = _parse_int(_row_get(row, "LINE_NUMBER", "RTL_LINE", "LINE", "LINENUMBER"))
        if not file_name or not line_no:
            continue
        resolved = _resolve_rtl_path(str(file_name), crit_path, base_dir)
        file_display = str(file_name).replace("\\", "/")
        if resolved is not None:
            try:
                file_display = resolved.resolve().as_posix()
            except OSError:
                pass
        primitives = _primitive_counts_for_row(row)
        logic_pct = _logic_percent(row)
        high_fanout_flag = False
        hf_value = _parse_int(_row_get(row, "FANOUT", "HIGH_FANOUT", "NET_FANOUT"))
        if hf_value is not None and hf_value > _gate.HIGH_FANOUT_WARN:
            high_fanout_flag = True
        if high_net_names:
            row_blob = " ".join(str(v) for v in row.values()).lower()
            if any(net in row_blob for net in high_net_names):
                high_fanout_flag = True
        if logic_pct is not None:
            classification = "LOGIC_BOUND" if logic_pct > threshold else "NET_OR_FANOUT_BOUND"
        else:
            classification = "NET_OR_FANOUT_BOUND" if high_fanout_flag else "LOGIC_BOUND"
        entries.append({
            "file": file_display,
            "_file_key": str(Path(str(file_name).replace("\\", "/"))),
            "_path": resolved,
            "line": line_no,
            "slack": _parse_float(_row_get(row, "SLACK", "WORST_SLACK")),
            "logic_levels": _parse_int(_row_get(row, "LOGIC_LEVELS", "LEVELS")),
            "logic_pct": logic_pct,
            "primitives": primitives,
            "classification": classification,
            "pattern_hint": _pattern_hint(classification, primitives, high_fanout_flag),
            "has_high_fanout": high_fanout_flag,
        })

    merged = _merge_windows(entries, WINDOW_RADIUS)

    def build_payload(windows: list[dict], max_slices: int, max_lines: int,
                      include_hf: bool) -> dict:
        slices_payload = []
        for merge in windows[:max_slices]:
            snippet_lines = []
            if merge["_path"] is not None:
                snippet_lines = _read_snippet(
                    merge["_path"], merge["start"], merge["end"], max_line_chars=110
                )
            if max_lines > 0 and len(snippet_lines) > max_lines:
                snippet_lines = snippet_lines[:max_lines]
            ref = f"{merge['file']}:{merge['lines'][0]}"
            entry = {
                "ref": ref,
                "file": merge["file"],
                "line": merge["lines"][0],
                "window": [merge["start"], merge["end"]],
                "snippet": "\n".join(snippet_lines),
                "primitive_counts": _format_primitives(merge["primitives"]),
                "classification": merge["classification"],
                "pattern_hint": merge["pattern_hint"],
                "slack": merge["slack"],
                "logic_levels": merge["logic_levels"],
                "logic_pct": round(merge["logic_pct"], 2) if merge["logic_pct"] is not None else None,
            }
            slices_payload.append(entry)
        hf_payload = []
        if include_hf:
            for net in high_nets[:5]:
                hf_payload.append({
                    "net": net["name"],
                    "fanout": net["fanout"],
                    "severity": "HIGH" if net["fanout"] > _gate.HIGH_FANOUT_HIGH else "WARN",
                })
        return {
            "part": part or "",
            "token_budget": max_tokens,
            "total_paths": len(entries),
            "slices": slices_payload,
            "high_fanout": hf_payload,
        }

    # Progressive trimming to satisfy token budget.
    payload = build_payload(merged, len(merged), 0, True)
    text = _serialize(payload, max_tokens)
    if estimate_tokens(text) > max_tokens:
        for radius in (3, 2, 1, 0):
            payload = build_payload(_merge_windows(entries, radius), len(merged), 0, True)
            text = _serialize(payload, max_tokens)
            if estimate_tokens(text) <= max_tokens:
                break
    if estimate_tokens(text) > max_tokens:
        zero_windows = _merge_windows(entries, 0)
        for max_lines in (12, 8, 5, 3, 2, 1):
            payload = build_payload(zero_windows, len(zero_windows), max_lines, True)
            text = _serialize(payload, max_tokens)
            if estimate_tokens(text) <= max_tokens:
                break
    if estimate_tokens(text) > max_tokens:
        zero_windows = _merge_windows(entries, 0)
        for max_slices in range(len(zero_windows), 0, -1):
            payload = build_payload(zero_windows, max_slices, 2, True)
            text = _serialize(payload, max_tokens)
            if estimate_tokens(text) <= max_tokens:
                break
    if estimate_tokens(text) > max_tokens:
        zero_windows = _merge_windows(entries, 0)
        payload = build_payload(zero_windows, min(3, len(zero_windows)), 2, False)
        text = _serialize(payload, max_tokens)
    if estimate_tokens(text) > max_tokens and payload["slices"]:
        while payload["slices"] and estimate_tokens(text) > max_tokens:
            payload["slices"].pop()
            text = _serialize(payload, max_tokens)
    payload["estimated_tokens"] = estimate_tokens(text)
    # Re-serialize with token estimate included; trimming above keeps enough headroom.
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    while estimate_tokens(text) > max_tokens:
        if payload["slices"]:
            payload["slices"].pop()
        elif payload["high_fanout"]:
            payload["high_fanout"].pop()
        else:
            break
        payload["estimated_tokens"] = estimate_tokens(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return payload


def slice_critical_paths(crit_paths, high_fanout=None, **kwargs) -> dict:
    """Alias kept for callers that prefer an action verb."""
    return build_crit_slice(crit_paths, high_fanout, **kwargs)


def dump_crit_slice(payload: dict, output: Path | None = None, max_tokens: int = MAX_TOKENS) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if estimate_tokens(text) > max_tokens:
        # Defensive re-trim if caller mutated payload before dumping.
        payload = dict(payload)
        while estimate_tokens(text) > max_tokens and payload.get("slices"):
            payload["slices"] = list(payload["slices"])[:-1]
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8", newline="\n")
    return text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="关键路径 RTL 切片（<=600 tokens，零外部依赖）")
    parser.add_argument("crit_paths", nargs="?", type=Path, default=None)
    parser.add_argument("-i", "--input", dest="input", type=Path, default=None)
    parser.add_argument("--reports-dir", type=Path, default=None)
    parser.add_argument("--high-fanout", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--part", default=None)
    parser.add_argument("-o", "--output", type=Path, default=None)
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    args = parser.parse_args(argv)
    crit_input = args.input or args.crit_paths
    if crit_input is None and args.reports_dir is not None:
        crit_input = args.reports_dir / "crit_paths.tsv"
    if crit_input is None:
        parser.error("需要 crit_paths.tsv 路径或 --reports-dir")
    part = args.part
    if part is None and args.manifest is not None and args.manifest.is_file():
        try:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
            if isinstance(manifest, dict):
                part = manifest.get("part")
        except (OSError, ValueError):
            part = None
    high_fanout = args.high_fanout or (
        args.reports_dir if args.reports_dir is not None else None
    )
    payload = build_crit_slice(
        crit_input,
        high_fanout=high_fanout,
        part=part,
        max_tokens=args.max_tokens,
    )
    output = args.output
    if output is None and args.reports_dir is not None:
        output = args.reports_dir / "crit_slice.json"
    text = dump_crit_slice(payload, output, max_tokens=args.max_tokens)
    if output is None:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    else:
        print(f"Wrote {output} ({estimate_tokens(text)} tokens)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
