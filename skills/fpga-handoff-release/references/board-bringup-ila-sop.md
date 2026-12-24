# 板级 Bring-up 与无污染在线调试 SOP

> 适用：板级参考工程 `*_top_prj/` 首次上电、功能 Bring-up、根因定位与发布前调试资产拆除。配套门禁：`fsk_wb.py doc update-impl <board_prj> --release` 与 `fsk_wb.py doctor <subsystem> --strict`。

## 1. 阶段 1：上电静态与时钟复位核查

| 顺序 | 检查项 | 判据与操作 |
| --- | --- | --- |
| 1.1 | 电源与配置引脚 | 核对原理图与 XDC 中 `CFGBVS`/`CONFIG_VOLTAGE` 与 bank 实际供电一致；上电前测各电源轨对地阻值无短路 |
| 1.2 | 烧录与配置完成 | 用 Vivado Hardware Manager 下载 `bit/<top>.bit`，确认 DONE 指示正常且无 CRC/配置错误 |
| 1.3 | 主晶振与 MMCM/PLL | 用示波器确认主晶振起振与频偏；读取时钟管理 IP 的 `locked` 状态并核对 `doc/impl.md` 中的时钟约束 |
| 1.4 | 复位释放序列 | 确认外部复位由 P11 复位定序器同步释放，各域 `i_rst_n` 在时钟稳定且 `locked` 之后释放、无毛刺 |
| 1.5 | 静态引脚电平 | 核对 `IOBUF` 上电高阻（`T=1'b1`）与串行外设空闲电平（UART TX 高、I2C SCL/SDA 高、SPI CS 高） |
| 1.6 | 时钟质量与跨域关系 | 用示波器或片上探针确认主时钟频率、抖动与占空比，核对 `set_clock_groups`/`set_false_path` 与设计时钟拓扑一致 |
| 1.7 | 引脚方向与上下拉 | 对照原理图核对双向总线上下拉电阻、输入方向与 `IOBUF` 三态隔离点，确认无总线争用 |

- 未通过阶段 1 不得进入阶段 2；先排除电源、时钟与复位三类硬故障，再开展功能定位。
- 阶段 1 全部检查项通过后填写 `doc/board_bringup.md` 第 1 节硬件连接与烧录步骤。
- 上电前逐项记录实测值，异常项直接写入 `doc/pitfalls.md` 防复发。

## 2. 阶段 2：零重编常驻 CSR 诊断（优先于插 ILA）

| 优先级 | 诊断动作 | 定位目标 |
| --- | --- | --- |
| 2.1 | 先读 P13/P17 的 `VERSION`/构建标识 | 确认比特流与源码基线一致，避免烧错工程 |
| 2.2 | 查 `W1C` Sticky 故障位（P17 可观测性） | 定位溢出、看门狗超时、协议错等历史故障 |
| 2.3 | 查握手看门狗超时与 FIFO 水位峰值 | 定位反压停顿、背压堆积与偶发丢包 |
| 2.4 | 读 FSM 只读状态字段 | 判断卡死状态与异常转移，优先避免插入 ILA |
| 2.5 | 对照 `doc/impl.md` 与 `doc/board_bringup.md` 基线 | 确认当前比特流对应基线与已知限制 |

- 结论：约 80% 的卡死/丢包问题可在不重编比特流下通过常驻 CSR 诊断定位。
- 若 CSR 读回全 0/全 F 或总线无响应，先回查地址映射、时钟复位与 P13 未映射地址响应配置，再考虑阶段 3。
- 每次复现前后保存 Sticky 位与水位峰值，便于区分“首次触发”与“持续卡死”；清零 Sticky 前须先解除卡死条件。
- W1C 位清零顺序：先记录原始值，再写 1 清除，随后读回确认；若瞬间再次置位，说明故障条件仍持续存在。
- 水位峰值与看门狗超时同时置位时优先排查反压源，再排查上游发包速率与背压释放逻辑。

## 3. 阶段 3：无污染动态挂载 ILA / VIO（绝不污染可综合 RTL）

| 约束 | 要求 |
| --- | --- |
| **观测信号** | 优先在 RTL 声明处加 `(* mark_debug = "true" *)`，或实现后 Tcl 执行 `set_property MARK_DEBUG true [get_nets <net>]` |
| **调试脚本** | 使用独立调试 Tcl 脚本调用 `create_debug_core u_ila_0 ila` 与 `connect_debug_port` 挂载，严禁在业务 RTL 源码中直接例化 ILA IP |
| **VIO 隔离** | 确需交互驱动时，VIO IP 严格隔离在 `rtl/board/` 的 `` `ifdef SYNTHESIS `` 保护块内，并同步更新 `verif/verif.md` 第 5 节 DUT 边界 |
| **命名规范** | 调试信号统一使用 `vio_`/`ila_` 前缀（遵守 `V12`），禁止在普通上游业务模块中使用该前缀 |
| **资产归档** | 调试 Tcl、触发条件与导出波形在抓数后统一归档或移除，仓库根目录禁止散落临时波形/日志 |

独立调试 Tcl 示例（按实际层级替换 net 与时钟，脚本不入可综合 RTL 源列表）：

```tcl
# 在实现后网表上挂载 ILA，不修改任何可综合 RTL
set_property MARK_DEBUG true [get_nets {u_core/u_fsm/state_q u_core/u_fifo/wlevel_q}]
create_debug_core u_ila_0 ila
set_property C_DATA_DEPTH 1024 [get_debug_cores u_ila_0]
set_property C_INPUT_PIPE_STAGES 1 [get_debug_cores u_ila_0]
connect_debug_port u_ila_0/clk [get_nets i_clk]
connect_debug_port u_ila_0/probe0 [get_nets {u_core/u_fsm/state_q}]
```

- 配合 Vivado Hardware Manager（宿主已接入 `hw-ila-debug` / `hw-vio-debug` 技能时按其流程）设置触发条件、启动抓数并导出 CSV/VCD 波形做根因定位。
- 触发条件建议：低概率故障用状态机异常或握手超时事件，数据错误用错误标志叠加地址/通道组合；避免全程条件触发淹没存储深度。
- 抓数前先确认 `mark_debug` 信号未跨 CDC 或高扇出关键路径，以免改变布局布线后掩盖时序问题。
- 波形导出后立即标注关键时间点（复位释放、校准完成、异常触发沿），并与 `doc/board_bringup.md` 记录的问题现象对齐。
- 若 ILA 抓数显示与 CSR 状态矛盾，优先核对调试网表是否与当前 `bit/<top>.ltx` 同批次生成，防止探针映射错位。

## 4. 阶段 4：抓数后一键拆除与发布签核

1. 移除 RTL 中的 `mark_debug` 属性与独立调试 Tcl 脚本；若曾临时加入 VIO IP，一并移除 `rtl/board/` 内的 `` `ifdef SYNTHESIS `` 调试块。
2. 重跑板级实现与比特流生成：`pwsh -NoProfile -File prj/run_vivado.ps1 -Step bit`（在板级工程根目录执行）。
3. 执行 `fsk_wb.py doc update-impl <board_prj> --release`，核验 `doc/reports/debug_audit_impl.rpt` 中 `DEBUG_CORES=0`、`MARK_DEBUG_NETS=0`、`VIO_ILA_CELLS=0`。
4. 更新文档并签核：
   - 实板测试证据（测试项、结论、关键实测指标、日期、对应比特流）写入 `doc/board_bringup.md` 第 2 节实板基线表；
   - 踩坑与防复发措施写入 `doc/pitfalls.md`，修订历史写入 `README.md` 第 3 节；
   - 运行 `fsk_wb.py doctor <subsystem> --strict` 与 `fsk_wb.py status <subsystem> --check`，确认无卫生违规且证据最新。

| 拆除核对项 | 通过判据 |
| --- | --- |
| 业务 RTL | 无 `mark_debug` 属性、无 `vio_`/`ila_` 信号、无 ILA/VIO IP 例化 |
| 板级 `rtl/board/` | 无遗留 VIO 调试块，`verif/verif.md` 第 5 节 DUT 边界同步更新 |
| 发布审计报告 | `doc/reports/debug_audit_impl.rpt` 三项计数全部为 0 |
| 文档与门禁 | `doc/board_bringup.md` 第 2 节与 `doc/pitfalls.md` 已更新，`doctor --strict` 通过 |

```text
发布前零污染硬指标：DEBUG_CORES=0  MARK_DEBUG_NETS=0  VIO_ILA_CELLS=0
```
