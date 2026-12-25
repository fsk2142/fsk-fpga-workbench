# 新增模板的接口与行为契约

只阅读已选模板的对应小节。它们是通用教学起点，不实例化 AMD 原语，也不替当前工程决定复位、延迟或错误处置。复制时修改真实元数据，保留全部强制风格。

## AXIS 单级弹性流水

[模板](../assets/templates/rtl_axis_datapath_template.sv)的 DATA_W 是正整数位宽；该 profile 只有 TDATA、TLAST、TVALID、TREADY，没有 TKEEP、TUSER 或跨时钟能力。

- 单时钟正沿、同步低有效复位。每次复位有效的采样沿清空 valid，丢弃尚未输出的事务；输入 ready 在复位期间为低。
- 事务只在复位释放且 valid/ready 同时为高的采样沿被接受。空到有数据需要一次寄存采样，无输入到输出的组合数据旁路。
- 输出停顿时 valid、data、last 保持。允许同拍输出旧事务并装入新事务，持续双方就绪时每拍一笔；ready 有组合反向路径，不承诺切断 ready 时序。
- 载荷与 last 不复位，只在输入握手时更新。输出 valid 为低时不得观察其值。它不是 reset-less 控制器；valid 仍须按契约复位。
- valid/last 等带复位控制寄存器与 data 等无复位载荷寄存器按 `V9` 隔离复位策略分块更新；扩展 sideband 时保持同一接受条件与对应关系。

验证边界：停顿/恢复、连续流、气泡、同时收发、复位期间输入、占用中复位、末拍保持、排空及最小参数宽度。它不是异步 FIFO、packet FIFO 或支持丢包恢复的完整协议处理器。

## FSM 控制器

[模板](../assets/templates/rtl_fsm_template.sv)采用两位显式枚举与分开的下一状态、当前状态过程。输出由当前状态连续译码。

- 正沿、同步低有效复位，复位优先回 ST_IDLE。
- IDLE 采样 start 后进入 RUN；RUN 采样 complete 后进入 DONE。其他状态的输入不改变当前流程。
- busy 只在 RUN 为高；done 只在 DONE 为高，保持一周期。DONE 下一拍回 IDLE，该拍忽略 start；调用方需在后续空闲采样沿重新提供启动。
- 未使用的已知编码在 RTL 中经 default 转回 IDLE，该编码的 busy/done 均为低。含 X/Z 的状态、综合重编码后的电路、故障检测覆盖与物理安全恢复没有由此保证。
- 未强制 fsm_encoding、unique case 或厂商安全属性。需要硬件故障恢复时，依据故障模型与目标工具单独设计并验证。

验证边界：正常启动完成、忙时额外请求、DONE 周期输入、复位中断及 RTL 未使用编码。改变无气泡、完成保持或启动握手语义需要修改契约和测试。
