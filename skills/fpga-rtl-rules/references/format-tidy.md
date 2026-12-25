# 使用随包提供的 format_tidy

RTL 编写以本 skill 的规则为依据。`tools/format_tidy/` 提供核心检查、完整检查和机械整理。使用 Python 3.10 或更新版本，无需第三方库。只检查文件卫生时使用[轻量脚本](mechanical-checks.md)。

## 选择能力

| 任务 | 选择与边界 |
| --- | --- |
| 阶段一：排版与结构检查 | 默认用只读 `--profile core` 检查本次改动文件 |
| 阶段二：编写习惯与硬件防错 | 排版通过后用只读 `--profile habits` 核查过程、复位、例化与防错规则 |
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
python -B "scripts/fsk_wb.py" check --profile core --json --root "<project>" "<rtl-file>"
python -B "scripts/fsk_wb.py" check --profile habits --json --root "<project>" "<rtl-file>"
python -B "scripts/fsk_wb.py" check --root "<project>" --rule R03 --rule V16 --output "<report.json>" "<rtl-file>"
python -B "scripts/fsk_wb.py" tidy --dry-run --root "<project>" --report "<report.json>" --rule V16 "<rtl-file>"
```

`core` 覆盖文件卫生、文件头、章节、首尾指令、缩进、行宽、声明/枚举/例化/赋值列（`R06`–`R08`、`R29`）、关键字/运算符/续行空白与单行约束（`R19`、`R23`–`R28`、`R30`、`R32`、`R33`、`R34`、`R41`、`R43`、`R44`、`R48`、`R49`、`R51`–`R53`、`R59`、`R60`、`V3`、`V6`、`V7`、`V16a`/`V16b`、`V18`、`V25`）、块前/断言功能注释（`V10`/`V10b`/`V13`）、属性空白和中文注释语种（`R62`）。`habits` 覆盖编写习惯、命名、段归属/板级调试前缀、标签词表与硬件防错（`P1`、`V9`、`V12`、`V14`、`V17`、`V20a`/`V20b`、`V21`、`V22`/`V22b`/`V22c`、`V23`、`V24`、`V26a`/`V26b`、`V27`、`V28`、`V29a`/`V29b`、`V30a`–`V30d`、`V31`、`V32a`/`V32b`、`V33`、`V34`、`V35a`–`V35c`、`R09`、`R15`–`R18`、`R40a`–`R40d`、`R57`、`R65`、`F1`、`F2`、`O01`、`O02`）；CLI 传 `--rule V16`/`V20`/`V26`/`V29`/`V30`/`V32`/`V35`/`R40` 时会自动展开为对应原子子规则，源码内 `// WAIVE[RULE_ID]:` 须书写具体原子子规则 ID。在 `always*` / `generate` / `function` / `task` 或连续声明/赋值组正上方（不得写在 `module` 首行上方）书写唯一标准格式 `// WAIVE[RULE_ID]: <具体理由>`（英文冒号 + 单空格 + 非空理由，已废止 `FSK_WAIVE[...]` 与 `fmt: ignore[...]`）可豁免 `habits` 规则的 `warning`（无理由无效；禁止豁免 `core`/排版/放置硬错误，也不得将 `review`/`unresolved` 豁免为 `pass`）。`doctor` D7 将 `core` 的 `review`/`unresolved` 记为 `WARN`（`--strict` 下失败），将 `habits` 的 `review`/`unresolved` 记为 `INFO` 透明输出。实际规则见报告。`--json` 将报告写到标准输出，显式指定 `--output` 时同时保存；未传 `--json` 且跨工程使用时默认报告落于扫描根下 `build/tmp/format_tidy/`。未指定 `--profile` 或 `--rule` 时，检查入口执行 `full`。核对待确认和语义提示各项。退出码 1 表示有已确认的严重问题，2 表示没有严重问题但仍待确认，0 表示所查范围通过。

## 修改器

默认机械项为 R02、R06、R07、R08、R22、R23、R24、R26、R27、R28、R29、R33、R34、R59、R61、R63、V15、V16a、V16b、V25（`V5` 检查已废止的 `//----` 副标题并保持源码不改，交由人工/AI 改写为 `// TAG: 中文说明`）。R06 机械整理覆盖端口、接口端口、内部信号、参数/局部参数及带属性声明。可显式指定 `--rule R03` 整理文件头/首指令/`Interface` 段框间隔，或显式指定 `--rule V34` 将未豁免的 `W'(0)`/`W'(1)`/`W'(N)` 安全改写为 `W'(1'b0)`/`W'(1'b1)`/`W'('dN)`。整理默认只预演。实际整理时确认报告与当前源哈希匹配，再将 `--dry-run` 换为 `--apply`。写回后重查相关规则并验证再次预演无改动。
