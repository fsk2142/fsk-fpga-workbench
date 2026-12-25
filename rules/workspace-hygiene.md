---
trigger: glob
globs: "**/*"
---

# 工作区卫生与结构规范

遵循「真源与产物物理隔离」「输入参考与自有规范物理隔离」「RTL 单一真源（SSOT）」三条铁律。

## 三层标准目录树

1. **子系统根（`subsystem`）**
   - 必选文件：`.fpga-workbench.json`、`README.md`、`HANDOFF.md`
   - 必选目录：`ref/`、`scripts/`（空目录用 `.gitkeep` 占位）
   - 允许目录：`<module>/`、`<prefix>_top_prj/`、`build/`（运行期可删产物，不强制预先存在）
   - 禁止：在根目录堆放 `.docx`/`.txt`、`tools/`、`doc/`、`.format-tidy/`、`vu5p_bck/`、`_regress_all.ps1`、`HANDOVER.md`。

2. **独立 IP 模块（`module`）**
   - `.fpga-workbench.json`：必须声明 `kind: "module"`、`top`、`spec`、`clocks`、`part`、`deps`（纯包模块可设 `is_package: true` 与 `synth_wrapper`）。
   - `rtl/`：**100% 纯自研可综合 RTL**（仅多器件变体按需建 `rtl/arch/<device>/`）；严禁放入 `glbl.v`、`*_stub.sv`、`xpm_*` 仿真桩。
   - `spec/`：**刚性 3 件套** `spec.md`、`pitfalls.md`（≤120 行）、`lint.md`（≤25 行）。严禁新建带日期流水账 `.md` 或旧 `debug.md`。
   - `verif/`：必选 `tb_<mod>.sv`、`tb_<mod>_cov.sv`、`run.do`、`run_all.ps1`、`verif.md`（可选 `<mod>_tb_common.svh`）及**必选 4 子目录** `cases/`、`models/`、`scripts/`、`vectors/`（空则 `.gitkeep`）。运行输出写入 `<subsystem>/build/<mod>/verif/`。禁止在 `verif/` 放置拷贝或修改后的 `modelsim.ini`，必须在 `build/<target>/verif/modelsim.ini` 仅新建增量配置并以 `others = ...` 只读引用软件库。
   - `synth/`：必选 `run_synth.tcl`、`run_synth.ps1`、`synth.md`（非包必选 `<mod>.xdc`，多时钟必选 `report_cdc.tcl` 且须按真实时钟关系在 `<mod>.xdc` 手动补充 `set_clock_groups` 或 `create_generated_clock`）及**必选 1 子目录** `reports/`（空则 `.gitkeep`）。运行输出写入 `<subsystem>/build/<mod>/synth/`。
   - 禁止在模块目录内创建 `build/`，所有可删产物统一集中于子系统根 `<subsystem>/build/`。

3. **板级参考工程（`board_prj`）**
   - 必选根文件：`.fpga-workbench.json`、`README.md`
   - 必选目录：`rtl/`、`xdc/`、`prj/`（含 `rtl_sources.tcl`、`create_project.tcl`、`build_bit.tcl`、`run_vivado.ps1`）、`verif/`（含 `run.do`、`run_all.ps1`、`verif.md` 与 `cases/`、`models/`、`host/`）、`doc/`（含 `impl.md`、`board_bringup.md`、`pitfalls.md` 与 `reports/`）、`ref/`、`bit/`（空则 `.gitkeep`）。所有运行产物写入 `<subsystem>/build/<board_prj>/`。

## 工具与脚本命名铁律

常驻脚本必须使用准确、自解释的动宾或功能全称，严禁使用 `_` 开头或 `comp` / `tmp` / `old` / `test1` 等模糊命名：
- 子系统 `scripts/`：`regress_all.ps1`、`compare_vectors.py`、`package_release.ps1`
- 模块 `verif/scripts/`：`gen_vectors.py`、`check_<topic>.py`
- 板级 `verif/host/`：`test_board_<proto>.py`、`run_board_test.py`

## AI 操作硬约束

- 新建目录必须调用 `fsk_wb.py new --kind <module|subsystem|board>`，补齐存量骨架调用 `fsk_wb.py init-skeleton <root>`，禁止手搓非标结构。
- 更新验证、综合、总控快照、变更和踩坑文档必须调用 `fsk_wb.py doc <subcommand>`，禁止自由发挥新建 `.md`。
- 运行仿真/综合/板级 Vivado 优先调用 `fsk_wb.py run` 或模块内 `run_all.ps1` / `run_synth.ps1` / `run_vivado.ps1`，确保 0 泄漏。
- 交付前必须运行 `fsk_wb.py doctor <root> --strict` 并通过（退出码 0）。

## 与 AMD Ross / Vivado MCP 协同护栏

- **主权声明**：凡工程存在 `.fpga-workbench.json`，源码风格、目录骨架与证据归档以 `fsk-fpga-workbench` 为唯一真源；任何经 AMD Ross / Vivado MCP / ChipScope MCP 建议修改的 RTL/XDC，落盘后必须回流通过 `fsk_wb.py gate --fix` 与 `fsk_wb.py doctor --strict`。
- **Vivado MCP 防目录污染**：通过 Vivado MCP 执行 Tcl、配置 IP 或打开工程/DCP 时，必须先将 Vivado 工作目录切换至 `<subsys>/build/<mod>/...`（或外部临时构建目录），严禁在模块源码目录或仓库根目录直接触发 Vivado MCP，避免残留 `.Xil/`、`vivado.log`、`vivado.jou` 触发 `doctor` D1 违例。
