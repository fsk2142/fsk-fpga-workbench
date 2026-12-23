# 可选语义静态检查（M01–M14，pyslang 12.3+）

本页描述 `skills/fpga-rtl-rules/tools/semantic_lint/` 下的可选语义检查引擎。它默认不参与 `core`/`habits` 门禁，`format_tidy/fpga_rtl_format_check/` 与默认 `fsk_wb.py doctor` 均不导入 `pyslang`。启用前请确认 Python ≥ 3.11 且安装 `pyslang >= 12.3`。

## 1. 命令与退出码

```text
python -B "<skill>/scripts/fsk_wb.py" check --profile semantic --json --root "<project>" "<module_dir_or_file>"
python -B "<skill>/scripts/fsk_wb.py" doctor --semantic --json "<subsystem_or_module>"
```

`fsk_wb.py check --profile semantic` 在路由到语义引擎前剥离 `--profile semantic`，不会改动 `core`/`habits`/`full` 的检查器选择。也可以直接调用 `tools/semantic_lint/semantic_lint.py`，支持 `--root`、`--json`、`--no-amd-stubs`、`--part`。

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
| M06 | `serious` | Slang `seq-no-match` / `logical-op-parentheses` + 启动选项探针 | 永假 SVA 序列、逻辑运算优先级歧义、选项注册失效（记为 `unavailable`） | [rtl-review.md](rtl-review.md) | 可豁免 |
| M07 | `serious` | AST (`always_ff`) | 按复位极性识别的复位分支直接清零未打包存储阵列（名称以 `rst`/`reset`/`areset` 等结尾（可带前缀如 `i_rst_n`）才视为复位；`rst_cnt` 等以 `rst` 开头的普通计数信号不会误判） | [amd-resources.md](amd-resources.md) | 可豁免 |
| M08 | `serious` | AST (`always_ff` + `negedge` 异步复位) | 乘法结果驱动同时在该复位分支被复位的寄存器，7-Series/UltraScale+ 无法吸收 MREG/PREG；常量/2 的幂乘法跳过；仅显式 Versal 前缀白名单 `xcvc`/`xcvm`/`xcvp`/`xcvh`/`xcve`/`xcvr`/`xcvs`/`xqvc`/`xqvm`/`xqvp`/`xqvh`/`xqve`/`xqvr`/`xqvs` 跳过（`xcvu*`、`xczu*`、`xcku*`、`xcau*` 不免除） | [p04_dsp_pipe.md](patterns/p04_dsp_pipe.md) | 可豁免 |
| M09 | `serious` | Slang `AnalysisManager` 驱动分析 | 同一变量/net 多驱动或重叠位段驱动；按基础符号名去重 | [rtl-constructs.md](rules/rtl-constructs.md) | 可豁免 |
| M10 | `serious` | AST 组合依赖图 3 色 DFS | 模块内组合逻辑环路（忽略 `always_ff`；过程块按程序顺序处理并以同块已写忽略自反馈，排除 for 初始化/步进与循环局部变量；位切片前缀/移位链不误报；条件与 case 选择信号纳入依赖图） | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M11 | `serious` | AST 组合依赖图可达性 | AXI/AXIS `valid` 组合依赖 `ready`（含 `if (ready) valid = ...` 条件读） | [p02_skid_buffer.md](patterns/p02_skid_buffer.md) | 可豁免 |
| M12 | `serious` / `review` | AST 枚举 FSM 状态图 | 枚举状态从复位不可达或无任何转移（陷阱态）；精确追踪 `always_ff` 实际次态变量，`default:` 目标优先于 `case` 前置 `next_state = state;` 自保持继承，显式空分支与未列出状态的可达自保持终端态降级为 `review`（`warning_level="info"`） | [p06_stream_vs_axi_fsm.md](patterns/p06_stream_vs_axi_fsm.md) | 可豁免 |
| M13 | `review`（`warning_level="info"`） | AST (`always_comb` + `for`) | 循环体（含 `if`/`case` 条件与选择读）同时读写同一数组/向量，可能形成 O(N) 组合链；不导致门禁失败 | [p01_binary_tree.md](patterns/p01_binary_tree.md) | 可豁免 |
| M14 | `serious` | AST 参数求值 + Slang `range-width-oob` | `$clog2(...)` 结果为 `<= 0` 或非法/退化参数位宽 | [timing-and-architecture.md](timing-and-architecture.md) | 可豁免 |

豁免写法：在发现所在行或紧邻上方的连续 `//` 注释块写 `// WAIVE[M01]: 具体理由`。被豁免发现记录为 `status="waived"`，不触发失败；M05 不可豁免。`M12` 可达显式自保持终端态与 `M13` 记录为 `status="review"`、`warning_level="info"`，退出码仍为 `0`。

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
    "use_amd_stubs": true
  }
}
```

- `packages`/`sources`/`incdirs` 相对模块目录；`defines` 省略时默认 `["SYNTHESIS"]`；`top_params` 转为 `PARAM=VALUE` 传入 `paramOverrides`；`use_amd_stubs` 默认 `true`。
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

Antigravity 编辑后 hook 默认不执行语义检查；设置 `FSK_WB_HOOK_SEMANTIC=1` 且目标存在最近 `.fpga-workbench.json` 时，`post_edit_rtl_hook.py` 会以 8 秒超时调用本引擎，超时、OS 错误或退出码 `3` 时静默跳过；仅追加匹配目标文件的未豁免 `serious` 发现。
