"""Phase 3B depth / sequential-output / ready-reset semantic rules.

Implements:
* M15: pre-synthesis weighted combinational depth DAG (LUT6-equivalent)
* M16: sequential module primary output combinational cone depth > 1.5 LUT-eq (review)
* M25: sequential module combinational ``*ready``/``*tready`` output not gated by reset (review)

All rules operate on the existing ``AstRuleRunner`` AST context.  No third
party dependency is required beyond pyslang (already imported by ast_rules).
"""

from __future__ import annotations

import math
from pathlib import Path
import re


_VERSAL_PREFIXES = (
    "xcvc", "xcvm", "xcvp", "xcvh", "xcve", "xcvr", "xcvs",
    "xqvc", "xqvm", "xqvp", "xqvh", "xqve", "xqvr", "xqvs",
)
_USPLUS_PREFIXES = (
    "xcku", "xcvu", "xczu", "xcau",
    "xqku", "xqvu", "xqzu", "xqau",
)
_SPEED_FACTOR = {1: 1.18, 2: 1.00, 3: 0.90}
_FAMILY_CONST = {
    "7series": (0.80, 0.58, 0.52),
    "ultrascale_plus": (0.55, 0.39, 0.34),
    "versal": (0.50, 0.33, 0.28),
}

_RESET_WORD = (
    r"(?:rst|rst_n|rstn|reset|reset_n|resetn|arst|arst_n|"
    r"areset|areset_n|aresetn|srst|srst_n|nrst|nrst_n)"
)
_RESET_NAME_RE = re.compile(rf"^(?:[a-z0-9]+_)*{_RESET_WORD}$")
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_READY_RE = re.compile(r"(?:^|_)(?:t)?ready$")
_CLOCK_RE = re.compile(r"(?:^|_)(?:clk|clock)(?:_|$)")

_SHIFT_OPS = {
    "LogicalShiftLeft", "LogicalShiftRight",
    "ArithmeticShiftLeft", "ArithmeticShiftRight",
}
_REL_OPS = {"LessThan", "LessThanEqual", "GreaterThan", "GreaterThanEqual"}
_EQ_OPS = {"Equality", "Inequality", "CaseEquality", "CaseInequality",
           "WildcardEquality", "WildcardInequality"}
_BITWISE_OPS = {"BinaryAnd", "BinaryOr", "BinaryXor", "BinaryXnor",
                "LogicalAnd", "LogicalOr"}
_ARITH_OPS = {"Add", "Subtract"}
_LOOP_MAX_ITERS = 64
_FP_EPS = 1e-6


def _norm_name(name) -> str:
    return _CAMEL_RE.sub(r"\1_\2", str(name or "")).lower()


def _is_reset_name(name) -> bool:
    if not name:
        return False
    return bool(_RESET_NAME_RE.match(_norm_name(name)))


def _is_ready_name(name) -> bool:
    if not name:
        return False
    return bool(_READY_RE.search(_norm_name(name)))


def _is_clock_name(name) -> bool:
    if not name:
        return False
    return bool(_CLOCK_RE.search(_norm_name(name)))


def _type_name(node) -> str:
    return type(node).__name__


def _op_name(node) -> str:
    return str(getattr(node, "op", "")).split(".")[-1]


def _classify(part: str):
    text = str(part or "").strip().lower()
    base = text.split()[0] if text else ""
    family = "7series"
    if base.startswith(_VERSAL_PREFIXES):
        family = "versal"
    elif base.startswith(_USPLUS_PREFIXES):
        family = "ultrascale_plus"
    elif base.startswith(("xc7", "xa7", "xq7")):
        family = "7series"
    speed = 2
    for token in base.split("-")[1:]:
        match = re.match(r"^([123])([a-z]*)$", token)
        if match:
            speed = int(match.group(1))
            break
    return family, speed


def _n_green_red(part: str, t_clk: float):
    family, speed = _classify(part)
    k = _SPEED_FACTOR[speed]
    fixed, green, red = _FAMILY_CONST[family]
    n_green = max(1, int(math.floor((t_clk - fixed * k) / (green * k))))
    n_red = max(1, int(math.floor((t_clk - fixed * k) / (red * k))))
    return n_green, n_red, family


def _bit_width(expr, default: int = 1) -> int:
    if expr is None:
        return default
    t = getattr(expr, "type", None)
    width = int(getattr(t, "bitWidth", 0) or 0)
    return width if width > 0 else default


def _ceil_log(base: float, value: float) -> float:
    if value <= 1:
        return 0.0
    return math.log(value, base)


class DepthAnalyzer:
    """Weighted combinational depth DAG for one semantic-lint run."""

    def __init__(self, runner):
        self.runner = runner
        self.part = runner.part or ""
        self.family, self.speed = _classify(self.part)
        self.versal = self.family == "versal"
        self.t_clk = self._tightest_clock()
        self.n_green, self.n_red, _fam = _n_green_red(self.part, self.t_clk)
        self.findings = []

    def _tightest_clock(self) -> float:
        clocks = (self.runner.manifest or {}).get("clocks")
        periods = []
        if isinstance(clocks, dict):
            for value in clocks.values():
                try:
                    num = float(str(value).strip())
                    if num > 0:
                        periods.append(num)
                except (TypeError, ValueError):
                    continue
        return min(periods) if periods else 8.0

    # ---- expression depth ----------------------------------------------------
    def _sym_key(self, sym):
        return self.runner._symbol_key(sym)

    def _lookup(self, env, key, idx_key=None):
        if idx_key is not None:
            slot = (key, idx_key)
            if slot in env:
                return env[slot]
            return env.get(key, 0.0)
        best = env.get(key)
        if best is None:
            best = 0.0
            prefix_len = len(key)
            for k, v in env.items():
                if isinstance(k, tuple) and k and k[0] == key:
                    if v > best:
                        best = v
            return best
        # Symbol-level writes win; also consider per-element slots.
        for k, v in env.items():
            if isinstance(k, tuple) and k and k[0] == key and v > best:
                best = v
        return best

    def _const_value(self, expr, const_map):
        if expr is None:
            return None
        node = expr
        steps = 0
        while node is not None and _type_name(node) == "ConversionExpression" and steps < 16:
            node = getattr(node, "operand", None)
            steps += 1
        if node is None:
            return None
        name = _type_name(node)
        if name == "NamedValueExpression":
            sym = getattr(node, "symbol", None)
            if sym is None:
                return None
            key = self.runner._symbol_key(sym)
            if key in const_map:
                return const_map[key]
            if _type_name(sym) == "ParameterSymbol":
                return self.runner._constant_int_of(node)
            return None
        try:
            value = self.runner._constant_int_of(node)
            if value is not None:
                return value
        except Exception:
            pass
        if name == "IntegerLiteral":
            try:
                return int(node.value)
            except Exception:
                pass
        if name == "UnaryExpression":
            inner = self._const_value(getattr(node, "operand", None), const_map)
            if inner is None:
                return None
            op = _op_name(node)
            if op == "Minus":
                return -inner
            if op == "Plus":
                return inner
            if op == "BitwiseNot":
                return ~inner
            return None
        if name == "BinaryExpression":
            left = self._const_value(getattr(node, "left", None), const_map)
            right = self._const_value(getattr(node, "right", None), const_map)
            if left is None or right is None:
                return None
            op = _op_name(node)
            if op == "Add":
                return left + right
            if op == "Subtract":
                return left - right
            if op == "Multiply":
                return left * right
            if op == "Divide" and right != 0:
                return left // right
            if op == "Mod" and right != 0:
                return left % right
            if op == "LogicalShiftLeft":
                return left << right
            if op == "LogicalShiftRight":
                return left >> right
        return None

    def _is_const(self, expr, const_map) -> bool:
        if expr is None:
            return True
        return self._const_value(expr, const_map) is not None

    def _base_symbol_and_indices(self, expr):
        """Return ``(symbol, [selector_exprs])`` for element select chains."""
        indices = []
        node = expr
        steps = 0
        while node is not None and steps < 32:
            steps += 1
            name = _type_name(node)
            if name == "ElementSelectExpression":
                indices.insert(0, getattr(node, "selector", None))
                node = getattr(node, "value", None)
                continue
            if name == "ConversionExpression":
                node = getattr(node, "operand", None)
                continue
            if name == "NamedValueExpression":
                return getattr(node, "symbol", None), indices
            return None, indices
        return None, indices

    def _index_key(self, selector_exprs, const_map):
        if not selector_exprs:
            return None
        values = []
        for expr in selector_exprs:
            value = self._const_value(expr, const_map)
            if value is None:
                return None
            values.append(int(value))
        return tuple(values)

    def _array_items(self, sym) -> int:
        ct = self.runner._canonical_type(sym)
        if ct is None:
            return 2
        name = _type_name(ct)
        if name == "FixedSizeUnpackedArrayType":
            rng = getattr(ct, "range", None)
            depth = int(getattr(rng, "width", 0) or 0)
            if depth > 0:
                return depth
            try:
                left = int(getattr(rng, "left", 0))
                right = int(getattr(rng, "right", 0))
                return abs(left - right) + 1
            except Exception:
                return 2
        width = int(getattr(ct, "bitWidth", 0) or 0)
        return width if width > 0 else 2

    def _array_read_weight(self, sym) -> float:
        n = max(2, self._array_items(sym))
        weight = max(1.0, _ceil_log(4.0, max(n, 2)))
        return weight * (0.95 if self.versal else 0.85)

    def _mux_weight(self) -> float:
        return 0.60

    def _case_weight(self, n_items: int) -> float:
        n = max(2, n_items)
        return max(1.0, _ceil_log(4.0, n)) * (0.95 if self.versal else 0.85)

    def expr_depth(self, expr, env, const_map) -> float:
        if expr is None:
            return 0.0
        if self._const_value(expr, const_map) is not None:
            return 0.0
        name = _type_name(expr)
        if name in ("IntegerLiteral", "UnbasedUnsizedIntegerLiteral", "StringLiteral",
                    "RealLiteral", "NullLiteral", "PortReference"):
            return 0.0
        if name == "NamedValueExpression":
            sym = getattr(expr, "symbol", None)
            if sym is None:
                return 0.0
            if _type_name(sym) == "ParameterSymbol":
                return 0.0
            key = self.runner._symbol_key(sym)
            if key in const_map:
                return 0.0
            return self._lookup(env, key)
        if name == "ConversionExpression":
            return self.expr_depth(getattr(expr, "operand", None), env, const_map)
        if name == "AssignmentExpression":
            return self.expr_depth(getattr(expr, "right", None), env, const_map)
        if name == "ConcatenationExpression":
            depths = [
                self.expr_depth(op, env, const_map)
                for op in (getattr(expr, "operands", []) or [])
            ]
            return max(depths) if depths else 0.0
        if name == "UnaryExpression":
            op = _op_name(expr)
            inner = self.expr_depth(getattr(expr, "operand", None), env, const_map)
            if op in ("Plus", "Minus", "Postincrement", "Postdecrement",
                      "Preincrement", "Predecrement"):
                return inner + 0.35
            if op in ("BitwiseNot", "BitwiseAnd", "BitwiseOr", "BitwiseXor",
                      "BitwiseNand", "BitwiseNor", "BitwiseXnor", "LogicalNot"):
                return inner + 0.35
            return inner + 0.35
        if name == "ConditionalExpression":
            cond = 0.0
            conditions = getattr(expr, "conditions", None)
            if conditions:
                for item in conditions:
                    cond = max(
                        cond,
                        self.expr_depth(getattr(item, "expr", None), env, const_map),
                    )
            else:
                cond = self.expr_depth(getattr(expr, "pred", None), env, const_map)
            left = self.expr_depth(getattr(expr, "left", None), env, const_map)
            right = self.expr_depth(getattr(expr, "right", None), env, const_map)
            return max(cond, left, right) + self._mux_weight()
        if name == "ElementSelectExpression":
            base = getattr(expr, "value", None)
            selector = getattr(expr, "selector", None)
            sym, indices = self._base_symbol_and_indices(expr)
            idx_key = self._index_key(indices, const_map)
            if sym is not None and idx_key is not None:
                return self._lookup(env, self.runner._symbol_key(sym), idx_key)
            sel_depth = self.expr_depth(selector, env, const_map)
            if sym is not None:
                base_depth = self._lookup(env, self.runner._symbol_key(sym))
                weight = self._array_read_weight(sym)
                return max(base_depth, sel_depth) + weight
            base_depth = self.expr_depth(base, env, const_map)
            return max(base_depth, sel_depth) + 0.60
        if name == "RangeSelectExpression":
            base = getattr(expr, "value", None)
            left_expr = getattr(expr, "left", None)
            right_expr = getattr(expr, "right", None)
            if self._is_const(left_expr, const_map) and self._is_const(right_expr, const_map):
                return self.expr_depth(base, env, const_map)
            base_depth = self.expr_depth(base, env, const_map)
            sel_depth = max(
                self.expr_depth(left_expr, env, const_map),
                self.expr_depth(right_expr, env, const_map),
            )
            return max(base_depth, sel_depth) + 0.60
        if name == "MemberAccessExpression":
            return self.expr_depth(getattr(expr, "value", None), env, const_map)
        if name == "BinaryExpression":
            op = _op_name(expr)
            left = getattr(expr, "left", None)
            right = getattr(expr, "right", None)
            left_d = self.expr_depth(left, env, const_map)
            right_d = self.expr_depth(right, env, const_map)
            base = max(left_d, right_d)
            left_w = _bit_width(left, 1)
            right_w = _bit_width(right, 1)
            width = max(left_w, right_w)
            node_w = _bit_width(expr, width)
            if op in _SHIFT_OPS:
                if self._is_const(right, const_map):
                    return left_d
                w = max(2, _bit_width(left, 2))
                return max(left_d, right_d) + 0.60 * max(1.0, math.log2(max(w, 2)))
            if op == "Multiply":
                lv = self._const_value(left, const_map)
                rv = self._const_value(right, const_map)
                if lv is not None and rv is not None:
                    return 0.0
                if (lv is not None and lv != 0 and (abs(lv) & (abs(lv) - 1)) == 0) or (
                    rv is not None and rv != 0 and (abs(rv) & (abs(rv) - 1)) == 0
                ):
                    return base
                w = max(width, node_w)
                return base + 3.5 + 0.2 * math.ceil(w / 4.0)
            if op in ("Divide", "Mod"):
                lv = self._const_value(left, const_map)
                rv = self._const_value(right, const_map)
                if lv is not None and rv is not None:
                    return 0.0
                return base + 25.0
            if op in _ARITH_OPS:
                w = max(width, node_w) if op in _ARITH_OPS else width
                divisor = 4.0 if self.family == "7series" else 8.0
                return base + 1.0 + 0.25 * math.ceil(w / divisor)
            if op in _REL_OPS:
                divisor = 4.0 if self.family == "7series" else 8.0
                return base + 1.0 + 0.25 * math.ceil(max(width, 1) / divisor)
            if op in _EQ_OPS:
                return base + 1.0 + 0.15 * math.ceil(max(width, 1) / 6.0)
            if op in _BITWISE_OPS:
                return base + 0.35
            if op == "Power":
                return base + 3.0
            return base + 0.35
        if name == "CallExpression":
            subroutine = str(getattr(expr, "subroutineName", "") or "")
            if subroutine in ("$signed", "$unsigned", "$clog2", "$bits", "$size"):
                args = list(getattr(expr, "arguments", []) or [])
                if subroutine in ("$clog2", "$bits", "$size"):
                    return 0.0
                if args:
                    return self.expr_depth(args[0], env, const_map)
                return 0.0
            if subroutine in ("$countones", "$onehot", "$onehot0"):
                args = list(getattr(expr, "arguments", []) or [])
                if args:
                    return self.expr_depth(args[0], env, const_map) + 0.35
                return 0.35
            args = list(getattr(expr, "arguments", []) or [])
            depths = [self.expr_depth(a, env, const_map) for a in args]
            return (max(depths) if depths else 0.0) + 0.35
        if name == "InsideExpression":
            # InsideExpression may not exist in all pyslang versions; use generic visitor.
            pass
        if name == "InvocationExpression":
            args = list(getattr(expr, "arguments", []) or [])
            depths = [self.expr_depth(a, env, const_map) for a in args]
            return (max(depths) if depths else 0.0) + 1.0
        if name in ("BinaryExpression",):
            pass
        # Generic fallback: max child expression depths + small wire cost.
        depths = []
        try:
            for child in expr:
                if hasattr(child, "type") and _type_name(child) not in ("Symbol",):
                    pass
        except Exception:
            pass
        return 0.0

    # ---- statement evaluation ------------------------------------------------
    def _lhs_slots(self, lhs, const_map):
        """Return list of ``(sym_key, idx_key_or_None)`` written by ``lhs``."""
        if lhs is None:
            return []
        name = _type_name(lhs)
        if name == "ConcatenationExpression":
            slots = []
            for op in (getattr(lhs, "operands", []) or []):
                slots.extend(self._lhs_slots(op, const_map))
            return slots
        if name == "ElementSelectExpression":
            sym, indices = self._base_symbol_and_indices(lhs)
            if sym is None:
                return []
            idx_key = self._index_key(indices, const_map)
            return [(self.runner._symbol_key(sym), idx_key)]
        if name == "RangeSelectExpression":
            base = getattr(lhs, "value", None)
            sym = None
            node = base
            steps = 0
            while node is not None and steps < 16:
                steps += 1
                tname = _type_name(node)
                if tname == "NamedValueExpression":
                    sym = getattr(node, "symbol", None)
                    break
                if tname in ("ElementSelectExpression", "MemberAccessExpression", "ConversionExpression"):
                    node = getattr(node, "value", getattr(node, "operand", None))
                    continue
                break
            if sym is None:
                return []
            return [(self.runner._symbol_key(sym), None)]
        if name == "MemberAccessExpression":
            base = getattr(lhs, "value", None)
            return self._lhs_slots(base, const_map)
        if name == "ConversionExpression":
            return self._lhs_slots(getattr(lhs, "operand", None), const_map)
        syms = self.runner._lhs_symbols(lhs)
        return [(self.runner._symbol_key(sym), None) for sym in syms]

    def _read_keys(self, expr):
        if expr is None:
            return set()
        keys = set()
        for sym, _node in self.runner._all_named_symbols(expr):
            if _type_name(sym) == "ParameterSymbol":
                continue
            keys.add(self.runner._symbol_key(sym))
        return keys

    def _set_loc(self, ctx, sym_key, loc, depth):
        if loc is None:
            return
        prev = ctx["locs"].get(sym_key)
        if prev is None or depth >= prev[1] - _FP_EPS:
            ctx["locs"][sym_key] = (loc, depth)

    def _record_deps(self, ctx, sym_key, syms, const_map):
        deps = ctx["deps"].setdefault(sym_key, set())
        for expr in syms:
            deps.update(self._read_keys(expr))
        for key in ctx.get("cond_keys", ()):
            deps.add(key)

    def _apply_assignment(self, assign, env, const_map, ctx):
        lhs = getattr(assign, "left", None)
        rhs = getattr(assign, "right", None)
        rhs_depth = self.expr_depth(rhs, env, const_map)
        slots = self._lhs_slots(lhs, const_map)
        if not slots:
            return
        loc = self.runner._node_location(assign)
        # condition keys are propagated as dependencies of assigned symbols (M25)
        extra_exprs = [rhs]
        for selector in self._lhs_selector_exprs(lhs):
            extra_exprs.append(selector)
        for sym_key, idx_key in slots:
            if idx_key is not None:
                slot_key = (sym_key, idx_key)
                env[slot_key] = rhs_depth
            else:
                # A whole-symbol assignment overrides stale per-element slots
                # carried over from previous fixed-point passes.
                for stale in [k for k in env if isinstance(k, tuple) and k and k[0] == sym_key]:
                    del env[stale]
                env[sym_key] = rhs_depth
            ctx.setdefault("written", set()).add(sym_key)
            self._set_loc(ctx, sym_key, loc, rhs_depth)
            self._record_deps(ctx, sym_key, extra_exprs, const_map)

    def _lhs_selector_exprs(self, lhs):
        exprs = []
        node = lhs
        steps = 0
        while node is not None and steps < 32:
            steps += 1
            name = _type_name(node)
            if name == "ElementSelectExpression":
                sel = getattr(node, "selector", None)
                if sel is not None:
                    exprs.append(sel)
                node = getattr(node, "value", None)
                continue
            if name in ("RangeSelectExpression",):
                left = getattr(node, "left", None)
                right = getattr(node, "right", None)
                if left is not None:
                    exprs.append(left)
                if right is not None:
                    exprs.append(right)
                node = getattr(node, "value", None)
                continue
            if name == "ConcatenationExpression":
                for op in (getattr(node, "operands", []) or []):
                    exprs.extend(self._lhs_selector_exprs(op))
                break
            if name in ("ConversionExpression", "MemberAccessExpression"):
                node = getattr(node, "operand", getattr(node, "value", None))
                continue
            break
        return exprs

    def _clone_env(self, env):
        return dict(env)

    def _merge_branch_envs(self, base_env, branch_envs, cond_depth, weight,
                           branch_written=None):
        """Merge branch environments without feeding a block's own output back.

        ``branch_written`` is a per-branch set of base symbol keys actually
        assigned inside that branch.  When a key is written in every branch the
        old entry depth is irrelevant (branches overwrite it); when a key is
        only written in some branches the unwritten branches simply hold the
        entry depth (no mux/case weight is re-added on each fixed-point pass).
        """
        all_keys = set(base_env)
        for b_env in branch_envs:
            all_keys.update(b_env)
        if branch_written is None:
            # Legacy callers: treat every branch as having written all keys.
            branch_written = [all_keys for _ in branch_envs]
        result = {
            key: value for key, value in base_env.items()
        }
        for key in all_keys:
            base_key = key[0] if isinstance(key, tuple) else key
            writers = []
            for idx, written in enumerate(branch_written):
                if key in written:
                    writers.append(idx)
                elif isinstance(key, tuple) and base_key in written:
                    writers.append(idx)
            if not writers:
                if key in result:
                    continue
                result[key] = base_env.get(key, 0.0)
                continue
            values = []
            for idx in writers:
                b_env = branch_envs[idx]
                if key in b_env:
                    values.append(b_env[key])
                elif isinstance(key, tuple):
                    # Whole-symbol write removed the stale element slot.
                    values.append(b_env.get(base_key, 0.0))
                else:
                    values.append(base_env.get(key, 0.0))
            mux_val = max(max(values), cond_depth) + weight
            all_branches_write = all(
                key in written
                or (isinstance(key, tuple) and base_key in written)
                for written in branch_written
            )
            if all_branches_write:
                result[key] = mux_val
            else:
                result[key] = max(mux_val, base_env.get(key, 0.0))
        return result

    def _merge_locs_and_deps(self, base_ctx, branch_ctxs):
        for bctx in branch_ctxs:
            for key, (loc, depth) in bctx["locs"].items():
                prev = base_ctx["locs"].get(key)
                if prev is None or depth >= prev[1] - _FP_EPS:
                    base_ctx["locs"][key] = (loc, depth)
            for key, deps in bctx["deps"].items():
                base_ctx["deps"].setdefault(key, set()).update(deps)

    def _process_stmt(self, stmt, env, const_map, ctx):
        if stmt is None:
            return
        name = _type_name(stmt)
        if name == "AssignmentExpression":
            self._apply_assignment(stmt, env, const_map, ctx)
            return
        if name == "ExpressionStatement":
            expr = getattr(stmt, "expr", None)
            if _type_name(expr) == "AssignmentExpression":
                self._apply_assignment(expr, env, const_map, ctx)
            return
        if name == "BlockStatement":
            body = getattr(stmt, "body", None)
            items = getattr(body, "list", None) if body is not None else None
            if items is not None:
                for child in list(items):
                    self._process_stmt(child, env, const_map, ctx)
            elif body is not None:
                self._process_stmt(body, env, const_map, ctx)
            return
        if name == "ConditionalStatement":
            cond_depth = 0.0
            cond_keys = set()
            for item in (getattr(stmt, "conditions", []) or []):
                expr = getattr(item, "expr", None)
                cond_depth = max(cond_depth, self.expr_depth(expr, env, const_map))
                cond_keys |= self._read_keys(expr)
            old_cond = ctx.get("cond_keys")
            ctx["cond_keys"] = set(old_cond or ()) | cond_keys
            true_env = self._clone_env(env)
            true_ctx = {"locs": dict(ctx["locs"]), "deps": {k: set(v) for k, v in ctx["deps"].items()}, "cond_keys": ctx["cond_keys"], "written": set()}
            self._process_stmt(getattr(stmt, "ifTrue", None), true_env, const_map, true_ctx)
            false_env = self._clone_env(env)
            false_ctx = {"locs": dict(ctx["locs"]), "deps": {k: set(v) for k, v in ctx["deps"].items()}, "cond_keys": ctx["cond_keys"], "written": set()}
            self._process_stmt(getattr(stmt, "ifFalse", None), false_env, const_map, false_ctx)
            touched = set(true_ctx["written"]) | set(false_ctx["written"])
            merged = self._merge_branch_envs(
                env,
                [true_env, false_env],
                cond_depth,
                self._mux_weight(),
                branch_written=[set(true_ctx["written"]), set(false_ctx["written"])],
            )
            env.clear()
            env.update(merged)
            self._merge_locs_and_deps(ctx, [true_ctx, false_ctx])
            ctx.setdefault("written", set()).update(touched)
            ctx["cond_keys"] = old_cond or set()
            return
        if name == "CaseStatement":
            case_expr = getattr(stmt, "expr", None)
            cond_depth = self.expr_depth(case_expr, env, const_map)
            cond_keys = set(self._read_keys(case_expr))
            items = list(getattr(stmt, "items", []) or [])
            for item in items:
                for item_expr in (getattr(item, "expressions", []) or []):
                    cond_depth = max(cond_depth, self.expr_depth(item_expr, env, const_map))
                    cond_keys |= self._read_keys(item_expr)
            default_stmt = getattr(stmt, "defaultCase", None)
            branch_envs = []
            branch_ctxs = []
            old_cond = ctx.get("cond_keys")
            ctx["cond_keys"] = set(old_cond or ()) | cond_keys
            for item in items:
                b_env = self._clone_env(env)
                b_ctx = {"locs": dict(ctx["locs"]), "deps": {k: set(v) for k, v in ctx["deps"].items()}, "cond_keys": ctx["cond_keys"], "written": set()}
                self._process_stmt(getattr(item, "stmt", None), b_env, const_map, b_ctx)
                branch_envs.append(b_env)
                branch_ctxs.append(b_ctx)
            if default_stmt is not None:
                default_env = self._clone_env(env)
                default_ctx = {"locs": dict(ctx["locs"]), "deps": {k: set(v) for k, v in ctx["deps"].items()}, "cond_keys": ctx["cond_keys"], "written": set()}
                self._process_stmt(default_stmt, default_env, const_map, default_ctx)
                branch_envs.append(default_env)
                branch_ctxs.append(default_ctx)
            # When case has no default branch, do NOT synthesize a default
            # environment carrying entry depths: that feeds the block's own
            # output back into the merge and adds case weight on every pass.
            touched = set()
            branch_written = []
            for b_ctx in branch_ctxs:
                written = set(b_ctx.get("written", set()))
                branch_written.append(written)
                touched |= written
            weight = self._case_weight(len(items) + (1 if default_stmt is not None else 0))
            merged = self._merge_branch_envs(
                env, branch_envs, cond_depth, weight,
                branch_written=branch_written,
            )
            env.clear()
            env.update(merged)
            self._merge_locs_and_deps(ctx, branch_ctxs)
            ctx.setdefault("written", set()).update(touched)
            ctx["cond_keys"] = old_cond or set()
            return
        if name == "ForLoopStatement":
            self._process_for_loop(stmt, env, const_map, ctx)
            return
        if name in ("WhileLoopStatement", "DoWhileLoopStatement", "RepeatStatement"):
            body = getattr(stmt, "body", None)
            self._process_stmt(body, env, const_map, ctx)
            return
        # Other statements: walk children (e.g., timing controls) if any.
        try:
            for child in stmt:
                if hasattr(child, "sourceRange") and _type_name(child) in (
                    "AssignmentExpression", "ConditionalStatement", "CaseStatement",
                    "ForLoopStatement", "BlockStatement", "ExpressionStatement",
                ):
                    self._process_stmt(child, env, const_map, ctx)
        except Exception:
            return

    def _extract_loop_iterations(self, loop, const_map):
        loop_vars = list(getattr(loop, "loopVars", []) or [])
        values = dict(const_map)
        var_keys = []
        for lv in loop_vars:
            key = self.runner._symbol_key(lv)
            var_keys.append(key)
            init = getattr(lv, "initializer", None)
            if init is not None:
                val = self._const_value(init, values)
                if val is not None:
                    values[key] = val
        for init in (getattr(loop, "initializers", []) or []):
            if _type_name(init) != "AssignmentExpression":
                continue
            left = getattr(init, "left", None)
            right = getattr(init, "right", None)
            sym, indices = self._base_symbol_and_indices(left)
            if sym is None or indices:
                continue
            val = self._const_value(right, values)
            if val is not None:
                key = self.runner._symbol_key(sym)
                values[key] = val
                if key not in var_keys:
                    var_keys.append(key)
        if not var_keys:
            return [dict(const_map)]
        stop = getattr(loop, "stopExpr", None)
        steps = list(getattr(loop, "steps", []) or [])
        if stop is None or _type_name(stop) != "BinaryExpression":
            return [dict(values)]

        def cond_ok(env):
            left = self._const_value(getattr(stop, "left", None), env)
            right = self._const_value(getattr(stop, "right", None), env)
            if left is None or right is None:
                return True
            op = _op_name(stop)
            if op == "LessThan":
                return left < right
            if op == "LessThanEqual":
                return left <= right
            if op == "GreaterThan":
                return left > right
            if op == "GreaterThanEqual":
                return left >= right
            if op == "Inequality":
                return left != right
            if op == "Equality":
                return left == right
            return True

        def apply_step(env):
            changed = False
            for step in steps:
                sname = _type_name(step)
                if sname == "UnaryExpression":
                    op = _op_name(step)
                    operand = getattr(step, "operand", None)
                    sym, indices = self._base_symbol_and_indices(operand)
                    if sym is None or indices:
                        continue
                    key = self.runner._symbol_key(sym)
                    cur = env.get(key)
                    if cur is None:
                        continue
                    if op in ("Postincrement", "Preincrement"):
                        env[key] = cur + 1
                        changed = True
                    elif op in ("Postdecrement", "Predecrement"):
                        env[key] = cur - 1
                        changed = True
                elif sname == "AssignmentExpression":
                    sym, indices = self._base_symbol_and_indices(getattr(step, "left", None))
                    if sym is None or indices:
                        continue
                    key = self.runner._symbol_key(sym)
                    cur = env.get(key)
                    right = getattr(step, "right", None)
                    rname = _type_name(right)
                    if rname == "BinaryExpression":
                        op = _op_name(right)
                        lsym, _ = self._base_symbol_and_indices(getattr(right, "left", None))
                        rval = self._const_value(getattr(right, "right", None), env)
                        if lsym is not None and self.runner._symbol_key(lsym) == key and rval is not None:
                            if op == "Add":
                                env[key] = (cur if cur is not None else 0) + rval
                                changed = True
                            elif op == "Subtract":
                                env[key] = (cur if cur is not None else 0) - rval
                                changed = True
                            continue
                    val = self._const_value(right, env)
                    if val is not None:
                        env[key] = val
                        changed = True
            return changed

        iterations = []
        cur = dict(values)
        count = 0
        while count < _LOOP_MAX_ITERS and cond_ok(cur):
            iterations.append(dict(cur))
            before = dict(cur)
            if not apply_step(cur):
                break
            if cur == before:
                break
            count += 1
        if not iterations:
            iterations.append(dict(values))
        return iterations

    def _process_for_loop(self, loop, env, const_map, ctx):
        iterations = self._extract_loop_iterations(loop, const_map)
        body = getattr(loop, "body", None)
        for iter_map in iterations:
            self._process_stmt(body, env, iter_map, ctx)

    # ---- module body analysis ------------------------------------------------
    def analyze_body(self, body_key, body_nodes):
        A = self.runner.AST
        procs = [n for n in body_nodes if _type_name(n) == "ProceduralBlockSymbol"]
        always_ffs = []
        comb_procs = []
        for pb in procs:
            kind = str(getattr(pb, "procedureKind", "")).split(".")[-1]
            if kind == "AlwaysFF":
                always_ffs.append(pb)
            else:
                try:
                    if self.runner._is_combinational_proc(pb):
                        comb_procs.append(pb)
                except Exception:
                    pass
        continuous = [n for n in body_nodes if _type_name(n) == "ContinuousAssignSymbol"]
        if not always_ffs and not comb_procs and not continuous:
            return
        ports = [n for n in body_nodes if _type_name(n) == "PortSymbol"]
        input_keys = set()
        output_ports = []  # (name, internal_key, loc)
        reset_inputs = []  # (name, internal_key, loc)
        for port in ports:
            pname = getattr(port, "name", "")
            direction = str(getattr(port, "direction", "")).split(".")[-1]
            internal = getattr(port, "internalSymbol", None)
            ikey = self.runner._symbol_key(internal) if internal is not None else f"port:{pname}"
            loc = self.runner._loc_of_symbol(port)
            if direction in ("In", "InOut"):
                input_keys.add(ikey)
                if _is_reset_name(pname):
                    reset_inputs.append((pname, ikey, loc))
            if direction in ("Out", "InOut"):
                output_ports.append((pname, ikey, loc))

        reg_keys = set()
        for pb in always_ffs:
            for node in self.runner._block_nodes(pb):
                if _type_name(node) != "AssignmentExpression":
                    continue
                for sym in self.runner._lhs_symbols(getattr(node, "left", None)):
                    if _type_name(sym) != "ParameterSymbol":
                        reg_keys.add(self.runner._symbol_key(sym))

        base_env = {}
        for key in input_keys | reg_keys:
            base_env[key] = 0.0

        # Build combinational block runners
        comb_blocks = []
        for ca in continuous:
            assign = getattr(ca, "assignment", None)
            if assign is not None:
                comb_blocks.append(("assign", assign))
        for pb in comb_procs:
            comb_blocks.append(("proc", pb))

        def run_block(kind, node, env, ctx, const_map):
            if kind == "assign":
                self._process_stmt(node, env, const_map, ctx)
            else:
                body = getattr(node, "body", None)
                self._process_stmt(body, env, const_map, ctx)

        # Fixed-point longest path relaxation (acyclic; bounded retries).
        env_global = dict(base_env)
        for _iteration in range(32):
            changed = False
            for kind, node in comb_blocks:
                env = dict(env_global)
                ctx = {"locs": {}, "deps": {}, "cond_keys": set()}
                run_block(kind, node, env, ctx, {})
                for key, value in env.items():
                    prev = env_global.get(key, 0.0)
                    if value > prev + _FP_EPS:
                        env_global[key] = value
                        changed = True
            if not changed:
                break

        # Final pass for locations and dependency edges.
        final_env = dict(env_global)
        locs = {}
        deps = {}
        for kind, node in comb_blocks:
            env = dict(env_global)
            ctx = {"locs": {}, "deps": {}, "cond_keys": set()}
            run_block(kind, node, env, ctx, {})
            for key, value in env.items():
                prev = final_env.get(key, 0.0)
                if value > prev + _FP_EPS:
                    final_env[key] = value
            for key, (loc, depth) in ctx["locs"].items():
                prev = locs.get(key)
                if prev is None or depth >= prev[1] - _FP_EPS:
                    locs[key] = (loc, depth)
            for key, keyset in ctx["deps"].items():
                deps.setdefault(key, set()).update(keyset)

        # Include always_ff RHS combinational cones in M15 D_max (sources stay 0).
        ff_rhs_max = 0.0
        ff_rhs_loc = None
        for pb in always_ffs:
            for node in self.runner._block_nodes(pb):
                if _type_name(node) != "AssignmentExpression":
                    continue
                rhs = getattr(node, "right", None)
                if rhs is None:
                    continue
                depth = self.expr_depth(rhs, final_env, {})
                if depth > ff_rhs_max + _FP_EPS:
                    ff_rhs_max = depth
                    ff_rhs_loc = self.runner._node_location(node)

        # ---- M15 ----
        # Aggregate element slots (sym_key, const_idx) by base symbol (max) so
        # deep chains written only as o_q[i] = ... are not skipped.
        aggregated = {}
        for key, value in final_env.items():
            if isinstance(key, tuple):
                base_key = key[0]
            else:
                base_key = key
                if base_key in input_keys:
                    continue
            prev = aggregated.get(base_key)
            if prev is None or value > prev + _FP_EPS:
                aggregated[base_key] = value
        best_key = None
        best_depth = 0.0
        best_loc = None
        for base_key, value in aggregated.items():
            if value > best_depth + _FP_EPS:
                best_depth = value
                best_key = base_key
                best_loc = locs.get(base_key, (None, 0.0))[0]
        if ff_rhs_max > best_depth + _FP_EPS:
            best_depth = ff_rhs_max
            best_key = None
            best_loc = ff_rhs_loc
        if best_depth > 0.0 and best_loc is not None:
            serious_threshold = max(1.35 * self.n_red, 22.0)
            review_threshold = 1.10 * self.n_green
            if best_depth > serious_threshold + _FP_EPS:
                reason = (
                    f"预综合组合深度 D_max={best_depth:.2f} LUT6-eq 超过阈值 "
                    f"{serious_threshold:.2f}（器件 `{self.part or '未声明'}` 家族 `{self.family}`，"
                    f"T_clk={self.t_clk:.2f} ns，N_green={self.n_green}，N_red={self.n_red}）；"
                    "请改用树形归约或插入流水寄存器。"
                )
                self.runner._add("M15", best_loc, reason)
            elif best_depth > review_threshold + _FP_EPS:
                reason = (
                    f"预综合组合深度 D_max={best_depth:.2f} LUT6-eq 超过建议值 "
                    f"{review_threshold:.2f}（N_green={self.n_green}，N_red={self.n_red}，"
                    f"T_clk={self.t_clk:.2f} ns）；建议复核是否需要流水切分。"
                )
                self.runner._add("M15", best_loc, reason, warning_level="info", status="review")

        # ---- M16 ---- (sequential module primary outputs combinational cone)
        if always_ffs:
            for pname, ikey, ploc in output_ports:
                if _is_ready_name(pname) or _is_clock_name(pname) or _is_reset_name(pname):
                    continue
                if ikey in reg_keys:
                    # Registered output itself is depth 0 unless also combinationally driven
                    depth = self._lookup(final_env, ikey)
                else:
                    depth = self._lookup(final_env, ikey)
                if depth > 1.5 + _FP_EPS:
                    loc = locs.get(ikey, (None, 0.0))[0] or ploc
                    if loc is not None:
                        self.runner._add(
                            "M16",
                            loc,
                            f"时序模块输出端口 `{pname}` 的组合逻辑锥深度 {depth:.2f} LUT-eq > 1.5；"
                            "建议在输出端寄存以切断跨模块时序路径。",
                            warning_level="info",
                            status="review",
                        )

        # ---- M25 ---- (combinational ready/tready not gated by reset)
        if always_ffs and reset_inputs:
            reset_names = {name for name, _key, _loc in reset_inputs}
            reset_keys = {key for _name, key, _loc in reset_inputs}

            def reachable_deps(start_keys):
                seen = set()
                stack = list(start_keys)
                while stack:
                    cur = stack.pop()
                    if cur in seen:
                        continue
                    seen.add(cur)
                    for nxt in deps.get(cur, ()):
                        if nxt not in seen:
                            stack.append(nxt)
                    # Also include slot-level deps if any
                    for key in deps:
                        if isinstance(key, tuple) and key[0] == cur:
                            for nxt in deps.get(key, ()):
                                if nxt not in seen:
                                    stack.append(nxt)
                return seen

            for pname, ikey, ploc in output_ports:
                if not _is_ready_name(pname):
                    continue
                if ikey in reg_keys:
                    continue
                # Must be driven combinationally somewhere in this body.
                if not self._has_comb_driver(final_env, locs, deps, ikey):
                    # Could still be driven by continuous assign from input port? has driver tracked in locs/deps
                    if ikey not in locs and ikey not in deps:
                        continue
                cone = reachable_deps({ikey})
                gated = bool(cone & reset_keys)
                if not gated:
                    for dep_key in cone:
                        # Match reset symbol by name suffix as fallback
                        display = str(dep_key)
                        tail = display.split(".")[-1]
                        if _is_reset_name(tail):
                            gated = True
                            break
                if gated:
                    continue
                # 纯寄存器连续别名（如 assign o_tready = ready_q;）无输入组合依赖，视为已寄存输出
                leaves = [
                    key for key in cone
                    if key != ikey and not deps.get(key)
                ]
                if leaves and all(
                    (key[0] if isinstance(key, tuple) else key) in reg_keys
                    for key in leaves
                ):
                    continue
                loc = locs.get(ikey, (None, 0.0))[0] or ploc
                if loc is None:
                    continue
                self.runner._add(
                    "M25",
                    loc,
                    f"时序模块组合输出 `{pname}` 未与显式复位输入 "
                    f"{sorted(reset_names)} 门控；复位期间 ready/tready 可能保持高电平，"
                    "建议在输出表达式中显式与复位信号门控或改为寄存输出。",
                    warning_level="info",
                    status="review",
                )

    def _has_comb_driver(self, final_env, locs, deps, key) -> bool:
        if key in locs or key in deps:
            return True
        for env_key in final_env:
            if isinstance(env_key, tuple) and env_key[0] == key:
                return True
        return False

    def run(self):
        if self.runner.quick:
            return
        seen = set()
        for body_key, body_nodes in self.runner.body_nodes.items():
            if body_key in seen:
                continue
            seen.add(body_key)
            self.analyze_body(body_key, body_nodes)


def run(runner):
    DepthAnalyzer(runner).run()
