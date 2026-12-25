"""Antigravity's read-only RTL check and one-shot feedback for the next model call."""

from contextlib import redirect_stdout
from io import StringIO
import json
from itertools import islice
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PLUGIN_ROOT / "skills/fpga-rtl-rules/scripts"
CHECK_DIR = PLUGIN_ROOT / "skills/fpga-rtl-rules/tools/format_tidy/fpga_rtl_format_check"
SEMANTIC_LINT = PLUGIN_ROOT / "skills/fpga-rtl-rules/tools/semantic_lint/semantic_lint.py"
EDIT_TOOLS = {"write_to_file", "replace_file_content", "multi_replace_file_content", "write_file", "edit_file"}
DIAG_EXTENSIONS = {".sv", ".svh", ".v", ".md", ".py", ".ps1", ".tcl", ".do", ".xdc", ".txt", ".json", ".ini"}
EXTRA_EXCLUSIONS = {"build", "dist", "gen", "test", "simulation", "test_bench"}
SPOOL_DIR = ".fsk-fpga-workbench-rtl"
PENDING_NAME = re.compile(r"[0-9a-f]{32}\.pending")
MAX_PENDING = 32
MAX_DIAGNOSTICS = 12
MAX_RECORD_BYTES = 64 * 1024


def absolute_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        return None
    path = Path(value)
    if path.is_absolute() and ".." not in path.parts:
        return path
    return None


def workspace_paths(payload):
    paths = payload.get("workspacePaths")
    if not isinstance(paths, list):
        return []
    return list(dict.fromkeys(path for item in paths if (path := absolute_path(item))))


def rtl_path(relative, root, excluded):
    parts = tuple(part.lower() for part in relative.parts[:-1])
    stem = relative.stem.lower()
    return (
        ("rtl" in parts or root.name.lower() == "rtl")
        and relative.suffix.lower() in {".sv", ".v"}
        and not set(parts) & excluded
        and not any(part.startswith(("_bak_", "_archive")) for part in parts)
        and "_stub" not in stem
        and not stem.startswith("tb_")
        and not stem.endswith(("_tb", "_probe", "_tb_cov"))
    )


def edited_rtl(payload):
    call = payload.get("toolCall")
    if not isinstance(call, dict) or payload.get("error"):
        return None
    name = call.get("name")
    args = call.get("args")
    if not isinstance(name, str) or name not in EDIT_TOOLS or not isinstance(args, dict):
        return None
    value = args.get("TargetFile") or args.get("Path")
    if args.get("IsArtifact") or not isinstance(value, str) or not value or "\0" in value:
        return None
    target = Path(value)
    if ".." in target.parts:
        return None
    mounts = workspace_paths(payload)
    if not target.is_absolute():
        if len(mounts) != 1 or target.anchor:
            return None
        target = mounts[0] / target
    # Validate the edited path as given and after resolving links and junctions.
    for mount in sorted(mounts, key=lambda path: len(path.parts), reverse=True):
        if not target.is_relative_to(mount) or not mount.is_dir():
            continue
        given = target.relative_to(mount)
        root = mount.resolve(strict=True)
        resolved = target.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        relative = resolved.relative_to(root)
        artifact = absolute_path(payload.get("artifactDirectoryPath"))
        if artifact and resolved.is_relative_to(artifact.resolve()):
            return None
        return mount, root, given, relative, resolved
    return None


def nearest_manifest_root(target, root):
    for cur in (target.parent, *target.parent.parents):
        if not cur.is_relative_to(root):
            break
        if (cur / ".fpga-workbench.json").is_file():
            return cur
        if cur == root:
            break
    return None


def append_semantic_diagnostics(diagnostics, root, relative, target):
    """Auto-enabled semantic lint hook when pyslang >= 12.3 is installed (opt-out via FSK_WB_HOOK_SEMANTIC=0); fail-open on timeout/OSError/unavailable."""
    if os.environ.get("FSK_WB_HOOK_SEMANTIC", "").strip().lower() in {"0", "false", "no", "off"}:
        return diagnostics
    if nearest_manifest_root(target, root) is None:
        return diagnostics
    try:
        completed = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                str(SEMANTIC_LINT),
                "--json",
                "--quick",
                "--root",
                str(root),
                str(target),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
            check=False,
            cwd=str(root),
        )
    except (subprocess.TimeoutExpired, OSError):
        return diagnostics
    if completed.returncode == 3:
        return diagnostics
    try:
        report = json.loads(completed.stdout or "")
    except (ValueError, TypeError):
        return diagnostics
    if not isinstance(report, dict) or report.get("status") == "unavailable":
        return diagnostics
    for record in report.get("files", []) or []:
        rec_path = record.get("path")
        if not isinstance(rec_path, str) or not rec_path:
            continue
        candidate = Path(rec_path)
        full = candidate if candidate.is_absolute() else (root / candidate)
        try:
            if full.resolve() != target.resolve():
                continue
        except OSError:
            continue
        for rule in record.get("rules", []) or []:
            rule_id = rule.get("rule_id")
            if not isinstance(rule_id, str):
                continue
            for finding in rule.get("findings", []) or []:
                if not isinstance(finding, dict):
                    continue
                if finding.get("warning_level") != "serious" or finding.get("status") == "waived":
                    continue
                line = (finding.get("start") or {}).get("line")
                reason = str(finding.get("reason", ""))[:360]
                if type(line) is not int or line <= 0 or not reason:
                    continue
                item = {
                    "workspace": root.as_posix(),
                    "path": relative.as_posix(),
                    "rule": rule_id,
                    "line": line,
                    "reason": reason,
                }
                if item not in diagnostics:
                    diagnostics.append(item)
                if len(diagnostics) >= MAX_DIAGNOSTICS:
                    return diagnostics
    return diagnostics


def check_edit(payload):
    located = edited_rtl(payload)
    if located is None:
        return []
    mount, root, given, relative, target = located
    diagnostics = []

    sys.path.insert(0, str(SCRIPTS_DIR))
    sys.dont_write_bytecode = True
    from workbench_hygiene import check_single_file_hygiene

    for item in check_single_file_hygiene(root, target):
        diagnostics.append({
            "workspace": root.as_posix(),
            "path": relative.as_posix(),
            "rule": item["rule"],
            "line": item["line"],
            "reason": item["reason"][:360],
        })

    if target.suffix.lower() not in {".sv", ".v"}:
        return diagnostics[:MAX_DIAGNOSTICS]

    if not rtl_path(given, mount, EXTRA_EXCLUSIONS):
        return diagnostics[:MAX_DIAGNOSTICS]

    sys.path.insert(0, str(CHECK_DIR))
    from fpga_rtl_format_common import EXCLUDED, HW_CRITICAL_RULES, Source

    excluded = EXCLUDED | EXTRA_EXCLUSIONS
    if not rtl_path(given, mount, excluded) or not rtl_path(relative, root, excluded):
        return diagnostics[:MAX_DIAGNOSTICS]
    if not Source(target.read_bytes(), target.suffix).eligible:
        return diagnostics[:MAX_DIAGNOSTICS]

    from fpga_rtl_format_check_all import run

    auto_tidy_rules = frozenset({
        "N6", "R02", "R06", "R07", "R08", "R22", "R23", "R24", "R26", "R27", "R28",
        "R29", "R33", "R34", "R41", "R43", "R44", "R46", "R59", "R60", "R61", "R63",
        "V15", "V16a", "V16b", "V25",
    })
    hw_set = frozenset(HW_CRITICAL_RULES)

    os.chdir(root)
    # Single merged pass (core + habits) halves disk I/O, lexical parsing, and port-index scanning.
    seen = set()
    hw_diags = []
    other_diags = []
    tidy_counts = {}
    first_tidy_line = None
    report_output = StringIO()
    with redirect_stdout(report_output):
        try:
            run(["--profile", "gate", "--json", "--root", str(root), str(target)])
        except SystemExit:
            return diagnostics[:MAX_DIAGNOSTICS]
    if report_output.getvalue().strip():
        report = json.loads(report_output.getvalue())
        for record in report["files"]:
            if record["status"] != "checked":
                continue
            for rule in record["rules"]:
                rid = rule["rule_id"]
                for finding in rule["findings"]:
                    if finding["warning_level"] != "serious":
                        continue
                    line_no = finding["start"]["line"]
                    key = (rid, line_no)
                    if key in seen:
                        continue
                    seen.add(key)
                    if rid in auto_tidy_rules:
                        tidy_counts[rid] = tidy_counts.get(rid, 0) + 1
                        if first_tidy_line is None or line_no < first_tidy_line:
                            first_tidy_line = line_no
                        continue
                    entry = {
                        "workspace": root.as_posix(),
                        "path": relative.as_posix(),
                        "rule": rid,
                        "line": line_no,
                        "reason": finding["reason"][:360],
                    }
                    if rid in hw_set:
                        hw_diags.append(entry)
                    else:
                        other_diags.append(entry)
    # Priority: HW_CRITICAL -> semantic (--quick) -> non-tidyable habits/style -> 1-line TIDY summary
    diagnostics.extend(hw_diags)
    diagnostics = append_semantic_diagnostics(diagnostics, root, relative, target)
    diagnostics.extend(other_diags)
    if tidy_counts and first_tidy_line is not None:
        total_tidy = sum(tidy_counts.values())
        breakdown = ", ".join(
            f"{rid}x{cnt}" for rid, cnt in sorted(tidy_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
        )
        tidy_entry = {
            "workspace": root.as_posix(),
            "path": relative.as_posix(),
            "rule": "TIDY",
            "line": first_tidy_line,
            "reason": (
                f"可一键机修格式项共 {total_tidy} 处（{breakdown}）；"
                f"逻辑修改完成后请直接运行 fsk_wb.py gate --fix {relative.as_posix()}，勿手工数空格。"
            )[:360],
        }
        if len(diagnostics) >= MAX_DIAGNOSTICS:
            diagnostics = diagnostics[:MAX_DIAGNOSTICS - 1] + [tidy_entry]
        else:
            diagnostics.append(tidy_entry)
    return diagnostics[:MAX_DIAGNOSTICS]


def conversation_spool(payload):
    # The documented artifact folder is brain/<conversationId>. It is already
    # owned by the host and is separate from the user's mounted workspaces.
    conversation = payload.get("conversationId")
    if not isinstance(conversation, str):
        return None
    try:
        if str(UUID(conversation)) != conversation.lower():
            return None
    except ValueError:
        return None
    artifact = absolute_path(payload.get("artifactDirectoryPath"))
    if artifact is None or artifact.name.lower() != conversation.lower() or not artifact.is_dir():
        return None
    if artifact != artifact.resolve(strict=True):
        return None
    if any(artifact.is_relative_to(mount.resolve()) for mount in workspace_paths(payload)):
        return None
    transcript_value = payload.get("transcriptPath")
    if transcript_value:
        transcript = absolute_path(transcript_value)
        if (transcript is None or transcript == artifact
                or not transcript.is_relative_to(artifact)
                or not transcript.resolve().is_relative_to(artifact)):
            return None
    spool = artifact / SPOOL_DIR
    return spool if spool.resolve() == spool else None


def queue_feedback(payload, diagnostics):
    spool = conversation_spool(payload)
    if spool is None:
        return False
    spool.mkdir(mode=0o700, exist_ok=True)
    if len(list(islice(spool.glob("*.pending"), MAX_PENDING))) >= MAX_PENDING:
        return False
    record = json.dumps(diagnostics, ensure_ascii=False).encode("utf-8")
    if len(record) > MAX_RECORD_BYTES:
        return False
    # Rename a complete record into the pending queue so a concurrent invocation
    # can only claim a complete message.
    temp_path = None
    try:
        with NamedTemporaryFile(dir=spool, suffix=".tmp", delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(record)
        os.replace(temp_path, spool / f"{uuid4().hex}.pending")
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return True


def consume_feedback(payload):
    spool = conversation_spool(payload)
    if spool is None or not spool.is_dir():
        return {}
    diagnostics = {}
    for pending in islice(spool.glob("*.pending"), MAX_PENDING):
        if not PENDING_NAME.fullmatch(pending.name) or pending.resolve() != pending:
            continue
        claimed = pending.with_suffix(".reading")
        try:
            pending.rename(claimed)
        except OSError:
            # Another invocation may have claimed the same record.
            continue
        try:
            if claimed.is_file() and claimed.resolve() == claimed:
                with claimed.open("rb") as handle:
                    record = handle.read(MAX_RECORD_BYTES + 1)
                if len(record) <= MAX_RECORD_BYTES:
                    items = json.loads(record)
                    if isinstance(items, list):
                        for item in islice(items, MAX_DIAGNOSTICS):
                            if len(diagnostics) >= MAX_DIAGNOSTICS:
                                break
                            if valid_diagnostic(item):
                                key = json.dumps(item, sort_keys=True, ensure_ascii=False)
                                diagnostics[key] = item
        except (OSError, ValueError, TypeError):
            pass
        finally:
            claimed.unlink(missing_ok=True)
    if not diagnostics:
        return {}
    values = list(diagnostics.values())
    data = json.dumps({"diagnostics": values}, ensure_ascii=False)
    if all(item.get("rule") == "TIDY" for item in values):
        message = (
            "FSK RTL post-edit note (info): only auto-tidyable formatting items remain. "
            "If you are in the middle of a multi-step refactor, finish your logic edits first and "
            "run 'fsk_wb.py gate --fix' once at the end instead of counting spaces manually.\n"
            + data
        )
    else:
        message = (
            "FSK RTL post-edit checks found serious violations after the latest edits. "
            "Prioritize hardware/semantic/logic/naming findings directly (if mid-refactor, finish logic edits first); "
            "for any folded 'TIDY' summary entry, run 'fsk_wb.py gate --fix' once logic edits finish. "
            f"This message includes up to {MAX_DIAGNOSTICS} entries.\n"
            + data
        )
    return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}


def valid_diagnostic(item):
    return (
        isinstance(item, dict)
        and item.keys() == {"workspace", "path", "rule", "line", "reason"}
        and all(isinstance(item[field], str) for field in ("workspace", "path", "rule", "reason"))
        and type(item["line"]) is int
        and item["line"] > 0
        and len(item["reason"]) <= 360
        and absolute_path(item["workspace"]) is not None
        and not Path(item["path"]).anchor
        and ".." not in Path(item["path"]).parts
        and Path(item["path"]).suffix.lower() in DIAG_EXTENSIONS
        and re.fullmatch(r"(?:TIDY|[A-Z][0-9]+[a-z]?)", item["rule"]) is not None
    )


def main():
    output = {}
    try:
        payload = json.load(sys.stdin.buffer)
        if isinstance(payload, dict) and sys.argv[1:] == ["post-edit"]:
            diagnostics = check_edit(payload)
            if diagnostics:
                try:
                    queued = queue_feedback(payload, diagnostics)
                except (OSError, ValueError, RuntimeError):
                    queued = False
                if not queued:
                    print(json.dumps({"diagnostics": diagnostics}), file=sys.stderr)
        elif isinstance(payload, dict) and sys.argv[1:] == ["pre-invocation"]:
            output = consume_feedback(payload)
    except (OSError, ValueError, RuntimeError):
        pass
    # PostToolUse accepts only {}. PreInvocation can inject documented steps.
    print(json.dumps(output))


if __name__ == "__main__":
    main()
