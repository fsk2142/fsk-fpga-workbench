# P09 RGMII / LVDS / SPI 源同步 IDDR/ODDR/IDELAY 与双沿 XDC

> profiles: SYS_INT | 触发：RGMII / LVDS / SPI 源同步 IDDR/ODDR/IDELAY 与双沿 XDC

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 原语隔离 | 物理层封装置于 `rtl/arch/xilinx7/` 或 `rtl/arch/ultrascale_plus/`，向核心暴露单沿同步总线 |
| 7-Series | `IDELAYE2`（32 抽头）+ `IDELAYCTRL` + `IDDR`（`DDR_CLK_EDGE("SAME_EDGE_PIPELINED")`） |
| UltraScale+ | `IDELAYE3`（512 抽头，`DELAY_FORMAT("TIME")`）+ `IDDRE1`（`IS_CB_INVERTED(1'b1)`） |
| 发送侧 | `ODDR`/`ODDRE1` 生成转发时钟与双沿数据，必要时用 `CLOCK_DELAY_GROUP` 锁偏斜 |
| 低速同步 SDR | SPI 等接口在引脚旁放纯打拍寄存器并标注 `(* IOB = "TRUE" *)`，IOB 与引脚间禁止组合逻辑 |
| 不适用 | 纯异步复位引脚或无需双沿采样的低速并行总线 |

- 触发信号：`report_timing` 出现跨沿伪路径漏约束、`check_timing` 报 `partial_input_delay`，或 IDDR 两沿数据不同拍。
- 关键不变量：接收/发送延迟必须成对书写 `-max`/`-min` 与 `-clock_fall -add_delay`，不得只写单沿约束。
- 复位序列：UltraScale+ `IDELAYE3` 复位释放期间保持 `EN_VTC=1`，待 `IDELAYCTRL.RDY == 1` 后再恢复动态 tap 更新。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 接收侧双沿采样：按位 IDDR 将 DDR 总线拆成上下半拍，再寄存到单沿域
(* IOB = "TRUE" *) logic [7:0] rxd_rise_s1;
logic [3:0] rxd_ddr_rise;
logic [3:0] rxd_ddr_fall;
// PIPE: 单沿输出寄存器：直接采样 IDDR 的上下半拍，IOB 与引脚间禁止组合逻辑
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        rxd_rise_s1 <= 8'd0;
    end else begin
        rxd_rise_s1 <= {rxd_ddr_fall, rxd_ddr_rise};
    end
end
// IDDR 按位例化：SAME_EDGE_PIPELINED 消除半拍分离，Q1/Q2 分别接上下半拍
generate
    for (genvar g_i = 0; g_i < 4; g_i++) begin : g_rxd_iddr
        IDDR #(
            .DDR_CLK_EDGE("SAME_EDGE_PIPELINED"),
            .INIT_Q1(1'b0),
            .INIT_Q2(1'b0),
            .SRTYPE("ASYNC")
        ) u_rxd_ddr (
            .Q1(rxd_ddr_rise[g_i]),
            .Q2(rxd_ddr_fall[g_i]),
            .C (i_rgmii_rxc),
            .CE(1'b1),
            .D (i_rgmii_rxd[g_i]),
            .R (1'b0),
            .S (1'b0)
        );
    end
endgenerate
// 发送侧转发时钟 ODDR：同沿输出，D1/D2 固定电平生成时钟
ODDR #(
    .DDR_CLK_EDGE("SAME_EDGE"),
    .INIT(1'b0),
    .SRTYPE("ASYNC")
) u_txc_oddr (
    .Q (o_rgmii_txc),
    .C (i_clk_90),
    .CE(1'b1),
    .D1(1'b1),
    .D2(1'b0),
    .R (1'b0),
    .S (1'b0)
);
assign o_rxd_sync = rxd_rise_s1;
```

```xdc
# === RX 源同步 DDR：RGMII 125 MHz 中心对齐，PHY 侧 +/-0.5 ns 偏斜 ===
create_clock -name rgmii_rx_clk  -period 8.000 [get_ports i_rgmii_rxc]
create_clock -name rgmii_rx_virt -period 8.000
# 成对书写 -max/-min 与 -clock_fall -add_delay，避免 partial_input_delay
set_input_delay -clock rgmii_rx_virt -max  0.500 [get_ports {i_rgmii_rxd[*] i_rgmii_rx_ctl}]
set_input_delay -clock rgmii_rx_virt -min -0.500 [get_ports {i_rgmii_rxd[*] i_rgmii_rx_ctl}]
set_input_delay -clock rgmii_rx_virt -clock_fall -max  0.500 -add_delay [get_ports {i_rgmii_rxd[*] i_rgmii_rx_ctl}]
set_input_delay -clock rgmii_rx_virt -clock_fall -min -0.500 -add_delay [get_ports {i_rgmii_rxd[*] i_rgmii_rx_ctl}]
# 仅保留同沿捕获组合，切除跨沿伪路径
set_false_path -rise_from [get_clocks rgmii_rx_virt] -fall_to [get_clocks rgmii_rx_clk] -setup
set_false_path -fall_from [get_clocks rgmii_rx_virt] -rise_to [get_clocks rgmii_rx_clk] -setup
# === TX 源同步 DDR：0 度数据时钟与 90 度转发时钟，配 CLOCK_DELAY_GROUP ===
create_generated_clock -name rgmii_tx_clk_out -source [get_pins u_txc_oddr/C] -divide_by 1 [get_ports o_rgmii_txc]
set_property CLOCK_DELAY_GROUP rgmii_tx_grp [get_nets {tx_clk_0 tx_clk_90}]
set_output_delay -clock rgmii_tx_clk_out -max  1.000 [get_ports {o_rgmii_txd[*] o_rgmii_tx_ctl}]
set_output_delay -clock rgmii_tx_clk_out -min -1.000 [get_ports {o_rgmii_txd[*] o_rgmii_tx_ctl}]
set_output_delay -clock rgmii_tx_clk_out -clock_fall -max  1.000 -add_delay [get_ports {o_rgmii_txd[*] o_rgmii_tx_ctl}]
set_output_delay -clock rgmii_tx_clk_out -clock_fall -min -1.000 -add_delay [get_ports {o_rgmii_txd[*] o_rgmii_tx_ctl}]
```

- 若采用带 `-waveform` 相移建钟写法，须按实际发射/捕获沿重新核对跨沿假路径与多周期约束。
- 源同步约束完成后以 `report_timing` 与 `check_timing` 复核，确认无漏约束或跨沿误捕获。

## 3. 禁区与反例

```xdc
# 反例：只写单沿 -max，缺少 -min 与 -clock_fall -add_delay，check_timing 漏检跨沿路径
set_input_delay -clock rgmii_rx_virt -max 0.5 [get_ports {i_rgmii_rxd[*]}]
set_output_delay -clock rgmii_tx_clk_out -max 1.0 [get_ports {o_rgmii_txd[*]}]
```

- `V32a`：禁止用组合逻辑门控时钟，时钟使能只走触发器 CE。
- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `R16`：边沿过程用 `<=`，组合赋值用 `=`，禁止混用。
- `V30a`/`V30d`：可综合 RTL 禁止使用 `initial` 与仿真延时语句。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成十节骨架，将原语封装放入对应器件架构目录。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. OOC 综合后运行 `fsk_wb.py doctor --json`，确认 XDC 成对双沿约束与时钟组完整。
4. 仿真覆盖上电复位、随机背压与双沿采样相位，确认 IDDR 上下半拍对齐。
