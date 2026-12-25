# -*- coding: utf-8 -*-
"""用途：预演或应用库级 RTL 的机械格式整理。"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

CHECK_DIR = Path(__file__).resolve().parents[1] / "fpga_rtl_format_check"
if str(CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(CHECK_DIR))

from fpga_rtl_format_common import (
    candidates,
    changed_files,
    expand_rule_ids,
    in_check_scope,
    module_roots,
    project_context,
    report_path,
    scan_root,
)
from fpga_rtl_format_cleanup_common import Source, inspect, load_fixers, load_rules

# 先统一文件编码和行尾，再处理段框、段落空行、记号留白、列对齐和注释。
ORDER = (
    "R61", "R02", "V16a", "V16b",
    "N6", "R03", "R22", "R33",
    "R23", "R24", "R26", "R27", "R28",
    "R41", "R43", "R44", "R46", "R60",
    "R06", "R07", "R08", "R29", "R34", "R59",
    "R63", "V15", "V25", "V34",
)

CODE_TOKEN = re.compile(
    r"\\[^\s]+|(?:[0-9][0-9_]*)?'[sS]?[bBoOdDhH][ \t]*[0-9a-fA-FxXzZ?_]+|"
    r"[A-Za-z_$][\w$]*|\d+(?:\.\d+)?|::|\+:|-:|===|!==|<<<|>>>|\|->|\|=>|"
    r"<=|>=|==|!=|&&|\|\||<<|>>|->|[^\s]"
)


def confirmed(source, rules, level="serious"):
    """只统计指定警告等级的已确认发现。"""
    return Counter({
        rid: sum(hit["warning_level"] == level for hit in inspect(source, rule)["findings"])
        for rid, rule in rules.items()
    })


def syntax_signature(source):
    """对比有效记号、词法保护区，以及依赖物理行号的宏。"""
    text = re.sub(r"\r\n|\r", "\n", source.text)
    normalized = Source(text.encode("utf-8"), source.suffix, source.path or source.filename)
    protected = [(region.lastgroup, region[0]) for region in normalized.regions
                 if region.lastgroup != "comment" or region[0].startswith("/*")]
    code = tuple(CODE_TOKEN.findall(normalized.code))
    line_macros = tuple(normalized.point(item.start())["line"]
                        for item in re.finditer(r"\x60__LINE__\b", normalized.text))
    return code, protected, line_macros


def _step_signature_ok(source, updated, fixer):
    if not updated.eligible or updated.encoding_error is not None:
        return False, "作者、有效记号或词法保护区发生变化"
    if getattr(fixer, "ALLOW_TOKEN_REWRITE", False):
        _, orig_prot, orig_line_macros = syntax_signature(source)
        _, new_prot, new_line_macros = syntax_signature(updated)
        if orig_prot != new_prot or orig_line_macros != new_line_macros:
            return False, "词法保护区或 __LINE__ 行号发生变化"
        return True, None
    if syntax_signature(source) != syntax_signature(updated):
        return False, "作者、有效记号或词法保护区发生变化"
    return True, None


def _verify_batch(original, updated, rules, fixers, selected, changed):
    before, after = confirmed(original, rules), confirmed(updated, rules)
    if increased := sorted((after - before).keys()):
        return "新增严重警告：" + "、".join(increased)
    before_gen, after_gen = confirmed(original, rules, "general"), confirmed(updated, rules, "general")
    if increased_gen := sorted((after_gen - before_gen).keys()):
        return "新增一般警告：" + "、".join(increased_gen)
    if incomplete := [rid for rid in changed if after[rid] > 0 and after[rid] >= before[rid]]:
        return "目标严重警告未减少：" + "、".join(incomplete)
    if unstable := [rid for rid in selected if after[rid] and fixers[rid].fix(updated.raw, updated.suffix) != updated.raw]:
        return "重复整理仍会改动：" + "、".join(unstable)
    return None


def _prepare_best_effort(raw, path, rules, fixers, selected, *, project=None):
    """逐规则安全试修回退：单条规则若引发冲突则仅跳过该条，保留其余无冲突机械整理。"""
    cur = raw
    committed = []
    for rid in selected:
        cur_src = Source(cur, path.suffix, path)
        cur_src.project_root = project
        if not confirmed(cur_src, {rid: rules[rid]})[rid]:
            continue
        adjusted = fixers[rid].fix(cur, path.suffix)
        if adjusted == cur:
            continue
        step_src = Source(adjusted, path.suffix, path)
        step_src.project_root = project
        sig_ok, _ = _step_signature_ok(cur_src, step_src, fixers[rid])
        if not sig_ok:
            continue
        if _verify_batch(cur_src, step_src, rules, fixers, [rid], [rid]) is None:
            cur = adjusted
            committed.append(rid)
    return cur, committed


def prepare(raw, path, rules, fixers, selected, *, project=None):
    """在内存中整理并复核，返回待写入内容和已修规则；多规则冲突时自动回退为单规则最佳努力提交。"""
    original = Source(raw, path.suffix, path)
    original.project_root = project
    if not original.eligible or original.encoding_error is not None:
        return raw, (), None
    new = raw
    changed = []
    sig_problem = None
    for rid in selected:
        source = Source(new, path.suffix, path)
        if not confirmed(source, {rid: rules[rid]})[rid]:
            continue
        adjusted = fixers[rid].fix(new, path.suffix)
        if adjusted != new:
            step_updated = Source(adjusted, path.suffix, path)
            step_updated.project_root = project
            sig_ok, err = _step_signature_ok(source, step_updated, fixers[rid])
            if not sig_ok:
                sig_problem = err
                if len(selected) == 1:
                    return raw, [rid], err
                break
            changed.append(rid)
            new = adjusted
    if sig_problem is not None:
        be_raw, be_changed = _prepare_best_effort(raw, path, rules, fixers, selected, project=project)
        if be_changed:
            return be_raw, be_changed, None
        return raw, changed, sig_problem
    if not changed:
        return raw, (), None
    updated = Source(new, path.suffix, path)
    updated.project_root = project
    if not updated.eligible or updated.encoding_error is not None:
        if len(selected) > 1:
            be_raw, be_changed = _prepare_best_effort(raw, path, rules, fixers, selected, project=project)
            if be_changed:
                return be_raw, be_changed, None
        return raw, changed, "作者、有效记号或词法保护区发生变化"
    if not any(getattr(fixers[rid], "ALLOW_TOKEN_REWRITE", False) for rid in changed):
        if syntax_signature(original) != syntax_signature(updated):
            if len(selected) > 1:
                be_raw, be_changed = _prepare_best_effort(raw, path, rules, fixers, selected, project=project)
                if be_changed:
                    return be_raw, be_changed, None
            return raw, changed, "作者、有效记号或词法保护区发生变化"
    problem = _verify_batch(original, updated, rules, fixers, selected, changed)
    if problem is not None:
        if len(selected) > 1:
            be_raw, be_changed = _prepare_best_effort(raw, path, rules, fixers, selected, project=project)
            if be_changed:
                return be_raw, be_changed, None
        return raw, changed, problem
    return new, changed, None


def atomic_write(path, raw, expected):
    """仅替换仍与检查时相同的文件。"""
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(raw)
    try:
        if path.read_bytes() != expected:
            raise ValueError("写回前文件内容已变化")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def run(argv=None):
    parser = argparse.ArgumentParser(description="机械整理 FSK 库级 RTL。默认预演。", allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="预演并执行静态复核")
    mode.add_argument("--apply", action="store_true", help="将复核通过的改动写回")
    parser.add_argument("--verify", action="store_true", help="显式确认始终启用复核")
    parser.add_argument("--rule", action="append", help="仅整理指定规则，可重复指定")
    parser.add_argument("--root", type=Path, help="用于读取报告相对路径的工程根目录")
    parser.add_argument("--report", type=Path, help="可选检查报告，限定文件和严重警告对应的规则")
    parser.add_argument("--changed", action="store_true", help="只整理 Git 工作区中新增或修改的库内 RTL 文件")
    parser.add_argument("paths", nargs="*", type=Path, help="文件或目录，默认使用库级项目清单")
    args = parser.parse_args(argv)
    fixers = load_fixers()
    rules = load_rules()
    selected = set(
        expand_rule_ids(args.rule)
        if args.rule
        else [rid for rid, fixer in fixers.items() if not getattr(fixer, "EXPLICIT_ONLY", False)]
    )
    if unknown := sorted(selected - fixers.keys() | selected - rules.keys()):
        parser.error("没有配对修改器的规则：" + "、".join(unknown))
    selected = [rid for rid in (*ORDER, *sorted(fixers.keys() - set(ORDER))) if rid in selected]
    try:
        root = scan_root(args.paths, args.root)
        project = project_context(root, args.root is not None)
        library = module_roots(project)
        if args.changed:
            files = changed_files(root)
            if args.paths:
                allowed = set(candidates(args.paths))
                files = [p for p in files if p in allowed]
        else:
            files = candidates(args.paths or library)
        records = {}
        if args.report:
            report = json.loads(args.report.read_text(encoding="utf-8-sig"))
            if report.get("schema_version") != 1:
                raise ValueError("报告格式版本不受支持")
            records = {record["path"]: record for record in report["files"] if record["status"] == "checked"}
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))

    pending = []
    failed = remaining = 0
    for path in files:
        relative = report_path(path, root)
        if not in_check_scope(path, relative, library, project_root=project):
            continue
        try:
            raw = path.read_bytes()
            available = selected
            if args.report:
                record = records.get(relative)
                if not record:
                    continue
                if hashlib.sha256(raw).hexdigest() != record["sha256"]:
                    raise ValueError("源码与报告不一致，请重新检查")
                enabled = {rule["rule_id"] for rule in record["rules"]
                           if any(hit["warning_level"] == "serious" for hit in rule["findings"])
                           and not any(hit["warning_level"] == "general" for hit in rule["findings"])}
                available = [rid for rid in selected if rid in enabled]
            new, hits, problem = prepare(raw, path, rules, fixers, available, project=project)
            if problem:
                raise ValueError(problem)
            if new != raw:
                pending.append((path, relative, raw, new, hits))
            source = Source(new, path.suffix, path)
            source.project_root = project
            for rid in available:
                for hit in inspect(source, rules[rid])["findings"]:
                    if hit["warning_level"] == "serious":
                        remaining += 1
                        print(f"{relative}:{hit['start']['line']}  {rid} 待处理：{hit['reason']} "
                              "（本次未生成可应用的补丁）")
        except (KeyError, TypeError, ValueError, OSError) as error:
            failed += 1
            print(f"{relative}  未应用：{error}", file=sys.stderr)
    if failed:
        print(f"批量预检未通过：{failed} 个文件失败，未写回。")
        return 1

    if args.apply:
        # 写入前再检查整批候选，随后逐文件原子替换。
        try:
            for path, _, raw, _, _ in pending:
                if path.read_bytes() != raw:
                    raise ValueError(f"{path}：批量预检后内容已变化")
        except (OSError, ValueError) as error:
            print(f"批量预检未通过：{error}，未写回。", file=sys.stderr)
            return 1

    changed = 0
    for path, relative, raw, new, hits in pending:
        if args.apply:
            try:
                atomic_write(path, new, raw)
            except (OSError, ValueError) as error:
                print(f"{relative}  写回中断：{error}，此前已写入 {changed} 个文件。", file=sys.stderr)
                return 1
        changed += 1
        print(f"{relative}  {','.join(hits)}")
    print(f"{'已修改' if args.apply else '预演通过'}：{changed} 个文件，所选规则仍有 {remaining} 条待处理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

