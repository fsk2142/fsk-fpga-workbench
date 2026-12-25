# fsk fpga workbench

面向 FSK FPGA 子系统的 Antigravity 插件。核心 RTL Skill 可独立用在支持 Agent Skills 的宿主。

## 技能

| 入口 | 功能 |
| --- | --- |
| `/fpga-rtl-rules` | 编写、修改和静态检查 RTL，按需运行 20 条硬件红线（`hw`）、75 条核心门禁（`core` = 20 硬件红线 + 55 核心排版）、26 条编写习惯（`habits`）或完整 145 条规则集，内置时序与微架构设计指导 |
| `/fpga-module-scaffold` | 生成带模块标记、RTL、规格、综合和验证的模块骨架 |
| `/fpga-verif-flow` | QuestaSim 双 testbench、功能或结构覆盖及验证文档 |
| `/fpga-synth-audit` | Vivado OOC 综合、XDC、CDC 和综合报告 |
| `/fpga-handoff-release` | 板级参考工程检查、README 和 HANDOFF |

## 多宿主装载

自动 RTL 检查、手动 `core/habits` 检查和脚手架需要 Python 3.10 或更新版本。运行 EDA 验证时使用本机已安装的 QuestaSim 或 Vivado。

### Antigravity

从插件目录的上一级执行以下命令。在 Linux 或 macOS 中保留 `scripts/run_rtl_hook.cmd` 的执行权限。从保留 Unix 权限的 ZIP 或 Git 工作区安装，必要时可在插件根目录执行 `chmod +x scripts/run_rtl_hook.cmd`。

```powershell
agy plugin validate --strict ./fsk-fpga-workbench
agy plugin install ./fsk-fpga-workbench
```

Antigravity 在 `write_to_file`、`replace_file_content`、`multi_replace_file_content`、`write_file` 或 `edit_file` 成功编辑自有 RTL 后运行只读 `core + habits` 检查。启动脚本静默查找合适的 Python，选中后才把事件 JSON 交给处理器。没有可用解释器时自动检查跳过。有严重发现时，下一次模型调用通过 `PreInvocation` 接收文件、规则、行号和原因。记录在会话专属产物目录中一次性传递。缺少可用的会话目录时诊断写到标准错误。用终端或其它编辑方式修改文件后，按[核心 Skill 的工具说明](skills/fpga-rtl-rules/references/format-tidy.md)运行检查。

### DeepSeek Harness 原生插件

在桌面端打开「插件」→「添加插件」，输入 `https://github.com/fsk2142/fsk-fpga-workbench.git`，或选择通过 `npm pack` 生成的本地 `.tgz`。安装后在「已安装」中确认 `fsk fpga workbench` 已启用。组合包注册五个 Workbench Skill，声明兼容 `dsh >=0.1.7-rc.1 <0.5.0-0`（已实测验证 `dsh 0.3.0-rc.1` / `0.3.0-rc.2` / `0.4.0-alpha.1`）。CLI（`headless` profile）亦可通过 `dsh plugin --profile headless add <repo-or-tgz>` 安装后使用 `dsh --profile headless ...` 调用（需先配置 `dsh` PATH 与对应推理凭据）。

### Codex 与 DeepSeek Harness 的工程 Skill

从插件根目录执行。升级到新版后，在同一目标重跑命令。

```powershell
python -B scripts/install_to_project.py --target "C:\Work\demo" --host all
```

`--host codex` 和 `--host all` 将五个技能安装到工程的 `.agents/skills/`，`--host deepseek` 使用 `.dsh/skills/`。默认复制文件，开发时可用 `--mode symlink`。如有同名旧版或自定义修改，安装器会显示冲突路径。仅需 RTL 指导时也可单独复制 `fpga-rtl-rules/`。自定义宿主配置需启用文件系统技能发现。DeepSeek 已启用原生插件的工程可以跳过重复复制技能。[Codex 技能装载](https://learn.chatgpt.com/docs/build-skills) · [DeepSeek 技能发现](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md)

在这些宿主中，交付时按 [RTL Skill](skills/fpga-rtl-rules/SKILL.md) 的命令行步骤运行同一 `core` 与 `habits` 检查。Antigravity 自动钩子属于该宿主的生命周期集成。

## 命令行

在 Git 仓库开发目录可使用 `scripts/fsk_wb.py`；在已安装的 DSH 原生插件包或工程技能副本中，统一使用 `skills/fpga-rtl-rules/scripts/fsk_wb.py`（或 `<skill>/scripts/fsk_wb.py`）。在每个子命令后加 `--help` 查看选项。

```powershell
python -B scripts/fsk_wb.py gate --fix --root "C:\Work\demo" "C:\Work\demo\counter"
python -B scripts/fsk_wb.py gate --fix --changed --root "C:\Work\demo"
python -B scripts/fsk_wb.py check --profile hw --root "C:\Work\demo" "C:\Work\demo\counter\rtl\counter.sv"
python -B scripts/fsk_wb.py check --profile core --root "C:\Work\demo" "C:\Work\demo\counter\rtl\counter.sv"
python -B scripts/fsk_wb.py check --profile semantic --json --root "C:\Work\demo" "C:\Work\demo\counter"
python -B scripts/fsk_wb.py tidy --dry-run --root "C:\Work\demo" "C:\Work\demo\counter\rtl\counter.sv"
python -B scripts/fsk_wb.py new --kind module --subsystem "C:\Work\demo" --name pulse_counter --clock i_clk=8 --template register
python -B scripts/fsk_wb.py init-skeleton "C:\Work\demo"
python -B scripts/fsk_wb.py doc sync-lint "C:\Work\demo\pulse_counter" --check
python -B scripts/fsk_wb.py run sim "C:\Work\demo\pulse_counter"
python -B scripts/fsk_wb.py run synth "C:\Work\demo\pulse_counter"
python -B scripts/fsk_wb.py doctor "C:\Work\demo" --strict
python -B scripts/fsk_wb.py clean "C:\Work\demo" --dry-run
python -B scripts/fsk_wb.py status "C:\Work\demo" --json
```

`new` 需要同级脚手架 Skill。默认的 `register` 支持多时钟，`fsm` 和 `axis` 生成单时钟 RTL 和对应的功能与覆盖 TB。可选的 `check --profile semantic`、`doctor --semantic`、`gate` 与 Antigravity 编辑后 hook（检测到 `pyslang >= 12.3` 默认自启，可设 `FSK_WB_HOOK_SEMANTIC=0` 关闭）需要 Python 3.11+ 和 `pyslang 12.3+`，提供 M01–M29（37 条原子规则）语义检查，详见 [语义检查](skills/fpga-rtl-rules/references/semantic-checks.md)；默认静态检查路径不导入 pyslang。`doctor` 文本输出默认按规则聚合 `INFO` 告警以免淹没 `ERROR`/`WARN`，传 `--verbose` 可展开逐行明细（`--json` 始终输出全量明细）。直接调用 `scaffold_module.py` 时可用 `--rtl-rules-dir` 指定模板所在技能。

## 定位与适用边界

- **定位**：面向 FSK 自有 RTL 的工程规范与静态/流程门禁工作台（145 条静态规则（CORE 75 = 20 硬件红线 + 55 核心排版，HABITS 26，FULL 44）+ 37 条可选 `pyslang` 语义规则 + D1–D8 工程与证据链巡检），用于把硬件陷阱、排版、命名、骨架与证据新鲜度问题左移拦截。
- **适用边界**：静态与语义检查不能替代 QuestaSim 功能/覆盖仿真、Vivado 综合/实现、静态时序分析（STA）、形式验证或上板实测；涉及跨模块业务语义、协议契约或时序签核时，仍须以独立验证与 EDA 工具报告为准。

`status` 只读扫描模块标记、RTL 数量、已声明的时钟和现有验证或综合证据。缺少时钟元数据时，时钟域仍标为 `unknown`，另统计 `synth/*.xdc` 中行首的 `create_clock` 声明。JSON 的 `xdc_primary_clocks` 包含总条数和逐文件来源，同名声明在不同 XDC 中各计一次。该摘要不执行 Tcl，也不统计 `create_generated_clock`。CDC 脚本是否存在单独显示。证据文件早于最新 RTL 时标为可能过期。用 `--check` 即时跑只读 `core` 与 `habits` 检查，或用 `--core-report` 读取同工程根的现有报告。后者核对检查器版本、规则集和模块自有源码摘要。

[Antigravity 插件格式](https://antigravity.google/docs/build-plugins/) · [生命周期钩子](https://antigravity.google/docs/hooks/)
