// ============================================================================
// fsk_sva_axil.svh - AXI-Lite 响应通道协议断言与覆盖属性（inline include）
// 重点约束 BVALID/RVALID 在 BREADY/RREADY 拉高前保持稳定，防止响应丢失。
// ============================================================================
module fsk_sva_axil (
    input logic        i_clk,
    input logic        i_rst_n,
    input logic        i_awvalid,
    input logic        i_awready,
    input logic        i_wvalid,
    input logic        i_wready,
    input logic        i_bvalid,
    input logic        i_bready,
    input logic [1:0]  i_bresp,
    input logic        i_arvalid,
    input logic        i_arready,
    input logic        i_rvalid,
    input logic        i_rready,
    input logic [1:0]  i_rresp,
    input logic [31:0] i_rdata
);

    // 记录在途写请求：AW/W 握手递增，B 响应握手递减（允许多周期 BVALID 延迟）
    logic [7:0] aw_pending;
    logic [7:0] w_pending;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            aw_pending <= 8'd0;
            w_pending  <= 8'd0;
        end else begin
            if (i_awvalid && i_awready && !(i_bvalid && i_bready))
                aw_pending <= aw_pending + 8'd1;
            else if (!(i_awvalid && i_awready) && i_bvalid && i_bready && aw_pending != 8'd0)
                aw_pending <= aw_pending - 8'd1;
            if (i_wvalid && i_wready && !(i_bvalid && i_bready))
                w_pending <= w_pending + 8'd1;
            else if (!(i_wvalid && i_wready) && i_bvalid && i_bready && w_pending != 8'd0)
                w_pending <= w_pending - 8'd1;
        end
    end

    // BVALID 拉高后必须保持到 BREADY 握手，且 BRESP 稳定
    property p_axil_bvalid_stable;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_bvalid && !i_bready) |=> (i_bvalid && $stable(i_bresp));
    endproperty
    a_axil_bvalid_stable: assert property (p_axil_bvalid_stable)
        else $error("[fsk_sva_axil] BVALID 未保持到 BREADY 或 BRESP 变化");
    c_axil_bvalid_stable: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_bvalid && !i_bready) ##1 (i_bvalid && i_bready)
    );

    // RVALID 拉高后必须保持到 RREADY 握手，且 RDATA/RRESP 稳定
    property p_axil_rvalid_stable;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_rvalid && !i_rready) |=> (i_rvalid && $stable({i_rdata, i_rresp}));
    endproperty
    a_axil_rvalid_stable: assert property (p_axil_rvalid_stable)
        else $error("[fsk_sva_axil] RVALID 未保持到 RREADY 或 RDATA/RRESP 变化");
    c_axil_rvalid_stable: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_rvalid && !i_rready) ##1 (i_rvalid && i_rready)
    );

    // 写响应只能在对应 AW/W 握手均已完成之后出现（含零延迟同拍 AW+W 握手）
    property p_axil_no_ghost_bvalid;
        @(posedge i_clk) disable iff (!i_rst_n)
        i_bvalid |-> ((aw_pending > 0 && w_pending > 0) ||
                      ((i_awvalid && i_awready) && (i_wvalid && i_wready)));
    endproperty
    a_axil_no_ghost_bvalid: assert property (p_axil_no_ghost_bvalid)
        else $error("[fsk_sva_axil] 出现无对应写请求的幽灵 BVALID");
    c_axil_no_ghost_bvalid: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_bvalid && i_bready && (aw_pending > 0) && (w_pending > 0)
    );

    // 有效握手覆盖：一次完整写响应与一次完整读响应
    a_axil_write_handshake_cover: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_bvalid && i_bready
    );
    a_axil_read_handshake_cover: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_rvalid && i_rready
    );

endmodule
