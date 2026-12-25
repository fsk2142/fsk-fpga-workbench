# P12 AXI-Stream GearBox 非整数比位宽变换、稀疏 tkeep 与 tlast Flush

> profiles: BUS_PROTO, DATAPATH | 触发：AXI-Stream 非整数比位宽变换、稀疏 tkeep 紧凑或 tlast Flush

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 位宽变换 | 支持任意 `IN_BYTES -> OUT_BYTES` 非整数比，内部滑窗容量为 `IN_BYTES + OUT_BYTES` |
| 稀疏 tkeep | `COMPACT_SPARSE=1` 时先左对齐紧凑有效字节，再经并行 popcount 加法树求 `in_nbytes` |
| 尾拍 Flush | `last_pend` 锁存期间拉低 `s_axis_tready`，直至末拍带 `m_axis_tlast` 握手完毕才清零 |
| 输出寄存 | `m_axis_tvalid` 由 1 级输出寄存器驱动，严禁组合依赖 `m_axis_tready` |
| 复位门控 | 组合 `s_axis_tready` 必须严格受 `i_rst_n` 门控，复位期不允许上游误发 |
| 不适用 | 整数倍位宽且无稀疏 `tkeep` 的简单寄存器切片 |

- 触发信号：非整数比位宽变换丢字节、稀疏 `tkeep` 产生空洞、或 `tlast` 后仍有残留字节未 Flush。
- 关键不变量：`acc_cnt` 为定宽有效字节计数，发射条件 `emit_full || emit_flush` 互斥且不丢尾拍。
- 吞吐目标：稳态 `II = 1`，输出寄存器在 `!m_tvalid || m_tready` 时更新。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入后按 `V9` 严格隔离有复位控制位与无复位数据载荷。

```systemverilog
// CFG: 滑窗缓冲与定宽计数容量参数
localparam int unsigned ACC_BYTES = IN_BYTES + OUT_BYTES;
localparam int unsigned CNT_W = $clog2(ACC_BYTES + 1);
localparam logic [CNT_W-1:0] ROOM_LIMIT =
    ACC_BYTES[CNT_W-1:0] - IN_BYTES[CNT_W-1:0];
// DATA: 滑窗字节槽、紧凑输入与输出寄存信号
logic [7:0]             acc_byte [0:ACC_BYTES-1];
logic [ACC_BYTES-1:0]   acc_keep;
logic [CNT_W-1:0]       acc_cnt;
logic                   last_pend;
logic [7:0]             compact_byte [0:IN_BYTES-1];
logic [CNT_W-1:0]       in_nbytes;
logic [OUT_BYTES*8-1:0] out_tdata;
logic [OUT_BYTES-1:0]   out_tkeep;
logic                   out_tlast;
logic                   out_tvalid;
logic                   emit_full;
logic                   emit_flush;
logic                   emit_beat;
logic                   out_load;
logic                   s_fire;
logic                   last_beat;
logic [CNT_W-1:0]       base_cnt;
// CTRL: 发射、真末拍与滑窗基址条件（emit_full 与 emit_flush 互斥）
assign emit_full  = (acc_cnt >= OUT_BYTES[CNT_W-1:0]);
assign emit_flush = last_pend && (acc_cnt != '0) && (acc_cnt < OUT_BYTES[CNT_W-1:0]);
assign out_load   = !out_tvalid || i_m_tready;
assign emit_beat  = out_load && (emit_full || emit_flush);
assign s_fire     = i_s_tvalid && o_s_tready;
assign last_beat  = last_pend && (emit_flush || (emit_full && (acc_cnt == OUT_BYTES[CNT_W-1:0])));
assign base_cnt   = emit_beat ? (emit_flush ? '0 : (acc_cnt - OUT_BYTES[CNT_W-1:0])) : acc_cnt;
// DATA: 稀疏 tkeep 独立字节前缀求和左对齐紧凑（无跨迭代累加链与动态宽移位）
always_comb begin
    in_nbytes = popcount_keep(i_s_tkeep);
    for (int unsigned dst = 0; dst < IN_BYTES; dst++) begin
        compact_byte[dst] = 8'd0;
        for (int unsigned src = 0; src < IN_BYTES; src++) begin
            if (i_s_tkeep[src] && (prefix_popcount(i_s_tkeep, src) == dst[CNT_W-1:0])) begin
                compact_byte[dst] = i_s_tdata[src*8 +: 8];
            end
        end
    end
end
// CTRL: 输出有效、末拍、有效字节计数与挂起标志（同复位策略原子更新）
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        out_tvalid <= 1'b0;
        out_tlast  <= 1'b0;
        acc_cnt    <= '0;
        last_pend  <= 1'b0;
    end else begin
        if (out_load) begin
            out_tvalid <= emit_full || emit_flush;
            out_tlast  <= last_beat;
        end
        if (emit_beat && s_fire) begin
            acc_cnt <= acc_cnt - OUT_BYTES[CNT_W-1:0] + in_nbytes;
        end else if (emit_beat) begin
            acc_cnt <= emit_flush ? '0 : (acc_cnt - OUT_BYTES[CNT_W-1:0]);
        end else if (s_fire) begin
            acc_cnt <= acc_cnt + in_nbytes;
        end
        if (s_fire && i_s_tlast && ((in_nbytes != '0) || (acc_cnt != '0))) begin
            last_pend <= 1'b1;
        end else if (out_tvalid && i_m_tready && out_tlast) begin
            last_pend <= 1'b0;
        end
    end
end
// DATA: 逐字节槽滑窗与输出载荷更新（无复位数据块，编译期防越界且未使用高位显式清零）
always_ff @(posedge i_clk) begin
    if (out_load) begin
        for (int unsigned k = 0; k < OUT_BYTES; k++) begin
            out_tdata[k*8 +: 8] <= acc_byte[k];
            out_tkeep[k]        <= (k[CNT_W-1:0] < acc_cnt);
        end
    end
    for (int unsigned i = 0; i < ACC_BYTES; i++) begin
        if (i[CNT_W-1:0] < base_cnt) begin
            acc_byte[i] <= (emit_beat && ((i + OUT_BYTES) < ACC_BYTES)) ? acc_byte[i + OUT_BYTES] : acc_byte[i];
            acc_keep[i] <= 1'b1;
        end else if (s_fire && ((i[CNT_W-1:0] - base_cnt) < in_nbytes)) begin
            acc_byte[i] <= compact_byte[i[CNT_W-1:0] - base_cnt];
            acc_keep[i] <= 1'b1;
        end else begin
            acc_byte[i] <= 8'd0;
            acc_keep[i] <= 1'b0;
        end
    end
end
// IO: 上游反压受复位与 Flush 门控，输出直连寄存器
assign o_s_tready = i_rst_n && !last_pend && (acc_cnt <= ROOM_LIMIT);
assign o_m_tvalid = out_tvalid;
assign o_m_tdata  = out_tdata;
assign o_m_tkeep  = out_tkeep;
assign o_m_tlast  = out_tlast;
```

- `COMPACT_SPARSE=1` 时先紧凑有效字节再写入滑窗；仅尾拍非满宽场景可关掉紧凑逻辑省一级组合。
- `last_pend` 锁存期间强制拉低 `s_axis_tready`，直到末拍带 `m_axis_tlast` 握手完毕才接收下一帧。

## 3. 禁区与反例

```systemverilog
// 反例：valid 组合依赖 ready，且 tlast 后未 Flush 残留字节
assign o_m_tvalid = (acc_cnt >= OUT_BYTES) && i_m_tready;
assign o_m_tlast  = i_s_tlast;
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V24`：复位分支独立且优先，业务条件不得与复位条件合并。
- `V28`：`$clog2` 前必须保证深度下界，避免退化位宽。
- `V23`：`if/else` 分支必须使用 `begin/end`，禁止单行裸语句。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，迁入本片段并隔离复位/无复位寄存器块。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真覆盖非整数比位宽、稀疏 `tkeep`、单拍包与 `tlast` 后随机反压。
4. 确认 `m_axis_tvalid` 不组合依赖 `m_axis_tready`，且 Flush 阶段不接收下一帧。
