# P01 并行 log2(N) 二叉归约与树形仲裁

> profiles: DATAPATH | 触发：for 跨迭代依赖 / N>=8 比较或仲裁

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 参数范围 | N ∈ [4, 64]；非 2 的幂次时叶层补无效槽 |
| 位宽 | 比较值 `VAL_W ≤ 32`，索引收窄为 `$clog2(N)` |
| 流水预算 | UltraScale+ `-2` 200 MHz 单拍 ≤ 3 层（N ≤ 8）；N ≥ 16 且 `VAL_W ≥ 16` 须在树中段切拍 |
| 输出 | 组合树输出默认先寄存，再进入下游 MUX 或算术级 |
| 不适用 | N < 4 的简单二选一、带跨迭代状态更新的串行协议 |

- 触发信号：`always_comb` 的 `for` 内出现“读取上一轮结果再写回”的跨迭代依赖，或综合报告出现 15 级以上逻辑。
- 关键不变量：有效位与载荷同步逐层收敛；平局选择规则固定（本例平局偏左），避免结果抖动。
- 切拍方式：将树中段改为寄存层后，每一级寄存输出必须同步携带 `valid/val/idx` 三元组。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 参数化平衡二叉归约核心：N 个候选逐层收敛，深度 ceil(log2(N))
localparam int unsigned IDX_W = (N <= 1) ? 1 : $clog2(N);
localparam int unsigned DEPTH = (N <= 1) ? 1 : $clog2(N);
localparam int unsigned P2_N  = 1 << DEPTH;
// 满二叉树节点数组：根为 0，父 P 的左右子为 2*P+1 与 2*P+2
logic [2*P2_N-2:0]            tree_vld;
logic [2*P2_N-2:0][VAL_W-1:0] tree_val;
logic [2*P2_N-2:0][IDX_W-1:0] tree_idx;
genvar g_i;
genvar g_step;
generate
    // 叶层：超出 N 的槽位补无效 0 保持树结构完整
    for (g_i = 0; g_i < P2_N; g_i = g_i + 1) begin : g_leaf
        localparam int unsigned NODE = (P2_N - 1) + g_i;
        assign tree_vld[NODE] = (g_i < N) ? i_valid[g_i] : 1'b0;
        assign tree_val[NODE] = (g_i < N) ? i_val[g_i]   : '0;
        assign tree_idx[NODE] = (g_i < N) ? IDX_W'(g_i)  : '0;
    end
    // 递增 genvar 自底向上映射层号，避免负向 genvar 告警
    for (g_step = 0; g_step < DEPTH; g_step = g_step + 1) begin : g_lvl
        localparam int unsigned LEV  = (DEPTH - 1) - g_step;
        localparam int unsigned BASE = (1 << LEV) - 1;
        localparam int unsigned CNT  = (1 << LEV);
        for (g_i = 0; g_i < CNT; g_i = g_i + 1) begin : g_node
            localparam int unsigned P = BASE + g_i;
            localparam int unsigned L = (2 * P) + 1;
            localparam int unsigned R = (2 * P) + 2;
            logic pick_right;
            // 双有效时右值严格更大才选右，平局偏左保证确定性
            assign pick_right  = tree_vld[R] && (!tree_vld[L] || (tree_val[R] > tree_val[L]));
            assign tree_vld[P] = tree_vld[L] | tree_vld[R];
            assign tree_val[P] = pick_right ? tree_val[R] : tree_val[L];
            assign tree_idx[P] = pick_right ? tree_idx[R] : tree_idx[L];
        end
    end
endgenerate
// 根节点即全局胜者，寄存后再送入下游 MUX
assign o_valid = tree_vld[0];
assign o_val   = tree_val[0];
assign o_idx   = tree_idx[0];
```

- 轮询仲裁：采用双掩码并行前缀法或两棵树加二选一，反压期锁存 mask 防胜者抖动。
- 流水切分：N=16/32 时在 `LEV == DEPTH/2` 处改为 `always_ff` 寄存层，每拍推进一层。
- 索引位宽：所有指针与索引固定为 `IDX_W`，禁止 32 位 `int` 参与下游索引。

## 3. 禁区与反例

```systemverilog
// 反例：串行 for 携带跨迭代依赖，综合成 O(N) 级比较与 MUX 链
always_comb begin
    best_val = '0;
    for (int i = 0; i < N; i = i + 1) begin
        if (i_val[i] > best_val) best_val = i_val[i];
    end
end
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V24`：复位分支独立优先书写，不得把复位与业务清空合并成 `if (!rst || flush)`。
- `V23`：真实 `if/else` 分支必须使用 `begin/end`，禁止单行裸语句。
- `V28`：`$clog2(PARAM)` 必须带 `PARAM <= 1` 边界保护，防止 `[-1:0]` 非法位宽。
- `R08`：连续 `localparam`/`assign` 顶层赋值必须对齐等号列，避免手工排版破坏检查器分组。
- `V34`：位宽强转禁用裸十进制，如 `IDX_W'(1)`，应写成 `IDX_W'(1'b1)`。

## 4. 落地与验收

1. 先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，再将本片段迁入目标模块。
2. 运行 `fsk_wb.py tidy --apply` 完成排版自动机修正，再执行 `core` 与 `habits` 静态门禁。
3. 运行 OOC 综合后执行 `fsk_wb.py doc update-synth`，确认 `rda_logic_levels.json` 最大逻辑级数满足单拍预算。
4. 核对 `run_synth.log` 无 `[Synth 8-6057]`/`[Synth 8-7052]` 硬核退化，并检查 `timing_summary.rpt` 中树路径逻辑级数。
5. 若 2 级树仍超预算，按 `LEV == DEPTH/2` 插入寄存层并同步更新规格卡流水预算。
