# 过程、状态机与连接

按任务或规则 ID 读取相关小节。所有强制要求继续生效；范围与已确认例外见[结果约定](../scope-and-results.md)。示例只解释当前规则，不豁免其他规定。


> **门禁分级索引**：
> - **`core`（不可豁免硬门禁）**：`R24`、`R34`、`R23`、`R25`、`R49`、`R52`、`R26`、`R27`、`R07`、`R60`
> - **`habits`（可 `// WAIVE` 豁免）**：`V9`、`V24`、`R15`、`R16`、`F1`、`F2`、`R18`、`V23`、`R17`、`V20a`、`V20b`、`V21`、`O01`、`O02`、`R09`、`V27`、`V28`、`V29a`、`V29b`、`V30a`、`V30b`、`V30c`、`V30d`、`V31`、`V32a`、`V32b`、`V33`、`V34`、`V35a`、`V35b`、`V35c`
> - **`full`（按需人工/深度复核）**：`K1`、`R31`

## V9 单一过程驱动目标

一个 always/always_ff/always_comb/always_latch 只写一个模块级基信号。位选、同一数组元素族合并为同一基信号，拼接左值按基符号拆分；局部临时值与循环索引不计。data/valid 同条件更新不能豁免。调用写作用或绑定不清记待确认；拆块保留时钟、复位、使能、顺序和调度。

## V24 复位分支独立

已确认的复位条件独立、优先于业务条件书写（禁止将业务使能 `if (en)` 排在独立复位 `else if (rst)` 之前，对应 AMD RST-2），业务清空另用嵌套/后继分支。不能把 `i_rst || flush` 当普通统一复位样式；已在块外合成且有约定的复位请求按真实用途处理。极性和时钟事件不凭名称猜测。

## R15 过程块关键字

SystemVerilog 用 always_comb、always_ff、always_latch 表达组合、边沿和有意锁存；Verilog-2001 用 assign、always @* 或明确事件的 always。不能为统一风格强加 SV 关键字，替换过程种类前核对敏感性、驱动与语言约束。

## R16 过程赋值写法

边沿过程更新模块级状态用 <=，组合计算用 =。合法局部临时值与已确认原语写法按语法处理；比较条件 a <= b 不是非阻塞赋值。更换运算符可能改变调度/顺序，不能机械替换。

## R24 边沿事件控制的写法

边沿事件写 @( posedge i_clk ) 或 @( posedge i_clk or negedge i_rst_n )：@ 紧邻 (，括号内两端一空格。保留时钟、事件沿与复位极性；组合 @*、多行事件和 SVA 事件按自身形式处理。

## F1 FSM 分支带块

已确认的 FSM case 每个分支都使用 begin/end，包括 default 和多标签项。普通数据选择器不凭变量名套 FSM 规则；补块须保持 else 绑定、声明作用域、宏边界与原标签。

## F2 FSM 转移写法

确认给当前/下一状态赋值时，用明确控制分支选择状态，不用状态值三目。普通数据、计数及编译期参数三目不适用；三目与 if 的 X/Z 行为可能不同，不能自动等价替换。

## R18 case 默认项

case/casez/casex 通常明确 default；已有完整性依据且项目允许无 default 的用法保留具体依据。unique/priority 及默认动作由真实语义决定，不能仅凭少了 default 就替工程作语义决定；添加 default 不等于综合网表具备非法状态自恢复。

新写精确译码优先普通 `case`。需要集合、范围或仅在标签侧使用通配且目标工具支持时，可用 SV `case (expr) inside`。范围写 `[a:b]`，标签分隔冒号按 R34；使用该语句仍须核对 X/Z 与重叠项的首个匹配行为。Vivado UG901 将集合匹配 `case` 列为不支持，用于其可综合代码时可用定宽标签或明确的条件范围。禁止机械替换既有 `casex`/`casez`，它们的 X/Z 通配语义可能是原设计契约。

`unique` 要证明各项互斥，并核对合法输入范围及默认分支；`priority` 要证明覆盖完整，重叠时验证分支优先次序。两者都应有覆盖相关合法和边界情形的仿真。`case` 的 `default` 仍按本条默认项要求处理，`if` 的 `else` 按实际默认行为书写。现有 `unique0` 按允许无匹配的互斥语义核对。修饰符与后随 `case`/`if` 间留一个空格。参见 [IEEE 1800-2023 §12](https://standards.ieee.org/ieee/1800/7743/)、[Vivado UG901 case 说明](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Case-Statement)和[构造支持表](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Constructs)。

## R34 case 项标签与分隔冒号

同一 `case`/`casex`/`casez` 块内遵循**四空格制表位页面网格对齐原则**：所有分支项（含多标签行尾 `,` 与 `:` 及 `default`）统一对齐到同一 4 空格制表位 `target_sep >= ((max_label // 4) + 1) * 4`；冒号后的同行语句或 `begin` 统一对齐到下一个 4 空格制表位 `((target_sep // 4) + 1) * 4`（而非固定 1 空格），如 `ST_IDLE :   begin`。若超长标签导致同行语句超出 128 列，改用 `begin ... end` 多行块或换行续写。不能将三目、范围或具名块的冒号套入。

## V23 if 分支带块

真实 if/else 分支使用 begin/end，即使只含一条语句。else if 链保持原绑定；声明、具名块、宏及不完整语法先核对作用域，不靠纯文本插入关键词。

## R17 生成块命名

生成块按实际语法命名，`R17` 负责核查显式/隐式 `if`/`else`/`for`/`case` 生成分支是否具名（`begin : <name>`），`g_` 前缀由 `R40c` 独立核查。过程内普通 `for`/`if`/`case` 不是生成块，更名不能破坏实例层次或约束路径。

新写 SV 和 Verilog-2001 生成区都使用顶格 `generate`/`endgenerate`，所属 `genvar` 声明紧接在生成区上方，声明头顶格。`if`/`else`、`for`、`case` 各生成分支都用 `begin : g_<功能名>`。嵌套生成项在同一个外部生成区内增加层级，避免嵌套书写 `generate`/`endgenerate`。移动已有 `genvar`、改用显式生成区或给已有分支命名前核对作用域、生成层次、约束和外部连接。参见 [IEEE 1364-2001](https://standards.ieee.org/ieee/1364/2052/)和 [Vivado UG901 生成语句](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Generate-Statements)。

## R23 控制关键字与条件括号

if、else if、case、casez、casex、for 等控制关键字与开括号之间一空格，如 if (req)。保留 unique/priority 的语法次序；调用名称与括号则按 R60 紧邻。

## R25 begin、end、else 和块标签位置

块边界写 end else begin、end else if (...) begin，具名块用 begin : label。按实际所属语法安排 begin/end 与标签，不能用同一行关键词数量猜层级，或移动跨宏/声明的边界。

## R49 独立语句逐行书写

独立语句逐条起行，不将多个普通语句挤在一行。for 头部和同一语法项内部的分号/列表不是独立语句；字符串、宏及属性不按文本分号拆分。

## R52 语法闭合关键字的列位与独立行

endmodule、endpackage、endfunction、endtask、endgenerate、endcase 等闭合关键字独立成行并与所属起始层级对齐，保留合法标签及必需尾随语法。不移动未知宏区或未配对结构。

## V20a 声明初始化需核对例外

普通声明与驱动分开，区分变量初值与 `wire` 声明驱动。已确认的非 `wire` 变量初值例外在对应声明/连续声明组正上方写 `// DECL_INIT_EXEMPT: 明确理由`，记为 `info`。若声明带独立属性，标记写在属性前；空行、标题、编译指令、其他代码或新注释终止覆盖。单独确认行为仿真初值、综合属性和硬件上电语义。CLI 使用 `--rule V20` 可同时展开 `V20a`/`V20b`。

## V20b 源码中禁止层次引用路径

可综合 RTL 源码中禁止跨实例或跨生成块层次引用路径（如 `u_sub.sig`、`g_lane.sig`），信号传递须通过显式模块端口；`pkg::name` 与结构体成员访问不是层次引用，发现疑似层次路径时记待核对并保留外部绑定。

## V21 端口连接表达式

普通端口优先裸标识符，允许显式空接与定宽字面量。固定宽度端口的复制常量必须先具名；只有绑定到已声明模块参数或其推导 localparam 的参数化端口才可保留复制。未知宽度、同名多定义、未定义符号不能当豁免。已确认的 genvar 位选和厂商模板例外记为 info。互斥条件中的命名连接按各分支分别核对。

SV 常量连接遵守 R30 的宽度边界；接口端口连接匹配该端口要求的接口类型与 modport，使用显式具名连接。确认接口定位与成员方向后再判断绑定。

## K1 可疑穿透 net

中间 net 是否可删必须结合真实读写、实例绑定、层次与外部约束判断。输出别名、必要类型/宽度转换或多用途网络不因只有一行 assign 就判穿透冗余；证据不足先待确认。

## O01 输入端口默认值审查

模块 input 默认值可能掩盖上层遗漏连接，需核对真实使用与工具支持。函数/任务形参默认值不按模块输入处理；不能为消除提示擅删默认值或补猜测常量。

## O02 例化输入端口遗漏与空接

按被例化模块真实输入声明核对遗漏和显式空接；方向/绑定/条件不明记待确认。已明确允许的厂商模板或可选输入按具体依据处理；本项不证明实际 net 有有效驱动。

## R09 命名例化连接

普通实例使用显式具名参数与端口，连接或空接都写清。禁止在自有 RTL 例化中使用 `.*` 隐式通配连接（`habits` 直接报严重告警）；位置式与 `.port` 隐式简写保留待核对。经确认的厂商原样模板只在原范围保留。

## R26 参数覆盖与端口连接分表

多个参数覆盖/端口连接采用分开的多行表。child # ( 开头，) u_child ( 承接端口表；每项与闭表比实例头深 4 空格。嵌套实例以所属层级为基准，不把参数覆盖当端口关联。

## R27 具名连接项的留白和逗号

具名连接写 .name ( expr ),：点号贴名称，非空表达式与括号两端留空白，逗号紧贴闭括号。在多行例化连接表内空接须补空格使闭括号与同表对齐（如 `.o_count (           )`），单行独立空接写 `.port ( )`；不能改变端名或表达式。

## R07 实例端口列

实例连接项点号相对实例头深一级，左括号以第 69 列为基准，同表右括号必须对齐到**最长实参后下一个 4 空格制表位（不低于 `((最长信号结束列 // 4) + 1) * 4`，即最长实参后留 1–4 空格）**；长字段顺延至可容纳的四空格列位。当实参表达式过长导致整行超过 128 列时，优先提取局部中间信号（同时满足 V21），避免打破连接表对齐。保留空接及宏/属性边界，不能为对齐更改实参。

## R31 多行函数和任务形参表

多行 ANSI function/task 形参逐个顶层项起行，方向/类型/位宽/名字使用同表相对列；保留合规短单行及传统 Verilog 体内形参。默认表达式内逗号不拆项，形参不套模块端口方向前缀和绝对列。

新写可综合 SV 函数显式使用 `function automatic`，使未另行限定的局部变量按调用分配。更改已有函数的生命周期前须确认没有跨调用状态、初始化或层次引用。SV 过程内的短作用域循环索引优先写 `for (int i = 0; ...)`；Verilog-2001 在相应具名过程块的声明区声明 `integer` 索引，循环初值另写在 `for` 头。两者均按综合要求约束迭代上限，索引留在最小可用作用域。参见 [IEEE 1800-2023 §12.7.1、§13](https://standards.ieee.org/ieee/1800/7743/)及 [Vivado UG901 函数](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Functions-Automatic-and-Static)。

## R60 普通调用名称与括号相邻

函数/任务/系统调用名紧邻开括号，如 lookup(addr)、$clog2(DEPTH)。if (valid) 与实例 .PORT ( net ) 分别按控制和连接规则处理；多行实参保留其列表与行宽边界。

## V27 跨时钟域同步寄存器标注 ASYNC_REG

命名以 `_meta`、`_sync`、`_meta_ff`、`_sync_ff`（及数字后缀如 `_sync2`）结尾的寄存器声明，应在同一行或紧邻上一行标注 `(* ASYNC_REG = "TRUE" *)`，确保综合与布局器将其紧邻放置且不被误优化为移位寄存器。若同名信号并非跨时钟域同步寄存器（如同步时钟域内的普通脉冲标志），可在正上方使用 `// WAIVE[V27]: <具体理由>` 显式豁免。

## V28 $clog2 参数零宽边界保护

对模块参数或常量调用 `$clog2(PARAM)`（且未紧接 `+ 1` 等正向偏移）时，若 `PARAM == 1` 将返回 `0` 并导致 `[ADDR_W-1:0]` 退化为 `[-1:0]` 非法位宽。同一声明或语句内应具备按真/假分支方向成立的整数区间保护（如 `(DEPTH <= 1) ? 1 : $clog2(DEPTH)`、`(DEPTH > 2) ? $clog2(DEPTH) : 1`、`(DEPTH >= 3) ? $clog2(DEPTH) : 1`）；若参数下界已由架构或断言明确保证 `>= 2`，可在正上方使用 `// WAIVE[V28]: <具体理由>` 显式豁免。

## V29a 可综合 RTL 禁止使用 casex

可综合 RTL 禁止使用 `casex`（仿真中会将未知态 X 当作通配符掩盖未初始化缺陷）；需要掩码译码请改用显式位切片、`if-else` 或带完备 `default` 的 `casez`。CLI 使用 `--rule V29` 可同时展开 `V29a`/`V29b`。

## V29b 禁止 full_case / parallel_case 综合指导注释

可综合 RTL 禁止书写 `// synopsys full_case`、`// synopsys parallel_case`、`// synthesis full_case` 等仅作用于综合、不影响仿真的指导注释，避免综合网表与前仿真严重分歧；请补齐完备 `default` 分支或改写为显式互斥条件（注：本条为 FSK 团队强制仿综一致政策，严于部分厂商综合指导模板如高云 SUG949 中对综合属性的介绍）。

## V30a 可综合 RTL 禁止仿真延时

除 `` `ifndef SYNTHESIS ``、`` `ifdef SIMULATION ``、`` `ifdef FORMAL ``、`` `ifdef SIM_* `` 及 `translate_off/on` 仿真保护区域外，可综合 RTL 禁止书写 `#delay` 延时语句或赋值延时（综合器会直接忽略，造成前后仿真时序分歧）。CLI 使用 `--rule V30` 可同时展开 `V30a`–`V30d`。

## V30b 可综合 RTL 禁止四态全等运算符

除仿真保护区域外，可综合 RTL 禁止使用四态全等运算符 `===`/`!==`（综合器会静默降级为 `==`/`!=`，引发仿真与硬件行为分歧）；请改用 `==`/`!=`，四态 X/Z 断言请放入 `` `ifndef SYNTHESIS `` 块。

## V30c 可综合 RTL 禁止 force 与 release

除仿真保护区域外，可综合 RTL 禁止使用仿真激励关键字 `force` 与 `release`；故障注入或强制驱动须移入测试平台或 `` `ifndef SYNTHESIS `` 块。

## V30d 可综合 RTL 禁止非豁免 initial 块

除仿真保护区域、RAM `$readmemh`/`$readmemb` 初始化以及正上方标注 `// DECL_INIT_EXEMPT:` 的例外外，可综合 RTL 禁止使用 `initial` 块（运行期热复位不会重新执行，请改用正式复位逻辑）。

## V31 可综合 SV 函数显式声明 automatic

SystemVerilog 文件中可综合 `function` 必须显式声明为 `function automatic`（默认 `static` 生命周期在多调用点并发求值时会共享局部变量引发串扰）。`import`/`export`/`extern` 原型及仿真保护区域不在此列。

## V32a 禁止手工组合逻辑门控或切换时钟

禁止在 `assign` 或组合过程（`always_comb`/`always @*`）中用组合逻辑（`&`/`|`/`^`/`?`/`~`/`!`）或条件分支（`if`/`case` 多分支赋时钟）直接门控、反相或切换时钟网络（会产生毛刺、时钟偏斜与 `TIMING-14` 保持违例），须改用触发器 CE 使能或例化 `BUFGCE`/`BUFGMUX` 原语；非时钟网络请调整命名或用 `// WAIVE[V32a]:` 说明。CLI 使用 `--rule V32` 可同时展开 `V32a`/`V32b`。

## V32b 同一模块禁止混用同一时钟正负沿

同一模块内不得对同一时钟同时使用 `posedge` 与 `negedge`（可用周期减半且对占空比敏感，Vivado `CLOCK-1`）；双沿 I/O 请隔离例化 `IDDR`/`ODDR`，确需半周期路径请评估后以 `// WAIVE[V32b]:` 豁免。

## V33 可综合数据通路禁非常量运行时除法与取模

可综合数据通路中禁止对运行期非常量信号除数（含 `$unsigned(sig)`、`$signed(sig)` 或位宽强转包裹的非常量除数）使用 `/` 或 `%` 运算符（单拍组合除法极易展开出数十级逻辑导致时序崩溃）；编译期 `parameter`/`localparam`、`generate` 条件头与常量除数（如 `/ 2`、`% 10`）自动放行（`generate` 块体内的运行期信号除法照常拦截），运行期除法应改用多拍流水除法器、牛顿迭代或常量定标乘移位。

## V34 位宽强转禁止裸十进制字面量

在 SystemVerilog 位宽强转中禁止书写 `CNT_W'(1)`、`IDX_W'(0)`、`8'(1)` 等裸十进制字面量（支持参数/标识符位宽与整数字面量位宽；按 IEEE 1800，裸十进制整数为 `bit signed`，强转后仍为有符号类型，与无符号 `logic` 运算会触发 `-Warith-op-mismatch` 与隐式符号混算）；无符号定宽常数须使用定基无符号字面量如 `CNT_W'(1'b1)`、`IDX_W'(1'b0)`、`8'('d5)`（支持显式 `fsk_wb.py tidy --rule V34 --apply` 安全自动改写未豁免位置）。若确需有符号常数请显式标注 `signed'(...)` 或用 `// WAIVE[V34]:` 说明。

## V35a 同模块禁止对同一复位信号混用同步与异步复位

同一模块内对同一复位信号必须统一采用同步复位或异步复位（对应 AMD RST-1），禁止在部分 `always_ff` 中挂入异步敏感表、又在另一些 `always_ff` 中仅作同步复位判断（会导致控制集分裂、复位释放时序错位与 RDC 风险）；标准的异步置位/同步释放复位同步桥或复位发射寄存器块自动放行。确需异构复位策略时请隔离时钟/复位域或加 `// WAIVE[V35a]:` 说明。CLI 使用 `--rule V35` 可同时展开 `V35a`/`V35b`/`V35c`。

## V35b 同一时序块禁止同时挂多个异步复位或置位事件

同一 `always_ff` / 边沿 `always` 敏感表中禁止挂接两个及以上异步控制事件（如 `@(posedge i_clk or negedge i_rst_n or posedge i_set)`，对应 AMD RST-4）。AMD FPGA 触发器不原生支持同 FF 独立异步置位与复位，易综合出锁存器或额外门控延迟；请改用单一异步复位配合同步置位/清零，确需保留请加 `// WAIVE[V35b]:` 说明。

## V35c 复位 _n 后缀与敏感沿及条件极性一致

低有效复位信号（`*_n`/`*_ni`/`*rstn`/`*resetn`/`*nrst`）在异步敏感表中必须配 `negedge`、在复位分支必须配负逻辑（`if (!rst_n)` 或 `if (rst_n == 1'b0)`）；高有效复位信号（不带低有效后缀）必须配 `posedge` 与正逻辑（`if (rst)` 或 `if (rst == 1'b1)`），拦截因命名与极性反写导致的致命复位失效或常驻复位。仅在识别为复位分支（`then`、`else` 常量复位分支、链式 `else if` 常量复位分支及纯常量复位分支内的 `&&`/`||` 复合复位条件）时核对有效极性，合法但复位位于 `else` 分支的同步复位写法（如 `if (i_rst_n) q <= d; else q <= 1'b0;`）不误报极性错误；同步复位中 `then`/`else` 两侧均为纯常量赋值时，若条件与后缀极性一致则直接放行，仅当极性相反且无法静态区分复位支时降级为 `review` 提示。特殊场景可用 `// WAIVE[V35c]:` 说明。

## SystemVerilog 接口与包导入

- 自有独立 `interface` 单元沿用 R21 的文件同名原则和 86 列八字段文件头，`Module Name` 填接口名。完整独立文件首尾指令沿用 V2/R04，指令或标签以 `endinterface` 为锚核对。接口使用六节 `Local Parameters → Types → Signals → Modports → Assertions → Other`，章框沿用 N6，空节 `// None.`。模块和包遵守 N1–N6 的固定十节。
- 多行 `modport` 声明头和闭合 `);` 放第 17 列，各项第 21 列，显式书写方向。模块 ANSI 端口表的 `if_name.modport` 类型和名称按 R06。按接口成员在该模块看到的方向验证生产者/消费者，并核对目标工具对接口语法、顶层展开和 modport 的支持。
- 模块参数或端口类型需要包符号时，将 `import pkg::symbol;` 单独放在 `module name` 下方从第 5 列起写，位于参数 `# (` 或端口 `(` 之前。每个导入独立起行，优先显式导入，确需整包时才用 `import pkg::*;`；以 `pkg::symbol` 限定引用也可。仅用于模块体时导入放在使用之前的最小有效作用域，并核对编译顺序、遮蔽和重名。包内按内容使用 Local Parameters、Types、Functions Module、Task Module 等既有章节。

静态检查覆盖可识别的简单 `modport` 排版与 ANSI 接口端口列位。复杂列表、成员方向和实际类型绑定需要人工复核。参见[方言片段](../../assets/snippets/dialect-examples.md)、[IEEE 1800-2023 §25–26](https://standards.ieee.org/ieee/1800/7743/)、[Vivado UG901 Modports](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Modports)及 [Packages](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Packages)。

## 过程与连接示例

```systemverilog
// DATA: 数据采样
// 在使能有效时保存输入数据，其他周期保持。
always_ff @( posedge i_clk ) begin
    if (i_en) begin
        data_d <= i_data;
    end
end
```

在该过程内另加 `valid_r <= i_valid;` 会违反 V9，即使两者使能相同。固定 8 位端口连接 `{8{1'b0}}` 违反 V21；先定义 8 位具名常量再连接。参数化端口的复制例外必须有真实绑定证据。

下面的实例覆盖一个参数，连接时钟，并显式空接可舍弃的输出。三个连接项的左括号均在第 69 列，右括号均在第 81 列。

```systemverilog
clock_monitor # (
    .COUNT_W                                                        ( COUNT_W   )
    ) u_clock_monitor (
    .i_clk                                                          ( i_clk     ),
    .o_count                                                        (           )
    );
```
