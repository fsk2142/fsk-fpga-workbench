# P02 Forward / Backward / Full Skid Buffer 选型与多级插入

> profiles: BUS_PROTO | 触发：AXI/AXIS 流控边界或 ready 组合链 >=3 级

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 位宽 | `DATA_W` 任意；≥512 bit 时评估 2×W FF 面积后改用 Backward Skid 或信用流控 |
| 吞吐 | 稳态 `II = 1`，不允许隔拍气泡 |
| 组合路径 | `m_valid` 不得依赖 `m_ready`；`s_ready` 复位期为 0，正常期为纯寄存输出 |
| 插入位置 | 跨子模块高频（≥150 MHz）边界、组合 ready 串联 ≥3 级、跨 SLR 入口 |
| 不适用 | 单模块内部 2–3 级短流水段，只需出口 1 级 Forward Slice |

| 模式 | 切断路径 | 槽位 | 延迟 | 典型场景 |
| --- | --- | --- | --- | --- |
| Forward Register Slice | 仅前向 valid/data | 1 | 1 拍 | 算术出口、低频 AXI4-Lite |
| Backward Skid Buffer | 仅后向 ready | 1 备用槽 | 0/1 拍 | 上游已寄存、反压链长 |
| Full Skid Buffer | 前向与后向同时切断 | 2 | 1 拍 | 高频跨模块边界、级联 ≥3 级 |

- 关键不变量：`skid_vld` 为 1 时 `out_vld` 必为 1；`out_data` 在停顿期绝对稳定。
- 复位策略：控制与有效位复位，数据槽位不复位，由 `out_vld` 门控防脏数据外泄。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// Full Skid 核心：输出槽 + 滑行槽，前后向组合路径全部切断
logic              out_vld;
logic [DATA_W-1:0] out_data;
logic              skid_vld;
logic [DATA_W-1:0] skid_data;
logic              s_ready_out;
logic              s_fire;
logic              m_fire;
logic              skid_push;
logic              skid_pop;
logic              out_load_in;
logic              out_load_skid;
assign s_fire        = s_valid && s_ready_out;
assign m_fire        = out_vld && m_ready;
assign out_load_skid = m_fire && skid_vld;
assign out_load_in   = s_fire && (!out_vld || (m_fire && !skid_vld));
assign skid_push     = s_fire && out_vld && !m_fire;
assign skid_pop      = m_fire && skid_vld;
// CTRL: 输出有效位：复位清除，滑行槽或输入装载时置位
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        out_vld <= 1'b0;
    end else if (out_load_skid || out_load_in) begin
        out_vld <= 1'b1;
    end else if (m_fire) begin
        out_vld <= 1'b0;
    end
end
// DATA: 输出数据槽不复位，减少控制集并由 out_vld 门控外泄
always_ff @(posedge i_clk) begin
    if (out_load_skid) begin
        out_data <= skid_data;
    end else if (out_load_in) begin
        out_data <= s_data;
    end
end
// CTRL: 滑行槽有效位：复位清零，压入置位、弹出清除
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        skid_vld <= 1'b0;
    end else if (skid_push) begin
        skid_vld <= 1'b1;
    end else if (skid_pop) begin
        skid_vld <= 1'b0;
    end
end
// DATA: 滑行槽数据不复位，仅在压入时装载并由 skid_vld 门控外泄
always_ff @(posedge i_clk) begin
    if (skid_push) begin
        skid_data <= s_data;
    end
end
// CTRL: s_ready 纯寄存输出，复位期严格为 0 防上游误发首拍
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        s_ready_out <= 1'b0;
    end else begin
        s_ready_out <= !(skid_push || (skid_vld && !skid_pop));
    end
end
assign s_ready = s_ready_out;
assign m_valid = out_vld;
assign m_data  = out_data;
```

- 级联策略：出口 Forward Slice 不超过 2 级；跨模块反压边界升级为 Full Skid。
- 面积权衡：8-ppc 图像总线可在入口用 Backward Skid，或改信用流控 / FWFT FIFO。

## 3. 禁区与反例

```systemverilog
// 反例：ready 组合穿透构成反向长链，且停顿期载荷未冻结
assign s_ready = !m_valid || m_ready;
assign m_valid = s_valid;
assign m_data  = s_data;
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V23`：`if/else` 分支必须带 `begin/end`，禁止把复位与业务挤压为单行。
- `V24`：复位分支独立且优先，业务条件不得与复位条件合并。
- `R16`：边沿过程写状态用 `<=`，组合赋值用 `=`，禁止混用。
- `R18`：`case` 语句必须显式提供 `default`，避免状态缺失时综合推断锁存。
- `O02`：例化下游端口时不得遗漏输入或空接，核对真实输入声明后再连接。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架后再迁入本片段。
2. 运行 `fsk_wb.py tidy --apply`，随后执行 `core` 与 `habits` 静态检查。
3. OOC 综合后执行 `fsk_wb.py doc update-synth`，检查 `timing_summary.rpt` 中 ready 反向路径是否被切断。
4. 重点核对 `m_valid` 不依赖 `m_ready`，以及停顿期 `m_data` 稳定性由仿真断言覆盖。
5. 若综合报告显示高频反压路径仍超预算，在级联 ≥3 级处增插一级 Full Skid 并登记规格卡。
