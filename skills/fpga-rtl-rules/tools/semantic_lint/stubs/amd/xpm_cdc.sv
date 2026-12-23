// Minimal elaboration stubs for AMD XPM CDC macros (not synthesizable logic).
// Inputs carry defaults so optional macro ports never create M04 noise on user code.

module xpm_cdc_single #(
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer SIM_ASSERT_CHK = 0,
    parameter integer SRC_INPUT_REG = 1,
    parameter integer VERSION = 0
) (
    input  logic src_clk = 1'b0,
    input  logic src_in = 1'b0,
    input  logic dest_clk = 1'b0,
    output logic dest_out
);
endmodule

module xpm_cdc_array_single #(
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer SIM_ASSERT_CHK = 0,
    parameter integer SRC_INPUT_REG = 1,
    parameter integer WIDTH = 2,
    parameter integer VERSION = 0
) (
    input  logic src_clk = 1'b0,
    input  logic [WIDTH-1:0] src_in = '0,
    input  logic dest_clk = 1'b0,
    output logic [WIDTH-1:0] dest_out
);
endmodule

module xpm_cdc_gray #(
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer REGISTER_OUT = 0,
    parameter integer SIM_ASSERT_CHK = 0,
    parameter integer WIDTH = 3,
    parameter integer VERSION = 0
) (
    input  logic src_clk = 1'b0,
    input  logic [WIDTH-1:0] src_in_bin = '0,
    input  logic dest_clk = 1'b0,
    output logic [WIDTH-1:0] dest_out_bin
);
endmodule

module xpm_cdc_handshake #(
    parameter integer DEST_EXT_HSK = 0,
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer SIM_ASSERT_CHK = 0,
    parameter integer SRC_SYNC_FF = 4,
    parameter integer WIDTH = 1,
    parameter integer VERSION = 0
) (
    input  logic src_clk = 1'b0,
    input  logic [WIDTH-1:0] src_in = '0,
    input  logic src_send = 1'b0,
    input  logic src_arst = 1'b0,
    input  logic dest_clk = 1'b0,
    input  logic dest_rcv = 1'b0,
    input  logic dest_ack = 1'b0,
    input  logic dest_arst = 1'b0,
    output logic src_rcv,
    output logic dest_send,
    output logic dest_req,
    output logic [WIDTH-1:0] dest_out
);
endmodule

module xpm_cdc_pulse #(
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer REGISTER_OUT = 0,
    parameter integer SIM_ASSERT_CHK = 0,
    parameter integer VERSION = 0
) (
    input  logic src_clk = 1'b0,
    input  logic src_pulse = 1'b0,
    input  logic src_rst = 1'b0,
    input  logic dest_clk = 1'b0,
    input  logic dest_rst = 1'b0,
    output logic dest_pulse
);
endmodule

module xpm_cdc_async_rst #(
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer RST_ACTIVE_HIGH = 0,
    parameter integer VERSION = 0
) (
    input  logic src_arst = 1'b0,
    input  logic dest_clk = 1'b0,
    output logic dest_arst
);
endmodule

module xpm_cdc_sync_rst #(
    parameter integer DEST_SYNC_FF = 4,
    parameter integer INIT = 1,
    parameter integer INIT_SYNC_FF = 0,
    parameter integer SIM_ASSERT_CHK = 0,
    parameter integer VERSION = 0
) (
    input  logic src_rst = 1'b0,
    input  logic dest_clk = 1'b0,
    output logic dest_rst
);
endmodule
