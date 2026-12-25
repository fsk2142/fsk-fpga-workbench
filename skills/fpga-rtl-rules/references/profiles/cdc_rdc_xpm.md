# CDC / RDC 与 AMD XPM 时钟域集成画像

> profiles: CDC_RDC | 触发：多时钟域、局部软复位 RDC 或例化 AMD XPM 宏

## 1. 多时钟树规划（UG949 / UG572）

- 所有 MMCM/PLL、专用时钟缓冲器与复位同步器集中例化在顶层时钟复位管理子模块；业务模块内部禁止用 LUT 做门控时钟或分频时钟（会触发 `TIMING-14`、`PDRC-153`、`PLHOLDVIO-2`）。
- UltraScale/UltraScale+ 同源整数分频（1–8 分频）：在 MMCM 同一输出上并联 `BUFGCE`（1 分频）与 `BUFGCE_DIV`（N 分频），并配 `CLOCK_DELAY_GROUP` 匹配时钟插入延迟，其偏斜与不确定度显著优于消耗多路 MMCM 输出。
- 7 系列无 `BUFGCE_DIV`：局部整数分频用 `BUFR` 或共用同 MMCM 的多路 `BUFG`，禁止对同步分频时钟误设异步时钟组（防 `TIMING-47`）。
- 无毛刺动态时钟切换：必须使用 `BUFGMUX`/`BUFGCTRL` 并配套 `set_clock_groups -physically_exclusive`（UG903 说明与 `-logically_exclusive` 等效）。
- 整域低功耗关闭：在源头通过 `BUFGCE` 时钟使能端（或在 ASIC/可测性子系统中经专用 ICG 单元并接入扫描旁路使能 `scan_en`）关断，优于向海量触发器广播 CE 信号（AMD CLK-3/CLK-5）；禁止在业务 RTL `assign` 或 `always_comb` 中用组合逻辑门控/反相时钟（`V32a`）。
- 同一模块对同一复位信号统一同步或异步复位（`V35a`），同一 `always_ff` 禁止挂接多个异步置位/复位事件（`V35b`），复位低/高有效后缀与敏感沿及条件极性须保持一致（`V35c`）。

| 资源/场景 | 推荐实现 | 禁止做法 |
| --- | --- | --- |
| 同源整数分频 | `BUFGCE` + `BUFGCE_DIV` + `CLOCK_DELAY_GROUP` | 占用多路 MMCM 输出或误设异步组 |
| 7 系列分频 | `BUFR` 或同 MMCM 多路 `BUFG` | 误用 `set_clock_groups -asynchronous` |
| 动态切换时钟 | `BUFGMUX`/`BUFGCTRL` + 互斥时钟组 | 组合逻辑门控时钟（`V32a`） |
| 域级低功耗 | 源头 `BUFGCE` CE 关断 | 向全片触发器广播 CE |

## 2. 系统级 RDC 三道防线

即便发送端与接收端共用同一个时钟，只要发送端受独立异步复位控制而接收端持续运行，发送端复位生效瞬间的异步跳变仍可落入接收端触发器的建立/保持窗引发亚稳态。系统级 RDC 必须按下列三道防线闭环：

| 防线 | 工程解法 | 关键约束 |
| --- | --- | --- |
| 异步复位同步释放 + 复位顺序编排 | 外部异步复位经 `xpm_cdc_async_rst` 或 2 级 `ASYNC_REG` 同步释放链转为各域同步释放复位；根除 Recovery/Removal 违例 | 业务模块软件局部软复位默认设计为同步复位；硬核强制局部异步复位时按“先下游/消费者进复位、后上游/生产者进复位；先上游撤复位、后下游撤复位”编排 |
| 同频域隔离门控（Isolation Gating） | 上游子域 A 可独立复位而下游子域 B 持续运行时，在域 B 入口用隶属域 B 自身时钟复位域的寄存级 `iso_en_b` 门控来自域 A 的有效/握手信号 | 断言域 A 复位前先拉低 `iso_en_b` 并保持至少 2 拍 |
| 跨频单侧复位防 Toggle 假事件 | 首选单侧软复位不复位跨域 Toggle 寄存器本身，仅复位事件触发使能，Toggle 寄存器依赖上电 INIT = `1'b0` 保持电平静默 | 若协议强制清空两端状态，将 RX 复位电平同步至 TX 域作为边沿检测器的同步屏蔽门控，且源端复位脉宽 ≥3 个目标时钟周期 |

```systemverilog
// 跨频单侧复位 Toggle 保护：复位时也锁存同步电平，避免释放首拍误发脉冲
always_ff @(posedge i_tx_clk) begin
    if (!i_tx_rst_n) begin
        tgl_prev <= tgl_sync;
    end else begin
        tgl_prev <= tgl_sync;
    end
end
// 事件脉冲单独成块（V9）：对端复位期间屏蔽，正常期按同步电平边沿产生单拍脉冲
always_ff @(posedge i_tx_clk) begin
    if (!i_tx_rst_n) begin
        o_evt_pulse <= 1'b0;
    end else if (rst_sync_from_rx) begin
        o_evt_pulse <= 1'b0;   // 对端复位期间屏蔽假事件脉冲
    end else begin
        o_evt_pulse <= tgl_sync ^ tgl_prev;
    end
end
```

- 复位屏蔽信号 `rst_sync_from_rx` 必须经目标域同步器进入，禁止直接跨域组合使用。
- 对齐 `V27` 与 AMD `TIMING-10`：同步链每一级都必须标注 `ASYNC_REG`（至少前两级是 `TIMING-10` 的最低要求，且满足 `V27` 全链检查）；链外中继/复制寄存器不得带该属性。

## 3. AMD XPM Scoped XDC 零冲突铁律

非工程模式（OOC Tcl 流程）下，必须在 `synth_design` 之前调用 `auto_detect_xpm`，Vivado 才会自动挂载各 XPM 宏自带的 Scoped Tcl 约束。本仓 `synth/run_synth.tcl` 模板已在 `read_verilog` 循环之后、`read_xdc` 与 `synth_design` 之前插入 `catch { auto_detect_xpm }`。

用户 XDC 与 XPM 内部 Scoped XDC 最致命的冲突是优先级覆盖（`TIMING-24`）与约束覆写（`XDCC-1`/`XDCC-2`）：

| AMD XPM 宏 | 内部 Scoped Tcl 自动注入约束 | 典型陷阱 | 用户 XDC 零冲突铁律 |
| --- | --- | --- | --- |
| `xpm_cdc_single` / `xpm_cdc_array_single` | `set_false_path`（源端至目标首级同步器） | `src_clk` 与 `dest_clk` 同源/同名时报 `[XPM_CDC_SINGLE: TCL-1000]` | 严禁同钟域例化；勿手写重复 `set_false_path` |
| `xpm_cdc_gray` | `set_max_delay -datapath_only $src_clk_period` + `set_bus_skew min(T_src, T_dst)` | 用户 XDC 对同一时钟对写 `set_clock_groups -asynchronous` 会以最高优先级静默废除该最大延迟与偏斜保护并触发 `TIMING-24` | 凡含该宏的时钟对严禁 `set_clock_groups -asynchronous`；其余纯单 bit 手写异步路径改用路径级 `set_false_path` |
| `xpm_cdc_handshake` | `set_max_delay -datapath_only` + `set_bus_skew`（按 `DEST_SYNC_FF * T_dst`）+ 内部 `create_waiver -type CDC` | 同样会被 `set_clock_groups -asynchronous` 覆盖；内部 waiver 会让 `report_cdc` 隐藏对应行 | 严禁同钟对用异步时钟组；确保顶层时钟定义先于 XPM 约束生效 |
| `xpm_cdc_pulse` | 内部复用单 bit 同步与握手约束 | 时钟未定义时退回默认周期或报 `TCL-1000` | 保证源端脉冲间隔满足目标域握手周转，勿加全局异步组 |
| `xpm_cdc_async_rst` | `set_false_path -through [get_ports -scoped_to_current_instance src_arst] -to [all_registers]` | 源复位带组合逻辑会引入毛刺；覆写内部引脚报 `XDCC-1`/`XDCC-2` | 源端复位须来自寄存器或顶层端口；严禁手写覆盖其内部层次 |
| `xpm_fifo_async` / `xpm_fifo_axis` | 内部嵌套 `xpm_cdc_gray` 与 `xpm_cdc_sync_rst`（自带 `set_max_delay -datapath_only` + `set_bus_skew`） | 全局 `set_clock_groups -asynchronous` 直接导致 `TIMING-24` 并破坏指针格雷码偏斜上限 | 模块与板级 XDC 禁止对 FIFO 读写时钟对设 `set_clock_groups -asynchronous`，改用路径级例外隔离其余单 bit 信号 |
| `xpm_memory_*`（独立双时钟 LUTRAM） | `USE_EMBEDDED_CONSTRAINT = 1` 时自动注入读写跨域 `set_false_path` | 设为 0 会报 `TIMING-6`/`TIMING-7`；`independent_clock` 可能触发可豁免假阳性 `CDC-1` | 异步分布式 RAM 显式设 `.USE_EMBEDDED_CONSTRAINT(1)`，且 RTL 保证读写不同址 |

### 3.1 D4 门禁与 OOC 审计闭环

- `workbench_doctor.py` 的 D4 门禁定义 `XPM_SCOPED_MAXDELAY_MACROS = ("xpm_fifo_async", "xpm_fifo_axis", "xpm_cdc_gray", "xpm_cdc_handshake")`。
- 门禁扫描同模块 `rtl/` 下活动 `.sv`/`.v`/`.svh`（跳过 `arch/`、`_bak_`、`_archive` 及 `tb_*`/`*_tb`/`*_stub`/`*_probe`/`*_tb_cov`，先剥离 `//` 与 `/* */` 注释），命中上述 4 个宏之一且模块 XDC 出现 `set_clock_groups -asynchronous` 时：
  - 时钟数 `max(manifest.clocks, XDC create_clock) ≤ 2`：报 D4 `ERROR`；
  - 时钟数 `> 2`：报 D4 `WARN`，提示人工确认作用域。
- 结论消息必须点名命中的 XPM 宏与 `TIMING-24`，并指示改用路径级 `set_false_path` 替换 `set_clock_groups -asynchronous`。
- OOC 综合日志若出现 `[Synth 8-439]` 且引用 `xpm_*` 模块，`doc update-synth` 判定 `synth.md` 为 `FAIL`，提示确认 `auto_detect_xpm` 与工具库配置。

## 4. 落地与验收

1. 在 `spec/spec.md` 第 6 节登记时钟树、各域复位策略、XPM 宏清单与跨域约束方案。
2. OOC 综合前确认 `run_synth.tcl` 含 `catch { auto_detect_xpm }` 且位于 `synth_design` 之前。
3. 运行 `fsk_wb.py doctor <root> --json`，确认无 D4 XPM-XDC `TIMING-24` 相关告警。
4. 运行 `fsk_wb.py doc update-synth <module>`，确认 `methodology.rpt` 与 `run_synth.log` 无 `TIMING-24`/`[Synth 8-439]` 阻断项。
5. 多时钟模块执行 `synth/report_cdc.tcl`，确认 `report_cdc` 日志中 XPM XDC files applied 且无未约束跨域路径。
