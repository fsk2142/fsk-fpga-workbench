# P04 DSP48E1/E2/DSP58 流水乘加与超原生位宽级联

> profiles: DATAPATH | 触发：DSP48E1/E2/DSP58 乘加或超原生位宽级联

## 1. 适用与前置条件

| 项 | 7 系列 DSP48E1 | UltraScale+ DSP48E2 | Versal DSP58 |
| --- | --- | --- | --- |
| 原生有符号乘 | 25 × 18 | 27 × 18 | 27 × 24（无符号有效 26 × 23） |
| 累加输出宽 | 48 bit | 48 bit | 58 bit（兼容 48 bit） |
| 内部复位约束 | 仅同步复位，无 Set | 仅同步复位，无 Set | 允许全链统一同步或统一异步，严禁混用且无 Set |
| 扩展模式 | 基础 SIMD | 增强 SIMD + 宽 XOR | INT8 3×(9×8) 点积、2×DSP58 18b 复数、DSP58E5 FP32/FP16 |

- 位宽预算：预加后 `A_W + 1 ≤ 27`（US+/Versal）或 `≤ 25`（7S）；`B_W ≤ 24`（Versal）或 `≤ 18`（7S/US+）。
- 输出预算：`P_W ≥ A_W + B_W + 1` 且不超过器件原生 P 位宽；超原生位宽按每级 17 bit 移位步进级联。
- 流水预算：`AREG/BREG/DREG/ADREG/MREG/PREG` 完整吸收，单拍只保留一段原生乘加；≥250 MHz 必须显式保留每级 `PREG`。
- 不适用：运行期非常量除法（见 P05）、需要异步清零乘积寄存器的设计。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 全流水预加乘加骨架：DSP 内部流水寄存器统一无复位以利硬核吸收
localparam int unsigned M_W = A_W + B_W + 1;
logic [3:0]            vld_pipe;
logic [2:0]            clr_pipe;
logic signed [A_W-1:0] a_s0;
logic signed [A_W-1:0] d_s0;
logic signed [B_W-1:0] b_s0;
logic signed [B_W-1:0] b_s1;
logic signed [A_W:0]   ad_s1;
logic signed [M_W-1:0] mult_s2;
logic signed [P_W-1:0] mult_ext;
logic signed [P_W-1:0] acc_s3;
// PIPE: 控制流水：有效位随数据逐拍对齐
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        vld_pipe <= 4'b0000;
    end else begin
        vld_pipe <= {vld_pipe[2:0], i_vld};
    end
end
// PIPE: 控制流水：累加清零标志随数据逐拍对齐
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        clr_pipe <= 3'b000;
    end else begin
        clr_pipe <= {clr_pipe[1:0], i_acc_clr};
    end
end
// PIPE: 数据流水链：严禁异步复位与置 1，否则阻断硬核吸收
always_ff @(posedge i_clk) begin
    a_s0 <= i_a;
end
always_ff @(posedge i_clk) begin
    d_s0 <= i_d;
end
always_ff @(posedge i_clk) begin
    b_s0 <= i_b;
end
always_ff @(posedge i_clk) begin
    ad_s1 <= $signed({a_s0[A_W-1], a_s0}) + $signed({d_s0[A_W-1], d_s0});
end
always_ff @(posedge i_clk) begin
    b_s1 <= b_s0;
end
always_ff @(posedge i_clk) begin
    mult_s2 <= ad_s1 * b_s1;
end
// 显式符号扩展到 P 位宽，杜绝隐式位宽与符号告警
assign mult_ext = $signed({{(P_W-M_W){mult_s2[M_W-1]}}, mult_s2});
// PIPE: 累加级：仅同步复位，首拍按清零标志装载乘积
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        acc_s3 <= '0;
    end else if (vld_pipe[2]) begin
        acc_s3 <= clr_pipe[2] ? mult_ext : (acc_s3 + mult_ext);
    end
end
assign o_vld = vld_pipe[3];
assign o_p   = acc_s3;
```

- 超原生位宽：32 × 32 有符号需 4 颗 DSP 级联，每级显式保留 1 拍 `PREG`，高段操作数补齐对称延迟。
- 输入流水链可加 `(* srl_style = "register" *)` 防止被压缩为 SRL 而破坏硬核吸收。
- Versal 统一异步复位仅允许全链一致使用，禁止一部分同步、一部分异步混用。

## 3. 禁区与反例

```systemverilog
// 反例：乘积级加异步复位导致 DSP 退化，且中间乘积被提前截断
always_ff @(posedge i_clk or negedge i_rst_n) begin
    if (!i_rst_n) mult_s2 <= '0;
    else          mult_s2 <= (a_s0 * b_s0)[A_W+B_W-1:0];
end
```

- `V24`：复位分支独立优先书写，禁止把异步复位与业务清零揉进同一条件。
- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `R16`：边沿过程必须使用 `<=`，组合符号扩展用 `=`，不得混用赋值写法。
- `V34`：位宽强转禁用裸十进制，如 `M_W'(1)`，应写 `M_W'(1'b1)`。
- `R09`：例化 DSP 原语或子模块时使用显式具名端口连接，禁止 `.*` 通配。
- `V23`：`if/else` 分支必须带 `begin/end`，即使仅含一条赋值语句。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，再迁入本片段并按 `V9` 隔离带复位控制位与无复位 DSP 数据流水。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. OOC 综合后执行 `fsk_wb.py doc update-synth`，检查 `run_synth.log` 中 DSP 映射表 `MREG=1` 且 `PREG=1`。
4. 核对 `utilization.rpt` 中 DSP 数量与设计预算一致，检查 `timing_summary.rpt` 中乘加路径逻辑级数。
5. 若为 7S/UltraScale+，确认无异步复位乘积寄存器；若为 Versal，确认全链统一复位策略。
