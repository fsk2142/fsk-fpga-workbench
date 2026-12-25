# 可选语义静态检查（M01–M29，37 条原子规则，pyslang 12.3+）

本页描述 `skills/fpga-rtl-rules/tools/semantic_lint/` 下的可选语义检查引擎（覆盖 `M01`–`M29` 共 37 条原子规则）。它默认不参与 `core`/`habits` 门禁，`format_tidy/fpga_rtl_format_check/` 与默认 `fsk_wb.py doctor` 均不导入 `pyslang`。启用前请确认 Python ≥ 3.11 且安装 `pyslang >= 12.3`。

## 1. 命令与退出码

```text
python -B "<skill>/scripts/fsk_wb.py" check --profile semantic --json --root "<project>" "<module_dir_or_file>"
python -B "<skill>/scripts/fsk_wb.py" doctor --semantic --json "<subsystem_or_module>"
```

`fsk_wb.py check --profile semantic` 在路由到语义引擎前剥离 `--profile semantic`，不会改动 `core`/`habits`/`full` 的检查器选择。也可以直接调用 `tools/semantic_lint/semantic_lint.py`，支持 `--root`、`--json`、`--no-amd-stubs`、`--part`、`--quick`、`--sweep-params`、`--rules`。

- `--quick`：快速单轮模式，跳过 `M15`/`M16`/`M18`–`M20`/`M25` 与 `--sweep-params`（`M28`）等慢速扩展检查；编辑后 hook 默认使用该模式。
- `--sweep-params`：按需启用 `M28` 参数边界极值扫描（默认关闭），仅首轮编译 0 `M05` 且无 `unresolved` 时执行。
- `--rules M01,M15`：仅报告指定规则（逗号或空白分隔，`ALL`/`*` 表示全部；传 `M06`/`M17`/`M19`/`M23`/`M27`/`M29` 父组别名会自动展开为全部原子子规则）；也可在 `manifest.semantic.rules` 配置字符串列表或逗号分隔字符串，CLI `--rules` 优先于 manifest。非法规则 ID 记为 `unresolved`（退出码 `2`）。

| 退出码 | 状态 | 含义 |
| --- | --- | --- |
| `0` | `pass` | 无未豁免的 `serious` 发现，且不存在 `unresolved`/`unavailable` |
| `1` | `fail` | 存在至少 1 条未豁免的 `serious` 发现 |
| `2` | `unresolved` | 缺少模块/stub/依赖（`UnknownModule`）或 manifest 声明的依赖路径不存在 |
| `3` | `unavailable` | 无 `pyslang`、版本 < 12.3、Python < 3.11，或 M06 选项探针失败 |

JSON 报告包含 `tool`、`profile: "semantic"`、`status`、`availability`（含 `pyslang` 版本或 `null`）、`summary`、`unresolved`、`missing_modules`、`findings` 以及按 `fsk_wb check` 约定组织的 `files[].rules[].findings[]`。

## 2. 规则表

| ID | 级别 | 来源 | 捕获内容 | 模式卡 | 豁免策略 |
| --- | --- | --- | --- | --- | --- |
| M01 | `serious` | Slang `width-trunc` | 隐式位宽截断 | [p05_div_round_sat.md](patterns/p05_div_round_sat.md) | 可 `// WAIVE[M01]: 理由` |
| M02 | `serious` | Slang `sign-conversion` / `arith-op-mismatch` / `sign-compare` | 有符号/无符号混用 | [p05_div_round_sat.md](patterns/p05_div_round_sat.md) | 可豁免 |
| M03 | `serious` | Slang `port-width-trunc` / `port-width-expand` / `port-coercion` | 端口位宽截断、扩展或强制转换 | [p04_dsp_pipe.md](patterns/p04_dsp_pipe.md) | 可豁免 |
| M04 | `serious` | Slang `unconnected-input-port` / `empty-input-connection` / `empty-inout-connection` / `unconnected-inout-port` | 输入/双向端口未连接或空连接；输出端口显式空连接不告警（V21） | [p02_skid_buffer.md](patterns/p02_skid_buffer.md) | 可豁免 |
| M05 | `serious` | Slang `Error`/`UnknownModule` | 解析/展开错误；未知模块同时记为 `unresolved`（退出 2） | [authoring.md](authoring.md) | **不可豁免** |
| M06a | `serious` | Slang `seq-no-match` + 启动选项探针 | SVA 永假序列；选项注册失效记为 `unavailable` | [rtl-review.md](rtl-review.md) | 可豁免 |
| M06b | `serious` | Slang `logical-op-parentheses` | 逻辑运算符优先级歧义 | [rtl-review.md](rtl-review.md) | 可豁免 |
| M07 | `serious` | AST (`always_ff`) | 按复位极性识别的复位分支直接清零未打包存储阵列（名称以 `rst`/`reset`/`areset` 等结尾（可带前缀如 `i_rst_n`）才视为复位；`rst_cnt` 等以 `rst` 开头的普通计数信号不会误判） | [amd-resources.md](amd-resources.md) | 可豁免 |
| M08 | `serious` | AST (`always_ff` + `negedge` 异步复位) | 乘法结果驱动同时在该复位分支被复位的寄存器，7-Series/UltraScale+ 无法吸收 MREG/PREG；常量/2 的幂乘法跳过；仅显式 Versal 前缀白名单 `xcvc`/`xcvm`/`xcvp`/`xcvh`/`xcve`/`xcvr`/`xcvs`/`xqvc`/`xqvm`/`xqvp`/`xqvh`/`xqve`/`xqvr`/`xqvs` 跳过（`xcvu*`、`xczu*`、`xcku*`、`xcau*` 不免除） | [p04_dsp_pipe.md](patterns/p04_dsp_pipe.md) | 可豁免 |
| M09 | `serious` | Slang `AnalysisManager` 驱动分析 | 同一变量/net 多驱动或重叠位段驱动；按基础符号名去重 | [rtl-constructs.md](rules/rtl-constructs.md) | 可豁免 |
| M10 | `serious` | AST 组合依赖图 3 色 DFS | 模块内组合逻辑环路（忽略 `always_ff`；过程块按程序顺序处理并以同块已写忽略自反馈，排除 for 初始化/步进与循环局部变量；位切片前缀/移位链不误报；条件与 case 选择信号纳入依赖图） | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M11 | `serious` | AST 组合依赖图可达性 | AXI/AXIS `valid` 组合依赖 `ready`（含 `if (ready) valid = ...` 条件读） | [p02_skid_buffer.md](patterns/p02_skid_buffer.md) | 可豁免 |
| M12 | `serious` / `review` | AST 枚举 FSM 状态图 | 枚举状态从复位不可达或无任何转移（陷阱态）；精确追踪 `always_ff` 实际次态变量，`default:` 目标优先于 `case` 前置 `next_state = state;` 自保持继承，显式空分支与未列出状态的可达自保持终端态降级为 `review`（`warning_level="info"`） | [p06_stream_vs_axi_fsm.md](patterns/p06_stream_vs_axi_fsm.md) | 可豁免 |
| M13 | `serious` | AST (`always_comb` + `for`) | 循环体（含 `if`/`case` 条件与选择读）同时读写同一数组/向量，可能形成 O(N) 组合链 | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M14 | `serious` | AST 参数求值 + Slang `range-width-oob` | `$clog2(...)` 结果为 `<= 0` 或非法/退化参数位宽 | [timing-and-architecture.md](timing-and-architecture.md) | 可豁免 |
| M15 | `serious` / `review` | AST 加权组合深度 DAG（LUT6-eq） | 预综合组合逻辑深度 `D_max` 超过器件校准阈值：`> max(1.35×N_red, 22)` 为 `serious`；`> 1.10×N_green` 为 `review`（`warning_level="info"`）。并行树归约可通过，16 次串行 argmax 循环链会触发 | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M16 | `serious` | AST 输出端口组合锥 | 时序模块（含 `always_ff`）主输出端口的组合逻辑锥深度 `> 1.5` LUT6-eq，须在输出端寄存以切断跨模块组合路径 | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M17a | `serious` | AST (`VariableSymbol` + `ElementSelect`/`BinaryExpression`) | 非循环 32 位 `int`/`integer` 变量作为数组下标或比较器操作数 | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M17b | `serious` | AST (`BinaryExpression` shift) | `>= 64` 位向量配合 `>= 6` 位非常量动态移位（桶形移位器膨胀） | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M18 | `serious` | AST (`always_ff` 单边/多边时钟域传播) | 至少检测到 2 个异步时钟域时，跨域路径未经过 XPM CDC/FIFO 宏或 `>= 2` 级单比特 `ASYNC_REG` 同步链；单边 `always_ff @(posedge i_clk)` 与多边 `EventListControl` 均支持 | [cdc_rdc_xpm.md](profiles/cdc_rdc_xpm.md) | 可豁免 |
| M19a | `serious` | AST (`ASYNC_REG` 属性宽度检查) | 多比特宽总线违规标注 `ASYNC_REG`（非 Gray 指针命名，且非合法 2–4 位单比特移位同步器） | [cdc_rdc_xpm.md](profiles/cdc_rdc_xpm.md) | 可豁免 |
| M19b | `serious` | AST (`ASYNC_REG` 同步器首级前级检查) | 组合逻辑直接驱动 `ASYNC_REG` 同步链或移位同步器首级（CDC-10） | [cdc_rdc_xpm.md](profiles/cdc_rdc_xpm.md) | 可豁免 |
| M19c | `serious` | AST (`ASYNC_REG` 同源跨链扇出检查) | 同一源时钟域寄存器扇出到同一目的域的 `>= 2` 条 `ASYNC_REG` 同步链（CDC-11） | [cdc_rdc_xpm.md](profiles/cdc_rdc_xpm.md) | 可豁免 |
| M20 | `serious` / `review` | AST 复位域传播 | 异步复位源寄存器驱动无复位或不同异步复位的目标寄存器（RDC）；枚举 FSM 寄存器为 `serious`，普通数据寄存器为 `review`（`warning_level="info"`）；同步链/XPM 边界跳过 | [p11_multiclock_reset_seq_rdc.md](patterns/p11_multiclock_reset_seq_rdc.md) | 可豁免 |
| M21 | `serious` | AST (`always_ff` + `SignalEventControl`/`EventListControl`) | 异步复位敏感表中的复位信号由同模块组合表达式生成（如 `assign arst_n = i_rst_n & ~soft_clr;`），存在毛刺误复位风险；单纯线别名或输入端口直连不报 | [p11_multiclock_reset_seq_rdc.md](patterns/p11_multiclock_reset_seq_rdc.md) | 可豁免 |
| M22 | `serious` | Slang `AnalysisManager` `inferred-latch` | `always_comb` 过程赋值路径不完整被推断为锁存器（与 FSK `V10` 对齐，覆盖 `always_comb` 过程）；独立归类为 M22（不混入 M05） | [rtl-constructs.md](rules/rtl-constructs.md) | 可豁免 |
| M23a | `serious` | Slang `shift-count-overflow` | 移位量超过操作数位宽 | [p05_div_round_sat.md](patterns/p05_div_round_sat.md) | 可豁免 |
| M23b | `serious` | Slang `signed-logical-shift` | 有符号向量误用逻辑右移 `>>`（应改用算术右移 `>>>`） | [p05_div_round_sat.md](patterns/p05_div_round_sat.md) | 可豁免 |
| M23c | `serious` | AST 常量边界比较 | 无符号非恒定表达式与常量 `C < 0`、`C >= 2^W` 或 `0`/`2^W-1` 边界的恒真/恒假比较（编译期常量比较跳过） | [p05_div_round_sat.md](patterns/p05_div_round_sat.md) | 可豁免 |
| M24 | `serious` | AST (`ConcatenationExpression` / 右移左操作数) | 自定宽上下文进位丢失：拼接操作数或右移（`>>`/`>>>`）左操作数内的 `+`/`-` 按原始未扩展操作数最大位宽求值，进位被静默截断；上下文位宽已扩展（如 `(a + b) << 2` 赋给更宽目标）、左移与上下文定宽比较 `(a + b) == c` 不报 | [p05_div_round_sat.md](patterns/p05_div_round_sat.md) | 可豁免 |
| M25 | `serious` | AST (`ready`/`tready` 输出组合依赖锥) | 时序模块组合 `ready`/`tready` 输出未与模块显式复位输入门控，复位期间可能保持高电平；显式与复位信号门控或寄存输出即通过 | [p02_skid_buffer.md](patterns/p02_skid_buffer.md) | 可豁免 |
| M26 | `serious` | AST (`FixedSizeUnpackedArrayType` + 组合读) | 总容量 `>= 4096` bit（或深度 `>= 64` 且总容量 `>= 1024` bit）且未声明 `ram_style = "distributed"` 的未打包数组在组合上下文（连续赋值/`always_comb`/`always @*`）中异步读取 | [p03_bram_prefetch.md](patterns/p03_bram_prefetch.md) | 可豁免 |
| M27a | `serious` | AST (`InterfacePortSymbol`) | 接口端口未声明 modport | [rtl-constructs.md](rules/rtl-constructs.md) | 可豁免 |
| M27b | `serious` | AST (`HierarchicalValueExpression`) | 可综合 RTL 出现跨子实例层次引用（放行 modport 端口、结构体成员与 `pkg::sym`） | [rtl-constructs.md](rules/rtl-constructs.md) | 可豁免 |
| M28 | `serious` | AST + 多轮 `paramOverrides` 展开（仅 `--sweep-params`） | 对顶层 `DEPTH`/`N`/`NUM_*`/`LANES`/`CHANNELS`/`BANKS`/`WAYS`/`ENTRIES` 整数参数最多 4 个注入 `{1, 3}` 重新展开，捕获新触发的 `M14` 或展开错误并注明失败覆盖值 | [timing-and-architecture.md](timing-and-architecture.md) | 可豁免 |
| M29a | `serious` | AST (`PortSymbol`) | 内部子模块使用 `inout` 双向端口；有 `manifest.top` 时豁免该顶层，无 `manifest.top` 时仅当存在唯一根 `topInstances` 才豁免其定义；同时豁免最后 `rtl` 段紧邻 `arch/` 的路径与 `stubs/amd/` | [p17_io_debounce_obs.md](patterns/p17_io_debounce_obs.md) | 可豁免 |
| M29b | `serious` | AST (赋值/初值/Return RHS 子树字面量) | 内部子模块在连续赋值、过程赋值、`NetSymbol`/`VariableSymbol` 非空 `initializer` 及过程/函数 `ReturnStatement` 的 RHS 子树（含 `{N{1'bz}}`、`oe ? d : 'z`）出现三态 `z` 字面量（`countZs() > 0`，跳过 `==?`/`!=?`/`===`/`!==` 比较子树；顶层、`rtl/arch/` 与 `stubs/amd/` 豁免口径同 `M29a`） | [p17_io_debounce_obs.md](patterns/p17_io_debounce_obs.md) | 可豁免 |

豁免写法：在发现所在行、紧邻上方连续 `//` 注释块，或所属 `always*` / `generate` / `function` / `task` 块首及连续 `assign` 组正上方写 `// WAIVE[M01]: 具体理由`（推荐使用块首/组首独立行写法，与 `format_tidy` 的 `V7` 禁行尾注释完全兼容；拆分后的规则须写原子子规则 ID，如 `// WAIVE[M19b]:`、`// WAIVE[M29a]:`）。被豁免发现记录为 `status="waived"`，不触发失败；M05 不可豁免。`M12` 可达显式自保持终端态与 `M20`（普通数据寄存器 RDC）记录为 `status="review"`、`warning_level="info"`，退出码仍为 `0`。

## 3. 清单闭包与优先级

模块 manifest（`.fpga-workbench.json`）可选添加 `semantic` 字段；未声明时完全沿用既有 6 键脚手架结构。闭包解析严格遵循：

```text
manifest.semantic > manifest.deps 拓扑推导 > rtl/*.sv（及 .v）回退
```

`semantic` 轻量 schema（仅 Python 类型检查，不引入 `jsonschema`）：

```json
{
  "semantic": {
    "packages": ["rtl/pkg_a_pkg.sv"],
    "sources": ["rtl/top.sv", "rtl/core.sv"],
    "incdirs": ["rtl/inc"],
    "defines": ["SYNTHESIS", "SIMULATION"],
    "top_params": {"WIDTH": 16, "AW": "8"},
    "use_amd_stubs": true,
    "rules": ["M01", "M15"]
  }
}
```

- `packages`/`sources`/`incdirs` 相对模块目录；`defines` 省略时默认 `["SYNTHESIS"]`；`top_params` 转为 `PARAM=VALUE` 传入 `paramOverrides`；`use_amd_stubs` 默认 `true`；`rules` 可选，字符串列表或逗号分隔字符串，仅保留指定规则发现（省略表示全部 `M01`–`M29`）。
- `deps` 非空且无 `semantic` 时，递归解析每个依赖（相对模块目录），先收集 `<dep>/rtl/*_pkg.sv` 再收集 `<dep>/rtl/*.sv`（跳过 `arch/`、`_bak_`、`_archive`、`tb_*`、`*_tb.sv`、`*_stub.sv`）。依赖项先查 `mod_dir/dep`，未命中且为不含 `..` 的相对路径时再查同级 `mod_dir.parent/dep`（支持 `"c2d_pkg"` 这类同级模块裸名）；两处都不存在才记录 `unresolved`（退出 `2`），不会静默跳过。
- 模块 RTL 中 `import <pkg>::*` 引用的同级 `*_pkg/rtl/*_pkg.sv` 会自动补入闭包。
- 目标模块先编译 `rtl/*_pkg.sv`，再编译其余 `rtl/*.sv`/`rtl/*.v`。独立文件/目录模式在没有 manifest 时编译给定文件及同目录 `*_pkg.sv`。

## 4. 内置 AMD 桩与工具集成

`tools/semantic_lint/stubs/amd/` 提供按 Vivado 2025.2 官方 header 对齐参数/端口名与位宽的最小可展开黑盒桩（输入带默认值，桩文件本身的诊断全部过滤）：

- `xpm_cdc.sv`：`xpm_cdc_single`、`xpm_cdc_array_single`、`xpm_cdc_gray`、`xpm_cdc_handshake`、`xpm_cdc_pulse`、`xpm_cdc_async_rst`、`xpm_cdc_sync_rst`
- `xpm_fifo.sv`：`xpm_fifo_sync`、`xpm_fifo_async`、`xpm_fifo_axis`
- `xpm_memory.sv`：`xpm_memory_spram`、`xpm_memory_sdpram`、`xpm_memory_tdpram`、`xpm_memory_sprom`
- `unisim_prims.sv`：`BUFG`、`BUFGCE`、`BUFGCE_DIV`、`BUFGMUX`、`BUFGCTRL`、`BUFR`、`IBUF`、`OBUF`、`IOBUF`、`IBUFDS`、`OBUFDS`、`IDDR`、`ODDR`、`MMCME2_ADV`、`MMCME4_ADV`、`PLLE2_ADV`、`DSP48E1`、`DSP48E2`

扫描源码、`closure.incdirs` 下 `.svh`/`.vh`/`.sv` 以及源码与头文件中被 `include` 直接引用的头文件，只编译实际引用到的桩文件；`--no-amd-stubs` 可关闭。

`fsk_wb.py doctor --semantic` 为可选附加检查：发现按 `D8` 输出——`unavailable` 为 `WARN`（不报 ERROR、不假装通过），`unresolved` 为 `WARN`，未豁免 `serious` 为 `ERROR`，`review` 为 `INFO`。默认 `doctor` 与 `doctor --strict` 保持零依赖。

Antigravity 编辑后 hook 检测到本机已安装 `pyslang >= 12.3` 且目标存在最近 `.fpga-workbench.json` 时，**默认开启** 8 秒超时 `--quick` 语义检查（可设 `FSK_WB_HOOK_SEMANTIC=0` 关闭），超时、OS 错误或退出码 `3` 时静默跳过，并优先排在非机修排版前输出匹配目标文件的未豁免 `serious` 发现。

可选警告项 `inferred-latch`、`shift-count-overflow`、`signed-logical-shift` 与 `range-width-oob` 在运行时先通过 `findFromOptionName` 探测，仅在当前 pyslang 可识别时加入 `setWarningOptions`，避免未来版本选项改名导致启动失败。
