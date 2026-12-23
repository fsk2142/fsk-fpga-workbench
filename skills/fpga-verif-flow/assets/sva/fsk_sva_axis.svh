// ============================================================================
// fsk_sva_axis.svh - AXI-Stream 协议断言与覆盖属性（inline include，兼容 QuestaSim 2024.1）
// 使用方式：在 testbench 中 `include "fsk_sva_axis.svh" 并例化 fsk_sva_axis 模块。
// 每条 assert property 均配对非空洞的 cover property，便于 vcover 统计断言覆盖。
// ============================================================================
module fsk_sva_axis #(
    parameter int DATA_W = 8
) (
    input logic              i_clk,
    input logic              i_rst_n,
    input logic              i_tvalid,
    input logic              i_tready,
    input logic              i_tlast,
    input logic [DATA_W-1:0] i_tdata
);

    // 反压期间 VALID 与载荷必须保持不变（AXI-Stream 稳定性规则）
    property p_axis_stable_under_backpressure;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_tvalid && !i_tready) |=> (i_tvalid && $stable({i_tlast, i_tdata}));
    endproperty
    a_axis_stable_under_backpressure: assert property (p_axis_stable_under_backpressure)
        else $error("[fsk_sva_axis] 反压期间 tvalid/tdata/tlast 发生变化");
    c_axis_stable_under_backpressure: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_tvalid && !i_tready) ##1 (i_tvalid && $stable({i_tlast, i_tdata}))
    );

    // VALID 有效时载荷不得出现未知态
    property p_axis_no_unknown_when_valid;
        @(posedge i_clk) disable iff (!i_rst_n)
        i_tvalid |-> (!$isunknown(i_tdata) && !$isunknown(i_tlast));
    endproperty
    a_axis_no_unknown_when_valid: assert property (p_axis_no_unknown_when_valid)
        else $error("[fsk_sva_axis] tvalid 有效时 tdata/tlast 出现 X/Z");
    c_axis_no_unknown_when_valid: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_tvalid && !$isunknown(i_tdata) && !$isunknown(i_tlast)
    );

    // VALID 不得在无握手时自行撤销（counter 建议：valid 一旦拉高需保持到 ready）
    property p_axis_valid_hold_until_ready;
        @(posedge i_clk) disable iff (!i_rst_n)
        (i_tvalid && !i_tready) |=> i_tvalid;
    endproperty
    a_axis_valid_hold_until_ready: assert property (p_axis_valid_hold_until_ready)
        else $error("[fsk_sva_axis] 未握手却撤销 tvalid");
    c_axis_valid_hold_until_ready: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_tvalid && !i_tready ##1 (i_tvalid && i_tready)
    );

    // 至少完成一次带 tlast 的包尾握手（非空洞覆盖）
    a_axis_packet_last_handshake_cover: cover property (
        @(posedge i_clk) disable iff (!i_rst_n)
        i_tvalid && i_tready && i_tlast
    );

endmodule
