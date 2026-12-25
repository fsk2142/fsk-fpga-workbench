---
trigger: glob
globs: "**/rtl/**/*.sv, **/rtl/**/*.v, **/synth/*.xdc"
---

# RTL 硬件防错红线与审核清单

供实现侧编写关键逻辑时自查，并供规划/监督与最终审核阶段逐项复核（工具只保证静态格式与部分防错，以下红线须结合仿真、综合与人工复核闭环）。

## 1. 八条实战硬件防错与微架构红线
1. **单拍组合深度与流水切分（编码前确认 + OOC 左移审计）**：严禁在单拍内堆叠跨迭代依赖 `for` 循环、深层 `if-else` 优先级树或运行期非常量 `/ %`（`V33` 已自动拦截）；高频数据通路在写 RTL 前先按 `timing-and-architecture.md` 划分流水级并保持模块输出寄存，OOC 综合后核查 `rda_logic_levels.json` 与 `timing_summary.rpt`。
2. **无同拍组合环（人工/仿真核对）**：严禁 `valid` 组合依赖 `ready` 及模块内/跨模块 `ready`/`valid` 组合环；高频或级联反压路径使用 Skid Buffer 解耦，同步读 BRAM 反压按 `idx + advance` 更新读址。
3. **定宽运算与 `$clog2` 零宽保护（`V28`/`V34` 已自动检查 + 人工核对）**：禁止裸未定宽整数（`+ 1`）与 `signed`/`unsigned` 混用；位宽强转严禁写带 `bit signed` 语义的 `W'(1)`（`V34` 强制改写为 `W'(1'b1)` / `W'('dN)`）；`$clog2(PARAM)` 必须防护 `PARAM <= 1`（如 `(DEPTH <= 1) ? 1 : $clog2(DEPTH)`）。
4. **存储与硬核流水吸收（人工/OOC 日志核对）**：预期推断 BRAM/URAM/LUTRAM 的存储阵列本体严禁加复位分支（仅复位控制与有效位，纯数据打拍优先不复位以控控制集）；高频 BRAM/URAM/DSP48 须启用输出/中间流水寄存器，OOC 综合后由 `update-synth` 核对 `[Synth 8-6057]`、`[Synth 8-7052]` 与 DSP `MREG/PREG` 映射。
5. **协议 FSM 确定退出路径（人工/仿真核对）**：协议状态机必须有确定 `ST_IDLE` 与异常丢弃/超时退出路径，不得因畸形帧或对端失联永久锁死。
6. **CDC/RDC 与时钟复位闭环（`V27`/`V32a`/`V32b`/`V35a`–`V35c` 已自动检查 + XDC 硬门禁）**：跨时钟域同步寄存器以 `_meta`/`_sync` 命名并加 `(* ASYNC_REG = "TRUE" *)`；禁手工组合门控/反相时钟（`V32a`）、同模块混用同一时钟正负沿（`V32b`）、同复位混用同/异步复位（`V35a`）、同 FF 多异步事件（`V35b`）及复位 `_n` 后缀与极性反写（`V35c`）；多比特 CDC 用异步 FIFO/格雷码/握手，XDC 严禁 `set_clock_groups -asynchronous` 覆盖 `set_max_delay -datapath_only`（`TIMING-24`）及 `set_multicycle_path -setup` 漏配同路径 `-hold`（`TIMING-29`，`doctor` D4 硬报错 `ERROR`）。
7. **综合与仿真语义一致（`V29a`/`V29b`/`V30a`–`V30d`/`V31`/`R09` 已自动检查）**：可综合 RTL 禁 `casex`（`V29a`）与 `full_case`/`parallel_case` 指导注释（`V29b`）、禁 `#delay`（`V30a`）/`===`/`!==`（`V30b`）/`force`/`release`（`V30c`）与非豁免 `initial`（`V30d`）、SV 可综合函数必须显式 `function automatic`（`V31`）、例化禁 `.*` 隐式连接（`R09`）。
8. **验证反“假通过”底线（`doctor` D4 静态门禁 + 仿真核对）**：验证参考模型源自规格书而非复制 DUT；流控模块必测随机反压、单拍包、极值边界与运行中途热复位；`verif/` 下禁止 UTF-8 BOM、`bins ... = default` 与 `posedge` 同沿阻塞驱动 `=`（`doctor` D4 硬报错 `ERROR`），`run.do` 必须传播非零退出码。

## 2. 板级调试防污染准则（`V12` 自动检查）
- 调试观测优先用 `(* mark_debug = "true" *)` + Vivado `Set Up Debug` / `create_debug_core` 创建 ILA，避免在 RTL 源码中直接例化 ILA IP 核。
- 交互控制优先复用现有控制通道；确需 VIO IP 时须隔离在 `rtl/board/` 的 `` `ifdef SYNTHESIS `` 保护块内，保证纯 RTL 可直接仿真。
- **`vio_`/`ila_` 前缀专用于板级测试/调试信号**：在 `rtl/board/` 或 `*_prj/` 内自动豁免 `V12` 段归属检查；**严禁在普通 IP 模块自身信号中使用**（`V12` 直接报错）。

## 3. 监督与最终审核要点
- **硬件标尺优先原则**：新规则命中存量代码时，必须逐条区分“旧代码真实隐患（保留硬规则并整改旧代码）”“工具默认习惯与团队明文规则冲突（仅屏蔽冲突项）”与“纯正则误判（修正正则或升级 AST）”，**绝不为迁就存量代码放松硬件防错门禁**。
- **核查 `// WAIVE[...]:` 合理性**：12 条硬件绝对红线（`R16`/`V29a`–`V32a`/`V35a`–`V35c`）已纳入 `core` 且严禁豁免；所有新增或变更的 `habits` 与 8 条有界硬件例外（`R09`/`R18`/`O02`/`V27`/`V28`/`V32b`/`V33`/`V34`）及 `semantic`（`M01`–`M29`）豁免必须逐条核对理由是否真实成立，不得用空泛理由绕过门禁。
- **核查证据链闭环**：交付前确认 `fsk_wb.py doctor --strict` 零 `ERROR`、QuestaSim 回归 `err_cnt=0`、综合/实现报告与当前 `rtl_sha256` 一致、OOC 左移审计无阻断级 Methodology/DRC 违例（命中即判 `FAIL`）及未解释的硬核流水退化。
