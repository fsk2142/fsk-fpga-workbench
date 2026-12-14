# 文件头、编译单元与十节

按任务或规则 ID 读取相关小节。所有强制要求继续生效；范围与已确认例外见[结果约定](../scope-and-results.md)。示例只解释当前规则，不豁免其他规定。


> **门禁分级索引**：
> - **`core`（不可豁免硬门禁）**：`V1`、`V2`、`R03`、`R04`、`R51`、`V3`、`R53`、`N1`、`N2`、`N3`、`N4`、`N5`、`N6`、`R22`
> - **`habits`（可 `// WAIVE` 豁免）**：无
> - **`full`（按需人工/深度复核）**：`R11`、`R21`、`V4`

## V1 文件头

顶部八字段按 File Name、Module Name、Created Date、Updated Date、Version、Author、Copyright、Open Source 排列，各出现一次。框宽 86 列，边线为 // 加 82 个等号再加 //；版权/许可续行保留，模块功能说明放框后。作者可可靠识别时，其他头部缺陷仍要报告。

## R11 文件头内容

文件名和主模块/包字段与真实文件、声明一致；日期、版本、版权、许可依项目事实。复制模板后同步元数据，不猜字段值，不为修头部更改实际 HDL 名称或接口。

## V2 文件首指令

完整模块/包文件在首个声明前依次使用 `resetall、`timescale 1ns/1ps、`default_nettype none。检查有效指令而非注释/字符串中的字样；头文件继承明确的包含上下文，宏可见性未知时待确认。

## R03 文件首间隔

中文模块功能说明紧接八字段文件头的末框线。说明最后一行紧接一条单独的 86 列结束线（//、82 个等号、//），下一行直接写 `resetall`。无模块说明时，八字段文件头末框线下一行直接写 `resetall`。最后一条文件首指令（`` `default_nettype none ``）之后留一空行：模块紧接 86 列 `Interface` 段框并紧贴 `module` 声明（段框与 `module` 之间不留空行）；包或独立接口直接进入编译单元。多行和宏物理续行按各自边界处理。

## R04 文件尾指令

最后一个 endmodule、endpackage 或 endinterface 后留一空行，再相邻写 `resetall 和 `default_nettype wire。多编译单元以末单元为锚。缺失、冲突或条件作用区不明时先确认，保留编译可见性。

## R51 条件编译指令独立成行并对齐

条件编译指令独立成行，成对标记采用同一列和对应层级。按真实嵌套与 else 分支配对，保留宏续行；不能因前面出现过守卫便认为后续代码受保护。

## V3 声明骨架

新模块采用 ANSI 声明：有参数用 module name # (，参数尾 ) (，端口尾 );；无参数用 module name (。包用 package/endpackage；无端口与传统 Verilog 按实际语言处理。形式调整不得改变参数/端口名、次序、类型和默认值。

## R21 主单元命名

主 module/package 名与文件基本名一致，常规模块每文件一个。明确允许的辅助单元及 interface 按实际类型确认；改名可能影响源清单、实例、约束和外部绑定，不能静默完成。

## R53 多行模块声明表逐项起行

已采用多行的模块参数/端口表，每个顶层声明项单独起行。保留共享类型、默认表达式、属性和副标题；表达式内部的逗号不是新的声明项。

## V4 段框骨架

每个编译单元按 N1–N6 独立核对段框。缺节、错名、顺序、重复、占位和框宽分别定位，合并同一对象的修改。

## N1 必需段齐全

模块必须包含位于 `module` 声明正上方的 `Interface` 段框以及体内的十个必需章节，固定顺序为 `Interface → Local Parameters → Types → Registers → Combinational Logic → Sequential Logic → Functions Module → Task Module → Module Instantiation → Assertions → Other`。包保留体内十个必需章节（不写 `Interface`）。独立 SystemVerilog interface 依次写 Local Parameters、Types、Signals、Modports、Assertions、Other 六节，文件头 Module Name 字段填写接口名。头文件片段按内容组织，缺节与已有代码相邻时先确认归属。

## N2 合法段名

三行结构框使用所在编译单元规定的章节名称。模块和包另允许可选的 Debug core。按框线和标题行识别章节。

## N3 段序

每个独立编译单元按 N1 的顺序重新计序。模块中的 `Interface` 必须位于 `` `default_nettype none `` 空一行后、`module` 声明正上方（不留空行）；可选 `Debug core` 位于 `Other` 之后。移动有代码的章节前检查依赖。

## N4 段重复

同一编译单元、同一作用域的同名章节只出现一次；生成/条件分支内的局部章节独立计数，不同作用域的同名标题不能合并。两个模块各自的 Registers 不构成重复。标题间有代码或条件分支时不能直接删除或合并。

## N5 空段占位

真正空节只保留一行 // None.；有 RTL 或有效模块级附注的节不保留占位。Other 可承载有事实内容的附注。不能增加空过程、占位寄存器或虚设断言凑结构。

## N6 段框形态

三行章节框均为 86 列。边线是 //、82 个等号、//；标题行是 //、4 个空格、标准段名、补齐空格、闭合 //。只整理已识别的同一框，不将文件头或注释图误作章节。

## R22 框后间隔

章节框末线后紧接有效正文、说明或 // None.，不插空行；同级组间空行由 R33 管。宏或条件边界未确认时不机械删除行。

## 结构示例

章节顺序：`Interface`（仅模块必选，置于 `` `default_nettype none `` 空一行后、`module` 正上方）→ `Local Parameters → Types → Registers → Combinational Logic → Sequential Logic → Functions Module → Task Module → Module Instantiation → Assertions → Other`。

正确：真实空节用 `// None.`，框后不插空行；错误：删掉空节、用空 always 凑齐、把 Other 当可选。完整框线与八字段示范见[独立模块模板](../../assets/templates/rtl_register_template.sv)。
