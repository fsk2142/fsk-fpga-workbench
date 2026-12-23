// ============================================================================
// fsk_sva_axi4.svh - AXI4 协议关键约束（inline include，兼容 QuestaSim 2024.1）
// 覆盖：16 位无溢出 4KB 边界检查、WRAP 长度/对齐、WLAST 拍数、WSTRB 对齐、
// 以及无幽灵 BID/RID 响应（契约：支持 AW 先于或同拍于 W 握手）。每条断言均配非空洞 cover property。
// ============================================================================
module fsk_sva_axi4 #(
    parameter int ADDR_W = 32,
    parameter int DATA_W = 64
) (
    input logic                i_clk,
    input logic                i_rst_n,
    input logic                i_awvalid,
    input logic                i_awready,
    input logic [ADDR_W-1:0]   i_awaddr,
    input logic [7:0]          i_awlen,
    input logic [2:0]          i_awsize,
    input logic [1:0]          i_awburst,
    input logic                i_wvalid,
    input logic                i_wready,
    input logic [DATA_W-1:0]   i_wdata,
    input logic [DATA_W/8-1:0] i_wstrb,
    input logic                i_wlast,
    input logic                i_bvalid,
    input logic                i_bready,
    input logic [3:0]          i_bid,
    input logic                i_arvalid,
    input logic                i_arready,
    input logic [ADDR_W-1:0]   i_araddr,
    input logic [7:0]          i_arlen,
    input logic [2:0]          i_arsize,
    input logic [1:0]          i_arburst,
    input logic                i_rvalid,
    input logic                i_rready,
    input logic                i_rlast,
    input logic [3:0]          i_rid
);

    localparam int unsigned BUS_BYTES = DATA_W / 8;

    // 使用 17 位地址窗口计算末地址，避免 12 位截断/溢出导致的 4KB 边界漏判
    logic [16:0] w_arb_end_addr;
    logic [16:0] r_arb_end_addr;
    assign w_arb_end_addr = {5'd0, i_awaddr[11:0]}
                            + (({9'd0, i_awlen} + 17'd1) << i_awsize);
    assign r_arb_end_addr = {5'd0, i_araddr[11:0]}
                            + (({9'd0, i_arlen} + 17'd1) << i_arsize);

    // 未完成事务计数（粗粒度，仅用于幽灵响应断言与覆盖）
    logic [7:0] w_outstanding;
    logic [7:0] r_outstanding;
    logic       r_burst_done;
    // R 通道按突发计完成：仅在最后一拍（RLAST）握手时回收一笔在途读事务
    assign r_burst_done = i_rvalid && i_rready && i_rlast;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            w_outstanding <= 8'd0;
            r_outstanding <= 8'd0;
        end else begin
            if (i_awvalid && i_awready && !(i_bvalid && i_bready))
                w_outstanding <= w_outstanding + 8'd1;
            else if (!(i_awvalid && i_awready) && i_bvalid && i_bready && w_outstanding != 8'd0)
                w_outstanding <= w_outstanding - 8'd1;
            if (i_arvalid && i_arready && !r_burst_done)
                r_outstanding <= r_outstanding + 8'd1;
            else if (!(i_arvalid && i_arready) && r_burst_done && r_outstanding != 8'd0)
                r_outstanding <= r_outstanding - 8'd1;
        end
    end

    // 在途写突发队列：记录每笔 AW 的 awlen / awsize / awburst / 起始地址
    logic [7:0]  awlen_q[$];
    logic [2:0]  awsize_q[$];
    logic [1:0]  awburst_q[$];
    logic [11:0] awaddr_q[$];
    logic [8:0]  w_beat_cnt;

    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            awlen_q.delete();
            awsize_q.delete();
            awburst_q.delete();
            awaddr_q.delete();
            w_beat_cnt <= 9'd0;
        end else begin
            if (i_awvalid && i_awready) begin
                awlen_q.push_back(i_awlen);
                awsize_q.push_back(i_awsize);
                awburst_q.push_back(i_awburst);
                awaddr_q.push_back(i_awaddr[11:0]);
            end
            if (i_wvalid && i_wready && (awlen_q.size() > 0)) begin
                if (w_beat_cnt == {1'b0, awlen_q[0]}) begin
                    w_beat_cnt <= 9'd0;
                    void'(awlen_q.pop_front());
                    void'(awsize_q.pop_front());
                    void'(awburst_q.pop_front());
                    void'(awaddr_q.pop_front());
                end else begin
                    w_beat_cnt <= w_beat_cnt + 9'd1;
                end
            end
        end
    end

    // 当前 W 拍对应的活动 AW 信息与有效字节通道窗口
    logic        w_active_valid;
    logic [7:0]  w_active_len;
    logic [2:0]  w_active_size;
    logic [1:0]  w_active_burst;
    logic [11:0] w_active_addr;
    logic [8:0]  w_active_beat;
    logic [11:0] w_wrap_mask;
    logic [11:0] w_active_beat_addr;
    logic [8:0]  w_active_lane;
    logic [DATA_W/8-1:0] w_strb_mask;

    always_comb begin
        w_active_valid = 1'b0;
        w_active_len = 8'd0;
        w_active_size = 3'd0;
        w_active_burst = 2'b01;
        w_active_addr = 12'd0;
        w_active_beat = 9'd0;
        if (awlen_q.size() > 0) begin
            w_active_valid = 1'b1;
            w_active_len = awlen_q[0];
            w_active_size = awsize_q[0];
            w_active_burst = awburst_q[0];
            w_active_addr = awaddr_q[0];
            w_active_beat = w_beat_cnt;
        end else if (i_awvalid && i_awready) begin
            // 同拍 AW+W 零延迟握手：直接采用当拍 AW 通道信息
            w_active_valid = 1'b1;
            w_active_len = i_awlen;
            w_active_size = i_awsize;
            w_active_burst = i_awburst;
            w_active_addr = i_awaddr[11:0];
            w_active_beat = 9'd0;
        end
        w_wrap_mask = (({4'd0, w_active_len} + 12'd1) << w_active_size) - 12'd1;
        // 按突发类型计算当前拍地址：FIXED 恒定、WRAP 窗口回绕、INCR 后续拍按拍宽对齐
        if (w_active_burst == 2'b00) begin
            w_active_beat_addr = w_active_addr;
        end else if (w_active_burst == 2'b10) begin
            w_active_beat_addr = (w_active_addr & ~w_wrap_mask)
                                 | ((w_active_addr + (w_active_beat << w_active_size)) & w_wrap_mask);
        end else if (w_active_beat == 9'd0) begin
            w_active_beat_addr = w_active_addr;
        end else begin
            w_active_beat_addr = (w_active_addr & ~((12'd1 << w_active_size) - 12'd1))
                                 + (w_active_beat << w_active_size);
        end
        w_active_lane = w_active_beat_addr & (BUS_BYTES - 1);
        w_strb_mask = '0;
        if (w_active_valid) begin
            for (int b = 0; b < DATA_W/8; b++) begin
                if ((b >= w_active_lane) && (b < (w_active_lane + (1 << w_active_size)))) begin
                    w_strb_mask[b] = 1'b1;
                end
            end
        end
    end

    // 1) 4KB 边界检查仅针对 INCR 突发（FIXED 不检查，WRAP 由长度/对齐约束保证）
    property p_axi4_aw_no_4kb_cross;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_awvalid && i_awready && (i_awburst == 2'b01)) |-> (w_arb_end_addr <= 17'd4096);
    endproperty
    a_axi4_aw_no_4kb_cross: assert property (p_axi4_aw_no_4kb_cross)
        else $error("[fsk_sva_axi4] AW INCR 突发跨越 4KB 边界");
    c_axi4_aw_no_4kb_cross: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_awvalid && i_awready && (i_awburst == 2'b01)) && (w_arb_end_addr <= 17'd4096)
    );

    property p_axi4_ar_no_4kb_cross;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_arvalid && i_arready && (i_arburst == 2'b01)) |-> (r_arb_end_addr <= 17'd4096);
    endproperty
    a_axi4_ar_no_4kb_cross: assert property (p_axi4_ar_no_4kb_cross)
        else $error("[fsk_sva_axi4] AR INCR 突发跨越 4KB 边界");
    c_axi4_ar_no_4kb_cross: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_arvalid && i_arready && (i_arburst == 2'b01)) && (r_arb_end_addr <= 17'd4096)
    );

    // 2) WRAP 突发长度仅允许 2/4/8/16 拍，且起始地址按拍宽对齐（对齐 WRAP 不跨 4KB）
    property p_axi4_aw_wrap_legal;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_awvalid && i_awready && (i_awburst == 2'b10)) |->
            (((i_awlen == 8'd1) || (i_awlen == 8'd3) ||
              (i_awlen == 8'd7) || (i_awlen == 8'd15)) &&
             ((i_awaddr[11:0] & ((12'd1 << i_awsize) - 12'd1)) == 12'd0));
    endproperty
    a_axi4_aw_wrap_legal: assert property (p_axi4_aw_wrap_legal)
        else $error("[fsk_sva_axi4] WRAP 突发长度或对齐非法");
    c_axi4_aw_wrap_legal: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_awvalid && i_awready) && (i_awburst == 2'b10) &&
        ((i_awlen == 8'd1) || (i_awlen == 8'd3) || (i_awlen == 8'd7) || (i_awlen == 8'd15))
    );

    property p_axi4_ar_wrap_legal;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_arvalid && i_arready && (i_arburst == 2'b10)) |->
            (((i_arlen == 8'd1) || (i_arlen == 8'd3) ||
              (i_arlen == 8'd7) || (i_arlen == 8'd15)) &&
             ((i_araddr[11:0] & ((12'd1 << i_arsize) - 12'd1)) == 12'd0));
    endproperty
    a_axi4_ar_wrap_legal: assert property (p_axi4_ar_wrap_legal)
        else $error("[fsk_sva_axi4] AR WRAP 突发长度或对齐非法");
    c_axi4_ar_wrap_legal: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_arvalid && i_arready) && (i_arburst == 2'b10) &&
        ((i_arlen == 8'd1) || (i_arlen == 8'd3) || (i_arlen == 8'd7) || (i_arlen == 8'd15))
    );

    // 3) WLAST 拍数与在途 AWLEN 严格匹配（在途写突发队列）
    property p_axi4_wlast_matches_awlen;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_wvalid && i_wready) |->
            (w_active_valid && (i_wlast == (w_beat_cnt == {1'b0, w_active_len})));
    endproperty
    a_axi4_wlast_matches_awlen: assert property (p_axi4_wlast_matches_awlen)
        else $error("[fsk_sva_axi4] WLAST 与在途 AWLEN 不匹配");
    c_axi4_wlast_matches_awlen: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_wvalid && i_wready && w_active_valid && i_wlast &&
        (w_beat_cnt == {1'b0, w_active_len})
    );

    // 4) WSTRB 数量与位置必须落在当前拍地址偏移对应的有效字节通道窗口内
    property p_axi4_wstrb_aligned;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_wvalid && w_active_valid) |->
            (($countones(i_wstrb) <= (1 << w_active_size)) &&
             ((i_wstrb & (~w_strb_mask)) == '0));
    endproperty
    a_axi4_wstrb_aligned: assert property (p_axi4_wstrb_aligned)
        else $error("[fsk_sva_axi4] WSTRB 超出当前拍有效字节通道窗口");
    c_axi4_wstrb_aligned: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_wvalid && w_active_valid && ($countones(i_wstrb) <= (1 << w_active_size)) &&
        ((i_wstrb & (~w_strb_mask)) == '0)
    );

    // 5) 无幽灵 BID/RID：响应出现前必须有未完成事务或同拍 AW/AR 握手
    property p_axi4_no_ghost_bid;
        @(posedge i_clk) disable iff (!i_rst_n)
        i_bvalid |-> ((w_outstanding != 8'd0) || (i_awvalid && i_awready));
    endproperty
    a_axi4_no_ghost_bid: assert property (p_axi4_no_ghost_bid)
        else $error("[fsk_sva_axi4] 出现幽灵 B 响应");
    c_axi4_no_ghost_bid: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_bvalid && i_bready && (w_outstanding != 8'd0)
    );

    property p_axi4_no_ghost_rid;
        @(posedge i_clk) disable iff (!i_rst_n)
        i_rvalid |-> ((r_outstanding != 8'd0) || (i_arvalid && i_arready));
    endproperty
    a_axi4_no_ghost_rid: assert property (p_axi4_no_ghost_rid)
        else $error("[fsk_sva_axi4] 出现幽灵 R 响应");
    c_axi4_no_ghost_rid: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_rvalid && i_rready && (r_outstanding != 8'd0)
    );

endmodule
