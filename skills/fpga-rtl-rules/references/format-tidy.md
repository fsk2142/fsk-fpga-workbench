# 使用随包提供的 format_tidy

RTL 编写以本 skill 的规则为依据。`tools/format_tidy/` 提供核心检查、完整检查和机械整理。使用 Python 3.10 或更新版本，无需第三方库。只检查文件卫生时使用[轻量脚本](mechanical-checks.md)。

## 选择能力

| 任务 | 选择与边界 |
| --- | --- |
| 推荐一条龙闭环 | 运行 `fsk_wb.py gate --fix <target>`（或 `--changed`）一步完成 26 条机械整理 + `hw`/`core`/`habits` + 自动 `semantic` |
| 阶段一：硬件红线与核心排版 | 默认用只读 `--profile core`（75 条 = 20 硬件红线 + 55 核心排版；也可 `--profile hw` 单独快检硬件红线）检查本次改动文件 |
| 阶段二：编写习惯与命名 | 核心门禁通过后用只读 `--profile habits`（26 条）核查命名、标签词表与过程习惯 |
| 阶段三：按需机械整理 | 单独整理用 `tidy --dry-run` 预演，确认无误后 `--apply`（26 条默认机修 + 显式 `--rule R03/V34` 共 28 条；多规则冲突自动单规则回退） |
| 完整复核 | 使用 `full` 或明确选择 `--rule`，按报告所列规则判断 |
| 用户要求实际整理格式 | 先看对应修改器支持范围、预演结果和源哈希，再在已授权范围应用；不能据“机械”二字改接口或逻辑 |
| 端口绑定、宏展开、CDC、功能与时序 | 保留待确认和独立验证，不能当成纯格式脚本的保证 |

报告的规则元数据列明覆盖范围。V15、V1、N1、N3、N5、N6、V2、R04 等规则为部分覆盖，涉及字面量、头文件、包、多单元或条件作用区时按诊断保留待复核项。

## 调用前

传入工程根目录和待处理的 RTL 文件。若工程存在 `format_tidy/design_modules.json`，使用模块登记与端口前缀。没有清单时，显式 `--root` 支持只读查找工程内的依赖 RTL。报告和整理仍以指定文件及 RTL 范围、FSK 作者门槛为准。以下示例从 skill 根目录运行，在其他工作目录中使用工具的绝对路径。

R65 从 RTL 所在目录向上寻找最近的 `.fpga-workbench.json`，范围截至清单中所属模块的根目录或 `--root`。这样 `rtl/xilinx7` 下的 RTL 也能使用模块根目录的标记。标记示例为 `{"kind": "module", "spec": "spec/spec.md"}`。`spec` 须指向标记所在模块内可读取的相对 Markdown 路径。`kind: project` 或 `subsystem` 标记结束向上查找，其 spec 仅适用于工程/子系统层面的任务。

R65 同时检查该模块的 `spec/*.md`、`verif/verif.md`（及历史 `verif/coverage.md`），以及清单的 `guard_documents` 增补路径。`guard_documents` 的键为 `compile_order` 中的模块路径，值为该模块目录下的相对 Markdown 路径列表。无模块标记时，继续使用清单或常规 `<模块>/rtl` 布局。缺登记时返回 `review`。标记无效、指定 spec 无法读取、归属不明或宏和 include 影响检查范围时返回 `unresolved`。R65 只读取标记和文档，标记或文档内容变化会使缓存失效。

```text
python -B "scripts/fsk_wb.py" check --help
python -B "scripts/fsk_wb.py" gate --fix --root "<project>" "<rtl-file>"
python -B "scripts/fsk_wb.py" check --profile hw --json --root "<project>" "<rtl-file>"
python -B "scripts/fsk_wb.py" check --profile core --json --root "<project>" "<rtl-file>"
python -B "scripts/fsk_wb.py" check --profile habits --json --root "<project>" "<rtl-file>"
python -B "scripts/fsk_wb.py" check --root "<project>" --rule R03 --rule V16 --output "<report.json>" "<rtl-file>"
python -B "scripts/fsk_wb.py" tidy --dry-run --root "<project>" --report "<report.json>" --rule V16 "<rtl-file>"
```

`hw`（20 条）聚焦硬件正确性与可综合红线（`R09`、`R16`、`R18`、`O02`、`V27`、`V28`、`V29a`/`V29b`、`V30a`–`V30d`、`V31`、`V32a`/`V32b`、`V33`、`V34`、`V35a`–`V35c`），并已全部提级纳入 `core`（75 条 = 20 条硬件红线 + 55 条核心排版/文件卫生/头尾框/对齐/注释结构）。`habits`（26 条）覆盖编写习惯、命名、复位策略隔离、段归属/板级调试前缀与标签词表（`P1`、`V9`、`V12`、`V14`、`V17`、`V20a`/`V20b`、`V21`、`V22`/`V22b`/`V22c`、`V23`、`V24`、`V26a`/`V26b`、`R15`、`R17`、`R40a`–`R40d`、`R57`、`R65`、`F1`、`F2`、`O01`）；CLI 传 `--rule V16`/`V20`/`V26`/`V29`/`V30`/`V32`/`V35`/`R40` 时会自动展开为对应原子子规则，源码内 `// WAIVE[RULE_ID]:` 须书写具体原子子规则 ID。在 `always*` / `generate` / `function` / `task` 或连续声明/赋值组正上方（不得写在 `module` 首行上方）书写唯一标准格式 `// WAIVE[RULE_ID]: <具体理由>`（英文冒号 + 单空格 + 非空理由，已废止 `FSK_WAIVE[...]` 与 `fmt: ignore[...]`）可豁免 `habits` 与 8 条有界硬件例外（`R09`/`R18`/`O02`/`V27`/`V28`/`V32b`/`V33`/`V34`）的 `warning`（无理由无效；严禁豁免 12 条硬件绝对红线 `R16`/`V29a`–`V32a`/`V35a`–`V35c` 及核心排版硬错误，也不得将 `review`/`unresolved` 豁免为 `pass`）。`doctor` D7 将硬件红线标记为 `[hw:<ID>]` 且将 `core` 的 `review`/`unresolved` 记为 `WARN`（`--strict` 下失败），将 `habits` 的 `review`/`unresolved` 记为 `INFO` 透明输出。实际规则见报告。`--json` 将报告写到标准输出，显式指定 `--output` 时同时保存；未传 `--json` 且跨工程使用时默认报告落于扫描根下 `build/tmp/format_tidy/`。未指定 `--profile` 或 `--rule` 时，检查入口执行 `full`。核对待确认和语义提示各项。退出码 1 表示有已确认的严重问题，2 表示没有严重问题但仍待确认，0 表示所查范围通过。

## 修改器

默认机械项共 26 条：`N6`、`R02`、`R06`、`R07`、`R08`、`R22`、`R23`、`R24`、`R26`、`R27`、`R28`、`R29`、`R33`、`R34`、`R41`、`R43`、`R44`、`R46`、`R59`、`R60`、`R61`、`R63`、`V15`、`V16a`、`V16b`、`V25`（多规则整理遇单条冲突时自动降级为逐规则安全提交，仅跳过冲突条、保留其余无冲突整理；`V5` 检查已废止的 `//----` 副标题并保持源码不改，交由人工/AI 改写为 `// TAG: 中文说明`）。`R06` 机械整理覆盖端口、接口端口、内部信号、参数/局部参数及带属性声明。另可显式指定 `--rule R03` 整理文件头/首指令/`Interface` 段框间隔，或显式指定 `--rule V34` 将未豁免的 `W'(0)`/`W'(1)`/`W'(N)` 安全改写为 `W'(1'b0)`/`W'(1'b1)`/`W'('dN)`（合计 28 条修复器）。整理默认只预演。实际整理时可直接运行 `fsk_wb.py gate --fix`，或确认报告与当前源哈希匹配后将 `tidy --dry-run` 换为 `--apply`，写回后重查相关规则并验证再次预演无改动。
