# 自定义函数、Python 计算与灵活筛选设计

Status: 方向已定并实现：正则函数、自定义函数（Python）、“新增列 › Python”（总名单、导入临时表、结果表）（2026-11-18）；
函数库卡片与内置函数备注、公式筛选条件、公式排序、导入合并增强（2026-11-20）。

## 1. 背景

质控总名单的“筛选”和“新增列”能覆盖常见需求，但研究中的长尾需求不够灵活：

1. 高级公式只有一组固定函数，很多文本处理、统计需求写不出来；
2. 跨行计算（每个被试的第一次扫描、站点内离群值）无法表达；
3. 研究者常用的处理步骤只能在外部算好再导入。

## 2. 决策过程（2026-11-17 至 11-18）

| 版本 | 做法 | 结果 |
|---|---|---|
| 第一版 | “表格命令”= 像质控模块一样配置的外部脚本（输入 CSV → 脚本 → 输出 CSV → 合约校验 → 写回），侧栏有独立页面 | 实现后用户认为太重，已删除 |
| 第二版 | “表格命令”= 保存下来的公式，在设置中管理，工具栏“表格命令 ▾”套用；另有独立的 Python 窗口 | 理解偏差：用户要的不是另一套机制，已删除 |
| **定稿** | **表格命令 = 高级公式里的函数，允许用户用 Python 自己添加（自定义函数）；Python 也放在“新增列”里，用于总名单、导入临时表和结果表** | 已实现 |

用户确认的选择：

1. 自定义函数用 **Python** 编写；
2. **逐行**和**整列**两种计算方式都支持；
3. 函数**本机所有项目通用**（安装级，不随项目保存），在“设置 › 函数库”中管理；
   内置函数和自定义函数用同一种卡片展示：内置函数的名字和代码不能改，**只能写备注**；
   自定义函数的卡片可以定义名字、备注和代码；运算符和条件函数（IF、IFS、IFERROR、ISBLANK、COALESCE、BLANK）是语法的一部分，不能改；
4. Python 入口放在**“新增列”窗口的 Python 页签**，三张表一致；
5. **脚本式**运行：每次从当前表格重新执行整段代码，记录的代码能复现结果；
6. 导入临时表上**可以增删行、删列、改列名**；
7. 结果表上 Python 算出的列**只用于查看和导出**，结果刷新后需重新运行。

## 3. 正则函数（内置）

| 函数 | 说明 | 示例 |
|---|---|---|
| `REGEXMATCH(text, pattern)` | 是否匹配（任意位置） | `REGEXMATCH([easyqcid], "_rest\d+$")` |
| `REGEXEXTRACT(text, pattern, [group])` | 返回匹配文本；有分组时默认第 1 组，`group` 可指定（0 为整段） | `REGEXEXTRACT([easyqcid], "^([A-Z]+)\d+")` |
| `REGEXREPLACE(text, pattern, replacement)` | 替换全部匹配，替换文本可用 `\1` | `REGEXREPLACE([filename], "\.nii(\.gz)?$", "")` |

Python `re` 语法；`(?i)` 忽略大小写；正则无效时整条公式报错；`REGEXEXTRACT` 未匹配时该行报错，可用 `IFERROR` 处理。

## 4. 自定义函数

### 4.1 写法

在“设置 › 函数库”新建一个函数卡片，写一个 Python 函数。函数名必须是大写字母、数字、下划线（如 `SITE`、`ZSCORE_BY`），
不能与内置函数或 `AND/OR/NOT/TRUE/FALSE` 重名。卡片上的“名称”和代码里的 `def` 名称双向同步，两者不一致时不能保存；
参数从 `def` 读取。说明优先用卡片上的**备注**，没有备注时用文档字符串第一段。
可以有小写名称的辅助函数和 `import`。函数里可直接使用 `re`、`math`、`np`、`pd`。

```python
def SITE(text):
    """从 easyqcid 开头取站点字母"""
    m = re.match(r"^([A-Z]+)", text)
    if m is None:
        raise ValueError("没有站点字母")
    return m.group(1)
```

公式中：`IFERROR(SITE([easyqcid]), "未知")`。

### 4.2 两种计算方式

| 方式 | 调用 | 空值 | 出错 |
|---|---|---|---|
| 逐行（默认） | 每行调用一次，参数是普通 Python 值 | 任一参数为空的行直接返回空，不调用函数 | 只标记这一行，可用 `IFERROR` |
| 整列（勾选“按整列计算”） | 调用一次，列参数是 `pandas.Series`，字面量参数保持普通值；返回同长度的一列或单个值 | 由函数自己处理 | 整条公式报错 |

```python
def ZSCORE_BY(value, group):
    """组内 z 分数"""
    g = value.groupby(group)
    return (value - g.transform("mean")) / g.transform("std")
```

返回值可以是文本、数字、真假、日期；其他类型（列表、字典等）报错。结果类型自动推断（全为整数 → 整数列，
有小数 → 小数列，全为真假 → 真假列，全为文本 → 文本列）。参数个数：必填参数、带默认值的可选参数、`*args`（最多 16 个）。

### 4.3 存储与加载

- 安装目录下 `custom_functions.json`：
  `{"schema_version": 1, "functions": [{"name", "mode", "source", "note"?}], "builtin_notes": {"VALUE": "…"}}`。
  `note` 是自定义函数的备注（最长 1000 字）；`builtin_notes` 是内置函数的备注，只接受内置函数名，空备注即删除。
- 导出只包含自定义函数（及其备注），不包含内置函数的备注。
- 启动时加载并安装到公式引擎；某个函数加载失败（语法错误、依赖缺失、名称与代码不符）只跳过它，
  在设置页列表中以 ⚠ 标出并显示原因；整个文件损坏时不安装任何函数并报告。
- 保存、删除、导入后立即生效；已打开的新增列窗口在下次打开时看到新函数。
- 导入/导出：导出为同样格式的 JSON 文件发给同事；导入时校验每个函数，同名函数可选择替换或跳过。
- 用自定义函数生成的列保存的是值；函数删除后这些列不受影响，但公式不能再用它。

### 4.4 界面

- **设置 › 函数库**：顶部搜索（函数名、用法、说明、备注）、类别筛选、“新建函数 ▾”（空白逐行/整列函数，
  示例 TONUMBER、CONTAINS_ANY、ZSCORE_BY）、“更多 ▾”（导入、导出）。下面按类别分组列出卡片
  （自定义、文本、数值、统计、路径、条件与空值），收起时显示名称、内置/自定义、逐行/整列、⚠ 不可用、签名和说明（及备注）；
  同一时间只展开一张：
  - 内置函数卡片：说明、示例、备注编辑框（保存备注 / 清除备注）；名称和计算方式只读。
  - 自定义函数卡片：名称、“按整列计算”、备注、代码；实时检查（只做静态检查，不执行代码）并显示
    “公式中写作 SITE(text) · 逐行”；**试算**（用 Python 字面量写参数，整列方式用列表代表一列）；删除、取消、保存。
- **新增列 › 高级公式**：函数下拉框末尾列出自定义函数（标“自定义”），显示签名、说明；内置函数有备注时在说明下显示“备注：…”。

### 4.5 安全

代码在 EasyQC 进程内运行，有本机 Python 的完整权限。设置页和 Python 页签都有提示。
这是给写代码的人自己用的便利功能，不是沙箱；导入别人分享的函数前应先看代码。

## 5. 新增列 › Python

### 5.1 用法

“新增列”窗口的页签依次为“快捷模板 | 高级公式 | Python | 编组 | 评分者分配”（编组、评分者分配只在支持的表格出现）；快捷模板和高级公式共用同一条“当前公式”。Python 页签在总名单、导入临时表、结果表三处都有。
写一段代码，`Ctrl+Enter` 运行：

- 变量：`df`（当前表格的副本）、`pd`、`np`、`re`、`math`、`const`（项目常量）、所有自定义函数（按名称）；
- 下方显示 `print` 输出、最后一个表达式的值和错误（回溯只保留用户代码）；可以停止；
- **每次运行都从当前表格重新开始**（不保留上次的变量），所以记录的代码就是产生结果的代码；
- 运行后显示变化（新增列 / 修改列及处数 / 删除列 / 行数变化），预览区显示前 20 行的变化列；
- 改了代码就必须重新运行才能应用；最近 30 段代码保存在“历史代码”中。

### 5.2 三张表的规则

| 表格 | 允许 | 不允许 | 应用后 |
|---|---|---|---|
| 质控总名单 | 增加列、修改已有列；行顺序可变（按 easyqcid 对齐） | 增删行、删除列、修改 easyqcid、修改评分结果列（只读） | 写入总名单（检查运行后名单未被改过），修改已有列前确认；工作日志记一条“Python 命令”，含变化和代码 |
| 导入临时表 | 任意增删行列、改列名 | `df` 不再是表格 | 替换临时表（检查临时表未变）；记为一个临时区步骤（含代码），并入主表时写进日志 |
| 质控结果表 | 增加列 | 修改已有列、增删行 | 只加到结果视图（宽表），可筛选、排序、导出；不写评分文件或总名单；结果刷新后清除并提示重新运行 |

### 5.3 取舍

| 问题 | 决定 |
|---|---|
| 进程内还是子进程 | 进程内，后台线程运行；极少数能让解释器崩溃的代码会让 EasyQC 退出 |
| 停止 | 用户代码的行与行之间检查；单个耗时很长的 pandas 调用要等它结束 |
| 自定义函数能否停止 | 不能单独停止；死循环的自定义函数会让该次预览一直等待 |
| 输出大小 | 输出和返回值各截断到 10 万字符 |
| 总名单 `df` 是否含评分结果 | 含（只读），和公式能引用的列一致 |
| 总名单上的 Python 能否删行、删列 | 不能（2026-11-20 确认）：删行用筛选后删除，删列手动操作，保证这类改动都经过界面确认 |

## 6. 公式条件与公式排序

### 6.1 公式条件（已实现 2026-11-20）

- 筛选条件的“列”下拉框末尾有“用公式筛选…”；选中后不再选判断方式，整行变成一个公式输入框，
  写法与高级公式相同（可使用内置函数和自定义函数），结果为真的行保留。可与点选条件在同一组或不同组混用。
- 存储：`FilterCondition(column="", operator="formula", value=公式文本)`。出现公式条件时
  筛选的 `schema_version` 为 2，否则仍为 1；版本 1 的数据里出现公式条件视为损坏。
- 计算：整张表计算一次并缓存（按公式文本和函数库版本，最多 16 条）。
  - 结果为空视为不匹配；
  - 任何一行出错都阻止应用，列出出错行数和最多 3 个例子（easyqcid：原因），提示用 `IFERROR`；
  - 结果不是真假（例如只写了 `[fd_mean]`）时报错；
  - 停用的公式条件只检查语法和列是否存在。
- 依赖列：表格刷新、模块筛选取列、项目克隆检查、结果关联检查都把公式里引用的列算作筛选用到的列；
  表格刷新后公式引用的列不存在时，这条条件被去掉（与普通条件相同）。
- 工具栏条件标签直接显示公式文本。
- 质控模块的 `qc_filter` 可保存公式条件。保存的公式用到自定义函数时先确认：
  自定义函数只在本机函数库里，换电脑或函数被删改后名单可能无法计算或结果不同。

### 6.2 取舍

| 问题 | 决定 |
|---|---|
| 公式条件是否允许空结果 | 允许，视为不匹配 |
| 出错行是否跳过 | 不跳过，整条筛选报错并列出例子，避免悄悄漏掉行 |
| 模块筛选能否用自定义函数 | 能，但保存前提醒依赖本机函数库 |

### 6.3 公式排序（已实现 2026-11-20）

- 排序窗口每一行的“列”下拉框末尾有“用公式排序…”；选中后在旁边写公式，按公式结果排序。
  可与按列排序混用并调整优先级，例如先按 `ABS([fd_mean] - 0.3)` 升序，再按 `site`。
  只影响当前视图，不改表格。
- 存储：`SortRule(column="", ascending, formula=公式文本)`；视图状态 JSON 中该规则多一个 `formula` 字段。
- 计算：整张表计算一次并缓存（与公式条件相同）。空结果排在最后；任何一行出错都不应用并列出例子；
  结果类型不一致（例如有的行是文本、有的行是数字）时报错，提示用 `TEXT` 或 `VALUE` 统一；同一个公式不能用两次。
- 每张表除了每列一条，还可以有最多 8 条公式排序；所有列都用过后，“添加排序”直接添加公式排序。
- 状态栏的排序摘要显示公式文本；表格刷新后公式引用的列不存在时，这条排序被去掉。
- 重命名列时，视图中公式条件和公式排序里的 `[旧列名]` 一并改为新列名（字符串里的文字不改）。

## 7. 导入合并增强（已实现 2026-11-20）

### 7.1 原来的导入页

能从文件夹、文件或直接输入读取；临时表上可以筛选、排序、新增列（公式或 Python）、改列名、删行、删列；
写入方式有按 easyqcid 合并列（保留已有值 / 用导入值更新）、追加行（去除重复 / 用导入行替换）、替换名单。
不足：导入表必须先有一列叫 `easyqcid`；编号必须完全一致（只差大小写会在写入时报冲突）；合并时没匹配上的行一定加为新条目；
写入前看不到会改哪些值；不想写的列只能先删掉。

### 7.2 决定与实现

| 项 | 做法 |
|---|---|
| 匹配列 | 写入区“匹配列”下拉框：导入表的任意一列对应 easyqcid，写入时这一列的值作为 easyqcid；有 `easyqcid` 列时默认选它，没有时必须先选 |
| 匹配规则 | “忽略首尾空格”“忽略大小写”，默认都勾选；匹配上的行沿用总名单里原来的写法。去前缀、补零等不单独做选项：先用新增列的公式生成标准编号列，再选为匹配列 |
| 匹配预览 | 可点的标签：匹配 / 新条目 / 编号重复 / 编号为空，点一个预览只显示这些行，再点一次显示全部；“只在名单里 N”的提示列出前 30 个编号；重复和空编号标黄 |
| 写入的列 | “写入的列：全部 N 列”按钮打开勾选列表，不勾的列不写入，不用先删列；匹配列默认不写入（可以勾选），导入表里另外的 `easyqcid` 列不写入 |
| 没匹配上的行 | 仅“按 easyqcid 合并列”时出现：作为新条目加入（默认，与原来一致）/ 忽略 |
| 写入前看变化 | 选“用导入值更新”或“用导入行替换”时：确认窗口列出每列改动几处和一个例子（编号：旧值 → 新值）；“查看会改动的值…”打开全部变化的表格（最多显示 2,000 处） |
| 工作日志 | 并入记录多写匹配列和规则、没写入的未匹配行数、选择的写入列、每列更新了几处已有值 |

### 7.3 取舍

| 问题 | 决定 |
|---|---|
| 没匹配上的行的默认处理 | 作为新条目加入，保持原来的行为 |
| 重复编号、空编号 | 不自动处理，标出来并能一键筛出，写入时照常校验报错 |
| 值是否相同 | 按值比较而不是按类型：`1` 和 `1.0` 相同，两边都为空相同 |

## 8. 放弃或推迟

| 想法 | 处理 |
|---|---|
| 外部脚本表格命令、列来源记录 `provenance.json` | 第一版实现后删除 |
| 保存公式的“表格命令库”、独立 Python 窗口 | 第二版实现后删除 |
| 内置命令库（分组统计、组内离群等） | 不再单独做：用自定义函数（整列）或 Python 页签 |
| 活公式列（自动重算） | 推迟：重新打开新增列、勾选“覆盖同名列”重算 |

## 9. 实现情况（2026-11-18）

**正则函数**：`models/formula_function.py`、`core/formula_engine.py`（`_regex`）；测试 `tests/test_core/test_formula_regex.py`。

**自定义函数**：

- `core/custom_functions.py`：静态检查 `outline_custom_function`、编译 `compile_custom_function`、
  进程内注册表 `custom_function_registry`、结果类型推断。
- `core/formula_parser.py`（接受已安装的自定义函数名）、`core/formula_engine.py`（`_custom`：逐行/整列；
  `function_catalog()` 末尾附加自定义函数）。
- `core/template_service.py`：`custom_function_entries` / `load_custom_functions` / `activate_custom_functions` /
  `save_custom_function` / `delete_custom_function` / `export_custom_functions` / `read_custom_function_file` /
  `import_custom_functions`；`core/app_services.py` 启动时加载。
- 备注：`CustomFunction.note`、`CustomFunctionRegistry.builtin_note()`；`template_service.builtin_function_notes` /
  `set_builtin_function_note`；注册表 `version` 在每次安装时递增，用于公式条件缓存。
- 界面：`gui_qt/custom_function_panel.py`（函数库卡片：`CustomFunctionPanel`、`FunctionCard`）、
  `gui_qt/cross_project_settings_page.py`（“函数库”标签）、`gui_qt/formula_editor.py`（函数下拉框、内置函数备注）、
  `gui_qt/theme.py`（`QFrame#functionCard` 样式）。
- 测试：`tests/test_core/test_custom_functions.py`、`tests/test_gui_qt/test_custom_function_panel.py`。

**新增列 › Python**：

- `core/python_table_session.py`：`run_python_script`、`PythonTableRules`（master / draft / results）、变化统计、对齐、停止。
- `core/configuration_service.py`：`python_session_source`、`apply_python_changes`（校验、版本检查、写入、日志）；
  `core/project_context_service.py`：`python_master_source`（总名单 + 只读评分列）；
  `core/journal_service.py`：标签 `python.run`；临时区多行步骤保留换行；
  `core/table_view_service.py`：`source_frame()`。
- 界面：`gui_qt/python_column_page.py`（页签）、`gui_qt/derived_column_dialog.py`（接入与应用）、
  `gui_qt/table_workspace.py`（`python_tab_factory`）、`gui_qt/main_window.py`（总名单与结果表）、
  `gui_qt/qc_list_import_page.py`（临时表）、`gui_qt/qc_results_page.py`（结果视图中的 Python 列）。
- 测试：`tests/test_core/test_python_table_session.py`、`tests/test_core/test_configuration_journal.py`、
  `tests/test_gui_qt/test_python_column_page.py`、`tests/test_gui_qt/test_qt_product_shell.py`。

**公式条件**（2026-11-20）：

- `models/table_view_state.py`：`FORMULA_FILTER_OPERATOR`、`FILTER_EXPRESSION_FORMULA_SCHEMA_VERSION`、
  `filter_expression_uses_formula`，读写时的版本规则。
- `core/table_view_service.py`：`_formula_mask`（计算、缓存、报错）、`filter_condition_columns`、
  `filter_expression_columns`、`filter_expression_custom_functions`；`core/module_filter.py`、
  `core/project_clone_service.py`、`core/configuration_service.py` 用公式引用的列。
- 界面：`gui_qt/filter_condition_row.py`（“用公式筛选…”、公式输入框、条件描述）、`gui_qt/table_workspace.py`
  （条件标签、刷新时保留条件）、`gui_qt/project_config_workspace.py`（自定义函数提醒）、`gui_qt/i18n.py`（英文）。
- 测试：`tests/test_models/test_table_view_state.py`、`tests/test_core/test_table_view_service.py`、
  `tests/test_core/test_module_filter.py`、`tests/test_gui_qt/test_filter_panel.py`、
  `tests/test_gui_qt/test_qt_table_workspace.py`、`tests/test_gui_qt/test_qt_project_config_workspace.py`。

**公式排序**（2026-11-20）：

- `models/table_view_state.py`：`SortRule.formula` / `is_formula` / `label`、`rename_formula_column`（重命名列时改写公式引用）。
- `core/table_view_service.py`：`_evaluate_formula`（公式条件和公式排序共用）、`_sort_formula_values`（缓存、类型检查）、
  `sort_rule_columns`；排序时公式结果和列一起参与多键排序。
- 界面：`gui_qt/sort_panel.py`（“用公式排序…”、公式输入框）、`gui_qt/sort_dialog.py`（重复检查只针对列）、
  `gui_qt/table_workspace.py`（状态栏摘要、刷新时保留规则）、`gui_qt/i18n.py`。
- 测试：`tests/test_models/test_table_view_state.py`、`tests/test_core/test_table_view_service.py`、
  `tests/test_gui_qt/test_sort_dialog.py`、`tests/test_gui_qt/test_qt_table_workspace.py`。

**导入合并增强**（2026-11-20）：

- `core/subject_import.py`：`ImportMatchOptions`、`match_import`（匹配分类）、`prepare_import`（生成写入的表）、
  `import_changes`（会改动的已有值）。
- `core/configuration_service.py`：`import_subjects` / `preview_subject_import` 接受 `options`；
  `preview_subject_import_changes`；`SubjectImportSummary.ignored_rows` / `written_columns`；
  `core/journal_service.py`：`record_import` 记录匹配、写入列和更新处数。
- 界面：`gui_qt/qc_list_import_page.py`（匹配列、规则、标签、写入列、没匹配上的行、确认文字）、
  `gui_qt/import_match_dialogs.py`（写入的列、会改动的值）、`gui_qt/theme.py`（标签样式）、`gui_qt/i18n.py`。
- 测试：`tests/test_core/test_subject_import.py`、`tests/test_gui_qt/test_qt_qc_list_import_page.py`。
