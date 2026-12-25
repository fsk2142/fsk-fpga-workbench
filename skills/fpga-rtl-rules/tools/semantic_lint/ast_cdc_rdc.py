"""Phase 3B CDC / RDC semantic rules (M18, M19, M20).

Clock domains are propagated from ``manifest.clocks`` (plus optional
``manifest.clock_groups`` synchronous groupings), ``always_ff`` sensitivity
lists and child ``InstanceSymbol.portConnections`` so sub-module instances are
analysed in the domain inherited through their port connections.

* M18 (serious): async CDC crossing without XPM macro or >=2-stage 1-bit
  ASYNC_REG synchronizer chain.  Only evaluated when >= 2 asynchronous clock
  domains are detected.
* M19 (serious): wide ASYNC_REG vector (unless gray pointer), combinational
  logic feeding the first ASYNC_REG stage (CDC-10), or one source FF fanning
  out to >= 2 ASYNC_REG chains in the same destination domain (CDC-11).
* M20 (review/serious): reset-domain crossing (RDC) where an asynchronously
  reset source register feeds a destination register with no reset or a
  different async reset; enum FSM registers are serious, data registers are
  review/info.
"""

from __future__ import annotations

from pathlib import Path
import re


_RESET_WORD = (
    r"(?:rst|rst_n|rstn|reset|reset_n|resetn|arst|arst_n|"
    r"areset|areset_n|aresetn|srst|srst_n|nrst|nrst_n)"
)
_RESET_NAME_RE = re.compile(rf"^(?:[a-z0-9]+_)*{_RESET_WORD}$")
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_XPM_CDC_PREFIXES = ("xpm_cdc_",)
_XPM_FIFO_NAMES = ("xpm_fifo_async", "xpm_fifo_axis")
_ASYNC_REG_LINE_RE = re.compile(r"ASYNC_REG\s*=\s*[\"']?\s*(TRUE|1)\b", re.I)
_GRAY_RE = re.compile(r"gray", re.I)

_COMPARE_OPS = {
    "LessThan", "LessThanEqual", "GreaterThan", "GreaterThanEqual",
    "Equality", "Inequality", "CaseEquality", "CaseInequality",
    "WildcardEquality", "WildcardInequality",
}


def _type_name(node) -> str:
    return type(node).__name__


def _op_name(node) -> str:
    return str(getattr(node, "op", "")).split(".")[-1]


def _norm_name(name) -> str:
    return _CAMEL_RE.sub(r"\1_\2", str(name or "")).lower()


def _is_reset_name(name) -> bool:
    if not name:
        return False
    return bool(_RESET_NAME_RE.match(_norm_name(name)))


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _base_named_symbol(node):
    cur = node
    steps = 0
    while cur is not None and steps < 64:
        steps += 1
        name = _type_name(cur)
        if name == "NamedValueExpression":
            return getattr(cur, "symbol", None)
        if name in ("ElementSelectExpression", "RangeSelectExpression", "MemberAccessExpression"):
            cur = getattr(cur, "value", None)
            continue
        if name == "ConversionExpression":
            cur = getattr(cur, "operand", None)
            continue
        return None
    return None


class CdcRdcAnalyzer:
    def __init__(self, runner):
        self.runner = runner
        self.manifest = runner.manifest or {}
        self.part = runner.part or ""
        self._clock_group_sets = self._parse_clock_groups(self.manifest.get("clock_groups"))
        self.manifest_clocks = self._manifest_clock_names()
        self.all_body_keys = list(runner.body_nodes.keys())
        self.body_key_set = set(self.all_body_keys)
        self.body_path_to_key = {}
        for key in self.all_body_keys:
            self.body_path_to_key[str(key).lower()] = key
        # Global data structures
        self.sym_domains = {}       # body_key -> {symbol_key: set(domain)}
        self.inherited_ports = {}   # child_body_key -> {child_port_symbol_key: set(domain)}
        self.reg_info = {}          # symbol_key -> dict
        self.block_records = []     # list of dict
        self.xpm_safe = set()       # symbol keys known safe through XPM output
        self.attr_cache = {}
        self.async_reg_symbols = {}  # symbol_key -> info
        self.shift_sync = {}         # symbol_key -> valid 2..4-bit shift sync info
        self.children_by_parent = {}

    # ---- manifest helpers ----------------------------------------------------
    def _manifest_clock_names(self):
        clocks = self.manifest.get("clocks")
        names = set()
        if isinstance(clocks, dict):
            for key in clocks:
                names.add(str(key))
        elif isinstance(clocks, list):
            for item in clocks:
                names.add(str(item))
        return names

    @staticmethod
    def _parse_clock_groups(raw):
        groups = []
        if raw is None:
            return groups
        if isinstance(raw, dict):
            # Support mapping clock -> group id string FIRST
            # (e.g. {"i_clk_a": "grp", "i_clk_b": "grp"}).
            if raw and all(isinstance(v, str) for v in raw.values()):
                by_group = {}
                for key, value in raw.items():
                    by_group.setdefault(str(value), set()).add(str(key))
                return [g for g in by_group.values() if g]
            for value in raw.values():
                names = {str(x) for x in _as_list(value)}
                if names:
                    groups.append(names)
            # Also support mapping clock -> group id (mixed/nested values)
            if not groups:
                by_group = {}
                for key, value in raw.items():
                    by_group.setdefault(str(value), set()).add(str(key))
                groups = list(by_group.values())
        elif isinstance(raw, (list, tuple)):
            for item in raw:
                if isinstance(item, (list, tuple, set)):
                    names = {str(x) for x in item}
                    if names:
                        groups.append(names)
                elif isinstance(item, dict):
                    for value in item.values():
                        names = {str(x) for x in _as_list(value)}
                        if names:
                            groups.append(names)
                elif isinstance(item, str):
                    names = {tok for tok in re.split(r"[,\s]+", item) if tok}
                    if names:
                        groups.append(names)
        return groups

    def _is_async(self, dom_a: str, dom_b: str) -> bool:
        if not dom_a or not dom_b or dom_a == dom_b:
            return False
        if self._clock_group_sets:
            for group in self._clock_group_sets:
                if dom_a in group and dom_b in group:
                    return False
        return True

    # ---- attribute helpers ---------------------------------------------------
    def _is_async_reg(self, sym) -> bool:
        key = self.runner._symbol_key(sym)
        if key in self.attr_cache:
            return self.attr_cache[key]
        result = False
        try:
            attrs = list(self.runner.comp.getAttributes(sym))
        except Exception:
            attrs = []
        for attr in attrs:
            if str(getattr(attr, "name", "")).strip().upper() != "ASYNC_REG":
                continue
            value = getattr(attr, "value", None)
            text = ""
            try:
                text = str(value.convertToStr() or "")
            except Exception:
                text = ""
            stripped = text.strip()
            if stripped.upper() == "TRUE":
                result = True
                break
            if stripped.upper() == "FALSE":
                continue
            try:
                if int(value.convertToInt()) == 1 and not stripped.upper() == "FALSE":
                    result = True
                    break
            except Exception:
                pass
            raw_text = str(value).lower()
            if "46414c5345" in raw_text:  # ASCII "FALSE"
                continue
            if stripped and stripped.upper() not in ("FALSE",):
                result = True
                break
        if not result:
            loc = self.runner._loc_of_symbol(sym)
            if loc is not None:
                path, line, _col = loc
                try:
                    lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
                except OSError:
                    lines = []
                decl_idx = line - 1
                if 0 <= decl_idx < len(lines):
                    decl_code = lines[decl_idx].split("//", 1)[0]
                    if _ASYNC_REG_LINE_RE.search(decl_code):
                        result = True
                    else:
                        idx = decl_idx - 1
                        steps = 0
                        while idx >= 0 and steps < 4:
                            code_part = lines[idx].split("//", 1)[0].strip()
                            if ";" in code_part:
                                break
                            if _ASYNC_REG_LINE_RE.search(code_part):
                                result = True
                                break
                            if not code_part or (
                                code_part.startswith("(*") and code_part.endswith("*)")
                            ):
                                idx -= 1
                                steps += 1
                                continue
                            break
        self.attr_cache[key] = result
        return result

    # ---- instance topology ---------------------------------------------------
    def _collect_instances(self):
        try:
            root = self.runner.comp.getRoot()
        except Exception:
            return
        nodes = []
        try:
            root.visit(lambda n: nodes.append(n))
        except Exception:
            return
        seen_inst = set()
        for node in nodes:
            if _type_name(node) != "InstanceSymbol":
                continue
            key = id(node)
            if key in seen_inst:
                continue
            seen_inst.add(key)
            body = getattr(node, "body", None)
            if body is None:
                continue
            child_path = str(getattr(body, "hierarchicalPath", ""))
            if child_path not in self.body_key_set:
                continue
            if "." not in child_path:
                continue
            parent_path = child_path.rsplit(".", 1)[0]
            parent_key = self.body_path_to_key.get(parent_path.lower())
            if parent_key is None:
                continue
            self.children_by_parent.setdefault(parent_key, []).append(node)

    def _body_ports(self, body_key):
        ports = []
        for node in self.runner.body_nodes.get(body_key, []):
            if _type_name(node) != "PortSymbol":
                continue
            internal = getattr(node, "internalSymbol", None)
            ikey = (
                self.runner._symbol_key(internal)
                if internal is not None
                else f"{body_key}.port:{getattr(node, 'name', '')}"
            )
            direction = str(getattr(node, "direction", "")).split(".")[-1]
            ports.append({
                "symbol": node,
                "name": getattr(node, "name", ""),
                "key": ikey,
                "direction": direction,
            })
        return ports

    # ---- block / event analysis ---------------------------------------------
    def _block_nodes_of(self, block):
        return self.runner._block_nodes(block)

    def _event_signals(self, block):
        # pyslang 12.3.0 wraps multi-edge sensitivity in EventListControl, but a
        # single-edge always_ff @(posedge i_clk) contains a direct
        # SignalEventControl node. Support both shapes without double counting.
        events = []
        seen = set()

        def add_event(event):
            if event is None or id(event) in seen:
                return
            if _type_name(event) != "SignalEventControl":
                return
            seen.add(id(event))
            expr = getattr(event, "expr", None)
            sym = _base_named_symbol(expr)
            if sym is None:
                return
            events.append((sym, str(getattr(event, "edge", "")).split(".")[-1]))

        for node in self._block_nodes_of(block):
            tname = _type_name(node)
            if tname == "EventListControl":
                for event in (getattr(node, "events", []) or []):
                    add_event(event)
            elif tname == "SignalEventControl":
                add_event(node)
        return events

    def _clock_and_reset(self, block):
        events = self._event_signals(block)
        if not events:
            return None, None, None
        reset_sym = None
        for sym, _edge in events:
            if _is_reset_name(getattr(sym, "name", "")):
                reset_sym = sym
                break
        if reset_sym is None and len(events) >= 2:
            event_keys = {self.runner._symbol_key(sym) for sym, _edge in events}
            for node in self._block_nodes_of(block):
                if _type_name(node) != "ConditionalStatement":
                    continue
                for item in (getattr(node, "conditions", []) or []):
                    for sym, _node in self.runner._all_named_symbols(getattr(item, "expr", None)):
                        if self.runner._symbol_key(sym) in event_keys:
                            reset_sym = sym
                            break
                    if reset_sym is not None:
                        break
                if reset_sym is not None:
                    break
        clock_sym = None
        for sym, edge in events:
            if reset_sym is not None and self.runner._symbol_key(sym) == self.runner._symbol_key(reset_sym):
                continue
            if edge in ("PosEdge", "NegEdge"):
                clock_sym = sym
                break
        if clock_sym is None and events:
            clock_sym = events[0][0] if (
                reset_sym is None
                or self.runner._symbol_key(events[0][0]) != self.runner._symbol_key(reset_sym)
            ) else None
        return clock_sym, reset_sym, events

    def _collect_block_assignments(self, block):
        out = []
        for node in self._block_nodes_of(block):
            if _type_name(node) != "AssignmentExpression":
                continue
            lhs_syms = self.runner._lhs_symbols(getattr(node, "left", None))
            if not lhs_syms:
                continue
            rhs = getattr(node, "right", None)
            reads = []
            for sym, _n in self.runner._all_named_symbols(rhs):
                if _type_name(sym) == "ParameterSymbol":
                    continue
                reads.append(sym)
            out.append({
                "node": node,
                "lhs": lhs_syms,
                "rhs": rhs,
                "reads": reads,
                "loc": self.runner._node_location(node),
                "const_rhs": self.runner._constant_int_of(rhs) is not None,
            })
        return out

    # ---- domain propagation ------------------------------------------------
    def _domains_of_symbol(self, body_key, sym):
        key = self.runner._symbol_key(sym)
        domains = set()
        if isinstance(sym, str):
            key = sym
        body_map = self.sym_domains.setdefault(body_key, {})
        if key in body_map:
            domains |= body_map[key]
        # Child inherited port domains may be stored globally by body key lookup.
        for other_body, port_map in self.inherited_ports.items():
            if key in port_map:
                domains |= port_map[key]
        return domains

    def _get_domains(self, body_key, key):
        domains = set(self.sym_domains.setdefault(body_key, {}).get(key, set()))
        if key in self.inherited_ports.get(body_key, {}):
            domains |= self.inherited_ports[body_key][key]
        return domains

    def _set_domains(self, body_key, key, domains):
        if not domains:
            return
        self.sym_domains.setdefault(body_key, {}).setdefault(key, set()).update(domains)

    def _comb_roots(self, body_key):
        roots = []
        for node in self.runner.body_nodes.get(body_key, []):
            name = _type_name(node)
            if name == "ContinuousAssignSymbol":
                roots.append(node)
            elif name == "ProceduralBlockSymbol":
                kind = str(getattr(node, "procedureKind", "")).split(".")[-1]
                if kind != "AlwaysFF":
                    try:
                        if self.runner._is_combinational_proc(node):
                            roots.append(node)
                    except Exception:
                        pass
        return roots

    def _propagate_comb_domains(self, body_key):
        roots = self._comb_roots(body_key)
        if not roots:
            return
        for _ in range(8):
            changed = False
            for root in roots:
                for node in self._block_nodes_of(root):
                    if _type_name(node) != "AssignmentExpression":
                        continue
                    lhs_syms = self.runner._lhs_symbols(getattr(node, "left", None))
                    if not lhs_syms:
                        continue
                    domains = set()
                    for sym, _n in self.runner._all_named_symbols(getattr(node, "right", None)):
                        domains |= self._get_domains(body_key, self.runner._symbol_key(sym))
                    if not domains:
                        continue
                    for lhs in lhs_syms:
                        key = self.runner._symbol_key(lhs)
                        before = set(self._get_domains(body_key, key))
                        self._set_domains(body_key, key, domains)
                        if not domains.issubset(before):
                            changed = True
            if not changed:
                break

    def _propagate_xpm_safe(self):
        if not self.xpm_safe:
            return
        for _ in range(8):
            changed = False
            for body_key in self.all_body_keys:
                for root in self._comb_roots(body_key):
                    for node in self._block_nodes_of(root):
                        if _type_name(node) != "AssignmentExpression":
                            continue
                        lhs_syms = self.runner._lhs_symbols(getattr(node, "left", None))
                        if not lhs_syms:
                            continue
                        reads = [
                            self.runner._symbol_key(sym)
                            for sym, _n in self.runner._all_named_symbols(getattr(node, "right", None))
                            if _type_name(sym) != "ParameterSymbol"
                        ]
                        if not reads:
                            continue
                        if all(k in self.xpm_safe for k in reads):
                            for lhs in lhs_syms:
                                lkey = self.runner._symbol_key(lhs)
                                if lkey not in self.xpm_safe:
                                    self.xpm_safe.add(lkey)
                                    changed = True
            if not changed:
                break

    def _is_xpm_instance(self, inst) -> bool:
        body = getattr(inst, "body", None)
        module_name = ""
        if body is not None:
            module_name = str(getattr(body, "name", "")).strip().lower()
            if not module_name:
                decl = getattr(body, "declaringDefinition", None) or getattr(body, "definition", None)
                module_name = str(getattr(decl, "name", "")).strip().lower()
        if module_name.startswith(_XPM_CDC_PREFIXES):
            return True
        if module_name in _XPM_FIFO_NAMES:
            return True
        return False

    # ---- main analysis -------------------------------------------------------
    def run(self):
        if self.runner.quick:
            return
        self._collect_instances()
        bodies_sorted = sorted(
            self.all_body_keys, key=lambda key: (str(key).count("."), str(key))
        )
        # Pre-register ASYNC_REG symbols in all bodies (M19a can run standalone).
        for body_key in bodies_ordered_safe(self, bodies_sorted):
            for node in self.runner.body_nodes.get(body_key, []):
                if _type_name(node) not in ("VariableSymbol", "NetSymbol", "PortSymbol"):
                    continue
                if not self._is_async_reg(node):
                    continue
                key = self.runner._symbol_key(node)
                ct = self.runner._canonical_type(node)
                width = int(getattr(ct, "bitWidth", 0) or 0)
                self.async_reg_symbols[key] = {
                    "symbol": node,
                    "key": key,
                    "name": getattr(node, "name", ""),
                    "width": width,
                    "loc": self.runner._loc_of_symbol(node),
                    "body_key": body_key,
                }

        for body_key in bodies_sorted:
            self._analyze_body_topdown(body_key)
        self._propagate_xpm_safe()
        self.shift_sync = self._detect_shift_reg_syncs()

        # ---- M19(a): multi-bit ASYNC_REG vectors ------------------------------
        for key, info in self.async_reg_symbols.items():
            if key in self.shift_sync:
                continue
            name = info.get("name", "")
            if info.get("width", 0) > 1 and not _GRAY_RE.search(str(name)):
                loc = info.get("loc")
                if loc is not None:
                    self.runner._add(
                        "M19a",
                        loc,
                        f"多比特信号 '{name}'（位宽 {info['width']}）带 ASYNC_REG 属性；"
                        "ASYNC_REG 只能用于单比特同步链，多比特总线应改用 Gray 码或 XPM CDC/FIFO。",
                    )

        # M19b CDC-10 still applies to the 1-bit shift-in source of a valid
        # multi-stage shift-register synchronizer.
        for key, sinfo in self.shift_sync.items():
            if sinfo.get("plain"):
                continue
            loc = sinfo.get("loc")
            if loc is None:
                continue
            self.runner._add(
                "M19b",
                loc,
                f"组合逻辑直接驱动 ASYNC_REG 移位同步器 '{sinfo.get('name', key)}' 首级（CDC-10）；"
                "同步器首级前不允许插入组合逻辑，请先寄存源信号或改为 XPM CDC。",
            )

        # Build sync chains from ASYNC_REG registers.
        chains = self._build_sync_chains()
        safe_chain_keys = set(self.shift_sync.keys())
        for chain in chains:
            if chain["valid_chain"]:
                safe_chain_keys.update(chain["members"])

        # ---- M19(b) & M19(c) --------------------------------------------------
        self._rule_m19_sync_structure(chains)

        # ---- M18 + M20 --------------------------------------------------------
        self._analyze_crossings(chains, safe_chain_keys)

    def _analyze_body_topdown(self, body_key):
        ports = self._body_ports(body_key)
        port_eval = []
        for port in ports:
            key = port["key"]
            domains = self._get_domains(body_key, key)
            if not domains and port["name"] in self.manifest_clocks:
                domains = {port["name"]}
                self._set_domains(body_key, key, domains)
            port_eval.append((port, domains))

        # AlwaysFF blocks: clock domain and reset info
        for node in self.runner.body_nodes.get(body_key, []):
            if _type_name(node) != "ProceduralBlockSymbol":
                continue
            kind = str(getattr(node, "procedureKind", "")).split(".")[-1]
            if kind != "AlwaysFF":
                continue
            clock_sym, reset_sym, events = self._clock_and_reset(node)
            clock_key = self.runner._symbol_key(clock_sym) if clock_sym is not None else None
            clock_name = getattr(clock_sym, "name", "") if clock_sym is not None else ""
            domain = None
            if clock_key is not None:
                candidates = self._get_domains(body_key, clock_key)
                if not candidates:
                    if clock_name in self.manifest_clocks:
                        candidates = {clock_name}
                    elif clock_name:
                        candidates = {clock_name}
                if candidates:
                    domain = sorted(candidates)[0]
                    self._set_domains(body_key, clock_key, {domain})
            reset_key = self.runner._symbol_key(reset_sym) if reset_sym is not None else None
            reset_name = getattr(reset_sym, "name", "") if reset_sym is not None else None
            assignments = self._collect_block_assignments(node)
            block_rec = {
                "body_key": body_key,
                "block": node,
                "clock_key": clock_key,
                "clock_name": clock_name,
                "domain": domain,
                "reset_key": reset_key,
                "reset_name": reset_name,
                "assignments": assignments,
            }
            self.block_records.append(block_rec)
            if domain is None:
                continue
            for assign in assignments:
                for lhs in assign["lhs"]:
                    lkey = self.runner._symbol_key(lhs)
                    if _type_name(lhs) == "ParameterSymbol":
                        continue
                    self._set_domains(body_key, lkey, {domain})
                    self.reg_info.setdefault(lkey, {
                        "symbol": lhs,
                        "key": lkey,
                        "name": getattr(lhs, "name", ""),
                        "domain": domain,
                        "reset_key": reset_key,
                        "reset_name": reset_name,
                        "body_key": body_key,
                        "type": self.runner._canonical_type(lhs),
                        "loc": self.runner._loc_of_symbol(lhs),
                        "assignments": [],
                    })
                    # Prefer the most specific reset info if multiple blocks drive same reg.
                    if self.reg_info[lkey].get("reset_key") is None and reset_key is not None:
                        self.reg_info[lkey]["reset_key"] = reset_key
                        self.reg_info[lkey]["reset_name"] = reset_name
                    self.reg_info[lkey]["assignments"].append(assign)

        self._propagate_comb_domains(body_key)

        # Propagate to child instances via PortConnections.
        if body_key in self.children_by_parent:
            for inst in self.children_by_parent.get(body_key, []):
                child_body = getattr(inst, "body", None)
                child_path = str(getattr(child_body, "hierarchicalPath", ""))
                child_key = self.body_path_to_key.get(child_path.lower())
                if child_key is None:
                    continue
                child_ports = {p["name"]: p for p in self._body_ports(child_key)}
                is_xpm = self._is_xpm_instance(inst)
                try:
                    connections = list(getattr(inst, "portConnections", []) or [])
                except Exception:
                    connections = []
                for pc in connections:
                    port = getattr(pc, "port", None)
                    expr = getattr(pc, "expression", None)
                    if port is None:
                        continue
                    pname = getattr(port, "name", "")
                    direction = str(getattr(port, "direction", "")).split(".")[-1]
                    parent_syms = [
                        self.runner._symbol_key(sym)
                        for sym, _n in self.runner._all_named_symbols(expr)
                    ]
                    child_port = child_ports.get(pname)
                    child_pkey = child_port["key"] if child_port else None
                    if direction in ("In", "InOut") and child_pkey is not None:
                        domains = set()
                        for sym_key in parent_syms:
                            domains |= self._get_domains(body_key, sym_key)
                        if domains:
                            self.inherited_ports.setdefault(child_key, {}).setdefault(
                                child_pkey, set()
                            ).update(domains)
                    if is_xpm and direction in ("Out", "InOut"):
                        for sym_key in parent_syms:
                            self.xpm_safe.add(sym_key)

    # ---- sync chains ---------------------------------------------------------
    def _async_reg_sources(self, reg_key):
        info = self.reg_info.get(reg_key)
        sources = set()
        plain = True
        assignment = None
        if not info:
            return sources, True, None
        candidates = []
        for assign in info.get("assignments", []):
            if assign.get("const_rhs"):
                continue
            candidates.append(assign)
        if not candidates:
            return sources, True, None
        assignment = candidates[-1]
        rhs = assignment.get("rhs")
        plain = self._rhs_is_plain_wire(rhs)
        for sym in assignment.get("reads", []):
            key = self.runner._symbol_key(sym)
            if info.get("reset_key") is not None and key == info.get("reset_key"):
                continue
            sources.add(key)
        return sources, plain, assignment

    def _rhs_is_plain_wire(self, expr) -> bool:
        if expr is None:
            return True
        name = _type_name(expr)
        if name == "ConversionExpression":
            return self._rhs_is_plain_wire(getattr(expr, "operand", None))
        if name == "NamedValueExpression":
            sym = getattr(expr, "symbol", None)
            return _type_name(sym) != "ParameterSymbol" or True
        if name in ("IntegerLiteral", "UnbasedUnsizedIntegerLiteral"):
            return True
        if name == "ElementSelectExpression":
            base = getattr(expr, "value", None)
            selector = getattr(expr, "selector", None)
            return self._rhs_is_plain_wire(base) and self._is_static_select(selector)
        if name == "RangeSelectExpression":
            return (
                self._rhs_is_plain_wire(getattr(expr, "value", None))
                and self._is_static_select(getattr(expr, "left", None))
                and self._is_static_select(getattr(expr, "right", None))
            )
        if name == "ConcatenationExpression":
            return all(
                self._rhs_is_plain_wire(op)
                for op in (getattr(expr, "operands", []) or [])
            )
        if name == "MemberAccessExpression":
            return self._rhs_is_plain_wire(getattr(expr, "value", None))
        # Any arithmetic / selection / call expression is combinational logic.
        return False

    def _is_static_select(self, expr) -> bool:
        if expr is None:
            return True
        if _type_name(expr) in ("IntegerLiteral", "UnbasedUnsizedIntegerLiteral"):
            return True
        try:
            if self.runner._constant_int_of(expr) is not None:
                return True
        except Exception:
            pass
        if _type_name(expr) == "NamedValueExpression":
            sym = getattr(expr, "symbol", None)
            return _type_name(sym) == "ParameterSymbol"
        return False

    # ---- 2/3/4-bit shift-register synchronizers (UG901 ASYNC_REG style) -----
    def _unwrap_expr(self, node):
        steps = 0
        while node is not None and _type_name(node) == "ConversionExpression" and steps < 32:
            node = getattr(node, "operand", None)
            steps += 1
        return node

    def _expr_width(self, expr):
        t = getattr(expr, "type", None)
        return int(getattr(t, "bitWidth", 0) or 0)

    def _const_index(self, expr):
        if expr is None:
            return None
        try:
            value = self.runner._constant_int_of(expr)
        except Exception:
            value = None
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _self_select_valid(self, node, key):
        core = self._unwrap_expr(node)
        if core is None:
            return False
        name = _type_name(core)
        if name not in ("ElementSelectExpression", "RangeSelectExpression"):
            return False
        base = self._unwrap_expr(getattr(core, "value", None))
        if _type_name(base) != "NamedValueExpression":
            return False
        sym = getattr(base, "symbol", None)
        if sym is None or self.runner._symbol_key(sym) != key:
            return False
        if name == "ElementSelectExpression":
            if self._const_index(getattr(core, "selector", None)) is None:
                return False
        else:
            if self._const_index(getattr(core, "left", None)) is None:
                return False
            if self._const_index(getattr(core, "right", None)) is None:
                return False
        for sym2, _n in self.runner._all_named_symbols(core):
            if self.runner._symbol_key(sym2) != key:
                return False
        return True

    def _element_index_of(self, expr, key):
        core = self._unwrap_expr(expr)
        if core is None or _type_name(core) != "ElementSelectExpression":
            return None
        base = self._unwrap_expr(getattr(core, "value", None))
        if _type_name(base) != "NamedValueExpression":
            return None
        sym = getattr(base, "symbol", None)
        if sym is None or self.runner._symbol_key(sym) != key:
            return None
        selector = getattr(core, "selector", None)
        idx = self._const_index(selector)
        if idx is None:
            return None
        for sym2, _n in self.runner._all_named_symbols(selector):
            if _type_name(sym2) != "ParameterSymbol":
                return None
        return idx

    def _shift_concat_info(self, key, assignments, width):
        for assign in assignments:
            if assign.get("const_rhs"):
                continue
            rhs = self._unwrap_expr(assign.get("rhs"))
            if _type_name(rhs) != "ConcatenationExpression":
                continue
            operands = list(getattr(rhs, "operands", []) or [])
            if len(operands) < 2:
                continue
            self_ops = []
            ext_ops = []
            for op in operands:
                core = self._unwrap_expr(op)
                syms = [
                    self.runner._symbol_key(s)
                    for s, _n in self.runner._all_named_symbols(core)
                ]
                if key in syms:
                    self_ops.append(core)
                else:
                    ext_ops.append(core)
            if len(ext_ops) != 1 or not self_ops:
                continue
            if not all(self._self_select_valid(op, key) for op in self_ops):
                continue
            if sum(self._expr_width(op) for op in self_ops) != width - 1:
                continue
            ext_core = ext_ops[0]
            if self._expr_width(ext_core) != 1:
                continue
            ext_syms = [
                self.runner._symbol_key(s)
                for s, _n in self.runner._all_named_symbols(ext_core)
            ]
            if key in ext_syms:
                continue
            return {
                "pattern": "concat",
                "source_expr": ext_core,
                "source_keys": set(ext_syms),
                "plain": self._rhs_is_plain_wire(ext_core),
                "loc": assign.get("loc")
                or self.runner._node_location(assign.get("node")),
            }
        return None

    def _shift_element_info(self, key, assignments, width):
        elems = {}
        for assign in assignments:
            if assign.get("const_rhs"):
                continue
            node = assign.get("node")
            lhs = getattr(node, "left", None) if node is not None else None
            idx = self._element_index_of(lhs, key)
            if idx is None or idx < 0 or idx >= width:
                continue
            elems[idx] = assign
        if len(elems) != width:
            return None
        for source_idx in (0, width - 1):
            source_assign = elems.get(source_idx)
            if source_assign is None:
                continue
            rhs = self._unwrap_expr(source_assign.get("rhs"))
            syms = [
                self.runner._symbol_key(s)
                for s, _n in self.runner._all_named_symbols(rhs)
            ]
            if key in syms:
                continue
            if self._expr_width(rhs) != 1:
                continue
            step = 1 if source_idx == 0 else -1
            ok = True
            for idx in range(width):
                if idx == source_idx:
                    continue
                prev = idx - step
                if prev < 0 or prev >= width:
                    ok = False
                    break
                other = elems.get(idx)
                if other is None:
                    ok = False
                    break
                other_rhs = self._unwrap_expr(other.get("rhs"))
                if self._element_index_of(other_rhs, key) != prev:
                    ok = False
                    break
            if not ok:
                continue
            return {
                "pattern": "element",
                "source_expr": rhs,
                "source_keys": set(syms),
                "plain": self._rhs_is_plain_wire(rhs),
                "loc": source_assign.get("loc")
                or self.runner._node_location(source_assign.get("node")),
            }
        return None

    def _detect_shift_reg_syncs(self):
        shift = {}
        for key, info in self.async_reg_symbols.items():
            width = int(info.get("width", 0) or 0)
            if width < 2 or width > 4:
                continue
            reg = self.reg_info.get(key)
            if not reg:
                continue
            assignments = list(reg.get("assignments", []))
            result = self._shift_concat_info(key, assignments, width)
            if result is None:
                result = self._shift_element_info(key, assignments, width)
            if result is None:
                continue
            result["width"] = width
            result["head"] = key
            result["name"] = info.get("name", "")
            shift[key] = result
        return shift

    def _build_sync_chains(self):
        head_map = {}
        for key, info in self.async_reg_symbols.items():
            if key in self.shift_sync:
                continue
            if key not in self.reg_info:
                continue
            sources, _plain, _assign = self._async_reg_sources(key)
            is_continuation = any(
                src in self.async_reg_symbols for src in sources
            )
            head_map[key] = {
                "head": key,
                "members": [key],
                "sources": sources,
                "continuation": is_continuation,
                "domain": info_domain(info, self.reg_info.get(key)),
                "loc": (self.reg_info.get(key, {}).get("assignments") or [{}])[-1].get("loc") if self.reg_info.get(key) else info.get("loc"),
            }
        # Map consumers to build chains starting at heads.
        consumer_map = {}
        for key, entry in head_map.items():
            info = self.reg_info.get(key)
            if not info:
                continue
            sources, _plain, _assign = self._async_reg_sources(key)
            for src in sources:
                if src in self.async_reg_symbols:
                    consumer_map.setdefault(src, []).append(key)
        chains = []
        visited = set()
        for key, entry in head_map.items():
            if entry["continuation"] or key in visited:
                continue
            members = []
            queue = [key]
            while queue:
                cur = queue.pop(0)
                if cur in members:
                    continue
                members.append(cur)
                visited.add(cur)
                for nxt in consumer_map.get(cur, []):
                    if nxt not in members:
                        queue.append(nxt)
            valid = len(members) >= 2 and all(
                self.async_reg_symbols.get(m, {}).get("width", 1) == 1 for m in members
            )
            chains.append({
                "head": key,
                "members": members,
                "sources": entry["sources"],
                "domain": entry["domain"],
                "valid_chain": valid,
                "loc": entry["loc"],
                "head_info": self.async_reg_symbols.get(key, {}),
            })
        return chains

    # ---- M19 structure rules ------------------------------------------------
    def _rule_m19_sync_structure(self, chains):
        # (b) combinational logic feeding directly into first ASYNC_REG stage
        for chain in chains:
            head = chain["head"]
            _sources, plain, assignment = self._async_reg_sources(head)
            head_name = self.async_reg_symbols.get(head, {}).get("name", head)
            loc = None
            if assignment is not None:
                loc = assignment.get("loc")
            if loc is None:
                loc = self.async_reg_symbols.get(head, {}).get("loc")
            if not plain and loc is not None:
                self.runner._add(
                    "M19b",
                    loc,
                    f"组合逻辑直接驱动 ASYNC_REG 同步链首级 '{head_name}'（CDC-10）；"
                    "同步器首级前不允许插入组合逻辑，请先寄存源信号或改为 XPM CDC。",
                )
        # (c) single source-domain FF fanning out to >=2 chains in same dest domain
        by_source = {}
        for chain in chains:
            head = chain["head"]
            dest_domain = chain.get("domain")
            if dest_domain is None:
                continue
            sources, _plain, assignment = self._async_reg_sources(head)
            for src in sources:
                src_info = self.reg_info.get(src)
                if src_info is None:
                    continue
                src_domain = src_info.get("domain")
                if not src_domain or not self._is_async(src_domain, dest_domain):
                    continue
                by_source.setdefault((src, dest_domain), []).append((chain, src, src_domain))
        reported = set()
        for (src, dest_domain), items in by_source.items():
            if len(items) < 2 or (src, dest_domain) in reported:
                continue
            reported.add((src, dest_domain))
            src_info = self.reg_info.get(src, {})
            first_chain = items[0][0]
            loc = first_chain.get("loc") or src_info.get("loc")
            if loc is None:
                continue
            heads = ", ".join(
                str(self.async_reg_symbols.get(c["head"], {}).get("name", c["head"]))
                for c, _s, _d in items
            )
            self.runner._add(
                "M19c",
                loc,
                f"源时钟域寄存器 '{src_info.get('name', src)}' 扇出到同一目的时钟域 "
                f"'{dest_domain}' 的 {len(items)} 条 ASYNC_REG 同步链（{heads}，CDC-11）；"
                "请合并同步链或使用单一同步器后本地分发。",
            )

    # ---- M18 / M20 crossing analysis ---------------------------------------
    def _analyze_crossings(self, chains, safe_chain_keys):
        domains = set(self.manifest_clocks)
        for block in self.block_records:
            if block.get("domain"):
                domains.add(block["domain"])
        for body_map in self.sym_domains.values():
            for ds in body_map.values():
                domains |= ds
        async_pairs = False
        domain_list = sorted(domains)
        for i in range(len(domain_list)):
            for j in range(i + 1, len(domain_list)):
                if self._is_async(domain_list[i], domain_list[j]):
                    async_pairs = True
                    break
            if async_pairs:
                break
        run_m18 = len(domain_list) >= 2 and async_pairs

        safe_sources = set(self.xpm_safe) | set(safe_chain_keys)
        reported_m18 = set()
        reported_m20 = set()
        for block in self.block_records:
            dest_domain = block.get("domain")
            if not dest_domain:
                continue
            reset_key = block.get("reset_key")
            reset_name = block.get("reset_name")
            for assign in block.get("assignments", []):
                lhs_list = assign.get("lhs") or []
                if not lhs_list:
                    continue
                dest_syms = [self.runner._symbol_key(s) for s in lhs_list]
                for read_sym in assign.get("reads", []):
                    src_key = self.runner._symbol_key(read_sym)
                    src_info = self.reg_info.get(src_key)
                    src_domains = self._get_domains(block["body_key"], src_key)
                    if not src_domains:
                        continue
                    # ---------------- M18 ----------------
                    if run_m18 and dest_syms:
                        dest_is_safe_chain = any(k in safe_chain_keys for k in dest_syms)
                        if not dest_is_safe_chain:
                            crossing_domain = None
                            for sd in src_domains:
                                if self._is_async(sd, dest_domain):
                                    crossing_domain = sd
                                    break
                            if crossing_domain is not None:
                                # Skip crossing if source goes through XPM macro or safe sync boundary.
                                source_safe = src_key in self.xpm_safe or src_key in safe_sources
                                if not source_safe:
                                    dest_names = ",".join(
                                        str(getattr(s, "name", "")) for s in lhs_list
                                    )
                                    key = (tuple(dest_syms), src_key)
                                    if key not in reported_m18:
                                        reported_m18.add(key)
                                        loc = assign.get("loc")
                                        if loc is not None:
                                            self.runner._add(
                                                "M18",
                                                loc,
                                                f"信号从异步时钟域 '{crossing_domain}' 跨入 "
                                                f"'{dest_domain}' 寄存器 '{dest_names}'，"
                                                "未经过 XPM CDC/FIFO 宏或 >=2 级单比特 ASYNC_REG 同步链；"
                                                "请插入 XPM CDC/FIFO 或两级同步器。",
                                            )
                    # ---------------- M20 ----------------
                    if src_info is None:
                        continue
                    src_reset_key = src_info.get("reset_key")
                    src_reset_name = src_info.get("reset_name")
                    if src_reset_key is None and src_reset_name is None:
                        continue
                    # Same reset domain -> not RDC
                    same_reset = False
                    if reset_key is not None and src_reset_key is not None:
                        if reset_key == src_reset_key:
                            same_reset = True
                    if reset_name and src_reset_name and _norm_name(reset_name) == _norm_name(src_reset_name):
                        same_reset = True
                    if same_reset:
                        continue
                    # Skip synchronizer / XPM boundaries.
                    if any(k in safe_chain_keys or k in self.async_reg_symbols for k in dest_syms):
                        continue
                    if src_key in self.xpm_safe:
                        continue
                    if not dest_syms:
                        continue
                    dest_key = dest_syms[0]
                    pair = (dest_key, src_key)
                    if pair in reported_m20:
                        continue
                    reported_m20.add(pair)
                    loc = assign.get("loc") or src_info.get("loc")
                    if loc is None:
                        continue
                    dest_info = self.reg_info.get(dest_key, {})
                    dest_type = dest_info.get("type")
                    is_enum = _type_name(dest_type) == "EnumType"
                    dest_name = dest_info.get("name") or ",".join(
                        str(getattr(s, "name", "")) for s in lhs_list
                    )
                    src_name = src_info.get("name", src_key)
                    reset_desc = (
                        f"无异步复位" if reset_key is None and not reset_name
                        else f"复位 '{reset_name or reset_key}'"
                    )
                    reason = (
                        f"复位域交叉（RDC）：源寄存器 '{src_name}' 由异步复位 "
                        f"'{src_reset_name or src_reset_key}' 驱动，却驱动目的寄存器 "
                        f"'{dest_name}'（{reset_desc}）；请统一复位域或插入复位同步/隔离。"
                    )
                    if is_enum:
                        self.runner._add("M20", loc, reason)
                    else:
                        self.runner._add(
                            "M20", loc, reason, warning_level="info", status="review"
                        )


def info_domain(async_info, reg_info):
    if reg_info and reg_info.get("domain"):
        return reg_info["domain"]
    return None


def bodies_ordered_safe(analyzer, bodies_sorted):
    return bodies_sorted


def run(runner):
    CdcRdcAnalyzer(runner).run()
