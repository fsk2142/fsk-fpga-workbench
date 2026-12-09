# AMD 器件资源与原语指导

只有目标器件已经确认属于 AMD，且任务涉及专用资源、原语、XPM 或综合属性时才读取。没有指定器件时不默认 UltraScale+。以下资料核对日期为 2026-11-27；链接可能指向较新版本，实际设计以所用器件和 Vivado 版本匹配的手册为准。

## 先确认依据

从真实工程获得器件、工具版本、配置、时钟复位和资源目标。原语/XPM 的端口、宽度、参数合法值、复位要求及属性位置需核对官方资料；可用版本匹配的本地手册、官方网页或宿主实际提供的文档搜索能力，不依赖固定 MCP 名称。资料不完整时明确缺项，不能猜参数。普通 RTL 不因这一参考而强制运行综合。

## 复位与资源映射

- 是否复位及复位极性来自功能契约。逐个状态和载荷判断复位是否必要；不复位的载荷必须在无效时不可观察，并由控制/启动协议保证。新接口可讨论同步复位的资源优势，不能为优化擅改既有复位接口。[UG949 复位使用](https://docs.amd.com/r/2024.2-English/ug949-vivado-design-methodology/When-and-Where-to-Use-a-Reset)
- UltraScale/UltraScale+ FDRE 具有 IS_R_INVERTED，不能直接把低有效同步复位判为额外 LUT 或违规。DSP48E2 的内部寄存器具有同步复位及对应的极性配置；需要映射到内部寄存器时按具体端口能力编写，不一概禁止复位。[FDRE](https://docs.amd.com/r/en-US/ug974-vivado-ultrascale-libraries/FDRE)、[DSP48E2](https://docs.amd.com/r/en-US/ug974-vivado-ultrascale-libraries/DSP48E2)
- 预期推断 BRAM/分布式 RAM 的存储阵列本体**严禁加全局清零复位**（只复位指针、控制状态与有效位），同步读与地址/输出寄存按目标器件模板书写，并明确同拍读写同址策略；跨时钟域 FIFO 优先复用已验证 FIFO 模块或 `xpm_fifo_async`（原语及仿真桩分别隔离在 `rtl/arch/` 与 `verif/models/`）。[UG949 RAM 寄存器](https://docs.amd.com/r/2023.2-English/ug949-vivado-design-methodology/Checking-for-Reset-Signals-on-the-Address/Read-Data-Registers)
- SRL 原语没有同步/异步复位引脚，但工具可能在 SRL 外增加逻辑实现复位。不能声称有复位就必然完全退化为触发器；对实际映射、资源与时序的结论需独立证据。[UG949 移位链](https://docs.amd.com/r/en-US/ug949-vivado-design-methodology/Coding-Shift-Registers-and-Delay-Lines)

## CDC 与时钟

7 系列的 IDDR、ODDR、IDELAYE2、IDELAYCTRL、BUFG 和 IOBUF 按目标器件及 Vivado 版本查 UG953。确认专用 I/O 连接、参考时钟、复位与校准就绪约定，仿真使用版本匹配的原语库。[AMD UG953 7 系列库](https://docs.amd.com/r/en-US/ug953-vivado-7series-libraries/ODDR)

声明初值可由 Vivado 综合为寄存器 INIT。行为 RTL 初值、原语模型中的 INIT 参数、综合网表属性和硬件上电电平分别核对。[AMD UG901 初值](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Initial-Values)

先区分独立电平、事件、相关数据字、计数/指针和数据流，确认速率与允许的丢失/重复。选择符合契约的已验证结构或 XPM；不是加一个宏或 ASYNC_REG 就完成 CDC 证明。

XPM_CDC_ARRAY_SINGLE 的各位必须彼此独立；相关总线需要能保持一致性的握手、适用 Gray 方案或 FIFO，并核对它们各自的稳定时间、速率、复位和约束。同步级数根据可靠性与时序需求决定，不以固定两级或三级承诺 MTBF。[UG974 XPM_CDC_ARRAY_SINGLE](https://docs.amd.com/r/en-US/ug974-vivado-ultrascale-libraries/XPM_CDC_ARRAY_SINGLE)

需要分频、门控、切换或跨专用区域时，核对目标器件适用的时钟资源、负载和专用路由；不能用约束掩盖有毛刺的组合时钟。已有设计的时钟结构变更需要明确接口和验证影响。

## 属性与状态机

ASYNC_REG、RAM_STYLE、SHREG_EXTRACT、FSM_ENCODING、MARK_DEBUG、DONT_TOUCH 等属性按实际目标和工具版本使用；记录目的、附着对象及预期影响，不将白名单当成所有工程必须添加的属性。

普通 default、枚举或 fsm_encoding 只说明源码与编码意图。需要非法状态检测/恢复时，明确故障模型、恢复状态、输出安全性和实现证据，再核对 FSM_SAFE_STATE 等目标能力；不能仅凭 RTL 通过仿真声称物理容错通过。[UG901 FSM_SAFE_STATE](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/FSM_SAFE_STATE)

真正需要 lint、仿真、综合、CDC 或时序执行时，按[验证交接](verification-handoff.md)提供实际资料；本 skill 不自动进入那些流程。
