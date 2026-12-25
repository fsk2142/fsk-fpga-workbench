# P07 BRAM Banking / Ping-Pong / 2D 行缓存与高扇出控制树

> profiles: MEM_FIFO, CTRL_FSM | 触发：多体 Banking / Ping-Pong / 2D 行缓存 / 高扇出控制树

## 1. 适用与前置条件

| 架构 | 实现要点 | 典型场景 | 约束 |
| --- | --- | --- | --- |
| BRAM Banking | 低位地址 `addr[BANK_W-1:0]` 路由至 `2^BANK_W` 个独立体 | 多像素并行查表、随机多路读 | 每体独立无复位 `DOA_REG` |
| Ping-Pong | 写侧写 Bank `wr_sel`，读侧读 Bank `!wr_sel` | 帧/块双缓冲、跨帧无撕裂 | 仅在帧边界翻转选择位 |
| 2D Line-Buffer | `K - 1` 条同步读 BRAM 行缓存，READ_FIRST 流水移位 | K×K 滑窗、图像滤波 | 直通新行做对称延迟对齐 |
| 高扇出控制树 | 同步链后再加 1 级普通中继寄存器并层级复制 | 大模块单控制位驱动数百负载 | 严禁复制带 `ASYNC_REG` 的同步寄存器 |

- 行缓存参数：每条 BRAM 深度 `MAX_IMG_W / PPC`，行内地址按像素拍计数自增，阵列严禁复位。
- URAM 契约：UltraScale+ URAM288 推荐约定 Port A 只读、Port B 只写（A/B 端口物理对称且 READ_FIRST 可配置），该约定用于保证同拍同址时序清晰。
- 高扇出治理：按子模块/Bank 分支配平，每支扇出建议 ≤100；不盲目设置全局低阈值 `MAX_FANOUT`。
- 乒乓切换：`wr_sel` 只在帧/块边界翻转，翻转拍需与读写两侧的 valid 握手对齐。
- 行缓存时序：新行与两条行缓存读出须保持同一拍垂直相位，避免 3×3 窗口错行。
- 不适用：单口小容量 LUTRAM 且无并发访问需求的简单缓存。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 3×3 滑窗核心：2 条无复位 READ_FIRST 行缓存 + 写地址延迟一拍 + 三行同列对齐
(* ram_style = "block" *) logic [PIX_W-1:0] lb0_mem [0:(1<<COL_W)-1];
(* ram_style = "block" *) logic [PIX_W-1:0] lb1_mem [0:(1<<COL_W)-1];
logic [PIX_W-1:0] r0_s1;
logic [PIX_W-1:0] r0_s2;
logic [PIX_W-1:0] lb0_q0;
logic [PIX_W-1:0] lb0_q1;
logic [PIX_W-1:0] lb1_q0;
logic [PIX_W-1:0] lb1_q1;
logic [COL_W-1:0] col_addr_d1;
logic             pix_en_d1;
// MEM: 单口 READ_FIRST：非阻塞赋值同拍先读旧值再写新行，存储阵列严禁复位
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        lb0_q0 <= lb0_mem[i_col_addr];
    end
end
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        lb0_mem[i_col_addr] <= i_row_cur;
    end
end
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        lb1_q0 <= lb1_mem[i_col_addr];
    end
end
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        r0_s1 <= i_row_cur;
    end
end
// PIPE: 写地址与写使能延迟一拍，使 lb0_q0 写回 lb1_mem 时与读出列严格同址
always_ff @(posedge i_clk) begin
    col_addr_d1 <= i_col_addr;
end
always_ff @(posedge i_clk) begin
    pix_en_d1 <= i_pix_en;
end
// MEM: 第 2 条行缓存按延迟一拍的地址写入上一行像素，消除整行错列
always_ff @(posedge i_clk) begin
    if (pix_en_d1) begin
        lb1_mem[col_addr_d1] <= lb0_q0;
    end
end
// PIPE: 第 2 拍输出寄存器：无复位、单扇出，吸收进 BRAM DOA_REG，三行同列对齐
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        lb0_q1 <= lb0_q0;
    end
end
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        lb1_q1 <= lb1_q0;
    end
end
always_ff @(posedge i_clk) begin
    if (i_pix_en) begin
        r0_s2 <= r0_s1;
    end
end
assign o_row0_d2 = r0_s2;
assign o_row1_d2 = lb0_q1;
assign o_row2_d2 = lb1_q1;
```

- 高扇出控制树：同步链之后追加一级不带 `ASYNC_REG` 的中继寄存器，再按 `FANOUT_BR` 分支复制。
- 严禁直接复制带 `(* ASYNC_REG = "TRUE" *)` 的首级采样器，否则会引发 CDC-11 功能故障。

## 3. 禁区与反例

```systemverilog
// 反例：复位存储阵列阻断 DOA_REG 吸收，且复制了 ASYNC_REG 同步寄存器
always_ff @(posedge i_clk) begin
    if (!i_rst_n) lb0_mem <= '0;
end
```

- `V27`：跨时钟域同步寄存器声明必须标注 `(* ASYNC_REG = "TRUE" *)` 且不得复制。
- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V24`：复位分支独立优先，禁止把存储阵列复位与指针复位合并书写。
- `V30a`/`V30d`：可综合 RTL 禁止 `initial` 初始化存储阵列与仿真延时语句。
- `V32a`：禁止用组合逻辑门控时钟网络，时钟使能只走触发器 CE。
- `R16`：存储写端口在边沿过程用 `<=`，组合对齐赋值用 `=`。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，再迁入本片段并按 `V9` 隔离复位与无复位寄存器块。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. OOC 综合后执行 `fsk_wb.py doc update-synth`，核对 `run_synth.log` 中 `[Synth 8-6057]` 与 `[Synth 8-7052]` 均为 0。
4. 检查 `high_fanout.rpt` 与 `control_sets.rpt`，确认高扇出控制树已分支复制且控制集受控。
5. 仿真覆盖：行边界、帧首尾、随机 `i_pix_en` 停顿与行缓存读写同址时序。
