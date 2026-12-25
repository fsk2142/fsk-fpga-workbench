# P11 系统级多时钟复位顺序编排与 RDC 隔离

> profiles: CDC_RDC, SYS_INT | 触发：多时钟复位顺序编排、域间隔离门控或 RDC 防亚稳态

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 域内复位 | 每个时钟域独立使用 `xpm_cdc_async_rst` 或 2 级 `ASYNC_REG` 同步释放器，禁止组合门控异步复位 |
| 复位顺序 | 进入软复位先置位隔离 `iso_en` 并排空通道；退出复位先等 `locked`，再逐级释放 |
| 下游优先 | 进入复位先复位下游消费者域，再复位上游生产者域，确保上游清零跳变被下游隔离 |
| 隔离门控 | `iso_en` 为高时阻断跨域 `tvalid/tready` 握手与 Toggle 边沿采样，避免伪造计数事件 |
| 复位撤销 | 释放 CDC 同步链后延迟不少于 4 拍慢时钟周期，再撤销 `iso_en` 与上游复位 |
| 不适用 | 单时钟域且无跨域握手的简单模块 |

- 触发信号：软复位期间对端计数被伪触发、跨域握手在复位中传输半帧、或异步复位释放与时钟沿冲突产生亚稳态。
- 关键不变量：复位断言异步、释放同步；隔离信号覆盖所有跨域握手与边沿采样路径。
- 复位序列必须由状态机显式编排，禁止用多个独立计数器拼凑隐式顺序。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 复位定序状态：IDLE -> ISO -> RST_ASSERT -> WAIT_LOCK -> RST_RELEASE -> ISO_OFF
typedef enum logic [2:0] {
    RST_IDLE        = 3'd0,
    RST_ISO         = 3'd1,
    RST_ASSERT      = 3'd2,
    RST_WAIT_LOCK   = 3'd3,
    RST_RELEASE     = 3'd4,
    RST_ISO_OFF     = 3'd5
} rst_seq_t;
rst_seq_t rst_state;
rst_seq_t rst_next;
logic     iso_en;
// CDC: 隔离使能与域间握手门控：iso_en 期间强制拉低 tvalid/tready
always_ff @(posedge i_slow_clk) begin
    if (!i_slow_rst_n) begin
        iso_en <= 1'b1;
    end else if (rst_state == RST_ISO) begin
        iso_en <= 1'b1;
    end else if (rst_state == RST_ISO_OFF) begin
        iso_en <= 1'b0;
    end
end
assign m_axis_tvalid = iso_en ? 1'b0 : m_valid_int;
assign s_axis_tready = iso_en ? 1'b0 : s_ready_int;
// FSM: 复位定序主状态机：复位断言先下游后上游，释放先基础设施后上游
always_ff @(posedge i_slow_clk) begin
    if (!i_slow_rst_n) begin
        rst_state <= RST_IDLE;
    end else begin
        rst_state <= rst_next;
    end
end
always_comb begin
    rst_next = rst_state;
    case (rst_state)
        RST_IDLE: begin
            if (i_soft_rst) begin
                rst_next = RST_ISO;
            end
        end
        RST_ISO: begin
            if (i_chan_empty) begin
                rst_next = RST_ASSERT;
            end
        end
        RST_ASSERT: begin
            rst_next = RST_WAIT_LOCK;
        end
        RST_WAIT_LOCK: begin
            if (i_mmcm_locked) begin
                rst_next = RST_RELEASE;
            end
        end
        RST_RELEASE: begin
            if (release_cnt == 4'd4) begin
                rst_next = RST_ISO_OFF;
            end
        end
        RST_ISO_OFF: begin
            if (!i_soft_rst) begin
                rst_next = RST_IDLE;
            end
        end
        default: begin
            rst_next = RST_IDLE;
        end
    endcase
end
// CDC: 释放后延迟 4 拍慢时钟再撤销隔离，避免 CDC 同步链尚未稳定
always_ff @(posedge i_slow_clk) begin
    if (!i_slow_rst_n) begin
        release_cnt <= 4'd0;
    end else if (rst_state == RST_RELEASE) begin
        release_cnt <= release_cnt + 4'd1;
    end else begin
        release_cnt <= 4'd0;
    end
end
// 域内异步断言、同步释放复位桥，禁止组合门控复位
xpm_cdc_async_rst #(
    .DEST_SYNC_FF(2),
    .INIT_SYNC_FF(0),
    .RST_ACTIVE_HIGH(1)
) u_core_rst_bridge (
    .src_arst((rst_state == RST_ASSERT) || (rst_state == RST_WAIT_LOCK)),
    .dest_clk(i_core_clk),
    .dest_arst(core_rst)
);
```

- 进入复位时先隔离并等待 `i_chan_empty`，再复位下游消费者域，最后复位上游生产者域。
- 释放时等 `i_mmcm_locked` 与基础设施 `RDY` 稳定，逐级释放 CDC 同步链后再撤销 `iso_en`。

## 3. 禁区与反例

```systemverilog
// 反例：组合门控异步复位，且复位释放未同步到目的时钟域
assign arst_n = i_rst_n & ~i_soft_clr;
always_ff @(posedge i_core_clk or negedge arst_n) begin
    if (!arst_n) cnt <= '0;
    else cnt <= cnt + 1'b1;
end
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V24`：复位分支独立且优先，业务条件不得与复位条件合并。
- `V27`：跨时钟域同步寄存器必须标注 `(* ASYNC_REG = "TRUE" *)` 且不得复制。
- `V32a`：禁止用组合逻辑门控时钟，复位释放走专用同步释放路径。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成十节骨架，迁入本片段并按 `V9` 隔离复位与无复位寄存器块。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真注入运行中途软复位、单侧复位与慢时钟频偏，确认无伪造计数事件与半帧握手。
4. 综合后复核 CDC/RDC 报告，确认所有异步复位均来自同步释放器或输入端口直连。
