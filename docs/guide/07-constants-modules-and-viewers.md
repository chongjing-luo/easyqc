# EasyQC 常量、模块与外部查看器

## 1. 查看器执行上下文

EasyQC 不把影像路径写死在模块代码中。每次打开一个质控条目时，它构造：

```text
当前行的全部列 + 项目常量 = 当前 viewer command 上下文
```

行变量描述每条记录不同的值，例如 `t1_path`、`visit`、`subject_dir`；项目常量描述对整个项目相同的值，例如查看器路径、数据根目录或模板表面。

常量名必须是非空合法标识符。项目常量不能与总名单列重名，否则 `${name}` 无法确定应采用哪个来源。新增或改名时即阻止冲突，而不是到执行查看器时再猜测优先级。

双击常量行或点击编辑后，名称和值均可修改。保存只修改该常量，不列出受影响模块、不自动修改模块命令中的引用；需要时由用户自行调整命令。新增同名常量不会覆盖原值。

## 2. 常量模板与项目常量

“设置 › 常量模板”可维护当前 EasyQC 安装的常量模板。“常量设置”可从模板复制：

- 模板只是起点，不自动对项目生效；
- 复制前可修改名称和值；
- 复制后成为项目自有常量；
- 后续修改模板不会同步项目；
- 项目常量可继续编辑或删除。

copy-only 比全局继承多一次明确操作，但保证旧项目不会因另一个项目或软件升级而悄然改变。

## 3. 一个 QC 模块包含什么

质控任务模块把检查范围、呈现方式、评分结构与评分者组合在一起。一个模块可以组织一个或多个相关检查任务；这些检查共享队列与启动配置，由多个评分项和标签区分检查内容。

| 字段 | 作用 |
|---|---|
| `module_name` | 稳定内部身份和评分目录名 |
| label | 面向用户的显示名称，可使用更自然的文本 |
| rater | 当前质控员身份；为空时强制只读 |
| scores | 一个或多个评分维度及允许选项 |
| tags | 一个或多个布尔标记 |
| notes | 当前条目在该模块中的单一自由文本备注，不是每个评分项独立备注 |
| viewer command | 外部查看器命令模板 |
| process control | 切换记录时是否关闭前一个托管进程组 |
| queue filter | 当前模块独立的结构化名单筛选 |

模块名和 rater 都限制为 1–32 个 ASCII 字母、数字或下划线，不允许短横线。显示 label 不承担文件身份职责，因此可以更友好。

项目模块名大小写不敏感地唯一。`T1_QC` 与 `t1_qc` 不能并存，以避免跨平台文件系统差异。

## 4. 独立模块名单

每个模块保存自己的 Filter Builder 表达式。筛选为空时使用总名单；存在筛选时，启动前在当前总名单上解析得到有序 `easyqcid` 队列。

例如：

- `T1_QC`：`t1_path notna`；
- `BOLD_QC`：`bold_path notna AND mean_fd > 0.2`；
- `SEG_QC`：`segmentation_status == "ready"`。

这些队列互不覆盖。修改总名单后，下次启动会重新解析规则；若规则引用已删除列，模块启动失败并要求修正配置。

## 5. 模块模板

模块模板保存在应用状态根的 `modules/`，每个模板一个 JSON。源码运行默认使用当前仓库；冻结应用默认使用版本隔离的用户数据目录，详见[核心逻辑](02-core-logic-and-flexibility.md)。项目页选择“从模板添加”时：

1. 读取模板候选；
2. 清除运行时记录身份；
3. 要求项目中新的非冲突模块名——对话框中可直接修改名字和 label；与现有模块同名时自动建议 `名字_2` 这类不重复的名字，确认或再改后保存；
4. 生成新的项目模块文件；
5. 之后允许完整编辑。

模板不是只读挂载，也不会自动启用到所有项目。这避免系统模板与项目模块存在两套运行时解析优先级。

项目模块也可导出为 JSON，再导入其他项目。模块文件不打包总名单、项目常量、查看器或外部脚本；复用时应检查字段名、路径、评分定义以及各命令组的执行方式（直接执行或 Shell）。复制成功并不表示目标环境已能打开数据。

新建模块时，命令、质控员、评分项、标签及进程控制选项可按任意顺序填写。保存会一次提交完整草稿，失败保留输入，不先创建空白模块。

评分项的选项按用户输入保存在 `num`，按钮列表保存在 `num_`：`0-4` 展开为 `0,1,2,3,4`，`5` 展开为 `1,2,3,4,5`，逗号列表去掉两侧空格后保留，单个词（例如 `Done`）原样作为一个选项（`gui_qt/module_score_table.score_options_text`，项目模块编辑区和模板编辑器共用）。结束值小于起始值的范围、`0` 或负数、空选项或重复选项在保存前报错并给出行号。

模块编辑区另有“另存为新模块”：按当前表单内容追加一个新模块，原模块保持不变。名字与原模块相同时弹框建议 `名字_2`；与项目内其它模块同名则明确报错。已产生评分的模块身份保护（§6）不受影响——副本是新的模块名，从零开始积累评分。

查看器命令按**命令组**编辑：每组命令与各自的直接/Shell 模式一起存储，共享组件 `gui_qt/module_command_editor.py` 同时服务项目页与模板编辑器。序列化规则：单组模块落回传统 `code`/`interper` 字段（与旧版本字节级一致，不写新键）；≥2 组写入 `commands` 映射（顺序号 → `{code, interper}`），`interper` 回填首组模式；空白组在保存门丢弃。旧 `MULTICMD` 文本在编辑器中按 `;|` 自动拆组（带前缀的写法保持一组）。执行时逐组渲染并按各自模式启动（`start_commands` 的逐命令 `shells` 映射）；评分 JSON 的模块快照包含 `commands`，但派生结果表不含该列。旧版本 EasyQC 打开 ≥2 组的新格式模块看不到命令。

命令组编辑器每组一行（编号、执行方式、命令首行、调试/上移/下移/删除），窄宽度时命令首行换到第二行。删除有命令的组前先确认（`_confirm_remove`，默认按钮为“保留”；调试窗口里该组有未应用的修改时一并说明），空组直接删除。命令在调试窗口 `gui_qt/command_debug_dialog.py` 里编辑，每个模块一个窗口（`QtCommandDebugDialog`），标签页为各命令组加“全部”（只读，`render_viewer_commands` 用全部非空组）；组键由调用方给定（模块页用行对象的 `id`，行的增删移动经 `sync_groups` 同步，未应用的修改随行保留）。窗口的去处由 runner 决定：`DraftRunner`（模块页：窗口自建 `CodeExecutor`，第一次运行前不创建命令日志，`control=True`，关窗 `close()`），`SessionRunner`（质控窗口：`QcWorkflowService.debug_launch/close_viewers/running_commands`，输出即会话输出），`SharedRunner`（名单右键：`ProjectContextService.command_executor`，按模块 `control`）。保存方式：无 `save` 回调时为「应用」，发出 `applied(((key, code, mode), …))`，模块页写回各行并发出 `groupsChanged`（模块表单签名随之变化），`NEW_GROUP` 非空时加行；有 `save` 回调时为「保存到模块」，窗口不关。主窗口的回调 `_save_module_commands_from_debug` 调用 `QtProjectConfigWorkspace.save_module_commands`（模块页显示该模块且表单签名与基线不同时拒绝；直接执行语法警告一次确认；只替换 commands/code，`normalize_module_commands` 后 `save_module(..., notify=False)`，不发变更事件以免刷新关掉质控窗口），随后对该模块所有质控会话调用 `replace_viewer_commands`、把新命令推给未改动的其他调试窗口，再以 `preserve_qc=True` 刷新项目视图。条目来自 `CommandDebugSource`：模块页由 `_command_debug_source` 提供（质控总名单、项目常量、按已保存的质控名单筛选得到的本模块条目，与总名单相同时不单独提供）；质控窗口用 `debug_variables()`（本会话队列，`session_queue=True`），`follow_entry` 随 `QtQcWorkspace.currentEntryChanged` 切换，用户手动选条目后停止跟随；模板编辑器不提供来源，只检查命令本身。展开走 `core.qc_workflow_service.render_viewer_commands`——`QcWorkflowService.viewer_plan` 用的同一个函数（变量冲突、空值、无命令的报错完全一致）；参数拆分预览用 `CodeExecutor.preview_command`（与启动时同一拆分规则，不写临时脚本、不记日志）。重新载入同名且命令相同的模块（保存后刷新）保留模块页打开的调试窗口，切换模块则关闭、丢弃未应用的修改。项目保存、另存为、存为模板以及模板编辑保存均使用一次聚合的直接执行语法警告；警告按界面上的组号显示，取消不会写入。

旧 MULTICMD 仅在拆分不改变解析含义时自动转换为卡片；有前缀、SCRIPT 或分段后会把路径内 MULTICMD 重新解释成关键字的情况保持原文本。不会自动更改执行模式。

## 6. 模块身份的生命周期

评分路径包含 `module_name`，所以已有评分后模块身份受到保护：

- 已产生评分的模块不能改名；
- 删除模块配置不会删除评分 JSON；
- 已被评分占用的旧名字不能直接复用为另一个任务；
- 想改变显示文字可以修改 label，而无需改变内部身份。

这是文件可恢复性与用户便利之间的取舍。模块名短而稳定，标签负责可读性。

## 7. 占位符语法

查看器模板支持：

```text
${name}
{name}
$name
```

推荐 `${name}`，因为边界最清楚。对于以上三种形式，名称存在于项目常量或当前名单行时替换，不存在时完整保留，不报错。Shell 模式下，保留的变量由 Shell 继续解释；直接模式下作为字面参数传入。Shell 局部变量应避免与常量/名单列同名，以免被提前替换。拼错的未知名称也会保留，而 Shell 中未定义变量通常展开为空，可结合命令输出排查。

展开是单次的。例如变量 A 的值恰好包含 `${B}`，不会再次递归展开 B。单次展开可避免值注入出新的隐藏占位符链。

## 8. `shell=False`：默认直接执行

默认模式把命令解析为可执行程序和参数，然后直接创建进程：

```text
viewer ${image_path}
```

在该模式下，管道、重定向、`&&`、Shell 通配符和命令替换不会由 Shell 解释。优势是参数边界清楚，路径中的空格可按解析规则作为一个参数传递，行为较少依赖用户的默认 Shell。

`shell=False` 不是“禁止外部程序”。它仍会以当前操作系统用户权限启动指定可执行文件。

## 9. `shell=True`：显式使用系统 Shell

每个命令组可在调试窗口中单独把执行方式改为 Shell（`shell=True`）。此时完整命令交给操作系统 Shell，因而可以使用：

- 管道和重定向；
- 环境变量展开；
- 命令链接；
- Shell 自身的引号与通配符规则。

EasyQC 不对可执行程序名称设置 allowlist 或 denylist。两种模式都不是沙箱；`shell=True` 只是扩大了命令字符串的解释能力，也扩大了错误或不可信模板的风险。只应运行用户理解并信任的命令，权限边界就是当前登录用户权限。

### 9.1 冻结版与外部查看器环境

PyInstaller 冻结版必须为 EasyQC 自身设置私有动态库和 Qt 插件路径，但这些
路径不能继续传给 Freeview、FSLeyes 等独立程序。EasyQC 启动外部查看器时会
创建子进程专用环境：Linux 恢复冻结前的 `LD_LIBRARY_PATH`（没有原值时移除
它），并移除只属于 EasyQC 的 `QT_PLUGIN_PATH` 和 `QML2_IMPORT_PATH`；普通
`PATH`、`DISPLAY`、`XAUTHORITY`、`FREESURFER_HOME`、`SUBJECTS_DIR` 等用户
环境保持不变。EasyQC 自身的环境不会被修改。

该处理解决冻结包动态库污染，但不会自动加载 `.bashrc` 或
`SetUpFreeSurfer.sh`。若 FreeSurfer 只在交互终端初始化，应从已初始化的同一
终端启动 EasyQC，或在可信的模块命令中明确调用固定路径的初始化脚本。优先
使用查看器绝对路径，可以把“未初始化 PATH”和“动态库冲突”区分开。

查看器若在启动探测期内以非零状态退出，EasyQC 会显示经过长度限制的 stderr
摘要并写入日志，而不是只表现为按钮没有反应。摘要是外部程序输出，仅用于
诊断，不会被 EasyQC 当作命令再次执行。

## 10. 多命令与进程控制

命令模板可以使用 `MULTICMD` 与 `;|` 描述按顺序启动的多个命令。该协议由 `CodeExecutor` 统一解析，而不是 GUI 自己拆字符串。

它在直接执行和 Shell 模式下都可使用。`start_commands()` 先按顺序启动全部命令（`_spawn_command`），再用一个共享的短暂启动检查窗口（`_VIEWER_STARTUP_TIMEOUT`，0.35 秒，`_confirm_startup`）检查是否有命令立即以非零码退出，所以多条命令的等待不再逐条累加；长时间运行的查看器可以共存，这不保证窗口同时就绪，也不是等待每个查看器关闭后才启动下一个。代价是：某条命令立即失败时，排在它后面的命令已经启动；所有立即失败的命令按顺序合并成一个错误报告，质控会话在启动失败时照旧关闭本会话启动的进程。质控窗口里切换条目（下一个、上一个、保存并下一个、双击队列）不在启动检查上等待：`QcWorkflowService.launch_viewer(wait_for_startup=False)` 让 `start_commands(defer_startup_check=True)` 启动后立即返回，窗口在检查窗口结束后由计时器调用 `check_viewer_startup()`（`CodeExecutor.confirm_pending_startup`，不阻塞）；立即失败的命令照样以“查看器启动后立即退出”的报错显示在窗口里，命令输出和状态行同样记录，只是不再撤销本条目的 `code_exe`，也不关闭其他已启动的命令。等待检查的命令在检查窗口结束后 2 秒内不被输出轮询提前收尾，所以失败仍按启动失败报告；检查前已被 EasyQC 关闭的命令跳过。启动质控时打开第一张图仍在后台线程里等完检查窗口。单纯换行不会在直接执行模式下自动变成多个独立命令。

若模块启用进程控制，切换记录时 EasyQC 可关闭上一个由它托管的进程组，再启动下一条命令。这适合“每个 QC 条目只保留一个查看器实例”的流程。未被 EasyQC 托管的外部进程不在这一生命周期内。

## 11. 在质控窗口查看命令输出

质控窗口底部只有一行命令状态：`QtCommandOutputPanel` 的 `set_status_only(True)` 模式（不展开、不记展开状态和高度，旧的 `qc/command_output_expanded`、`qc/command_output_height` 设置不再读写），显示状态圆点、最近结果和“运行中 N”，右侧是“调试”按钮。点状态行（`statusActivated`）、“调试”按钮、Ctrl+Shift+D 或队列右键“调试命令”打开与本会话相连的调试窗口（`QtQcControllerWindow.open_command_debug`，第 10 节），完整输出、复制、清空显示、打开日志都在其“运行输出”页。命令以错误退出（退出码非 0，且不是 EasyQC 自己关闭的）时状态行变红，不弹窗、不展开。后台线程启动查看器期间，主窗口通过 `set_command_output_paused` 同时暂停状态行和调试窗口的轮询。

名单页右键“仅执行命令”不再有独立的输出窗口：主窗口用 `CommandFailureWatcher` 轮询共用执行器，命令启动失败或启动后以错误退出时打开该模块的调试窗口（`SharedRunner`），选中事件上下文里的条目并切到“运行输出”；成功时什么都不打开。名单右键“调试命令”直接打开同一个窗口。切换项目时这些窗口关闭。共用执行器启动时默认 `control=False`：右键再打开一条不会关掉此前右键打开的查看器（便于对比），与模块的 `control` 无关；`ProjectContextService.launch_row_command(..., close_previous=...)` 和 `SharedRunner` 的 `control` 都取用户的 Qt 设置 `qc/rowCommandsClosePrevious`（`gui_qt/qc_preferences.py` 的 `row_commands_close_previous`，默认 `False`，设置 › 质控窗口）。`SharedRunner` 每次运行时读取这个设置，调试窗口开着时改设置也立即生效。模块的 `control` 只用于质控会话（每个质控窗口一个独立执行器）。

面板上的“运行中 N”统计 EasyQC 启动、仍在运行的命令，按以下规则自动更新：

- 直接方式：查看器进程退出即减掉；
- Shell 方式：启动命令（Shell）本身退出后，EasyQC 继续跟踪它的进程组（查看器以独立会话启动，组号即启动命令的 PID）；组内已无存活进程（僵尸进程不算）时减掉。为避免每 200 ms 扫描一次进程表，同一组最多每秒检查一次，所以关窗后最多约 1 秒计数才变化；
- 启动失败（程序不存在、工作目录无效）：记录一条 `WARN` 和 `EXIT code=127`（与 Shell 找不到程序时的退出码一致），不计入运行中，面板按错误自动展开；
- Windows 上 Shell 方式启动、启动命令已退出的程序无法检查进程组，保持计数，需手动清理。

点击“运行中 N”（或用 Tab 聚焦后按 Enter/空格）打开“正在运行的命令”对话框：列出条目、完整命令、启动时间、状态（运行中 / 后台运行（启动命令已退出））和 PID。打开或刷新时会立即重新检查，不受每秒一次的限制。勾选后“结束所选”在 macOS/Linux 上向整个进程组先发 SIGTERM，5 秒内未结束再发 SIGKILL；Windows 上结束仍在运行的启动进程，而启动命令已退出的条目只从列表和计数中移除（EasyQC 无法定位 Shell 另外启动的程序，需在该程序里自行关闭）。质控窗口（及其调试窗口）里的对话框只列出本质控会话的命令；名单右键打开的调试窗口里的对话框列出“仅执行命令”共用执行器的命令。

面板约每 200 ms 拉取一次新记录。每行带有命令 ID（例如 `C001`）以及下列类型前缀，便于把并行或连续执行的消息对应到同一条命令：

| 前缀 | 含义 |
|---|---|
| `START` | 一次命令执行开始，并记录模块、质控员、`easyqcid` 和命令序号 |
| `CMD` | 展开后实际提交执行的命令 |
| `OUT` | 外部程序的标准输出 |
| `ERR` | 外部程序的标准错误 |
| `EXIT` | 进程退出及退出码 |
| `WARN` | EasyQC 在采集或持久化过程中发现的诊断警告 |

面板操作的边界如下：

- “复制全部”复制当前面板中仍可见的全部文本；
- “清空显示”只清除当前界面内容，不删除磁盘日志，也不停止仍在运行的命令；
- “打开日志”打开本次 EasyQC 应用会话的完整查看器命令日志；持久化不可用时该按钮不可用，面板会显示退化状态；
- 为避免长时间运行使 GUI 无限制增长，面板只保留最新 5,000 行；完整磁盘会话日志不受这一界面上限截断；
- 查看器命令日志保留 14 天，过期的 EasyQC 自有会话日志和采集临时目录会在后续会话启动时清理。

EasyQC 能定期读取外部程序已经写出的内容，但不能强制外部程序刷新自己的 stdout/stderr 缓冲。因此某些程序会延迟显示输出，或直到产生足够内容、显式 flush、退出后才显示最后一批消息。这种延迟不等于命令没有执行。

## 12. 查看器命令示例

以下只是结构示例，可执行文件路径和参数必须以本机查看器官方文档为准。

### 12.1 单一图像

```text
fsleyes "${t1_path}"
```

### 12.2 图像与分割叠加

```text
itksnap -g "${t1_path}" -s "${seg_path}"
```

### 12.3 项目根常量加相对行路径

```text
freeview -v "${SUBJECTS_DIR}/${subject_rel}/mri/T1.mgz"
```

### 12.4 多个查看器步骤

```text
MULTICMD viewer_a "${image_a}" ;| viewer_b "${image_b}"
```

若需要 Shell 管道，应明确启用 `shell=True` 并在测试项目上验证；不要把未经审核的研究数据字符串拼成命令片段。

## 13. 从配置到执行

```mermaid
sequenceDiagram
    participant U as User
    participant M as Module
    participant Q as QC workflow
    participant C as CodeExecutor
    participant V as External viewer

    U->>M: configure filter, rater, scores, command
    M->>Q: resolve queue from current master list
    Q->>C: current row + project constants + template
    C->>C: validate and expand once
    C->>V: direct process or explicit OS Shell
    V-->>U: interactive visual inspection
```

## 14. 失败行为与排查方向

| 情况 | 行为 |
|---|---|
| 常量和名单列重名 | 配置阶段拒绝 |
| 模块名/rater 不合法 | 保存或启动前拒绝 |
| 模块名 case-only 重复 | 不写入项目 |
| EasyQC 中找不到占位符名称 | 原样保留，后续按当前执行模式处理 |
| 可执行程序不存在 | 保留操作系统启动错误 |
| 冻结包私有 Qt/动态库污染 | 仅对子进程恢复系统环境 |
| 查看器启动后立即非零退出 | 显示退出码和受限 stderr 摘要 |
| 命令引号不匹配 | 解析失败，不尝试猜测修复 |
| 历史模块身份已被评分占用 | 禁止改名或复用 |
| 空 rater | 强制只读 QC |

查看器启动错误的详细诊断见[参考与故障排查](10-reference-and-troubleshooting.md)。

## 15. 相关文档

- [核心逻辑与灵活性](02-core-logic-and-flexibility.md)
- [评分、复查与结果](08-qc-rating-review-and-results.md)
- [可靠性、性能与平台](09-reliability-performance-and-platforms.md)
- [方法描述与实现证据](13-methods-implementation-evidence.md)
