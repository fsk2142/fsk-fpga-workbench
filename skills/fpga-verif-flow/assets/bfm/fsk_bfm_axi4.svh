// ============================================================================
// fsk_bfm_axi4.svh - AXI4 从端 BFM（inline include，兼容 QuestaSim 2024.1）
// 支持：可配置 outstanding 深度、SLVERR 注入、随机响应延迟。
// ============================================================================
module fsk_bfm_axi4 #(
    parameter int ADDR_W = 32,
    parameter int DATA_W = 64,
    parameter int ID_W   = 4
) (
    input  logic                i_clk,
    input  logic                i_rst_n,
    // 写地址通道
    input  logic                i_awvalid,
    output logic                o_awready,
    input  logic [ADDR_W-1:0]   i_awaddr,
    input  logic [7:0]          i_awlen,
    input  logic [2:0]          i_awsize,
    input  logic [1:0]          i_awburst,
    input  logic [ID_W-1:0]     i_awid,
    // 写数据通道
    input  logic                i_wvalid,
    output logic                o_wready,
    input  logic [DATA_W-1:0]   i_wdata,
    input  logic [DATA_W/8-1:0] i_wstrb,
    input  logic                i_wlast,
    input  logic [ID_W-1:0]     i_wid,
    // 写响应通道
    output logic                o_bvalid,
    input  logic                i_bready,
    output logic [1:0]          o_bresp,
    output logic [ID_W-1:0]     o_bid,
    // 读地址通道
    input  logic                i_arvalid,
    output logic                o_arready,
    input  logic [ADDR_W-1:0]   i_araddr,
    input  logic [7:0]          i_arlen,
    input  logic [2:0]          i_arsize,
    input  logic [1:0]          i_arburst,
    input  logic [ID_W-1:0]     i_arid,
    // 读数据通道
    output logic                o_rvalid,
    input  logic                i_rready,
    output logic [1:0]          o_rresp,
    output logic [DATA_W-1:0]   o_rdata,
    output logic [ID_W-1:0]     o_rid,
    output logic                o_rlast
);

    // 可配置 BFM 参数
    int max_outstanding;
    bit inject_slverr;
    int min_delay_cycles;
    int max_delay_cycles;
    int outstanding_count;
    int read_pending_count;
    logic [ID_W-1:0] awid_q[$];

    initial begin
        max_outstanding  = 8;
        inject_slverr    = 1'b0;
        min_delay_cycles = 0;
        max_delay_cycles = 4;
        outstanding_count = 0;
        read_pending_count = 0;
        awid_q.delete();
        o_awready = 1'b0;
        o_wready  = 1'b0;
        o_bvalid  = 1'b0;
        o_bresp   = 2'b00;
        o_bid     = '0;
        o_arready = 1'b0;
        o_rvalid  = 1'b0;
        o_rresp   = 2'b00;
        o_rdata   = '0;
        o_rid     = '0;
        o_rlast   = 1'b0;
    end

    // 配置 slave 行为：outstanding 深度、SLVERR 注入与随机延迟区间
    task automatic configure(
        input int i_max_outstanding,
        input bit i_inject_slverr,
        input int i_min_delay,
        input int i_max_delay
    );
        max_outstanding  = (i_max_outstanding > 0) ? i_max_outstanding : 1;
        inject_slverr    = i_inject_slverr;
        min_delay_cycles = (i_min_delay >= 0) ? i_min_delay : 0;
        max_delay_cycles = (i_max_delay >= min_delay_cycles) ? i_max_delay : min_delay_cycles;
    endtask

    // 计算本次响应随机延迟（包含配置区间）
    function automatic int pick_delay();
        if (max_delay_cycles <= min_delay_cycles)
            return min_delay_cycles;
        return $urandom_range(min_delay_cycles, max_delay_cycles);
    endfunction

    // 响应状态选择：可按配置注入 SLVERR
    function automatic logic [1:0] pick_resp();
        if (inject_slverr && ($urandom_range(0, 1) == 1))
            return 2'b10;
        return 2'b00;
    endfunction

    // 接收一次写事务并返回 B 响应（带随机延迟与 SLVERR 注入）
    task automatic respond_write(input logic [ID_W-1:0] i_id);
        int delay_cycles;
        delay_cycles = pick_delay();
        o_awready = 1'b0;
        o_wready  = 1'b0;
        repeat (delay_cycles) @(posedge i_clk);
        @(negedge i_clk);
        o_bid    = i_id;
        o_bresp  = pick_resp();
        o_bvalid = 1'b1;
        do begin
            @(posedge i_clk);
        end while (!i_bready);
        @(negedge i_clk);
        o_bvalid = 1'b0;
    endtask

    // 接收一次读事务并返回 R 数据（按 ARLEN 逐拍返回，末拍拉高 o_rlast）
    task automatic respond_read(
        input logic [ID_W-1:0] i_id,
        input logic [DATA_W-1:0] i_data,
        input logic [7:0] i_len
    );
        int delay_cycles;
        int beat;
        delay_cycles = pick_delay();
        o_arready = 1'b0;
        repeat (delay_cycles) @(posedge i_clk);
        for (beat = 0; beat <= i_len; beat = beat + 1) begin
            @(negedge i_clk);
            o_rid    = i_id;
            o_rdata  = i_data + beat;
            o_rresp  = pick_resp();
            o_rvalid = 1'b1;
            o_rlast  = (beat == i_len);
            do begin
                @(posedge i_clk);
            end while (!i_rready);
            if (o_rvalid && i_rready && o_rlast) begin
                if (read_pending_count > 0)
                    read_pending_count = read_pending_count - 1;
            end
            @(negedge i_clk);
            o_rvalid = 1'b0;
            o_rlast  = 1'b0;
        end
    endtask

    // 简化从端主循环：按实际完成事务数收敛（支持 AW/W 分拍），退出前排空所有已受理 AW 的 W 通道防死锁
    task automatic run_slave(input int i_transactions);
        int completed;
        logic [ID_W-1:0] wr_id;
        completed = 0;
        while ((completed < i_transactions) || (awid_q.size() > 0)) begin
            @(negedge i_clk);
            o_awready = ((completed < i_transactions) && (outstanding_count < max_outstanding)) ? 1'b1 : 1'b0;
            o_wready  = ((awid_q.size() > 0) || ((completed < i_transactions) && (outstanding_count < max_outstanding))) ? 1'b1 : 1'b0;
            o_arready = ((completed < i_transactions) && (read_pending_count < max_outstanding)) ? 1'b1 : 1'b0;
            @(posedge i_clk);
            if (i_awvalid && o_awready) begin
                outstanding_count = outstanding_count + 1;
                awid_q.push_back(i_awid);
            end
            if (i_wvalid && o_wready && i_wlast) begin
                if (awid_q.size() > 0) begin
                    wr_id = awid_q.pop_front();
                end else begin
                    wr_id = i_awid;
                end
                respond_write(wr_id);
                if (outstanding_count > 0)
                    outstanding_count = outstanding_count - 1;
                completed = completed + 1;
            end
            if (i_arvalid && o_arready) begin
                read_pending_count = read_pending_count + 1;
                respond_read(i_arid, {DATA_W{1'b0}}, i_arlen);
                completed = completed + 1;
            end
        end
        @(negedge i_clk);
        o_awready = 1'b0;
        o_wready  = 1'b0;
        o_arready = 1'b0;
    endtask

endmodule
