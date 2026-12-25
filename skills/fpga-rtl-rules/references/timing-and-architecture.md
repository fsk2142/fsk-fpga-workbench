# FPGA 时序驱动微架构与 OOC 左移设计指导

在编写核心数据通路、高频控制逻辑、跨时钟域或存储密集型 RTL 之前阅读本指导。目标是把“单拍堆叠数十级组合逻辑、BRAM/URAM/DSP 静默退化、反压死锁”等问题拦截在写第一行代码之前与模块级 OOC 综合阶段，而不是拖到板级布局布线后反复返工。

## 1. 频率与逻辑级数预算（以实测标定为准）

结合 AMD 官方 UG949（UltraFast Design Methodology）与 UG1292（v1.0, 2025-11，UltraFast 时序收敛快捷参考指南），逻辑级数治理遵循“路径特征优先、实测反标定”原则：

1. **7 系列高扇出历史参考点（UG949 v2019.2 Table 1，仅作 7 系列启发基线）**：1–125 MHz（Fanout > 5000）同步路径 `< 13` 级；125–250 MHz（Fanout > 200）`< 6` 级；`> 250 MHz` 需深度流水与精细寄存器复制。UltraScale+/Versal 不套用该 7 系列旧表，直接以 `report_design_analysis` 路径延迟占比与实测松弛为准。
2. **逻辑 vs 布线延迟主因判别（UG949 / UG1292 2025）**：
   - **7 系列**：Cell 延迟 `> 25%` 重点砍组合逻辑级数；Net 延迟 `> 75%` 重点排查高扇出与拥塞。
   - **UltraScale / UltraScale+ / Versal**：Cell 延迟 `> 50%` 重点砍组合逻辑级数；Net 延迟 `> 50%` 重点排查高扇出、控制集与拥塞。
3. **OOC 综合态与最终 P&R 口径分离**：
   - OOC 综合阶段的线延迟仅为估算，进入顶层布局布线后往往恶化 **15%–25%**；不可只看“综合 WNS 勉强为正”就放行。
   - 团队编码前经验预算（**非 AMD 官方硬限**）：例如 UltraScale+ `-2` 在 `200 MHz` 下单拍建议控在 `≤ 8–10` 级、超 `12` 级即需预警重构；7 系列 `-2` 在 `125 MHz` 下建议 `≤ 8–10` 级、`200 MHz` 下 `≤ 5–6` 级，**并以本机 Vivado OOC `timing_summary.rpt` + `rda_logic_levels.json` 实测数据反标定为准**。

## 2. 六大“逻辑级数爆炸”反模式与零延迟重构范式

以软件串行思维编写 RTL 时最容易写出深组合链，编码前须主动规避：

| 反模式（导致 15–50 级逻辑） | 硬件展开机理 | 推荐正向微架构范式 |
| --- | --- | --- |
| **`always_comb` 内跨迭代依赖 `for` 循环**（如串行找最大/空槽/CRC） | 综合器展开为 `O(N)` 级串行比较与 MUX 链 | 改为 `log2(N)` 平衡二叉归约树；超过单拍预算时按树层拆拍 |
| **运行期非常量 `/` 与 `%`**（`V33` 静态拦截） | 单拍组合除法展开数十级逻辑与巨量 LUT | 改用多拍流水除法器、牛顿迭代倒数，或常量定标乘法+移位 |
| **深层 `if-else if` / 嵌套三目优先级树** | 综合为线性优先级编码器，延迟随分支数线性增长 | 互斥条件改并行 `case`；多路优先级改平衡树；4 个以上宽操作数连加显式括号平衡 `(a + b) + (c + d)` |
| **跨模块组合直通与长 `ready` 反压链** | 子模块组合出口与顶层胶合逻辑串联叠加；多级 `s_ready = !vld \|\| m_ready` 构成最差路径 | 高频数据通路输出默认寄存；级联 3 级以上或高频反压入口插入全打拍 Skid Buffer；同步读 BRAM 反压地址按 `idx + advance` 更新防错拍 |
| **BRAM / URAM / DSP 硬核流水寄存器漏开或被阻断** | 读数据多扇出/加复位阻断 `DOA_REG` 吸收；DSP 缺 `AREG/MREG/PREG` 或误加异步复位迫使退化外部 FF | BRAM/URAM 首级读出单扇出进无复位输出寄存器；DSP48 采用 3 级无异步复位流水（`AREG/BREG -> MREG -> PREG`） |
| **控制集膨胀与单网高扇出广播** | 纯数据打拍流水各加不同复位/使能，导致 Unique Control Sets 超标；单 FSM 状态位驱动数百 LUT | 仅复位控制与有效位，纯数据流水不复位（由 `valid` 门控防脏数据外泄）；关键高扇出在 RTL 按子域复制寄存器（严禁复制带 `ASYNC_REG` 的同步寄存器） |

## 3. 编码前微架构分解、带宽/缓存预算与跨代选型

### 3.1 编码前五步微架构分解流程

在编写第一行 `rtl/*.sv` 之前，架构与规格阶段（规划侧）须依次完成以下五步，并把结果固化为可机检或可评审的规格契约（第 4 节《编码前微架构设计卡》）：

1. **吞吐率与总线位宽定标**：由外部物理峰值带宽与目标主时钟计算每拍最小有效位宽（按 8/16/32/64/128/256 bit 或像素并行度对齐，保留协议开销与有效率余量），同步锁定启动间隔（流式数据面默认 `II = 1`，控制面按需多拍）与协议端序口径。
2. **时钟域与复位域拓扑切分**：列出全部主时钟、衍生同步时钟与异步时钟边界；把跨时钟域信号收敛到最小窄接口（单比特脉冲、格雷码异步 FIFO 或 4 相配置握手），同步定义各域运行期软复位方式与复位域交叉（RDC）隔离门控点。
3. **流控属性与反压解耦规划**：区分不可反压实时源（如相机前端或以太网 PHY 接收口，入口必配弹性 FIFO 并在满溢时按帧丢弃计数）与可反压 AXI-Stream/AXI4 通道（高频 `>= 150 MHz` 或跨 3 级以上级联反压链插入 P02 全打拍 Skid Buffer）。
4. **单拍组合深度预算与硬核吸收规划**：对照器件族×频率绿线逻辑级数（由本机 OOC 门禁实测标定，如 UltraScale+ `-2` 在 `200 MHz` 下约 11 级、7-Series `-2` 在 `125 MHz` 下约 12 级），预先切分流水级，杜绝 `always_comb` 跨迭代 `for` 链（P01）、运行期除法（P05）与漏开输出寄存器的 BRAM/URAM/DSP 路径（P03/P04）。
5. **异常退出与可观测面前置定义**：在设计业务 FSM 之前即锁定超时看门狗阈值、短头/超长/Early-SOF 强制恢复路径、CSR 粘滞故障位与水位峰值寄存器，并直接映射为验证阶段的边界验收矩阵。

### 3.2 带宽与缓存容量量化预算公式

片上 FIFO 与帧缓存深度必须依据速率失配、阻塞停顿时间与上游停距定量推导，再向上取整至 2 的幂次（格雷码异步 FIFO 指针硬要求 2 的幂深度，同步 FIFO 亦能消除非 2 次幂回绕比较开销）。工程中按三类典型场景分别定标：

- **突发与停顿吸收型 FIFO（实时流写入 DDR4/DMA 通道）**：设写端峰值拍速率为 `R_wr`（beats/s），突发长度为 `B` 拍，读端持续排空速率为 `R_rd`，下游最差阻塞停顿时间为 `T_pause`，跨域同步与流水余量为 `L_margin`（同步 FIFO 取 4–8 拍，异步 FIFO 取 12–16 拍），则保证零溢出的最小深度为：
  `DEPTH_min >= ceil((R_wr - R_rd) * T_pause) + B + L_margin`（下游完全停读时取 `R_rd = 0`，退回保守式 `ceil(R_wr * T_pause) + L_margin`）。
  **16 Gb DDR4 算例**：8-ppc 12-bit 相机数据流（每拍 96 bit 打包至 128 bit）以 200 MHz（200 拍/µs）写入 16 Gb DDR4。按 JEDEC JESD79-4，16 Gb DDR4 在 1× 刷新模式下的刷新周期 `tRFC = 550 ns`（4 Gb 为 260 ns、8 Gb 为 350 ns，选型须按器件规格书核对）；若工程预算额外计入 450 ns 的示例 AXI 仲裁与换页开销，则总阻塞窗口约 1.0 µs，期间涌入 200 拍，加上 16 拍异步同步与流水余量得最小深度 216 拍，向上取 2 的幂次需选 **256 深度**。若需兼顾单行 2560 像素即 320 拍完整缓冲，则定标为 **512×128b**，可精准落入 2 颗 RAMB36E2 SDP `512×72b`。
- **整帧存储转发（Store-and-Forward）包缓存**：需在帧尾 CRC 或校验和确认无误后才提交给下游，同时维持收发并发零气泡，最小深度须至少容纳 2 个最大长度帧：
  `DEPTH_min >= 2 * ceil(F_max_bytes / bytes_per_beat)`。
  **64-bit 以太网算例**：标准最大帧 1518 字节按 8 字节/拍占 190 拍，双帧并发需 380 拍，向上取 2 的幂次为 **512×64b**；附带 8 bit `tkeep`/侧带合计 72 bit，恰好装入单颗 RAMB36E2 SDP（`512×72b`）。
- **上游反压停距与 `PROG_FULL_TH` 阈值公式**：凡利用 `almost_full` / `prog_full` 通知上游暂停发送的通道，阈值必须同时扣除上游在途流水拍数、反压打拍数、异步读指针跨时钟域同步延迟（通常 2–3 拍）、FIFO 输出寄存拍数与安全裕量 1 拍：
  `PROG_FULL_TH <= DEPTH - L_up - L_rdy - L_cdc - L_out - 1`。
  任何一项漏扣都会在 `prog_full` 拉高后仍有在途拍写入，造成静默覆盖或溢出丢数。

### 3.3 片上存储 / 硬核 / IP 三层跨代选型决策表

编码前须同步敲定片上存储介质、算术/延迟硬核以及实现载体（纯 SV RTL vs AMD XPM vs Vivado IP），防止综合后发生静默映射退化：

| 层级 | 资源 / 载体类型 | 原生物理结构与容量粒度 | 适用阈值与典型业务 | 跨代关键差异（7S / US+ / Versal） | 选型硬约束与红线 |
| --- | --- | --- | --- | --- | --- |
| **第一层：片上存储** | **CLB Flip-Flop（FF）** | 单比特离散触发器；支持单拍全并行读与热复位清零 | 总量 `<= 256 bit` 的小表、CSR、Valid 位图、Skid Buffer | 7S: 8 FF/Slice；US+: 16 FF/CLB；Versal: 64 FF/CLB | 大于 512 bit 且无全并行读需求严禁用 FF 阵列，防控制集与布线爆炸 |
| **第一层：片上存储** | **分布式 LUTRAM（SLICEM）** | 同步写、原生异步读（可接同 Slice FF 变同步读）；7S 单 SLICEM 最大 256b，US+ 最大 512b | 深度 16–64 且总量 `< 4 Kb` 的浅 FIFO、小查表、多读口小缓冲 | Versal 半数 CLB LUT 支持 LUTRAM/SRL，原生硬件优化 32/64 深度 | 严禁对数组加清零复位（M07）；`>= 4 Kb` 或深度 `>= 64` 且无 `ram_style="distributed"` 禁异步读（M26） |
| **第一层：片上存储** | **Block RAM（RAMB18/RAMB36）** | 18 Kb / 36 Kb；SDP 单颗最宽 512×72（RAMB36）或 512×36（RAMB18）；支持真双口独立时钟与字节写使能 | 4 Kb–2 Mb 中大容量 FIFO、2D 行缓存、双时钟桥、需配置初值 ROM/LUT | 7-Series SDP（`RAM_MODE="SDP"`）不支持 `NO_CHANGE`（同钟建议 `READ_FIRST`、异钟建议 `WRITE_FIRST`）；UltraScale+ SDP 建议 `NO_CHANGE` 省约 15% 功耗；Versal 默认 `NO_CHANGE`（以器件手册与本机实测为准） | 高频（`>= 150 MHz`）必开 `DOA_REG/DOB_REG`（首级单扇出、无复位，防 `[Synth 8-7052]`）；严禁异步复位驱动 EN/WE/ADDR（REQP-1839/1840） |
| **第一层：片上存储** | **UltraRAM（URAM288）** | 单颗 288 Kb（4K×72，8× BRAM）；同列自下而上零布线级联；双口内置 64-bit SECDED ECC | 仅 US+ / Versal；深度 `>= 4K`、宽位宽（`>= 36–72b`）、大帧/大表缓存 | **单时钟共享**（单周期内 Port A 先于 Port B 顺序执行，Port A 读 / Port B 写严格 `READ_FIRST`）；**US+ 上电恒清零且不支持自定义配置初值，Versal 支持** `INIT_000..INIT_3FF` | 必须提供输出/级联流水寄存器（`NBPIPE >= 1`，防 `[Synth 8-6057]`）；不支持双异步时钟直连 |
| **第二层：专用硬核** | **DSP48E1 / DSP48E2 / DSP58** | 预加器 + 乘法器 + 累加器；三级内部流水 `AREG/BREG -> MREG -> PREG` | 定点乘加、FIR 滤波、复数运算、常量倒数除法、宽累加 | 7S DSP48E1（25×18, 48b P）与 US+ DSP48E2（27×18, 48b P）**仅支持同步复位**；Versal DSP58（27×24, 58b P）支持全链统一同步或统一异步复位（禁混用、无 Set） | 7S/US+ 严禁乘法结果寄存器用异步复位（M08）；`>= 150 MHz` 严禁 `MREG=0` 或 `PREG=0`（DPIP-1/DPOP-1/2） |
| **第二层：专用硬核** | **SRL（SRL16E / SRL32E）** | 单 LUT6 实现最深 32 拍纯移位延迟链（无复位引脚） | 深度 `>= 4` 拍的纯数据延迟对齐（Delay Matching） | 7S/US+ 位于 SLICEM；Versal 半数 CLB LUT 支持 SRL | 高频出口推荐 `SRL_STYLE="srl_reg"` 保留末级 FF；跨 SLR 或需 Retiming 链必须加 `(* shreg_extract = "no" *)` |
| **第三层：实现载体** | **纯 SV RTL vs AMD XPM vs Vivado IP** | 纯 RTL 可移植且零封装负担；XPM 为参数化标准硬核宏；Vivado IP 封装硬核外设与复杂协议栈 | 业务 datapath/FSM/CSR/仲裁/CRC → **纯 SV RTL**；异步 FIFO/CDC/ECC 大存储 → **XPM**；DDR/PCIe/GT/MMCM → **Vivado IP** | 非工程 OOC 必须先执行 `auto_detect_xpm` 才挂载 XPM Scoped XDC；IPI Module Reference 仅接受 Verilog-2001/VHDL 顶层薄壳 | 禁止手搓未形式验证的异步格雷码 FIFO；原语变体与仿真桩分别隔离于 `rtl/arch/` 与 `verif/models/` |

### 3.4 关键硬防错补充口径（已纠偏要点）

- **寄存器分类复位策略与 AMD 2025/2026 清单（RST-1..4 / MEM-1..3 / DSP-2/4）**：
  - 控制/状态/有效位必须显式复位；纯数据打拍流水优先不复位（降低控制集与复位扇出，且必须由 `valid` 门控并验证无 X 外泄）；需要热复位清零的寄存器禁止仅靠声明初始化 `logic x = 0;` 替代复位（`V20a`）。
  - **RST-1/2/4**：同一流水线/模块对同一复位信号禁止混用同步复位与异步复位（`V35a`）；同一触发器禁止同时挂多个异步置位与复位事件（`V35b`）；低有效/高有效复位命名后缀与敏感沿、首层复位分支极性必须一致（`V35c`）；复位分支必须优先于业务使能（`V24`，防 enable-before-reset）。
  - **MEM-1/2/3**：大容量存储优先同步读并开启输出流水寄存器（`DOA_REG`/`DOB_REG`/`NBPIPE`），严禁对 RAM 本体阵列或首级输出寄存器加复位分支（防推断退化与控制集爆炸）。
  - **DSP-2/3/4**：DSP 内部全链流水（`AREG/BREG/MREG/PREG`）必须统一复位类型（7S/US+ 仅同步复位，Versal 禁止混用同/异步）；宽窄乘加与模式匹配比较（Pattern Detect）按目标器件明确 `(* use_dsp = "yes" / "no" *)` 避免意外耗尽或错失 DSP。
  - **FSM-2/3 与 SRL 选型**：高速控制 FSM 优先采用显式位宽枚举并按规模选型编码（中小型高速 FSM 倾向 one-hot，超宽状态空间用 binary/gray），关键安全态配 `(* fsm_safe_state = "default_state" *)`；SRL 选型区分三档：跨 SLR/需 Retiming 用 `(* shreg_extract = "no" *)` 或 `(* srl_style = "register" *)`，普通 `>=4` 拍高速延迟线用 `(* srl_style = "srl_reg" *)` 保留末级 FF。
- **定宽与符号安全（IEEE 1800）**：避免裸十进制常量（如 `+ 1`）混入窄无符号运算；注意 `W'(1)` 中字面量 `1` 为 `int`（`bit signed`），与 `logic [W-1:0]` 混算会触发有符号/无符号类型告警，无符号定宽递增优先写 `W'(1'b1)` 或 `{{(W-1){1'b0}}, 1'b1}`；对 `signed` 信号做位切片或拼接会退化为无符号，保持符号语义须显式包裹 `$signed(...)`。
- **异步 FIFO `prog_full` 阈值完整公式**：须同时扣除上游流水拍数、反压打拍、**跨时钟域读指针同步延迟（`PTR_SYNC`，通常 2–3 拍）**与 FIFO 输出寄存延迟：`PROG_FULL_TH <= DEPTH - UPSTREAM_PIPE - READY_PIPE - PTR_SYNC - FIFO_OUT_REG - 1`。
- **多比特 CDC 与 XDC 约束优先级**：`set_clock_groups -asynchronous` 优先级最高，会静默覆盖同钟对上的 `set_max_delay -datapath_only`（触发 `TIMING-24`）。含多比特偏斜约束（格雷码/异步握手）的时钟对须使用路径级 `set_false_path` + `set_max_delay -datapath_only <min(T_src, T_dst)>`（XPM CDC 已自带 scoped XDC 时无需重复加约束）。
- **跨代选型与版本边界**：URAM 在 UltraScale+ 上不支持自定义配置初值、Versal 支持比特流 `INIT_000..INIT_3FF`；Versal 默认开启 `-retiming auto`，须核查 CDC 边界不被意外重定时；所有具体容量、功耗比例与工具默认行为以目标器件 Data Sheet 及本机 Vivado 2025.2 实测为准。

## 4. 编码前微架构设计卡（19 行，`≤ 60` 行预算，嵌入 `spec/spec.md` 第 6 节）

> 复杂、高频（`>= 150 MHz`）、多时钟或含存储/硬核路径模块，在编写 `rtl/*.sv` 之前由架构与规格阶段填写、规划与审核侧确认；本卡是编码、独立验证与交接的唯一架构真源，可扩写流水级与多时钟条目，但整卡严格控制在 `≤ 60` 行预算内，不写任何本机绝对路径与未实装命令。

```markdown
### 编码前微架构设计卡（19 行，≤ 60 行预算，编码前锁定）

- **目标器件 / 速度等级 / 画像**：`<part>` ｜ `<7S|US+|Versal>` ｜ profiles: `<DATAPATH/BUS_PROTO/CTRL_FSM/MEM_FIFO/CDC_RDC/SYS_INT>`
- **主时钟与吞吐契约**：`<clk>` = `<T>` ns（`<F>` MHz） ｜ 峰值带宽 `<BW>` ｜ 位宽 `<W>`b ｜ II=`<1|N>` ｜ 端序 `<LE-AXIS/BE-Net>`
- **缓存深度与停距预算**：`T_pause`=`<t>` → DEPTH=`<2^k>` ｜ `PROG_FULL_TH <= DEPTH - L_up - L_rdy - L_cdc - L_out - 1` = `<N>`
- **存储预期（同步写入 expected_resources）**：FF=`<est>` / LUTRAM=`<N>` / BRAM>=`<N>`（`DOA_REG=1`，`NO_CHANGE/READ_FIRST`）/ URAM>=`<N>`（`NBPIPE>=1`）
- **硬核与载体锚点（XPM/原语隔离）**：DSP>=`<N>`（`AREG/MREG/PREG=1`） ｜ XPM：`<xpm_fifo_async/...|无>` ｜ 原语隔离：`rtl/arch/<无|...>`

| 流水级 | 输入寄存 | 本拍组合操作（无串行循环/运行期除法） | 输出寄存（V9 复位隔离） | 估算级数/上限 | 复位策略（热复位 vs 不复位） |
| --- | --- | --- | --- | --- | --- |
| S0 | `s_axis_*` | 入口 Skid / 地址译码 / 边界判别 | `s0_meta_q`, `s0_vld_q` | 3 / <=`<N_green>` | 控制复位 / 数据不复位 |
| S1 | `s0_*_q` | BRAM 同步读或并行树归约 | `s1_rd_q`, `s1_vld_q` | 2 / <=`<N_green>` | 存储阵列禁复位 / `DOA_REG=1` |
| S2 | `s1_*_q` | DSP 乘加 / Qm.n 舍入对称饱和 | `m_axis_*` | 4 / <=`<N_green>` | 同步复位 / 输出全打拍 |

- **握手与流控契约**：`m_valid` 不依赖 `m_ready`（M11）；组合 `s_ready` 受复位门控（M25）；停顿期载荷冻结；单拍包/背靠背零气泡。
- **状态机与异常退出**：`ST_IDLE` 复位态 + `fsm_safe_state`；看门狗超时 `<N>` cycles；Early-SOF/短帧/超长帧强恢复且帧级粘滞清零。
- **CDC / RDC 与 XDC 契约**：异步域对 `<clk_a <-> clk_b>`；同步方式 `<XPM/2FF>`；禁异步时钟组覆盖 `set_max_delay`（TIMING-24）；单侧复位隔离 `<...>`。
- **可观测与热复位边界**：W1C 粘滞 `<...>`；水位峰值 `<...>`；FSM 只读映射；热复位恢复控制面，BRAM/URAM 用 Valid 位图或 Scrub 逻辑清空。
- **DFV 验证与金标来源**：独立参考模型 `verif/scripts/gen_vectors.py`（源自规格，禁抄 DUT）；独立参考模型与边界用例覆盖 4 档反压、单拍包、长度 0/1/max/max+1、中途热复位。
```

## 5. Vivado OOC 左移审计与防震荡自修复纪律

1. 运行 `synth/run_synth.ps1` 后，模板自动以独立 `catch` 产出 `rda_logic_levels.json`、`rda_complexity.rpt`、`high_fanout.rpt`、`control_sets.rpt`、`methodology.rpt`、`drc.rpt` 与 `check_timing.rpt`；执行 `fsk_wb.py doc update-synth <module>` 会自动扫描这些报告以及 `run_synth.log` 中的隐性硬核退化（`[Synth 8-6057]` URAM 无流水、`[Synth 8-7052]` BRAM 缺输出寄存器、DSP `MREG=0`/`PREG=0`——可绕过 `SYNTH-6/11/12/13` 在 Slack `> 1 ns` 时静默隐藏的盲区）。
2. **修复优先级（防震荡）**：
   - 第一优先：**零延迟等价重构**（并行化、二叉归约树、括号平衡、收窄 `32-bit int` 索引、高扇出控制位复制）——不改变外部接口节拍契约；
   - 第二优先：**需增减流水拍数时先改规格卡与旁路对齐**，同步更新验证预期，禁止私自改总延迟导致仿真震荡；
   - **双轮熔断**：同一时序或综合问题连续修补 2 轮未收敛（或引入功能回归失败）时立即停止局部修补，退回微架构层重新切分流水级。
