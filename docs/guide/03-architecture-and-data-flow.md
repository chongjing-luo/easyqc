# EasyQC 架构与数据流

## 1. 架构目标

当前 EasyQC 架构围绕四个约束展开：

1. GUI 在 Ubuntu、Windows 和 macOS 上尽量使用同一套 Qt Widgets 代码与原生布局行为。
2. 质控业务逻辑不依赖 GUI，使主窗口、独立 QC 窗口和 CLI 直达路径共享相同合同。
3. JSON/CSV 是可读、可备份的权威存储，不引入数据库。
4. 表格、配置、查看器和评分的写入都必须经过 Core 边界，不允许 GUI 直接拼接业务状态。

## 2. 分层与依赖方向

```mermaid
flowchart TB
    E[easyqc.py<br/>composition entry] --> G[gui_qt<br/>Qt presentation]
    E --> A[core/app_services.py<br/>composition root]
    G --> C[core<br/>application and domain services]
    C --> M[models<br/>typed values and contracts]
    C --> U[utils<br/>file, logging, validation]
    G --> M

    X[external viewers]:::external
    C --> X
    F[(JSON / CSV filesystem)]:::storage
    C --> F

    classDef external fill:#f5f5f5,stroke:#666;
    classDef storage fill:#eef6ff,stroke:#356a9a;
```

必须保持的方向是：

```text
GUI → Core → Models
          → Utils
```

- Core 不导入 GUI。
- Models 不导入项目内部模块。
- GUI 可以读取模型值并调用 Core，但不成为数据权威。

架构测试 `tests/test_architecture/test_project_layering.py` 对关键层级关系提供自动化守卫。

## 3. 主要目录职责

| 目录/入口 | 职责 |
|---|---|
| `easyqc.py` | 参数解析；创建唯一 Qt 入口；四参数 CLI 直达 QC |
| `gui_qt/` | 主窗口、六个导航页与“设置”、表格、对话框、QC 控制器、主题与 i18n |
| `core/` | 项目、配置、名单、表格、公式、模块、评分、查看器、平台与安装服务 |
| `models/` | `Project`、`QCModule`、`Rating`、表格状态、公式与平台合同 |
| `utils/` | 原子文件写入、日志、基础验证 |
| `scripts/` | 测试矩阵、基准、迁移和平台验证工具 |
| `tests/` | Core、Models、Qt、脚本、打包与架构测试 |

项目使用 flat layout：仓库根本身是运行目录，`core`、`models`、`gui_qt` 是并列模块；不是通过 `pip install easyqc` 安装的标准包。

## 4. 组合根与共享服务图

`core/app_services.py` 构造一个 `AppServices`，供主 GUI 与 CLI QC 路径共享：

```mermaid
flowchart LR
    AS[AppServices] --> PS[ProjectService]
    AS --> CS[ConfigurationService]
    AS --> PC[ProjectContextService]
    AS --> RS[RatingService]
    AS --> TS[TableService]
    AS --> TV[TableTransformEngine]
    AS --> CE[CodeExecutor]
    AS --> TM[TemplateService]
    AS --> PT[ProjectTemplateService]
    AS --> EB[EventBus]
    AS --> SS[SessionState]

    CS --> PS
    CS --> TS
    PC --> CS
    PC --> RS
    PC --> CE
    PT --> TM
```

关键角色：

- `ProjectService`：项目登记、schema-v3 设置、项目模块目录和乐观提交。
- `ConfigurationService`：GUI 可用的事务化名单、常量和模块操作。
- `ProjectContextService`：把当前项目、名单、常量、模块和评分装配为一致快照。
- `RatingService`：评分路径、扫描、严格校验、保存、展平和聚合。
- `TableViewService`：只读表格视图状态、筛选、排序、分页窗口和 QC 身份验证。
- `TableTransformEngine`：类型化表格变换和 Formula 物化。
- `CodeExecutor`：查看器模板展开、直接/Shell 执行和进程组生命周期。
- `TemplateService`：当前安装的 copy-only 模板与命令执行设置。

## 5. 项目上下文快照

GUI 不应在多个时点分别读取项目、名单和评分，否则可能组合出不一致状态。`ProjectContextService` 先在后台准备候选快照：

```text
PreparedProjectContext
├── PreparedProjectLoad
├── detached master-list DataFrame
├── detached constants
├── detached QCModule tuple
├── validated Rating tuple
├── rating positions by easyqcid
├── TableViewService over wide results
└── TableViewService over long results
```

候选完整成功后才激活项目。损坏的新项目不会留下“current 指向新项目、settings 仍来自旧项目”的半切换状态。

每个激活上下文带 `context_revision`。后台操作返回时，GUI 检查修订是否仍属于当前项目；过期结果不会覆盖新上下文。

## 6. 启动路径

### 6.1 常规 GUI

```mermaid
sequenceDiagram
    participant E as easyqc.py
    participant A as QApplication
    participant S as Startup screen
    participant W as QtMainWindow
    participant C as ProjectContextService

    E->>A: create/get QApplication
    A->>S: show centered indeterminate startup
    E->>W: build product shell
    W->>C: prepare_initial() in task controller
    C-->>W: prepared context or explicit error
    W->>C: activate prepared context
    W-->>S: initializationFinished
    S->>W: show main window, close splash
```

启动窗口在当前指针所在屏幕的可用区域居中，至少显示约 500 ms；项目加载不是伪进度条，而是明确的未知时长状态。

### 6.2 CLI 直达 QC

```bash
python easyqc.py <project> <module> <rater> <easyqcid>
```

CLI 先验证四个身份并解析项目，然后使用同一 `AppServices` 和 `ProjectContextService` 构造 `QcWorkflowService`，最后打开相同的 Qt QC 控制器。它不是另一套 GUI 或另一种评分持久化。

## 7. 名单导入与写回

```mermaid
sequenceDiagram
    participant U as User
    participant G as QC list import page
    participant C as ConfigurationService
    participant T as TableService
    participant B as EventBus

    U->>G: read folder/file/text
    G->>C: create detached draft
    C-->>G: DataFrame draft
    U->>G: filter/sort/derive/delete in draft
    U->>G: choose mode + conflict policy
    G->>C: preview_subject_import()
    C-->>G: impact counts or error
    G->>C: import_subjects(expected revision)
    C->>T: atomic CSV replacement
    T-->>C: new SHA-256 revision
    C->>B: SUBJECTS_CHANGED after success
```

导入草稿不是权威数据。只有明确点击“写入质控总名单”并通过冲突预览后，`easyqc_all.csv` 才会改变。

## 8. 表格视图数据流

`TableViewService` 保存源 DataFrame 的私有副本。用户操作产生不可变 `TableViewState`：

- `ColumnViewState`：顺序、隐藏、宽度、固定列；
- `FilterExpression`：分组条件与 AND/OR；
- `SortRule`：有优先级的多列排序；
- 分页大小、密度和修订。

应用状态后返回的 `TableViewResult` 只保存源位置数组、源总数和匹配总数。GUI 按页调用 `get_window()` 获取有限行，不把整个 DataFrame 复制进 Qt model。

固定列与普通列是两个协调的 `QTableView` 展示区；它们共享行窗口、选中状态和纵向滚动，横向滚动只作用于普通列区。`easyqcid` 必须位于第一列、可见且固定。

## 9. 模块队列与 QC 会话

```mermaid
sequenceDiagram
    participant G as Qt main window
    participant P as ProjectContextService
    participant F as Module filter
    participant Q as QcWorkflowService
    participant V as CodeExecutor
    participant R as RatingService

    G->>P: create_qc_workflow(snapshot, module, initial ID)
    P->>F: resolve filter against master list
    F-->>P: ordered easyqcid tuple
    P->>Q: copied module + ordered rows + constants
    Q->>V: render/start viewer for current row
    G->>Q: set scores/tags/notes
    G->>Q: save()
    Q->>R: atomic current snapshot write
    R-->>Q: canonical rating path
```

`QcWorkflowService` 持有一个工作副本。未保存状态不会直接修改项目模块；切换记录或关闭窗口时若有草稿，Core/GUI 会拒绝或要求明确放弃。

## 10. 评分持久化与结果重建

评分路径由 `RatingIdentity` 构造，不由 GUI 拼接。保存流程包括：

1. 验证模块、质控员和条目标识；
2. 构造唯一规范路径；
3. 获取项目级跨线程/跨进程写锁；
4. 检查大小写同名和已有正文身份；
5. 写入唯一临时文件，flush + `fsync`；
6. `os.replace` 原子发布；
7. 成功后发布 `RATING_SAVED` 事件。

读取聚合时，`RatingService` 不跟随符号链接，并验证目录深度、目录/文件名/正文身份、schema 版本、重复三元组和大小写冲突。任何错误都保留路径并阻断正式聚合。

`ProjectContextService._prepare_context()` 同时准备两个结果服务：宽表对当前总名单左连接，保留未评分条目；长表先从评分展平表选择身份、分数、标签、备注和时间，再通过 `RatingService.attach_master_columns_to_long()` 与当前总名单内连接。因此用户长表只保留当前名单中的已保存评分，并附加名单字段。结果页切换这两个已准备的服务，分别保留视图状态；CSV 导出使用当前模式的完整筛选结果。

## 11. 事件与刷新

`EventBus` 是进程内、类型化、按订阅顺序分发的总线。主要事件包括：

- `PROJECT_CHANGED`
- `MODULES_CHANGED`
- `SETTINGS_SAVED`
- `SUBJECTS_CHANGED`
- `RATING_SAVED`
- `RATINGS_LOADED`

事件只表示“权威操作成功后发生了变化”，不携带大型 DataFrame。主窗口收到事件后重新准备上下文。事件处理器异常会记录完整错误，并继续通知其他订阅者；它不会 `except: pass`。

## 12. GUI 线程边界

项目装载、结果刷新、Formula 完整数据提交、模块筛选保存和 CSV 导出通过修订感知的后台任务控制器运行。Qt 控件只在 GUI 线程更新。长任务具有 busy 状态，相关按钮被禁用；返回值的修订不再匹配时被视为过期，不应用到当前界面。

这是一种响应性策略，不代表所有 pandas 运算天然常数时间。性能合同与基准见[可靠性、性能与平台](09-reliability-performance-and-platforms.md)。

### 12.1 窗口：不阻塞，页面可拆出

- 编辑类窗口（筛选、排序、列设置、新增列、重命名列、删除行/列、导入的写入列与变化、从模板添加、模块筛选、结果关联、复制项目、调试窗口、正在运行的命令、名单代码模板）都经 `gui_qt/independent_windows.py`：`make_independent()` 设为非模态的普通窗口，并在每次显示（Show 事件，早于原生窗口映射）时清除 Qt 自动设置的 transient parent，窗口管理器因此不会把它固定在主窗口上方；Qt 父对象保留，随所有者删除。打开一律用 `show_window()`，不用 `open()`/`exec()`。
- 保持模态的只有即答即关的问题：`QMessageBox` 确认框、文件与文件夹选择、启动质控时的“尚未填写质控员”（`QtMissingRaterDialog`）。`tests/test_gui_qt/test_detachable_pages.py::test_no_editing_window_is_opened_modally` 扫描 `gui_qt/`，新增 `open()`、`setModal(True)` 或 `exec()` 会失败，例外逐条列在测试里。
- 窗口不再阻塞后，打开期间数据可能变化。表格类窗口在应用时按当前表格重新求值（原有设计），表格被替换时由 `QtTableWorkspace._close_open_dialogs()` 关闭；切换到另一个项目时 `QtMainWindow._close_project_windows()` 关闭只作用于当前项目的窗口（从模板添加、模块筛选、模块名单预览、结果关联）。同一项目的刷新不关闭它们。
- 页面拆出：`gui_qt/detachable_pages.py` 的 `PageDetacher` 把 `workspace_stack` 中某一页（六个导航页和设置页，按导航键标识）移到 `DetachedPageWindow`，原位置放 `DetachedPagePlaceholder`，栈的序号与导航行一一对应不变。页面控件本身移动，状态和对主窗口刷新的响应都保留。导航项右端的按钮由 `NavigationDetachDelegate` 绘制并在 `editorEvent` 中处理（按下即被消费，不改变选中项）；选择已拆出的页（导航、收起后的图标栏、设置按钮）显示占位页并把窗口调到前面。关闭拆出窗口时 `dockRequested` 先取回页面再删除窗口；主窗口关闭时先全部放回。窗口几何保存在 Qt 设置 `detachedPages/<键>/geometry`，是否拆出不保存。
- PySide 注意：窗口设了 `WA_DeleteOnClose` 又在信号里连接捕获自身的 lambda 时，测试中出现过段错误；这类窗口改为绑定方法槽并在 `finished` 里显式 `deleteLater()`。

## 13. 界面语言与翻译

- 源码里的界面文字和报错用中文写，显示时由 `gui_qt/i18n.py` 的 `LanguageController` 按当前语言翻译；`core/`、`models/`、`utils/` 不依赖 Qt，也不知道界面语言，照常抛出中文报错。
- 没有选过语言时跟随系统语言（系统首选语言是中文就用中文，否则英文），不写入设置；用户切换一次后保存在 Qt 设置 `ui/language`，以后不再跟随系统。判断逻辑在 `utils/ui_language.py`（只用 QtCore，没有 Qt 时看 `LANGUAGE`/`LC_ALL`/`LC_MESSAGES`/`LANG`），界面与命令行共用。
- 命令行 `easyqc.py` 的帮助、用法提示和启动报错用同一语言（`CLI_TEXT` 中英两表；英文下 EasyQC 的报错经 `translate_source` 翻译）。`--version` 不读设置。终端里同时出现的 `INFO - …` 等行是日志的回显，与日志文件一样保留记录时的原文。
- 翻译来源三类：`MESSAGES`（按键取的界面文字）、`SOURCE_TRANSLATIONS` 与 `_SOURCE_PATTERNS`（已有界面文字）、`gui_qt/i18n_sources.py`（代码里拼出来的报错与状态文字）。后者的正则必须匹配整条文字；组名 `msg_*` 表示里面是另一条消息、会继续翻译，`*_list` 表示用“、”连接的名字、英文里改成“, ”，其余组是用户数据，原样保留。规则按固定文字从多到少排列，较长的消息先于同前缀的短消息。
- 列表分隔符用 `list_separator()`（中文“、”、英文“, ”），不要在界面代码里写死“、”。
- 命令输出面板只翻译 EasyQC 自己写的 `WARN` 行；程序输出和记录的上下文是数据，原样显示；日志文件保留原文。
- 回归测试 `tests/test_gui_qt/test_english_text_coverage.py` 读取 `core/ models/ utils/ gui_qt/` 与 `easyqc.py` 的源码，检查每条中文文字在英文模式下翻译后不含中文字符或全角标点；新增一条中文报错而没有翻译，测试会列出文件和行号。不检查的只有文档字符串、日志调用（日志只写文件）、双语表中的中文一半，以及测试里 `EXEMPT` 逐条写明原因的几项（输入用的分隔符、中英两路代码里的中文一路等）。`tests/test_gui_qt/test_qt_product_shell.py` 另外在英文模式下打开七个页面、QC 窗口和相关对话框，检查实际显示的文字。

## 14. 权威与派生数据表

| 数据 | 权威位置 | 是否可重建 | 主要写入者 |
|---|---|---|---|
| 项目登记 | 应用状态根的 `projects.json` | 否 | `ProjectService` |
| 项目设置 | `settings_<project>.json` | 部分模块映射可从模块文件同步 | `ProjectService` |
| 项目模块 | `modules/<uuid>.json` | settings 中有一致映射，但目录为严格读取来源 | `ModuleRepository` / `ProjectService` |
| 总名单 | `Table/easyqc_all.csv` | 否，除非有外部原始来源 | `TableService` |
| 当前评分 | `RatingFiles/.../*.json` | 否 | `RatingService` |
| 结果长表/宽表 | 运行时投影；可分别导出 CSV | 是 | `RatingService` + `ProjectContextService` + `TableExportService` |
| 表格视图状态 | 内存 | 是 | `TableViewService` |
| Formula 文本 | 不保存 | 不需要 | 仅对话框草稿 |
| 日志 | 平台用户日志目录或 `EASYQC_LOG_DIR` | 否 | `utils.logger` |

## 15. 失败行为与架构限制

- Core 发现合同错误时抛出具体异常；GUI 显示错误，不使用空结果替代失败。
- 本地文件锁防止同一项目并发写入，但不是网络文件系统上的分布式一致性协议。
- `projects.json` 与模板使用同一应用状态根：源码默认在检出目录，冻结包默认在按版本隔离的用户数据目录，`EASYQC_DATA_ROOT` 可显式覆盖。两个源码检出默认不会共享它们。
- settings 和 rating 只读 schema v3；没有运行时双格式兼容层。
- flat layout 简单稳定，但不能当作普通 PyPI 包导入。
- `SessionState` 保留部分历史命名和内存缓冲角色；当前 Qt 主路径的权威装配是 `ProjectContextService`。

## 16. 相关文档

- 产品取舍：[架构决策](../architecture-decisions.md)
- 文件和 schema：[安装与项目管理](04-installation-and-project-management.md)
- 表格合同：[名单与表格工作区](05-qc-list-and-table-workspace.md)
- 评分安全：[评分、复查与结果](08-qc-rating-review-and-results.md)
