# -*- coding: utf-8 -*-
"""用途：提供行、段框、括号与块布局的共用判定。"""

import re
from bisect import bisect_left

from . import COMMENT_TAGS, COMMENT_TAG_RE, DIRECTIVE, Finding


SECTIONS = ("Local Parameters", "Types", "Registers", "Combinational Logic", "Sequential Logic",
            "Functions Module", "Task Module", "Module Instantiation", "Assertions", "Other")
INTERFACE_SECTIONS = ("Local Parameters", "Types", "Signals", "Modports", "Assertions", "Other")
OPTIONAL = {"Debug core"}
HEADER = ("File Name", "Module Name", "Created Date", "Updated Date", "Version", "Author", "Copyright", "Open Source")
SUBTITLE = re.compile(r"//---- \S(?:.*\S)? ----[ \t]*$")
SUBLIKE = re.compile(r"//[ \t]*-{2,}[ \t]+\S")
SUBTITLE_SHAPE = re.compile(
    r"//[ \t]*-{2,}(?:[ \t]+|(?!-))(?P<title>\S(?:.*?\S)?)(?:[ \t]+-+|-{2,})(?P<marker>[ \t]+#)?[ \t]*$"
)
ASSERTION_FIELD = re.compile(r"^[ \t]*//[ \t]*(ASSERT): (\S.*)$")
PACKAGE_IMPORT = re.compile(r"\s*import\b[^;]*;")
CONCURRENT_ASSERTION = re.compile(
    r"^[ \t]*(?:\w+[ \t]*:[ \t]*)?(assert|assume|cover)\s+property\s*\(", re.M
)
BLOCK = re.compile(r"^[ \t]*(?:always(?:_ff|_comb|_latch)?|function|task)\b")
# Match in the lexical view, where quoted delimiters, comments and escaped names are masked.
# The opening in an always @(*) event control is not an attribute.
ATTRIBUTE_INSTANCE = re.compile(r"\(\*(?!\s*\))(?:(?!\(\*|\*\)).)*\*\)", re.S)
NONSPACE = re.compile(r"\S")
SIGNAL_TYPES = frozenset("logic wire reg bit tri tri0 tri1 uwire wand wor integer int byte shortint longint time".split())
ATTRIBUTE_SIGNAL_TYPES = SIGNAL_TYPES | frozenset("triand trior trireg".split())


def next_tab_stop(column, width=4):
    """返回严格大于 column 的下一个 4 空格制表位（至少留 1 空格）。"""
    return ((column // width) + 1) * width


def ceil_tab_stop(column, width=4):
    """返回不小于 column 的最近 4 空格制表位。"""
    return -(-column // width) * width


def attribute_spans(source):
    """定位实际属性的分隔符；引号、注释和指令中的同形文本不参与。"""
    return ATTRIBUTE_INSTANCE.finditer(source.code)


def attribute_layout(source):
    """屏蔽属性内容，并将行首属性与同一预处理区的下一语法项绑定。"""
    attributes = list(attribute_spans(source))
    if not attributes:
        return source.code, source.code_lines, {}
    chunks = []
    offset = 0
    for attribute in attributes:
        chunks.extend((source.code[offset:attribute.start()], re.sub(r"[^\r\n]", " ", attribute[0])))
        offset = attribute.end()
    code = "".join([*chunks, source.code[offset:]])
    lines = [code[base:base + len(line)] for base, line in zip(source.starts, source.code_lines)]
    directive_starts = [region.start() for region in source.regions if region.lastgroup == "directive"]
    attached = {}
    for attribute in attributes:
        row = source.point(attribute.start())["line"] - 1
        if code[source.starts[row]:attribute.start()].strip():
            continue
        target = NONSPACE.search(code, attribute.end())
        if target is None:
            continue
        barrier = bisect_left(directive_starts, attribute.end())
        if barrier < len(directive_starts) and directive_starts[barrier] < target.start():
            continue
        target_row = source.point(target.start())["line"] - 1
        attached.setdefault(target_row, []).append(attribute)
    return code, lines, attached


def directives(source):
    """返回指令所在行和原始参数。"""
    for region in source.regions:
        if region.lastgroup == "directive" and (match := DIRECTIVE.match(region[0])):
            yield source.point(region.start())["line"] - 1, match[1], (match[2] or "").split("//", 1)[0].strip()


def prologue(source):
    limit = source.point(source.units[0].start(1))["line"] - 1 if source.units else len(source.lines)
    return [row for row in directives(source) if row[0] < limit]


def epilogue(source):
    ends = list(re.finditer(r"^[ \t]*end(?:module|package|interface)\b", source.code, re.M))
    if not ends:
        return None, []
    end = source.point(ends[-1].start())["line"] - 1
    return end, [row for row in directives(source) if row[0] > end]


def section_groups(source):
    """每个编译单元独立取得标题列表；module 上方紧邻的 Interface 框归入该单元首部。"""
    unit_ends = [source.point(m.start())["line"] - 1
                 for m in re.finditer(r"^[ \t]*end(?:module|package|interface)\b", source.code, re.M)]
    for i, unit in enumerate(source.units):
        start = source.point(unit.start(1))["line"] - 1
        end = source.point(source.units[i+1].start(1))["line"] - 1 if i+1 < len(source.units) else len(source.lines)
        pre_limit = max((row for row in unit_ends if row < start), default=-1)
        pre_boxes = [(row, label) for row, label in source.boxes if pre_limit < row < start and label == "Interface"]
        body_boxes = [(row, label) for row, label in source.boxes if start < row < end]
        yield start, end, [*pre_boxes, *body_boxes]


def section_orders(source):
    """按编译单元首行提供必需及可选框的顺序。"""
    orders = {}
    for unit in source.units:
        start = source.point(unit.start(1))["line"] - 1
        kw = unit[0].split()[0]
        if kw == "interface":
            orders[start] = INTERFACE_SECTIONS
        elif kw == "package":
            orders[start] = (*SECTIONS, "Debug core")
        else:
            orders[start] = ("Interface", *SECTIONS, "Debug core")
    return orders


def nearest_comments(source, i):
    """返回紧邻某行的普通注释组，索引保持源码顺序。"""
    rows = []
    j = i - 1
    while j >= 0:
        value = source.lines[j].strip()
        if not value.startswith("//") or value.startswith("//===="):
            break
        rows.append(j)
        j -= 1
    return rows[::-1]


def blocks(source):
    return (i for i, line in enumerate(source.code_lines) if BLOCK.match(line))


def standalone_comments(source):
    for match in source.comments:
        if not match[0].startswith("//"):
            continue
        row = source.point(match.start())["line"] - 1
        if not source.text[source.starts[row]:match.start()].strip():
            yield row, match[0], match


def subtitle_shape(value):
    """识别带标题文字的双侧横线，包括尚未规范的空白。"""
    shape = SUBTITLE_SHAPE.fullmatch(value)
    if shape and shape["title"].strip("- \t"):
        return shape
    return None


def is_tag_heading(value):
    """识别 17 个官方 // TAG: 中文说明 块级标题注释。"""
    m = COMMENT_TAG_RE.match(value.strip())
    return bool(m and m.group(1) in COMMENT_TAGS)


def concurrent_assertions(source):
    """返回能配对属性括号、且未跨越条件编译的并发断言。"""
    conditional = [source.starts[row] for row, name, _ in directives(source)
                   if name in {"ifdef", "ifndef", "else", "elsif", "endif"}]
    for match in CONCURRENT_ASSERTION.finditer(source.code):
        closing, _ = read_list(source.code, match.end() - 1)
        if closing is not None and not any(match.start() < pos < closing for pos in conditional):
            yield match, closing


def after_header_imports(code, offset):
    while match := PACKAGE_IMPORT.match(code, offset):
        offset = match.end()
    return offset


def ansi_port_spans(source):
    """返回模块名与可确认的 ANSI 表项。条件编译里的模块或端口表不作绑定。"""
    conditions = []
    for region in source.regions:
        if region.lastgroup == "directive" and (item := re.match(r"\s*`(ifdef|ifndef|elsif|else|endif)\b", region[0])):
            conditions.append((region.start(), item[1]))
    for header in re.finditer(r"(?m)^\s*module\s+(?:(?:automatic|static)\s+)?(\w+)\b", source.code):
        offset = after_header_imports(source.code, header.end())
        port = re.match(r"\s*(#\s*)?\(", source.code[offset:])
        closing, entries = read_list(source.code, offset + port.end() - 1) if port else (None, [])
        if closing is not None and port[1]:
            opening = re.match(r"\s*\(", source.code[closing+1:])
            closing, entries = read_list(source.code, closing + opening.end()) if opening else (None, [])
        depth = sum(1 if key in {"ifdef", "ifndef"} else -1 if key == "endif" else 0
                    for offset, key in conditions if offset < header.start(1))
        if closing is None or depth or any(header.start(1) <= offset <= closing for offset, _ in conditions):
            yield header[1], []
        else:
            yield header[1], entries


def ansi_port_lists(source):
    """供端口索引使用的文本视图。"""
    for module, entries in ansi_port_spans(source):
        yield module, [(source.code[a:b].strip(), source.text[a:b]) for a, b in entries]


def index_instance_ports(sources):
    """同次扫描建立固定位宽与必接输入索引，跳过同名多定义。"""
    from fpga_rtl_format_check_construct_v21 import fixed_ports_from_entries
    from fpga_rtl_format_check_other_o02 import required_inputs

    modules = {}
    for source in sources:
        for name, entries in ansi_port_lists(source):
            modules[name] = ([], []) if name in modules else (
                sorted(fixed_ports_from_entries(entries)), sorted(required_inputs(entries)))
    return tuple({name: ports[i] for name, ports in modules.items() if ports[i]} for i in (0, 1))


def field_lines(source):
    return [(i, m[1].strip(), m[2].strip()) for i, line in enumerate(source.lines)
            if source.starts[i] < source.header_limit
            and (m := re.fullmatch(r"//[ \t]+([^:]+?):[ \t]*(.*?)[ \t]*//[ \t]*", line.rstrip("\r\n")))
            and m[1].strip() in HEADER]


def file_header_frame(source, fields):
    """定位包住顶部元数据字段的两条独立框线。"""
    if not fields:
        return None, None
    lines = [row for row, text, match in standalone_comments(source)
             if match.start() < source.header_limit and re.fullmatch(r"//=+//[ \t]*", text)]
    first, last = fields[0][0], fields[-1][0]
    return (max((row for row in lines if row < first), default=None),
            min((row for row in lines if row > last), default=None))


def indentation(source, module_rows=None, *, attributed_declarations=None):
    """用平衡的显式语法块确定列位，无法建模的控制区标待确认。"""
    stack = []
    branches = []
    directive_names = {i: name for i, name, _ in directives(source)}
    conditional = {i: name for i, name in directive_names.items() if name in {"ifdef", "ifndef", "else", "elsif", "endif"}}
    assertions = {source.point(match.start())["line"] - 1: closing
                  for match, closing in concurrent_assertions(source)}
    closes = {"endmodule": "module", "endpackage": "package", "endinterface": "interface",
              "endgenerate": "generate", "endfunction": "function", "endtask": "task",
              "endcase": "case", "endproperty": "property", "end": "begin"}
    code, code_lines, attached_attributes = attribute_layout(source)
    processes_at_module = {"always", "always_ff", "always_comb", "always_latch"}
    flat_blocks = {"function": "flat_function", "generate": "flat_generate"}
    # `package` 不计入缩进层级：包内直属项写顶格（eth_axis_pkg）或缩进一级（c2d_pkg）
    # 都是工程里真实存在的写法，规则只要求**同一个包内一致**。因此包本身不加层级，
    # 而是记住它第一个直属项的实际缩进，后续直属项与它对齐。
    uncounted = {"head)", "flat_begin", "flat_panel)", "item", "package", *flat_blocks.values()}
    instance_starts = set()
    instance_closers = set()
    for start, panels in instances(source, code=code):
        instance_starts.add(source.point(start)["line"] - 1)
        for opening, closing, _, _ in panels:
            opening_row = source.point(opening)["line"] - 1
            closing_row = source.point(closing)["line"] - 1
            if closing_row > opening_row and not code[source.starts[closing_row]:closing].strip():
                instance_closers.add(closing_row)
    continuation_end = -1
    case_value_indent = None
    local_types = set()
    # 每个打开着的子程序体，到当前位置为止是否已经出现过可综合语句。
    # 键是当前栈的元组，值是 bool —— 「局部声明之前有语句时落在语句缩进上」要用它。
    body_statements = {}
    # 每个子程序体里第一条可综合语句的缩进。局部声明「之前有语句」时要落在它上面。
    body_statement_indent = {}
    # 每个子程序体的声明头缩进，用于决定局部声明用绝对工程列还是「头 + 4」。
    sub_program_head = {}
    # 每个 package 的基准缩进：取它第一个直属项的实际列位，之后全包按它对齐。
    package_shift = {}
    for i, line in enumerate(code_lines):
        s = line.strip()
        if keyword := conditional.get(i):
            case_value_indent = None
            if keyword in {"ifdef", "ifndef"}:
                branches.append((stack.copy(), [], False))
            elif not branches:
                yield source.uncertain("条件编译指令缺少起点。", source.starts[i])
                return
            else:
                initial, endings, has_else = branches[-1]
                endings.append(stack.copy())
                if keyword == "endif":
                    branches.pop()
                    if not has_else:
                        endings.append(initial)
                    if any(end != endings[0] for end in endings[1:]):
                        yield source.uncertain("条件编译各分支结束时的块层级不同。", source.starts[i])
                        return
                else:
                    branches[-1] = (initial, endings, has_else or keyword == "else")
                    stack = initial.copy()
            continue
        if not s or i <= continuation_end:
            continue
        # 属性续行由 R32 管理。失败动作的 begin/end 和内部语句仍按实际块层级检查。
        if (closing := assertions.get(i)) is not None:
            tail = code[closing + 1:]
            block = re.match(r"\s*else[ \t]+(begin)(?:[ \t]*:[ \t]*\w+)?[ \t]*(?=\r|\n|$)", tail)
            if block:
                closing_row = source.point(closing)["line"] - 1
                action_row = source.point(closing + 1 + block.start(1))["line"] - 1
                if not any(row in conditional for row in range(closing_row + 1, action_row + 1)):
                    continuation_end = action_row - 1
                    if action_row == closing_row:
                        stack.append("begin")
                        continuation_end = closing_row
                    continue
            action = re.match(r"\s*(?:(?:else\s+)?\$(?:error|fatal|warning|info)\s*\([^;]*?\)\s*)?;", tail)
            if action:
                end_row = source.point(closing + action.end())["line"] - 1
                if not any(row in conditional for row in range(i + 1, end_row + 1)):
                    continuation_end = end_row
                    continue
        statement = s
        first = re.match(r"\w+|[)}]", statement)
        key = first[0] if first else ""
        if key == "module":
            local_types.clear()
        close = closes.get(key, key if key in {")", "}"} else None)
        header_close = close == ")" and bool(stack and stack[-1] == "head)")
        type_close = close == "}" and bool(stack and stack[-1] == "module_type}")
        flat_panel_close = close == ")" and bool(stack and stack[-1] == "flat_panel)")
        flat_close = close == "begin" and bool(stack and stack[-1] == "flat_begin")
        flat_block_close = close in flat_blocks and bool(stack and stack[-1] == flat_blocks[close])
        module_header_close = header_close and stack[:-1] in (["module"], ["interface"])
        if header_close:
            close = "head)"
        if flat_close:
            close = "flat_begin"
        if flat_block_close:
            close = flat_blocks[close]
        if flat_panel_close:
            close = "flat_panel)"
        if type_close:
            close = "module_type}"
        if close and stack and stack[-1] == "item" and close in {"begin", "case"}:
            stack.pop()
        if close:
            if not stack or stack[-1] != close:
                yield source.uncertain("无法将闭合记号与其语法块配对。", source.starts[i])
                return
            stack.pop()
        if stack and stack[-1] == "item" and close == "begin":
            stack.pop()
        module_direct = stack == ["module"]
        interface_direct = stack == ["interface"]
        if interface_direct and key == "modport":
            match = re.match(r"modport[ \t]+[A-Za-z_][\w$]*[ \t]*\(", statement)
            closing, _ = read_list(code, source.starts[i] + line.index(statement) + match.end() - 1) if match else (None, ())
            if closing is None:
                yield source.uncertain("modport 的端口表边界需确认。", source.starts[i])
                return
            end_row = source.point(closing)["line"] - 1
            end_prefix = code[source.starts[end_row]:closing]
            after = code[closing + 1:source.starts[end_row] + len(code_lines[end_row])]
            if not re.fullmatch(r"\s*;\s*", after) or any(row in directive_names for row in range(i + 1, end_row + 1)):
                yield source.uncertain("多个 modport 或条件表的排版需确认。", source.starts[i])
                return
            for row in range(i, end_row + 1):
                text = code_lines[row]
                if not text.strip():
                    continue
                expected = 16 if row in {i, end_row} else 20
                if i < row == end_row and end_prefix.strip():
                    yield source.line(row, "多行 modport 的闭合 ); 须独立成行。")
                elif len(text[:len(text) - len(text.lstrip(" \t"))].expandtabs(4)) != expected:
                    yield source.line(row, f"modport 此行须从第 {expected + 1} 列开始。")
            continuation_end = end_row
            continue
        if module_direct and module_rows is not None:
            module_rows.add(i)
        module_type = module_direct and bool(re.match(r"typedef[ \t]+(?:enum|struct)\b", statement))
        if type_close and (name := re.match(r"}\s*(\w+)\s*;", statement)):
            local_types.add(name[1])
        elif module_direct and key == "typedef" and (name := re.search(r"\b(\w+)\s*;$", statement)):
            local_types.add(name[1])
        flat_process = module_direct and key in processes_at_module
        flat_block = module_direct and key in flat_blocks
        function_header = header_close and stack[-1:] in (["flat_function"], ["function"])
        flat_instance = module_direct and i in instance_starts
        expected = 4 * (sum(item not in uncounted for item in stack) - int(header_close))
        if "module_type}" in stack:
            expected += 12
        first_tok = statement.split(None, 1)[0] if statement.strip() else ""
        custom_signal = (
            (key in local_types or key.endswith("_t") or "::" in first_tok)
            and bool(re.match(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)?\s+(?:\[[^\]]+\]\s*)*[A-Za-z_]\w*\s*(?:\[|=|;|,)", statement))
        )
        attributes = attached_attributes.get(i, ())
        signal = key in SIGNAL_TYPES or custom_signal or (attributes and key in ATTRIBUTE_SIGNAL_TYPES)
        module_signal_attribute = attributes and (module_direct or interface_direct) and signal
        if module_signal_attribute and attributed_declarations is not None:
            attributed_declarations[i] = len(line) - len(line.lstrip(" \t"))
        fixed_column = False
        sub_body_column = False
        if key in {"parameter", "localparam"} or ((module_direct or interface_direct) and signal) or module_type or type_close:
            # 参数和模块直属信号声明使用工程固定列。
            expected = 16
            fixed_column = True
        elif flat_process or flat_close or flat_instance or flat_block or flat_block_close or (module_direct and key == "assign"):
            expected = 0
        elif module_header_close:
            expected = 4
        elif function_header:
            expected += 4
        elif stack[-1:] in (["flat_function"], ["function"], ["task"]) and key in SIGNAL_TYPES:
            # 用户口径：子程序体内的信号声明从四个缩进之后开始 —— 即「声明头缩进 + 16」。
            # 声明头在 0 列时就是 16 列；包里缩进 4 列的函数就是 8 列，不会越过声明头。
            # 若此前已有可综合语句，则落在语句的缩进（声明头 + 4）上。
            # 局部声明的类型列（用户口径 2026-11-26）：
            #   * 顶格（第 0 列）的子程序：用工程的绝对固定列 16（即「四个缩进之后」），
            #     与模块直属声明同一组，位宽 24、名称 68；
            #   * 子程序本身缩在容器里（如包内的函数从第 5 列起）：用声明头 + 4，
            #     否则绝对列 16 会把它顶到声明头左边；
            #   * 声明之前已有可综合语句时，落在**那条语句的缩进**上（同一缩进位置），
            #     即「就在可综合语句后一个缩进的位置开始」。
            sub_body_column = True
            scope = tuple(stack)
            head_indent = sub_program_head.get(scope)
            if scope in body_statement_indent:
                expected = body_statement_indent[scope]
            elif head_indent == 0:
                expected = 16
            elif head_indent is None:
                expected = 16
            else:
                expected = head_indent + 4
        elif i in instance_closers and not flat_panel_close:
            expected += 4
        prefix = line[:len(line) - len(line.lstrip(" \t"))]
        # 包本身不贡献缩进层级：包内直属项写顶格（eth_axis_pkg 的 function）或缩进一级
        # （c2d_pkg 的 typedef/function）都是工程里真实存在且自洽的写法。规则只要求
        # **同一个包内一致**，因此以「包里第一个非固定列直属项的缩进」作为该包的基准。
        #
        # 固定列的行（参数、声明）本来就是绝对列位，不参与这个偏移。
        fresh_package = False
        if "package" in stack:
            key_pkg = tuple(stack[:stack.index("package") + 1])
            direct = stack[-1:] == ["package"]
            if (key_pkg not in package_shift and not close and not fixed_column
                    and not s.startswith("//") and direct):
                # 这一行定义本包的基准：它自己就是基准，不参与偏移。
                package_shift[key_pkg] = len(prefix.expandtabs(4))
                fresh_package = True
            if fresh_package:
                expected = len(prefix.expandtabs(4))
            elif not fixed_column and not sub_body_column:
                # 包内其余行整体平移包基准；固定列（参数/声明）与子程序局部声明
                # 都不平移 —— 前者是绝对列位，后者已经按声明头实际位置算过。
                expected += package_shift.get(key_pkg, 0)
        if case_value_indent is not None and not close and s.endswith(";"):
            if len(prefix.expandtabs(4)) != case_value_indent:
                yield Finding(source.starts[i], source.starts[i] + len(prefix),
                              f"行首缩进应为 {case_value_indent} 空格，实际 {len(prefix.expandtabs(4))} 列。")
            case_value_indent = None
            continue
        case_value_indent = None
        inline_attribute = False
        for index, attribute in enumerate(attributes):
            row = source.point(attribute.start())["line"] - 1
            end_row = source.point(attribute.end())["line"] - 1
            actual = len(source.text[source.starts[row]:attribute.start()].expandtabs(4))
            if actual != expected:
                yield Finding(attribute.start(), attribute.end(),
                              f"属性应从第 {expected + 1} 列开始，实际为第 {actual + 1} 列。")
            if module_signal_attribute:
                next_row = source.point(attributes[index + 1].start())["line"] - 1 if index + 1 < len(attributes) else i
                if next_row != end_row + 1:
                    yield Finding(attribute.start(), attribute.end(), "模块级信号属性须独立成行并紧邻下方声明。")
            inline_attribute |= end_row == i
        if not inline_attribute and not re.match(r"(?:&&|\|\||[?:+*/]|- )", s):
            if len(prefix.expandtabs(4)) != expected:
                yield Finding(source.starts[i], source.starts[i] + len(prefix),
                              f"行首缩进应为 {expected} 空格，实际 {len(prefix.expandtabs(4))} 列。")
        # 记住：这个子程序体里已经有可综合语句了。局部声明据此决定 16 还是 4。
        # 只在真正的语句处置位：声明本身、闭合记号、子程序头闭表行都不算。
        if (stack[-1:] in (["flat_function"], ["function"], ["task"])
                and not close and key not in SIGNAL_TYPES):
            scope = tuple(stack)
            body_statements[scope] = True
            body_statement_indent.setdefault(
                scope, len(line[:len(line) - len(line.lstrip(" \t"))].expandtabs(4)))
        if stack[-1:] == ["case"] and (equal := case_table_assignment(line)) is not None and not line[equal:].strip():
            case_value_indent = expected + 4
            continue
        guard = re.match(r"(?:(?:end\s+)?else\s+)?if\s*\(", statement)
        if guard and statement.count("(") > statement.count(")"):
            opening = source.starts[i] + line.index(statement) + guard.end() - 1
            closing, _ = read_list(code, opening)
            if closing is not None:
                end_row = source.point(closing)["line"] - 1
                after = code[closing + 1:source.starts[end_row] + len(code_lines[end_row])]
                if re.fullmatch(r"[ \t]*begin(?:[ \t]*:[ \t]*\w+)?\s*", after) and not any(
                    row in conditional for row in range(i + 1, end_row + 1)
                ):
                    stack.append("begin")
                    continuation_end = end_row
                    continue
        rhs = re.match(r"(?:assign|localparam|parameter)\b[^;]*?(?<![=!<>])=(?!=)", statement)
        if rhs and ";" not in statement and "head)" not in stack:
            start = source.starts[i]
            semicolon = code.find(";", start + len(line))
            if semicolon != -1:
                end_row = source.point(semicolon)["line"] - 1
                tail = code[start + len(line):semicolon]
                if not any(row in conditional for row in range(i + 1, end_row + 1)) and not re.search(
                    r"\b(?:assign|begin|end|endmodule|localparam|parameter)\b", tail
                ):
                    if key in {"parameter", "localparam"} and statement.endswith("=") and end_row == i + 1:
                        following = code_lines[end_row]
                        leading = len(following) - len(following.lstrip(" \t"))
                        if len(following[:leading].expandtabs(4)) != expected + 4:
                            yield source.line(end_row, f"折行参数的右值应从第 {expected + 5} 列开始。")
                    continuation_end = end_row
                    continue
        if key in {"module", "package", "interface", "function", "task", "generate", "property"}:
            stack.append(flat_blocks[key] if flat_block else key)
            # 同一个栈元组会被下一个同名块复用，进入新体时语句标记必须清零，
            # 否则第二个函数会被上一个函数的「已有语句」牵连（首条声明误判成 4 列）。
            if key in {"function", "task"}:
                scope = tuple(stack)
                body_statements[scope] = False
                body_statement_indent.pop(scope, None)
                sub_program_head[scope] = len(line[:len(line) - len(line.lstrip(" \t"))].expandtabs(4))
        if re.match(r"(?:(?:unique0?|priority)\s+)?case[xz]?\s*\(", s):
            stack.append("case")
        if stack and stack[-1] == "case" and re.match(r".+?:\s*begin\b", s):
            stack.append("item")
        if re.search(r"\bbegin(?:\s*:\s*\w+)?\s*$", s):
            stack.append("flat_begin" if flat_process else "begin")
        elif s.endswith("(") and (s.count("(") > s.count(")") or key == ")"):
            if flat_instance or flat_panel_close:
                stack.append("flat_panel)")
            elif (header_close or key in {"module", "interface", "function", "task"}
                  or (stack == ["module"] and re.fullmatch(r"(?:#\s*)?\(", s)
                      and is_module_header(source, source.starts[i]))):
                stack.append("head)")
            else:
                stack.append(")")
        elif s.endswith("{") and re.search(r"\b(?:enum|struct|union)\b", s):
            stack.append("module_type}" if module_type else "}")
        elif re.match(r"(?:assign|if|else\s+if|\w+\s*(?:=|<=))\b", s) and s.count("(") > s.count(")"):
            yield source.uncertain("存在跨行表达式，后续缩进需要语法解析。", source.starts[i])
            return
    if branches:
        yield source.uncertain("文件末尾还有未闭合的条件编译分支。", len(source.text))
    elif stack:
        yield source.uncertain("文件末尾还有未配对的语法块。", len(source.text))


def type_declaration_columns(source, kind):
    """检查 typedef 声明头各字段及闭合类型名的四空格对齐位。"""
    pattern = rf"^[ \t]*typedef[ \t]+{kind}\b"
    for i, raw in enumerate(source.code_lines):
        line = raw.rstrip("\r\n")
        head = re.match(pattern, line)
        if not head or not line.rstrip().endswith("{"):
            continue
        base = source.starts[i]
        opening = line.rfind("{")
        last = head.end()
        target = len(line[:last].expandtabs(4))
        while last <= opening:
            field = re.search(r"\S", line[last:opening+1])
            if field is None:
                break
            start = last + field.start()
            if line[start] == "[":
                end, _ = read_list(line, start)
                if end is None:
                    yield source.uncertain("类型位宽括号无法配对。", base + start)
                    break
                end += 1
            else:
                token = re.match(r"[\w:$]+|\{", line[start:])
                if not token:
                    yield source.uncertain("复杂类型字段的位置需要确认。", base + start)
                    break
                end = start + token.end()
            expected = (target // 4 + 1) * 4
            actual = len(line[:start].expandtabs(4))
            if actual != expected:
                yield Finding(base + start, base + end,
                              f"类型定义字段应从第 {expected+1} 列开始，实际为第 {actual+1} 列。")
            target = expected + len(line[start:end])
            last = end
        depth = 1
        for mark in re.finditer(r"[{}]", source.code[base+opening+1:]):
            depth += 1 if mark[0] == "{" else -1
            if depth:
                continue
            closing = base + opening + 1 + mark.start()
            name = re.match(r"}[ \t]*(\w+)[ \t]*;", source.code[closing:])
            if name:
                close_column = source.point(closing)["column"] - 1
                expected = ((close_column + 1) // 4 + 1) * 4
                start = closing + name.start(1)
                actual = source.point(start)["column"] - 1
                if actual != expected:
                    yield Finding(start, closing + name.end(1),
                                  f"闭合括号后的类型名应从第 {expected+1} 列开始，实际为第 {actual+1} 列。")
            break


def pending(source, pattern, reason, *, advisory=False):
    """定位候选，语法或业务依据不足时不判违规。"""
    status = "advisory" if advisory else "unresolved"
    if match := re.search(pattern, source.code, re.M):
        yield Finding(match.start(), match.start(), reason, status, None)
    elif re.search(r"\x60\w+", source.code):
        yield Finding(0, 0, "含未展开宏，本规则的目标可能不在原始文本中。", status, None)


def aliases(source, *ids):
    """单独运行兼容规则时保留原有入口。"""
    from . import load_rules

    rules = load_rules()
    for id in ids:
        yield from rules[id].check(source)


def group_check(source, pattern, label, *, module_only=False):
    direct = set()
    if module_only:
        for _ in indentation(source, direct):
            pass
    for i, row in enumerate(source.code_lines):
        if (not module_only or i in direct) and re.match(r"[ \t]*" + pattern, row):
            j = i
            while j and source.lines[j-1].strip() and not source.lines[j-1].lstrip().startswith("//===="):
                j -= 1
            if not any(j <= row < i and match.start() >= source.header_limit
                       and (SUBTITLE.fullmatch(value) or subtitle_shape(value))
                       for row, value, match in standalone_comments(source)):
                yield source.line(i, f"{label}附近没有明确副标题，需核对组边界。", "review", None)
            return


def wrong_section(source, pattern, allowed, reason):
    direct = set()
    for _ in indentation(source, direct):
        pass
    for _, stop, boxes in section_groups(source):
        for j, (start, name) in enumerate(boxes):
            if name in allowed:
                continue
            end = boxes[j+1][0]-1 if j+1 < len(boxes) else stop
            for i in range(start+2, end):
                if i in direct and re.match(r"[ \t]*" + pattern, source.code_lines[i]):
                    yield source.line(i, reason, "review", None)
                    break


def is_module_header(source, pos):
    for unit in source.units:
        if unit.end() > pos:
            break
        cursor = after_header_imports(source.code, unit.end())
        stop = source.code.find(";", cursor)
        if stop >= pos and re.search(r"\bmodule\s+" + re.escape(unit[1]) + r"\b", unit[0]):
            return True
    return False


def read_list(code, opening, *, allow_semicolon=False):
    """从已屏蔽的源码读取配对列表及顶层元素的半开区间。"""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = []
    start = opening + 1
    items = []
    for i in range(opening, len(code)):
        char = code[i]
        if char in pairs:
            stack.append(pairs[char])
        elif char in ")]}":
            if not stack or stack.pop() != char:
                break
            if not stack:
                return i, [*items, (start, i)]
        elif char == "," and len(stack) == 1:
            items.append((start, i))
            start = i + 1
        elif char == ";" and len(stack) == 1 and not allow_semicolon:
            break
    return None, []


def case_table_assignment(line):
    """定位拼接形式 case 项中的普通赋值号之后。"""
    label = re.match(r"[ \t]*\{", line)
    if label is None:
        return None
    closing, _ = read_list(line, label.end() - 1)
    if closing is None:
        return None
    assignment = re.match(r"[ \t]*:[ \t]*[A-Za-z_]\w*[ \t]*=(?!=)", line[closing + 1:])
    return closing + 1 + assignment.end() if assignment else None


def instances(source, *, code=None):
    """成组识别实例的参数覆盖和端口连接，保持所属实例的起点。"""
    if code is None:
        code = source.code
    excluded = {"module", "interface", "program", "function", "task", "property", "sequence",
                "return", "assert", "assume", "cover", "restrict", "else", "begin", "end",
                "if", "case", "casez", "casex", "for", "foreach", "while", "repeat", "with",
                "always", "always_ff", "always_comb", "always_latch", "assign", "initial",
                "and", "or", "not", "xor", "xnor", "nand", "nor", "buf", "tran", "cmos"}
    for match in re.finditer(r"^[ \t]*(\w+)[ \t]+(?:(#)[ \t]*|(\w+)[ \t]*)\(", code, re.M):
        if match[1] in excluded:
            continue
        opening = match.end() - 1
        closing, items = read_list(code, opening)
        if closing is None:
            continue
        panels = []
        if match[2]:
            instance = re.match(r"[ \t\r\n]*(\w+)[ \t]*\(", code[closing+1:])
            if not instance:
                continue
            panels.append((opening, closing, "parameter", items))
            opening = closing + instance.end()
            closing, items = read_list(code, opening)
            if closing is None:
                continue
        if re.match(r"[ \t\r\n]*;", code[closing+1:]):
            panels.append((opening, closing, "port", items))
            yield match.start(), panels


def instance_lists(source):
    """逐表返回已有检查器使用的布局视图。"""
    for _, panels in instances(source):
        yield from panels


def processes(source):
    """读取有明确 begin/end 且无条件编译交界的过程块。"""
    for opening in re.finditer(r"^[ \t]*(always(?:_ff|_comb|_latch)?)\b[^;\r\n]*?\bbegin\b", source.code, re.M):
        depth = 1
        boundary = None
        for token in re.finditer(r"\b(?:begin|end|endmodule|always(?:_ff|_comb|_latch)?)\b", source.code[opening.end():]):
            if token[0] not in {"begin", "end"}:
                break
            depth += 1 if token[0] == "begin" else -1
            if depth == 0:
                boundary = opening.end()+token.start()
                break
        if boundary is not None and any(opening.start()<m.start()<boundary for m in source.regions if m.lastgroup=="directive"):
            boundary = None
        yield opening, boundary


def writes(source, opening, boundary):
    """识别普通行首左值、运算符和简单的过程局部声明。"""
    body = source.code[opening.end():boundary]
    events = re.compile(
        r"^[ \t]*(?:(?:automatic|static)[ \t]+)?(?:logic|reg|bit|int|integer|byte|shortint|longint)\b"
        r"[ \t]+(?:(?:signed|unsigned)[ \t]+)?(?:\[[^\]\r\n]+\][ \t]*)*"
        r"(?P<local>[A-Za-z_]\w*)[ \t]*(?:=|;)"
        r"|^[ \t]*(?:(?:[A-Za-z_]\w*|\d+'[bBoOdDhH][\da-fA-F_xXzZ?]+)[ \t]*:[ \t]*)?"
        r"(?P<target>[A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*(?P<op><=|=(?!=))"
        r"|\b(?P<scope>begin|end)\b", re.M
    )
    scopes = [set()]
    for match in events.finditer(body):
        if match["scope"] == "begin":
            scopes.append(set())
        elif match["scope"] == "end":
            if len(scopes) > 1:
                scopes.pop()
        elif match["local"]:
            scopes[-1].add(match["local"])
        else:
            name = match["target"]
            yield (name, match["op"], opening.end() + match.start("target"),
                   opening.end() + match.end("op"), any(name in scope for scope in scopes))
