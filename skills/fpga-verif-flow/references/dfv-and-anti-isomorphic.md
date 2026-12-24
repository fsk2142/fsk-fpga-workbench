# DFV 验证规划、防“同构自证”三层 Scoreboard 与 QuestaSim 2024.1 排障手册

按需阅读：为新模块规划验证、补齐边界覆盖、排查覆盖率空洞或失败波形诊断时使用本手册。日常回归入口与文件布局仍以 `fpga-verif-flow/SKILL.md` 为准；完整覆盖率汇总使用 `fsk_wb.py doc update-verif <module> --cov-report ... --profile <画像> --strict-cov`。

## 1. 面向设计的验证规划（DFV）

### 1.1 时间常数全参数化

- 凡包含毫秒级定时器的模块（如 P17 去抖计数 `STABLE_CYCLES`、握手看门狗 `WDOG_LIMIT`、路由查找超时 `LOOKUP_TIMEOUT`），必须把计数值暴露为顶层 parameter，并在 `spec/spec.md` 第 4 节登记 R65 参数守卫。
- 综合默认取物理真实周期；仿真顶层重载为 4–32 拍，使长超时、恢复与错误分支在微秒级仿真窗口内 100% 可达。
- 禁止在 RTL 内部硬编码长计数后靠 `force`/层次路径绕过；参数化计数同时改善综合时序与仿真可加速性。

### 1.2 零侵入黑盒可观测

- Testbench 严禁通过跨层层次路径（如 `dut.u_core.cnt_q`、`dut.u_fifo.mem`）窥探内部信号作为功能正确性判据；流水级重构不应导致 TB 大面积失效。
- 所有关键运行状态通过正规端口或 P17/P13 只读 CSR 暴露：W1C 粘滞故障位、FIFO 水位峰值、握手停顿看门狗、FSM 状态只读字段。
- 仿真观测点与上板可观测寄存器同源；若某一内部信号无法从端口/CSR 观察，先补可观测接口或调整架构，再编写对应检查。

### 1.3 双 TB 刚性分层

| 文件 | 职责 | 交付要求 |
| --- | --- | --- |
| `verif/tb_<module>.sv` | 主功能 0-LSB 精确比对、极值边界、异常帧与运行中途热复位 | 失败明确报错并以非零退出码结束 |
| `verif/tb_<module>_cov.sv` | 场景遍历、受控 `covergroup` 命中与 UCDB 代码/断言覆盖率达标 | 功能覆盖与 UCDB 结构覆盖分别报告 |
| `verif/<module>_tb_common.svh` | 共用任务、总线采样、事务重组 Monitor 与断言辅助 | 由两个 TB 以 `` `include `` 共用，不复制粘贴 |

- 专用场景与长期探针放 `verif/cases/`；专用仿真模型与原语桩放 `verif/models/`；向量生成与比对脚本放 `verif/scripts/`；手工静态金标放 `verif/vectors/`。
- 可复用 SVA/BFM 从本技能 `assets/sva/`、`assets/bfm/` 复制到模块 `verif/models/` 后按 `` `include `` 引用，不要将技能目录路径写进模块脚本。

## 2. 防“同构自证”双轨独立金标与三层 Scoreboard

当同一个实现思维参照刚写完的 RTL 编写 Scoreboard 时，DUT 与 TB 会共享同一套错误心智模型（例如同样把网络大端当小端、同样少算 1 拍边界），形成“全绿假通过”的同构自证闭环。必须通过**规格驱动双轨隔离 + 三层 Scoreboard 解耦 + 变异抽检验真**切断闭环。

### 2.1 双轨物理隔离

- **轨 1（规格驱动独立金标，架构与规格阶段负责）**：在任何 RTL 落盘之前，仅依据 `spec/spec.md` 与第 6 节微架构设计卡，以独立高级语言（优先 Python，存于 `verif/scripts/gen_vectors.py` 或 `verif/models/ref_<module>.py`，输出静态金标至 `verif/vectors/`）实现事务级或 0-LSB 定点参考算法。
- **轨 2（RTL 实现与激励平台，RTL 实现阶段负责）**：依据规格实现 `rtl/<module>.sv` 与直接消费 `verif/vectors/` 的 `verif/tb_<module>.sv`；严禁在 TB 中复抄 DUT 内部位级公式来“自己算期望”。
- 两轨之间只通过规格文档与静态向量交互：轨 1 不读取 RTL 源码，轨 2 不反向修改金标算法来迁就 DUT。

### 2.2 三层 Scoreboard 解耦

| 层级 | 载体与挂载方式 | 核心检查职责与防空洞契约 | 典型避坑要点 |
| --- | --- | --- | --- |
| **L1：协议与电气健康层（拍级 SVA）** | 从 `assets/sva/` 复制 `fsk_sva_axis.svh`、`fsk_sva_axil.svh`、`fsk_sva_axi4.svh`、`fsk_sva_cdc.svh` 至 `verif/models/` 并 `` `include `` 内联例化 | 核验复位清零 `valid`、停顿期载荷稳定、AXI4 16 位无溢出 4KB 边界与在途 ID 保序、全周期控制端口与有效载荷非 X/Z（`!$isunknown`）；每条 `assert property (A \|-> B)` 强制配对 `cover property (A)` 证明前件非空洞 | 断言不能只覆盖正常路径；前件永不成立的空洞断言必须补激励或先删掉 |
| **L2：事务重组层（Monitor）** | 在 `verif/<module>_tb_common.svh` 内仅在合法握手沿（`tvalid && tready` 等）触发采样 | 自动剥离任意反压停顿与气泡，将拍级总线流重组为完整事务对象（帧字节数组、AXI4 Burst、2D 图像帧）推入期望/实测队列 | 按握手事件而非固定拍数等待，确保流水改拍不破坏校验器 |
| **L3：业务语义核对层（Checker）** | 比对 L2 队列与轨 1 独立金标向量 + 全边界压力矩阵 | 逐事务执行 0-LSB 数值与协议语义比对，检测丢包、多包、乱序及仿真结束时队列未清空残留；强制灌入 4 档反压（全速、50% 随机、90% 重背压、突发长停顿）、单拍包（`SOF && tlast`）、极值长度（`0` / `1` / `max` / `max+1`）与运行中途热复位 | 极值测试严禁跳过“整页/最大长 + 1”等边界；仿真结束必须检查期望队列与实测队列同时清空 |

- 分层失败的定位口径：L1 失败先修协议/复位/稳定性契约；L2 失败排查握手采样或事务边界；L3 失败再对照独立金标与规格卡。三层不得互相吞并错误。

## 3. 变异思维验证与关键变异点

验证充分性不能只看“编译仿真全绿”，必须以变异思维检验测试平台是否真正具备杀伤力：对 RTL 单点植入硬件语义变异体后重跑同一套测试与向量，若测试仍然通过则说明对应边界/契约漏测，应把存活变异体回喂补齐激励。

- **隔离执行**：在 `build/<module>/verif/mutate/` 或临时工作副本中复制模块，保持 `verif/` 脚本、独立向量与 TB 不变，仅对 RTL 副本施加单点变异，再用既有 `verif/run_all.ps1`（或 `verif/run.do`）重跑回归并记录每个变异体是否被杀死。
- **变异算子五类覆盖**：比较边界（`>`/`>=` 翻转、`==`/`!=` 翻转、位宽阈值 ±1）；逻辑/位运算（`&&`/`||`、按位与/或/取反、拼接顺序）；算术/移位（`+`/`-`、`<<`/`>>`/`>>>`、舍入进位条件）；复位/使能（删除复位分支、复位极性翻转、使能门控删除）；握手/FSM（删除反压门控、删除 `tlast`/`tkeep` 处理、状态跳转或默认分支篡改）。
- **硬门禁重点**：删除复位（复位分支整体删除或改无效）与删除反压门控（`ready`/停顿载荷冻结条件删除）两类关键变异点必须达到 **100% 杀伤**；核心模块整体目标杀伤率 **>= 85%**（理想 **>= 90%**）。
- **结果处置**：存活变异体必须补对应定向用例或断言（优先补 L3 业务语义与 L2 事务边界），不得通过放宽向量比对标度或增加 `WAIVE` 掩盖；变异记录仅作为验证质量证据，不替代正常回归与覆盖率门禁。

## 4. QuestaSim 2024.1 可诊断仿真约定

### 4.1 `modelsim.ini` 只读引用铁律

- 严禁修改或复制软件安装目录的 `modelsim.ini`（禁止 `vmap -c` / `file copy`）。
- 必须在 `../build/<module>/verif/<top>/modelsim.ini` 新建增量配置，以 `others = <QuestaSim>/modelsim.ini` 只读引用软件库；额外映射库仅新增于该增量文件。
- 全部 `vlog`/`vsim` 命令显式传 `-modelsimini`，避免落到默认安装配置。

### 4.2 语法与编码红线

- 验证源码严禁含 UTF-8 BOM（PowerShell 5.1 禁止用 `Set-Content -Encoding utf8` 生成验证源码）；统一 UTF-8 无 BOM、LF。
- 严禁在 DUT 采样同一 `posedge` 上用阻塞赋值 `=` 驱动输入（防 delta-cycle 竞争，改用 `negedge`、非阻塞 `<=` 或 clocking block）。
- 覆盖率代码禁止 `bins x = default`、自动 `cross` 与 SV 关键字作 bin 名（如 `small`/`medium`/`large`）；`covergroup` 必须带 `SOF`/握手有效观察窗。
- `run.do` 必须包含 `onerror {quit -f -code 1}` 与 `examine test_passed == 1` 核查；`run_all.ps1` 同步审计进程退出码与 transcript 零 `Error`。

### 4.3 UCDB 覆盖率采集与汇总

- 编译使用 `vlog -cover sbceft`（仅采集 DUT 作用域），多用例用 `vcover merge` 合并（Windows 禁用不支持的 `vcover parallelmerge -genlist`）。
- 汇总命令统一使用：
  `vcover report -summary -code sbceft -cvg -assert -directive -output "<out>" "<ucdb>"`。
- **QuestaSim 2024.1 不支持 `-totals`**（触发 `vcover-4003` 非法选项），且已弃用 `coverage report -file`（触发 `vsim-19053` 告警）；必须使用 `-summary` 与 `-output`。
- 覆盖率报告交由 `fsk_wb.py doc update-verif <module> --cov-report ... --profile <画像> --strict-cov` 判定，严禁手抄或编造覆盖率数字。

### 4.4 失败切片与结构化事件时间

- 随机回归固定 `-sv_seed` 并在首错时打印首错时刻、事务序号与期望/实测差异，禁止只打印“FAILED”。
- 失败排障使用 QuestaSim 2024.1 原生 `wlfman filter` 抽取失败前后局部窗口，再用 `wlf2vcd` 转为结构化波形文本：
  `wlfman filter -o win.wlf -begin <T-15clk> -end <T+5clk> <sim.wlf>`
  然后 `wlf2vcd win.wlf -o win.vcd`，仅针对失败附近 `[-15, +5]` 周期信号生成事件时间 JSON（控制在 <= 400 tokens）用于定位。
- 按假设抽取局部窗口并把波形整理为结构化事件时间 JSON，可显著降低无效 Token 消耗并提高时序推理定位准确率；严禁把整段全周期 VCD 直接灌入诊断流程。
- 长回归日志按用例汇总首错与末尾摘要，保留失败切片文件路径，便于复核与回归对比。
