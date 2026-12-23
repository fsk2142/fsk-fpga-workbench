// Minimal elaboration stubs for AMD UNISIM primitives (not synthesizable logic).

module BUFG (
    input  logic I = 1'b0,
    output logic O
);
endmodule

module BUFGCE #(
    parameter CE_TYPE = "SYNC",
    parameter IS_CE_INVERTED = 0,
    parameter IS_I_INVERTED = 0,
    parameter SIM_DEVICE = "ULTRASCALE",
    parameter STARTUP_SYNC = "FALSE"
) (
    input  logic I = 1'b0,
    input  logic CE = 1'b0,
    output logic O
);
endmodule

module BUFGCE_DIV #(
    parameter BUFGCE_DIVIDE = 1,
    parameter CE_TYPE = "SYNC",
    parameter HARDSYNC_CLR = "FALSE",
    parameter IS_CE_INVERTED = 0,
    parameter IS_CLR_INVERTED = 0,
    parameter IS_I_INVERTED = 0,
    parameter SIM_DEVICE = "ULTRASCALE"
) (
    input  logic I = 1'b0,
    input  logic CE = 1'b0,
    input  logic CLR = 1'b0,
    output logic O
);
endmodule

module BUFGMUX #(
    parameter CLK_SEL_TYPE = "SYNC",
    parameter IS_I0_INVERTED = 0,
    parameter IS_I1_INVERTED = 0,
    parameter IS_O_INVERTED = 0,
    parameter IS_S_INVERTED = 0
) (
    input  logic I0 = 1'b0,
    input  logic I1 = 1'b0,
    input  logic S = 1'b0,
    output logic O
);
endmodule

module BUFGCTRL #(
    parameter CE_TYPE = "SYNC",
    parameter INIT_OUT = 0,
    parameter IS_CE0_INVERTED = 0,
    parameter IS_CE1_INVERTED = 0,
    parameter IS_I0_INVERTED = 0,
    parameter IS_I1_INVERTED = 0,
    parameter IS_IGNORE0_INVERTED = 0,
    parameter IS_IGNORE1_INVERTED = 0,
    parameter IS_S0_INVERTED = 0,
    parameter IS_S1_INVERTED = 0,
    parameter PRESELECT_I0 = "FALSE",
    parameter PRESELECT_I1 = "FALSE",
    parameter SIM_DEVICE = "7SERIES"
) (
    input  logic I0 = 1'b0,
    input  logic I1 = 1'b0,
    input  logic S0 = 1'b0,
    input  logic S1 = 1'b0,
    input  logic CE0 = 1'b0,
    input  logic CE1 = 1'b0,
    input  logic IGNORE0 = 1'b0,
    input  logic IGNORE1 = 1'b0,
    output logic O
);
endmodule

module BUFR #(
    parameter BUFR_DIVIDE = "BYPASS",
    parameter SIM_DEVICE = "7SERIES"
) (
    input  logic I = 1'b0,
    input  logic CE = 1'b0,
    input  logic CLR = 1'b0,
    output logic O
);
endmodule

module IBUF #(
    parameter CAPACITANCE = "DONT_CARE",
    parameter IBUF_DELAY_VALUE = "0",
    parameter IBUF_LOW_PWR = "TRUE",
    parameter IFD_DELAY_VALUE = "AUTO",
    parameter IOSTANDARD = "DEFAULT",
    parameter IS_I_INVERTED = 0
) (
    input  logic I = 1'b0,
    input  logic IBUFDISABLE = 1'b0,
    input  logic INTERMDISABLE = 1'b0,
    output logic O
);
endmodule

module OBUF #(
    parameter CAPACITANCE = "DONT_CARE",
    parameter DRIVE = 12,
    parameter IOSTANDARD = "DEFAULT",
    parameter IS_I_INVERTED = 0,
    parameter SLEW = "SLOW"
) (
    input  logic I = 1'b0,
    output logic O
);
endmodule

module IOBUF #(
    parameter DRIVE = 12,
    parameter IBUF_DELAY_VALUE = "0",
    parameter IBUF_LOW_PWR = "TRUE",
    parameter IFD_DELAY_VALUE = "AUTO",
    parameter IOSTANDARD = "DEFAULT",
    parameter SLEW = "SLOW"
) (
    input  logic I = 1'b0,
    input  logic T = 1'b0,
    output logic O,
    inout  wire IO
);
endmodule

module IBUFDS #(
    parameter CAPACITANCE = "DONT_CARE",
    parameter DIFF_TERM = "FALSE",
    parameter DQS_BIAS = "FALSE",
    parameter IBUF_DELAY_VALUE = "0",
    parameter IBUF_LOW_PWR = "TRUE",
    parameter IFD_DELAY_VALUE = "AUTO",
    parameter IOSTANDARD = "DEFAULT"
) (
    input  logic I = 1'b0,
    input  logic IB = 1'b0,
    output logic O
);
endmodule

module OBUFDS #(
    parameter CAPACITANCE = "DONT_CARE",
    parameter IOSTANDARD = "DEFAULT",
    parameter SLEW = "SLOW"
) (
    input  logic I = 1'b0,
    output logic O,
    output logic OB
);
endmodule

module IDDR #(
    parameter DDR_CLK_EDGE = "OPPOSITE_EDGE",
    parameter INIT_Q1 = 1'b0,
    parameter INIT_Q2 = 1'b0,
    parameter IS_C_INVERTED = 1'b0,
    parameter IS_D_INVERTED = 1'b0,
    parameter SRTYPE = "SYNC"
) (
    input  logic C = 1'b0,
    input  logic CE = 1'b0,
    input  logic D = 1'b0,
    input  logic R = 1'b0,
    input  logic S = 1'b0,
    output logic Q1,
    output logic Q2
);
endmodule

module ODDR #(
    parameter DDR_CLK_EDGE = "OPPOSITE_EDGE",
    parameter INIT = 1'b0,
    parameter IS_C_INVERTED = 1'b0,
    parameter IS_D1_INVERTED = 1'b0,
    parameter IS_D2_INVERTED = 1'b0,
    parameter SRTYPE = "SYNC"
) (
    input  logic C = 1'b0,
    input  logic CE = 1'b0,
    input  logic D1 = 1'b0,
    input  logic D2 = 1'b0,
    input  logic R = 1'b0,
    input  logic S = 1'b0,
    output logic Q
);
endmodule

module MMCME2_ADV #(
    parameter BANDWIDTH = "OPTIMIZED",
    parameter CLKFBOUT_MULT_F = 5.0,
    parameter CLKFBOUT_PHASE = 0.0,
    parameter CLKFBOUT_USE_FINE_PS = "FALSE",
    parameter CLKIN1_PERIOD = 0.0,
    parameter CLKIN2_PERIOD = 0.0,
    parameter CLKOUT0_DIVIDE_F = 1.0,
    parameter CLKOUT0_DUTY_CYCLE = 0.5,
    parameter CLKOUT0_PHASE = 0.0,
    parameter CLKOUT0_USE_FINE_PS = "FALSE",
    parameter CLKOUT1_DIVIDE = 1,
    parameter CLKOUT1_DUTY_CYCLE = 0.5,
    parameter CLKOUT1_PHASE = 0.0,
    parameter CLKOUT1_USE_FINE_PS = "FALSE",
    parameter CLKOUT2_DIVIDE = 1,
    parameter CLKOUT2_DUTY_CYCLE = 0.5,
    parameter CLKOUT2_PHASE = 0.0,
    parameter CLKOUT2_USE_FINE_PS = "FALSE",
    parameter CLKOUT3_DIVIDE = 1,
    parameter CLKOUT3_DUTY_CYCLE = 0.5,
    parameter CLKOUT3_PHASE = 0.0,
    parameter CLKOUT3_USE_FINE_PS = "FALSE",
    parameter CLKOUT4_CASCADE = "FALSE",
    parameter CLKOUT4_DIVIDE = 1,
    parameter CLKOUT4_DUTY_CYCLE = 0.5,
    parameter CLKOUT4_PHASE = 0.0,
    parameter CLKOUT4_USE_FINE_PS = "FALSE",
    parameter CLKOUT5_DIVIDE = 1,
    parameter CLKOUT5_DUTY_CYCLE = 0.5,
    parameter CLKOUT5_PHASE = 0.0,
    parameter CLKOUT5_USE_FINE_PS = "FALSE",
    parameter CLKOUT6_DIVIDE = 1,
    parameter CLKOUT6_DUTY_CYCLE = 0.5,
    parameter CLKOUT6_PHASE = 0.0,
    parameter CLKOUT6_USE_FINE_PS = "FALSE",
    parameter COMPENSATION = "ZHOLD",
    parameter DIVCLK_DIVIDE = 1,
    parameter [0:0] IS_CLKINSEL_INVERTED = 1'b0,
    parameter [0:0] IS_PSEN_INVERTED = 1'b0,
    parameter [0:0] IS_PSINCDEC_INVERTED = 1'b0,
    parameter [0:0] IS_PWRDWN_INVERTED = 1'b0,
    parameter [0:0] IS_RST_INVERTED = 1'b0,
    parameter REF_JITTER1 = 0.01,
    parameter REF_JITTER2 = 0.01,
    parameter SS_EN = "FALSE",
    parameter SS_MODE = "CENTER_HIGH",
    parameter SS_MOD_PERIOD = 10000,
    parameter STARTUP_WAIT = "FALSE"
) (
    input  logic CLKIN1 = 1'b0,
    input  logic CLKIN2 = 1'b0,
    input  logic CLKINSEL = 1'b1,
    input  logic CLKFBIN = 1'b0,
    output logic CLKFBOUT,
    output logic CLKFBOUTB,
    input  logic PSCLK = 1'b0,
    input  logic PSEN = 1'b0,
    input  logic PSINCDEC = 1'b0,
    output logic PSDONE,
    input  logic DCLK = 1'b0,
    input  logic DEN = 1'b0,
    input  logic DWE = 1'b0,
    input  logic [6:0] DADDR = '0,
    input  logic [15:0] DI = '0,
    output logic [15:0] DO,
    output logic DRDY,
    input  logic RST = 1'b0,
    input  logic PWRDWN = 1'b0,
    output logic CLKOUT0,
    output logic CLKOUT0B,
    output logic CLKOUT1,
    output logic CLKOUT1B,
    output logic CLKOUT2,
    output logic CLKOUT2B,
    output logic CLKOUT3,
    output logic CLKOUT3B,
    output logic CLKOUT4,
    output logic CLKOUT5,
    output logic CLKOUT6,
    output logic CLKINSTOPPED,
    output logic CLKFBSTOPPED,
    output logic LOCKED
);
endmodule

module MMCME4_ADV #(
    parameter BANDWIDTH = "OPTIMIZED",
    parameter CLKFBOUT_MULT_F = 5.0,
    parameter CLKFBOUT_PHASE = 0.0,
    parameter CLKFBOUT_USE_FINE_PS = "FALSE",
    parameter CLKIN1_PERIOD = 0.0,
    parameter CLKIN2_PERIOD = 0.0,
    parameter CLKOUT0_DIVIDE_F = 1.0,
    parameter CLKOUT0_DUTY_CYCLE = 0.5,
    parameter CLKOUT0_PHASE = 0.0,
    parameter CLKOUT0_USE_FINE_PS = "FALSE",
    parameter CLKOUT1_DIVIDE = 1,
    parameter CLKOUT1_DUTY_CYCLE = 0.5,
    parameter CLKOUT1_PHASE = 0.0,
    parameter CLKOUT1_USE_FINE_PS = "FALSE",
    parameter CLKOUT2_DIVIDE = 1,
    parameter CLKOUT2_DUTY_CYCLE = 0.5,
    parameter CLKOUT2_PHASE = 0.0,
    parameter CLKOUT2_USE_FINE_PS = "FALSE",
    parameter CLKOUT3_DIVIDE = 1,
    parameter CLKOUT3_DUTY_CYCLE = 0.5,
    parameter CLKOUT3_PHASE = 0.0,
    parameter CLKOUT3_USE_FINE_PS = "FALSE",
    parameter CLKOUT4_CASCADE = "FALSE",
    parameter CLKOUT4_DIVIDE = 1,
    parameter CLKOUT4_DUTY_CYCLE = 0.5,
    parameter CLKOUT4_PHASE = 0.0,
    parameter CLKOUT4_USE_FINE_PS = "FALSE",
    parameter CLKOUT5_DIVIDE = 1,
    parameter CLKOUT5_DUTY_CYCLE = 0.5,
    parameter CLKOUT5_PHASE = 0.0,
    parameter CLKOUT5_USE_FINE_PS = "FALSE",
    parameter CLKOUT6_DIVIDE = 1,
    parameter CLKOUT6_DUTY_CYCLE = 0.5,
    parameter CLKOUT6_PHASE = 0.0,
    parameter CLKOUT6_USE_FINE_PS = "FALSE",
    parameter COMPENSATION = "AUTO",
    parameter DIVCLK_DIVIDE = 1,
    parameter [0:0] IS_CLKFBIN_INVERTED = 1'b0,
    parameter [0:0] IS_CLKIN1_INVERTED = 1'b0,
    parameter [0:0] IS_CLKIN2_INVERTED = 1'b0,
    parameter [0:0] IS_CLKINSEL_INVERTED = 1'b0,
    parameter [0:0] IS_PSEN_INVERTED = 1'b0,
    parameter [0:0] IS_PSINCDEC_INVERTED = 1'b0,
    parameter [0:0] IS_PWRDWN_INVERTED = 1'b0,
    parameter [0:0] IS_RST_INVERTED = 1'b0,
    parameter REF_JITTER1 = 0.01,
    parameter REF_JITTER2 = 0.01,
    parameter SS_EN = "FALSE",
    parameter SS_MODE = "CENTER_HIGH",
    parameter SS_MOD_PERIOD = 10000,
    parameter STARTUP_WAIT = "FALSE"
) (
    output logic CDDCDONE,
    input  logic CDDCREQ = 1'b0,
    input  logic CLKIN1 = 1'b0,
    input  logic CLKIN2 = 1'b0,
    input  logic CLKINSEL = 1'b1,
    input  logic CLKFBIN = 1'b0,
    output logic CLKFBOUT,
    output logic CLKFBOUTB,
    input  logic PSCLK = 1'b0,
    input  logic PSEN = 1'b0,
    input  logic PSINCDEC = 1'b0,
    output logic PSDONE,
    input  logic DCLK = 1'b0,
    input  logic DEN = 1'b0,
    input  logic DWE = 1'b0,
    input  logic [6:0] DADDR = '0,
    input  logic [15:0] DI = '0,
    output logic [15:0] DO,
    output logic DRDY,
    input  logic RST = 1'b0,
    input  logic PWRDWN = 1'b0,
    output logic CLKOUT0,
    output logic CLKOUT0B,
    output logic CLKOUT1,
    output logic CLKOUT1B,
    output logic CLKOUT2,
    output logic CLKOUT2B,
    output logic CLKOUT3,
    output logic CLKOUT3B,
    output logic CLKOUT4,
    output logic CLKOUT5,
    output logic CLKOUT6,
    output logic CLKINSTOPPED,
    output logic CLKFBSTOPPED,
    output logic LOCKED
);
endmodule

module PLLE2_ADV #(
    parameter BANDWIDTH = "OPTIMIZED",
    parameter CLKFBOUT_MULT = 5,
    parameter CLKFBOUT_PHASE = 0.0,
    parameter CLKIN1_PERIOD = 0.0,
    parameter CLKIN2_PERIOD = 0.0,
    parameter CLKOUT0_DIVIDE = 1,
    parameter CLKOUT0_DUTY_CYCLE = 0.5,
    parameter CLKOUT0_PHASE = 0.0,
    parameter CLKOUT1_DIVIDE = 1,
    parameter CLKOUT1_DUTY_CYCLE = 0.5,
    parameter CLKOUT1_PHASE = 0.0,
    parameter CLKOUT2_DIVIDE = 1,
    parameter CLKOUT2_DUTY_CYCLE = 0.5,
    parameter CLKOUT2_PHASE = 0.0,
    parameter CLKOUT3_DIVIDE = 1,
    parameter CLKOUT3_DUTY_CYCLE = 0.5,
    parameter CLKOUT3_PHASE = 0.0,
    parameter CLKOUT4_DIVIDE = 1,
    parameter CLKOUT4_DUTY_CYCLE = 0.5,
    parameter CLKOUT4_PHASE = 0.0,
    parameter CLKOUT5_DIVIDE = 1,
    parameter CLKOUT5_DUTY_CYCLE = 0.5,
    parameter CLKOUT5_PHASE = 0.0,
    parameter COMPENSATION = "ZHOLD",
    parameter DIVCLK_DIVIDE = 1,
    parameter REF_JITTER1 = 0.01,
    parameter REF_JITTER2 = 0.01,
    parameter STARTUP_WAIT = "FALSE"
) (
    input  logic CLKIN1 = 1'b0,
    input  logic CLKIN2 = 1'b0,
    input  logic CLKINSEL = 1'b1,
    input  logic CLKFBIN = 1'b0,
    output logic CLKFBOUT,
    output logic CLKOUT0,
    output logic CLKOUT1,
    output logic CLKOUT2,
    output logic CLKOUT3,
    output logic CLKOUT4,
    output logic CLKOUT5,
    input  logic DCLK = 1'b0,
    input  logic DEN = 1'b0,
    input  logic DWE = 1'b0,
    input  logic [6:0] DADDR = '0,
    input  logic [15:0] DI = '0,
    output logic [15:0] DO,
    output logic DRDY,
    input  logic PWRDWN = 1'b0,
    input  logic RST = 1'b0,
    output logic LOCKED
);
endmodule

module DSP48E1 #(
    parameter LOC = "UNPLACED",
    parameter integer ACASCREG = 1,
    parameter integer ADREG = 1,
    parameter integer ALUMODEREG = 1,
    parameter integer AREG = 1,
    parameter AUTORESET_PATDET = "NO_RESET",
    parameter A_INPUT = "DIRECT",
    parameter integer BCASCREG = 1,
    parameter integer BREG = 1,
    parameter B_INPUT = "DIRECT",
    parameter integer CARRYINREG = 1,
    parameter integer CARRYINSELREG = 1,
    parameter integer CREG = 1,
    parameter integer DREG = 1,
    parameter integer INMODEREG = 1,
    parameter [3:0] IS_ALUMODE_INVERTED = 4'b0000,
    parameter [0:0] IS_CARRYIN_INVERTED = 1'b0,
    parameter [0:0] IS_CLK_INVERTED = 1'b0,
    parameter [4:0] IS_INMODE_INVERTED = 5'b00000,
    parameter [6:0] IS_OPMODE_INVERTED = 7'b0000000,
    parameter [47:0] MASK = 48'h3FFFFFFFFFFF,
    parameter integer MREG = 1,
    parameter integer OPMODEREG = 1,
    parameter [47:0] PATTERN = 48'h000000000000,
    parameter integer PREG = 1,
    parameter SEL_MASK = "MASK",
    parameter SEL_PATTERN = "PATTERN",
    parameter USE_DPORT = "FALSE",
    parameter USE_MULT = "MULTIPLY",
    parameter USE_PATTERN_DETECT = "NO_PATDET",
    parameter USE_SIMD = "ONE48"
) (
    output logic [29:0] ACOUT,
    output logic [17:0] BCOUT,
    output logic CARRYCASCOUT,
    output logic [3:0] CARRYOUT,
    output logic MULTSIGNOUT,
    output logic OVERFLOW,
    output logic [47:0] P,
    output logic PATTERNBDETECT,
    output logic PATTERNDETECT,
    output logic [47:0] PCOUT,
    output logic UNDERFLOW,
    input  logic [29:0] A = '0,
    input  logic [29:0] ACIN = '0,
    input  logic [3:0] ALUMODE = '0,
    input  logic [17:0] B = '0,
    input  logic [17:0] BCIN = '0,
    input  logic [47:0] C = '0,
    input  logic CARRYCASCIN = 1'b0,
    input  logic CARRYIN = 1'b0,
    input  logic [2:0] CARRYINSEL = '0,
    input  logic CEA1 = 1'b0,
    input  logic CEA2 = 1'b0,
    input  logic CEAD = 1'b0,
    input  logic CEALUMODE = 1'b0,
    input  logic CEB1 = 1'b0,
    input  logic CEB2 = 1'b0,
    input  logic CEC = 1'b0,
    input  logic CECARRYIN = 1'b0,
    input  logic CECTRL = 1'b0,
    input  logic CED = 1'b0,
    input  logic CEINMODE = 1'b0,
    input  logic CEM = 1'b0,
    input  logic CEP = 1'b0,
    input  logic CLK = 1'b0,
    input  logic [24:0] D = '0,
    input  logic [4:0] INMODE = '0,
    input  logic MULTSIGNIN = 1'b0,
    input  logic [6:0] OPMODE = '0,
    input  logic [47:0] PCIN = '0,
    input  logic RSTA = 1'b0,
    input  logic RSTALLCARRYIN = 1'b0,
    input  logic RSTALUMODE = 1'b0,
    input  logic RSTB = 1'b0,
    input  logic RSTC = 1'b0,
    input  logic RSTCTRL = 1'b0,
    input  logic RSTD = 1'b0,
    input  logic RSTINMODE = 1'b0,
    input  logic RSTM = 1'b0,
    input  logic RSTP = 1'b0
);
endmodule

module DSP48E2 #(
    parameter LOC = "UNPLACED",
    parameter integer ACASCREG = 1,
    parameter integer ADREG = 1,
    parameter integer ALUMODEREG = 1,
    parameter AMULTSEL = "A",
    parameter integer AREG = 1,
    parameter AUTORESET_PATDET = "NO_RESET",
    parameter AUTORESET_PRIORITY = "RESET",
    parameter A_INPUT = "DIRECT",
    parameter integer BCASCREG = 1,
    parameter BMULTSEL = "B",
    parameter integer BREG = 1,
    parameter B_INPUT = "DIRECT",
    parameter integer CARRYINREG = 1,
    parameter integer CARRYINSELREG = 1,
    parameter integer CREG = 1,
    parameter integer DREG = 1,
    parameter integer INMODEREG = 1,
    parameter [3:0] IS_ALUMODE_INVERTED = 4'b0000,
    parameter [0:0] IS_CARRYIN_INVERTED = 1'b0,
    parameter [0:0] IS_CLK_INVERTED = 1'b0,
    parameter [4:0] IS_INMODE_INVERTED = 5'b00000,
    parameter [8:0] IS_OPMODE_INVERTED = 9'b000000000,
    parameter [0:0] IS_RSTALLCARRYIN_INVERTED = 1'b0,
    parameter [0:0] IS_RSTALUMODE_INVERTED = 1'b0,
    parameter [0:0] IS_RSTA_INVERTED = 1'b0,
    parameter [0:0] IS_RSTB_INVERTED = 1'b0,
    parameter [0:0] IS_RSTCTRL_INVERTED = 1'b0,
    parameter [0:0] IS_RSTC_INVERTED = 1'b0,
    parameter [0:0] IS_RSTD_INVERTED = 1'b0,
    parameter [0:0] IS_RSTINMODE_INVERTED = 1'b0,
    parameter [0:0] IS_RSTM_INVERTED = 1'b0,
    parameter [0:0] IS_RSTP_INVERTED = 1'b0,
    parameter [47:0] MASK = 48'h3FFFFFFFFFFF,
    parameter integer MREG = 1,
    parameter integer OPMODEREG = 1,
    parameter [47:0] PATTERN = 48'h000000000000,
    parameter PREADDINSEL = "A",
    parameter integer PREG = 1,
    parameter [47:0] RND = 48'h000000000000,
    parameter SEL_MASK = "MASK",
    parameter SEL_PATTERN = "PATTERN",
    parameter USE_MULT = "MULTIPLY",
    parameter USE_PATTERN_DETECT = "NO_PATDET",
    parameter USE_SIMD = "ONE48",
    parameter USE_WIDEXOR = "FALSE",
    parameter XORSIMD = "XOR24_48_96"
) (
    output logic [29:0] ACOUT,
    output logic [17:0] BCOUT,
    output logic CARRYCASCOUT,
    output logic [3:0] CARRYOUT,
    output logic MULTSIGNOUT,
    output logic OVERFLOW,
    output logic [47:0] P,
    output logic PATTERNBDETECT,
    output logic PATTERNDETECT,
    output logic [47:0] PCOUT,
    output logic UNDERFLOW,
    output logic [7:0] XOROUT,
    input  logic [29:0] A = '0,
    input  logic [29:0] ACIN = '0,
    input  logic [3:0] ALUMODE = '0,
    input  logic [17:0] B = '0,
    input  logic [17:0] BCIN = '0,
    input  logic [47:0] C = '0,
    input  logic CARRYCASCIN = 1'b0,
    input  logic CARRYIN = 1'b0,
    input  logic [2:0] CARRYINSEL = '0,
    input  logic CEA1 = 1'b0,
    input  logic CEA2 = 1'b0,
    input  logic CEAD = 1'b0,
    input  logic CEALUMODE = 1'b0,
    input  logic CEB1 = 1'b0,
    input  logic CEB2 = 1'b0,
    input  logic CEC = 1'b0,
    input  logic CECARRYIN = 1'b0,
    input  logic CECTRL = 1'b0,
    input  logic CED = 1'b0,
    input  logic CEINMODE = 1'b0,
    input  logic CEM = 1'b0,
    input  logic CEP = 1'b0,
    input  logic CLK = 1'b0,
    input  logic [26:0] D = '0,
    input  logic [4:0] INMODE = '0,
    input  logic MULTSIGNIN = 1'b0,
    input  logic [8:0] OPMODE = '0,
    input  logic [47:0] PCIN = '0,
    input  logic RSTA = 1'b0,
    input  logic RSTALLCARRYIN = 1'b0,
    input  logic RSTALUMODE = 1'b0,
    input  logic RSTB = 1'b0,
    input  logic RSTC = 1'b0,
    input  logic RSTCTRL = 1'b0,
    input  logic RSTD = 1'b0,
    input  logic RSTINMODE = 1'b0,
    input  logic RSTM = 1'b0,
    input  logic RSTP = 1'b0
);
endmodule
