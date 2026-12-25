---
name: fpga-handoff-release
description: "核对子系统集成、板级参考工程、定版清单或交接资料时使用。维护发布基线、README.md、HANDOFF.md 和板级工程脚本。"
---

# 子系统集成与交接

从子系统根的 `README.md`、`HANDOFF.md`、`.fpga-workbench.json` 和板级参考工程定位本次交接对象。

- 板级工程遵循 SSOT 原则：**严禁向 `*_top_prj/rtl/` 拷贝上游模块 RTL 镜像**，所有上游源码由 `prj/rtl_sources.tcl` 通过相对路径引用，被 `prj/create_project.tcl`、`prj/run_board_synth.tcl` 与 `verif/run.do` 共同消费。
- **板级调试防污染准则**：板级在线调试观测优先使用 `(* mark_debug = "true" *)` 配合 Vivado `Set Up Debug` / `create_debug_core` 创建 ILA，避免在 RTL 中直接例化 ILA IP 核；交互控制优先复用现有通道（AXI4-Lite/UART），确需 VIO IP 时须隔离在 `rtl/board/` 的 `` `ifdef SYNTHESIS `` 保护块内，并在 `verif/verif.md` 第 5 节明确联合仿真的 DUT 边界。
- Vivado 工程目录、`.Xil/`、`.vivado-ai/`、`*.log`、`*.jou` 一律输出到 `build/`；最新实现报告归档到 `doc/reports/`，交付比特流归档到 `bit/`。
- `README.md`、`doc/impl.md`、`doc/board_bringup.md` 实行原地覆盖写，禁止新建带日期的过程流水账 `.md`；板级实现后调用 `fsk_wb.py doc update-impl <board_prj>` 自动回填 `doc/impl.md`，实板测试证据记入 `doc/board_bringup.md` 第 2 节基线表，修订历史记入 `README.md` 第 3 节，踩坑记录记入 `doc/pitfalls.md`。
- 交付前必须运行 `fsk_wb.py status <subsystem> --check` 与 `fsk_wb.py doctor <subsystem> --strict`，确认全部模块 `core` 与 `habits` 门禁通过、证据最新且无卫生违规。
- 子系统拼装、公共包升级、功耗审查或上板发布前热复位签核时，按需读取 [子系统集成、功耗与热复位手册](references/subsystem-integration-power-reset.md)，并执行 `fsk_wb.py doc update-impl <board_prj> --release` 核对发布审计清零项。
- 首次上电 Bring-up、无污染 ILA/VIO 挂载与发布前调试资产拆除时，按 [板级 Bring-up 与无污染在线调试 SOP](references/board-bringup-ila-sop.md) 四阶段执行；若宿主已挂载 AMD Ross 的 `hw-ila-debug`/`hw-vio-debug` 或 Vivado/ChipScope MCP，可先读常驻 CSR，确需抓波时再通过其动态配置触发与抓数，调试结束后必须拆清全部调试核并通过 `doc update-impl --release` 签核。
