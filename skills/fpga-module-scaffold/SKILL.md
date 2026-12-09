---
name: fpga-module-scaffold
description: "新建 FPGA 模块、搭 IP 骨架或生成寄存器、状态机 FSM、AXI-Stream 模板时使用。初始化模块标记和 rtl/spec/synth/verif 目录。"
---

# 新建 FPGA 工程与模块骨架

使用 `fsk_wb.py new` 生成标准目录与模板，禁止手工拼凑非标结构。支持 `--kind module`（默认）、`--kind subsystem` 和 `--kind board`：

```powershell
# 新建独立 IP 模块
python -B "<rtl-skill>/scripts/fsk_wb.py" new --kind module --subsystem "<subsystem>" --name sample_ip --clock i_clk=8 --template axis

# 新建子系统根目录
python -B "<rtl-skill>/scripts/fsk_wb.py" new --kind subsystem --subsystem "<subsystem>"

# 新建板级参考工程
python -B "<rtl-skill>/scripts/fsk_wb.py" new --kind board --subsystem "<subsystem>" --name sample_top_prj --part xc7a100tfgg484-2
```

模块默认 `register` 可重复传入 `--clock`，`fsm` 和 `axis` 使用单时钟。模块名采用小写下划线形式，时钟输入端口以 `i_` 开头。用 `new --help` 查看选项。

## 验收

1. 核对 `.fpga-workbench.json` 元数据（`kind`、`top`、`spec`、`clocks`、`part`）。检查标准目录、`spec/` 三件套（`spec.md`、`pitfalls.md`、`lint.md`）和 `README.md` 登记。
2. 依照 [fpga-rtl-rules](../fpga-rtl-rules/SKILL.md) 对新增自有 RTL 执行只读 `core` 与 `habits` 检查。
3. 依照 [fpga-verif-flow](../fpga-verif-flow/SKILL.md) 核对双 TB、文件清单和预期行为，再执行 `verif/run_all.ps1`（产物默认输出至 `../build/<module>/verif/`）。
4. 依照 [fpga-synth-audit](../fpga-synth-audit/SKILL.md) 核对器件、约束和时钟关系，再执行 `synth/run_synth.ps1`（产物默认输出至 `../build/<module>/synth/`，报告归档至 `synth/reports/`）。
5. 使用 `fsk_wb.py doc update-verif`、`fsk_wb.py doc update-synth` 和 `fsk_wb.py doc sync-lint <module> --check` 更新文档，最后运行 `fsk_wb.py doctor --strict` 验收。
