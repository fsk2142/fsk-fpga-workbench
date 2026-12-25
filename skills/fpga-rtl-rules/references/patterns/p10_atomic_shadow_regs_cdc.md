# P10 控制面原子寄存器组、Shadow 提交与 CDC 双缓冲

> profiles: BUS_PROTO, CDC_RDC | 触发：控制面多寄存器原子更新、Shadow 提交或跨域配置防撕裂

## 1. 适用与前置条件

| 项 | 约束 |
| --- | --- |
| 三层解耦 | 控制域写 `shadow_cfg`，提交时整组锁存到 `hold_cfg`，核心域经 CDC 收到 `pending_cfg` |
| 提交互斥 | `commit_busy` 为高时拒绝软件重入，并暴露 `STAT.COMMIT_BUSY` 与 `CFG_EPOCH` |
| 原子切换 | 核心域仅在 `pending_valid && (frame_sof || core_idle)` 边界单拍切换到 `active_cfg` |
| CDC 搬运 | 整组配置用 4 相电平握手（`xpm_cdc_handshake`）搬运（或标准 4 相 Toggle+Hold），`hold_cfg` 在 `src_send` 有效到 `src_rcv` 回零期间绝对稳定 |
| XDC 约束 | 含 `xpm_cdc_handshake` 的时钟对禁止 `set_clock_groups -asynchronous`，否则会覆盖宏内置 `set_max_delay`/`set_bus_skew` |
| 不适用 | 单寄存器静态配置且软件保证空闲期写入的简单 IP |

- 触发信号：帧处理中参数半新半旧、软件连续写寄存器导致撕裂、或 CDC 握手未完成时核心域提前读取。
- 关键不变量：`hold_cfg` 在 4 相电平握手（`src_send` 拉高到 `src_rcv` 返回并回零）完成前不得被改写；核心域只在帧边界提交 `active_cfg`。
- 复位策略：控制域与核心域各自使用"异步断言、同步释放"复位，综合使用 XPM 复位同步器。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 控制域：整组配置打包后锁存到 hold_cfg，提交期间保持绝对稳定
logic [CFG_W-1:0] shadow_cfg;
logic [CFG_W-1:0] hold_cfg;
logic             commit_busy;
logic             commit_accept;
logic             src_send_flag;
logic             src_rcv;
logic             dest_req;
logic             dest_ack;
// 仅在 4 相电平握手完全空闲（!commit_busy 且 !src_rcv）时接受新提交
assign commit_accept = i_commit_wr && !commit_busy && !src_rcv;
// CDC: 4 相电平握手发送：提交拉高 send，收到 rcv 后回零，等待 rcv 撤销
always_ff @(posedge i_aclk) begin
    if (!i_aresetn) begin
        src_send_flag <= 1'b0;
    end else if (commit_accept) begin
        src_send_flag <= 1'b1;
    end else if (src_rcv) begin
        src_send_flag <= 1'b0;
    end
end
// CTRL: 提交互斥：仅当 send 与 rcv 均回到 0 才释放 commit_busy，杜绝偶数次提交丢失
always_ff @(posedge i_aclk) begin
    if (!i_aresetn) begin
        commit_busy <= 1'b0;
    end else if (commit_accept) begin
        commit_busy <= 1'b1;
    end else if (!src_send_flag && !src_rcv) begin
        commit_busy <= 1'b0;
    end
end
// CDC: 提交时整组锁存 hold_cfg，供跨时钟域握手采样
always_ff @(posedge i_aclk) begin
    if (!i_aresetn) begin
        hold_cfg <= '0;
    end else if (commit_accept) begin
        hold_cfg <= shadow_cfg;
    end
end
assign o_commit_busy = commit_busy;
// 跨时钟域整组配置搬运：xpm_cdc_handshake 4 相电平握手保证 hold_cfg 原子送达核心域
xpm_cdc_handshake #(
    .DEST_EXT_HSK(1),
    .DEST_SYNC_FF(2),
    .INIT_SYNC_FF(0),
    .SRC_SYNC_FF(2),
    .WIDTH(CFG_W)
) u_cfg_cdc (
    .src_clk(i_aclk),
    .src_rst(!i_aresetn),
    .src_send(src_send_flag),
    .src_rcv(src_rcv),
    .src_in(hold_cfg),
    .dest_clk(i_core_clk),
    .dest_rst(!i_core_rst_n),
    .dest_req(dest_req),
    .dest_ack(dest_ack),
    .dest_out(pending_cfg)
);
// PIPE: 核心域：仅在帧首或空闲边界单拍原子切换 active_cfg，并寄存 dest_ack
always_ff @(posedge i_core_clk) begin
    if (!i_core_rst_n) begin
        active_cfg <= '0;
        dest_ack <= 1'b0;
    end else if (!dest_ack && dest_req && (i_frame_sof || i_core_idle)) begin
        active_cfg <= pending_cfg;
        dest_ack <= 1'b1;
    end else if (!dest_req) begin
        dest_ack <= 1'b0;
    end
end
```

- 核心域 `active_cfg` 只在帧边界更新，帧内全部流水阶段共享同一配置快照。
- 软件读取 `CFG_EPOCH` 判断提交是否已完成，禁止在 `COMMIT_BUSY=1` 时重复写入。

## 3. 禁区与反例

```systemverilog
// 反例：核心域直接异步采样控制域寄存器，多比特配置跨域撕裂
always_ff @(posedge i_core_clk) active_cfg <= shadow_cfg;
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V24`：复位分支独立且优先，业务条件不得与复位条件合并。
- `V27`：跨时钟域同步寄存器声明必须标注 `(* ASYNC_REG = "TRUE" *)` 且不得复制。
- `V30d`：可综合 RTL 禁止使用 `initial` 初始化配置寄存器。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template register` 生成十节骨架，迁入本片段并按 `V9` 隔离复位与无复位寄存器块。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. XDC 中不得对 `xpm_cdc_handshake` 相关时钟对叠加 `set_clock_groups -asynchronous`。
4. 仿真覆盖提交中重入、帧中提交、跨域延迟与复位恢复，确认无半帧配置撕裂。
