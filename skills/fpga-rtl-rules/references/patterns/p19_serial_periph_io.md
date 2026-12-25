# P19 低速板级串行外设：UART 16× 过采样滤波、SPI CPOL/CPHA 采样沿与 I2C 开漏 Clock Stretching

> profiles: SYS_INT, BUS_PROTO | 触发：板级 UART/SPI/I2C 低速串行外设接入、异步引脚滤波、外部 sclk 契约与开漏总线三态隔离

## 1. 适用与前置条件

| 机制 | 确定性硬件语义 | 典型错法与事故机理 |
| --- | --- | --- |
| **UART 2FF 同步** | 异步 `i_uart_rx` 先经 2 级 `(* ASYNC_REG = "TRUE" *)` 同步，空闲高电平复位回高（V27/M19） | 直接采样异步引脚引入亚稳态与毛刺误触发 |
| **16× 过采样参数** | `BAUD_TICK_DIV` 参数化并做下界守卫（`< 2` 钳位到 2，R65），仿真可缩微到 2–16 加速 | 硬编码分频导致长仿真不可达或 `$clog2` 退化 |
| **起始位中点确认** | 检测低电平后等半比特（8/16 拍）中点再次采样确认，仍为低才进入数据位 | 起始毛刺直接触发整帧错收 |
| **帧错粘滞上报** | 停止位中点采样为 0 置位粘滞位，硬件置位优先于软件清零 | 帧错一闪而过或软件清零覆盖同拍硬件置位 |
| **SPI 时钟域契约** | 系统时钟域生成 `sclk_out`，按 `CPOL/CPHA` 组合译码单拍 `sclk_sample_en`/`sclk_shift_en`（V32a） | 把外部 `sclk` 当内部逻辑时钟或用 LUT 门控时钟，引发时序与毛刺问题 |
| **I2C 开漏三线** | 核心只暴露 `i_scl_in`/`o_scl_t` 与 `i_sda_in`/`o_sda_t`，顶层 IOBUF 的 I 端恒接 `1'b0`，释放高阻令 `o_*_t=1'b1`（M29a/M29b） | 模块内部 `inout` 或 `1'bz` 驱动，仿真与网表行为分歧且违反 M29a/M29b |
| **Clock Stretching** | 释放 `o_scl_t=1'b1` 后若同步化 `scl_sync` 为 `1'b0` 则暂停位计数，并配超时看门狗防总线锁死 | 拉伸期间仍计位导致采样错位，或从机长期拉低时整机挂死 |

- 协议前提：SPI 4 种 `CPOL/CPHA` 组合均由系统时钟域单拍使能产生，外部引脚只输出 `o_spi_sclk`；I2C 顶层统一走 P17 的 `IOBUF` 三态隔离点；SCL/SDA 两路异步输入均先经 2FF 同步。
- 复位策略：同步链、过采样计数器、状态机、帧错粘滞位与拉伸看门狗全部同步低有效复位；硬件置位优先于软件清零。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// ==================== P19-A：UART 16× 过采样接收前端（2FF 同步 + 半比特中点确认 + 帧错粘滞） ====================
// 16× 过采样参数守卫（R65）：下界 2 保证 $clog2 合法，仿真可缩微到 2–16 加速
localparam int TICK_DIV_EFF = (BAUD_TICK_DIV < 2) ? 2 : BAUD_TICK_DIV;
localparam int TICK_CNT_W   = (TICK_DIV_EFF <= 1) ? 1 : $clog2(TICK_DIV_EFF);
localparam logic [TICK_CNT_W-1:0] TICK_MAX = TICK_CNT_W'(TICK_DIV_EFF - 1);
logic [TICK_CNT_W-1:0] tick_cnt;
logic baud_tick;
// PIPE: 过采样节拍分频计数器：到达 TICK_MAX 自动回绕，产生单拍 16× 基准节拍
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin tick_cnt <= '0; end
    else if ( tick_cnt == TICK_MAX ) begin tick_cnt <= '0; end
    else begin tick_cnt <= tick_cnt + TICK_CNT_W'(1'b1); end
end
assign baud_tick = (tick_cnt == TICK_MAX);
(* ASYNC_REG = "TRUE" *) logic rx_meta;
(* ASYNC_REG = "TRUE" *) logic rx_sync;
// CDC: 异步串行引脚先经 2 级 ASYNC_REG 同步，空闲高电平且复位回高防误判起始位（V27/M19b）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rx_meta <= 1'b1; end else begin rx_meta <= i_uart_rx; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rx_sync <= 1'b1; end else begin rx_sync <= rx_meta; end
end
typedef enum logic [1:0] { RX_IDLE = 2'b00, RX_START = 2'b01, RX_DATA = 2'b10, RX_STOP = 2'b11 } rx_state_t;
rx_state_t rx_state;
logic [3:0] sample_cnt; logic [2:0] bit_idx; logic [7:0] rx_shift; logic frame_err;
// FSM: 接收状态机：起始位半比特（8/16 拍）中点二次确认，毛刺直接回空闲丢弃
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rx_state <= RX_IDLE; end
    else begin
        case ( rx_state )
            RX_IDLE : begin if ( baud_tick && (rx_sync == 1'b0) ) begin rx_state <= RX_START; end end
            RX_START: begin if ( baud_tick && (sample_cnt == 4'd7) ) begin rx_state <= (rx_sync == 1'b0) ? RX_DATA : RX_IDLE; end end
            RX_DATA : begin if ( baud_tick && (sample_cnt == 4'd15) && (bit_idx == 3'd7) ) begin rx_state <= RX_STOP; end end
            RX_STOP : begin if ( baud_tick && (sample_cnt == 4'd15) ) begin rx_state <= RX_IDLE; end end
            default : begin rx_state <= RX_IDLE; end
        endcase
    end
end
// PIPE: 过采样节拍计数：空闲清零，起始位中点确认归零，数据/停止位每 16 拍采样
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin sample_cnt <= 4'd0; end
    else if ( rx_state == RX_IDLE ) begin sample_cnt <= 4'd0; end
    else if ( baud_tick ) begin
        if ( ((rx_state == RX_START) && (sample_cnt == 4'd7)) || (sample_cnt == 4'd15) ) begin sample_cnt <= 4'd0; end
        else begin sample_cnt <= sample_cnt + 4'd1; end
    end
end
// PIPE: 位序号计数：起始位确认后清 0，数据位中点每拍递增直到第 8 位
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin bit_idx <= 3'd0; end
    else if ( rx_state == RX_IDLE ) begin bit_idx <= 3'd0; end
    else if ( baud_tick && (rx_state == RX_START) && (sample_cnt == 4'd7) ) begin bit_idx <= 3'd0; end
    else if ( baud_tick && (rx_state == RX_DATA) && (sample_cnt == 4'd15) && (bit_idx != 3'd7) ) begin bit_idx <= bit_idx + 3'd1; end
end
// DATA: LSB 先收移位寄存器：在数据位中点采样并右移入高位
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rx_shift <= 8'h00; end
    else if ( (rx_state == RX_DATA) && baud_tick && (sample_cnt == 4'd15) ) begin rx_shift <= {rx_sync, rx_shift[7:1]}; end
end
// CTRL: 帧错粘滞位：停止位中点采样为 0 置位，硬件置位优先于软件清零
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin frame_err <= 1'b0; end
    else if ( baud_tick && (rx_state == RX_STOP) && (sample_cnt == 4'd15) && (rx_sync == 1'b0) ) begin frame_err <= 1'b1; end
    else if ( i_csr_frame_clr ) begin frame_err <= 1'b0; end
end
assign o_rx_data = rx_shift; assign o_frame_err = frame_err;
// ==================== P19-B：SPI 4 种 CPOL/CPHA 模式在系统时钟域生成单拍使能 ====================
// 外部 sclk 仅作引脚输出语义，严禁 LUT 门控时钟或把外部 sclk 当内部逻辑时钟（V32a）
logic sclk_out;
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin sclk_out <= CPOL; end
    else if ( i_spi_tick ) begin sclk_out <= ~sclk_out; end
end
// CPHA=0 前导沿采样/后沿移位，CPHA=1 前导沿移位/后沿采样，4 种组合统一为单拍使能
assign sclk_sample_en = i_spi_tick && ((sclk_out == CPOL) ^ CPHA);
assign sclk_shift_en  = i_spi_tick && ((sclk_out != CPOL) ^ CPHA); assign o_spi_sclk = sclk_out;
// ==================== P19-C：I2C 开漏三线（无 inout/无 1'bz）与 Clock Stretching ====================
// 核心只暴露 i_scl_in/o_scl_t 与 i_sda_in/o_sda_t，顶层 IOBUF 的 I 端恒接 1'b0（开漏 out 恒 0，M29a/M29b）
assign o_scl_t = ~i_scl_drive_low; assign o_sda_t = ~i_sda_drive_low;
(* ASYNC_REG = "TRUE" *) logic scl_meta;
(* ASYNC_REG = "TRUE" *) logic scl_sync;
(* ASYNC_REG = "TRUE" *) logic sda_meta;
(* ASYNC_REG = "TRUE" *) logic sda_sync;
// CDC: SCL 与 SDA 输入各自先经 2 级 ASYNC_REG 同步后再参与采样与拉伸判定（V27/M19b）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin scl_meta <= 1'b1; end else begin scl_meta <= i_scl_in; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin scl_sync <= 1'b1; end else begin scl_sync <= scl_meta; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin sda_meta <= 1'b1; end else begin sda_meta <= i_sda_in; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin sda_sync <= 1'b1; end else begin sda_sync <= sda_meta; end
end
assign o_sda_sync = sda_sync;
localparam int I2C_TO_W = 12; localparam logic [I2C_TO_W-1:0] I2C_TO_MAX = I2C_TO_W'(12'd2000);
logic [I2C_TO_W-1:0] stretch_cnt; logic scl_released; logic stretch_timeout;
// 已释放 SCL（o_scl_t=1'b1）但同步采样仍为低，判定从机拉伸并暂停位计数
assign scl_released    = o_scl_t && (scl_sync == 1'b0);
assign stretch_timeout = (stretch_cnt == I2C_TO_MAX);
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin stretch_cnt <= '0; end
    else if ( scl_released ) begin
        if ( stretch_cnt != I2C_TO_MAX ) begin stretch_cnt <= stretch_cnt + I2C_TO_W'(1'b1); end
    end else begin stretch_cnt <= '0; end
end
// 拉伸或超时期间暂停位推进，防止把拉伸期误计为 SCL 周期或总线永久锁死
assign o_bit_advance     = i_bit_tick && (!scl_released) && (!stretch_timeout);
assign o_stretch_timeout = stretch_timeout;
```
- 仿真将 `BAUD_TICK_DIV` 缩微到 2–16，覆盖起始位毛刺、停止位为 0 帧错与拉伸超时，保证长路径分支在有限窗口内可达。
- SPI 的 `sclk_sample_en`/`sclk_shift_en` 严格互斥；禁止把 `o_spi_sclk` 引回内部逻辑或组合门控时钟。
## 3. 禁区与反例
```systemverilog
// 反例：外部 sclk 被当逻辑时钟、I2C 内部写三态，且起始位不做中点二次确认
always_ff @( posedge i_spi_sclk ) begin rx_shift <= {rx_shift[6:0], i_uart_rx}; end
assign io_sda = i_sda_drive_low ? 1'b0 : 1'bz;
```
- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V27`/`M19b`/`M19c`：2 级同步寄存器必须标注 `(* ASYNC_REG = "TRUE" *)` 且禁止组合前级与综合复制；UART RX、I2C SCL/SDA 同步链命名统一为 `*_meta`/`*_sync`。
- `V32a`/`M25`：禁止组合逻辑门控时钟与把外部 `sclk` 当内部时钟；SPI 采样/移位只用系统时钟域单拍使能。
- `M29a`/`M29b`：内部模块禁止 `inout` 与 `1'bz`，I2C 三态隔离只在顶层通过 P17 `IOBUF` 完成。
- `R65`/`V28`：`BAUD_TICK_DIV` 下界守卫与 `$clog2` 退化保护必须同时保留，仿真缩微不得绕过守卫。
## 4. 落地与验收
1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成十节骨架，迁入片段并按 `V9` 拆分全部寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁；语义检查确认 0 `serious` 且无 `M13`/`M15`/`M17a`/`M29a`/`M29b`。
3. 仿真覆盖起始位毛刺、16× 过采样中点采样、停止位帧错粘滞、SPI 4 种 `CPOL/CPHA` 组合与 I2C Clock Stretching 超时。
4. 上板前按 `fpga-handoff-release` 的 `board-bringup-ila-sop.md` 核查串行引脚与 P17 `IOBUF` 隔离。
