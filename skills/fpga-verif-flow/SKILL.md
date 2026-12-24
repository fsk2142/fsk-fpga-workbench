---
name: fpga-verif-flow
description: "补仿真 TB、排查 QuestaSim 报错、看波形或查覆盖率时使用。维护 FPGA 模块的 testbench、运行脚本和 verif.md。"
---

# FPGA 模块验证

从 `.fpga-workbench.json` 读取规格路径，先确认接口、时钟域、复位、参数和本次改动的验收场景。检查既有脚本、显式编译顺序、include 路径、仿真模型和仿真顶层。

## 目录与功能、覆盖分层

- `tb_<module>.sv`：验证主功能、协议边界、复位和失败路径，失败发出明确错误与非零退出码。
- `tb_<module>_cov.sv`：验证场景命中，记录 covergroup / 断言或显式功能计数。功能覆盖与 UCDB 结构覆盖分别报告。
- `<module>_tb_common.svh`：共享模型、采样与断言辅助代码。
- 拆分场景与长期专项探针统一放 `verif/cases/`；专用仿真模型与原语桩放 `verif/models/`；向量生成与比对脚本放 `verif/scripts/`；纯手工静态金标放 `verif/vectors/`。
- 可复用 SVA 断言与 BFM 头：从本技能 `skills/fpga-verif-flow/assets/sva/*.svh`（`fsk_sva_axis` / `fsk_sva_axi4` / `fsk_sva_axil` / `fsk_sva_cdc`）与 `skills/fpga-verif-flow/assets/bfm/*.svh`（`fsk_bfm_axis` / `fsk_bfm_axi4` / `fsk_bfm_axil`）复制到模块 `verif/models/`，再在 testbench 中按 `include` 引用并例化对应模块；不要把技能目录路径写进模块脚本。
- `run.do` 与 `run_all.ps1` 强制把 `work/`、`modelsim.ini`、日志、`*.wlf`、`coverage.ucdb`、生成的向量与 `summary.json` 输出到 `../build/<module>/verif/`。
- 覆盖率汇总使用 QuestaSim 2024.1 支持的 `vcover report -summary -code sbceft -cvg -assert -directive -output "../build/<module>/verif/coverage_summary.rpt" "../build/<module>/verif/coverage.ucdb"`。**QuestaSim 2024.1 不支持 `-totals`**（会报 `vcover-4003` 非法选项），不要使用。随后用 `fsk_wb.py doc update-verif <module> --cov-report "../build/<module>/verif/coverage_summary.rpt" --profile <画像> --strict-cov` 按画像阈值与可选 `verif/cov_waivers.json` 判定达标；阈值不满足或缺少报告时 `--strict-cov` 置结论为 `FAIL`，严禁手抄覆盖率数字。
- **`modelsim.ini` 只读引用铁律**：严禁修改或复制软件安装目录的 `modelsim.ini`（禁止 `vmap -c` / `file copy`）；必须在 `../build/<module>/verif/modelsim.ini` 仅新建增量配置，以 `others = <QuestaSim>/modelsim.ini` 只读引用软件库，额外映射库仅新增于该增量文件，且所有 `vlog`/`vsim` 显式传 `-modelsimini`。

在模块根目录可用 PowerShell 7 调用 `pwsh -NoProfile -File verif/run_all.ps1`。运行后使用 `fsk_wb.py doc update-verif <module>` 与 `fsk_wb.py doc sync-lint <module> --check` 自动刷新 `verif/verif.md` 与 `spec/lint.md`，严禁手工抄写或编造覆盖率数字。
- 失败波形排障使用 `fsk_wb.py wave-slice <sim.wlf|sim.vcd> --fail-time <t> [--clk-period <P>] [--signals <csv>] [--max-tokens 400] [--work-dir ../build/<module>/verif] -o <slice.json>`；省略 `--pre`/`--post` 且 `--clk-period > 0` 时自动取 `[-15P, +5P]`，`--max-tokens` 最小预算为 60 tokens，输出受 Token 预算约束的结构化事件时间 JSON，严禁把整段 VCD 直接灌入诊断流程。
- 验证充分性抽检使用 `fsk_wb.py mutate rtl/<module>.sv --sim-cmd "<仿真命令，含 {mutated_file} 与 {work_dir}>" [--work-dir ../build/<module>/verif/mutate] [--max-mutants 12] [--seed 42] [--min-kill-rate 0.85] [--strict-critical] --json`，`--sim-cmd` 以解析后的绝对 `work_dir` 为工作目录执行，先以 `--dry-run` 审阅分层抽样变异体；基线冒烟失败退出码为 `2`，关键算子存活或未达门禁退出码为 `1`。
- 规划新模块验证、补齐边界覆盖或排查覆盖率空洞与波形切片时，按需读取 [DFV 与防同构自证手册](references/dfv-and-anti-isomorphic.md)；保持 `vcover` 禁用 `-totals`、使用 `-summary`/`-output` 与 `modelsim.ini` 增量只读引用等既有硬约定。
