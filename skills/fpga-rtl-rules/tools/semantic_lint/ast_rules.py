"""AST-based semantic rules M07-M14 (run only after elaboration has no errors)."""

from __future__ import annotations

from pathlib import Path
import re


VERSAL_PART_PREFIXES = (
    "xcvc", "xcvm", "xcvp", "xcvh", "xcve", "xcvr", "xcvs",
    "xqvc", "xqvm", "xqvp", "xqvh", "xqve", "xqvr", "xqvs",
)

_RESET_WORD = (
    r"(?:rst|rst_n|rstn|reset|reset_n|resetn|arst|arst_n|"
    r"areset|areset_n|aresetn|srst|srst_n|nrst|nrst_n)"
)
_RESET_NAME_RE = re.compile(rf"^(?:[a-z0-9]+_)*{_RESET_WORD}$")
_RESET_ACTIVE_LOW_RE = re.compile(r"(?:_n|(?:^|_)(?:aresetn|resetn|rstn|nrst(?:_n)?))$")
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")


def _normalize_name(name: str) -> str:
    return _CAMEL_RE.sub(r"\1_\2", str(name)).lower()


def _is_reset_name(name: str | None) -> bool:
    if not name:
        return False
    spaced = _normalize_name(name)
    return bool(_RESET_NAME_RE.match(spaced))


def _is_reset_active_low(name: str | None) -> bool:
    if not name:
        return False
    return bool(_RESET_ACTIVE_LOW_RE.search(_normalize_name(name)))


def _const_to_int(value):
    if value is None:
        return None
    try:
        if hasattr(value, "value"):
            inner = value.value
            if hasattr(inner, "convertToInt"):
                inner = inner.convertToInt()
            return int(inner)
        if hasattr(value, "convertToInt"):
            converted = value.convertToInt()
            if hasattr(converted, "value"):
                converted = converted.value
            return int(converted)
        return int(value)
    except Exception:
        return None


class AstRuleRunner:
    def __init__(self, comp, sm, target_files, part, de, manifest=None, quick=False):
        import pyslang
        from pyslang.ast import (
            AssignmentExpression,
            BinaryExpression,
            BinaryOperator,
            BlockStatement,
            CaseStatement,
            CallExpression,
            ConcatenationExpression,
            ConditionalStatement,
            ContinuousAssignSymbol,
            ElementSelectExpression,
            EnumType,
            EnumValueSymbol,
            ExpressionStatement,
            FixedSizeUnpackedArrayType,
            ForLoopStatement,
            InstanceBodySymbol,
            InstanceSymbol,
            InstanceSymbolBase,
            NamedValueExpression,
            NetSymbol,
            PackedArrayType,
            ParameterSymbol,
            PortSymbol,
            ProceduralBlockKind,
            ProceduralBlockSymbol,
            RangeSelectExpression,
            SignalEventControl,
            EdgeKind,
            UnaryExpression,
            VariableSymbol,
        )
        from pyslang.analysis import AnalysisManager, DriverFlags, DriverSource

        self.pyslang = pyslang
        self.sm = sm
        self.target_files = {Path(p).resolve() for p in target_files}
        self.part = part or ""
        self.de = de
        self.AST = type("AST", (), {
            "AssignmentExpression": AssignmentExpression,
            "BinaryExpression": BinaryExpression,
            "BinaryOperator": BinaryOperator,
            "BlockStatement": BlockStatement,
            "CaseStatement": CaseStatement,
            "CallExpression": CallExpression,
            "ConcatenationExpression": ConcatenationExpression,
            "ConditionalStatement": ConditionalStatement,
            "ContinuousAssignSymbol": ContinuousAssignSymbol,
            "ElementSelectExpression": ElementSelectExpression,
            "EnumType": EnumType,
            "EnumValueSymbol": EnumValueSymbol,
            "ExpressionStatement": ExpressionStatement,
            "FixedSizeUnpackedArrayType": FixedSizeUnpackedArrayType,
            "ForLoopStatement": ForLoopStatement,
            "InstanceBodySymbol": InstanceBodySymbol,
            "InstanceSymbol": InstanceSymbol,
            "InstanceSymbolBase": InstanceSymbolBase,
            "NamedValueExpression": NamedValueExpression,
            "NetSymbol": NetSymbol,
            "PackedArrayType": PackedArrayType,
            "ParameterSymbol": ParameterSymbol,
            "PortSymbol": PortSymbol,
            "ProceduralBlockKind": ProceduralBlockKind,
            "ProceduralBlockSymbol": ProceduralBlockSymbol,
            "RangeSelectExpression": RangeSelectExpression,
            "SignalEventControl": SignalEventControl,
            "EdgeKind": EdgeKind,
            "UnaryExpression": UnaryExpression,
            "VariableSymbol": VariableSymbol,
            "AnalysisManager": AnalysisManager,
        })
        self.DriverFlags = DriverFlags
        self.DriverSource = DriverSource
        self.comp = comp
        self.manifest = manifest or {}
        self.quick = bool(quick)
        self.findings = []
        self._finding_keys = set()
        self.bodies = []
        self.body_nodes = {}

    # ---- location & findings -------------------------------------------------
    def _location(self, loc):
        if loc is None:
            return None
        try:
            orig = self.sm.getFullyOriginalLoc(loc)
            path = Path(self.sm.getFullPath(orig.buffer)).resolve()
            line = int(self.sm.getLineNumber(orig))
            col = int(self.sm.getColumnNumber(orig))
        except Exception:
            return None
        if line <= 0:
            return None
        return path, line, col

    def _node_location(self, node):
        if node is None:
            return None
        sr = getattr(node, "sourceRange", None)
        if sr is not None:
            loc = self._location(getattr(sr, "start", None))
            if loc:
                return loc
        loc = getattr(node, "location", None)
        if loc is not None:
            return self._location(loc)
        return None

    def _loc_of_symbol(self, sym):
        return self._location(getattr(sym, "location", None))

    def _add(self, rule_id, loc, reason, warning_level="serious", status="warning"):
        if loc is None:
            return
        path, line, col = loc
        if path not in self.target_files:
            return
        key = (rule_id, path, line, col, reason)
        if key in self._finding_keys:
            return
        self._finding_keys.add(key)
        self.findings.append({
            "rule_id": rule_id,
            "path": path,
            "line": line,
            "col": col,
            "reason": reason,
            "warning_level": warning_level,
            "status": status,
        })

    # ---- generic traversal helpers ------------------------------------------
    def _block_nodes(self, node):
        nodes = []
        try:
            node.visit(lambda n: nodes.append(n))
        except Exception:
            pass
        return nodes

    def _collect_body_nodes(self, body):
        nodes = []
        A = self.AST

        def add_subtree(sym):
            try:
                sym.visit(lambda n: nodes.append(n))
            except Exception:
                nodes.append(sym)

        def walk_scope(scope):
            try:
                members = list(scope)
            except Exception:
                return
            for member in members:
                if isinstance(member, (A.InstanceSymbol, A.InstanceSymbolBase, A.InstanceBodySymbol)):
                    continue
                if isinstance(member, (A.ProceduralBlockSymbol, A.ContinuousAssignSymbol)):
                    add_subtree(member)
                elif getattr(member, "isScope", False):
                    walk_scope(member)
                else:
                    nodes.append(member)

        walk_scope(body)
        return nodes

    def _symbol_key(self, sym):
        hp = getattr(sym, "hierarchicalPath", None)
        if hp is not None:
            return str(hp)
        return f"{getattr(sym, 'name', '')}@{id(sym)}"

    def _is_value_symbol(self, sym):
        A = self.AST
        return isinstance(sym, (A.VariableSymbol, A.NetSymbol))

    def _all_named_symbols(self, expr):
        if expr is None:
            return []
        A = self.AST
        nodes = self._block_nodes(expr)
        reads = []
        for node in nodes:
            if isinstance(node, A.NamedValueExpression):
                sym = getattr(node, "symbol", None)
                if sym is not None and self._is_value_symbol(sym):
                    reads.append((sym, node))
        return reads

    def _reads_with_slice(self, expr):
        if expr is None:
            return []
        A = self.AST
        nodes = self._block_nodes(expr)
        sliced_starts = set()
        for node in nodes:
            if isinstance(node, A.ElementSelectExpression):
                base = getattr(node, "value", None)
                if base is None:
                    continue
                for sub in self._block_nodes(base):
                    if isinstance(sub, A.NamedValueExpression):
                        sr = getattr(sub, "sourceRange", None)
                        if sr is not None:
                            st = sr.start
                            sliced_starts.add((getattr(st, "buffer", None), getattr(st, "offset", None)))
        reads = []
        for node in nodes:
            if isinstance(node, A.NamedValueExpression):
                sym = getattr(node, "symbol", None)
                if sym is None or not self._is_value_symbol(sym):
                    continue
                sr = getattr(node, "sourceRange", None)
                sliced = False
                if sr is not None:
                    st = sr.start
                    sliced = (getattr(st, "buffer", None), getattr(st, "offset", None)) in sliced_starts
                reads.append((sym, node, sliced))
        return reads

    def _lhs_symbols(self, expr):
        """Extract lvalue base symbols without treating bit-select indices as driven."""
        if expr is None:
            return []
        A = self.AST
        MemberAccess = getattr(self.pyslang.ast, "MemberAccessExpression", None)
        result = []
        seen = set()

        def add_symbol(sym):
            if sym is None or not self._is_value_symbol(sym):
                return
            key = self._symbol_key(sym)
            if key in seen:
                return
            seen.add(key)
            result.append(sym)

        def walk(node):
            if node is None:
                return
            if isinstance(node, A.NamedValueExpression):
                add_symbol(getattr(node, "symbol", None))
            elif isinstance(node, A.ElementSelectExpression):
                walk(getattr(node, "value", None))
            elif isinstance(node, A.ConcatenationExpression):
                for operand in getattr(node, "operands", []) or []:
                    walk(operand)
            elif MemberAccess is not None and isinstance(node, MemberAccess):
                walk(getattr(node, "value", None))

        walk(expr)
        return result

    def _lhs_index_reads(self, expr):
        """Collect reads from index expressions on an assignment LHS (e.g. a[sel])."""
        if expr is None:
            return []
        A = self.AST
        MemberAccess = getattr(self.pyslang.ast, "MemberAccessExpression", None)
        reads = []

        def walk(node):
            if node is None:
                return
            if isinstance(node, A.ElementSelectExpression):
                reads.extend(self._all_named_symbols(getattr(node, "selector", None)))
                walk(getattr(node, "value", None))
            elif isinstance(node, A.RangeSelectExpression):
                reads.extend(self._all_named_symbols(getattr(node, "left", None)))
                reads.extend(self._all_named_symbols(getattr(node, "right", None)))
                walk(getattr(node, "value", None))
            elif isinstance(node, A.ConcatenationExpression):
                for operand in getattr(node, "operands", []) or []:
                    walk(operand)
            elif MemberAccess is not None and isinstance(node, MemberAccess):
                walk(getattr(node, "value", None))

        walk(expr)
        return reads

    def _canonical_type(self, sym):
        t = getattr(sym, "type", None)
        if t is None:
            return None
        try:
            ct = t.canonicalType
            if ct is not None:
                return ct
        except Exception:
            pass
        return t

    def _references_reset(self, expr):
        if expr is None:
            return False
        return any(_is_reset_name(getattr(sym, "name", "")) for sym, _ in self._all_named_symbols(expr))

    def _conditional_refs_reset(self, cond):
        A = self.AST
        for item in getattr(cond, "conditions", []) or []:
            expr = getattr(item, "expr", None)
            if expr is not None and self._references_reset(expr):
                return True
        return False

    def _expr_is_negated(self, expr):
        A = self.AST
        node = expr
        negated = False
        not_ops = (getattr(self.pyslang.ast.UnaryOperator, "LogicalNot", None),
                   getattr(self.pyslang.ast.UnaryOperator, "BitwiseNot", None))
        while isinstance(node, A.UnaryExpression) and node.op in not_ops:
            negated = not negated
            node = getattr(node, "operand", None)
        return negated

    def _reset_expr_polarity(self, expr):
        """True if expr True maps to reset asserted; False if expr False does."""
        A = self.AST
        if expr is None or not self._references_reset(expr):
            return None
        if isinstance(expr, A.NamedValueExpression):
            sym = getattr(expr, "symbol", None)
            if sym is not None and _is_reset_name(getattr(sym, "name", "")):
                return not _is_reset_active_low(getattr(sym, "name", ""))
            return None
        UnaryOp = self.pyslang.ast.UnaryOperator
        not_ops = (
            getattr(UnaryOp, "LogicalNot", None),
            getattr(UnaryOp, "BitwiseNot", None),
        )
        if isinstance(expr, A.UnaryExpression) and getattr(expr, "op", None) in not_ops:
            operand = getattr(expr, "operand", None)
            if isinstance(operand, A.NamedValueExpression):
                sym = getattr(operand, "symbol", None)
                sym_name = getattr(sym, "name", "")
                if (
                    sym is not None
                    and _is_reset_name(sym_name)
                    and not _is_reset_active_low(sym_name)
                ):
                    # `if (!rst)` for a non-`_n` reset name is treated as reset-asserted.
                    return True
            inner = self._reset_expr_polarity(operand)
            return None if inner is None else not inner
        if isinstance(expr, A.BinaryExpression):
            op = getattr(expr, "op", None)
            left = getattr(expr, "left", None)
            right = getattr(expr, "right", None)
            BinOp = self.pyslang.ast.BinaryOperator
            or_ops = tuple(x for x in (
                getattr(BinOp, "LogicalOr", None), getattr(BinOp, "BinaryOr", None),
            ) if x is not None)
            and_ops = tuple(x for x in (
                getattr(BinOp, "LogicalAnd", None), getattr(BinOp, "BinaryAnd", None),
            ) if x is not None)
            if op in or_ops or op in and_ops:
                lp = self._reset_expr_polarity(left)
                rp = self._reset_expr_polarity(right)
                if lp is None and rp is None:
                    return None
                if lp is None:
                    return rp
                if rp is None:
                    return lp
                if lp == rp:
                    return lp
                return True if op in or_ops else False
            eq_ops = tuple(x for x in (
                getattr(BinOp, "Equality", None),
                getattr(BinOp, "CaseEquality", None),
                getattr(BinOp, "WildcardEquality", None),
            ) if x is not None)
            neq_ops = tuple(x for x in (
                getattr(BinOp, "Inequality", None),
                getattr(BinOp, "CaseInequality", None),
                getattr(BinOp, "WildcardInequality", None),
            ) if x is not None)
            if op in eq_ops or op in neq_ops:
                reset_side = left if self._references_reset(left) else right
                const_side = right if reset_side is left else left
                const_val = self._constant_int_of(const_side)
                if const_val not in (0, 1):
                    return None
                names = [
                    getattr(sym, "name", "")
                    for sym, _ in self._all_named_symbols(reset_side)
                    if _is_reset_name(getattr(sym, "name", ""))
                ]
                if not names:
                    return None
                active_low = any(_is_reset_active_low(name) for name in names)
                asserted_value = 0 if active_low else 1
                matches_asserted = const_val == asserted_value
                return matches_asserted if op in eq_ops else (not matches_asserted)
            lp = self._reset_expr_polarity(left)
            rp = self._reset_expr_polarity(right)
            if lp is not None and rp is None:
                return lp
            if rp is not None and lp is None:
                return rp
            if lp is not None and rp is not None and lp == rp:
                return lp
            return None
        names = [
            getattr(sym, "name", "")
            for sym, _ in self._all_named_symbols(expr)
            if _is_reset_name(getattr(sym, "name", ""))
        ]
        if not names:
            return None
        active_low = any(_is_reset_active_low(name) for name in names)
        negated = self._expr_is_negated(expr)
        return negated or (not active_low)

    def _reset_branch(self, cond):
        """Return the reset-asserted branch statement (ifTrue/ifFalse) by polarity."""
        for item in getattr(cond, "conditions", []) or []:
            expr = getattr(item, "expr", None)
            if expr is None or not self._references_reset(expr):
                continue
            asserted_when_true = self._reset_expr_polarity(expr)
            if asserted_when_true is None:
                names = [
                    getattr(sym, "name", "")
                    for sym, _ in self._all_named_symbols(expr)
                    if _is_reset_name(getattr(sym, "name", ""))
                ]
                active_low = any(_is_reset_active_low(name) for name in names)
                asserted_when_true = self._expr_is_negated(expr) or (not active_low)
            return getattr(cond, "ifTrue" if asserted_when_true else "ifFalse", None)
        return None

    def _branch_refs_reset(self, cond):
        return self._reset_branch(cond) is not None

    def _is_procedural_local(self, sym):
        ps = getattr(sym, "parentScope", None)
        return bool(getattr(ps, "isProceduralContext", False))

    @staticmethod
    def _block_children(stmt):
        """Return the child statements of a BlockStatement/StatementList body."""
        body = getattr(stmt, "body", None)
        if body is None:
            return []
        items = getattr(body, "list", None)
        if items is not None:
            return list(items)
        return [body]

    def _is_local_symbol(self, sym, local_keys):
        if sym is None:
            return True
        if local_keys and self._symbol_key(sym) in local_keys:
            return True
        return self._is_procedural_local(sym)

    def _unbased_unsized_int(self, expr):
        """Map SystemVerilog unbased unsized literals ('0 / '1) to 0 / 1."""
        ast_mod = self.pyslang.ast
        unbased_kind = getattr(
            getattr(ast_mod, "ExpressionKind", None),
            "UnbasedUnsizedIntegerLiteral",
            None,
        )
        is_unbased = (
            type(expr).__name__ == "UnbasedUnsizedIntegerLiteral"
            or (unbased_kind is not None and getattr(expr, "kind", None) == unbased_kind)
        )
        if not is_unbased:
            return None
        literal = getattr(expr, "literalValue", None)
        if literal is not None:
            try:
                value = int(literal)
            except Exception:
                value = None
            if value in (0, 1):
                return value
        raw = getattr(expr, "value", None)
        if raw is not None:
            text = str(raw).strip().lower()
            match = re.search(r"'([01])$", text)
            if match:
                return int(match.group(1))
            if text in ("0", "1"):
                return int(text)
        return None

    def _constant_int_of(self, expr):
        if expr is None:
            return None
        value = _const_to_int(getattr(expr, "constant", None))
        if value is not None:
            return value
        conversion_cls = getattr(self.pyslang.ast, "ConversionExpression", None)
        if conversion_cls is not None and isinstance(expr, conversion_cls):
            return self._constant_int_of(getattr(expr, "operand", None))
        unbased = self._unbased_unsized_int(expr)
        if unbased is not None:
            return unbased
        A = self.AST
        if isinstance(expr, A.UnaryExpression):
            operand_val = self._constant_int_of(getattr(expr, "operand", None))
            if operand_val is None:
                return None
            UnaryOp = self.pyslang.ast.UnaryOperator
            if getattr(expr, "op", None) == getattr(UnaryOp, "Minus", None):
                return -operand_val
            if getattr(expr, "op", None) == getattr(UnaryOp, "Plus", None):
                return operand_val
        return None

    def _is_shift_like_mul(self, expr):
        """True for constant-only or power-of-two constant multiplications."""
        left = getattr(expr, "left", None)
        right = getattr(expr, "right", None)
        left_value = self._constant_int_of(left)
        right_value = self._constant_int_of(right)
        if left_value is not None and right_value is not None:
            return True
        value = left_value if left_value is not None else right_value
        if value is None:
            return False
        magnitude = abs(value)
        return magnitude == 0 or (magnitude & (magnitude - 1)) == 0

    _MEM_ARRAY_NAME_RE = re.compile(
        r"(?:^|_)(?:mem|ram|rom|buf|fifo|bram|uram|sram|cache|data|payload)(?:$|_|\d)",
        re.IGNORECASE,
    )

    def _is_small_control_array(self, array_type, sym_name=""):
        """True for tiny control/status/counter tables that are never inferred as RAM."""
        A = self.AST
        try:
            element = getattr(array_type, "elementType", None)
            if element is None:
                return False
            elem_ct = getattr(element, "canonicalType", None) or element
            elem_bits = int(getattr(elem_ct, "bitWidth", 0) or 0)
            rng = getattr(array_type, "range", None) or getattr(array_type, "fixedRange", None)
            depth = int(getattr(rng, "width", 0) or 0)
        except Exception:
            return False
        total_bits = depth * elem_bits
        if depth <= 0 or elem_bits <= 0:
            return False
        if total_bits < 64 and (isinstance(elem_ct, A.EnumType) or elem_bits == 1):
            return True
        if depth <= 8 and total_bits <= 128 and sym_name and not self._MEM_ARRAY_NAME_RE.search(sym_name):
            return True
        return False

    # ---- rule implementations ------------------------------------------------
    def rule_m07(self):
        A = self.AST
        kind = A.ProceduralBlockKind
        for body_nodes in self.body_nodes.values():
            procs = [n for n in body_nodes if isinstance(n, A.ProceduralBlockSymbol)]
            for pb in procs:
                if pb.procedureKind != kind.AlwaysFF:
                    continue
                pnodes = self._block_nodes(pb)
                for cond in [n for n in pnodes if isinstance(n, A.ConditionalStatement)]:
                    if not self._conditional_refs_reset(cond):
                        continue
                    branch = self._reset_branch(cond)
                    if branch is None:
                        continue
                    bnodes = self._block_nodes(branch)
                    for assign in [n for n in bnodes if isinstance(n, A.AssignmentExpression)]:
                        for sym in self._lhs_symbols(getattr(assign, "left", None)):
                            ct = self._canonical_type(sym)
                            if isinstance(ct, A.FixedSizeUnpackedArrayType):
                                if self._is_small_control_array(ct, getattr(sym, "name", "")):
                                    continue
                                loc = self._node_location(assign) or self._loc_of_symbol(sym)
                                self._add(
                                    "M07",
                                    loc,
                                    f"always_ff 复位分支直接复位未打包存储阵列 '{getattr(sym, 'name', '')}'；"
                                    "应仅复位指针/控制与有效位，禁止全局清零存储阵列。",
                                )

    def rule_m08(self):
        if self.part.lower().startswith(VERSAL_PART_PREFIXES):
            return
        A = self.AST
        kind = A.ProceduralBlockKind
        edge_kind = A.EdgeKind
        for body_nodes in self.body_nodes.values():
            procs = [n for n in body_nodes if isinstance(n, A.ProceduralBlockSymbol)]
            for pb in procs:
                if pb.procedureKind != kind.AlwaysFF:
                    continue
                pnodes = self._block_nodes(pb)
                has_negedge_reset = False
                for node in pnodes:
                    if isinstance(node, A.SignalEventControl) and node.edge == edge_kind.NegEdge:
                        if self._references_reset(node.expr):
                            has_negedge_reset = True
                            break
                if not has_negedge_reset:
                    continue
                reset_lhs_keys = set()
                for cond in [n for n in pnodes if isinstance(n, A.ConditionalStatement)]:
                    if not self._conditional_refs_reset(cond):
                        continue
                    reset_branch = self._reset_branch(cond)
                    if reset_branch is None:
                        continue
                    for sub in self._block_nodes(reset_branch):
                        if isinstance(sub, A.AssignmentExpression):
                            for sym in self._lhs_symbols(getattr(sub, "left", None)):
                                reset_lhs_keys.add(self._symbol_key(sym))
                if not reset_lhs_keys:
                    continue
                for assign in [n for n in pnodes if isinstance(n, A.AssignmentExpression)]:
                    if not getattr(assign, "isNonBlocking", False):
                        continue
                    rhs_nodes = self._block_nodes(getattr(assign, "right", None))
                    mults = [
                        n for n in rhs_nodes
                        if isinstance(n, A.BinaryExpression) and n.op == A.BinaryOperator.Multiply
                    ]
                    if not mults:
                        continue
                    if all(self._is_shift_like_mul(m) for m in mults):
                        continue
                    lhs_syms = self._lhs_symbols(getattr(assign, "left", None))
                    if not any(isinstance(s, A.VariableSymbol) for s in lhs_syms):
                        continue
                    if not any(self._symbol_key(s) in reset_lhs_keys for s in lhs_syms):
                        continue
                    name = getattr(lhs_syms[0], "name", "")
                    loc = self._node_location(assign) or self._loc_of_symbol(lhs_syms[0])
                    self._add(
                        "M08",
                        loc,
                        f"always_ff 带 negedge 异步复位，且乘法结果直接驱动寄存器 '{name}'；"
                        "7-Series/UltraScale+ 的 DSP48 MREG/PREG 无法吸收非均匀异步复位，请改用同步复位或插入流水寄存器。",
                    )

    def _is_combinational_proc(self, pb):
        A = self.AST
        kind = A.ProceduralBlockKind
        if pb.procedureKind in (kind.AlwaysComb, kind.AlwaysLatch):
            return True
        if pb.procedureKind == kind.Always:
            for node in self._block_nodes(pb):
                if isinstance(node, A.SignalEventControl) and node.edge in (A.EdgeKind.PosEdge, A.EdgeKind.NegEdge):
                    return False
            return True
        return False

    def _build_graphs(self):
        A = self.AST
        graphs = []
        for body_key, body_nodes in self.body_nodes.items():
            adj = {}
            names = {}
            edge_loc = {}

            def record_symbol(sym):
                key = self._symbol_key(sym)
                names.setdefault(key, getattr(sym, "name", "") or key)
                return key

            def add_assignment(assign, extra_reads=(), written_in_block=None,
                               local_keys=frozenset(), procedural=False):
                lhs_syms = [
                    s for s in self._lhs_symbols(getattr(assign, "left", None))
                    if not self._is_local_symbol(s, local_keys)
                ]
                if not lhs_syms:
                    return
                loc = self._node_location(assign)
                # group RHS reads by symbol key, record whether all occurrences are bit/range sliced
                read_info = {}
                for rsym, _node, sliced in self._reads_with_slice(getattr(assign, "right", None)):
                    if self._is_local_symbol(rsym, local_keys):
                        continue
                    rkey = record_symbol(rsym)
                    if rkey not in read_info:
                        read_info[rkey] = [rsym, True]
                    if not sliced:
                        read_info[rkey][1] = False
                for rsym, sliced in extra_reads:
                    if self._is_local_symbol(rsym, local_keys):
                        continue
                    rkey = record_symbol(rsym)
                    if rkey not in read_info:
                        read_info[rkey] = [rsym, True]
                    if not sliced:
                        read_info[rkey][1] = False
                for rsym, _node in self._lhs_index_reads(getattr(assign, "left", None)):
                    if self._is_local_symbol(rsym, local_keys):
                        continue
                    rkey = record_symbol(rsym)
                    if rkey not in read_info:
                        read_info[rkey] = [rsym, False]
                    else:
                        read_info[rkey][1] = False
                for lsym in lhs_syms:
                    lkey = record_symbol(lsym)
                    adj.setdefault(lkey, set())
                    for rkey, (rsym, all_sliced) in read_info.items():
                        if lkey == rkey:
                            if all_sliced:
                                # valid prefix/shift-chain style slice self reference
                                continue
                            if procedural and written_in_block is not None and lkey in written_in_block:
                                # later sequential read of a signal already written in this block
                                continue
                        adj.setdefault(rkey, set())
                        adj[lkey].add(rkey)
                        if (lkey, rkey) not in edge_loc:
                            edge_loc[(lkey, rkey)] = loc
                if procedural and written_in_block is not None:
                    for lsym in lhs_syms:
                        written_in_block.add(record_symbol(lsym))

            def control_reads(expr, base_reads, local_keys):
                reads = list(base_reads)
                for sym, _node in self._all_named_symbols(expr):
                    if self._is_local_symbol(sym, local_keys):
                        continue
                    reads.append((sym, False))
                return reads

            def walk_statement(stmt, ctx_reads, written_in_block, local_keys):
                if stmt is None:
                    return
                if isinstance(stmt, A.AssignmentExpression):
                    add_assignment(stmt, ctx_reads, written_in_block, local_keys, procedural=True)
                    return
                if isinstance(stmt, A.ExpressionStatement):
                    expr = getattr(stmt, "expr", None)
                    if isinstance(expr, A.AssignmentExpression):
                        add_assignment(expr, ctx_reads, written_in_block, local_keys, procedural=True)
                    return
                if isinstance(stmt, A.BlockStatement):
                    for child in self._block_children(stmt):
                        walk_statement(child, ctx_reads, written_in_block, local_keys)
                    return
                if isinstance(stmt, A.ConditionalStatement):
                    cond_reads = list(ctx_reads)
                    for item in getattr(stmt, "conditions", []) or []:
                        cond_reads = control_reads(
                            getattr(item, "expr", None), cond_reads, local_keys
                        )
                    true_written = set(written_in_block)
                    walk_statement(getattr(stmt, "ifTrue", None), cond_reads, true_written, local_keys)
                    false_written = set(written_in_block)
                    walk_statement(getattr(stmt, "ifFalse", None), cond_reads, false_written, local_keys)
                    written_in_block.update(true_written)
                    written_in_block.update(false_written)
                    return
                if isinstance(stmt, A.CaseStatement):
                    case_reads = control_reads(
                        getattr(stmt, "expr", None), ctx_reads, local_keys
                    )
                    case_written = set(written_in_block)
                    for item in getattr(stmt, "items", []) or []:
                        item_written = set(written_in_block)
                        walk_statement(getattr(item, "stmt", None), case_reads, item_written, local_keys)
                        case_written.update(item_written)
                    default_written = set(written_in_block)
                    walk_statement(
                        getattr(stmt, "defaultCase", None), case_reads, default_written, local_keys
                    )
                    case_written.update(default_written)
                    written_in_block.update(case_written)
                    return
                if isinstance(stmt, A.ForLoopStatement):
                    loop_locals = set(local_keys)
                    for loop_var in getattr(stmt, "loopVars", []) or []:
                        loop_locals.add(self._symbol_key(loop_var))
                    # initialization and step assignments are deliberately excluded
                    walk_statement(
                        getattr(stmt, "body", None), ctx_reads, written_in_block, loop_locals
                    )
                    return

            for node in body_nodes:
                if isinstance(node, A.ContinuousAssignSymbol):
                    add_assignment(getattr(node, "assignment", None))
                elif isinstance(node, A.ProceduralBlockSymbol):
                    if not self._is_combinational_proc(node):
                        continue
                    written = set()
                    body = getattr(node, "body", None)
                    if body is not None:
                        walk_statement(body, [], written, frozenset())
            graphs.append((body_key, body_nodes, adj, names, edge_loc))
        return graphs

    def _collect_statement_symbols(self, stmt, reads, writes, local_keys=frozenset()):
        """Collect LHS writes and RHS/control-flow reads in a statement subtree."""
        A = self.AST
        if stmt is None:
            return

        def add_read(expr):
            for sym, _node in self._all_named_symbols(expr):
                if self._is_local_symbol(sym, local_keys):
                    continue
                reads.setdefault(self._symbol_key(sym), sym)

        if isinstance(stmt, A.AssignmentExpression):
            for sym in self._lhs_symbols(getattr(stmt, "left", None)):
                if self._is_local_symbol(sym, local_keys):
                    continue
                writes.setdefault(self._symbol_key(sym), sym)
            add_read(getattr(stmt, "right", None))
            return
        if isinstance(stmt, A.ExpressionStatement):
            expr = getattr(stmt, "expr", None)
            if isinstance(expr, A.AssignmentExpression):
                self._collect_statement_symbols(expr, reads, writes, local_keys)
            return
        if isinstance(stmt, A.BlockStatement):
            for child in self._block_children(stmt):
                self._collect_statement_symbols(child, reads, writes, local_keys)
            return
        if isinstance(stmt, A.ConditionalStatement):
            for item in getattr(stmt, "conditions", []) or []:
                add_read(getattr(item, "expr", None))
            self._collect_statement_symbols(getattr(stmt, "ifTrue", None), reads, writes, local_keys)
            self._collect_statement_symbols(getattr(stmt, "ifFalse", None), reads, writes, local_keys)
            return
        if isinstance(stmt, A.CaseStatement):
            add_read(getattr(stmt, "expr", None))
            for item in getattr(stmt, "items", []) or []:
                self._collect_statement_symbols(getattr(item, "stmt", None), reads, writes, local_keys)
            self._collect_statement_symbols(getattr(stmt, "defaultCase", None), reads, writes, local_keys)
            return
        if isinstance(stmt, A.ForLoopStatement):
            loop_locals = set(local_keys)
            for loop_var in getattr(stmt, "loopVars", []) or []:
                loop_locals.add(self._symbol_key(loop_var))
            self._collect_statement_symbols(
                getattr(stmt, "body", None), reads, writes, loop_locals
            )
            return

    def _pick_edge_location(self, edge_loc, path_keys):
        for i in range(len(path_keys) - 1):
            loc = edge_loc.get((path_keys[i], path_keys[i + 1]))
            if loc and loc[0] in self.target_files:
                return loc
        for i in range(len(path_keys) - 1):
            loc = edge_loc.get((path_keys[i], path_keys[i + 1]))
            if loc:
                return loc
        return None

    def rules_m10_m11(self, graphs):
        for _body_key, _body_nodes, adj, names, edge_loc in graphs:
            # M10: directed cycle detection using 3-color DFS.
            color = {}
            stack = []
            cycles = set()

            def dfs(node):
                color[node] = 1
                stack.append(node)
                for nxt in sorted(adj.get(node, ())):
                    state = color.get(nxt, 0)
                    if state == 0:
                        dfs(nxt)
                    elif state == 1:
                        try:
                            idx = stack.index(nxt)
                        except ValueError:
                            idx = 0
                        cycle = stack[idx:]
                        # canonical rotation
                        if cycle:
                            rotations = [tuple(cycle[i:] + cycle[:i]) for i in range(len(cycle))]
                            canonical = min(rotations)
                            cycles.add(canonical)
                stack.pop()
                color[node] = 2

            for node in sorted(adj):
                if color.get(node, 0) == 0:
                    dfs(node)

            for cycle in sorted(cycles):
                cycle_path = list(cycle) + [cycle[0]]
                loc = self._pick_edge_location(edge_loc, cycle_path)
                if not loc:
                    continue
                display = " -> ".join(names.get(k, k) for k in cycle_path)
                self._add("M10", loc, f"组合逻辑环路：{display}；请打断组合反馈路径。")

            # M11: valid must not depend combinationally on ready.
            valid_re = re.compile(r"(?:^|_)(?:t)?valid$", re.I)
            ready_re = re.compile(r"(?:^|_)(?:t)?ready$", re.I)
            valids = [k for k, name in names.items() if valid_re.search(name)]
            readys = [k for k, name in names.items() if ready_re.search(name)]
            if not valids or not readys:
                continue
            single_channel = len(valids) == 1 and len(readys) == 1

            def channel_match(vname, rname):
                vpre = vname[:-5].lower() if len(vname) >= 5 else ""
                rpre = rname[:-5].lower() if len(rname) >= 5 else ""
                return vpre == rpre

            for vkey in valids:
                vname = names.get(vkey, vkey)
                targets = set()
                for rkey in readys:
                    rname = names.get(rkey, rkey)
                    if rkey != vkey and (single_channel or channel_match(vname, rname)):
                        targets.add(rkey)
                if not targets:
                    continue
                parent = {vkey: None}
                queue = [vkey]
                found = None
                while queue and found is None:
                    cur = queue.pop(0)
                    for nxt in sorted(adj.get(cur, ())):
                        if nxt in parent:
                            continue
                        parent[nxt] = cur
                        if nxt in targets:
                            found = nxt
                            break
                        queue.append(nxt)
                if found is None:
                    continue
                path = []
                cur = found
                while cur is not None:
                    path.append(cur)
                    cur = parent[cur]
                path.reverse()
                loc = self._pick_edge_location(edge_loc, path)
                if not loc:
                    continue
                display = " -> ".join(names.get(k, k) for k in path)
                self._add(
                    "M11",
                    loc,
                    f"AXI/AXIS 握手违规：valid 信号 '{vname}' 组合依赖 ready 信号 '{names.get(found, found)}'（路径：{display}）；"
                    "VALID 不得组合依赖 READY。",
                )

    def _enum_members(self, enum_type):
        members = []
        syntax = getattr(enum_type, "syntax", None)
        raw_members = getattr(syntax, "members", None) if syntax is not None else None
        for item in raw_members or []:
            token = getattr(item, "name", None)
            if token is None:
                continue
            text = getattr(token, "valueText", None) or getattr(token, "rawText", None)
            if not text:
                continue
            loc = getattr(token, "location", None)
            members.append((str(text).strip(), loc))
        # de-duplicate preserving order
        seen = set()
        result = []
        for name, loc in members:
            if name in seen:
                continue
            seen.add(name)
            result.append((name, loc))
        return result

    def _enum_type_names(self, enum_type):
        return [name for name, _ in self._enum_members(enum_type)]

    def _enum_rhs_names(self, expr, enum_names):
        A = self.AST
        if expr is None:
            return set()
        result = set()
        for node in self._block_nodes(expr):
            if isinstance(node, A.NamedValueExpression):
                sym = getattr(node, "symbol", None)
                if sym is None:
                    continue
                if isinstance(sym, A.EnumValueSymbol) or getattr(sym, "kind", None) == self.pyslang.ast.SymbolKind.EnumValue:
                    name = getattr(sym, "name", "")
                    if name in enum_names:
                        result.add(name)
        return result

    def _same_enum_type(self, sym, enum_type, enum_names):
        ct = self._canonical_type(sym)
        A = self.AST
        if not isinstance(ct, A.EnumType):
            return False
        return self._enum_type_names(ct) == enum_names

    def _enum_member_loc(self, members, name):
        for member_name, loc in members:
            if member_name == name:
                return self._location(loc) if loc is not None else None
        return None

    def _enum_finding_loc(self, members, name, var_loc):
        """Prefer the enum member location, falling back to the FSM variable location."""
        loc = self._enum_member_loc(members, name)
        if loc is not None and loc[0] in self.target_files:
            return loc
        return var_loc

    def _stmt_enum_self_hold(self, stmt, var_key, next_keys):
        """True if stmt contains `next_state = state;` targeting an actual FSM state/next var."""
        A = self.AST
        if stmt is None:
            return False
        for sub in self._block_nodes(stmt):
            if not isinstance(sub, A.AssignmentExpression):
                continue
            lhs_syms = self._lhs_symbols(getattr(sub, "left", None))
            if not any(self._symbol_key(s) in next_keys for s in lhs_syms):
                continue
            rhs = getattr(sub, "right", None)
            if isinstance(rhs, A.NamedValueExpression):
                sym = getattr(rhs, "symbol", None)
                if sym is not None and self._symbol_key(sym) == var_key:
                    return True
        return False

    def _node_span_key(self, node):
        sr = getattr(node, "sourceRange", None)
        if sr is not None:
            start = getattr(sr, "start", None)
            if start is not None:
                try:
                    return (getattr(start, "buffer", None), getattr(start, "offset", None))
                except Exception:
                    pass
        return None

    def _block_pre_case_self_hold(self, case, var_key, next_keys):
        """True when the same combinational block assigns `next_state = state;` before case."""
        A = self.AST
        case_span = self._node_span_key(case)
        if case_span is None or case_span[1] is None:
            return False
        for body_nodes in self.body_nodes.values():
            procs = [n for n in body_nodes if isinstance(n, A.ProceduralBlockSymbol)]
            for pb in procs:
                if not self._is_combinational_proc(pb):
                    continue
                pnodes = self._block_nodes(pb)
                if not any(self._node_span_key(n) == case_span for n in pnodes):
                    continue
                for node in pnodes:
                    if not isinstance(node, A.AssignmentExpression):
                        continue
                    span = self._node_span_key(node)
                    if span is None or span[1] is None:
                        continue
                    if span[0] != case_span[0] or span[1] >= case_span[1]:
                        continue
                    lhs_syms = self._lhs_symbols(getattr(node, "left", None))
                    if not any(self._symbol_key(s) in next_keys for s in lhs_syms):
                        continue
                    rhs = getattr(node, "right", None)
                    if isinstance(rhs, A.NamedValueExpression):
                        sym = getattr(rhs, "symbol", None)
                        if sym is not None and self._symbol_key(sym) == var_key:
                            return True
        return False

    def rule_m12(self):
        A = self.AST
        kind = A.ProceduralBlockKind
        for body_nodes in self.body_nodes.values():
            variables = []
            seen_keys = set()
            for node in body_nodes:
                if isinstance(node, A.VariableSymbol):
                    key = self._symbol_key(node)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    variables.append(node)
            procs = [n for n in body_nodes if isinstance(n, A.ProceduralBlockSymbol)]
            always_ff = [pb for pb in procs if pb.procedureKind == kind.AlwaysFF]
            if not always_ff:
                continue
            proc_nodes = {id(pb): self._block_nodes(pb) for pb in always_ff}
            case_stmts = [n for n in body_nodes if isinstance(n, A.CaseStatement)]
            if not case_stmts:
                continue

            for var in variables:
                ct = self._canonical_type(var)
                if not isinstance(ct, A.EnumType):
                    continue
                members = self._enum_members(ct)
                enum_names = [n for n, _ in members]
                if len(enum_names) < 3:
                    continue
                var_key = self._symbol_key(var)
                enum_name = getattr(ct, "name", "") or "enum"

                # must be driven in always_ff; also collect actual next-state variable keys
                drives_ff = False
                reset_states = set()
                next_state_keys = {var_key}
                for pb in always_ff:
                    pnodes = proc_nodes[id(pb)]
                    for assign in [n for n in pnodes if isinstance(n, A.AssignmentExpression)]:
                        lhs_keys = {self._symbol_key(s) for s in self._lhs_symbols(getattr(assign, "left", None))}
                        if var_key in lhs_keys:
                            drives_ff = True
                            for rhs_sym, _ in self._all_named_symbols(getattr(assign, "right", None)):
                                if self._same_enum_type(rhs_sym, ct, enum_names):
                                    next_state_keys.add(self._symbol_key(rhs_sym))
                    for cond in [n for n in pnodes if isinstance(n, A.ConditionalStatement)]:
                        if not self._conditional_refs_reset(cond):
                            continue
                        branch = self._reset_branch(cond)
                        if branch is None:
                            continue
                        for sub in self._block_nodes(branch):
                            if not isinstance(sub, A.AssignmentExpression):
                                continue
                            lhs_keys = {self._symbol_key(s) for s in self._lhs_symbols(getattr(sub, "left", None))}
                            if var_key in lhs_keys:
                                reset_states |= self._enum_rhs_names(getattr(sub, "right", None), set(enum_names))
                if not drives_ff:
                    continue

                # must be switched in a CaseStatement
                switching_cases = []
                for case in case_stmts:
                    expr_syms = self._all_named_symbols(getattr(case, "expr", None))
                    if any(self._symbol_key(s) == var_key for s, _ in expr_syms):
                        switching_cases.append(case)
                if not switching_cases:
                    continue

                enum_name_set = set(enum_names)

                def enum_targets(stmt):
                    targets = set()
                    if stmt is None:
                        return targets
                    for sub in self._block_nodes(stmt):
                        if not isinstance(sub, A.AssignmentExpression):
                            continue
                        lhs_syms = self._lhs_symbols(getattr(sub, "left", None))
                        if not any(self._symbol_key(s) in next_state_keys for s in lhs_syms):
                            continue
                        targets |= self._enum_rhs_names(getattr(sub, "right", None), enum_name_set)
                    return targets

                edges = {}
                for case in switching_cases:
                    explicit_labels = set()
                    default_stmt = getattr(case, "defaultCase", None)
                    default_targets = enum_targets(default_stmt)
                    default_self_hold = self._stmt_enum_self_hold(
                        default_stmt, var_key, next_state_keys
                    )
                    pre_case_self_hold = self._block_pre_case_self_hold(
                        case, var_key, next_state_keys
                    )
                    for item in getattr(case, "items", []) or []:
                        labels = set()
                        for item_expr in getattr(item, "expressions", []) or []:
                            labels |= self._enum_rhs_names(item_expr, enum_name_set)
                        explicit_labels |= labels
                        if not labels:
                            continue
                        stmt = getattr(item, "stmt", None)
                        dst = enum_targets(stmt) if stmt is not None else set()
                        item_self_hold = (
                            self._stmt_enum_self_hold(stmt, var_key, next_state_keys)
                            if stmt is not None
                            else False
                        )
                        for src in labels:
                            edges.setdefault(src, set()).update(dst)
                            if item_self_hold or (not dst and pre_case_self_hold):
                                edges[src].add(src)
                    if default_targets or default_self_hold or pre_case_self_hold:
                        for state_name in enum_names:
                            if state_name in explicit_labels:
                                continue
                            edges.setdefault(state_name, set()).update(default_targets)
                            if default_self_hold or (not default_targets and pre_case_self_hold):
                                edges[state_name].add(state_name)

                reachable = None
                if reset_states:
                    reachable = set(reset_states)
                    queue = list(reset_states)
                    while queue:
                        cur = queue.pop()
                        for nxt in edges.get(cur, ()):
                            if nxt not in reachable:
                                reachable.add(nxt)
                                queue.append(nxt)

                var_loc = self._loc_of_symbol(var)
                for state_name in enum_names:
                    outgoing = edges.get(state_name, set())
                    outgoing_other = {dst for dst in outgoing if dst != state_name}
                    has_self_hold = state_name in outgoing
                    is_trap = not outgoing_other
                    is_unreachable = reachable is not None and state_name not in reachable
                    if is_unreachable:
                        loc = self._enum_finding_loc(members, state_name, var_loc)
                        self._add(
                            "M12",
                            loc,
                            f"状态机枚举 '{enum_name}' 的状态 '{state_name}' "
                            f"从复位状态 {sorted(reset_states)} 不可达。",
                        )
                        continue
                    if not is_trap:
                        continue
                    loc = self._enum_finding_loc(members, state_name, var_loc)
                    if has_self_hold:
                        self._add(
                            "M12",
                            loc,
                            f"状态机枚举 '{enum_name}' 的状态 '{state_name}' "
                            "仅存在显式自保持转移（终端等待态），请确认是否需要退出条件。",
                            warning_level="info",
                            status="review",
                        )
                    else:
                        self._add(
                            "M12",
                            loc,
                            f"状态机枚举 '{enum_name}' 的状态 '{state_name}' "
                            "无指向其他状态的转移（陷阱态）。",
                        )

    def rule_m13(self):
        A = self.AST
        kind = A.ProceduralBlockKind
        for body_nodes in self.body_nodes.values():
            procs = [n for n in body_nodes if isinstance(n, A.ProceduralBlockSymbol)]
            for pb in procs:
                if pb.procedureKind != kind.AlwaysComb:
                    continue
                pnodes = self._block_nodes(pb)
                for loop in [n for n in pnodes if isinstance(n, A.ForLoopStatement)]:
                    body = getattr(loop, "body", None)
                    if body is None:
                        continue
                    writes = {}
                    reads = {}
                    local_keys = {
                        self._symbol_key(lv) for lv in (getattr(loop, "loopVars", []) or [])
                    }
                    self._collect_statement_symbols(body, reads, writes, frozenset(local_keys))
                    for key in sorted(set(writes) & set(reads)):
                        sym = writes[key]
                        ct = self._canonical_type(sym)
                        is_mem = isinstance(ct, A.FixedSizeUnpackedArrayType) or bool(getattr(ct, "isUnpackedArray", False))
                        is_vec = isinstance(ct, A.PackedArrayType) or bool(getattr(ct, "isPackedArray", False))
                        if not (is_mem or is_vec):
                            continue
                        loc = self._node_location(loop) or self._loc_of_symbol(sym)
                        self._add(
                            "M13",
                            loc,
                            f"always_comb 的 for 循环体内同时读写同一数组/向量 '{getattr(sym, 'name', '')}'，"
                            "可能综合为 O(N) 循环携带组合链；建议改为树形归约或插入流水寄存器。",
                            warning_level="info",
                            status="review",
                        )

    def rule_m14(self):
        A = self.AST
        for body_nodes in self.body_nodes.values():
            seen = set()
            params = []
            for node in body_nodes:
                if isinstance(node, A.ParameterSymbol):
                    key = self._symbol_key(node)
                    if key in seen:
                        continue
                    seen.add(key)
                    params.append(node)
            for param in params:
                init = getattr(param, "initializer", None)
                if init is None:
                    continue
                inodes = self._block_nodes(init)
                is_clog2 = any(
                    isinstance(n, A.CallExpression)
                    and str(getattr(n, "subroutineName", "")) == "$clog2"
                    for n in inodes
                )
                if not is_clog2:
                    continue
                value = _const_to_int(getattr(param, "value", None))
                if value is None or value > 0:
                    continue
                loc = self._loc_of_symbol(param) or self._node_location(init)
                self._add(
                    "M14",
                    loc,
                    f"参数 '{getattr(param, 'name', '')}' 的 $clog2 值为 {value}（<= 0），"
                    "会导致位宽退化或非法范围；请确保输入深度 >= 2 或显式限制最小位宽。",
                )

    def _driver_is_initializer(self, driver):
        flags = getattr(driver, "flags", 0)
        init_flag = getattr(self.DriverFlags, "Initializer", None)
        try:
            if init_flag is not None and (int(flags) & int(init_flag)):
                return True
        except Exception:
            if "Initializer" in str(flags):
                return True
        source = getattr(driver, "source", None)
        init_source = getattr(self.DriverSource, "Initializer", None)
        if init_source is not None and source == init_source:
            return True
        return "Initializer" in str(source)

    def _driver_owner_key(self, driver):
        cs = getattr(driver, "containingSymbol", None)
        if cs is None:
            return ("driver", id(driver))
        loc = getattr(cs, "location", None)
        if loc is not None:
            try:
                return ("loc", getattr(loc, "buffer", None), getattr(loc, "offset", None))
            except Exception:
                pass
        return ("sym", id(cs))

    def rule_m09_analysis(self):
        A = self.AST
        comp = self.comp
        am = None
        analysis_diags = []
        try:
            comp.freeze()
            am = A.AnalysisManager()
            am.analyze(comp)
            analysis_diags = list(am.getDiagnostics())
            reported_symbols = set()
            for diag in analysis_diags:
                try:
                    option = self.de.getOptionName(diag.code)
                except Exception:
                    option = ""
                loc = self._location(getattr(diag, "location", None))
                try:
                    msg = self.de.formatMessage(diag)
                except Exception:
                    msg = option
                if option == "inferred-latch":
                    self._add(
                        "M22",
                        loc,
                        f"always_comb/组合过程存在未覆盖赋值路径，Slang 推断锁存器：{msg}",
                    )
                    continue
                if option not in {
                    "multiple-always-assigns",
                    "multiple-cont-assigns",
                    "mixed-var-assigns",
                }:
                    continue
                match = re.search(r"['\"]([^'\"]+)['\"]", msg)
                base_name = None
                if match:
                    base_name = re.sub(r"\[[^\]]*\]\s*$", "", match.group(1).strip())
                already_reported = bool(base_name and base_name in reported_symbols)
                if base_name:
                    reported_symbols.add(base_name)
                if not already_reported:
                    self._add("M09", loc, f"Slang 分析检测到多驱动：{msg}")

            for body_nodes in self.body_nodes.values():
                seen_syms = set()
                for node in body_nodes:
                    if isinstance(node, A.PortSymbol):
                        continue
                    if not isinstance(node, (A.VariableSymbol, A.NetSymbol)):
                        continue
                    key = self._symbol_key(node)
                    if key in seen_syms:
                        continue
                    seen_syms.add(key)
                    try:
                        drivers = list(am.getDrivers(node))
                    except Exception:
                        continue
                    active = [
                        d for d in drivers
                        if not getattr(d, "isInputPort", False)
                        and not self._driver_is_initializer(d)
                    ]
                    if len(active) < 2:
                        continue
                    owner_keys = [self._driver_owner_key(d) for d in active]
                    overlap = False
                    for i in range(len(active)):
                        for j in range(i + 1, len(active)):
                            if owner_keys[i] == owner_keys[j]:
                                continue
                            if self._bounds_overlap(active[i].bounds, active[j].bounds):
                                overlap = True
                                break
                        if overlap:
                            break
                    if not overlap:
                        continue
                    name = getattr(node, "name", "")
                    if name in reported_symbols:
                        continue
                    loc = None
                    for drv in active[1:]:
                        sr = getattr(drv, "sourceRange", None)
                        if sr is not None:
                            loc = self._location(sr.start)
                        if loc is not None:
                            break
                    if loc is None:
                        loc = self._loc_of_symbol(node)
                    self._add(
                        "M09",
                        loc,
                        f"信号 '{name}' 存在多个重叠驱动（{len(active)} 个），请确保每个变量只有一个驱动源。",
                    )
                    reported_symbols.add(name)
        finally:
            try:
                comp.unfreeze()
            except Exception:
                pass

    @staticmethod
    def _bounds_overlap(b1, b2):
        if b1 is None or b2 is None:
            return True
        try:
            lo1, hi1 = (min(b1[0], b1[1]), max(b1[0], b1[1]))
            lo2, hi2 = (min(b2[0], b2[1]), max(b2[0], b2[1]))
        except Exception:
            return True
        return max(lo1, lo2) <= min(hi1, hi2)

    def run(self):
        A = self.AST
        root = self.comp.getRoot()
        seen = []
        try:
            root.visit(lambda n: seen.append(n))
        except Exception:
            pass
        bodies = [n for n in seen if isinstance(n, A.InstanceBodySymbol)]
        unique_bodies = {}
        for body in bodies:
            key = getattr(body, "hierarchicalPath", None) or f"body@{id(body)}"
            unique_bodies.setdefault(str(key), body)
        self.bodies = list(unique_bodies.values())
        self.body_nodes = {
            str(getattr(body, "hierarchicalPath", None) or f"body@{idx}"): self._collect_body_nodes(body)
            for idx, body in enumerate(self.bodies)
        }

        self.rule_m07()
        self.rule_m08()
        graphs = self._build_graphs()
        self.rules_m10_m11(graphs)
        self.rule_m12()
        self.rule_m13()
        self.rule_m14()
        self.rule_m09_analysis()
        try:
            from . import ast_semantic_ext
        except ImportError:  # pragma: no cover - script mode
            import ast_semantic_ext
        ast_semantic_ext.run(self)
        try:
            from . import ast_depth_dag, ast_cdc_rdc
        except ImportError:  # pragma: no cover - script mode
            import ast_depth_dag
            import ast_cdc_rdc
        ast_depth_dag.run(self)
        ast_cdc_rdc.run(self)
        return sorted(
            self.findings,
            key=lambda f: (f["rule_id"], f["path"].as_posix(), f["line"], f["col"], f["reason"]),
        )


def run_ast_rules(comp, sm, target_files, part, de, manifest=None, quick=False):
    runner = AstRuleRunner(
        comp, sm, target_files, part, de, manifest=manifest, quick=quick
    )
    return runner.run()
