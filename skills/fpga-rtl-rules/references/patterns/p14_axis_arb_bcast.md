# P14 帧感知 AXI-Stream 多路仲裁与 1-to-N 广播模式卡

> profiles: BUS_PROTO, CTRL_FSM | 触发：多路 AXI-Stream 帧汇聚仲裁、帧边界抢占或 1-to-N 广播防重复握手

## 1. 适用与前置条件

| 机制 | 确定性硬件语义 | 典型错法与事故机理 |
| --- | --- | --- |
| **低深度掩码轮询** | `req & (~req + ONE)` 补码隔离直接映射单条进位链，逐通道轮询公平且 1–2 级逻辑 | `for` 串行扫描找通道，展开为 O(N) 组合链（M13/M15） |
| **首拍停顿防漂移锁** | `!locked_q && o_m_tvalid && !fire_last` 时置位 `locked_q` 并锁存 `lock_gnt_q` | 首拍下游 `i_m_tready==0` 停顿期间新通道抢占，破坏停顿载荷稳定契约 |
| **帧边界零气泡抢占** | `o_m_tvalid && i_m_tready && o_m_tlast` 同拍解锁并旋转 `rr_mask_q`，单拍包跳过锁定态 | 帧尾多插气泡或帧内被高优通道打断，输出混帧 |
| **1-to-N 防重复广播** | `o_bc_tvalid = {N_OUT{i_bc_tvalid}} & ~sent_mask_q`，`sent_mask_q` 记录已交付支路 | 先就绪支路在多拍等待期间重复接收同一拍数据 |
| **1-to-N 防死锁广播** | `o_bc_tready = i_rst_n && &(sent_mask_q \| i_bc_tready)`，全员就绪才回上游 ready | `m_tvalid[i] = s_tvalid & (&m_tready)` 使 valid 依赖 ready 并永久死锁（M11） |
| **N_CH==1 兼容** | `N_CH'(1'b1)` 与 `N_CH+1` 扩展常量在单通道下同样成立 | 参数退化导致位宽/补码常量错误（M14/M28/V34） |

- 协议前提：仲裁器输出 `o_m_tvalid` 绝不依赖 `i_m_tready`（M11）；组合 `o_s_tready` 必须受 `i_rst_n` 门控（M25）；停顿期输出载荷冻结。
- 吞吐目标：稳态 `II = 1`，帧尾握手同拍解锁，下一拍零气泡切换至抢占通道或下一轮询通道。
- 高优通道语义：`i_hi_prio_mask` 为低占空比突发高优抢占（多路持续高优同时有效时按低位固定优先；若需多高优公平轮询可将 `rr_mask_q` 同步应用于 `hi_req_vec` 并旋转），避免语义歧义。
- 不适用：多路共享存储分时访问的非流式仲裁（改用公平存储仲裁器）；广播后需按支路独立反压复制的场景应加支路 FIFO。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 保持单驱动并保留全部中文注释。

```systemverilog
// ==================== P14-A：帧感知零气泡轮询 + 帧边界高优抢占仲裁 ====================
localparam int unsigned N_CH_P1 = N_CH + 1;
localparam logic [N_CH-1:0]    ONE_CH  = N_CH'(1'b1);    // V34 合规且兼容 N_CH==1（M28）
localparam logic [N_CH_P1-1:0] ONE_EXT = N_CH_P1'(1'b1);
// 低深度掩码优先级隔离：补码减法直映单条进位链，避免 O(N) 串行循环
assign hi_req_vec  = i_s_tvalid & i_hi_prio_mask;
assign hi_gnt_vec  = hi_req_vec & (~hi_req_vec + ONE_CH);
assign rr_req_vec  = i_s_tvalid & rr_mask_q;
assign rr_gnt_vec  = rr_req_vec & (~rr_req_vec + ONE_CH);
assign raw_gnt_vec = i_s_tvalid & (~i_s_tvalid + ONE_CH);
// 仅在未锁帧（帧边界）时允许高优抢占，帧内绝不打断
assign arb_gnt_vec = (hi_req_vec != '0) ? hi_gnt_vec :
                     (rr_req_vec != '0) ? rr_gnt_vec : raw_gnt_vec;
assign cur_gnt_vec = locked_q ? lock_gnt_q : arb_gnt_vec;
// 出口 valid/last 零依赖 i_m_tready（M11）；入口 ready 受复位门控（M25）
assign o_m_tvalid = |(i_s_tvalid & cur_gnt_vec);
assign o_m_tlast  = |(i_s_tlast & cur_gnt_vec);
assign o_s_tready = i_rst_n ? (cur_gnt_vec & {N_CH{i_m_tready}}) : '0;
assign fire_last  = o_m_tvalid && i_m_tready && o_m_tlast;
// 独热数据多路选择：单目标 always_comb 改写输出，不读自身向量且索引定宽
always_comb begin
    o_m_tdata = '0;
    for (int unsigned ch = 0; ch < N_CH; ch = ch + 1) begin
        if ( cur_gnt_vec[ch] ) begin
            o_m_tdata = i_s_tdata[ch];
        end
    end
end
// 下一拍轮询掩码：仅开放当前获胜通道之上的更高下标，达最高位时回绕全 1
assign mask_sub_ext = {cur_gnt_vec, 1'b0} - ONE_EXT;
assign next_rr_raw  = ~mask_sub_ext[N_CH-1:0];
assign next_rr_mask = (next_rr_raw == '0) ? '1 : next_rr_raw;
// 锁帧标志：末拍握手零气泡解锁；未锁且有效时即刻锁定，防首拍停顿通道漂移
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        locked_q <= 1'b0;
    end else if ( fire_last ) begin
        locked_q <= 1'b0;
    end else if ( (!locked_q) && o_m_tvalid ) begin
        locked_q <= 1'b1;
    end
end
// 锁存获胜通道：仅当未锁、有效且非末拍立结时锁存，单拍包可直接跳过锁定态
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        lock_gnt_q <= '0;
    end else if ( (!locked_q) && o_m_tvalid && (!fire_last) ) begin
        lock_gnt_q <= arb_gnt_vec;
    end
end
// 轮询掩码旋转：仅普通通道帧尾完成时旋转，避免高优抢占破坏普通通道公平性
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        rr_mask_q <= '1;
    end else if ( fire_last && ((cur_gnt_vec & i_hi_prio_mask) == '0) ) begin
        rr_mask_q <= next_rr_mask;
    end
end
// ==================== P14-B：1-to-N sent_mask 防重复/防死锁广播 ====================
// 各出口 valid 不依赖任何支路 ready（M11）；入口 ready 受复位门控（M25）
assign o_bc_tvalid = {N_OUT{i_bc_tvalid}} & (~sent_mask_q);
assign bc_all_done = &(sent_mask_q | i_bc_tready);
assign o_bc_tready = i_rst_n && bc_all_done;
// 已发送位图：本拍全员握手完成即清零，否则累加本拍新完成交付的支路（V9 单驱动）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        sent_mask_q <= '0;
    end else if ( i_bc_tvalid && o_bc_tready ) begin
        sent_mask_q <= '0;
    end else if ( i_bc_tvalid ) begin
        sent_mask_q <= sent_mask_q | (o_bc_tvalid & i_bc_tready);
    end
end
```

- 独热数据 MUX 采用单目标 `always_comb` 覆盖写 `o_m_tdata`，禁止 `o_m_tdata = o_m_tdata | ...` 自读与 32 位 `int ch < N_CH` 索引，避免 `M02`/`M13`/`M15`。
- `sent_mask_q` 仅在全员握手完成拍清零；单个慢支路会反压其余支路，建议按带宽差在支路出口加独立 FIFO 避免全局队头阻塞。

## 3. 禁区与反例

```systemverilog
// 反例：数据 MUX 自读累积且 valid 组合依赖 ready，广播会死锁与漂移
always_comb begin
    for (int ch = 0; ch < N_CH; ch = ch + 1) begin
        if (cur_gnt_vec[ch]) o_m_tdata = o_m_tdata | i_s_tdata[ch];
    end
end
assign o_bc_tvalid = {N_OUT{i_bc_tvalid}} & (&i_bc_tready);
```

- `V9`：`locked_q`、`lock_gnt_q`、`rr_mask_q`、`sent_mask_q` 必须各自单驱动 `always_ff`。
- `M11`/`M25`：输出 valid 严禁依赖 ready；组合 ready 必须受 `i_rst_n` 门控。
- `M02`/`M13`/`M15`：`N_CH` 声明为 `int unsigned` 与 `int unsigned ch` 同符号，循环体只写输出向量，禁止自读与 32 位 `int` 混算。
- `V34`/`M28`：独热常量写 `N_CH'(1'b1)` 与 `N_CH_P1'(1'b1)`，保证 `N_CH==1` 兼容。
- `M16`：本卡组合出口 `o_m_tdata`/`o_m_tlast` 在含 `always_ff` 的模块中会触发 `M16` info 提示；高频或 3 级以上级联须在仲裁器出口（必要时入口）挂 `P02` Skid Buffer 切断跨级组合反压链。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，迁入本片段并按 `V9` 拆分独立寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁；语义检查确认 `M02`/`M13`/`M15` 为 0，`M16` 仅作 info 复核。
3. 仿真覆盖单拍包、背靠背帧、首拍停顿防漂移、帧尾零气泡抢占、`N_CH==1` 退化及 1-to-N 全排列部分反压。
4. 高频级联工程在出口挂接 `P02` Skid Buffer 后重新核对 OOC 逻辑级数与吞吐。
