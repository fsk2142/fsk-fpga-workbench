# P06 高鲁棒流式包处理 FSM 与 AXI4 Slave 边界

> profiles: BUS_PROTO, CTRL_FSM | 触发：流式包处理 FSM 或 AXI4/AXI4-Lite Slave

## 1. 适用与前置条件

| 接口类型 | 是否允许中途 Abort | 异常处理要求 |
| --- | --- | --- |
| AXI-Stream / 以太网帧 / 图像行帧流 | 允许且必须内置 Abort | 短包丢弃、Early-SOF 重同步、超时退回 IDLE |
| AMBA AXI4 / AXI4-Lite Slave | 严禁私自 Abort | 已接受事务必须走完 `AWLEN + 1`/`ARLEN + 1` 拍并返回 SLVERR |

- 状态覆盖：单拍包（SOF 与 `tlast` 同拍）、不足头长短帧、背靠背无空闲连续帧、Early-SOF、超时看门狗。
- 粘滞标志：`err_seen`/`hdr_done` 等帧级标志必须在帧尾、Early-SOF 或超时同拍清零，杜绝跨帧泄漏。
- 输出要求：事件脉冲严格寄存，避免 Mealy 组合毛刺穿透模块端口；`case` 必须带 `default`。
- 不适用：纯 AXI4 内存映射 Slave 的写/读通道控制，禁止套用流式 Abort 直接退回 IDLE。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template fsm` 生成标准十节骨架，迁入时按 `V9` 将独立寄存器拆分为单驱动 `always_ff`。

```systemverilog
// 流式包处理 FSM 核心：IDLE/HDR/BODY/DRAIN 四态与异常恢复
typedef enum logic [1:0] {
    ST_IDLE  = 2'd0,
    ST_HDR   = 2'd1,
    ST_BODY  = 2'd2,
    ST_DRAIN = 2'd3   // 异常中止后的残余排空态
} state_t;
(* fsm_safe_state = "default_state" *) state_t state;
state_t nxt_state;
logic   fire, timeout_hit, early_sof_hit, short_hdr_hit;
logic   hdr_last_beat;
// 排空态无条件吸收残拍，复位期门控 ready 为 0
assign fire          = s_tvalid && s_tready;
assign hdr_last_beat = (beat_cnt == CNT_W'(HDR_BEATS - 1));
assign timeout_hit   = (state != ST_IDLE) && (to_cnt == TO_W'(TIMEOUT_CY - 1));
assign early_sof_hit = fire && s_tuser_sof && (state != ST_IDLE);
assign short_hdr_hit = fire && s_tlast && (state == ST_HDR) && !hdr_last_beat;
always_comb begin
    nxt_state = state;
    case (state)
        ST_IDLE : begin
            if (fire) begin
                if (s_tlast) begin
                    nxt_state = ST_IDLE;       // 单拍包直接结束
                end else if (s_tuser_err) begin
                    nxt_state = ST_DRAIN;      // 异常标记进入排空态
                end else begin
                    nxt_state = ST_HDR;
                end
            end
        end
        ST_HDR : begin
            if (timeout_hit || early_sof_hit) begin
                nxt_state = ST_DRAIN;          // 超时或新帧早到优先中止
            end else if (fire) begin
                if (short_hdr_hit) begin
                    nxt_state = ST_IDLE;       // 短头已随 tlast 结束，直接回空闲避免吞下一帧
                end else if (s_tlast) begin
                    nxt_state = ST_IDLE;
                end else if (s_tuser_err) begin
                    nxt_state = ST_DRAIN;      // 非 tlast 的头拍错误标记才进入排空态
                end else if (hdr_last_beat) begin
                    nxt_state = ST_BODY;
                end else begin
                    nxt_state = ST_HDR;
                end
            end
        end
        ST_BODY : begin
            if (timeout_hit || early_sof_hit) begin
                nxt_state = ST_DRAIN;          // 超时或新帧早到优先中止
            end else if (fire) begin
                if (s_tlast) begin
                    nxt_state = ST_IDLE;
                end else if (s_tuser_err) begin
                    nxt_state = ST_DRAIN;
                end else begin
                    nxt_state = ST_BODY;
                end
            end
        end
        ST_DRAIN : begin
            if (timeout_hit) begin
                nxt_state = ST_IDLE;           // 排空超时回空闲
            end else if (fire && s_tlast) begin
                nxt_state = ST_IDLE;
            end
        end
        default : begin
            nxt_state = ST_IDLE;
        end
    endcase
end
```

- 超时与 Early-SOF 在实现时优先于普通 `fire` 判断，并在帧尾同拍清零计数与粘滞标志。
- `s_tready` 在 `ST_DRAIN` 恒为 1 吸收残拍；事件输出 `o_evt_pkt_ok`/`o_evt_pkt_drop` 严格寄存。

## 3. 禁区与反例

```systemverilog
// 反例：AXI4 Slave 遇内部超时直接退回 IDLE，导致互联永久挂死
if (timeout_hit) begin
    state <= ST_IDLE;
end
```

- `V29a`/`V29b`：禁止使用 `casex` 与 `synthesis full_case` 等综合指导注释。
- `R18`：`case` 语句必须显式给出 `default`，防止状态缺失时推断锁存。
- `V23`：所有 `if/else` 分支必须带 `begin/end`，禁止单行裸语句。
- `V9`：状态机次态、拍计数与事件输出必须拆分为单驱动 `always_ff`/`always_comb`。
- `R16`：边沿过程用 `<=`，组合次态用 `=`，禁止混用赋值写法。
- `V32b`：同一模块不得对同一时钟混用 `posedge` 与 `negedge`。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template fsm` 生成 FSM 骨架，再迁入本片段并按 `V9` 拆分寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真覆盖：单拍包、短头异常帧、背靠背无空闲、Early-SOF、上游 Abort 与超时退出。
4. AXI4 Slave 场景需覆盖越界地址与非法访问，验证完整走完突发并返回 SLVERR。
5. OOC 综合后执行 `fsk_wb.py doc update-synth`，检查逻辑级数与 `timing_summary.rpt` 满足预算。
