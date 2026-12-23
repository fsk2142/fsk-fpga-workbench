"""QuestaSim 2024.1 ``vcover report -summary`` parser (standard library only).

Calibrated against the real QuestaSim 2024.1 output format:

    Coverage Report Totals BY INSTANCES: Number of Instances 3

        Enabled Coverage              Bins      Hits    Misses    Weight  Coverage
        ----------------              ----      ----    ------    ------  --------
        Assertions                       1         1         0         1   100.00%
        ...
    Total coverage (filtered view): 84.94%

Note: QuestaSim 2024.1 ``vcover report -summary -totals`` is invalid
(``vcover-4003``); use ``-code sbceft -cvg -assert -directive`` instead.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys


_ROW_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9 /_()\-]*?)\s+"
    r"(na|\d[\d,]*)\s+(na|\d[\d,]*)\s+(na|\d[\d,]*)\s+(na|\d[\d,]*)\s+"
    r"(na|[\d.]+)%?\s*$",
    re.IGNORECASE,
)
_TOTAL_RE = re.compile(
    r"Total\s+[Cc]overage(?:\s*\([^)]*\))?\s*:\s*([\d.]+)\s*%",
)
_INSTANCES_RE = re.compile(r"Number\s+of\s+Instances\s*[:=]?\s*(\d+)", re.IGNORECASE)

_METRIC_NAME_MAP = {
    "assertions": "assertions",
    "directives": "directives",
    "branches": "branches",
    "conditions": "conditions",
    "expressions": "expressions",
    "statements": "statements",
    "toggles": "toggles",
    "fsm states": "fsm_states",
    "fsm state": "fsm_states",
    "fsm transitions": "fsm_transitions",
    "fsm transition": "fsm_transitions",
    "covergroups": "covergroups",
    "covergroup bins": "covergroup_bins",
    "coverpoints/crosses": "coverpoints_crosses",
    "coverpoint bins": "coverpoint_bins",
    "covergroup crosses": "covergroup_crosses",
    "crosses": "crosses",
    "instances": "instances",
}

PROFILE_THRESHOLDS = {
    "CTRL_FSM": {
        "assertions": 100.0,
        "fsm_states": 100.0,
        "fsm_transitions": 95.0,
        "branches": 90.0,
        "conditions": 85.0,
        "statements": 95.0,
        "expressions": 85.0,
    },
    "BUS_PROTO": {
        "assertions": 100.0,
        "directives": 100.0,
        "branches": 90.0,
        "conditions": 85.0,
        "statements": 95.0,
        "expressions": 80.0,
    },
    "DATAPATH": {
        "assertions": 100.0,
        "branches": 90.0,
        "conditions": 80.0,
        "statements": 95.0,
        "expressions": 80.0,
        "toggles": 80.0,
    },
    "MEM_FIFO": {
        "assertions": 100.0,
        "directives": 100.0,
        "branches": 85.0,
        "conditions": 80.0,
        "statements": 90.0,
        "covergroup_bins": 100.0,
    },
    "CDC_RDC": {
        "assertions": 100.0,
        "directives": 100.0,
        "conditions": 90.0,
        "branches": 90.0,
        "statements": 95.0,
    },
}

PROFILE_ALIASES = {
    "CTRL": "CTRL_FSM",
    "FSM": "CTRL_FSM",
    "BUS": "BUS_PROTO",
    "AXI": "BUS_PROTO",
    "AXIS": "BUS_PROTO",
    "DATA": "DATAPATH",
    "DSP": "DATAPATH",
    "MEM": "MEM_FIFO",
    "FIFO": "MEM_FIFO",
    "CDC": "CDC_RDC",
    "RDC": "CDC_RDC",
}


def _num(token: str):
    token = token.strip().replace(",", "")
    if token.lower() == "na":
        return None
    value = float(token)
    if value.is_integer():
        return int(value)
    return value


def _metric_name(raw: str) -> str | None:
    key = re.sub(r"\s+", " ", raw.strip().lower())
    if key in _METRIC_NAME_MAP:
        return _METRIC_NAME_MAP[key]
    normalized = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
    return normalized or None


def parse_vcover_summary(text_or_path) -> dict:
    """Parse real QuestaSim 2024.1 ``vcover report -summary`` output."""
    text = ""
    if isinstance(text_or_path, Path):
        text = text_or_path.read_text(encoding="utf-8-sig", errors="replace")
    elif isinstance(text_or_path, str):
        if "\n" not in text_or_path and text_or_path.strip():
            try:
                candidate = Path(text_or_path)
                if candidate.is_file():
                    text = candidate.read_text(encoding="utf-8-sig", errors="replace")
                else:
                    text = text_or_path
            except OSError:
                text = text_or_path
        else:
            text = text_or_path
    else:
        text = str(text_or_path or "")

    metrics: dict = {}
    rows = []
    for line in text.splitlines():
        match = _ROW_RE.match(line)
        if not match:
            continue
        raw_name = match.group(1).strip()
        name = _metric_name(raw_name)
        if not name:
            continue
        bins = _num(match.group(2))
        hits = _num(match.group(3))
        misses = _num(match.group(4))
        weight = _num(match.group(5))
        cov_token = match.group(6).strip()
        coverage = None if cov_token.lower() == "na" else float(cov_token)
        record = {
            "name": raw_name,
            "bins": bins,
            "enabled": bins,
            "hits": hits,
            "misses": misses,
            "weight": weight,
            "coverage": coverage,
        }
        rows.append({"raw_name": raw_name, "key": name, **record})
        # Prefer the first (top-level) occurrence of a metric.
        if name not in metrics:
            metrics[name] = record
        else:
            # e.g. Covergroup Bins appears indented under Covergroups; keep dedicated key.
            pass

    total_match = _TOTAL_RE.search(text)
    total = float(total_match.group(1)) if total_match else None
    if total is None:
        # Fallback: some vcover versions print only the table; compute weighted total.
        weighted = []
        for name in ("assertions", "branches", "conditions", "expressions",
                     "statements", "toggles", "fsm_states", "fsm_transitions",
                     "covergroup_bins"):
            rec = metrics.get(name)
            if not rec:
                continue
            cov = rec.get("coverage")
            weight = rec.get("weight") or 1
            if cov is not None and isinstance(weight, (int, float)) and weight > 0:
                weighted.append((cov, weight))
        if weighted:
            w_total = sum(w for _, w in weighted)
            total = round(sum(c * w for c, w in weighted) / w_total, 2) if w_total else None
    inst_match = _INSTANCES_RE.search(text)
    instances = int(inst_match.group(1)) if inst_match else None

    result = {
        "format": "questa_vcover_summary",
        "instances": instances,
        "metrics": metrics,
        "rows": rows,
        "total_coverage": total,
    }
    # Convenience flat aliases.
    for key, rec in metrics.items():
        result[key] = rec
    result["total"] = total
    return result


def parse_vcover_report(path) -> dict:
    return parse_vcover_summary(Path(path))


def _normalize_metric(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")


def load_waivers(source) -> dict:
    """Load ``verif/cov_waivers.json`` into ``{metric: {waived, threshold, reason, profile}}``."""
    payload = source
    if source is None:
        return {}
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
    if not isinstance(payload, dict):
        return {}
    result: dict = {}

    def add(metric, entry):
        key = _normalize_metric(metric)
        if not key:
            return
        normalized = {"waived": False, "threshold": None, "reason": "", "profile": None}
        if isinstance(entry, bool):
            normalized["waived"] = entry
        elif isinstance(entry, (int, float)):
            normalized["threshold"] = float(entry)
        elif isinstance(entry, str):
            normalized["waived"] = True
            normalized["reason"] = entry
        elif isinstance(entry, dict):
            for flag in ("waived", "waive", "skip"):
                if flag in entry:
                    normalized["waived"] = bool(entry[flag])
            for tkey in ("threshold", "min", "minimum"):
                if entry.get(tkey) is not None:
                    try:
                        normalized["threshold"] = float(entry[tkey])
                    except (TypeError, ValueError):
                        pass
            normalized["reason"] = str(entry.get("reason", "") or "")
            normalized["profile"] = entry.get("profile")
        else:
            return
        existing = result.get(key)
        if existing is None:
            result[key] = normalized
        else:
            if normalized["waived"]:
                existing["waived"] = True
            if normalized["threshold"] is not None:
                existing["threshold"] = normalized["threshold"]
            if normalized["reason"] and not existing["reason"]:
                existing["reason"] = normalized["reason"]
            if normalized["profile"] and not existing["profile"]:
                existing["profile"] = normalized["profile"]

    raw_metrics = payload.get("metrics")
    if isinstance(raw_metrics, dict):
        for metric, entry in raw_metrics.items():
            add(metric, entry)
    raw_list = payload.get("waivers")
    if isinstance(raw_list, list):
        for item in raw_list:
            if isinstance(item, dict):
                metric = item.get("metric") or item.get("id") or item.get("name")
                if metric:
                    add(metric, item)
    if not isinstance(raw_metrics, dict) and not isinstance(raw_list, list):
        for metric, entry in payload.items():
            if metric.lower() in {"version", "profile", "comment", "note"}:
                continue
            add(metric, entry)
    elif isinstance(payload, dict):
        # Also accept direct metric keys alongside "waivers".
        for metric, entry in payload.items():
            if metric in {"waivers", "metrics", "version", "profile", "comment", "note"}:
                continue
            add(metric, entry)
    return result


def normalize_profile(profile: str | None) -> str:
    key = str(profile or "").strip().upper().replace("-", "_").replace(" ", "_")
    if not key:
        return "CTRL_FSM"
    if key in PROFILE_ALIASES:
        return PROFILE_ALIASES[key]
    if key in PROFILE_THRESHOLDS:
        return key
    raise ValueError(f"未知覆盖率画像: {profile!r}（支持 {', '.join(PROFILE_THRESHOLDS)}）")


def evaluate_coverage(metrics_or_report: dict, profile: str = "CTRL_FSM", waivers=None) -> dict:
    """Evaluate parsed coverage against profile thresholds with optional waivers."""
    if isinstance(metrics_or_report, dict) and "metrics" in metrics_or_report and isinstance(
        metrics_or_report.get("metrics"), dict
    ):
        report = metrics_or_report
        metrics = report["metrics"]
        total = report.get("total_coverage")
    else:
        metrics = metrics_or_report if isinstance(metrics_or_report, dict) else {}
        total = metrics.get("total_coverage") if isinstance(metrics, dict) else None
    profile_name = normalize_profile(profile)
    thresholds = PROFILE_THRESHOLDS[profile_name]
    waiver_map = waivers if isinstance(waivers, dict) else load_waivers(waivers)
    checks = []
    failed = False
    for metric, base_threshold in thresholds.items():
        waiver = waiver_map.get(metric) or waiver_map.get(_normalize_metric(metric)) or {}
        waiver_profile = waiver.get("profile") if isinstance(waiver, dict) else None
        if waiver_profile and normalize_profile(waiver_profile) != profile_name:
            waiver = {}
        waived = bool(isinstance(waiver, dict) and waiver.get("waived"))
        threshold = base_threshold
        if isinstance(waiver, dict) and waiver.get("threshold") is not None:
            threshold = float(waiver["threshold"])
        record = metrics.get(metric)
        coverage = None
        if isinstance(record, dict):
            coverage = record.get("coverage")
        passed = (coverage is not None and float(coverage) + 1e-9 >= float(threshold))
        if waived:
            passed = True
        elif not passed:
            failed = True
        checks.append({
            "metric": metric,
            "threshold": threshold,
            "coverage": coverage,
            "pass": bool(passed),
            "waived": waived,
            "waiver_reason": (waiver.get("reason", "") if isinstance(waiver, dict) else ""),
            "missing": record is None,
        })
    return {
        "profile": profile_name,
        "verdict": "FAIL" if failed else "PASS",
        "total_coverage": total,
        "checks": checks,
        "waivers": waiver_map,
    }


def parse_and_evaluate(report_path, profile: str = "CTRL_FSM", waivers=None) -> dict:
    parsed = parse_vcover_report(report_path)
    evaluation = evaluate_coverage(parsed, profile=profile, waivers=waivers)
    evaluation["parsed"] = parsed
    return evaluation


def format_coverage_summary(evaluation: dict) -> str:
    parsed = evaluation.get("parsed") or {}
    total = parsed.get("total_coverage")
    if total is None:
        total = evaluation.get("total_coverage")
    metrics = parsed.get("metrics") or {}
    parts = []
    if total is not None:
        parts.append(f"vcover 总计 {float(total):.2f}%")
    for key in ("assertions", "branches", "conditions", "expressions",
                "statements", "toggles", "fsm_states", "fsm_transitions",
                "covergroup_bins"):
        rec = metrics.get(key)
        if rec and rec.get("coverage") is not None:
            parts.append(f"{key} {float(rec['coverage']):.2f}%")
    return " · ".join(parts) if parts else "-"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="解析 QuestaSim 2024.1 vcover summary 报告")
    parser.add_argument("report", nargs="?", type=Path, default=None)
    parser.add_argument("--report", dest="report_opt", type=Path, default=None)
    parser.add_argument("--profile", default="CTRL_FSM")
    parser.add_argument("--waivers", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = args.report_opt or args.report
    if report is None:
        parser.error("需要 vcover summary 报告路径")
    try:
        evaluation = parse_and_evaluate(report, profile=args.profile, waivers=args.waivers)
    except ValueError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error(f"无法读取覆盖率报告 {report}: {exc}")
    if args.json:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(evaluation, ensure_ascii=False, indent=2))
    else:
        print(f"Coverage profile {evaluation['profile']}: {evaluation['verdict']}")
        print(format_coverage_summary(evaluation))
        for check in evaluation["checks"]:
            mark = "WAIVED" if check["waived"] else ("PASS" if check["pass"] else "FAIL")
            cov = "-" if check["coverage"] is None else f"{float(check['coverage']):.2f}%"
            print(f"  [{mark}] {check['metric']}: {cov} (min {check['threshold']:.2f}%)")
    if evaluation["verdict"] == "FAIL":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
