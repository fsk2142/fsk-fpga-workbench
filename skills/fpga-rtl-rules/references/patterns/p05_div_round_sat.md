# P05 定点除法/倒数选型与奇偶收敛舍入 + 饱和钳位

> profiles: DATAPATH | 触发：定点除法/倒数、奇偶收敛/对称舍入与饱和钳位

## 1. 适用与前置条件

| 架构 | 适用场景 | 吞吐 | 延迟 | 精度 | 主要资源 |
| --- | --- | --- | --- | --- | --- |
| 算术移位/掩码 | 除数为 2^k 编译期常量 | II=1 | 0 拍 | 精确（注意负数向零截断） | 0 LUT |
| 常量倒数乘移位 | 固定非 2^k 常量除数 | II=1 | 2–3 拍 | 0 LSB 精确（选 `M = ceil(2^S / D)`） | 1 DSP |
| Radix-2 流水除法 | 任意动态除数，要求 0 LSB 精确商余 | II=1 | W 拍 | bit-exact | 仅 LUT/FF |
| LUT + 牛顿迭代倒数 | 宽位宽近似定点除法，低延迟 | II=1 | 6–10 拍 | ≤1 LSB | 1 BRAM + 2–4 DSP |
| Radix-4 SRT 迭代 | 低吞吐控制面或面积受限 | W/2 | W/2 + 2 拍 | bit-exact | 少量 LUT/FF + 小查表 |

- 舍入前置条件：`SHIFT ≥ 2` 且 `IN_W - SHIFT ≥ OUT_W`，否则先做位宽重定标。
- 高频放置：舍入与饱和组合算子放在乘法 `MREG/PREG` 之后的独立一拍（估算 3–4 级 LUT），输出必须寄存。
- 不适用：常量除数为 2 的幂可直接移位，无需占用 DSP 或迭代器。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 奇偶收敛/对称舍入 + 显式符号饱和钳位核心
localparam int unsigned RND_W = IN_W - SHIFT + 1;
localparam logic signed [OUT_W-1:0] MAX_POS = $signed({1'b0, {(OUT_W-1){1'b1}}});
localparam logic signed [OUT_W-1:0] MIN_NEG = $signed({1'b1, {(OUT_W-1){1'b0}}});
logic                    sign_bit;
logic                    lsb_kept;
logic                    half_bit;
logic                    sticky_bit;
logic                    round_inc;
logic signed [RND_W-1:0] shifted_ext;
logic signed [RND_W-1:0] rounded_val;
logic                    ovf_pos;
logic                    ovf_neg;
assign sign_bit   = i_data[IN_W-1];
assign lsb_kept   = i_data[SHIFT];
assign half_bit   = i_data[SHIFT-1];
assign sticky_bit = |i_data[SHIFT-2:0];
// 奇偶收敛：恰为 0.5 时仅保留位为奇数才进位；对称舍入：负数严格大于 0.5 才进位
assign round_inc = CONVERGENT
    ? (half_bit && (sticky_bit || lsb_kept))
    : (half_bit && (!sign_bit || sticky_bit));
assign shifted_ext = $signed({sign_bit, i_data[IN_W-1:SHIFT]});
assign rounded_val = shifted_ext + $signed({{(RND_W-1){1'b0}}, round_inc});
// 饱和检测：被丢弃高位须全等于输出符号位，否则钳位至最大/最小值
assign ovf_pos = (!rounded_val[RND_W-1]) && (|rounded_val[RND_W-2:OUT_W-1]);
assign ovf_neg = ( rounded_val[RND_W-1]) && (!(&rounded_val[RND_W-2:OUT_W-1]));
assign o_sat_flag = ovf_pos | ovf_neg;
assign o_data     = ovf_pos ? MAX_POS :
                    ovf_neg ? MIN_NEG :
                    $signed(rounded_val[OUT_W-1:0]);
```

- 动态除法必须走多拍流水；运行期 `/`、`%` 由静态规则直接拦截。
- 所有拼接结果显式包裹 `$signed(...)`，保证符号语义不因位切片退化为无符号。
- 固定非 2^k 常量除数：以 `M = ceil(2^S / D)` 做乘法再右移，误差为 0 LSB。

## 3. 禁区与反例

```systemverilog
// 反例：运行期除法加补码直接右移截断，引入 -0.5 LSB 负偏置且无饱和
assign q = i_a / i_b;
assign o = q >>> SHIFT;
```

- `V33`：可综合数据通路禁止运行期非常量除数使用 `/` 或 `%`。
- `V34`：位宽强转禁用裸十进制字面量，如 `RND_W'(1)`，应写 `RND_W'(1'b1)`。
- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `R16`：边沿过程用 `<=`，组合计算用 `=`，禁止混用赋值写法。
- `V31`：可综合 `function` 必须显式声明 `automatic`，防止多调用点共享局部变量。
- `V23`：`if/else` 分支必须带 `begin/end`，即使分支仅一条语句。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，再迁入本片段并寄存算子输出。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. OOC 综合后执行 `fsk_wb.py doc update-synth`，核对 `run_synth.log` 中 `MREG=1`/`PREG=1`。
4. 检查 `timing_summary.rpt` 与 `rda_logic_levels.json`，确认舍入级逻辑 ≤4 级且位于独立一拍。
5. 仿真覆盖：恰为 0.5 的正负数、最大/最小溢出边界与全零输入。
