# P15 流式帧解析/组包、端序规范、转发策略与并行 CRC / 增量 Checksum

> profiles: BUS_PROTO, DATAPATH, CTRL_FSM | 触发：协议帧头解析与组包、大小端对齐、直通/存储转发选型、并行 CRC-32 与增量 Checksum

## 1. 适用与前置条件

| 转发架构 | 端到端延迟 | 片上缓存代价 | 坏帧/CRC 错帧处置机制 | 典型适用场景 |
| --- | --- | --- | --- | --- |
| **Cut-Through（直通转发）** | 极低（仅帧头解析 2–4 拍） | 极小（帧头寄存 + 浅 Skid） | 帧头已先发出，尾拍错帧时**必须**在 `m_axis_tlast` 同拍拉高 `m_axis_tuser[ERR]` 通知下游作废 | 超低延迟转发、直通交换、后端具备 `tuser` 撤销能力的流引擎 |
| **Store-and-Forward（存储转发）** | 整帧延迟（`>=` 整帧拍数） | 至少双最大帧 BRAM/URAM + 帧元数据 FIFO | 帧尾 CRC/校验和/短帧/超长帧校验失败时直接回滚写指针丢弃，**零坏帧泄漏** | 以太网协议栈（ICMP/UDP/TCP）、跨速率域适配、严禁污染主存的 DMA 写通路 |

| 环节 | 确定性工程规则 | 防错红线与关联门禁 |
| --- | --- | --- |
| **网络字节序** | 线协议高字节先到达（Big-Endian），AXI-Stream 第 0 字节位于 `tdata[7:0]`（小端字节通道）；多字节字段先用 `bswap16` 重排再比较或运算 | 直接比较裸 `tdata[15:0]`，长度/端口匹配错字节序 |
| **16 位互联网校验和** | 偶下标字节居高 8 位、奇下标字节居低 8 位，奇数总长度末字节隐含低 8 位补 0；`ones_comp_add16` 并行算 `a+b` 与 `a+b+1` 再按进位二选一，单进位链 | 串行双进位链拉长组合路径；忘记奇数字节补 0 |
| **RFC 1624 增量校验和** | 改 TTL/地址等字段用 `rfc1624_inc_csum` 更新，规避旧算法在累加和为 `0xFFFF` 时误算 `0xFFFF` 而非 `0x0000` | 整包重算或沿用有边界缺陷的旧式增量算法 |
| **CRC-32 单字节步进** | 本片段为 8-bit 流式字节步进示例：`crc_next = crc32_byte_step(crc_val, i_axis_tdata)`；末拍 `tlast` 当拍输出 `~crc_next` 并将 `crc_val` 重装 `32'hFFFF_FFFF` | 末拍未折入 CRC 或先寄存再输出 FCS，导致尾字节丢失与 FCS 错拍 |
| **宽总线非满宽末拍** | 32/64-bit 满宽用并行展开（LUT6 归约 2–3 级）；非满宽 `tkeep` 末拍在 32–64 bit 总线上用 4/8 路预计算查表 + 1 级 MUX 后寄存输出，128–256 bit 总线按 2 拍折半折叠 | 单拍大扇入多路选择成为最差时序路径（M15） |
| **帧级粘滞标志** | 跨周期判据（如 14 字节头-only 帧）寄存 1 拍并在消费后立即清零；帧级粘滞标志严禁活过所属帧 | 标志残留跨帧污染，尾帧误判 |

- 关键不变量：FCS 输出与末拍 CRC 步进同拍一致；CRC 状态寄存器在帧尾无条件重装初态，背靠背帧零气泡。
- 复位策略：`crc_val` 与控制有效位同步复位；纯数据流水寄存器可只由 `valid` 门控不复位。

## 2. 最小骨架（片段）

> 注意：以下为可综合模块体核心片段，不可直接落盘；须先执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成标准十节骨架，迁入时按 `V9` 严格隔离带复位控制寄存器与无复位数据载荷。

```systemverilog
// 显式字节序转换函数（V31 automatic）：消除网络大端与 AXIS 小端错位
function automatic logic [15:0] bswap16(input logic [15:0] val);
    return {val[7:0], val[15:8]};
endfunction
// 16 位反码端回进位并行加法：并行算 a+b 与 a+b+1 再按进位选通，防双进位链
function automatic logic [15:0] ones_comp_add16(
    input logic [15:0] a,
    input logic [15:0] b
);
    logic [16:0] sum0;
    logic [16:0] sum1;
    sum0 = {1'b0, a} + {1'b0, b};
    sum1 = {1'b0, a} + {1'b0, b} + 17'd1;
    return sum0[16] ? sum1[15:0] : sum0[15:0];
endfunction
// RFC 1624 增量校验和更新：精确覆盖 0xFFFF -> 0x0000 边界（V31 automatic）
function automatic logic [15:0] rfc1624_inc_csum(
    input logic [15:0] hc_old,
    input logic [15:0] m_old,
    input logic [15:0] m_new
);
    logic [15:0] step1;
    logic [15:0] step2;
    step1 = ones_comp_add16(~hc_old, ~m_old);
    step2 = ones_comp_add16(step1, m_new);
    return ~step2;
endfunction
// IEEE 802.3 以太网 CRC-32 单字节并行步进（反射多项式 0xEDB88320）
function automatic logic [31:0] crc32_byte_step(
    input logic [31:0] crc_in,
    input logic [7:0]  din_byte
);
    logic [31:0] c;
    logic        fb;
    c = crc_in;
    for (int i = 0; i < 8; i = i + 1) begin
        fb = c[0] ^ din_byte[i];
        c  = {1'b0, c[31:1]} ^ (fb ? 32'hEDB8_8320 : 32'h0000_0000);
    end
    return c;
endfunction
// 本片段为 8-bit 流式字节步进示例：i_axis_fire 为 valid && ready 的握手同拍标志
// 先组合计算本拍 CRC 步进值，再于 tlast 末拍输出反码 FCS 并重装全 1 初态（V9）
assign crc_next = crc32_byte_step(crc_val, i_axis_tdata);
assign o_fcs_valid = i_axis_fire && i_axis_tlast;
assign o_fcs_data  = ~crc_next;
// DATA: 逐拍更新 CRC-32 状态并在 tlast 末拍重装全 1 初态
always_ff @( posedge i_clk ) begin
    if ( !i_rst_n ) begin
        crc_val <= 32'hFFFF_FFFF;
    end else if ( i_axis_fire ) begin
        if ( i_axis_tlast ) begin
            crc_val <= 32'hFFFF_FFFF;
        end else begin
            crc_val <= crc_next;
        end
    end
end
// 宽总线 32/64/128/256-bit 非满宽 tkeep 末拍：先按 tkeep 选有效字节集合折叠步进，
// 32-64 bit 用预计算查表 + 1 级 MUX 寄存输出，128-256 bit 按 2 拍折半折叠
```

- 8-bit 示例将宽总线折叠留给独立末拍折叠单元：`tkeep` 稀疏字节须先左对齐紧凑后再参与 CRC，严禁把无效字节并入多项式。
- Cut-Through 场景必须把帧尾 CRC 校验结果在同一 `m_axis_tlast` 拍经 `m_axis_tuser[ERR]` 传下游；Store-and-Forward 场景在帧尾成功后才提交读指针。

## 3. 禁区与反例

```systemverilog
// 反例：末拍 tlast 未把尾字节折入 CRC，且 FCS 寄存一拍导致与 tlast 错拍
always_ff @( posedge i_clk ) begin
    if (i_axis_fire && !i_axis_tlast) crc_val <= crc32_byte_step(crc_val, i_axis_tdata);
end
assign o_fcs_data = ~crc_val;
```

- `V9`：同事务且同复位策略的寄存器可共享 `always_ff`，严禁在同一 `always_ff` 内混写有复位控制寄存器与无复位数据载荷。
- `V31`：所有可综合 `function` 显式声明 `automatic`，避免多调用点共享局部变量。
- `M24`/`V34`：并行校验和与 CRC 常量显式定宽（如 `17'd1`、`32'hEDB8_8320`），禁止裸十进制位宽强转与进位丢失。
- `M15`/`M16`：满宽 CRC 展开应归约在 2–3 级 LUT6；32–64 bit 总线非满宽 `tkeep` 末拍用 4/8 路预计算查表 + 1 级 MUX 后寄存输出，128–256 bit 总线按 2 拍折半折叠，禁止单拍大扇入 MUX。
- 帧级粘滞标志必须在本帧结束时清零；跨周期判据寄存 1 拍消费后清零，禁止活过所属帧。

## 4. 落地与验收

1. 执行 `fsk_wb.py new --kind module --subsystem <subsys> --name <mod> --clock i_clk=<T_ns> --template axis` 生成十节骨架，迁入片段并按 `V9` 拆分 CRC/状态寄存器。
2. 运行 `fsk_wb.py tidy --apply`，再执行 `core` 与 `habits` 静态门禁。
3. 仿真覆盖单字节帧、最大帧、背靠背帧、`tlast` 末拍 FCS、端序重排与 RFC 1624 的 `0xFFFF -> 0x0000` 边界。
4. 宽总线工程补充稀疏 `tkeep` 末拍与随机反压对比独立参考模型，确认逐拍 CRC 与最终 FCS 0 LSB 一致。
