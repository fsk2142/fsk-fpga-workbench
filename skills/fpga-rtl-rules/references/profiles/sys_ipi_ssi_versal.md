# IPI Block Design 封装与 SSI/Versal 器件适配画像

> profiles: SYS_INT | 触发：IPI Block Design 封装、SSI 多 SLR 或 Versal 器件适配

## 1. IPI RTL Module Reference 封装规范

| 规则 | 要求 | 常见错误 |
| --- | --- | --- |
| 顶层语言 | IPI RTL Module Reference 顶层仅支持 Verilog-2001 或 VHDL，不支持 `.sv` 或 VHDL-2008 | 直接把 SystemVerilog 模块拖入 Block Design |
| 薄封装壳 | 在 `board_prj/rtl/board/` 下编写 `<mod>_bd_wrap.v`，仅含标量/扁平向量端口、`X_INTERFACE_*` 属性与内部 `.sv` 例化 | 端口打包结构体或二维数组；复制 RTL 源码触发镜像告警 |
| 接口三件套 | 端口声明正上方完整配套 `X_INTERFACE_INFO`、`X_INTERFACE_MODE`（显式 slave/master 方向）与 `X_INTERFACE_PARAMETER`（`ASSOCIATED_BUSIF`、`ASSOCIATED_RESET`、`FREQ_HZ`、`POLARITY`、`PROTOCOL`） | 缺少 MODE 导致接口推断拆散或方向错乱 |
| 地址窗口 | AXI4-Lite/AXI4 Slave 地址窗口为 2 的幂次且最小粒度 ≥4 KB（`C_AXIL_ADDR_W ≥ 12`），`ADDR_WIDTH`/`DATA_WIDTH` 与端口位宽严格一致 | 地址窗口小于 4 KB 或参数与端口不一致 |
| BD 名称 | Block Design 名称长度控在 ≤25 字符，避开 Windows 路径上限告警 | 名称过长导致综合/打包路径报错 |
| 打包流程 | 含 Module Reference 的 BD 不可直接打包为 IP，需先独立 Package IP 再集成 | 直接 Packaging 失败 |
| 多时钟归属 | 多时钟域模块在各时钟端口 `ASSOCIATED_BUSIF` 中精确绑定所属接口 | IPI 错插跨时钟桥或触发时钟域校验报错 |

```verilog
// 板级 IPI Module Reference 标准 Verilog-2001 薄封装壳（UG994）
module demo_ip_bd_wrap #(
    parameter integer C_AXIL_ADDR_W = 12, // 最小 4 KB 对齐，即 4096 字节
    parameter integer C_AXIS_DATA_W = 64
) (
    (* X_INTERFACE_INFO      = "xilinx.com:signal:clock:1.0 i_clk CLK" *)
    (* X_INTERFACE_MODE      = "slave" *)
    (* X_INTERFACE_PARAMETER = "XIL_INTERFACENAME i_clk, ASSOCIATED_BUSIF S_AXIL:S_AXIS:M_AXIS, ASSOCIATED_RESET i_rst_n, FREQ_HZ 200000000" *)
    input  wire                     i_clk,
    (* X_INTERFACE_INFO      = "xilinx.com:signal:reset:1.0 i_rst_n RST" *)
    (* X_INTERFACE_MODE      = "slave" *)
    (* X_INTERFACE_PARAMETER = "XIL_INTERFACENAME i_rst_n, POLARITY ACTIVE_LOW" *)
    input  wire                     i_rst_n,
    (* X_INTERFACE_INFO      = "xilinx.com:interface:aximm:1.0 S_AXIL AWADDR" *)
    (* X_INTERFACE_MODE      = "slave" *)
    (* X_INTERFACE_PARAMETER = "XIL_INTERFACENAME S_AXIL, PROTOCOL AXI4LITE, DATA_WIDTH 32, ADDR_WIDTH 12, ID_WIDTH 0, READ_WRITE_MODE READ_WRITE" *)
    input  wire [C_AXIL_ADDR_W-1:0] s_axil_awaddr,
    (* X_INTERFACE_INFO      = "xilinx.com:interface:aximm:1.0 S_AXIL AWVALID" *)
    input  wire                     s_axil_awvalid,
    (* X_INTERFACE_INFO      = "xilinx.com:interface:aximm:1.0 S_AXIL AWREADY" *)
    output wire                     s_axil_awready
);
    // 内部直接例化 SystemVerilog 真源核心模块，不复制其源码
endmodule
```

- 其余 AW/W/B/AR/R 及 S_AXIS/M_AXIS 信号共享同一接口名依次补齐，端口名保持扁平小写下划线风格。
- `X_INTERFACE_PARAMETER` 的具体参数组合须在目标板级工程经 `validate_bd_design` 实测核验。

## 2. 7 系列 / UltraScale+ SSI / Versal 器件差异表

| 维度 | 7 系列（Artix/Kintex/Virtex-7） | UltraScale / UltraScale+（含 SSI 多 SLR） | AMD Versal Adaptive SoC |
| --- | --- | --- | --- |
| DSP 硬核 | DSP48E1（25×18，48b P）；仅同步复位，无 Set | DSP48E2（27×18，48b P）；仅同步复位，无 Set | DSP58（27×24，58b P；INT8 3×(9×8) 点积、2×DSP58 18b 复数、DSP58E5 FP32/FP16）；允许全链统一同步或统一异步复位，严禁混用且无 Set |
| CLB 与 MUXF | 1 Slice = 4 LUT6 + 8 FF + 1 CS；含 MUXF7/8 | 1 CLB = 8 LUT6 + 16 FF（2 half-CLB，2 CS/half-CLB）；含 MUXF7/8/9 | 1 CLB = 32 LUT6 + 64 FF（50% 支持 LUTRAM/SRL，取消 MUXF7/8/9，改用 LUT 级联宽 MUX，控制集粒度更粗） |
| 综合默认 Retiming | `synth_design -retiming` 默认 auto = 关闭（OFF） | 默认 auto = 关闭（OFF） | 默认 auto = 开启（ON），关闭须显式 `-no_retiming`；谨防 CDC 出口或对齐寄存器被重定时 |
| 跨 SLR 物理互连 | 仅部分 Virtex-7 SSI 含 SLL | 专用 Laguna `TX_REG -> RX_REG`；RTL 显式插 2–3 级 `(* shreg_extract = "no" *)` 纯 FF；Pblock 按 `CLOCKREGION` 划定，禁止按 `LAGUNA` 划范围；后端 `phys_opt_design -slr_crossing_opt` | 取消独立 Laguna 寄存器，SLL 复用 CLB 寄存器；跨 SLR/远距 HBM 宽总线优先走 Modular NoC（`xpm_nmu_mm`/`xpm_nsu_mm` + `create_noc_connection`） |
| 布线拥塞与延迟占比 | Cell >25% 砍逻辑，Net >75% 治扇出/拥塞 | Cell >50% 砍逻辑，Net >50% 治扇出/控制集/拥塞；Rent >0.65 预警、>0.85 阻断 | 新增 CLB 输出多路复用与半周期保持修复；大流量用 NoC 卸载拥塞，支持 AUTO_PIPELINE（要求无控制集出口寄存器） |
| 控制集基准 | 1 Slice 1 CS | 2 CS/half-CLB | Control Set 沿用 UG1387/UG1388 7.5% 器件基准，严控广义大扇入 MUX 堆积 |

- 按 `.fpga-workbench.json` 的 `part` 前缀切换规则口径：显式 Versal 前缀白名单 `("xcvc", "xcvm", "xcvp", "xcvh", "xcve", "xcvr", "xcvs", "xqvc", "xqvm", "xqvp", "xqvh", "xqve", "xqvr", "xqvs")` 视为 Versal（Virtex UltraScale+ `xcvu*`、Zynq/Kintex/Automotive UltraScale+ `xczu*`/`xcku*`/`xcau*` 均不计入），放行全链统一异步复位，仅拦截混用复位与 Set。
- OOC 门禁按器件族切换 Cell/Net 诊断阈值，Versal 额外审阅 NoC QoS 报告。

## 3. 禁区与反例

- 禁止把 `.sv` 模块直接作为 IPI RTL Module Reference 顶层，也不得用 VHDL-2008 顶层端口。
- 禁止在薄封装壳端口使用打包结构体、二维数组或复制真源 `.sv` 源码。
- 禁止省略 `X_INTERFACE_MODE` 或用小于 4 KB 的非 2 次幂 AXI-Lite 地址窗口。
- 禁止在 UltraScale+ SSI 中把 Pblock 按 `LAGUNA` 划定，也不得省略 Laguna 前的 2–3 级纯 FF 流水。
- 禁止在 Versal 上沿用 MUXF7/8/9 假设或忽略默认开启的 Retiming 对 CDC 出口的影响。
- 禁止在 Versal 上混用同步与异步 DSP58 复位，或使用任何置 1（Set）操作。

## 4. 落地与验收

1. 在 `spec/spec.md` 登记目标器件族、是否为 SSI 多 SLR、是否使用 IPI Block Design 与 NoC。
2. IPI 封装后运行 `validate_bd_design`，确认接口推断、地址映射与时钟域归属无报错。
3. OOC 综合后执行 `fsk_wb.py doc update-synth`，核对 `synth.md` 器件声明与 `manifest.part` 一致。
4. SSI 器件核对跨 SLR 流水级数、`CLOCKREGION` Pblock 与 `phys_opt_design -slr_crossing_opt`。
5. Versal 核对 DSP58 位宽/复位策略、Retiming 边界与 NoC QoS 报告。
