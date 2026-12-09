#!/usr/bin/env python3
"""Create an independent FPGA module and register it in the subsystem README."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory


SKILL = Path(__file__).resolve().parents[1]
TEMPLATES = SKILL / "assets/templates"
SKILL_DIRS = (".dsh/skills", ".agents/skills", "skills", ".codex/skills", ".claude/skills")
IDENTIFIER = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
WINDOWS_DEVICE = r"con|prn|aux|nul|com[1-9]|lpt[1-9]"
# Lowercase SystemVerilog keywords are reserved for the unescaped module name.
SV_KEYWORDS = frozenset("""
accept_on alias always always_comb always_ff always_latch and assert assign assume automatic
before begin bind bins binsof bit break buf bufif0 bufif1 byte case casex casez cell chandle
checker class clocking cmos config const constraint context continue cover covergroup coverpoint
cross deassign default defparam design disable dist do edge else end endcase endchecker endclass
endclocking endconfig endfunction endgenerate endgroup endinterface endmodule endpackage
endprimitive endprogram endproperty endsequence endspecify endtable endtask enum event eventually
expect export extends extern final first_match for force foreach forever fork forkjoin function
generate genvar global highz0 highz1 if iff ifnone ignore_bins illegal_bins implements implies
import incdir include initial inout input inside instance int integer interconnect intersect
interface join join_any join_none large let liblist library local localparam logic longint
macromodule matches medium modport module nand negedge nettype new nexttime nmos nor
noshowcancelled not notif0 notif1 null or output package packed parameter pmos posedge primitive
priority program property protected pull0 pull1 pulldown pullup pulmos pure rand randc randcase
randsequence rcmos real realtime ref reg reject_on release repeat restrict return rnmos rpmos
rtran rtranif0 rtranif1 s_always s_eventually s_nexttime s_until s_until_with scalared sequence
shortint shortreal showcancelled signed small soft solve specify specparam static string strong
strong0 strong1 struct super supply0 supply1 sync_accept_on sync_reject_on table tagged task
this throughout time timeprecision timeunit tran tranif0 tranif1 tri tri0 tri1 triand trior trireg
type typedef union unique unique0 unsigned until until_with untyped use uwire var vectored
virtual void wait wait_order wand weak weak0 weak1 while wildcard wire with within wor xnor xor
""".split())


@dataclass(frozen=True)
class Domain:
    index: int
    clock: str
    period: str

    @property
    def names(self):
        suffix = "" if self.index == 1 else f"_{self.index}"
        return {
            "i_clk": self.clock,
            "i_rst_n": f"i_rst{suffix}_n",
            "i_en": f"i_en{suffix}",
            "i_data": f"i_data{suffix}",
            "o_data": f"o_data{suffix}",
            "data_d": f"data{suffix}_d",
        }

    @property
    def time_literal(self):
        return f"{self.period}ns" if "." in self.period else f"{self.period}.0ns"


@dataclass(frozen=True)
class Profile:
    rtl_module: str
    ports: tuple
    functionality: str
    protocol: str
    parameters: str
    checks: str
    coverage: str


DATA_WIDTH = "`DATA_W` 为正整数，默认 32，单位为比特。"
PROFILES = {
    "register": Profile(
        "rtl_register_template",
        (("i_en", "输入", "1", "采样使能"),
         ("i_data", "输入", "`DATA_W`", "待采样数据"),
         ("o_data", "输出", "`DATA_W`", "寄存器当前值")),
        "骨架示例提供正沿使能数据寄存器。各域同步复位时清零；使能有效时采样输入；未使能时保持。复位优先于使能。",
        "示例使用简单的使能采样接口。",
        DATA_WIDTH,
        "按各域检查复位优先、使能采样、未使能保持和超时",
        "为各时钟域采样复位、采样和保持的功能覆盖 bin",
    ),
    "fsm": Profile(
        "rtl_fsm_template",
        (("i_start", "输入", "1", "空闲时启动请求"),
         ("i_complete", "输入", "1", "运行时完成请求"),
         ("o_busy", "输出", "1", "运行状态"),
         ("o_done", "输出", "1", "完成脉冲")),
        "三状态控制器在空闲时接受启动，在运行中等待完成。同步复位优先返回空闲。",
        "空闲态采样 `i_start` 后进入运行态。运行态采样 `i_complete` 后进入完成态。"
        "完成态置位 `o_done` 一个周期，随后返回空闲，该采样沿忽略启动请求。未使用的已知编码在 RTL 中返回空闲。",
        "此模块无参数。",
        "检查启动、忙态保持、完成脉冲、完成周期忽略启动、复位中断和超时",
        "采样启动、忙态保持、完成、返回空闲和复位场景的功能覆盖 bin",
    ),
    "axis": Profile(
        "rtl_axis_datapath_template",
        (("s_axis_tvalid", "输入", "1", "输入事务有效"),
         ("s_axis_tready", "输出", "1", "允许接收输入"),
         ("s_axis_tdata", "输入", "`DATA_W`", "输入载荷"),
         ("s_axis_tlast", "输入", "1", "输入末拍标志"),
         ("m_axis_tvalid", "输出", "1", "输出事务有效"),
         ("m_axis_tready", "输入", "1", "下游允许接收"),
         ("m_axis_tdata", "输出", "`DATA_W`", "输出载荷"),
         ("m_axis_tlast", "输出", "1", "输出末拍标志")),
        "单时钟 AXIS 单级弹性流水，每拍可同时送出旧事务和装入新事务。同步复位清空有效标志。",
        "在复位释放后，事务由正沿上的 TVALID 和 TREADY 同时有效判定。"
        "输出停顿时保持 TVALID、TDATA 和 TLAST。无效输出的载荷未定义。"
        "TREADY 具有组合反向路径。接口包含 TDATA、TLAST、TVALID 和 TREADY。",
        DATA_WIDTH,
        "检查单拍接收、反压保持、同时收发、排空、占用中复位和超时",
        "采样接收、停顿、同时收发、排空和复位场景的功能覆盖 bin",
    ),
}


def find_rtl_template(profile, subsystem, override):
    subpath = Path("assets/templates") / f"{profile.rtl_module}.sv"
    if override is not None:
        path = override.expanduser() / subpath
        if not path.is_file():
            raise ValueError(f"--rtl-rules-dir does not contain {path}")
        return path

    roots = [SKILL.parent / "fpga-rtl-rules"]
    for project in (subsystem, Path.cwd()):
        for parent in (project, *project.parents):
            roots.extend(parent / directory / "fpga-rtl-rules" for directory in SKILL_DIRS)
    for key in ("DSH_HOME", "DSH_AGENTS_HOME", "CODEX_HOME"):
        if home := os.environ.get(key):
            roots.append(Path(home).expanduser() / "skills/fpga-rtl-rules")
    roots.extend(Path.home() / directory / "fpga-rtl-rules" for directory in SKILL_DIRS)
    for root in dict.fromkeys(roots):
        if (root / subpath).is_file():
            return root / subpath
    raise ValueError(f"Cannot find {subpath.name}; install fpga-rtl-rules or supply --rtl-rules-dir")


def parse_domain(index, raw):
    clock, _, period = raw.partition("=")
    if not re.fullmatch("i_" + IDENTIFIER, clock):
        raise ValueError(f"Invalid input clock port in {raw!r}; expected i_name=PERIOD_NS")
    if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,3})?", period) or Decimal(period) <= 0:
        raise ValueError(f"Invalid period in {raw!r}; expected a positive ns value with at most 3 decimal places")
    return Domain(index, clock, format(Decimal(period).normalize(), "f"))


def expand_domains(template, domains):
    blocks = []
    for domain in domains:
        names = domain.names
        block = re.sub(r"\b(i_clk|i_rst_n|i_en|i_data|o_data|data_d)\b",
                       lambda match: names[match[0]], template)
        if len(domains) > 1:
            block = re.sub(
                r"^(\s*// [A-Z]{2,10}: )",
                rf"\1第{domain.index}时钟域：",
                block,
                count=1,
                flags=re.MULTILINE,
            )
        blocks.append(block)
    return blocks


def render_rtl(name, domains, template, rtl_template):
    text = rtl_template.read_text(encoding="utf-8")
    current_date = date.today().isoformat()
    fields = {
        "File Name    ": f"{name}.sv",
        "Module Name  ": name,
        "Created Date ": current_date,
        "Updated Date ": current_date,
    }
    for label, value in fields.items():
        text = re.sub(rf"^// {label}:.*$", f"// {label}: {value}".ljust(84) + "//",
                      text, count=1, flags=re.MULTILINE)

    rtl_module = PROFILES[template].rtl_module
    text, count = re.subn(rf"^module\s+{rtl_module}\b", f"module {name}", text,
                          count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"{rtl_template} is missing the expected module {rtl_module}")
    if template != "register":
        return re.sub(r"\bi_clk\b", domains[0].clock, text)

    if len(domains) > 1:
        text = text.replace(
            "// 复位清零；使能时在时钟正沿采样输入；未使能时保持输出。",
            "// 各时钟域独立在正沿清零或采样，未使能时保持输出。",
        )

    ports_start = text.index("// RST: 时钟与异步低有效复位")
    ports_end = text.index("\n    );", ports_start)
    ports = ",\n\n".join(expand_domains(text[ports_start:ports_end], domains))
    text = text[:ports_start] + ports + text[ports_end:]
    for heading in (
        "// DATA: 内部数据与使能寄存信号",
        "// IO: 输出端口直连",
        "// CTRL: 使能与数据采样寄存器",
    ):
        start = text.index(heading)
        end = text.index("\n\n//====", start)
        text = text[:start] + "\n\n".join(expand_domains(text[start:end], domains)) + text[end:]
    return text


def bench_domain(domain):
    signals = [f"    bit {domain.clock} = 0;"]
    inputs = tuple(domain.names[key] for key in ("i_rst_n", "i_en", "i_data"))
    for port in inputs:
        width = "[DATA_W-1:0] " if port == domain.names["i_data"] else ""
        signals.append(f"    logic {width}{port} = '0;")
    signals.append(f"    wire [DATA_W-1:0] {domain.names['o_data']};")
    signals.append(f"    always #({domain.time_literal} / 2.0) {domain.clock} = ~{domain.clock};")
    connections = [f"        .{port}({port})" for port in (domain.clock, *inputs, domain.names["o_data"])]
    task = (TEMPLATES / "verif/domain_task.inc").read_text(encoding="utf-8")
    task_values = {key.upper(): value for key, value in domain.names.items()}
    task_values["INDEX"] = str(domain.index)
    return "\n".join(signals), connections, substitute(task, task_values).rstrip()


def substitute(source, values):
    return re.sub(r"@@([A-Z0-9_]+)@@", lambda match: values[match[1]], source)


def register_bench_values(domains):
    rendered_domains = [bench_domain(domain) for domain in domains]
    return {
        "TB_SIGNALS": "\n\n".join(signals for signals, _, _ in rendered_domains),
        "TB_CONNECTIONS": ",\n".join(
            connection for _, connections, _ in rendered_domains for connection in connections
        ),
        "TB_TASKS": "\n\n".join(task for _, _, task in rendered_domains),
        "TB_FORK": "\n".join(f"            exercise_domain_{d.index}();" for d in domains),
        "TB_COV_DECLARATIONS": "\n".join(
            f"    domain_coverage cov_{d.index} = new;" for d in domains
        ),
        "TB_COV_CHECKS": "\n".join(
            f"        if (cov_{d.index}.get_inst_coverage() != 100.0)\n"
            f'            $fatal(1, "Domain {d.index} smoke bins incomplete");'
            for d in domains
        ),
    }


def render_templates(name, domains, part, template, rtl_template):
    profile = PROFILES[template]
    rtl_ports = []
    for domain in domains:
        names = domain.names
        ports = (("i_clk", "输入", "1", f"第 {domain.index} 域正沿时钟"),
                 ("i_rst_n", "输入", "1", "同步低有效复位"), *profile.ports)
        rtl_ports.extend(f"| `{names.get(port, port)}` | {direction} | {width} | {description} |"
                         for port, direction, width, description in ports)
    part_val = part or "xc7a100tfgg484-2"
    clock_lines = [
        "create_clock -name {clock} -period {period} [get_ports {{{clock}}}]".format(
            clock=d.clock, period=d.period,
        ) for d in domains
    ]
    if len(domains) > 1:
        clock_lines.append("# 多时钟域请按实际时钟关系显式补充时钟组或伪路径约束（切勿对同步分频时钟盲目设为异步）。")
    values = {
        "MODULE": name,
        "DATE": date.today().isoformat(),
        "PART": part_val,
        "PART_OR_DEFAULT": part_val,
        "PART_DOC": f"`{part_val}`" if part else f"`{part_val}`（默认，可用 `-Part` 覆盖）",
        "FUNCTIONALITY": profile.functionality,
        "PROTOCOL": profile.protocol,
        "PARAMETERS": profile.parameters,
        "VERIF_CHECKS": profile.checks,
        "VERIF_COVERAGE": profile.coverage,
        "DOMAIN_DOC": (
            "示例各域独立工作。实现目标功能时据实际需求登记时钟关系和跨域传输。"
            if template == "register" else "示例为单时钟域。"
        ),
        "DOMAIN_ROWS": "\n".join(
            f"| {d.index} | `{d.clock}` | {d.period} | `{d.names['i_rst_n']}` |"
            for d in domains
        ),
        "PORT_ROWS": "\n".join(rtl_ports),
        "CLOCK_PERIODS": json.dumps({domain.clock: domain.period for domain in domains}),
        "CLOCKS": " ".join(domain.clock for domain in domains),
        "CLOCK_CONSTRAINTS": "\n".join(clock_lines),
        "TB_TIMEOUT": f"{max(Decimal(d.period) for d in domains) * (8 if template == 'register' else 16):f}ns",
        "CDC_DOC": (
            "\n多时钟 CDC 报告使用本次综合检查点，从模块根目录运行以下命令。\n\n"
            "```powershell\nvivado -mode batch -source synth/report_cdc.tcl\n```\n\n"
            "报告输出为 `synth/reports/cdc.rpt`。核对时钟和覆盖范围，再登记 CDC 结论。\n"
            if len(domains) > 1 else ""
        ),
    }
    if template == "register":
        values.update(register_bench_values(domains))
    else:
        values.update(I_CLK=domains[0].clock, TB_PERIOD=domains[0].time_literal)

    files = {Path("rtl") / f"{name}.sv": render_rtl(name, domains, template, rtl_template)}
    for keep_dir in ("verif/cases", "verif/models", "verif/scripts", "verif/vectors", "synth/reports"):
        files[Path(keep_dir) / ".gitkeep"] = ""
    for source in sorted(TEMPLATES.rglob("*.tmpl")):
        rel_parts = source.relative_to(TEMPLATES).parts
        if rel_parts[0] == "board":
            continue
        if len(domains) == 1 and source.name == "report_cdc.tcl.tmpl":
            continue
        file = source.relative_to(TEMPLATES).as_posix().removesuffix(".tmpl")
        file = Path(substitute(file, values))
        if template != "register" and source.name == "@@MODULE@@_tb_common.svh.tmpl":
            source = source.with_name(f"{template}_tb.inc")
        files[file] = substitute(source.read_text(encoding="utf-8"), values)
    return files


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


README_START = "<!-- fpga-workbench:modules -->"
README_END = "<!-- /fpga-workbench:modules -->"


def readme_with_entry(original, name):
    text = original.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    if re.search(
        rf"(?im)(?:\]\((?:\./)?{name}(?:/spec/spec\.md|/)?\)|^\s*\|\s*`{name}`\s*\|)", text
    ):
        return original
    entry = f"- [`{name}`]({name}/spec/spec.md)"
    if README_START not in text and README_END not in text:
        padding = newline if text.endswith(newline) else newline * 2
        text += (padding if text else "# 子系统" + newline * 2)
        text += newline.join(("## 新增标准模块", "", README_START, entry, README_END, ""))
    elif (text.count(README_START) == text.count(README_END) == 1
          and text.index(README_START) < text.index(README_END)):
        text = text.replace(README_END, entry + newline + README_END)
    else:
        raise ValueError("README.md has an invalid FPGA workbench module list")
    encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    return text.encode(encoding)


def create_module(subsystem, name, files):
    lock = subsystem / ".fpga-workbench-scaffold.lock"
    lock.mkdir()
    try:
        module = subsystem / name
        if module.exists() or linked(module):
            raise FileExistsError(f"Module path already exists: {module}")
        readme = subsystem / "README.md"
        if linked(readme) or (readme.exists() and not readme.is_file()):
            raise ValueError("README.md must be a regular file")
        readme_exists = readme.is_file()
        original = readme.read_bytes() if readme_exists else b""
        updated = readme_with_entry(original, name)
        with TemporaryDirectory(prefix=".fpga-workbench-", dir=subsystem) as temporary:
            staging = Path(temporary)
            payload = staging / "module"
            for file, content in files.items():
                destination = payload / file
                destination.parent.mkdir(parents=True, exist_ok=True)
                enc = "utf-8-sig" if destination.suffix.lower() == ".ps1" else "utf-8"
                destination.write_bytes(content.encode(enc))
            proposed_readme = staging / "README.md"
            if updated != original:
                proposed_readme.write_bytes(updated)
            with ExitStack() as rollback:
                module.mkdir()
                rollback.callback(module.rmdir)
                for source in sorted(payload.iterdir()):
                    destination = module / source.name
                    source.rename(destination)
                    rollback.callback(destination.rename, source)
                if updated != original:
                    if (linked(readme) or readme.exists() != readme_exists
                        or (readme_exists and readme.read_bytes() != original)):
                        raise ValueError("README.md changed during generation; retry with the current file")
                    os.replace(proposed_readme, readme)
                rollback.pop_all()
        return module
    finally:
        lock.rmdir()


def create_subsystem(subsystem: Path):
    if subsystem.exists() and any(subsystem.iterdir()):
        if (subsystem / ".fpga-workbench.json").exists():
            raise FileExistsError(f"Subsystem already initialized: {subsystem}")
    subsystem.mkdir(parents=True, exist_ok=True)
    for sub in ("ref", "scripts"):
        (subsystem / sub).mkdir(exist_ok=True)
        keep = subsystem / sub / ".gitkeep"
        if not any((subsystem / sub).iterdir()):
            keep.write_text("", encoding="utf-8")
    name = subsystem.name
    prefix = re.sub(r"[^a-z0-9]", "", name.lower())[:6] or "sub"
    marker = {
        "kind": "subsystem",
        "name": name,
        "prefix": prefix,
        "handoff": "HANDOFF.md",
        "modules": [],
        "board_projects": [],
    }
    (subsystem / ".fpga-workbench.json").write_text(json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readme = subsystem / "README.md"
    if not readme.exists():
        readme.write_text(f"# {name} FPGA 子系统总览\n\n## 模块清单\n\n{README_START}\n{README_END}\n", encoding="utf-8")
    handoff = subsystem / "HANDOFF.md"
    if not handoff.exists():
        handoff.write_text(f"# {name} 工程交接\n\n- **更新日期**：{date.today().isoformat()}\n", encoding="utf-8")
    return subsystem


def create_board_prj(subsystem: Path, name: str, part: str | None):
    board = subsystem / name
    if board.exists() or linked(board):
        raise FileExistsError(f"Board project path already exists: {board}")
    part_val = part or "xc7a100tfgg484-2"
    top_name = f"{name}_top"
    for d in ("rtl", "rtl/board", "xdc", "prj", "verif/cases", "verif/models", "verif/host", "doc/reports", "ref", "bit"):
        (board / d).mkdir(parents=True, exist_ok=True)
    for keep_dir in ("rtl", "rtl/board", "xdc", "ref", "bit", "verif/cases", "verif/models", "verif/host", "doc/reports"):
        (board / keep_dir / ".gitkeep").write_text("", encoding="utf-8")
    marker = {
        "kind": "board_prj",
        "top": top_name,
        "part": part_val,
        "spec": "README.md",
    }
    (board / ".fpga-workbench.json").write_text(json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (board / "README.md").write_text(
        f"# {name} — 板级参考工程\n\n"
        f"- **综合顶层**：`{top_name}` ｜ **目标器件**：`{part_val}`\n\n"
        "## 1. 功能框架与工程组成\n\n"
        "```mermaid\nflowchart LR\n"
        f"    IO[\"板级外设 / PHY\"] <--> TOP[\"{top_name}\"] <--> APP[\"核心 IP 与业务从机\"]\n"
        "```\n\n"
        "## 2. 常用命令\n\n"
        "```powershell\n"
        "pwsh -NoProfile -File verif/run_all.ps1\n"
        "pwsh -NoProfile -File prj/run_vivado.ps1 -Step create\n"
        "```\n\n"
        "## 3. 修订历史\n\n"
        "| 版本 | 日期 | 变更摘要 |\n"
        "| --- | --- | --- |\n"
        f"| v1.0 | {date.today().isoformat()} | 初版板级工程建立 |\n",
        encoding="utf-8",
    )
    board_values = {"BOARD": name, "TOP": top_name, "PART": part_val}
    board_tpls = {
        "prj/rtl_sources.tcl": TEMPLATES / "board/prj/rtl_sources.tcl.tmpl",
        "prj/create_project.tcl": TEMPLATES / "board/prj/create_project.tcl.tmpl",
        "prj/build_bit.tcl": TEMPLATES / "board/prj/build_bit.tcl.tmpl",
        "prj/run_board_synth.tcl": TEMPLATES / "board/prj/run_board_synth.tcl.tmpl",
        "prj/run_vivado.ps1": TEMPLATES / "board/prj/run_vivado.ps1.tmpl",
        "verif/run.do": TEMPLATES / "board/verif/run.do.tmpl",
        "verif/run_all.ps1": TEMPLATES / "board/verif/run_all.ps1.tmpl",
    }
    for rel_dst, tpl_path in board_tpls.items():
        dst = board / rel_dst
        enc = "utf-8-sig" if dst.suffix.lower() == ".ps1" else "utf-8"
        dst.write_text(
            substitute(tpl_path.read_text(encoding="utf-8"), board_values),
            encoding=enc,
            newline="\n",
        )
    (board / "doc/impl.md").write_text(
        f"# {name} — 板级综合与实现基线\n\n"
        f"- **结论**：未运行 ｜ **日期**：- ｜ **工具**：Vivado ｜ `rtl_sha256: 000000000000`\n"
        f"- **器件**：`{part_val}` ｜ **顶层**：`{top_name}` ｜ **主时钟**：按约束\n\n"
        "## 1. 复现命令\n\n"
        "```powershell\n"
        "pwsh -NoProfile -File prj/run_vivado.ps1 -Step create\n"
        "pwsh -NoProfile -File prj/run_vivado.ps1 -Step bit\n"
        "```\n\n"
        "## 2. 资源与布线后时序汇总\n\n"
        "| 类别 | 指标 | 实测值 | 原始报告 |\n"
        "| --- | --- | --- | --- |\n"
        "| 资源 | LUT / FF / Latch / BRAM / DSP | 未运行 | - |\n"
        "| 时序 | WNS / TNS / WHS / THS / WPWS | 未运行 | - |\n"
        "| 检查 | DRC (Error / Critical / Warning) / 时钟交互 / check_timing | 未运行 | - |\n\n"
        "## 3. 交付产物\n\n"
        f"- 比特流：`bit/{top_name}.bit`\n"
        f"- 调试探针：`bit/{top_name}.ltx`\n",
        encoding="utf-8",
    )
    (board / "doc/board_bringup.md").write_text(
        f"# {name} — 上板指南与实测基线\n\n"
        "## 1. 硬件连接与烧录步骤\n\n待补充。\n\n"
        "## 2. 上板测试脚本与实测基线\n\n"
        "- 上位机脚本入口：`verif/host/`\n\n"
        "| 测试项 | 结论 | 关键实测指标 | 日期 | 对应比特流 |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| 基础连通 / 回环 | 未运行 | - | - | - |\n\n"
        "## 3. 接口与配置注意事项\n\n待补充。\n",
        encoding="utf-8",
    )
    (board / "doc/pitfalls.md").write_text(f"# {name} — 踩坑与防复发备忘\n\n", encoding="utf-8")
    (board / "verif/verif.md").write_text(
        f"# {name} — 板级联合验证报告\n\n- **结论**：未运行\n\n"
        "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n## 4. 关键验证场景\n\n"
        "## 5. 验证边界与未覆盖项\n\n- 本模板联合仿真默认仅编译纯 RTL 核心（不含板级 IP 封装壳），板级引脚与外设行为以实现报告及上板实测为准。\n",
        encoding="utf-8",
    )
    return board


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("module", "subsystem", "board"), default="module",
                        help="Target structure kind (default: module)")
    parser.add_argument("--subsystem", required=True, type=Path, help="Subsystem directory")
    parser.add_argument("--name", help="New lower_snake_case SystemVerilog module or board project name")
    parser.add_argument("--clock", action="append", metavar="PORT=PERIOD_NS",
                        help="Input clock and period in ns; repeat for each independent domain (module only)")
    parser.add_argument("--part", help="Vivado part string; may also be supplied at synthesis time")
    parser.add_argument("--template", choices=PROFILES, default="register",
                        help="RTL and testbench template (default: register)")
    parser.add_argument("--rtl-rules-dir", type=Path,
                        help="fpga-rtl-rules skill directory containing assets/templates")
    args = parser.parse_args()
    try:
        if args.kind == "subsystem":
            if linked(args.subsystem):
                raise ValueError("--subsystem cannot be a symlink or junction")
            created = create_subsystem(args.subsystem.resolve() if args.subsystem.exists() else args.subsystem)
            print(created)
            return
        if not args.name:
            raise ValueError("--name is required for --kind module or board")
        if (not re.fullmatch(IDENTIFIER, args.name) or args.name in SV_KEYWORDS
            or re.fullmatch(WINDOWS_DEVICE, args.name) or len(args.name) > 64):
            raise ValueError("Module name must be a lower_snake_case identifier of at most 64 characters")
        if args.part is not None and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]*", args.part):
            raise ValueError("Invalid Vivado part string")
        if not args.subsystem.is_dir() or linked(args.subsystem):
            raise ValueError("--subsystem must be an existing directory")
        subsystem = args.subsystem.resolve()
        sub_marker = subsystem / ".fpga-workbench.json"
        if sub_marker.exists():
            try:
                sub_data = json.loads(sub_marker.read_text(encoding="utf-8-sig"))
                if sub_data.get("kind") != "subsystem":
                    raise ValueError("--subsystem must refer to a subsystem, outside any module")
            except ValueError:
                raise
        if args.kind == "board":
            created = create_board_prj(subsystem, args.name, args.part)
            print(created)
            return
        if not args.clock:
            raise ValueError("--clock is required for --kind module")
        domains = [parse_domain(index, raw) for index, raw in enumerate(args.clock, 1)]
        profile = PROFILES[args.template]
        if args.template != "register" and len(domains) != 1:
            raise ValueError(f"The {args.template} template requires exactly one --clock")
        if args.template == "register":
            all_ports = [port for domain in domains for port in domain.names.values()]
        else:
            all_ports = [domains[0].clock, "i_rst_n", *(port for port, *_ in profile.ports)]
        if len(set(all_ports)) != len(all_ports):
            raise ValueError("Clock port names must be distinct from each other and the generated signal names")
        rtl_template = find_rtl_template(profile, subsystem, args.rtl_rules_dir)
        files = render_templates(args.name, domains, args.part, args.template, rtl_template)
        module = create_module(subsystem, args.name, files)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(module)


if __name__ == "__main__":
    main()
