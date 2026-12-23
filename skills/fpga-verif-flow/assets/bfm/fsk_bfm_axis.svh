// ============================================================================
// fsk_bfm_axis.svh - AXI-Stream 主端 BFM（inline include，兼容 QuestaSim 2024.1）
// 提供：4 档反压、背靠背突发、单拍传输、传输中复位 等场景任务。
// 用法：`include "fsk_bfm_axis.svh" 后例化并调用对应 task。
// ============================================================================
module fsk_bfm_axis #(
    parameter int DATA_W = 8
) (
    input  logic              i_clk,
    input  logic              i_tready,
    output logic              o_rst_n,
    output logic              o_tvalid,
    output logic              o_tlast,
    output logic [DATA_W-1:0] o_tdata
);

    int unsigned beat_seq;

    initial begin
        o_rst_n  = 1'b0;
        o_tvalid = 1'b0;
        o_tlast  = 1'b0;
        o_tdata  = '0;
        beat_seq = 0;
    end

    // 复位激励：保持指定周期后释放
    task automatic apply_reset(input int i_cycles);
        o_tvalid = 1'b0;
        o_tlast  = 1'b0;
        o_rst_n  = 1'b0;
        repeat (i_cycles) @(posedge i_clk);
        @(negedge i_clk);
        o_rst_n = 1'b1;
    endtask

    // 发送单拍并等待 ready 握手
    task automatic send_beat(input logic [DATA_W-1:0] i_data, input logic i_last);
        @(negedge i_clk);
        o_tvalid = 1'b1;
        o_tdata  = i_data;
        o_tlast  = i_last;
        do begin
            @(posedge i_clk);
        end while (!i_tready);
        @(negedge i_clk);
        o_tvalid = 1'b0;
        o_tlast  = 1'b0;
        beat_seq = beat_seq + 1;
    endtask

    // 背靠背连续发送多拍（无空拍）
    task automatic run_back_to_back(input int i_beats);
        int idx;
        for (idx = 0; idx < i_beats; idx = idx + 1) begin
            @(negedge i_clk);
            o_tvalid = 1'b1;
            o_tdata  = DATA_W'(beat_seq);
            o_tlast  = (idx == i_beats - 1);
            do begin
                @(posedge i_clk);
            end while (!i_tready);
            beat_seq = beat_seq + 1;
        end
        @(negedge i_clk);
        o_tvalid = 1'b0;
        o_tlast  = 1'b0;
    endtask

    // 单拍短包场景（用于最小包长边界验证）
    task automatic run_single_beat(input logic [DATA_W-1:0] i_data);
        send_beat(i_data, 1'b1);
    endtask

    // 4 档反压场景：tier 0=无反压，1=偶发，2=频繁，3=极端长反压
    // 由 testbench 侧 ready 发生器按 tier 控制，本任务连续发送 4 拍覆盖各档位。
    task automatic run_four_tier_backpressure(input logic [DATA_W-1:0] i_data_base);
        int tier;
        for (tier = 0; tier < 4; tier = tier + 1) begin
            send_beat(i_data_base + DATA_W'(tier), 1'b0);
        end
        send_beat(i_data_base + DATA_W'(4), 1'b1);
    endtask

    // 传输中复位：先拉高 VALID 再异步复位，验证恢复后首拍行为
    task automatic run_mid_flight_reset(input logic [DATA_W-1:0] i_data);
        @(negedge i_clk);
        o_tvalid = 1'b1;
        o_tdata  = i_data;
        o_tlast  = 1'b0;
        repeat (2) @(posedge i_clk);
        @(negedge i_clk);
        o_rst_n  = 1'b0;
        o_tvalid = 1'b0;
        repeat (2) @(posedge i_clk);
        @(negedge i_clk);
        o_rst_n = 1'b1;
    endtask

endmodule
