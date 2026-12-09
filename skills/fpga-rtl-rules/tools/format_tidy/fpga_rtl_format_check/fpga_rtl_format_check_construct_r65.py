# -*- coding: utf-8 -*-
"""检查参数守卫的条件生成归属、同名定义和所属模块登记；不改动 RTL。"""

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re

import fpga_rtl_format_common as common
from fpga_rtl_format_common import Finding, Source, run
from fpga_rtl_format_common.layout import read_list

RULE_ID = "R65"
TITLE = "elaboration 守卫的写法与登记"
CATEGORY = "construct"
COVERAGE = "partial"

GUARD = re.compile(r"^[ \t]*(?P<name>\w+(?:_needs_|_supports_only_|_requires_profile_)\w+)"
                   r"[ \t]+(?P<inst>u_\w+)[ \t]*\([ \t]*\)[ \t]*;", re.M)
MODULE = re.compile(r"(?<![\w$])(?:module|macromodule)\s+(?:(?:automatic|static)\s+)?(\\\S+|[\w$]+|`\w+)")
INCLUDE = re.compile(r"\s*`include\b(?:[ \t]+\"([^\"\r\n]+)\")?")
BASE = str(Path(__file__).resolve().parents[2])
MARKER = ".fpga-workbench.json"


def base_dir(root=None):
    return Path(root or BASE or common.PROJECT_ROOT).resolve()


def module_dirs(root):
    """复用公共清单校验，不把无效条目静默当作空库。"""
    return [folder.parent for folder in common.module_roots(root)]


def definition_paths(root, modules, dependency_paths):
    """清单缺失时，按同样的排除目录规则读取本地扫描根。"""
    files = set(dependency_paths)
    errors = []
    folders = [module / "rtl" for module in modules] if modules else ([root] if root else [])
    for folder in folders:
        for base, dirs, names in os.walk(folder, onerror=errors.append):
            if not modules:
                dirs[:] = [name for name in dirs if name.lower() not in common.EXCLUDED
                           and not name.lower().startswith(("_bak_", "_archive"))]
            files.update((Path(base) / name).resolve() for name in names
                         if Path(name).suffix.lower() in common.EXTENSIONS)
    return files, [str(error) for error in errors]


def scoped_path(path, module):
    try:
        resolved = path.resolve()
    except RuntimeError as error:
        raise ValueError(f"无法解析 {path}：{error}") from error
    if not resolved.is_relative_to(module.resolve()):
        raise ValueError(f"{path} 位于所属模块目录之外")
    return resolved


def module_document(module, value):
    if isinstance(value, str):
        relative = Path(value.replace("\\", "/"))
        if not PureWindowsPath(value).anchor and relative.suffix.lower() == ".md":
            return scoped_path(module / relative, module)
    raise ValueError(f"{value!r} 必须是 {module} 内的相对 Markdown 路径")


def registration_owner(root, modules, directory):
    """从 RTL 所在目录向上寻找，遇到清单模块或工程根即停止。"""
    if directory is None or not directory.is_relative_to(root):
        return None, None
    if modules:
        owners = [module for module in modules if directory.is_relative_to(module / "rtl")]
        if len(owners) != 1:
            return None, None
        boundary = fallback = owners[0]
    else:
        boundary = root
        fallback = root if directory == root else None
    for folder in (directory, *directory.parents):
        if not folder.is_relative_to(boundary):
            break
        marker = folder / MARKER
        try:
            marker.lstat()
        except FileNotFoundError:
            pass
        else:
            return fallback, marker
        if fallback is None and folder.name.lower() == "rtl" and folder != boundary:
            fallback = folder.parent
    return fallback, None


def registration_paths(root, modules, module, marker):
    files = set()
    if marker is not None:
        try:
            data = json.loads(scoped_path(marker, marker.parent).read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict) or data.get("kind") not in ("module", "project", "subsystem", "board_prj"):
                raise ValueError("kind 必须为 module、project、subsystem 或 board_prj")
            if data["kind"] == "module":
                module = marker.parent
                spec = module_document(module, data.get("spec"))
                if not spec.is_file():
                    raise ValueError(f"spec 指定的 Markdown 文件不可读取：{spec}")
                files.add(spec)
            elif data["kind"] == "board_prj":
                module = marker.parent
                if data.get("spec"):
                    spec = module_document(module, data.get("spec"))
                    if spec.is_file():
                        files.add(spec)
            elif module == marker.parent and module not in modules:
                module = None
        except (OSError, ValueError) as error:
            raise ValueError(f"{marker}：{error}") from error
    if module is None:
        raise ValueError(f"无法通过模块清单、{MARKER} 或 rtl 目录确定所属模块")

    try:
        manifest = (root / "format_tidy/design_modules.json").read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        configured = {}
    else:
        configured = json.loads(manifest).get("guard_documents", {})
        if not isinstance(configured, dict):
            raise ValueError("guard_documents 必须按清单模块路径组织")
    for name, paths in configured.items():
        registered = root / name
        if Path(name).anchor or registered not in modules or not isinstance(paths, list):
            raise ValueError(f"guard_documents 的 {name!r} 必须是已登记模块下的 Markdown 路径列表")
        for value in paths:
            try:
                path = module_document(registered, value)
            except ValueError as error:
                raise ValueError(f"guard_documents 的 {name!r}：{error}") from error
            if registered == module:
                files.add(path)

    try:
        files.update(scoped_path(path, module) for path in scoped_path(module / "spec", module).iterdir()
                     if path.suffix.lower() == ".md")
    except FileNotFoundError:
        pass
    for verif_rel in ("verif/verif.md", "verif/coverage.md"):
        coverage = scoped_path(module / verif_rel, module)
        try:
            coverage.stat()
        except FileNotFoundError:
            pass
        else:
            files.add(coverage)
    return sorted(files)


def cache_signature(root=None, dependency_paths=()):
    """守卫定义、登记和清单变化也必须使缓存失效。"""
    try:
        root = base_dir(root)
        modules = module_dirs(root)
        files, errors = definition_paths(root, modules, dependency_paths)
        paths = {root / "format_tidy/design_modules.json", *files}
        records = [("rtl", error) for error in sorted(errors)]
        registrations = set()
        for directory in sorted({path.parent for path in dependency_paths}):
            try:
                registrations.add(registration_owner(root, modules, directory))
            except OSError as error:
                records.append(("guard_documents", str(error)))
        for module, marker in sorted(registrations, key=str):
            try:
                if marker is not None:
                    paths.add(scoped_path(marker, marker.parent))
                paths.update(registration_paths(root, modules, module, marker))
            except (OSError, ValueError, TypeError) as error:
                records.append(("guard_documents", str(error)))
        for path in sorted(paths):
            try:
                records.append((str(path), hashlib.sha256(path.read_bytes()).hexdigest()))
            except OSError as error:
                records.append((str(path), str(error)))
        return [[str(module) for module in modules], records]
    except (OSError, ValueError, TypeError, KeyError) as error:
        return ["unresolved", str(error)]


def statement_end(text, start, limit):
    """已屏蔽源码中的简单语句边界；不能配对时返回 None。"""
    start += len(text[start:limit]) - len(text[start:limit].lstrip())
    first = re.match(r"[A-Za-z_]\w*", text[start:limit])
    keyword = first[0] if first else ""
    if keyword in {"begin", "case", "casez", "casex"}:
        opening = "begin" if keyword == "begin" else "case"
        closing = "end" if opening == "begin" else "endcase"
        pattern = r"\b(?:begin|end)\b" if opening == "begin" else r"\b(?:case|casez|casex|endcase)\b"
        depth = 0
        for token in re.finditer(pattern, text[start:limit]):
            depth += -1 if token[0] == closing else 1
            if depth == 0:
                end = start + token.end()
                label = re.match(r"\s*:\s*[A-Za-z_]\w*", text[end:limit])
                return end + label.end() if label else end
        return None
    if keyword in {"if", "for"}:
        bracket = re.match(r"\s*\(", text[start + len(keyword):limit])
        if not bracket:
            return None
        pos = start + len(keyword) + bracket.end() - 1
        close, _ = read_list(text[:limit], pos, allow_semicolon=keyword == "for")
        end = statement_end(text, close + 1, limit) if close is not None else None
        if keyword == "if" and end is not None:
            tail = re.match(r"\s*else\b", text[end:limit])
            if tail:
                return statement_end(text, end + tail.end(), limit)
        return end
    # 普通声明/实例/赋值只在配对括号外以分号结束。
    stack = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    for pos in range(start, limit):
        char = text[pos]
        if char in pairs:
            stack.append(pairs[char])
        elif char in ")]}":
            if not stack or stack.pop() != char:
                return None
        elif char == ";" and not stack:
            return pos + 1
    return None


def guard_scope(text, pos):
    """返回 (True/False/None, 条件范围)，支持显式和隐式条件生成。"""
    units = list(MODULE.finditer(text, 0, pos))
    if not units:
        return None, None
    unit = units[-1]
    stop = re.search(r"\bendmodule\b", text[unit.end():])
    if not stop:
        return None, None
    limit = unit.end() + stop.start()
    if pos >= limit:
        return None, None
    header = statement_end(text, unit.end(), limit)
    if header is None or pos < header:
        return None, None
    generated = 0
    for token in re.finditer(r"\b(?:generate|endgenerate)\b", text[header:limit]):
        generated += 1 if token[0] == "generate" else -1
        if generated < 0:
            return None, None
    if generated:
        return None, None
    # 模块级条件生成不能由过程内的 if 冒充。
    for proc in re.finditer(r"\b(always(?:_ff|_comb|_latch)?|initial|final|function|task)\b", text[header:pos]):
        start = header + proc.start()
        body = header + proc.end()
        if proc[1] in {"function", "task"}:
            tail = re.search(r"\bend" + proc[1] + r"\b", text[body:limit])
            end = body + tail.end() if tail else None
        else:
            event = re.match(r"\s*@\s*(\(|\*)", text[body:limit])
            if event:
                opening = body + event.end() - 1
                close = read_list(text[:limit], opening)[0] if event[1] == "(" else opening
                body = close + 1 if close is not None else limit
            end = statement_end(text, body, limit)
        if end is None or start <= pos < end:
            return None, None
    uncertain = False
    for branch in re.finditer(r"\bif\s*\(", text[header:pos]):
        start = header + branch.start()
        close = read_list(text[:limit], header + branch.end() - 1)[0]
        end = statement_end(text, start, limit) if close is not None else None
        if end is None:
            uncertain = True
        elif close < pos < end:
            return (None, None) if uncertain else (True, (start, end))
    return (None if uncertain else False), None


def conditional_at(source, pos):
    depth = 0
    for region in source.regions:
        if region.start() >= pos:
            break
        if region.lastgroup == "directive":
            name = re.match(r"\s*`(\w+)", region[0])[1]
            depth += 1 if name in {"ifdef", "ifndef"} else -1 if name == "endif" else 0
    return depth != 0


def guard_context(source, position):
    """只把可确认属于模块级 if 生成分支的候选视作参数守卫。"""
    scope, span = guard_scope(source.code, position)
    if scope is None or conditional_at(source, position):
        return None
    if span and "`" in source.code[span[0]:span[1]]:
        return None
    for region in source.regions:
        if region.lastgroup == "directive" and (
                (region.start() < position and INCLUDE.match(region[0]))
                or (span and span[0] < region.start() < span[1]
                    and re.match(r"\s*`(?:ifdef|ifndef|elsif|else|endif|include)\b", region[0]))):
            return None
    return scope


def guard_definitions(source):
    """枚举已知 RTL 的模块定义，保留读取或预处理造成的歧义。"""
    root = base_dir(source.project_root)
    try:
        modules = module_dirs(root)
        local_root = root if source.project_root is not None else None
        files, errors = definition_paths(local_root, modules, source.dependency_paths)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return (), {}, [str(error)]

    sources = [source]
    if not modules and (local_root is None or source.path is None or not source.path.is_relative_to(local_root)):
        errors.append("缺少可读取的本地 RTL 扫描范围")
    for path in sorted(files):
        if path == source.path:
            continue
        try:
            item = Source(path.read_bytes(), path.suffix, str(path))
            if item.encoding_error is not None:
                raise ValueError("RTL 不能按 UTF-8 解码")
            sources.append(item)
        except (OSError, ValueError) as error:
            errors.append(f"{path}: {error}")

    definitions = {}
    for item in sources:
        if re.search(r"^[ \t]*`[A-Za-z_]\w*", item.code, re.M):
            errors.append(f"{item.filename or '当前源'} 含有可能生成声明的独立宏调用")
        code = list(item.code)
        escaped = [region for region in item.regions if region.lastgroup == "escaped"]
        for region in escaped:
            code[region.start():region.end()] = item.text[region.start():region.end()]
        for match in MODULE.finditer("".join(code)):
            if any(region.start() <= match.start() < region.end() for region in escaped):
                continue
            name = match[1].lstrip("\\")
            if name.startswith("`") or item.code.startswith("`", match.end(1)):
                errors.append(f"{item.filename or '当前源'} 的模块名需要宏展开")
            else:
                definitions[name] = definitions.get(name, False) or not conditional_at(item, match.start())
        for region in item.regions:
            if region.lastgroup == "directive" and (include := INCLUDE.match(region[0])):
                if not include[1] or item.path is None or (item.path.parent / include[1]).resolve() not in files:
                    errors.append(f"{item.filename or '当前源'} 包含本地扫描未覆盖的 include")
    return modules, definitions, errors


def check(source):
    guards = [guard for guard in GUARD.finditer(source.code) if not any(
        guard.start("name") <= region.start() < guard.end() and region.lastgroup in {"string", "escaped"}
        for region in source.regions)]
    if not guards:
        return

    root = base_dir(source.project_root)
    modules, definitions, errors = guard_definitions(source)
    documents = []
    try:
        directory = source.path.parent if source.path is not None else None
        module, marker = registration_owner(root, modules, directory)
        for path in registration_paths(root, modules, module, marker):
            documents.append(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError, KeyError) as error:
        errors.insert(0, str(error))

    for guard in guards:
        name = guard["name"]
        scope = guard_context(source, guard.start("name"))
        if scope is None:
            yield Finding(*guard.span("name"), f"{name} 的生成分支受预处理或未解析结构影响，归属未确认。", "unresolved", None)
            continue
        if not scope:
            yield Finding(*guard.span("name"), f"{name} 不在 generate 的 if 分支里；守卫未受条件生成保护。")
            continue
        if name in definitions:
            if definitions[name]:
                yield Finding(*guard.span("name"), f"{name} 已存在同名模块定义，不能保持故意无定义的参数守卫。")
            else:
                yield Finding(*guard.span("name"), f"{name} 的同名模块定义受条件编译影响。", "unresolved", None)
            continue
        if errors:
            yield Finding(*guard.span("name"), f"{name} 的定义/登记范围读取未完成：{errors[0]}", "unresolved", None)
            continue
        identifier = re.compile(r"(?<![\w$])" + re.escape(name) + r"(?![\w$])")
        registered = any(identifier.search(text) for text in documents)
        if not registered:
            yield Finding(*guard.span("name"), f"{name} 没有在所属模块的标记 spec、spec/*.md、verif/coverage.md "
                          "或 guard_documents 指定的文档里确认登记。", "review", None)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
