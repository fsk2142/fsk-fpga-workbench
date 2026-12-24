# 多模块子系统集成、公共包治理、动态功耗与 INIT/热复位边界手册

按需阅读：拼装多模块子系统、升级 `*_pkg.sv` 公共包、审查动态功耗或上板发布前核对热复位边界时使用本手册。发布入口仍为 `fsk_wb.py status <subsystem> --check`、`fsk_wb.py doctor <subsystem> --strict` 与 `fsk_wb.py doc update-impl <board_prj> --release`。

## 1. 多模块子系统集成与五项统一契约

### 1.1 零业务逻辑互联与物理隔离

- 子系统顶层与 `*_top_prj/rtl/` 坚持**零业务逻辑纯互联原则**：只做端口互联、时钟复位分发与寄存器地址按需拼接，不承载业务算法或临时功能。
- **严禁向板级目录拷贝任何上游模块 `.sv` 镜像**：所有上游源码由 `prj/rtl_sources.tcl` 相对路径引用，且被 `prj/create_project.tcl`、`prj/run_board_synth.tcl` 与 `verif/run.do` 共同消费；该约束受 `doctor` D3 与 hook W03 硬校验。
- 全局时钟缓冲（MMCM/PLL/BUFGCE/BUFGCE_DIV）与 P11 复位定序器集中收口在顶层时钟复位管理子模块中；不得散落到各业务模块。
- 物理引脚原语（`IOBUF`、`IDDR`/`ODDR`、`IDELAYE2/E3`）隔离于 `rtl/arch/`；业务模块只暴露单向三线或并行数据接口，严禁内部 `1'bz` 与组合门控时钟。
- 接入 Vivado IP Integrator（Block Design）的自研 `.sv` 模块必须在 `board_prj/rtl/board/` 提供薄 Verilog-2001 封装壳（`*_bd_wrap.v`）：仅含扁平标量/向量端口、`X_INTERFACE_INFO`/`X_INTERFACE_MODE`/`X_INTERFACE_PARAMETER` 三件套与 `>= 4 KB` 的 2 的幂地址窗口，严禁直接把 `.sv` 模块拖入 BD。

### 1.2 五项统一契约（子系统 README.md / HANDOFF.md 必须锁定）

1. **端口命名统一（P1）**：标准总线使用 `s_axis_`/`m_axis_`/`s_axil_`/`m_axil_`/`s_axi_`/`m_axi_` 前缀；离散端口使用 `i_`/`o_`/`io_` 前缀；跨模块互联不得私自改名或混用前缀。
2. **复位体系统一**：全子系统统一同步低有效复位 `i_rst_n`；外部异步复位源由顶层基础设施同步释放后再分发，业务模块内部不再各自生成异步复位网络。
3. **协议侧带语义全链路冻结**：如公共包定义的 `tuser` 位掩码与宽度在全链路保持一致，禁止下游模块擅自缩窄端口来消除告警；需要裁剪时先更新公共包与规格再同步全部消费端。
4. **跨模块超时与错误码统一**：同一业务路径的超时常量（如整机查找超时常量）与错误码由顶层规格统一定义并下发，各模块不得私自采用不同阈值或私有错误编码。
5. **控制面从机统一口径**：全部控制面从机在统一偏移暴露只读 `VERSION`/`CAPABILITY` 字段，并执行 P13 标准未映射地址响应（按参数返回 `SLVERR` 或 `OKAY+0`，DECERR 仅归互连默认从机）。

## 2. `*_pkg.sv` 公共包治理五条纪律

公共包（如 `<prefix>_pkg`、协议侧带包）承担跨模块结构体、枚举与常量的单一真源职责，必须按以下五条纪律治理：

1. **独立成模块目录并申报元数据**：公共包独立成 `<prefix>_pkg/` 目录，在 `.fpga-workbench.json` 中声明 `"is_package": true` 与 `"synth_wrapper"`，通过轻量综合包装确认包内函数与类型 100% 可综合。
2. **无环编译拓扑**：编译顺序严格遵循“先包后模块”的无环拓扑；消费模块必须在 `manifest.deps` 中显式声明所依赖的包模块，`manifest_closure.py` 与 `run.do` 均按此拓扑排布，禁止形成循环包依赖。
3. **显式导入与自动函数**：模块参数或端口引用包符号时优先在 `module` 声明下方逐行显式写 `import pkg::sym;`，仅确需全包时使用 `import pkg::*;`；包内所有可综合函数必须显式声明 `function automatic`（`V31`）。
4. **结构体位宽与字段序冻结**：跨总线结构体统一用 `typedef struct packed` 冻结位宽与字段序；任何破坏性位宽或字段序变更须同步推进全部下游模块并跑通整机回归，严禁以隐式截断做兼容。
5. **纯可综合内容**：包内严禁夹带不可综合的 `string`/`class`、仿真延迟或绑死特定器件的物理坐标；纯常量、类型与可综合函数按职责集中管理，禁止在包内例化原语。

## 3. 动态功耗优化五项措施

在高频大容量 UltraScale+/Versal 器件中，RTL 级动态功耗治理不仅降低散热成本，也能减轻电源轨压降（IR Drop）带来的时序退化。按收益与安全性由高到低落实：

1. **源头 `BUFGCE` 域级时钟门控**：在时钟树源头用 `BUFGCE` 的 CE 引脚关断行/帧消隐期或空闲待机态的整个处理域，直接关断整棵时钟树分支翻转，远比向成千上万个触发器广播使能信号节能。**严禁**在业务 RTL 中用组合 LUT 门控时钟（触发 `V32a` 与 `TIMING-14`）。
2. **数据通路空闲态保持原值（Hold-When-Idle）**：在 `!i_vld` 空闲拍让流水级数据寄存器保持上一拍值而非强清为 `'0`，避免数据总线每拍在有效值与全 0 间无谓充放电使翻转率翻倍；仅涉密防侧信道或无 `valid` 门控的边界场景例外，并记录理由。
3. **BRAM 写模式优先选 `NO_CHANGE`（UltraScale+/Versal）**：依据 AMD UG573 与 AM007，在 UltraScale+/Versal 的 Simple Dual-Port 或无同口写读透传需求场景中，`NO_CHANGE` 写模式在写周期保持输出锁存器不翻转，相比 `READ_FIRST` 可节省约 **15%** 的 BRAM 动态功耗（Versal 已默认采用 `NO_CHANGE`）；注意 **7-Series SDP（`RAM_MODE="SDP"`）不支持 `NO_CHANGE`**，同钟建议 `READ_FIRST`、异钟建议 `WRITE_FIRST`，具体以目标器件手册与本机综合核对为准。
4. **UltraRAM 动态睡眠与 `AUTO_SLEEP` 边界**：对长空闲稀疏访问的 URAM288 可启用 SLEEP 或 XPM `AUTO_SLEEP_TIME` 自动休眠，但须谨记 UG974 两项限制：其一，`AUTO_SLEEP_TIME` 设得过低会导致频繁睡眠唤醒反而增大功耗，且总读延迟变为 `AUTO_SLEEP_TIME + READ_LATENCY`；其二，当 `READ_LATENCY <= 2` 时 XPM 仿真模型在休眠期会主动在 DOUT 输出 `'x`，必须将 `READ_LATENCY` 设为 `> 2` 才经延迟使能彻底屏蔽 X 传播。
5. **实现期定向 `power_opt_design`**：对 BRAM 占比高的板级设计，可在 `opt_design` 后按需执行 `set_power_opt -cell_types bram` 配合 `power_opt_design` 为存储阵列插入智能门控；对紧时序子模块使用 `-exclude_cells` 保护建立裕量。

- 功耗优化前后都必须保证功能回归与 OOC/板级时序门禁通过；不得为了省电关闭有效的复位或 valid 门控。

## 4. 上电配置 `INIT`（GSR）与运行期热复位硬边界

上电配置完成的全局置位/复位（GSR / Bitstream INIT）仅在器件加载比特流结束时执行一次；运行期软件发起的热复位或局部软复位**绝不会触发 GSR**。混淆两者必然造成“首次上电正常、软复位后卡死或脏数据残留”。

| 硬件对象 | 上电配置（GSR / INIT）物理行为 | 运行期热复位 / 软复位物理行为 | 规范设计边界与强制做法 |
| --- | --- | --- | --- |
| **控制/状态/有效位 FF** | 配置完成后由 GSR 置为 INIT 值（默认 0，`FDSE`/`FDPE` 默认 1） | **GSR 不触发**；仅靠显式 `i_rst_n` 复位分支恢复初态 | 严禁用 `logic st = 0;` 声明初值替代复位（`V20a`）；必须编写显式复位且使 INIT 极性与复位目标值一致 |
| **纯数据打拍流水 FF** | GSR 上电赋初值 | **推荐不接热复位**以压降控制集与复位扇出 | 强制由同拍 `valid` 门控全部下游消费，并经 Mid-Flight Reset + X 态注入仿真验证无效态绝不外泄 |
| **跨频单侧复位 CDC Toggle 源** | 可经 `// DECL_INIT_EXEMPT:` 合法保留 `= 1'b0` 声明初值，对齐仿真初态与上电相位 | 单侧软复位**不复位 Toggle 翻转位本身**（仅复位触发使能），或在目的域以同步化复位屏蔽边沿检测 | 根治“单侧复位清零 Toggle 伪造对端计数事件 +1”的隐患；跨域触发使能与翻转位分离治理 |
| **Block RAM 阵列** | 支持通过 `INIT_xx` / `.mem` 在比特流中初始化内容（默认全 0） | **无硬件阵列清零脚**；严禁写循环复位（`M07` 会退化为 FF） | 运行期逻辑清空采用“读写指针清零”或“Valid 位图寄存器表清零”；需物理清零时独立建后台 Scrub FSM 逐址写 0 |
| **UltraRAM（URAM288）阵列** | **UltraScale+ 上电恒清零且不支持自定义配置初值**；**Versal 支持** `INIT_000..INIT_3FF` 比特流初始化 | 同样无阵列热复位脚；`RST_A/B` 仅清输出与 ECC 流水寄存器 | UltraScale+ 严禁将 URAM 用作静态配置初值 ROM；两代器件运行期重置均走指针/Valid 位图或 Scrub FSM，复位期保持时钟稳定并禁异步复位驱动控制脚 |

## 5. 发布前签核清单

1. 子系统 `README.md` / `HANDOFF.md` 已锁定五项统一契约与公共包版本，无上游 RTL 镜像拷贝，`prj/rtl_sources.tcl` 相对路径引用正确。
2. `*_pkg.sv` 已通过轻量综合包装，依赖拓扑无环，结构体变更已同步全部下游并跑通整机回归。
3. 动态功耗优化五项措施已按需落实，功能回归、OOC 门禁与板级时序均无退化。
4. 热复位边界逐项核对完成：控制/有效位显式复位、纯数据流水由 `valid` 门控、BRAM/URAM 无写循环复位并具备指针/位图/Scrub 清空策略。
5. 执行 `fsk_wb.py doc update-impl <board_prj> --release`，确认 Release 审计通过：`DEBUG_CORES`、`MARK_DEBUG_NETS`、`VIO_ILA_CELLS` 全部为 `0`；随后执行 `fsk_wb.py status <subsystem> --check` 与 `fsk_wb.py doctor <subsystem> --strict` 全绿，文档证据与 RTL 哈希一致。
