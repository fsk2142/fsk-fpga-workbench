// ============================================================================
// fsk_bfm_axil.svh - AXI-Lite 主端 BFM（inline include，兼容 QuestaSim 2024.1）
// 覆盖：AW 先于 W、W 先于 AW、同拍 AW+W、随机 BREADY/RREADY 延迟。
// ============================================================================
module fsk_bfm_axil (
    input  logic        i_clk,
    input  logic        i_rst_n,
    // 写地址通道
    output logic        o_awvalid,
    output logic [31:0] o_awaddr,
    input  logic        i_awready,
    // 写数据通道
    output logic        o_wvalid,
    output logic [31:0] o_wdata,
    output logic [3:0]  o_wstrb,
    input  logic        i_wready,
    // 写响应通道
    input  logic        i_bvalid,
    input  logic [1:0]  i_bresp,
    output logic        o_bready,
    // 读地址通道
    output logic        o_arvalid,
    output logic [31:0] o_araddr,
    input  logic        i_arready,
    // 读响应通道
    input  logic        i_rvalid,
    input  logic [1:0]  i_rresp,
    input  logic [31:0] i_rdata,
    output logic        o_rready
);

    // 初始化所有请求为无效
    task automatic init_bus();
        o_awvalid = 1'b0;
        o_awaddr  = 32'd0;
        o_wvalid  = 1'b0;
        o_wdata   = 32'd0;
        o_wstrb   = 4'hF;
        o_bready  = 1'b0;
        o_arvalid = 1'b0;
        o_araddr  = 32'd0;
        o_rready  = 1'b0;
    endtask

    // 写事务公共收尾：随机延迟拉高 BREADY 等待 BVALID
    task automatic wait_write_response();
        int stall;
        stall = $urandom_range(0, 4);
        repeat (stall) @(posedge i_clk);
        @(negedge i_clk);
        o_bready = 1'b1;
        do begin
            @(posedge i_clk);
        end while (!i_bvalid);
        @(negedge i_clk);
        o_bready = 1'b0;
    endtask

    // 场景 1：AW 先于 W（间隔 1~3 拍）
    task automatic write_aw_before_w(input logic [31:0] i_addr, input logic [31:0] i_data);
        @(negedge i_clk);
        o_awvalid = 1'b1;
        o_awaddr  = i_addr;
        do begin
            @(posedge i_clk);
        end while (!i_awready);
        @(negedge i_clk);
        o_awvalid = 1'b0;
        repeat ($urandom_range(1, 3)) @(posedge i_clk);
        @(negedge i_clk);
        o_wvalid = 1'b1;
        o_wdata  = i_data;
        o_wstrb  = 4'hF;
        do begin
            @(posedge i_clk);
        end while (!i_wready);
        @(negedge i_clk);
        o_wvalid = 1'b0;
        wait_write_response();
    endtask

    // 场景 2：W 先于 AW
    task automatic write_w_before_aw(input logic [31:0] i_addr, input logic [31:0] i_data);
        @(negedge i_clk);
        o_wvalid = 1'b1;
        o_wdata  = i_data;
        o_wstrb  = 4'hF;
        do begin
            @(posedge i_clk);
        end while (!i_wready);
        @(negedge i_clk);
        o_wvalid = 1'b0;
        repeat ($urandom_range(1, 3)) @(posedge i_clk);
        @(negedge i_clk);
        o_awvalid = 1'b1;
        o_awaddr  = i_addr;
        do begin
            @(posedge i_clk);
        end while (!i_awready);
        @(negedge i_clk);
        o_awvalid = 1'b0;
        wait_write_response();
    endtask

    // 场景 3：同拍 AW+W（AW/W 独立握手，各自 ready 到达后立即撤销 valid）
    task automatic write_same_cycle_aw_w(input logic [31:0] i_addr, input logic [31:0] i_data);
        bit aw_done;
        bit w_done;
        aw_done = 1'b0;
        w_done  = 1'b0;
        @(negedge i_clk);
        o_awvalid = 1'b1;
        o_awaddr  = i_addr;
        o_wvalid  = 1'b1;
        o_wdata   = i_data;
        o_wstrb   = 4'hF;
        while (!(aw_done && w_done)) begin
            @(posedge i_clk);
            if (o_awvalid && i_awready) begin
                aw_done = 1'b1;
            end
            if (o_wvalid && i_wready) begin
                w_done = 1'b1;
            end
            @(negedge i_clk);
            if (aw_done) begin
                o_awvalid = 1'b0;
            end
            if (w_done) begin
                o_wvalid = 1'b0;
            end
        end
        wait_write_response();
    endtask

    // 场景 4：读事务 + 随机 BREADY/RREADY 干扰
    task automatic read_random_ready(input logic [31:0] i_addr, input int i_cycles);
        int cyc;
        @(negedge i_clk);
        o_arvalid = 1'b1;
        o_araddr  = i_addr;
        do begin
            @(posedge i_clk);
        end while (!i_arready);
        @(negedge i_clk);
        o_arvalid = 1'b0;
        for (cyc = 0; cyc < i_cycles; cyc = cyc + 1) begin
            @(negedge i_clk);
            o_rready = ($urandom_range(0, 3) != 0);
            @(posedge i_clk);
            if (i_rvalid && o_rready) begin
                cyc = i_cycles;
            end
        end
        @(negedge i_clk);
        o_rready = 1'b0;
    endtask

endmodule
