# SystemVerilog / Verilog-2001 方言片段

按构造查阅对应片段。代码放入现有文件适用章节，完整文件的元数据、章框和功能说明按[编写规范](../../references/authoring.md)补齐。

## 接口与 modport

独立接口使用 86 列文件头，`Module Name` 填接口名。下面从接口声明开始展示六节及端口视角。

```systemverilog
interface sample_if;

//==================================================================================//
//    Local Parameters                                                              //
//==================================================================================//
// None.

//==================================================================================//
//    Types                                                                         //
//==================================================================================//
// None.

//==================================================================================//
//    Signals                                                                       //
//==================================================================================//
//---- 采样握手 ----
// 消费端可接收时应答供给端的有效请求。
                logic                                               valid;
                logic                                               ready;

//==================================================================================//
//    Modports                                                                      //
//==================================================================================//
//---- 端点角色 ----
// 供给端驱动有效，消费端驱动就绪。
                modport source (
                    output valid,
                    input  ready
                );

                modport sink (
                    input  valid,
                    output ready
                );

//==================================================================================//
//    Assertions                                                                    //
//==================================================================================//
// None.

//==================================================================================//
//    Other                                                                         //
//==================================================================================//
// None.

endinterface : sample_if
```

模块声明与父模块连接分别参考如下。`i_enable` 控制消费端就绪，父模块实例化接口并将它连接到消费端。

```systemverilog
module sample_rx (
// IO: 采样接口
// 消费端可读有效成员，并按本地使能回送就绪。
    sample_if.sink                                                  link,
    input       wire                                                i_enable
    );

// IO: 就绪响应
// 消费端使能时允许接收。
assign link.ready   =   i_enable;
endmodule
```

```systemverilog
// INST: 采样连接
// 把消费端接入采样握手接口。
sample_if u_sample_if ( );
sample_rx u_sample_rx (
    .link                                                           ( u_sample_if ),
    .i_enable                                                       ( i_enable    )
    );
```

## 包导入与类型参数

先编译声明了 `sample_t` 的 `sample_pkg`，再使用模块头导入。此处用 `var T` 显式声明变量端口，使端口种类独立于默认 net 类型。默认类型可按模块契约覆盖，例如使用二态的 `bit` 或四态的 `int`。

```systemverilog
module sample_pipe
    import sample_pkg::sample_t;
    # (
// CFG: 采样类型
// 输入输出使用同一数据类型，默认采用包内采样类型。
                parameter   type                                    T   =   sample_t
    ) (
// IO: 采样数据
// 本例将输入采样直接传递到输出。
    input       var T                                               i_sample,
    output      var T                                               o_sample
    );

// DATA: 采样直通
// 数据类型由参数绑定。
assign o_sample     =   i_sample;
endmodule
```

## 枚举、压缩结构与赋值模式

类型放 Types，变量放 Registers。单行模式可写 `'{addr: i_addr, len: i_len}`。多行模式的字段名后至少留一个空格，同层冒号对齐。

```systemverilog
// FSM: 显式状态编码
// 两位编码保留一个未使用值。
                typedef enum    logic   [1:0]   {
                    ST_IDLE =   2'd0,
                    ST_RUN  =   2'd1,
                    ST_DONE =   2'd2
                }   state_t;

//---- 帧头布局 ----
// 共 24 位，从 MSB 到 LSB 依次为地址 16 位和长度 8 位。
                typedef struct  packed  {
                    logic   [15:0]                                  addr;
                    logic   [7:0]                                   len;
                }   header_t;
```

```systemverilog
//---- 帧头打包 ----
// 复位值按各字段的位宽填零；业务值按字段名组装。
always_ff @( posedge i_clk ) begin
    if (!i_rst_n) begin
        header_d <= '{default: '0};
    end else begin
        header_d <= '{
            addr : i_addr,
            len  : i_len
        };
    end
end
```

## 流式拼接与范围匹配

下面演示 SV 语法。流式拼接将 `32'h11223344` 变成 `32'h44332211`；可移植综合使用等价的 `{i_word[7:0], i_word[15:8], i_word[23:16], i_word[31:24]}`。范围匹配处改用显式比较时也要核对未知值的行为。[Vivado UG901 构造支持表](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Constructs)。

```systemverilog
//---- 字节反序 ----
// 将四个字节按相反次序拼接，每字节内的位序不变。
assign o_word = {<<8{i_word}};

//---- 值区间匹配 ----
// 仅接受低半字节中从 2 到 7 的编码。
always_comb begin
    case (i_code) inside
        [4'd2:4'd7] : o_in_range = 1'b1;
        default     : o_in_range = 1'b0;
    endcase
end
```

在互斥的定宽编码表中使用 `unique case` 时，按具体契约验证列出的编码、未使用编码和默认路径。若端口接常量，用定宽实参，例如 4 位输入写 `.i_code ( 4'b0000 )`。

```systemverilog
//---- 模式译码 ----
// 只允许两个已定义模式，其余编码禁用。
always_comb begin
    unique case (i_mode)
        2'd1, 2'd2 : o_enable = 1'b1;
        default    : o_enable = 1'b0;
    endcase
end
```

## 函数、循环索引与生成区

```systemverilog
//---- 字节奇偶校验 ----
// 对输入的八位数据计算异或归约。
function automatic logic byte_parity(input logic [7:0] data);
                logic                                               parity;

    parity = 1'b0;
    for (int i = 0; i < 8; i = i + 1) begin
        parity = parity ^ data[i];
    end
    return parity;
endfunction
```

Verilog-2001 的过程索引在具名块内声明，赋初值留在 `for` 头。

```verilog
//---- 字节奇偶校验 ----
// 组合计算输入八位数据的异或归约。
always @* begin : calc_parity
    integer i;
    reg parity;

    parity = 1'b0;
    for (i = 0; i < 8; i = i + 1) begin
        parity = parity ^ i_data[i];
    end
    o_parity = parity;
end
```

下列模块体片段适用于 SV 与 Verilog-2001。通道索引用于生成展开，`LANES` 是正整数参数。

```verilog
//---- 通道反相 ----
// 每个生成通道只驱动对应的输出位。
genvar i;
generate
    for (i = 0; i < LANES; i = i + 1) begin : g_lane
        //---- 单通道连接 ----
        // 反相之后连接同一通道的输出位。
        assign o_lane[i] = ~i_lane[i];
    end
endgenerate
```

## 头文件守卫和带参宏

此片段放入 `sample_math.vh`；作为 `.svh` 使用时，宏守卫改用 `_SVH` 后缀。续行反斜杠对齐到同一物理列。

```verilog
`ifndef SAMPLE_MATH_VH
`define SAMPLE_MATH_VH

//---- 饱和上限 ----
// 对无副作用且类型兼容的表达式取较小值。
`define SAMPLE_LIMIT(value, limit)    \
    (((value) > (limit))              \
        ? (limit) : (value))

`endif
```

## Verilog-2001 声明与带属性存储阵列

`wire`/`reg` 的类型列优先保留，`localparam` 的位宽根据关键字长度顺延到第 29 列。以下分别展示 ANSI 端口表、Local Parameters 和 Registers 的片段。存储数组需要匹配目标器件的推断模板；`ram_style` 从第 17 列独立成行并紧邻存储声明。

```verilog
//---- 数据端口 ----
// 输入与输出分别提供八位数据。
    input       wire    [7:0]                                       i_data,
    output      reg     [7:0]                                       o_data
```

```verilog
//---- 空闲数据 ----
// 空闲输出字节为零。
                localparam  [7:0]                                   IDLE_DATA = 8'h00;
```

```verilog
//---- 存储阵列 ----
// 每个地址存放一字，地址从零到深度减一。
                (* ram_style = "block" *)
                reg     [DATA_W-1:0]                                mem [0:DEPTH-1];
```
