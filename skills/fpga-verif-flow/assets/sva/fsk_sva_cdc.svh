// ============================================================================
// fsk_sva_cdc.svh - CDC 断言与覆盖属性（Gray 指针 onehot0、握手稳定、脉冲宽度）
// 适用：异步 FIFO 指针、xpm_cdc_* 边界或手写两级触发器同步器验证。
// ============================================================================
module fsk_sva_cdc #(
    parameter int PTR_W = 4
) (
    input logic             i_clk_a,
    input logic             i_rst_a_n,
    input logic             i_clk_b,
    input logic             i_rst_b_n,
    input logic [PTR_W-1:0] i_gray_ptr_a,
    input logic [PTR_W-1:0] i_gray_ptr_b,
    input logic             i_req,
    input logic             i_ack,
    input logic [7:0]       i_data,
    input logic             i_pulse_a,
    input logic             i_pulse_b
);

    // 1) 源时钟域 Gray 指针每次只翻转 1 位（$onehot0 约束）
    property p_cdc_gray_onehot0;
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        $onehot0(i_gray_ptr_a ^ $past(i_gray_ptr_a));
    endproperty
    a_cdc_gray_onehot0: assert property (p_cdc_gray_onehot0)
        else $error("[fsk_sva_cdc] 源域 Gray 指针跳变翻转超过 1 位");
    c_cdc_gray_onehot0: cover property (
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        $onehot0(i_gray_ptr_a ^ $past(i_gray_ptr_a)) &&
        (i_gray_ptr_a != $past(i_gray_ptr_a))
    );

    // 1b) 目的时钟域采样到的 Gray 指针不得未知（快转慢时钟可能合法跨多步）
    property p_cdc_gray_known_b;
        @(posedge i_clk_b) disable iff (!i_rst_b_n)
        !$isunknown(i_gray_ptr_b);
    endproperty
    a_cdc_gray_known_b: assert property (p_cdc_gray_known_b)
        else $error("[fsk_sva_cdc] 目的域采样 Gray 指针出现 X/Z");
    c_cdc_gray_known_b: cover property (
        @(posedge i_clk_b) disable iff (!i_rst_b_n)
        !$isunknown(i_gray_ptr_b) && (i_gray_ptr_b != '0)
    );

    // 2) 四相握手：REQ 拉高后在 ACK 到达前保持 REQ 与数据稳定
    property p_cdc_handshake_stable;
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        (i_req && !i_ack) |=> (i_req && $stable(i_data));
    endproperty
    a_cdc_handshake_stable: assert property (p_cdc_handshake_stable)
        else $error("[fsk_sva_cdc] 握手期间 REQ 或数据发生变化");
    c_cdc_handshake_stable: cover property (
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        (i_req && !i_ack) ##1 (i_req && $stable(i_data) && i_ack)
    );

    // 3) 脉冲同步器输出仅持续 1 个目的时钟周期
    property p_cdc_pulse_single_cycle;
        @(posedge i_clk_b) disable iff (!i_rst_b_n)
        i_pulse_b |=> !i_pulse_b;
    endproperty
    a_cdc_pulse_single_cycle: assert property (p_cdc_pulse_single_cycle)
        else $error("[fsk_sva_cdc] 脉冲同步输出超过 1 个 clk_b 周期");
    c_cdc_pulse_single_cycle: cover property (
        @(posedge i_clk_b) disable iff (!i_rst_b_n)
        i_pulse_b ##1 !i_pulse_b
    );

    // 4) 单拍源脉冲宽度检查：源域脉冲仅保持 1 个 clk_a 周期（非空洞覆盖）
    property p_cdc_pulse_source_width;
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        i_pulse_a |=> !i_pulse_a;
    endproperty
    a_cdc_pulse_source_width: assert property (p_cdc_pulse_source_width)
        else $error("[fsk_sva_cdc] 源域脉冲宽度超过 1 个 clk_a 周期");
    c_cdc_pulse_source_width: cover property (
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        i_pulse_a ##1 !i_pulse_a
    );

    // 5) 完成一次 REQ/ACK 完整握手覆盖
    a_cdc_handshake_cover: cover property (
        @(posedge i_clk_a) disable iff (!i_rst_a_n)
        i_req && i_ack
    );

endmodule
