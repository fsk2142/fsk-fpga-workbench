# 通用模块编写与模板

本包的完整模板是独立编写的示例，不依赖任何外部工程。新建模块或需要骨架时读取相应模板。

## 选择当前任务的一个模板

- SystemVerilog：[rtl_register_template.sv](../assets/templates/rtl_register_template.sv)。
- Verilog-2001：[rtl_register_template.v](../assets/templates/rtl_register_template.v)。

- AXIS 弹性流水：[rtl_axis_datapath_template.sv](../assets/templates/rtl_axis_datapath_template.sv)。
- FSM 控制：[rtl_fsm_template.sv](../assets/templates/rtl_fsm_template.sv)。

后两份模板先读[接口与行为契约](template-contracts.md)对应小节，不套用未要求的协议或复位方式。

只需查询特定语法时，按需读 [SystemVerilog / Verilog-2001 方言片段](../assets/snippets/dialect-examples.md)对应小节。

前两份寄存器模板展示同一简单功能：正沿时钟、同步低有效复位、使能控制的数据寄存器。复位时清零；使能时采样；否则保持。它没有 ready/valid 反压协议。这些是示例的明确契约，不能当成所有模块的默认复位或接口。

复制后按任务修改文件名、模块名、参数及接口。模板版权和许可字段明确未指定，使用时必须依据项目事实填写；不能据示例声称某种许可证。时间和版本也随实际记录维护。

## 新模块的最小约定

先确认语言、源清单与包含关系，再确定输入输出、位宽/符号、参数合法域、时钟复位、吞吐延迟和异常行为。保持已有对外契约，不强制改工程目录。

| 内容 | 必须采用的写法 |
| --- | --- |
| 文件头尾 | 八字段，86 列框；完整文件首 `resetall`、`timescale 1ns/1ps`、`default_nettype none`，末尾恢复指令 |
| 章节骨架 | 模块必须包含 `Interface`（位于 `` `default_nettype none `` 空一行后、`module` 声明正上方）及体内十节：Local Parameters、Types、Registers、Combinational Logic、Sequential Logic、Functions Module、Task Module、Module Instantiation、Assertions、Other；包保留该十节；顺序固定，空节 `// None.` |
| 声明 | 方向第 5 列、类型第 17 列、前置位宽第 25 列、名称第 69 列；字段过长按四空格列位顺延 |
| 正文 | 简体中文说明真实功能，统一使用 `// TAG: 中文说明` 块级注释（已废止 `//---- 功能名称 ----` 副标题）；不写占位逻辑或虚设断言 |
| 逻辑 | 模块直属逻辑顶格，块体每层 4 空格；同事务同复位策略寄存器可共享 `always_ff`，严禁混写有复位控制与无复位数据；时序非阻塞、组合阻塞 |
| 例化 | 命名参数与端口连接；固定宽度端口的复制常量先具名；方向、展开宽度与符号核对后再连接 |
| 文件卫生 | UTF-8 无 BOM、LF、无 Tab/行尾空白，128 显示列 |

这些摘要不代替特殊边界。添加实例、状态机、断言、CDC、函数、属性或复杂续行时，在[主题导航](topics.md)读取对应细则；不一次加载所有主题。

模板中的空章节在填入真实对象后删除 `// None.`。若具体设计无需时钟或复位，按规格移除对应端口和过程；若需要有效标志或握手，按事务语义书写并严格隔离有复位控制寄存器与无复位数据载荷。

写入新建或修改的 RTL 文件后，已有 Python 3 时默认运行[只读卫生检查器](mechanical-checks.md)。卫生检查覆盖五条规则（`R01`/`R02`/`R61`/`V16a`/`V16b`），结构、语义和固定列位按对应细则核对。缺少 Python 时记录“未运行”。
