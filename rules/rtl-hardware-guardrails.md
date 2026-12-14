---
trigger: glob
globs: "**/rtl/**/*.sv, **/rtl/**/*.v, **/synth/*.xdc"
---

# RTL 硬件防错红线与审核清单

供实现侧编写关键逻辑时自查，并供规划/监督与最终审核阶段逐项复核（工具只保证静态格式与部分防错，以下红线须结合仿真、综合与人工复核闭环）。

## 1. 五条实战硬件防错红线
1. **无同拍组合环（人工/仿真核对）**：严禁模块内 `ready`/`valid` 同拍组合环；反压路径需要时使用 skid buffer 或打拍解耦。
2. **定宽运算与 `$clog2` 零宽保护（`V28` 已自动检查 + 人工核对）**：禁止未定宽整数（`+ 1`）与 `signed`/`unsigned` 混用；`$clog2(PARAM)` 必须防护 `PARAM <= 1`（如 `(DEPTH > 1) ? $clog2(DEPTH) : 1`，`$clog2(N) + 1` 自动放行）。
3. **BRAM 阵列禁复位（人工/综合核对）**：预期推断 BRAM 的存储阵列本体严禁加复位分支，仅复位读写指针与控制状态，综合后核对 `utilization.rpt` 确认未退化为大量 LUT/FF。
4. **协议 FSM 确定退出路径（人工/仿真核对）**：协议状态机必须有确定 `ST_IDLE` 与异常丢弃/超时退出路径，不得因畸形帧或对端失联永久锁死。
5. **CDC 同步链闭环（`V27` 已自动检查 + XDC 核对）**：跨时钟域同步寄存器以 `_meta`/`_sync` 命名，同一行或上一行必加 `(* ASYNC_REG = "TRUE" *)`，并在 `synth/*.xdc` 配套 `set_clock_groups` / `set_false_path` / `set_max_delay -datapath_only` 约束。

## 2. 板级调试防污染准则（`V12` 自动检查）
- 调试观测优先用 `(* mark_debug = "true" *)` + Vivado `Set Up Debug` / `create_debug_core` 创建 ILA，避免在 RTL 源码中直接例化 ILA IP 核。
- 交互控制优先复用现有控制通道；确需 VIO IP 时须隔离在 `rtl/board/` 的 `` `ifdef SYNTHESIS `` 保护块内，保证纯 RTL 可直接仿真。
- **`vio_`/`ila_` 前缀专用于板级测试/调试信号**：在 `rtl/board/` 或 `*_prj/` 内自动豁免 `V12` 段归属检查；**严禁在普通 IP 模块自身信号中使用**（`V12` 直接报错）。

## 3. 监督与最终审核要点
- **核查 `// WAIVE[...]:` 合理性**：所有新增或变更的 `habits` 豁免必须逐条核对理由是否真实成立（不得用空泛理由绕过 `V9`/`V22`/`V27`/`V28`/`O01`）。
- **核查证据链闭环**：交付前确认 `fsk_wb.py doctor --strict` 零 `ERROR`、QuestaSim 回归 `err_cnt=0`、综合/实现报告与当前 `rtl_sha256` 一致且无外部拷贝报告。
