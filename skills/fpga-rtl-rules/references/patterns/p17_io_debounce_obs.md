# P17 外部异步引脚去抖、顶层 IOBUF 三态隔离与片上可观测性

> profiles: SYS_INT, CTRL_FSM | 触发：慢速异步引脚去抖、I2C/MDIO/GPIO 三态 IOBUF 隔离与片上可观测性

## 1. 适用与前置条件

| 机制 | 确定性硬件语义 | 典型错法与事故机理 |
| --- | --- | --- |
| **异步引脚同步** | 外部按键/光耦告警先经 2 级 `(* ASYNC_REG = "TRUE" *)` 触发器同步（V27/M19b），严禁直驱计数逻辑 | 组合毛刺或亚稳态直接进入业务计数 |
| **参数化去抖** | `STABLE_CYCLES` 为公开 parameter：板上取物理毫秒级计数，仿真重载 4–32 拍加速；任意毛刺回稳态即归零重计 | 硬编码长计数导致长超时分支仿真不可达 |
| **三态唯一隔离** | 核心业务模块只暴露 `i_io_in/o_io_out/o_io_t` 三线；仅顶层或 `rtl/arch/` 例化 `IOBUF`，`T=1'b1` 为高阻输入、`T=1'b0` 为输出驱动 | 内部逻辑写 `1'bz` 被综合改写为 MUX，仿真与网表行为分歧 |
| **上电高阻** | `(* IOB = "TRUE" *)` 输出寄存，`pad_t_q` 复位强制 `1'b1` 防上电瞬间与外部总线驱动冲突 | 复位期驱动外部总线导致短路或总线争用 |
| **Sticky 位宽对齐** | `input logic [1:0] i_csr_obs_w1c` 必须声明 2-bit 与 `obs_sticky_q` 对齐；W1C 硬件置位优先 | 1-bit `~1'b1` 零扩展为 `2'b10` 导致高位粘滞永不清零 |
| **看门狗电平语义** | `wdog_timeout_evt` 为电平信号：持续卡死期间保持置位，接入 W1C 粘滞位后须先解除卡死再软件清零 | 误当单拍脉冲，软件清后持续卡死被再次置位 |
| **水位峰值可观测** | 峰值寄存器记录历史最大水位，软件清零后继续追踪（`i_cur_level` 重载） | 仅看当前水位，偶发峰值丢失 |
| **FSM 只读映射** | 定宽零扩展映射 `o_dbg_fsm_ro` 至 CSR 只读字段，实现产线零重编排障 | 直连内部未定宽状态导致 CSR 字段错位 |

- 协议前提：异步引脚不得直接参与组合输出；去抖后电平与上升沿脉冲均来自同步寄存器；IOBUF 三线极性必须与 UNISIM `IOBUF` 一致。
- 复位策略：同步链、去抖电平、看门狗与粘滞位均同步低有效复位；`pad_t_q` 复位强制高阻；数据流水可只由 `valid` 门控。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成标准十节骨架，迁入时按 `V9` 保持单驱动并保留全部中文注释。

```systemverilog
// ==================== P17-A：2FF ASYNC_REG + 稳定计数去抖 + 单拍上升沿 ====================
localparam int unsigned DEB_CNT_W    = (STABLE_CYCLES <= 1) ? 1 : $clog2(STABLE_CYCLES); // V28 保护
localparam int unsigned STABLE_MAX_U = (STABLE_CYCLES <= 1) ? 0 : (STABLE_CYCLES - 1);
localparam logic [DEB_CNT_W-1:0] DEB_CNT_MAX = DEB_CNT_W'(STABLE_MAX_U);
localparam logic [DEB_CNT_W-1:0] DEB_CNT_ONE = DEB_CNT_W'(1'b1); // V34 合规且兼容 DEB_CNT_W==1
(* ASYNC_REG = "TRUE" *) logic pin_meta_q;
(* ASYNC_REG = "TRUE" *) logic pin_sync_q;
// 2 级同步链各自单驱动，严禁被后端复制（V9/V27/M19b/M19c）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin pin_meta_q <= IDLE_LVL; end
    else            begin pin_meta_q <= i_async_pin; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin pin_sync_q <= IDLE_LVL; end
    else            begin pin_sync_q <= pin_meta_q; end
end
// 稳定计数与稳态翻转：任意短毛刺回到原稳态即归零重计（V9 单驱动）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        deb_cnt_q <= '0;
    end else if ( pin_sync_q == deb_q ) begin
        deb_cnt_q <= '0;
    end else if ( deb_cnt_q == DEB_CNT_MAX ) begin
        deb_cnt_q <= '0;
    end else begin
        deb_cnt_q <= deb_cnt_q + DEB_CNT_ONE;
    end
end
// 稳定计数达到阈值才翻转去抖电平，STABLE_CYCLES 可参数化缩微加速仿真
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        deb_q <= IDLE_LVL;
    end else if ( (pin_sync_q != deb_q) && (deb_cnt_q == DEB_CNT_MAX) ) begin
        deb_q <= pin_sync_q;
    end
end
// 延迟一拍生成单拍上升沿脉冲，供控制面计数或中断使用
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        deb_d1_q <= IDLE_LVL;
    end else begin
        deb_d1_q <= deb_q;
    end
end
assign o_deb_level = deb_q;
assign o_deb_rise  = deb_q && (!deb_d1_q);
// ==================== P17-B：顶层/arch 三态 IOBUF 唯一隔离点（核心 IP 严禁 1'bz） ====================
(* IOB = "TRUE" *) logic pad_out_q;
(* IOB = "TRUE" *) logic pad_t_q;
// 复位强制高阻 T=1'b1 防上电驱动冲突，pad_out_q 复位清零并各由单驱动 always_ff 更新
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin pad_t_q <= 1'b1; end
    else            begin pad_t_q <= i_core_io_t; end
end
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin pad_out_q <= 1'b0; end
    else            begin pad_out_q <= i_core_io_out; end
end
IOBUF u_pad_iobuf (
    .IO ( io_ext_pad ), .I ( pad_out_q ), .O ( o_core_io_in ), .T ( pad_t_q )
);
// ==================== P17-C：片上零重编可观测性（Sticky / 水位峰值 / 看门狗 / FSM 只读） ====================
// 输入端口声明必须是 input logic [1:0] i_csr_obs_w1c（2-bit 与 obs_sticky_q 对齐），
// 严禁声明 1-bit：~1'b1 会零扩展成 2'b10，导致高位粘滞位永不清零
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        obs_sticky_q <= 2'b00;
    end else begin
        obs_sticky_q <= (obs_sticky_q & (~i_csr_obs_w1c)) | {i_ovf_evt, wdog_timeout_evt};
    end
end
// 1) FIFO/背压水位峰值记录：软件清零后以当前水位为新起点继续追踪（V9 单驱动）
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        wmark_max_q <= '0;
    end else if ( i_csr_clr_wmark ) begin
        wmark_max_q <= i_cur_level;
    end else if ( i_cur_level > wmark_max_q ) begin
        wmark_max_q <= i_cur_level;
    end
end
// 2) 握手停顿看门狗：监测 valid && !ready 连续拍数，超限触发超时事件
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        wdog_cnt_q <= '0;
    end else if ( !(i_mon_valid && (!i_mon_ready)) ) begin
        wdog_cnt_q <= '0;
    end else if ( wdog_cnt_q != WDOG_LIMIT ) begin
        wdog_cnt_q <= wdog_cnt_q + WDOG_W'(1'b1);
    end
end
// 超时事件为电平信号：持续卡死期间保持置位，接入 W1C 粘滞位须先解除卡死再清中断
assign wdog_timeout_evt = i_mon_valid && (!i_mon_ready) && (wdog_cnt_q == WDOG_LIMIT);
// 3) FSM 状态只读映射：定宽零扩展输出至 CSR 只读字段，便于产线零重编排障
assign o_dbg_fsm_ro = 8'(unsigned'(i_cur_fsm_state));
```

- `STABLE_CYCLES` 必须参数化并在仿真中缩微重载（如 4–32 拍），保证去抖与长超时恢复分支在有限仿真窗口内可达。
- `wdog_timeout_evt` 为电平信号：接入 W1C 粘滞位后只要上游持续卡死就会保持置位；软件清零前须先恢复握手或复位相关通道。

## 3. 禁区与反例

```systemverilog
// 反例：1-bit W1C 掩码取反高位补 1 导致粘滞位永不清零，且内部直接写三态
assign obs_sticky_q = obs_sticky_q & (~i_csr_obs_w1c[0]);
assign io_ext_pad  = i_core_io_t ? 1'bz : i_core_io_out;
```

- `V9`：同步链、去抖电平、计数器、`pad_t_q`/`pad_out_q` 与粘滞位必须各自单驱动 `always_ff`。
- `V27`/`M19b`/`M19c`：2 级同步寄存器必须标注 `(* ASYNC_REG = "TRUE" *)` 且禁止复制与组合前级。
- `V34`/`M28`：`DEB_CNT_W` 与 `WDOG_W` 常量用定宽 `'(1'b1)` 或带基数形式，兼容位宽 1 与参数缩微。
- `V32a`/`M25`：禁止组合逻辑门控时钟（改用触发器使能或源头 `BUFGCE`），组合 ready 必须受复位门控。
- 三态隔离：业务模块内部严禁 `1'bz`；`IOBUF` 仅允许在板级顶层或 `rtl/arch/` 唯一例化点出现，`pad_t_q` 复位必须为 `1'b1`。
- 可观测口径：`i_csr_obs_w1c` 必须 2-bit 与 `obs_sticky_q` 对齐；`wdog_timeout_evt` 电平语义需在 CSR 文档中明确为“持续卡死保持置位”。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成十节骨架，迁入片段并按 `V9` 拆分全部寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真将 `STABLE_CYCLES` 缩微重载并覆盖短毛刺、电平抖动、持续卡死看门狗、W1C 同拍冲突、水位峰值清零与 `pad_t_q` 上电高阻。
4. 综合后核对 `IOBUF` 唯一例化点、`ASYNC_REG` 未被复制、无内部三态，并执行 `fsk_wb.py doc update-synth`。
