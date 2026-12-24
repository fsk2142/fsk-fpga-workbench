# XDC 全生命周期规范与 Vivado 2025.2 QoR 收敛手册

按需阅读：编写或审计模块/板级 XDC、排查 OOC 或实现阶段时序违例（Setup/Hold/WPWS/Control Set/拥塞）时使用本手册。工具命令与方法以当前工作台已实装流程为准：`synth/run_synth.ps1`、`fsk_wb.py doc update-synth <module> --ooc-gate`、`fsk_wb.py doctor <subsystem> --strict` 与 `workbench_path_slicer.py`（输出 `crit_slice.json`）。

## 1. XDC 加载顺序、编写顺序与模块/板级边界

### 1.1 五阶段加载序（UG903 / UG912 / UG896）

Vivado 严格按 `PROCESSING_ORDER` 五阶段加载全部 XDC/Tcl 约束文件：

1. **User EARLY**：用户显式标记为早加载的约束。
2. **IP EARLY**：IP 默认约束。
3. **User NORMAL**：用户默认约束（普通用户 XDC 落在此阶段）。
4. **IP LATE**：IP 迟到约束（含时钟依赖的 `*_clocks.xdc`）。
5. **User LATE**：用户迟到约束。

非工程 OOC Tcl 流程必须在 `read_verilog` 之后、`read_xdc` 与 `synth_design` 之前执行 `catch { auto_detect_xpm }`，确保 XPM 宏自带 Scoped XDC 自动挂载；否则 `xpm_*` 内置的 `set_max_delay`/`set_bus_skew` 丢失。

### 1.2 单文件六段编写序

同一个 XDC 文件内部严格按以下六段顺序书写，避免前置 `get_clocks`/`get_cells` 查询落空或触发 `XDCC-1`/`XDCC-2` 静默覆写：

1. 主时钟：`create_clock`
2. 衍生时钟与虚拟时钟：`create_generated_clock`、`create_clock -name vclk`
3. 时钟组/延迟/抖动：`set_clock_groups`、`set_clock_latency`、`set_input_jitter`
4. I/O 延迟：`set_input_delay`、`set_output_delay`
5. 时序例外：`set_multicycle_path`、`set_false_path`、`set_max_delay`/`set_min_delay`
6. 物理管脚与布局：`PACKAGE_PIN`/`IOSTANDARD`/`LOC`、Pblock（仅板级文件）

### 1.3 模块级与板级边界（对齐现有模板与试点契约）

- **模块级 `<mod>/synth/<mod>.xdc`**：严格“一模块一 XDC”，仅包含主时钟定义（周期与 `.fpga-workbench.json` 的 `clocks` 精确一致）、必要衍生时钟、合法跨时钟例外与可选 `HD.CLK_SRC`；**严禁**出现 `PACKAGE_PIN`/`IOSTANDARD`/`LOC` 物理属性，单时钟模块**严禁**多余书写 `set_clock_groups`。
- **板级 `<board_prj>/xdc/<TOP>.xdc`**：严格**单文件** `xdc/<TOP>.xdc`，按上述六段分节组织（时钟与衍生/虚拟时钟、时钟组与抖动、I/O 延迟、时序例外、物理管脚、布局/Pblock）。`prj/create_project.tcl` 只加载 `xdc/<TOP>.xdc`，因此**不要**拆成 `pins.xdc`、`timing.xdc`、`floorplan.xdc` 等不会被加载的松散文件；所有板级物理与 I/O 约束都收敛在该单文件的对应分节内。
- 板级签核须保证外部 I/O 延迟完整覆盖（`TIMING-18 == 0`）；模块级 OOC 只承担时钟/CDC 约束契约，不替板级补 I/O 延迟。

### 1.4 时序例外优先级链与 `TIMING-24` 防护

时序例外绝对优先级链：

`set_clock_groups` **>** `set_false_path` **>** `set_max_delay` / `set_min_delay` **>** `set_multicycle_path`

- 凡两个时钟域之间存在需要偏斜上限约束的多比特 CDC（手写格雷码/握手，或例化 `xpm_fifo_async`、`xpm_fifo_axis`、`xpm_cdc_gray`、`xpm_cdc_handshake` 之一），**严禁**对同一时钟对使用 `set_clock_groups -asynchronous`；最高优先级时钟组会静默废除内部 `set_max_delay -datapath_only` 与 `set_bus_skew` 并触发 `TIMING-24`。
- 正确做法：仅对剩余单比特同步路径书写路径级 `set_false_path`；多比特 CDC 使用 `set_max_delay -datapath_only <min(T_src, T_dst)>`（XPM Scoped XDC 已内置时无需重复添加）。
- 写完例外后运行 `fsk_wb.py doctor <subsystem> --strict` 核查 D4 约束规则；出现 `TIMING-24` 必须重构约束，不得用 `WAIVE` 掩盖。

## 2. 虚拟时钟与 SDR/DDR 延迟公式全表

`set_input_delay` / `set_output_delay` 描述的是 **FPGA 芯片引脚外部**的对端器件发射/采样窗及 PCB 走线延迟。系统同步接口（或需将外部时钟抖动/相移与 FPGA 内部时钟补偿彻底解耦的源同步接收接口）优先创建不绑定物理端口的虚拟时钟：`create_clock -name vclk -period <T>`。

变量定义：`T` 为接口时钟周期，`T/2` 为 DDR 半周期；`Tco_max/min` 为外部器件时钟到输出；`Tpcb_max/min` 为数据 PCB 走线延迟；`Tskew` 为时钟与数据走线偏斜（等长时取 0）；`Tsu`/`Th` 为外部器件建立/保持要求；`tdif_max/min = Tpcb_data - Tpcb_clk` 为数据相对随路时钟的走线差；`dv_bre`/`dv_are` 为数据在上升沿前/后的有效窗口，`dv_bfe`/`dv_afe` 为下降沿前/后的有效窗口；`skew_*` 为边沿对齐接口数据手册给出的对应偏斜（如 `skew_bre = T/2 - tQH`、`skew_are = tDQSQ`）。

| 接口类型与对齐方式 | 参考时钟 | `-max`（Setup 建立）公式 | `-min`（Hold 保持）公式 | 配套选项与关键注意事项 |
| --- | --- | --- | --- | --- |
| **系统同步 SDR 输入** | 虚拟时钟 `vclk`（周期 `T`） | `Tco_max + Tpcb_max - Tskew` | `Tco_min + Tpcb_min - Tskew` | PCB 等长时 `Tskew = 0`，化简为 `Tco_max + Tpcb_max` 与 `Tco_min + Tpcb_min` |
| **系统同步 SDR 输出** | 虚拟时钟 `vclk` | `Tpcb_max + Tsu` | `Tpcb_min - Th` | **必记负号 `-Th`**：外部保持要求越长，`-min` 越负，限制 FPGA 输出过早翻转 |
| **源同步 SDR 中心对齐输入** | 随路输入时钟 `<rx_clk>` | `T - dv_bre` | `dv_are` | `dv_bre`/`dv_are` 分别为上升沿前/后数据有效窗口宽度；随路时钟由输入端口 `create_clock` 定义 |
| **源同步 SDR 边沿对齐输入** | 随路输入时钟 `<rx_clk>` | `T - skew_bre` | `skew_are` | 数据跳变落在时钟沿附近，内部须配合 MMCM 移相或 `IDELAYE2/E3` 捕获；偏斜取数据手册对应参数 |
| **源同步 DDR 中心对齐输入** | 随路时钟 `<rx_clk>`（半周期 `T/2`） | 上升捕获：`T/2 - dv_bre`；下降捕获（`-clock_fall -add_delay`）：`T/2 - dv_bfe` | 上升捕获：`dv_are`；下降捕获（`-clock_fall -add_delay`）：`dv_afe` | **4 条约束必须齐全**（防 `partial_input_delay`）；上升沿发射由下降沿捕获配 `dv_bfe`，下降沿发射配 `dv_bre`，切勿写反 |
| **源同步 DDR 边沿对齐输入（模板 A：直连 FF 同沿）** | 随路时钟 `<rx_clk>` | 上升：`T/2 - skew_bre`；下降（`-clock_fall -add_delay`）：`T/2 - skew_bfe` | 上升：`skew_are`；下降（`-clock_fall -add_delay`）：`skew_afe` | 对应 AMD AR#63218 修正版模板；FPGA 内部须配合 `IDELAY` 或 MMCM 移相方可闭合保持窗；4 条约束齐全 |
| **源同步 DDR 边沿对齐输入（模板 B：虚拟发射时钟 + 跨沿切除）** | 虚拟发射时钟 `vclk` + 实测/移相后的捕获时钟 `<rx_clk>` | 4 条输入延迟按模板 A 结构，参考 `vclk` 与 `<rx_clk>` 对齐后代入 | 同左，按捕获沿分上升/下降两组 | 必须配套切除无效跨沿组合（具体切 R→F/F→R 还是 R→R/F→F 须随建钟相移方向以 `report_timing` 逐路径核实）；禁止对整口盲加 `set_false_path` |
| **源同步 DDR 输出** | 转发衍生时钟 `create_generated_clock -source [get_pins <oddr>/C] -divide_by 1 [get_ports <clk_out>]` | 上升：`tdif_max + tsu_r`；下降（`-clock_fall -add_delay`）：`tdif_max + tsu_f` | 上升：`tdif_min - thd_r`；下降（`-clock_fall -add_delay`）：`tdif_min - thd_f` | `tdif = Tpcb_data - Tpcb_clk`；MMCM 同源 0°/90° 双时钟必须挂接 `CLOCK_DELAY_GROUP` 匹配偏斜；按需配置 0-cycle MCP 与跨沿例外 |

## 3. `set_multicycle_path` 五场景跨频对照表（UG903）

Vivado 静态时序引擎中，`-setup` 默认以目的时钟（`-end`）为基准将捕获沿前移，`-hold` 默认以源时钟（`-start`）为基准将发射沿前移，且保持关系始终自动锚定在建立关系之后。单写 `-setup` 漏写 `-hold` 会把保持检测沿连带右移，迫使布线器插入巨量绕线延迟引发拥塞崩溃。

| 场景类别 | 典型电路例子 | Setup 约束 | 配对 Hold 约束 | 生效机制与工程铁律 |
| --- | --- | --- | --- | --- |
| **同频单时钟域**（`f1 = f2`） | 每 N 拍有效一次的 CE 慢速算术逻辑 | `set_multicycle_path N -setup -from ... -to ...` | `set_multicycle_path (N-1) -hold -from ... -to ...` | 同频下 `-start`/`-end` 无差异；RTL 必须在 N 拍内严格维持源寄存器稳定并配 SVA 证明 |
| **慢时钟到快时钟**（1:N 同源同步） | 100 MHz 发射 → 300 MHz 捕获（N = 3） | `set_multicycle_path N -setup -end -from [get_clocks slow] -to [get_clocks fast]`（`-end` 为默认） | `set_multicycle_path (N-1) -hold -end -from [get_clocks slow] -to [get_clocks fast]` | **关键：** `-hold` 必须显式写 `-end`，按快时钟周期将保持沿拉回 0 时刻；漏写 `-end` 会按慢时钟移动导致保持约束错位 |
| **快时钟到慢时钟**（N:1 同源同步） | 300 MHz 发射 → 100 MHz 捕获（N = 3） | `set_multicycle_path N -setup -start -from [get_clocks fast] -to [get_clocks slow]` | `set_multicycle_path (N-1) -hold -start -from [get_clocks fast] -to [get_clocks slow]`（`-start` 为默认） | **关键：** `-setup` 必须显式写 `-start`，按快时钟将发射沿左移 N-1 拍，释放完整慢周期建立预算 |
| **同频正小相移**（`f1 = f2`，目标滞后 +0.3 ns） | 同源 MMCM 两路同频时钟含小正相移 | `set_multicycle_path 2 -setup -end -from [get_clocks clk1] -to [get_clocks clk2]` | `set_multicycle_path 0 -hold -end -from [get_clocks clk1] -to [get_clocks clk2]` | 正小相移 `+Δt` 下默认 setup 为 `+Δt`（过紧），`set_multicycle_path 2 -setup -end` 将捕获沿后移 1 拍至 `T+Δt`，同时将默认保持沿移至发射同沿 `+Δt`（若误写 `-hold 1` 反会把保持检查退回 `Δt-T`）；故此处刻意保留 `0 -hold -end`（与默认保持沿等价并满足 D4 配对检查），并要求用 `report_exceptions` 与 `report_timing` 复核建保沿 |
| **无公周期时钟（Unexpandable）** | MMCM 衍生 5.125 ns 与 6.666 ns（1000 拍内沿不重合） | **禁止使用 MCP** | **禁止使用 MCP** | Vivado 会按约 0.01 ns 假建立需求分析；UG903 强制要求将其作为**异步 CDC** 架构设计与约束 |

## 4. `HD.CLK_SRC` 跨代差异与伪收敛 `set_false_path` 六大红线

### 4.1 `HD.CLK_SRC`

模块 OOC 综合缺乏顶层真实 MMCM/BUFG 布局位置，Vivado 默认按理想零偏斜估算；可在模块 OOC XDC 中使用 `HD.CLK_SRC` 指定虚拟时钟源站点以提升时钟偏斜估算真实性：

- **7-Series**：支持 `BUFG` / `BUFGCTRL`（例如 `BUFGCTRL_X0Y2`）。
- **UltraScale / UltraScale+**：支持 `BUFG` / `BUFGCE` / `BUFGCTRL`。
- **Versal**：OOC 流程使用有效 `BUFGCE` 站点坐标（须在本机用 `get_sites -filter {SITE_TYPE == BUFGCE}` 查询确认）；Versal 估算器对 `HD.CLK_SRC` 的行为可能不同于 UltraScale+，**应用前必须在本机 Vivado 2025.2 OOC 报告中实测核实**，不得沿用旧代结论。
- 约束边界：`HD.CLK_SRC` 仅允许存在于模块 OOC XDC，严禁混入板级顶层 XDC。

### 4.2 伪收敛 `set_false_path` 六大红线

1. **严禁对同源同步时钟间路径加 `set_false_path`**（如 MMCM 同源分频、`BUFGCE` 与 `BUFGCE_DIV`）——直接触发 `TIMING-47` 并造成板上确定性采错。
2. **严禁对同步长逻辑/高扇出关键路径加 `set_false_path`**——包括读配置寄存器后的高频算术路径；确属多周期稳定者必须使用经 SVA 证明的配对 `set_multicycle_path`。
3. **严禁对多比特 CDC 格雷码指针或异步握手总线加 `set_false_path` 或 `set_clock_groups -asynchronous`**——必须受 `set_max_delay -datapath_only` 与 `set_bus_skew` 约束。
4. **严禁对外部同步 I/O 端口整口加 `set_false_path`**——仅允许按 DDR 相位精确切除物理不发生交互的跨沿组合。
5. **严禁对复位同步器出口之后的同步释放复位树加 `set_false_path`**——假路径仅限外部异步复位源引脚到首级同步器异步清零端，同步释放后的复位网络必须闭合 Recovery/Removal 时序。
6. **严禁仅凭“仿真未覆盖”或“软件低频写”对无握手保护的状态机分支加 `set_false_path`**——凡涉及时序违例须首先按第 5 节对症重构 RTL。

## 5. Vivado 2025.2 QoR 与时序收敛对症改 RTL 处方表

当 `fsk_wb.py doc update-synth <module> --ooc-gate` 或 `workbench_path_slicer.py` 报出违例时，严格执行“零延迟等价重构第一优先 -> 增减拍数前先改设计卡 -> 连续两轮未收敛即架构熔断”纪律。先按已落地的 `workbench_ooc_gate.py` 跨代级数校准模型与 UG949 Cell/Net 占比分界线定位主导矛盾（速度等级系数 `-1` 为 1.18、`-2` 为 1.00、`-3` 为 0.90；OOC 绿线门槛为 `WNS >= min(2.50, max(0.50, 0.20*T_clk))` 且 `Logic Levels <= N_green`），再按下表逐症施治。

| 违例 / QoR 症状分类 | 量化判据（Vivado 2025.2 / OOC Gate） | 底层物理根因 | 对症改 RTL 处方（第一优先） | 辅助约束/工具选项与禁区 |
| --- | --- | --- | --- | --- |
| **Setup（一）：逻辑主导（LOGIC_BOUND）** | 7-Series Logic Delay `> 25%` 或 US+/Versal `> 50%`；且 `Levels > N_green` | 串行 for 展开、深 `if-else if`、非平衡连加、32 位 int 索引、BRAM/DSP 缺流水 | 串行循环改 `log2(N)` 二叉归约树（P01）；非互斥链改并行 `case`，4+ 连加显式括号平衡 `(a+b)+(c+d)`；32 位 int 收窄至 `$clog2`（M17a）；补齐 BRAM `DOA_REG`、URAM `NBPIPE>=1`、DSP `AREG/MREG/PREG`（P03/P04）；超单拍上限则重划流水并改设计卡 | Versal 默认 `-retiming auto` 开启，谨防 CDC 边界被意外重定时；**禁**用 `set_false_path` 伪收敛 |
| **Setup（二）：布线/扇出主导（NET_OR_FANOUT_BOUND）** | 7-Series Net Delay `> 75%` 或 US+/Versal `> 50%`；`high_fanout.xml` 非时钟/复位网 `> 200`（`> 1000` 判 FAIL） | 单 FSM 状态位/使能广播驱动海量负载；跨 SLR 路径缺纯 FF | 按功能子域/Bank 在 RTL 手动构建平衡树寄存器复制（命名 `_a`/`_b`，每支 `<= 100`）；**严禁复制带 `ASYNC_REG` 的同步链**，须在链后追加 1 级普通中继寄存器再复制；跨 SLR 显式插 2–3 级 `(* shreg_extract = "no" *)` 纯 FF | **禁**在全局高扇出网盲设低阈值 `MAX_FANOUT`（UG949 指出导致次优复制）；按需触发 `--with-opt` 或 `phys_opt_design -slr_crossing_opt` |
| **Setup（三）：时钟偏斜/不确定度主导** | Clock Skew `< -0.5` ns 或 Clock Uncertainty `> 0.2` ns | 级联时钟缓冲、LUT 门控时钟（`TIMING-14`）、多路 MMCM 偏斜失配 | 根除组合门控/分频时钟（`V32a`），改用触发器 CE 或源头 `BUFGCE`/`BUFGCE_DIV`；同源整数分频并联 `BUFGCE` + `BUFGCE_DIV`（严禁级联缓冲器） | 在缓冲器直驱网段挂 `CLOCK_DELAY_GROUP` 匹配插入延迟；核查 `report_clock_interaction` |
| **Hold 保持违例** | WHS `< 0` 或 Hold 需求 `> 0` ns；正偏斜 Clock Skew `> +0.5` ns | 跨同源时钟树根失配、源同步相移不足、MCP 漏写 `-hold` | 同源多时钟用并行缓冲 + `CLOCK_DELAY_GROUP` 压降偏斜；源同步输入调 `IDELAYE2/E3` 或 MMCM 相移（不可用 LUT 垫延迟）；复核 MCP `-hold` 乘数 | 布局后大保持违例可试 `phys_opt_design -insert_negative_edge_ffs`；Versal CLB 原生支持半周期保持修复 |
| **WPWS 脉宽/最小周期违例** | `report_pulse_width` 报 WPWS `< 0`（Min Period / Min High / Min Low / Max Skew） | 超出 BRAM/URAM/DSP/BUFGCE 器件速度等级物理极限；同钟正负沿混用（`V32b`） | 按器件 Data Sheet 降主频并加宽并行度（如 4-ppc 改 8-ppc 降主频至 200 MHz 以内）；根除内部逻辑正负沿混用，双沿仅隔离至 `IDDR`/`ODDR` | 核对 MMCM 占空比与输入时钟抖动，严禁超频硬核 |
| **Control Set 爆炸与跨代差异** | `workbench_ooc_gate.py` 6 级联合门禁：`r_dev >= 7.5%`（WARN）/ `>= 15%`（FAIL），或大中模块（FF `>= 256` 且 CS `> 16`）`avg_ff_cs < 12` / `< 8` 且低负载占比 `rho_low > 60%` | 纯数据流水加复位；混用复位极性/风格；零散低扇出 CE（7S: 1 CS/Slice；US+: 2 CS/half-CLB；Versal: 64 FF/CLB 更粗 CLK/SR 粒度） | **剥离纯数据打拍流水复位**，仅复位控制/有效位（`V9`）；模块内统一同极性同步复位（US+ FDRE 支持 `IS_R_INVERTED` 零 LUT 损耗）；合并小扇出 CE 或把零散使能推回 D 端逻辑 | Vivado `-control_set_opt_threshold` 默认 auto（7S 约 4、US+ 约 2，超 7.5% 时 UG949 建议升至 16，具体默认以本机 `synth_design -help` 为准）；辅以 `opt_design -control_set_merge` 或 `CONTROL_SET_REMAP = ENABLE/RESET/ALL` |
| **Rent 拥塞与 LUT6 纠缠** | `report_design_analysis -complexity` 叶节点 `> 15,000` 且 Rent `> 0.65` 或 Avg Fanout `> 4.0`（WARN），Rent `> 0.85`（FAIL）；拥塞 Level `>= 4` | 巨型全连接 Crossbar、宽动态桶形移位（M17b）、过量宽 MUX（Versal 已取消 MUXF7/8/9）、过量 0/1 级伪流水破坏 1:1 LUT:FF 比例 | 巨型 Crossbar 拆为两级树或分时交换；`>= 64` bit 动态移位拆 2 级流水；清理无益伪流水恢复近 1:1 LUT:FF 比例；Versal 跨 SLR 宽总线迁至 Modular NoC | 拥塞单元设 `MUXF_REMAP` / 关闭 LUT Combining；布线后用 `report_qor_suggestions` 调策略 |
| **SRL 误吸与 `shreg_extract="no"`** | 跨 SLR 流水或关键路径被自动打包进 SRL16/SRL32 导致出口 Tcko 恶化、无法分散布局或阻断 Retiming | `>= 3` 级无复位连续同构移位寄存默认触发 SRL 推断，且 `SHREG_EXTRACT` 优先级高于 `SRL_STYLE` | **必加** `(* shreg_extract = "no" *)` 的三大场景：跨 SLR 流水寄存链、远距跨时钟区纯走线打拍、需 `synth_design -retiming` 平衡的寄存器边界；普通 `>= 4` 拍局部延迟线改标 `(* srl_style = "srl_reg" *)` 保留末级 FF 改善输出时序 | 严禁对同一对象同时混设矛盾的 `SHREG_EXTRACT`、`SRL_STYLE` 与 `-shreg_min_size` |

> 交付前确认：重构后的改动遵守“零延迟等价优先”纪律；所有时序例外在 `fsk_wb.py doctor <subsystem> --strict` 下零 `TIMING-24` 且 `TIMING-18 == 0`；板级 XDC 仍保持单文件 `xdc/<TOP>.xdc` 六段结构。
