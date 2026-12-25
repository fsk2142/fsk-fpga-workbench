---
name: fpga-synth-audit
description: "跑 Vivado OOC 综合、查 XDC 时序约束、WNS、FPGA 资源或 CDC 时使用。核对并记录可追溯的综合报告。"
---

# FPGA OOC 综合与 CDC

从真实规格与 `.fpga-workbench.json` 取得顶层、目标器件、文件顺序、时钟周期、复位和例化依赖。维护 `synth/run_synth.tcl` 和 `synth/<module>.xdc`（严格 1 模块 1 XDC，禁止残留废弃子模块 XDC）。

- 从模块根目录运行 `pwsh -NoProfile -File synth/run_synth.ps1`（内部调用 `synth/run_synth.tcl`），工程与中间日志输出至 `../build/<module>/synth/`，最新报告输出至 `synth/reports/`（必出 `utilization.rpt`、`timing_summary.rpt` 及可选 `cdc.rpt`；新版模板另以独立 `catch` 导出 `rda_logic_levels.json`、`rda_complexity.rpt`、`high_fanout.rpt`、`control_sets.rpt`、`methodology.rpt`、`drc.rpt`、`check_timing.rpt`）。
- 多时钟模块维护 `synth/report_cdc.tcl` 并逐项说明异步路径、同步器与豁免依据；同时按真实时钟关系在 `<module>.xdc` 手动补充 `set_clock_groups`（或同源分频的 `create_generated_clock`），注意不要用 `set_clock_groups -asynchronous` 覆盖同一时钟对的 `set_max_delay -datapath_only`（`TIMING-24`），`set_multicycle_path -setup` 须配对 `-hold`；如需在 OOC 估算 clock skew 可按目标器件族显式补充 `HD.CLK_SRC`。
- 运行结束后调用 `fsk_wb.py doc update-synth <module>` 和 `fsk_wb.py doc sync-lint <module> --check` 自动解析报告与 `build/<module>/synth/run_synth.log`（含 `WPWS`、Error/Critical/Warning 门禁计数，以及 `[Synth 8-6057]`/`[Synth 8-7052]`/DSP `MREG=0|PREG=0` 与 Methodology/DRC 高危命中左移审计）并覆写 `synth/synth.md` 与 `spec/lint.md`，明确标注综合后估算的阶段限制。
- 编写或审计 XDC、处置 OOC/实现时序违例时，按需读取 [XDC 与 QoR 收敛手册](references/xdc-and-qor-playbook.md)，并联动 `workbench_path_slicer.py` 生成的 `crit_slice.json` 定位关键路径后按手册对症重构 RTL；板级约束保持单文件 `xdc/<TOP>.xdc` 六段组织。
- **联动 Vivado MCP 交互式深挖**：当 `update-synth` 报 `WNS < 0` 或存在未解 Methodology 违例且宿主已挂载 `vivado_mcp` 时，可先将 Vivado 工作目录切至 `../build/<module>/synth/` 再直接 `open_checkpoint build/<module>/synth/<module>.dcp` 进行交互式路径与原语下钻（无需重跑综合）；据此修改 RTL/XDC 后，必须回流 `fsk_wb.py gate --fix`、`run_synth.ps1` 与 `doc update-synth` 签核。
