# P03 同步读 BRAM/URAM（DOA_REG/OREG）反压零错位预读架构

> profiles: MEM_FIFO | 触发：同步读 BRAM/URAM（DOA_REG/OREG）遇下游反压

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 读延迟 | `L_rd = 1` 时可用地址前瞻；`L_rd = 2`（`DOA_REG=1`/`OREG=1`）必须走信用预读 |
| 缓冲深度 | 弹性缓冲 `BUF_D ≥ L_rd + 2`（2 拍读对应 4 槽），保证稳态 `II = 1` |
| 硬核吸收 | 首级读出 `ram_q0` 单扇出直入无复位 `ram_q1`，禁止复位、多扇出与反馈 |
| 时钟频率 | ≥150 MHz 必须开启 BRAM `DOA_REG=1` 或 URAM `OREG=1`/`NBPIPE ≥ 1` |
| 不适用 | 异步读分布式 RAM、单拍低频只需直读且下游无反压的场景 |

- 关键不变量：`eb_cnt + 管道在途请求数 + cred_free == BUF_D`，任何时刻不得上溢。
- 反压隔离：下游 `m_ready` 只与弹性缓冲交互，不得组合接入 BRAM 的 `EN/REGCE`。
- URAM 约束：`rd_vld_pipe` 与 `BUF_D` 按 `NBPIPE + 2` 扩展，Port A 固定只读、Port B 固定只写。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 2 拍同步读 BRAM 信用预读核心：缓冲深度 BUF_D >= 读延迟 + 2
localparam int unsigned BUF_D  = 4;
localparam int unsigned BUF_AW = 2, CRED_W = 3;
(* ram_style = "block" *) logic [DATA_W-1:0] mem [0:(1<<ADDR_W)-1];
logic [DATA_W-1:0] ram_q0;
logic [DATA_W-1:0] ram_q1;
logic [1:0]        rd_vld_pipe;
logic [CRED_W-1:0] cred_free;
logic [DATA_W-1:0] eb_mem [0:BUF_D-1];
logic [BUF_AW-1:0] eb_wptr;
logic [BUF_AW-1:0] eb_rptr;
logic [CRED_W-1:0] eb_cnt;
logic              issue_rd;
logic              eb_push;
logic              eb_pop;
assign issue_rd   = i_rd_has_data && (cred_free != '0);
assign eb_push    = rd_vld_pipe[1];
assign eb_pop     = (eb_cnt != '0) && m_ready;
// MEM: 存储写端口独立成块，避免与读输出寄存器合并
always_ff @(posedge i_clk) begin
    if (i_wr_en) begin
        mem[i_wr_addr] <= i_wr_data;
    end
end
// MEM: BRAM 首级读出：单扇出且无复位，便于吸收 DOA_REG
always_ff @(posedge i_clk) begin
    if (issue_rd) begin
        ram_q0 <= mem[i_rd_addr_cur];
    end
end
// PIPE: 第 2 拍输出寄存器：无复位、单扇出，满足 DOA_REG 吸收条件
always_ff @(posedge i_clk) begin
    ram_q1 <= ram_q0;
end
// PIPE: 在途有效链：每拍移入发射标志
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        rd_vld_pipe <= 2'b00;
    end else begin
        rd_vld_pipe <= {rd_vld_pipe[0], issue_rd};
    end
end
// CTRL: 信用计数：发射减一，下游握手释放一
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        cred_free <= CRED_W'(BUF_D);
    end else begin
        cred_free <= cred_free - (issue_rd ? CRED_W'(1'b1) : '0)
                                 + (eb_pop   ? CRED_W'(1'b1) : '0);
    end
end
// MEM: 弹性缓冲槽数据写入（无复位，仅压入拍写）
always_ff @(posedge i_clk) begin
    if (eb_push) begin
        eb_mem[eb_wptr] <= ram_q1;
    end
end
// CTRL: 弹性缓冲写指针：仅在有效压入时递增
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        eb_wptr <= '0;
    end else if (eb_push) begin
        eb_wptr <= eb_wptr + BUF_AW'(1'b1);
    end
end
// CTRL: 弹性缓冲读指针：仅在下游握手弹出时递增
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        eb_rptr <= '0;
    end else if (eb_pop) begin
        eb_rptr <= eb_rptr + BUF_AW'(1'b1);
    end
end
// CTRL: 缓冲计数：仅随 push/pop 增减，不在此重复扣减 cred_free
always_ff @(posedge i_clk) begin
    if (!i_rst_n) begin
        eb_cnt <= '0;
    end else if (eb_push && !eb_pop) begin
        eb_cnt <= eb_cnt + CRED_W'(1'b1);
    end else if (eb_pop && !eb_push) begin
        eb_cnt <= eb_cnt - CRED_W'(1'b1);
    end
end
assign m_valid = (eb_cnt != '0);
assign m_data  = eb_mem[eb_rptr];
```

- 指针与计数：`eb_wptr/eb_rptr` 按 `BUF_AW'(1'b1)` 递增，`eb_cnt` 仅随 `eb_push`/`eb_pop` 加减；`cred_free` 由 `issue_rd` 减一、由 `eb_pop` 加一，不要在 `eb_cnt` 更新里重复扣减。`o_rd_issue` 与 `issue_rd` 同源输出。
- 低频 1 拍模式：地址按 `rd_ptr + (m_fire ? 1 : 0)` 前瞻，停顿期反复重读当前地址。

## 3. 禁区与反例

```systemverilog
// 反例：反压直接接 BRAM 使能，且预读地址误用 idx + 1 导致停顿错位
always_ff @(posedge i_clk) begin
    if (m_ready) begin
        ram_q0 <= mem[i_rd_addr + 1'b1];
    end
end
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V24`：复位条件独立书写，不得将数据阵列复位与指针复位混在同一分支。
- `V30a`/`V30d`：可综合 RTL 禁止 `initial` 初始化存储阵列与仿真延时语句。
- `V32a`：禁止用组合逻辑门控时钟网络，时钟使能只走触发器 CE。
- `R16`：存储写端口在边沿过程使用 `<=`，禁止阻塞赋值造成仿真竞争。
- `O02`：例化 FIFO/BRAM 时核对其全部输入端口，不得遗漏连接。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成骨架，将本片段迁入模块体核心区。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 运行 OOC 综合后执行 `fsk_wb.py doc update-synth`，核对 `run_synth.log` 中 `[Synth 8-6057]`（URAM 无流水）与 `[Synth 8-7052]`（BRAM 缺输出寄存器）均为 0。
4. 检查 `run_synth.log` 是否存在 `[Synth 8-439]` XPM 未识别告警，必要时确认 `auto_detect_xpm`。
5. 仿真覆盖：下游随机反压、单拍停顿、最大深度上溢边界与连续满速流。
