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

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 将独立寄存器拆分为单驱动 `always_ff`。

```systemverilog
// 滑窗缓冲与定宽计数：容量覆盖输入整拍与输出整拍
localparam int unsigned ACC_BYTES = IN_BYTES + OUT_BYTES;
localparam int unsigned CNT_W = $clog2(ACC_BYTES + 1);
// 接收上限预留输入整拍空间（ACC_BYTES - IN_BYTES），保证 acc_cnt 不溢出回绕
localparam logic [CNT_W-1:0] ROOM_LIMIT =
    ACC_BYTES[CNT_W-1:0] - IN_BYTES[CNT_W-1:0];
logic [ACC_BYTES*8-1:0] acc_data;
logic [ACC_BYTES-1:0]   acc_keep;
logic [CNT_W-1:0]       acc_cnt;
logic                   last_pend;
logic [OUT_BYTES*8-1:0] m_tdata_reg;
logic [OUT_BYTES-1:0]   m_tkeep_reg;
logic                   m_tlast_reg;
logic                   m_tvalid_reg;
logic                   emit_full;
logic                   emit_flush;
logic                   emit_beat;
logic                   out_load;
logic                   s_fire;
logic                   last_beat;
// 发射条件：满输出拍或 tlast 后不足一拍的残留字节 Flush（二者严格互斥，不丢尾拍）
assign emit_full  = (acc_cnt >= OUT_BYTES[CNT_W-1:0]);
assign emit_flush = last_pend && (acc_cnt != '0) && (acc_cnt < OUT_BYTES[CNT_W-1:0]);
assign out_load   = !m_tvalid_reg || i_m_tready;
assign emit_beat  = out_load && (emit_full || emit_flush);
assign s_fire     = i_s_tvalid && o_s_tready;
// 真末拍：Flush 拍，或 tlast 后恰好装满的最后一个整拍
assign last_beat  = last_pend && (emit_flush ||
                    (emit_full && (acc_cnt == OUT_BYTES[CNT_W-1:0])));
// 输出寄存器：m_axis_tvalid 不依赖 m_axis_tready
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        m_tvalid_reg <= 1'b0;
    end else if (out_load) begin
        m_tvalid_reg <= emit_full || emit_flush;
    end
end
// 输出数据：仅在装载拍更新
always_ff @(posedge i_clk) begin
    if (out_load) begin
        m_tdata_reg <= acc_data[OUT_BYTES*8-1:0];
    end
end
// 输出 keep：仅在装载拍更新
always_ff @(posedge i_clk) begin
    if (out_load) begin
        m_tkeep_reg <= acc_keep[OUT_BYTES-1:0];
    end
end
// 输出 tlast：仅在装载拍更新，且只在真末拍拉高，避免提前或重复
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        m_tlast_reg <= 1'b0;
    end else if (out_load) begin
        m_tlast_reg <= last_beat;
    end
end
// 稀疏 tkeep 紧凑：按字节前缀求和计算每个有效字节的落位
always_comb begin
    for (int b = 0; b < IN_BYTES; b++) begin
        compact_data[b*8 +: 8] =
            i_s_tkeep[b] ? i_s_tdata[b*8 +: 8] : 8'd0;
    end
end
// 有效字节计数：并行 popcount 加法树求 in_nbytes，避免串行长链
assign in_nbytes = popcount_keep(i_s_tkeep);
// 滑窗更新：同时处理发射消耗与同拍输入（s_fire 时 !last_pend 故必为整拍 emit_full），纯 Flush 归零防下溢
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        acc_cnt <= '0;
    end else if (emit_beat && s_fire) begin
        acc_cnt <= acc_cnt - OUT_BYTES[CNT_W-1:0] + in_nbytes[CNT_W-1:0];
    end else if (emit_beat) begin
        if (emit_flush) begin
            acc_cnt <= '0;
        end else begin
            acc_cnt <= acc_cnt - OUT_BYTES[CNT_W-1:0];
        end
    end else if (s_fire) begin
        acc_cnt <= acc_cnt + in_nbytes[CNT_W-1:0];
    end
end
// tlast 挂起标志：仅当真有字节待 Flush 时锁存，空尾拍直接干净丢弃不死锁
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        last_pend <= 1'b0;
    end else if (s_fire && i_s_tlast && ((in_nbytes != '0) || (acc_cnt != '0))) begin
        last_pend <= 1'b1;
    end else if (m_tvalid_reg && i_m_tready && m_tlast_reg) begin
        last_pend <= 1'b0;
    end
end
// 复位期与 Flush 等待期严格拉低上游 ready，容量守卫保证 acc_cnt 不越界
assign o_s_tready = i_rst_n && !last_pend && (acc_cnt <= ROOM_LIMIT);
assign o_m_tvalid = m_tvalid_reg;
assign o_m_tdata  = m_tdata_reg;
assign o_m_tkeep  = m_tkeep_reg;
```

- `COMPACT_SPARSE=1` 时先紧凑有效字节再写入滑窗；仅尾拍非满宽场景可关掉紧凑逻辑省一级组合。
- `last_pend` 锁存期间强制拉低 `s_axis_tready`，直到末拍带 `m_axis_tlast` 握手完毕才接收下一帧。

## 3. 禁区与反例

```systemverilog
// 反例：valid 组合依赖 ready，且 tlast 后未 Flush 残留字节
assign o_m_tvalid = (acc_cnt >= OUT_BYTES) && i_m_tready;
assign o_m_tlast  = i_s_tlast;
```

- `V9`：输出有效位、载荷寄存器与计数寄存器必须各自单驱动 `always_ff`。
- `V24`：复位分支独立且优先，业务条件不得与复位条件合并。
- `V28`：`$clog2` 前必须保证深度下界，避免退化位宽。
- `V23`：`if/else` 分支必须使用 `begin/end`，禁止单行裸语句。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，迁入本片段并按 `V9` 拆分寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真覆盖非整数比位宽、稀疏 `tkeep`、单拍包与 `tlast` 后随机反压。
4. 确认 `m_axis_tvalid` 不组合依赖 `m_axis_tready`，且 Flush 阶段不接收下一帧。
