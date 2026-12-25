# P16 定点数 Qm.n 工程体系与 2D 行缓存 Padding / 同步恢复

> profiles: DATAPATH, MEM_FIFO | 触发：有符号定点 Qm.n 舍入饱和、2D 滑窗边界 Padding 或异常 SOF/EOL 恢复

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 参数守卫（R65） | 必须同时满足 `OUT_W >= 2`、`SHIFT >= 2`、`IN_W - SHIFT >= OUT_W`，从而保证 `RND_W - OUT_W >= 1` |
| 位宽定义 | `RND_W = IN_W - SHIFT + 1` 使用 `localparam int`，避免有符号/无符号混算（M02） |
| 对齐与护卫位 | 不同 Q 格式对齐时先左移小数位较短者，保留护卫位后再乘加；全精度结果进 `MREG/PREG` |
| 奇偶收敛舍入 | 取 `half = x[SHIFT-1]`、`sticky = \|x[SHIFT-2:0]`、`lsb = x[SHIFT]`，进位条件 `half && (sticky \|\| lsb)`，先扩 1 位符号 |
| 对称饱和 | 输出锁定 `[-(2^(W-1)-1), +(2^(W-1)-1)]`；求相反数/绝对值前检测 `x == -2^(W-1)` 并钳位至 `MAX_POS` |
| 2D Padding | 3×3 窗口在 (1,1) 时中心对齐 (0,0)；末行后由 `flush_row` 补推 1 行空拍完成底边输出；Zero/Replicate/Mirror-101 在窗口出口单拍 MUX 替换 |
| 同步恢复 | Early-SOF 立即重置行/列计数并置 `sync_err_out`；超长行写保护；缺 EOL 看门狗退出；`in_frame` 在帧首置 1、末行 EOL 清 0（1×1 帧 SOF/EOL 同拍直接清 0） |

- 关键不变量：舍入/饱和在乘法流水后的独立一拍完成，输出寄存；`in_frame` 必须同时具备置位与清零路径，避免 Early-SOF 判定恒 0 或恒 1。
- 边界条件：`OUT_W == 2` 时 `MIN_SYM` 为 `-1`、`MIN_ASYM` 为 `-2`；`IN_W - SHIFT == OUT_W` 时 `RND_W - OUT_W == 1` 恰好保留 1 位符号扩展。
- 不适用：无符号定点加减、仅做 2 的幂次移位且无舍入饱和需求的简单数据通路。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// ==================== P16-A：Qm.n 奇偶收敛舍入 + 对称饱和 + 防取反溢出 ====================
// 前置参数守卫（R65）：OUT_W >= 2、SHIFT >= 2 且 IN_W - SHIFT >= OUT_W
// 守卫满足时 RND_W - OUT_W >= 1，多扩 1 位符号位防止最大正数进位时翻转符号
localparam int RND_W = IN_W - SHIFT + 1;
localparam logic signed [OUT_W-1:0] MAX_POS     = $signed({1'b0, {(OUT_W-1){1'b1}}});
localparam logic signed [OUT_W-1:0] MIN_SYM     = $signed({1'b1, {(OUT_W-2){1'b0}}, 1'b1});
localparam logic signed [OUT_W-1:0] MIN_ASYM    = $signed({1'b1, {(OUT_W-1){1'b0}}});
localparam logic signed [RND_W-1:0] MAX_POS_EXT = $signed({{(RND_W-OUT_W){1'b0}}, MAX_POS});
localparam logic signed [RND_W-1:0] MIN_SYM_EXT = $signed({{(RND_W-OUT_W){1'b1}}, MIN_SYM});
// 奇偶收敛舍入：half 与 sticky/lsb 组合判定，先扩 1 位符号防舍入上溢
assign rnd_inc     = i_data[SHIFT-1] && ((|i_data[SHIFT-2:0]) || i_data[SHIFT]);
assign shifted_ext = $signed({i_data[IN_W-1], i_data[IN_W-1:SHIFT]});
assign rounded_ext = shifted_ext + $signed({{(RND_W-1){1'b0}}, rnd_inc});
// 对称饱和组合判定：纯连续赋值纯组合输出，杜绝 M22 锁存器风险
assign ovf_pos    = rounded_ext > MAX_POS_EXT;
assign ovf_neg    = rounded_ext < MIN_SYM_EXT;
assign sat_flag_c = ovf_pos || ovf_neg;
assign sat_data_c = ovf_pos ? MAX_POS :
                    ovf_neg ? MIN_SYM :
                    $signed(rounded_ext[OUT_W-1:0]);
// 独立安全取反函数：防 -(-2^(W-1)) 补码取反溢出回绕为负值（V31 automatic）
function automatic logic signed [OUT_W-1:0] safe_neg_sym(input logic signed [OUT_W-1:0] x);
    if ( x == MIN_ASYM ) begin
        return MAX_POS;
    end else begin
        return -x;
    end
endfunction
// DATA: 数据寄存器无复位降控制集，饱和标志同步复位，按复位策略分块隔离（V9）
always_ff @( posedge i_clk ) begin
    if ( i_vld ) begin
        data_out <= sat_data_c;
    end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        sat_out <= 1'b0;
    end else if ( i_vld ) begin
        sat_out <= sat_flag_c;
    end
end
// ==================== P16-B：2D 3×3 边界 Padding 选通与 Early-SOF 同步恢复 ====================
// 顶边与底边行替换各自独立 always_comb（严守 V9/R18/M22），水平左右边同理对称替换
always_comb begin
    pad_top_row = i_row_top;
    if ( i_at_top ) begin
        case (PAD_MODE)
            2'd0    : begin pad_top_row = '0;        end
            2'd1    : begin pad_top_row = i_row_mid; end
            default : begin pad_top_row = i_row_bot; end
        endcase
    end
end
always_comb begin
    pad_bot_row = i_row_bot;
    if ( i_at_bot ) begin
        case (PAD_MODE)
            2'd0    : begin pad_bot_row = '0;        end
            2'd1    : begin pad_bot_row = i_row_mid; end
            default : begin pad_bot_row = i_row_top; end
        endcase
    end
end
// CTRL: Early-SOF 异常切帧与行号恢复：帧中途收到新 SOF 立即归零行计数并上报异常
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        row_cnt <= '0;
    end else if ( i_pix_fire && i_sof ) begin
        row_cnt <= '0;
    end else if ( i_pix_fire && i_eol && (row_cnt != ROW_MAX) ) begin
        row_cnt <= row_cnt + ROW_W'(1'b1);
    end
end
// PIPE: 在帧标志最小置/清逻辑：先判末行 EOL 清 0（含 1×1 单行单像素同拍 SOF/EOL），再判帧首置 1
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        in_frame <= 1'b0;
    end else if ( i_pix_fire && i_eol
                  && ((row_cnt == ROW_MAX) || (i_sof && (ROW_MAX == '0))) ) begin
        in_frame <= 1'b0;
    end else if ( i_pix_fire && i_sof ) begin
        in_frame <= 1'b1;
    end
end
// CTRL: 帧内再次收到 SOF 判定为 Early-SOF 异常并输出单拍同步错误标志
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        sync_err_out <= 1'b0;
    end else begin
        sync_err_out <= i_pix_fire && i_sof && in_frame;
    end
end
```

- 行缓存直接衔接 P07 的双无复位 `READ_FIRST` BRAM，写地址延迟 1 拍入 `lb1_mem` 实现三行同列对齐；底边由 `flush_row` 补推空拍完成。
- `in_frame` 必须在 `i_pix_fire && i_sof` 置位、末行 EOL 清零（含 1×1 帧 SOF/EOL 同拍清零）；`sync_err_out` 仅对帧内 Early-SOF 报错，单拍后自清。

## 3. 禁区与反例

```systemverilog
// 反例：补码直接算术右移引入负偏置，且未防护 -2^(W-1) 取反回绕
assign o_data = i_data >>> SHIFT;
assign o_neg  = -i_data;
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `M02`：`RND_W` 使用 `localparam int`，与前置参数保持同符号体系，避免 `int unsigned` 混算触发 `arith-op-mismatch`。
- `M22`/`R18`：`always_comb` 先赋默认值再 `case`，全部路径覆盖不推断锁存器。
- `V31`：安全取反等可综合函数显式声明 `function automatic`。
- `V34`/`M23b`：位宽常量用 `'0`/`'{1'b1}` 等定宽形式，禁止裸十进制强转与有符号逻辑右移。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，迁入片段并按 `V9` 核对复位与无复位寄存器分块隔离。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core`、`habits` 门禁；语义检查确认无 `M02`/`M22`/`M28` 违例。
3. 仿真覆盖恰为 0.5 的正负数、最大/最小溢出边界、`-2^(W-1)` 取反、Zero/Replicate/Mirror-101 四角像素及 Early-SOF/缺 EOL 恢复。
4. 检查 `spec/spec.md` 已登记 `OUT_W/SHIFT/IN_W` 的 R65 守卫，并对 `OUT_W=2` 与 `IN_W-SHIFT=OUT_W` 极值参数重新编译。
