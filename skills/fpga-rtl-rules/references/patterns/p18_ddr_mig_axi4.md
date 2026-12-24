# P18 DDR4 MIG 与 AXI4 集成：校准门控、非对齐窄突发 WSTRB 与多 Outstanding 边界

> profiles: MEM_FIFO, BUS_PROTO | 触发：DDR4 MIG 用户接口集成、校准前请求封锁、非对齐/窄突发字节车道移位与多 Outstanding 响应重排

## 1. 适用与前置条件

| 机制 | 确定性硬件语义 | 典型错法与事故机理 |
| --- | --- | --- |
| **校准完成门控** | MIG `init_calib_complete` 同 `ui_clk` 域可直接寄存门控；跨时钟域必须先经 2 级 `(* ASYNC_REG = "TRUE" *)` 同步（V27/M19b） | 校准未完成即发 `awvalid/arvalid`，导致总线挂死、读写全错甚至 MIG 状态机异常 |
| **上游反压封锁** | 校准完成前同步封锁全部 `awvalid`/`arvalid` 与上游 `s_ready`，禁止提前握手吞包 | 只封锁主通道不封锁 `s_ready`，上游提前丢包或残留有效拍 |
| **非对齐起始地址** | `awaddr[2:0]` 作为 64-bit 总线 3-bit 字节车道偏移，用 3 级常量移位桶形网络替代宽动态移位（M17b） | 直接 `wdata << {addr[2:0], 3'b000}` 触发 64-bit 动态移位告警并浪费 LUT |
| **窄突发 WSTRB** | 上游已完成跨 64-bit 边界拆分；仅首拍按车道偏移移位并乘 active-high 前导/收尾允许掩码，后续对齐拍不重复移位 | WSTRB 未随首拍移位、后续拍重复移位或掩码极性混用，越界写坏相邻 DDR 单元 |
| **多 Outstanding 门控** | 2-bit 精确加减统计同拍双发/双回；`OS_MAX <= (1 << CNT_W) - 2` 并预留双发裕量，响应回收递减；同 ID 严格保序 | 用 `||` 合并事件导致同拍双发计数漂移或满额仍发射，AXI 从机响应队列溢出 |
| **跨 ID 读回重排** | 按 `rid` 索引 `2^RID_W` 个槽位缓存读数据与有效位，`rready` 仅由目标槽位空闲决定；消费端按 `consume_rid` 读出并清位 | 假定跨 ID 乱序按发序返回，或用非队头 rid 阻塞 MIG R 通道导致重排死锁 |

- 协议前提：本卡面向 MIG 用户接口 AXI4 从机侧的上游主控逻辑，禁止修改 MIG 内部协议接法；默认单 `ui_clk` 域，上游已按 64-bit 边界拆分突发。
- 复位策略：校准门控、车道偏移锁存、Outstanding 计数与重排有效位全部同步低有效复位；`calib_gate_q` 复位为 0 保证上电零请求。
- 不适用：AXI4-Lite 单拍 CSR 访问或小于 8 字节总线宽度的简单外设。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 保持单驱动并保留全部中文注释。

```systemverilog
// ==================== P18-A：MIG init_calib_complete 门控（跨域 2FF ASYNC_REG 后寄存） ====================
(* ASYNC_REG = "TRUE" *) logic calib_meta;
(* ASYNC_REG = "TRUE" *) logic calib_sync;
logic calib_gate_q;
// 校准完成信号若来自非 ui_clk 域先 2 级同步并禁止被综合复制与组合前级（V27/M19b/M19c）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin calib_meta <= 1'b0; end
    else            begin calib_meta <= i_calib_complete; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin calib_sync <= 1'b0; end
    else            begin calib_sync <= calib_meta; end
end
// 同 ui_clk 域直接寄存门控：校准完成前封锁全部 AW/AR 请求与上游 s_ready
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin calib_gate_q <= 1'b0; end
    else            begin calib_gate_q <= calib_sync; end
end
assign m_axi_awvalid = i_awvalid_src && calib_gate_q;
assign m_axi_arvalid = i_arvalid_src && calib_gate_q;
assign o_s_ready     = i_rst_n && i_s_ready_src && calib_gate_q;
// ==================== P18-B：非对齐起始地址与窄突发字节车道移位（64-bit / STRB_W=8） ====================
// 协议约定：上游已完成跨 64-bit 边界拆分，本模块只负责首拍按车道偏移移位
localparam int unsigned STRB_W = 8; // 64-bit 数据总线字节车道数
localparam int unsigned LANE_W = 3; // 3-bit 字节偏移覆盖 8 条车道
logic [LANE_W-1:0]     lane_off_q;
logic                  is_first_beat_q;
logic [63:0]           wdata_s0;
logic [63:0]           wdata_s1;
logic [63:0]           wdata_shifted;
logic [STRB_W-1:0]     wstrb_s0;
logic [STRB_W-1:0]     wstrb_s1;
logic [STRB_W-1:0]     wstrb_shifted;
// 起始地址低 3 位锁存为字节车道偏移，首拍标志在首个 W 握手后清零
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin lane_off_q <= '0; end
    else if ( i_req_load ) begin lane_off_q <= i_awaddr[2:0]; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin is_first_beat_q <= 1'b0; end
    else if ( i_req_load ) begin is_first_beat_q <= 1'b1; end
    else if ( i_w_fire && is_first_beat_q ) begin is_first_beat_q <= 1'b0; end
end
// 3 级常量移位桶形网络：首拍按 lane_off_q 移位，后续对齐拍不重复移位（规避 M17b）
assign wdata_s0      = ( is_first_beat_q && lane_off_q[2] ) ? (i_wdata_aligned << 32) : i_wdata_aligned;
assign wdata_s1      = ( is_first_beat_q && lane_off_q[1] ) ? (wdata_s0 << 16)        : wdata_s0;
assign wdata_shifted = ( is_first_beat_q && lane_off_q[0] ) ? (wdata_s1 << 8)         : wdata_s1;
assign m_axi_wdata   = wdata_shifted;
// WSTRB 仅首拍随车道移位；i_wstrb_lead_en/i_wstrb_tail_en 为 active-high 8-bit 字节允许掩码（中间拍恒为 8'hFF，首/末拍仅屏蔽无效字节）
assign wstrb_s0      = ( is_first_beat_q && lane_off_q[2] ) ? {i_wstrb_aligned[3:0], 4'b0000} : i_wstrb_aligned;
assign wstrb_s1      = ( is_first_beat_q && lane_off_q[1] ) ? {wstrb_s0[5:0], 2'b00}         : wstrb_s0;
assign wstrb_shifted = ( is_first_beat_q && lane_off_q[0] ) ? {wstrb_s1[6:0], 1'b0}         : wstrb_s1;
assign m_axi_wstrb   = wstrb_shifted & i_wstrb_lead_en & i_wstrb_tail_en;
// ==================== P18-C：多 Outstanding 计数门控与跨 ID 读回重排 ====================
localparam int unsigned CNT_W = 4; // 在途计数位宽，须满足 OS_MAX <= (1 << CNT_W) - 2
localparam int unsigned OS_MAX_I = 8; // 本卡最大在途数（示例 8 <= 2^4 - 2，预留双发裕量）
localparam logic [CNT_W-1:0] OS_MAX = CNT_W'(OS_MAX_I); // V34 合规：带基数定宽常量
logic [CNT_W-1:0] os_cnt_q;
logic [1:0]       os_inc;
logic [1:0]       os_dec;
// 2-bit 精确加减：同拍双发/双回各按 0/1/2 计入，绝不因 || 丢失一次事件
assign os_inc = {1'b0, i_aw_fire} + {1'b0, i_ar_fire};
assign os_dec = {1'b0, i_b_fire} + {1'b0, i_r_last_fire};
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        os_cnt_q <= '0;
    end else begin
        os_cnt_q <= os_cnt_q + CNT_W'(os_inc) - CNT_W'(os_dec);
    end
end
// 允许位预留双发裕量：同拍 AW/AR 双发时 os_cnt_q 最多到 OS_MAX，不溢出
assign o_aw_allow = (os_cnt_q <= (OS_MAX - CNT_W'(2'd2))) && calib_gate_q;
assign o_ar_allow = (os_cnt_q <= (OS_MAX - CNT_W'(2'd2))) && calib_gate_q;
// 读回重排缓存：按 rid 索引真实槽位，消费端按 consume_rid 读出并清位
localparam int unsigned RID_W = 2;
localparam int unsigned SLOT_NUM = (1 << RID_W);
logic [SLOT_NUM-1:0] slot_valid_q;
logic [63:0]         rdata_slot_q [0:SLOT_NUM-1];
// 目标 rid 槽位空闲即拉高 rready，避免首拍自锁或用非队头 rid 阻塞 MIG R 通道
assign m_axi_rready = i_rst_n && (!slot_valid_q[i_r_id]);
// 响应落位：仅在 MIG R 拍握手时将数据写入对应 rid 槽位
always_ff @( posedge i_clk ) begin
    if ( i_r_fire ) begin
        rdata_slot_q[i_r_id] <= i_rdata_mig;
    end
end
// 有效位单驱动：MIG R 拍落位与消费握手清位同属一个 always_ff（V9）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        slot_valid_q <= '0;
    end else begin
        if ( o_rsp_valid && i_rsp_ready ) begin
            slot_valid_q[i_consume_rid] <= 1'b0;
        end
        if ( i_r_fire ) begin
            slot_valid_q[i_r_id] <= 1'b1;
        end
    end
end
// 消费端：槽位有效时输出对应 rid 的缓存数据
assign o_rsp_valid = i_rst_n && slot_valid_q[i_consume_rid] && calib_gate_q;
assign o_rsp_data  = rdata_slot_q[i_consume_rid];
```

- 宽总线数据移位采用 3 级常量移位桶形网络（`<< 32`/`<< 16`/`<< 8`），实测 0 `M17b`；若位宽升到 128-bit 请同步扩展为 4 级并保持移位量为常量。
- 重排缓存深度必须为 `2^RID_W`；每个 `rid` 独立槽位，消费端按 `consume_rid` 读取并在握手时清位，避免非队头 `rid` 阻塞 MIG R 通道。

## 3. 禁区与反例

```systemverilog
// 反例：校准未完成即发请求，且 64-bit 数据用动态移位直接触发 M17b 与 WSTRB 错位
assign m_axi_awvalid = i_awvalid_src;
assign wdata_shifted = i_wdata_aligned << {i_awaddr[2:0], 3'b000};
assign m_axi_wstrb   = i_wstrb_aligned;
```

- `V9`：校准同步链、门控、车道偏移、Outstanding 计数与重排有效位必须各自单驱动 `always_ff`。
- `V27`/`M19b`/`M19c`：跨域 `init_calib_complete` 必须先经 2 级 `ASYNC_REG` 同步且禁止组合前级与综合复制。
- `M17a`/`M17b`/`M23a`：禁止 32 位 `int` 参与硬件下标与比较；64-bit 动态移位改用常量桶形网络。
- `V34`：常量用带基数定宽形式，`$clog2` 与位宽参数须保留边界守卫（V28/M28）。
- `M29a`/`M29b`：DDR 三态/双向引脚只能在顶层或 `rtl/arch/` 通过 `IOBUF` 隔离，内部模块禁止 `inout` 与 `1'bz`。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，迁入片段并按 `V9` 拆分全部寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁；语义检查确认 0 `serious` 且无 `M17b`/`M19b`/`M29a`/`M29b`。
3. 仿真覆盖校准未完成封锁、跨域同步、非对齐起始地址、窄突发末拍收尾、在途满额反压与跨 ID 乱序回包。
4. OOC 与板级实现后执行 `fsk_wb.py doc update-impl <board_prj>`，核对 DDR 时序与校准完成门控路径。
