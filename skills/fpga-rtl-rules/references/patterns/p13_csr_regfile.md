# P13 AXI4-Lite CSR 寄存器堆、W1C 硬件优先、Shadow 提交与原子快照

> profiles: BUS_PROTO, CTRL_FSM | 触发：AXI4-Lite 寄存器堆、W1C 硬件优先冲突、W1P 脉冲、Shadow 提交与 64-bit 原子快照

## 1. 适用与前置条件

| 机制 | 确定性硬件语义 | 典型错法与事故机理 |
| --- | --- | --- |
| **W1C 硬件优先** | `irq_stat_q <= (irq_stat_q & ~w1c_clr_mask) \| i_hw_evt_set`，同拍冲突硬件置位严格胜出 | 软件清零覆盖同拍硬件事件，中断永久丢失 |
| **W1P 单拍自清** | 写 1 仅拉高 1 拍内部触发脉冲，次拍自动回 0，读回恒 0 | 忘记次拍清零演变为电平锁存，硬件被重复触发 |
| **Shadow 原子提交** | 控制域写 `shadow_cfg_q`，写 CTRL 置 `shadow_dirty_q`，帧首 `i_frame_sof` 单拍切换 `active_cfg_q` | 运行中途覆盖多寄存器参数，同一帧出现半新半旧配置 |
| **64-bit 原子快照** | 读低字同拍将高字锁入 `cnt64_hi_snap_q`，随后读高字返回快照 | 分两次直读活计数器，在 32 位进位沿读出撕裂值 |
| **未映射地址响应** | 参数 `UNMAPPED_SLVERR=1` 返回 `SLVERR`，`=0` 返回 `OKAY` 且读回 `0`（DECERR 仅归互连默认从机） | 漏回 `BVALID/RVALID` 导致总线永久挂死，或从机越权返回 DECERR |
| **饱和统计计数** | 到达全 1 上限即锁定不再回绕（`cnt64_q != '1`） | 位数溢出回绕归零，长期运行累积故障被掩盖 |

- 协议前提：AMBA AXI4-Lite 合法允许从机等待 `AWVALID && WVALID` 同时到达后再置位 `AWREADY/WREADY`；`BVALID/RVALID` 严禁组合依赖 `BREADY/RREADY`。
- 跨异步域提交：本卡仅覆盖同域 Shadow 切换；跨时钟域原子提交直接衔接 P10 的 4 相握手/XPM CDC，禁止裸跨域采样多比特配置；全部控制/状态寄存器同步低有效复位。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成标准十节骨架，迁入时按 `V9` 保持单驱动并保留全部中文注释。

```systemverilog
// 落盘前先执行 fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register 生成标准十节骨架，再迁入本单驱动核心片段
// 参数说明：UNMAPPED_SLVERR=1 未映射地址返回 SLVERR，=0 返回 OKAY 且读回 0
localparam logic [ADDR_W-1:0] ADDR_CTRL   = ADDR_W'('h00); // 控制脉冲与 Shadow 提交
localparam logic [ADDR_W-1:0] ADDR_STAT   = ADDR_W'('h04); // W1C 粘滞中断状态
localparam logic [ADDR_W-1:0] ADDR_CFG    = ADDR_W'('h08); // RW Shadow 配置
localparam logic [ADDR_W-1:0] ADDR_CNT_LO = ADDR_W'('h10); // 64 位饱和计数低字
localparam logic [ADDR_W-1:0] ADDR_CNT_HI = ADDR_W'('h14); // 高字快照
// AXI4-Lite 合法前提：可等 AWVALID 与 WVALID 同拍到达再置 READY；
// BVALID/RVALID 只由寄存器驱动，严禁组合依赖 READY（满足 M11）。
assign wr_fire = i_rst_n && s_axil_awvalid && s_axil_wvalid && (!bvalid_q);
assign rd_fire = i_rst_n && s_axil_arvalid && (!rvalid_q);
assign s_axil_awready = wr_fire; // 组合 ready 受复位门控（满足 M25）
assign s_axil_wready  = wr_fire; // 与 AWREADY 同拍接受写数据
assign s_axil_arready = rd_fire; // 读地址同拍接受
// 命中译码与字节掩码：纯连续赋值单驱动，未映射偏移由响应逻辑统一处理（V9/M22）
assign wr_addr_hit = (s_axil_awaddr == ADDR_CTRL) || (s_axil_awaddr == ADDR_STAT) || (s_axil_awaddr == ADDR_CFG);
assign rd_addr_hit = (s_axil_araddr == ADDR_CTRL) || (s_axil_araddr == ADDR_STAT) || (s_axil_araddr == ADDR_CFG)
                  || (s_axil_araddr == ADDR_CNT_LO) || (s_axil_araddr == ADDR_CNT_HI);
assign wr_bit_mask = {{8{s_axil_wstrb[3]}}, {8{s_axil_wstrb[2]}}, {8{s_axil_wstrb[1]}}, {8{s_axil_wstrb[0]}}};
assign w1c_clr_mask = (wr_fire && (s_axil_awaddr == ADDR_STAT)) ? (s_axil_wdata & wr_bit_mask) : 32'h0000_0000;
// W1C 硬件置位优先：同拍软件清零与硬件事件冲突时硬件事件严格胜出
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin irq_stat_q <= 32'h0000_0000; end
    else            begin irq_stat_q <= (irq_stat_q & (~w1c_clr_mask)) | i_hw_evt_set; end
end
// W1P 单拍自清脉冲：写 1 当拍有效，次拍自动回 0，读回恒 0
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin start_pulse_q <= 1'b0; end
    else            begin start_pulse_q <= wr_fire && (s_axil_awaddr == ADDR_CTRL)
                                               && s_axil_wstrb[0] && s_axil_wdata[0]; end
end
// Shadow 配置写入：按字节选通更新，运行期不直接驱动核心（V9 单驱动）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin shadow_cfg_q <= 32'h0000_0000; end
    else if ( wr_fire && (s_axil_awaddr == ADDR_CFG) ) begin
        shadow_cfg_q <= (shadow_cfg_q & (~wr_bit_mask)) | (s_axil_wdata & wr_bit_mask);
    end
end
// Shadow 提交标志：写 CTRL[1] 置位，帧首 i_frame_sof 单拍原子提交后清零
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin shadow_dirty_q <= 1'b0; end
    else if ( wr_fire && (s_axil_awaddr == ADDR_CTRL)
              && s_axil_wstrb[0] && s_axil_wdata[1] ) begin
        shadow_dirty_q <= 1'b1;
    end else if ( i_frame_sof && shadow_dirty_q ) begin
        shadow_dirty_q <= 1'b0;
    end
end
// 帧首原子切换 active 配置：跨异步域请直接衔接 P10 握手提交，禁止裸跨域
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin active_cfg_q <= 32'h0000_0000; end
    else if ( i_frame_sof && shadow_dirty_q ) begin
        active_cfg_q <= shadow_cfg_q;
    end
end
// 64 位饱和统计计数：到达全 1 上限即锁定不再回绕，避免长期累积故障被清零
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin cnt64_q <= 64'h0000_0000_0000_0000; end
    else if ( i_evt_inc && (cnt64_q != 64'hFFFF_FFFF_FFFF_FFFF) ) begin
        cnt64_q <= cnt64_q + 64'h0000_0000_0000_0001;
    end
end
// 读低字锁存高字快照：防止 32 位进位沿撕裂连续两次读取（原子快照语义）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin cnt64_hi_snap_q <= 32'h0000_0000; end
    else if ( rd_fire && (s_axil_araddr == ADDR_CNT_LO) ) begin
        cnt64_hi_snap_q <= cnt64_q[63:32];
    end
end
// 写响应通道与未映射响应码：BVALID 仅置位/握手清零（M11），SLVERR 为 2'b10
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin bvalid_q <= 1'b0; end
    else if ( wr_fire ) begin bvalid_q <= 1'b1; end
    else if ( bvalid_q && s_axil_bready ) begin bvalid_q <= 1'b0; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin bresp_q <= 2'b00; end
    else if ( wr_fire ) begin bresp_q <= ((!wr_addr_hit) && UNMAPPED_SLVERR) ? 2'b10 : 2'b00; end
end
// 读响应通道与响应码：RVALID 仅置位/握手清零（M11），未映射地址读回 0
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rvalid_q <= 1'b0; end
    else if ( rd_fire ) begin rvalid_q <= 1'b1; end
    else if ( rvalid_q && s_axil_rready ) begin rvalid_q <= 1'b0; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rresp_q <= 2'b00; end
    else if ( rd_fire ) begin rresp_q <= ((!rd_addr_hit) && UNMAPPED_SLVERR) ? 2'b10 : 2'b00; end
end
// 读数据全打拍：读低字同拍锁存高字快照，未映射地址读回 0
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin rdata_q <= 32'h0000_0000; end
    else if ( rd_fire ) begin
        case (s_axil_araddr)
            ADDR_CTRL   : begin rdata_q <= {30'h0000_0000, shadow_dirty_q, 1'b0}; end
            ADDR_STAT   : begin rdata_q <= irq_stat_q;                            end
            ADDR_CFG    : begin rdata_q <= shadow_cfg_q;                          end
            ADDR_CNT_LO : begin rdata_q <= cnt64_q[31:0];                         end
            ADDR_CNT_HI : begin rdata_q <= cnt64_hi_snap_q;                       end
            default     : begin rdata_q <= 32'h0000_0000;                         end
        endcase
    end
end
```

- 写 STAT 的 `w1c_clr_mask` 采用字节选通，读 CTRL 返回 `shadow_dirty_q` 供软件确认提交状态。
- 跨异步域原子提交必须复用 P10 的握手路径；运行期热复位后需重新写 CTRL 提交配置。

## 3. 禁区与反例

```systemverilog
// 反例：软件 W1C 覆盖同拍硬件置位，且未映射地址漏回响应导致总线挂死
always_ff @( posedge i_clk ) begin
    if ( wr_fire ) irq_stat_q <= irq_stat_q & (~w1c_clr_mask);
end
```

- `V9`：中断状态、W1P 脉冲、Shadow 寄存器、计数器与读写响应必须各自单驱动。
- `M11`/`M22`/`M25`：`BVALID/RVALID` 严禁组合依赖 `BREADY/RREADY`；译码全覆盖不推断锁存器；组合 `AWREADY/WREADY/ARREADY` 受 `i_rst_n` 门控。
- `V34`：地址常量使用带基数形式如 `ADDR_W'('h00)`，禁止裸十进制位宽强转。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成十节骨架，迁入片段并按 `V9` 核对每个寄存器唯一驱动。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真覆盖 W1C 同拍冲突、W1P 单拍宽度、Shadow 帧首提交、64 位进位沿原子快照、未映射读写响应与反压停顿；OOC 综合后执行 `fsk_wb.py doc update-synth` 检查逻辑级数。
