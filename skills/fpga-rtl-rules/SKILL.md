---
name: fpga-rtl-rules
description: "写 FPGA RTL、改 Verilog/SystemVerilog、整理 .sv/.v 格式、查代码规范时使用。按 FSK 规则检查静态源码；仿真和 Vivado 时序交给对应技能。"
---

# fpga-rtl-rules

提供 RTL 编写指导及用户要求的局部修改。只要求指导时不写回源码。依据当前工程与规格确认语言、接口、参数、时钟复位和握手契约；格式整理不改变这些契约。

## 必须遵守

- 若当前宿主未自动按 glob 注入插件根 `rules/*.md`，且同级插件根存在 [rtl-style.md](../../rules/rtl-style.md) 与 [rtl-hardware-guardrails.md](../../rules/rtl-hardware-guardrails.md) 时，触发本技能须先读取这两份红线，再按需查下方主题细则；若处于工程复制安装模式（无插件根 `rules/`），直接按下方路由表读取 `references/rules/naming.md` 与 `references/rtl-review.md`。
- 已有文件仅纳入顶部唯一 `Author : FSK` 的自有 RTL；不匹配、缺失及厂商/生成/历史文件记范围外，不改作者扩大范围。新文件采用 FSK 作者字段，其他元数据依项目事实。
- 同事务、同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据寄存器（`V9`）；固定宽度端口的常量复制先提取具名常量。
- 模块必须包含 `Interface` 段框（位于 `` `default_nettype none `` 空一行后、`module` 声明正上方）及体内固定十节，包保留十节，独立 SystemVerilog 接口使用六节。按规定顺序设置章节，空节写 `// None.`。固定列位、4 空格、128 显示列及中文功能注释均为硬性规定。
- 使用实际 HDL 方言；不把 SystemVerilog 语法加进 Verilog-2001。不伪造验证结果，`skipped/review/unresolved` 不算通过。

## 只读取当前任务需要的文件

不要预读整个 references 或递归输出所有规则。拆分只改变读取粒度，未加载规则不等于豁免；发现相关对象时再查对应细则。完整审查按主题分批记录已查和待查项。

| 当前任务 | 读取内容 |
| --- | --- |
| 新建模块或需要模板 | [编写要点与模板入口](references/authoring.md)，再读其中一个对应方言的模板 |
| 修改 always、复位或状态机 | [过程与复位（V9 等）](references/rules/rtl-constructs.md#v9-过程块复位策略隔离)，按相关规则小节阅读 |
| 修改端口连接或实例 | [连接表达式（V21 等）](references/rules/rtl-constructs.md#v21-端口连接表达式)，实例排版见同专题 |
| 排版、命名、注释或其他规则 | 在[主题导航](references/topics.md)按对象或规则 ID 定位，只读命中的主题 |
| 位宽、握手、CDC 等功能疑点 | [正确性审查](references/rtl-review.md)；需要外部验证时读[验证交接](references/verification-handoff.md) |
| 时序、流水切分、逻辑级数或微架构规格卡 | [时序与微架构设计指导](references/timing-and-architecture.md)（防组合逻辑爆炸、硬核流水退化与防震荡重构） |
| 已确认 AMD 目标，涉及专用资源 | [AMD 资源与原语](references/amd-resources.md)，按实际器件和工具版本核对；若宿主已挂载 `amd-doc-search` MCP，核查 XPM 参数、UG974/UG953 原语端口与具体 Vivado 报错码时优先检索官方原文 |
| 需要规则自检 | [核心检查和完整检查](references/format-tidy.md)，仅查文件卫生见[轻量检查](references/mechanical-checks.md) |
| 需要可选 pyslang 语义检查（M01–M29，37 条原子规则，需 pyslang 12.3+） | [语义检查](references/semantic-checks.md) |
| 范围、例外或检查报告有歧义 | [范围与结果约定](references/scope-and-results.md) |
| 排版/命名执行闭环与硬件防错红线 | [rtl-style.md](../../rules/rtl-style.md) 与 [rtl-hardware-guardrails.md](../../rules/rtl-hardware-guardrails.md)（完整插件仓有效；工程复制安装模式请直接看 [naming.md](references/rules/naming.md) 与 [rtl-review.md](references/rtl-review.md)） |

## 按模块画像动态加载（不要预读整个 patterns/ 目录）

> 命中某画像时，**仅按当前子功能按需读取 1–2 张最匹配的模式卡**，严禁一次性预读整行全部模式卡。

| 模块画像 | 触发特征 | 动态加载文件 |
| --- | --- | --- |
| `DATAPATH` | 高频算术、DSP、滤波、并行比较 | [p01_binary_tree.md](references/patterns/p01_binary_tree.md)、[p04_dsp_pipe.md](references/patterns/p04_dsp_pipe.md)、[p05_div_round_sat.md](references/patterns/p05_div_round_sat.md)、[p12_axis_gearbox_sparse_flush.md](references/patterns/p12_axis_gearbox_sparse_flush.md)、[p15_stream_parse_crc.md](references/patterns/p15_stream_parse_crc.md)、[p16_fixedpt_2d_pad.md](references/patterns/p16_fixedpt_2d_pad.md) |
| `BUS_PROTO` | AXI4/AXI-Lite/AXI-Stream 流控 | [p02_skid_buffer.md](references/patterns/p02_skid_buffer.md)、[p06_stream_vs_axi_fsm.md](references/patterns/p06_stream_vs_axi_fsm.md)、[p08_axi4_dma_4kb.md](references/patterns/p08_axi4_dma_4kb.md)、[p10_atomic_shadow_regs_cdc.md](references/patterns/p10_atomic_shadow_regs_cdc.md)、[p12_axis_gearbox_sparse_flush.md](references/patterns/p12_axis_gearbox_sparse_flush.md)、[p13_csr_regfile.md](references/patterns/p13_csr_regfile.md)、[p14_axis_arb_bcast.md](references/patterns/p14_axis_arb_bcast.md)、[p15_stream_parse_crc.md](references/patterns/p15_stream_parse_crc.md)、[p18_ddr_mig_axi4.md](references/patterns/p18_ddr_mig_axi4.md)、[p19_serial_periph_io.md](references/patterns/p19_serial_periph_io.md) |
| `CTRL_FSM` | 包解析、协议控制、多子 FSM 交互 | [p06_stream_vs_axi_fsm.md](references/patterns/p06_stream_vs_axi_fsm.md)、[p07_mem_banking_fanout.md](references/patterns/p07_mem_banking_fanout.md)、[p08_axi4_dma_4kb.md](references/patterns/p08_axi4_dma_4kb.md)、[p13_csr_regfile.md](references/patterns/p13_csr_regfile.md)、[p14_axis_arb_bcast.md](references/patterns/p14_axis_arb_bcast.md)、[p15_stream_parse_crc.md](references/patterns/p15_stream_parse_crc.md)、[p17_io_debounce_obs.md](references/patterns/p17_io_debounce_obs.md) |
| `MEM_FIFO` | BRAM/URAM/LUTRAM/行缓存/FIFO | [p03_bram_prefetch.md](references/patterns/p03_bram_prefetch.md)、[p07_mem_banking_fanout.md](references/patterns/p07_mem_banking_fanout.md)、[p16_fixedpt_2d_pad.md](references/patterns/p16_fixedpt_2d_pad.md)、[p18_ddr_mig_axi4.md](references/patterns/p18_ddr_mig_axi4.md) |
| `CDC_RDC` | 多时钟域、软硬混合复位、XPM | [cdc_rdc_xpm.md](references/profiles/cdc_rdc_xpm.md)、[p10_atomic_shadow_regs_cdc.md](references/patterns/p10_atomic_shadow_regs_cdc.md)、[p11_multiclock_reset_seq_rdc.md](references/patterns/p11_multiclock_reset_seq_rdc.md) |
| `SYS_INT` | 板级封装、IPI BD、SSI 多 SLR、Versal | [sys_ipi_ssi_versal.md](references/profiles/sys_ipi_ssi_versal.md)、[p09_src_sync_io_xdc.md](references/patterns/p09_src_sync_io_xdc.md)、[p11_multiclock_reset_seq_rdc.md](references/patterns/p11_multiclock_reset_seq_rdc.md)、[p17_io_debounce_obs.md](references/patterns/p17_io_debounce_obs.md)、[p19_serial_periph_io.md](references/patterns/p19_serial_periph_io.md) |

新建或修改 RTL 文件后，宿主有 Python 3.10 或更新版本时，按[工具说明](references/format-tidy.md)对本次改动文件运行 `core`（75 条 = 20 条硬件红线 + 55 条核心排版/骨架，也可单独 `--profile hw` 快检硬件红线）与 `habits`（26 条编写习惯、命名与标签词表）两项自动门禁（均已接入 `fsk_wb.py doctor`；Antigravity 另接入编辑后自动 hook 且自动将可一键 `tidy` 机修项折叠为单行 `TIDY` 提示，DSH 由技能/手工命令触发）。合理架构例外可在块或连续组上方加 `// WAIVE[RULE_ID]: <具体理由>` 豁免 `habits` 与 8 条有界硬件例外。交付前处理已确认的违规，并记录仍待确认的项目。

```text
python -B "<skill>/scripts/fsk_wb.py" gate --fix --root "<project>" "<edited-rtl-file>"
python -B "<skill>/scripts/fsk_wb.py" check --profile hw --json --root "<project>" "<edited-rtl-file>"
python -B "<skill>/scripts/fsk_wb.py" check --profile core --json --root "<project>" "<edited-rtl-file>"
python -B "<skill>/scripts/fsk_wb.py" check --profile habits --json --root "<project>" "<edited-rtl-file>"
```

路径使用实际技能目录和工程根。仅提供 `python3` 的环境用 `python3` 执行同一命令。装好 `pyslang 12.3+` 与 Python 3.11+ 后，可选用 `check --profile semantic`（M01–M29 共 37 条原子规则，支持 `--quick` 跳过 M15/M16/M18–M20/M25 慢速扩展检查、`--rules M01,M15` 规则过滤含父组自动展开与 `--sweep-params` 参数边界扫描）或 `doctor --semantic`，详见[语义检查](references/semantic-checks.md)；默认 core/habits 不依赖 pyslang。

交付时说明实际修改、适用规则和未确认项，分别描述编写状态与验证证据。此 skill 不安装工具、不启动服务，也不执行仿真、综合、实现或上板。
