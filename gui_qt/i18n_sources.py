"""English for Chinese messages that are built in code and shown in the UI.

Most of these are errors raised in ``core/``, ``models/`` and ``utils/`` and
shown in a window as they are; the rest are status texts built in ``gui_qt/``.
``tests/test_gui_qt/test_english_text_coverage.py`` lists any message that
is missing here.

``EXACT`` maps a whole Chinese text to English. ``PATTERNS`` handle texts
with values in them. Each is written like the f-string that builds the
message: the Chinese template must match the whole text, ``{name}`` stands
for any value, and the same names fill the English template (``{{`` and
``}}`` are literal braces). Group-name conventions:

* ``msg_*`` holds another message (usually a nested error) and is itself
  translated;
* ``*_list`` holds names joined with the Chinese list separator "、", which
  becomes ", ";
* ``*_seps`` holds Shell separators quoted as 「;」、「换行」.

Other groups are user data (column names, paths, values) and are kept as
they are. ``gui_qt/i18n.py`` tries the patterns from the most to the least
fixed text, so a general one never takes a text that a more specific one
describes; the order here does not matter. Comments name the files that
build each text.
"""

from __future__ import annotations

EXACT: dict[str, str] = {
    # found by the audit of 2026-12-26
    '这一条还没有评分，没有保存。要跳过这一条，请点“下一个”': 'This item is not rated yet, so it was not saved. To skip it, click “Next”.',
    '不能覆盖项目自己的表格文件，请换一个文件名或文件夹': 'This is a table file of the project itself and cannot be replaced; choose another name or folder',
    '文件里有空字节，像是没有编码标记的 UTF-16；请另存为 UTF-8 编码': 'The file contains null bytes, so it looks like UTF-16 without a byte order mark; save it as UTF-8',
    '项目或模块文件正在读写，请稍候': 'Project or module files are being read or written. Please wait.',
    '新增列正在保存，请稍候': 'The new column is being saved. Please wait.',
    '表格正在导出，请稍候，或先取消导出': 'The table is being exported. Please wait, or cancel the export first.',
    # core/result_column_service.py, core/configuration_service.py,
    # core/project_context_service.py: columns added to the results table
    '新增的列已经变了，请重新打开窗口': 'The added columns have changed; open the window again',
    '未打开项目': 'No project is open',
    '没有可以保存的列': 'There is no column to keep',
    '筛选出的行已经变了，请重新打开窗口': 'The filtered rows have changed; open the window again',
    '不知道这些行是按什么条件筛选的，请重新筛选后再试': 'It is not known which filter chose these rows; filter again and retry',
    '这一列还是以前的值，请先重新运行': 'This column still has earlier values; run it again first',
    '别人刚刚改过结果表里的列，请再试一次': 'Somebody has just changed the columns of the results table; try again',
    # gui_qt/derived_column_dialog.py, gui_qt/qc_results_page.py
    '只在结果表': 'Results table only',
    '写进总名单': 'Write to master list',
    '存到': 'Keep in',
    '存现在的值，以后评分改了也不变': 'Keeps the present values; later ratings do not change them',
    '评分改了以后，点一下重新运行': 'After ratings change, run it again with one click',
    '评分改了会自动重算': 'Follows the ratings by itself',
    '修改列': 'Change column',
    '保存修改': 'Save changes',
    '管理新增列…': 'Manage added columns…',
    # core/project_context_service.py: shown after the result links left out
    '可以在质控总名单或质控结果的“结果关联”里修改这些关联，或取消勾选': 'You can change these links, or untick them, under “Result associations” in the Master QC list or QC results',
    # core/configuration_service.py, gui_qt/derived_column_dialog.py
    '不能把评分者分配写进 easyqcid': 'The rater assignment cannot be written into easyqcid',
    # core/python_table_session.py
    '只有行数不变的表格才能只计算筛选出的行': 'Only a table whose rows stay the same can compute just the filtered rows',
    # core/row_scope.py
    '没有筛选时不能指定要计算的行': 'Rows to compute cannot be given when there is no filter',
    # core/row_scope.py
    '要计算的行必须是 easyqcid 列表': 'The rows to compute must be a list of easyqcid values',
    # core/row_scope.py
    '要计算的行里有空的 easyqcid': 'The rows to compute include a blank easyqcid',
    # core/row_scope.py
    '没有要计算的行': 'There are no rows to compute',
    # core/row_scope.py
    '表格缺少 easyqcid 列，不能只计算筛选出的行': 'The table has no easyqcid column, so it cannot compute just the filtered rows',
    # core/row_scope.py
    '筛选出的行都已不在表格中（可能已被删除）；请重新筛选后再试': 'None of the filtered rows is in the table any more (they may have been deleted); filter again and retry',
    # core/row_scope.py
    '计算结果的行数与要计算的行数不一致': 'The result has a different number of rows from the rows computed',
    # core/row_scope.py
    '原有列的行数与表格不一致': 'The existing column has a different number of rows from the table',
    # core/row_scope.py
    '表格必须是 DataFrame': 'The table must be a DataFrame',
    # gui_qt/qc_row_context_menu.py
    '调试命令': 'Debug commands',
    # core/assignment.py, core/configuration_service.py
    '评分者名单不能为空': 'The rater list cannot be empty',
    # core/code_executor.py
    '命令不能为空': 'The command cannot be empty',
    # core/code_executor.py
    '没有填写用来运行脚本的程序': 'The program that runs the script is not filled in',
    # core/code_executor.py
    '脚本是空的': 'The script is empty',
    # core/code_executor.py
    '命令包含未闭合的双引号': 'The command has an unclosed double quote',
    # core/configuration_service.py
    '导入草稿必须是 pandas DataFrame': 'The import draft must be a pandas DataFrame',
    # core/configuration_service.py
    '这个文本文件里有制表符，像是一张表；请把扩展名改成 .tsv，或另存为 CSV': 'This text file contains a tab, so it looks like a table; rename it to .tsv or save it as CSV',
    # core/configuration_service.py
    '导入数据为空': 'The imported data is empty',
    # core/configuration_service.py
    '导入数据包含空白字段名': 'The imported data has a blank field name',
    # core/configuration_service.py
    '导入数据包含重复字段名': 'The imported data has duplicate field names',
    # core/configuration_service.py
    '文件夹匹配请求必须是 FolderMatchRequest': 'The folder match request must be a FolderMatchRequest',
    # core/configuration_service.py
    '没有找到符合条件的匹配项': 'No matching items were found',
    # core/configuration_service.py
    '质控名单必须是 pandas DataFrame': 'The QC list must be a pandas DataFrame',
    # core/configuration_service.py
    '质控名单包含重复字段': 'The QC list has duplicate fields',
    # core/configuration_service.py
    '质控名单缺少 easyqcid': 'The QC list has no easyqcid column',
    # core/configuration_service.py
    '质控名单包含空白 easyqcid': 'The QC list has a blank easyqcid',
    # core/configuration_service.py
    'Python 写回内容必须是表格': 'Python write-back content must be a table',
    # core/configuration_service.py
    '没有需要写入的列变化': 'There are no column changes to write',
    # core/configuration_service.py
    '删除名单行必须提供 easyqcid 元组': 'Deleting list rows needs a tuple of easyqcid values',
    # core/configuration_service.py
    '删除名单行必须提供非空 easyqcid': 'Deleting list rows needs non-empty easyqcid values',
    # core/configuration_service.py
    '删除名单行包含重复 easyqcid': 'The rows to delete contain duplicate easyqcid values',
    # core/configuration_service.py
    '删除名单列必须提供列名元组': 'Deleting list columns needs a tuple of column names',
    # core/configuration_service.py
    '删除名单列必须提供非空列名': 'Deleting list columns needs non-empty column names',
    # core/configuration_service.py
    '删除名单列包含重复列名': 'The columns to delete contain duplicate names',
    # core/configuration_service.py
    '质控前名单不能删除 easyqcid': 'The easyqcid column of the master QC list cannot be deleted',
    # core/configuration_service.py, gui_qt/formula_templates.py
    '列名必须是文本': 'Column names must be text',
    # core/configuration_service.py
    '质控前名单不能重命名 easyqcid': 'The easyqcid column of the master QC list cannot be renamed',
    # core/configuration_service.py, core/table_transform.py
    '新增列请求必须是 DerivedColumnFormula': 'The new-column request must be a DerivedColumnFormula',
    # core/configuration_service.py
    '聚合结果帧必须是表格': 'The aggregated result must be a table',
    # core/configuration_service.py
    '聚合结果帧缺少 easyqcid': 'The aggregated result has no easyqcid column',
    # core/configuration_service.py
    '聚合结果帧包含重复 easyqcid': 'The aggregated result has duplicate easyqcid values',
    # core/configuration_service.py
    '质控前名单为空，无法分配评分者': 'The master QC list is empty; raters cannot be assigned',
    # core/configuration_service.py
    '质控总名单在运行后已被修改（例如其他窗口或其他电脑的操作）；请重新运行 Python 代码后再应用': 'The master QC list was changed after the code ran (for example from another window or computer); run the Python code again before applying it',
    # core/custom_functions.py
    '自定义函数': 'Custom function',
    # core/custom_functions.py
    '自定义函数代码必须是文本': 'Custom function code must be text',
    # core/custom_functions.py
    '自定义函数代码不能为空': 'Custom function code cannot be empty',
    # core/custom_functions.py
    '没有找到函数：需要一个用大写字母命名的 def，例如 def SITE(text):': 'No function found: write one def with an upper-case name, for example def SITE(text):',
    # core/custom_functions.py
    '不支持 async def': 'async def is not supported',
    # core/custom_functions.py
    '不支持没有默认值的仅限关键字参数': 'Keyword-only parameters without a default value are not supported',
    # core/custom_functions.py
    '不支持 **kwargs 参数': '**kwargs parameters are not supported',
    # core/custom_functions.py
    '备注必须是文本': 'The note must be text',
    # core/custom_functions.py
    '只能安装 CustomFunction': 'Only CustomFunction objects can be installed',
    # core/expression_parser.py
    '只允许调用白名单函数': 'Only allowed functions can be called',
    # core/formula_engine.py
    '至少需要一个错误序列': 'At least one error series is needed',
    # core/formula_engine.py
    'REGEXEXTRACT 未匹配': 'REGEXEXTRACT found no match',
    # core/formula_engine.py
    'SPLITPART 段序号超出范围': 'SPLITPART part number is out of range',
    # core/formula_engine.py
    '公式结果必须是 Series': 'The formula result must be a Series',
    # core/formula_engine.py
    '公式错误必须是 Series': 'The formula errors must be a Series',
    # core/formula_engine.py
    '公式结果与错误索引不一致': 'The formula result and its errors have different indexes',
    # core/formula_engine.py
    '错误示例数量必须是 1 到 10 的整数': 'The number of error examples must be an integer from 1 to 10',
    # core/formula_engine.py
    '公式来源必须是 DataFrame': 'The formula source must be a DataFrame',
    # core/formula_engine.py
    '公式必须是文本或 ParsedFormula': 'The formula must be text or a ParsedFormula',
    # core/formula_engine.py
    '函数 RANDOM 的参数 seed 不能大于 4294967295': 'The seed argument of RANDOM cannot be greater than 4294967295',
    # core/formula_engine.py
    '函数 SPLITPART 的参数 index 不能为零': 'The index argument of SPLITPART cannot be zero',
    # core/formula_engine.py
    '函数 IFS 的参数必须是 条件/值 成对再加一个默认值': 'IFS needs condition/value pairs followed by one default value',
    # core/formula_engine.py
    'IFS 条件需要布尔值': 'IFS conditions must be true or false',
    # core/formula_parser.py, models/derived_formula.py, gui_qt/formula_editor.py
    '公式必须是文本': 'The formula must be text',
    # core/journal_service.py
    '这条记录已被他人删除，本次修改未保存': 'This entry was deleted by someone else; this change was not saved',
    # core/journal_service.py
    '自动记录不能修改，可以在下面加批注': 'Automatic entries cannot be edited; add a comment below instead',
    '只有自动记录可以加批注，手写记录请直接编辑': 'Only automatic entries take comments; edit a written entry directly',
    '请填写批注内容': 'Enter the comment',
    '这条批注已被他人修改或删除，本次修改未保存': 'Someone else changed or deleted this comment; your change was not saved',
    # core/journal_service.py
    '自动记录不能删除': 'Automatic entries cannot be deleted',
    # core/journal_service.py
    '手写记录不能使用自动记录的类型': 'Written entries cannot use an automatic entry type',
    # core/journal_service.py
    '内容必须是文本': 'The content must be text',
    # core/journal_service.py
    '标题必须是文本': 'The title must be text',
    # core/journal_service.py
    '请填写标题': 'Enter a title',
    # core/journal_service.py
    '关联条目必须是列表': 'Related items must be a list',
    # core/journal_service.py
    '这条记录已被他人修改，本次修改未保存': 'This entry was changed by someone else; this change was not saved',
    # core/journal_service.py
    '项目正被其他程序写入，工作日志暂时无法保存，请稍后再试': 'Another program is writing to the project, so the journal cannot be saved right now; try again shortly',
    # core/project_context_service.py
    '未打开项目,无法按结果派生名单列': 'No project is open, so list columns cannot be derived from results',
    # core/project_context_service.py
    '未打开项目，无法运行 Python': 'No project is open, so Python cannot run',
    # core/project_context_service.py
    '项目数据已刷新(名单或评分已变化),请重开新增列窗口后重试': 'The project data was refreshed (the list or ratings changed); reopen the new-column window and try again',
    # core/project_service.py
    'qcmodule 必须是对象': 'qcmodule must be an object',
    # core/project_service.py
    'constants 必须是对象': 'constants must be an object',
    # core/project_service.py
    '模块名称不能重复': 'Module names must be unique',
    # core/project_service.py
    '项目设置在这次保存开始之后被另一个操作改过，这次没有保存。请再保存一次。': 'The project settings were changed by another operation after this save began, so it was not saved. Save again.',
    # core/project_service.py
    '项目设置必须使用 schema_version 3': 'Project settings must use schema_version 3',
    # core/project_service.py
    '上次保存模块目录没有做完，原来的模块目录留在了备份里:': 'Saving the modules folder did not finish; the original modules folder was left in the backup:',
    # core/project_service.py
    '结构不对：顶层必须是对象，projects 必须是“项目名: 路径”的对象': 'Wrong structure: the top level must be an object, and projects must be an object that maps each project name to its path',
    # core/project_service.py
    # core/project_service.py, core/rating_service.py
    '当前项目未加载': 'No project is loaded',
    # core/python_table_session.py
    '代码为空': 'The code is empty',
    # core/python_table_session.py
    '变量 df 必须仍是 pandas DataFrame': 'The variable df must still be a pandas DataFrame',
    # core/python_table_session.py
    'df 缺少 easyqcid 列；不能删除或改名 easyqcid': 'df has no easyqcid column; easyqcid cannot be deleted or renamed',
    # core/rating_service.py
    '评分长表': 'rating long table',
    # core/rating_service.py
    '保存评分 JSON 需要完整质控模块快照': 'Saving rating JSON needs a complete QC module snapshot',
    # core/rating_service.py
    '评分长表身份值必须是标量': 'Identity values in the rating long table must be single values',
    # core/subject_import.py
    '匹配列不能为空': 'The match column cannot be empty',
    '按名单的其他列匹配只能用于「合并列」写入': 'Matching by other list columns works only when merging columns',
    '质控总名单与编号数量不一致': 'The Master QC list and its IDs do not line up',
    # core/table_transform.py
    '旧 SELECT 筛选只支持单条语句，不支持分号或多语句': 'Legacy SELECT filters support a single statement only; semicolons and multiple statements are not supported',
    # core/table_transform.py
    '旧 SELECT 筛选只支持 SELECT * FROM df 和简单 WHERE 条件': 'Legacy SELECT filters support only SELECT * FROM df with simple WHERE conditions',
    # core/table_transform.py
    '旧 SELECT 筛选只支持 AND 连接的简单比较条件': 'Legacy SELECT filters support only simple comparisons joined with AND',
    # core/table_transform.py
    '新增列起始值只能选择已有列或固定值': 'The starting value of a new column can only be an existing column or a fixed value',
    # core/table_transform.py
    '表格输出': 'table output',
    # core/table_transform.py
    '选择结果': 'selection result',
    # core/table_transform.py
    '派生列名不能为空': 'The derived column name cannot be empty',
    # core/table_transform.py
    '新增列来源必须是表格': 'The new-column source must be a table',
    # core/table_transform.py
    '公式结果与原表行数或顺序不一致': 'The formula result does not match the rows or row order of the table',
    # core/table_transform.py
    '新增列请求必须是 ColumnRecipe': 'The new-column request must be a ColumnRecipe',
    # core/table_transform.py
    '新增列结果与原表行数或顺序不一致': 'The new-column result does not match the rows or row order of the table',
    # core/table_transform.py
    '新列名不能为空': 'The new column name cannot be empty',
    # core/table_transform.py
    '重命名结果': 'rename result',
    # core/table_transform.py
    '删除列结果': 'delete-columns result',
    # core/table_transform.py
    '合并键不能为空': 'The merge key cannot be empty',
    # core/table_transform.py
    '左表': 'left table',
    # core/table_transform.py
    '右表': 'right table',
    # core/table_transform.py
    '合并结果': 'merge result',
    # core/table_transform.py
    '聚合结果': 'aggregation result',
    # core/table_transform.py
    '筛选条件必须包含 column 和 operator': 'A filter condition must contain column and operator',
    # core/table_transform.py
    "检测到多对多合并；必须显式声明 relationship='many_to_many'": "A many-to-many merge was detected; declare relationship='many_to_many' explicitly",
    # core/table_transform.py
    '筛选表达式必须返回布尔结果': 'The filter expression must give true or false',
    # core/table_view_service.py
    '顶层筛选': 'Top-level filter',
    # core/table_view_service.py
    '表格工作区输入必须是 pandas DataFrame': 'Table workspace input must be a pandas DataFrame',
    # core/table_view_service.py
    '显示窗口行数必须大于 0': 'The number of displayed rows must be greater than 0',
    # core/table_view_service.py
    '显示列不能重复': 'Displayed columns cannot repeat',
    # core/table_view_service.py
    '列布局必须且只能包含源表的全部列': 'The column layout must contain every column of the source table exactly once',
    # core/table_view_service.py
    '隐藏列不能重复': 'Hidden columns cannot repeat',
    # core/table_view_service.py
    '固定列不能重复': 'Pinned columns cannot repeat',
    # core/table_view_service.py
    '每页行数必须大于 0': 'Rows per page must be greater than 0',
    # core/table_view_service.py
    '所选记录位置已失效，请重新选择': 'The selected record is no longer valid; select it again',
    # core/table_view_service.py
    'QC 行键列不能为空，且必须使用元组': 'QC row key columns cannot be empty and must be a tuple',
    # core/table_view_service.py
    'QC 行键列名必须是非空字符串': 'QC row key column names must be non-empty text',
    # core/table_view_service.py
    'QC 行键列不能重复': 'QC row key columns cannot repeat',
    # core/table_view_service.py
    '表格结果与当前源表不匹配，请重新应用视图': 'The table result does not match the current source table; apply the view again',
    # core/table_view_service.py
    '每个筛选条件必须是 FilterCondition': 'Each filter condition must be a FilterCondition',
    # core/table_view_service.py
    '筛选表达式必须是 FilterExpression': 'The filter expression must be a FilterExpression',
    # core/table_view_service.py
    'easyqcid 必须保持固定': 'easyqcid must stay pinned',
    # core/table_view_service.py
    'easyqcid 不能隐藏': 'easyqcid cannot be hidden',
    # core/table_view_service.py
    '每条排序规则必须是 SortRule': 'Each sort rule must be a SortRule',
    # core/table_view_service.py
    '公式条件只能在完整源表上计算': 'Formula conditions can only be calculated on the complete source table',
    # core/template_service.py
    '自定义函数缺少名称': 'The custom function has no name',
    # core/template_service.py
    '自定义函数必须是对象': 'A custom function must be an object',
    # core/template_service.py
    '没有可导出的自定义函数': 'There are no custom functions to export',
    # models/column_recipe.py
    '固定值必须是文本、数值、布尔值或空值等安全标量': 'A fixed value must be a safe single value such as text, a number, true/false or empty',
    # models/column_recipe.py
    '列名': 'Column name',
    # models/column_recipe.py
    '步骤参数必须是键值映射': 'Step parameters must be a key-value mapping',
    # models/column_recipe.py
    '参数名': 'Parameter name',
    # models/column_recipe.py
    '来源列和起始值只能选择一种': 'Choose either a source column or a starting value, not both',
    # models/column_recipe.py
    '必须设置来源列或起始值': 'Set a source column or a starting value',
    # models/column_recipe.py
    '起始值不能引用尚不存在的当前值': 'The starting value cannot refer to a current value that does not exist yet',
    # models/column_recipe.py
    '转换步骤必须是 RecipeStep': 'Transformation steps must be RecipeStep objects',
    # models/column_recipe.py
    '当前值引用不能携带额外内容': 'A current-value reference cannot carry other content',
    # models/column_recipe.py
    '起始值必须是列或固定值': 'The starting value must be a column or a fixed value',
    # models/derived_formula.py
    '新增列名必须是文本': 'The new column name must be text',
    # models/derived_formula.py
    '新增列名不能包含首尾空格': 'The new column name cannot start or end with spaces',
    # models/folder_match.py
    '匹配项字段名': 'Matched-item field name',
    # models/formula_function.py
    '公式函数名必须是大写 ASCII 文本': 'Formula function names must be upper-case ASCII text',
    # models/qc_row_context.py
    '质控模块名': 'QC module name',
    # models/qc_row_context.py
    '质控模块标签': 'QC module label',
    # models/qc_row_context.py
    '禁用的质控模块菜单项必须说明原因': 'A disabled QC module menu item must give a reason',
    # models/qc_row_context.py
    '评分者': 'Rater',
    # models/qc_row_context.py
    '质控记录时间必须是 datetime 或空值': 'The QC record time must be a datetime or empty',
    # models/qc_row_context.py
    '质控模块菜单必须由 QcModuleMenuEntry 组成': 'The QC module menu must consist of QcModuleMenuEntry items',
    # models/qc_row_context.py
    '质控记录菜单必须由 QcRecordMenuEntry 组成': 'The QC record menu must consist of QcRecordMenuEntry items',
    # models/qc_row_context.py
    '质控记录与右键行 easyqcid 不一致': 'The QC record does not match the easyqcid of the clicked row',
    # models/qc_row_context.py
    '关联质控模块菜单必须由 QcModuleMenuEntry 组成': 'The associated QC module menu must consist of QcModuleMenuEntry items',
    # models/qc_row_context.py
    '关联质控模块必须有来源 easyqcid 和评分者': 'An associated QC module needs a source easyqcid and a rater',
    # models/qc_row_context.py
    '关联质控记录菜单必须由 QcRecordMenuEntry 组成': 'The associated QC record menu must consist of QcRecordMenuEntry items',
    # models/qc_row_context.py
    '关联质控模块菜单包含重复来源': 'The associated QC module menu has duplicate sources',
    # models/qc_row_context.py
    '关联质控记录菜单包含重复记录': 'The associated QC record menu has duplicate records',
    # models/qc_row_context.py
    '质控模块菜单包含重复模块': 'The QC module menu has duplicate modules',
    # models/qc_row_context.py
    '质控记录菜单包含重复记录': 'The QC record menu has duplicate records',
    # models/subject_table.py
    "受试者表的 'easyqcid' 列为空,无法用作 join key": "The 'easyqcid' column of the subject table is empty and cannot be used as a join key",
    # gui_qt/command_output_panel.py
    '运行中 0': 'Running 0',
    # gui_qt/command_output_panel.py
    '等待命令输出': 'Waiting for command output',
    # gui_qt/derived_column_dialog.py
    '新增列预览来源至少需要一个列': 'The new-column preview needs at least one source column',
    # gui_qt/derived_column_dialog.py
    '新增列名不能包含点号(.);点号保留给评分结果列': 'New column names cannot contain a dot (.); dots are reserved for rating result columns',
    # gui_qt/derived_column_dialog.py
    '覆盖确认': 'Confirm overwrite',
    # gui_qt/formula_editor.py
    '公式模板至少需要一个可用列': 'Formula templates need at least one available column',
    # gui_qt/formula_editor.py
    '公式编辑器至少需要一个可用列': 'The formula editor needs at least one available column',
    # gui_qt/formula_editor.py
    '公式编辑器不能接收重复列名': 'The formula editor cannot take duplicate column names',
    # gui_qt/formula_templates.py
    '固定值必须是文本、数值、布尔值或空值': 'A fixed value must be text, a number, true/false or empty',
    # gui_qt/formula_templates.py
    '列名不能为空': 'The column name cannot be empty',
    # gui_qt/formula_templates.py
    '列名不能包含换行': 'The column name cannot contain a line break',
    # gui_qt/formula_templates.py
    '连接分隔文本必须是文本': 'The join separator must be text',
    # gui_qt/formula_templates.py
    '分隔符必须是文本': 'The separator must be text',
    # gui_qt/formula_templates.py
    '分隔符不能为空': 'The separator cannot be empty',
    # gui_qt/formula_templates.py
    '提取位置必须是 before 或 after': 'The extraction position must be before or after',
    # gui_qt/formula_templates.py
    '条件比较符无效': 'Invalid comparison operator',
    # gui_qt/formula_templates.py
    '数值运算符无效': 'Invalid arithmetic operator',
    # gui_qt/formula_templates.py
    '固定数值必须是有限整数或小数': 'A fixed number must be a finite integer or decimal',
    # gui_qt/formula_templates.py
    '文本清理方式无效': 'Invalid text clean-up method',
    # gui_qt/main_window.py
    '设置': 'Settings',
    # gui_qt/main_window.py
    '有质控窗口未关闭（未保存草稿或筛选正在进行），已保留；请先保存或关闭它再切换项目。': 'A QC window is still open (unsaved draft or a filter in progress) and was kept; save or close it before switching projects.',
    # gui_qt/main_window.py
    '该条目不在所选模块质控名单中': "This item is not in the selected module's QC list",
    # gui_qt/project_config_workspace.py
    '从模板添加': 'Add from template',
    # gui_qt/project_config_workspace.py
    '质控名单预览仍在加载或已失效': 'The QC list preview is still loading or is out of date',
    # gui_qt/project_config_workspace.py
    '项目复制任务返回了无效快照': 'The project copy task returned an invalid snapshot',
    # gui_qt/qc_list_import_page.py
    '新增列任务没有返回导入草稿': 'The new-column task returned no import draft',
    # gui_qt/qc_list_import_page.py
    '导入草稿已变化，请重新生成新增列': 'The import draft has changed; create the new column again',
    # gui_qt/qc_list_import_page.py
    '导入草稿已变化，请重新运行 Python 代码': 'The import draft has changed; run the Python code again',
    # gui_qt/qc_list_import_page.py
    '删除导入草稿行需要筛选表达式': 'Deleting import-draft rows needs a filter expression',
    # gui_qt/qc_list_import_page.py
    '当前没有可删除的导入草稿行': 'There are no import-draft rows to delete',
    # gui_qt/qc_list_import_page.py
    '删除条件没有匹配任何导入草稿行': 'The delete condition matched no import-draft rows',
    # gui_qt/qc_list_import_page.py
    '当前没有可删除的导入草稿列': 'There are no import-draft columns to delete',
    # gui_qt/qc_list_import_page.py
    '粘贴的文本': 'Pasted text',
    # gui_qt/qc_results_page.py
    '结果在运行后已刷新，请重新运行后再添加': 'The results were refreshed after the run; run again before adding',
    # gui_qt/startup_screen.py
    'EasyQC 启动时没有可用屏幕': 'No screen is available to start EasyQC',
    # gui_qt/startup_screen.py
    'EasyQC 启动屏幕没有有效的可用区域': 'The EasyQC start screen has no usable screen area',
    # core/list_generator.py, core/configuration_service.py (QC list code)
    '软件名和版本都要填写': 'Enter both the program and its version',
    '软件版本必须是由 name 和 version 组成的列表': 'Software versions must be a list of name and version pairs',
    '模板名称不能为空': 'The template name cannot be empty',
    '代码模板列表必须是数组': 'The code template list must be an array',
    '命令没有输出任何内容': 'The command printed nothing',
    '命令只输出了字段名，没有任何值': 'The command printed only the column name and no values',
    '代码必须是文本': 'The code must be text',
    '模板名称和说明必须是文本': 'The template name and description must be text',
    '代码为空，不能存为模板': 'The code is empty and cannot be saved as a template',
    '代码模板必须是对象': 'A code template must be an object',
    '代码运行完成，但 df 是空表': 'The code finished, but df is an empty table',
    '变量 df 必须是 pandas DataFrame（例如 df = pd.DataFrame({...})）': 'The variable df must be a pandas DataFrame (for example df = pd.DataFrame({...}))',
    # gui_qt/main_window.py
    '请先保存或放弃当前模块修改，再刷新项目': (
        'Save or discard the module changes before refreshing the project.'
    ),
    # core/rating_service.py
    '评分文件扫描失败': 'Rating scan failed',
    # core/rating_service.py
    '评分路径不在 RatingFiles 目录里': 'The rating path is outside RatingFiles',
    # core/rating_service.py
    '目录里的模块或评分者与文件名不一致': 'The module or rater in the folder names differs from the one in the file name',
    # core/rating_service.py
    'JSON 内容里的模块、评分者、easyqcid 与目录和文件名不一致': 'The module, rater and easyqcid in the JSON differ from the folder names and the file name',
    # gui_qt/main_window.py
    '项目内容已经更新，各页已刷新。带未保存修改的质控窗口原样保留，它用的还是更新前的内容：保存或放弃修改后，请重新打开质控。': "The project's contents were updated and the pages are refreshed. QC windows with unsaved changes were kept as they were and still work on the contents as they were before the update: save or discard those changes, then open QC again.",
    # core/project_service.py
    '项目设置在这次保存开始之前被改过（可能是在 EasyQC 之外编辑的，或另一个窗口保存的），这次没有保存。请先点“刷新项目”，再保存。': 'The project settings were changed before this save began (perhaps edited outside EasyQC, or saved by another window), so nothing was saved this time. Click "Refresh project" first, then save again.',
    # core/project_service.py
    '项目的模块目录在这次保存开始之前被改过（可能是在 EasyQC 之外添加、删除或改动了模块文件），这次没有保存。请先点“刷新项目”，再保存。': "The project's modules folder was changed before this save began (perhaps module files were added, removed or changed outside EasyQC), so nothing was saved this time. Click \"Refresh project\" first, then save again.",
    # core/project_context_service.py
    '名单里必须有 easyqcid 这一列。': 'The list must have an easyqcid column.',
    # core/rating_service.py
    '目标文件夹与所请求的模块和评分者对不上': 'The target folder does not match the requested module and rater',
    # core/rating_service.py
    '评分文件夹的归属索引不认这个评分身份': "The rating folder's ownership index does not cover this rating identity",
    # core/rating_service.py
    '现有评分文件的内容声明的是另一个评分身份': 'The existing rating file declares another identity',
    # gui_qt/result_association_dialog.py
    '不区分（一个目标行只对一个来源）': 'No discriminator (one source per target row)',
    # gui_qt/result_association_dialog.py
    '区分列': 'Discriminator column',
    # gui_qt/result_association_dialog.py
    '新列名后缀': 'Output name suffix',
    # gui_qt/result_association_dialog.py
    '；共对上 {sources} 个来源行，新列名将生成 {columns} 列': '; {sources} source rows matched in all, giving {columns} new columns',
    # gui_qt/result_association_dialog.py
    '；{count} 行对上的来源行在区分列上重复，不能应用：同一个目标行对上的来源行，区分列的值要互不相同': '; the source rows of {count} target rows repeat a discriminator value, so it cannot be applied: source rows matched to one target row must differ in the discriminator column',
    # gui_qt/result_association_dialog.py
    '选了区分列的，一个目标行可以对上几个来源，新列名加后缀区分。': 'With a discriminator column, a target row can take several sources; a suffix on the new column names tells them apart.',
    # gui_qt/result_association_dialog.py: how a rule lines up (2026-12-20)
    '先用筛选选出来源组和目标组，再用一对或几对“来源列 = 目标列”对接，勾选要带到目标行的列。一个来源可以对多个目标；一个目标行对上几个来源时，再选一个区分列把它们分开，每个来源一组新列。行不会对上自己。关联列显示来源的原值，只读、实时更新，不复制也不修改评分。': 'Pick the source group and the target group with filters, join them by one or more “source column = target column” pairs, and tick the columns to bring to the target rows. One source can feed several targets; when a target row matches several sources, pick a discriminator column to tell them apart, and each source gets its own new columns. A row never matches itself. Linked columns show the source’s own values, read-only and live; ratings are never copied or changed.',
    '；一对一，不需要区分列': '; one-to-one, no discriminator column needed',
    '；一对多：{sources} 个来源各对上多个目标行（最多 {most} 个），不需要区分列': '; one-to-many (source rows feeding several target rows: {sources}, up to {most} each), no discriminator column needed',
    '；{count} 个来源行的区分列为空，没有带过去': '; {count} source rows have a blank discriminator column and were left out',
    '；{count} 行对上多个来源（最多 {most} 个），这样不能应用：选一个区分列把它们分开，或用来源筛选只留一个': '; {count} rows match several sources (up to {most}), so it cannot be applied like this: pick a discriminator column to tell them apart, or keep only one with the source filter',
    '。注意：{index} 按现在的数据排序，以后来源里多出新的区分值时，同一列可能换成别的来源；用 {value} 更稳妥': '. Note: {index} follows the values there are now; when a new discriminator value appears among the sources later, a column may move to another source; {value} is steadier',
    '没有哪一列能单独把这些来源分开：可以勾选两列，或收紧来源筛选': 'No single column tells these sources apart: tick two columns, or narrow the source filter',
    '点一列用来区分：': 'Click a column to tell them apart: ',
    '（{count} 组新列）': ' ({count} column groups)',
    '现在每个目标行只对上一个来源，用不着区分列。': 'Every target row now takes one source, so the discriminator column is not needed. ',
    '不用区分列': 'Use no discriminator column',
    '（新列名就不带后缀）': ' (new column names then have no suffix)',
    '将生成：': 'Will make: ',
    ' 等 {count} 列': ', {count} columns in all',
    # gui_qt/result_association_dialog.py
    '{value} 写所有区分列的值（按顺序用 _ 连接），{value:column} 写其中一列的值，{index} 写排序后的第几个（从 1 起）；后缀留空时用 _{value}': '{value} writes the values of all the discriminator columns (joined by _ in their order), {value:column} the value of one of them, {index} the position in sorted order (from 1); a blank suffix means _{value}',
    # errors of core/, models/ and gui_qt/ (2026-12-23: both languages)
    '项目内容在保存关联之前变了，请刷新后再保存': 'The project changed before the links were saved; refresh and save again',
    '模块名重复': 'Module name already exists',
    '模块名不能为空': 'Module name cannot be empty',
    '名单在保存模块筛选之前变了，请重新筛选': 'The list changed before the module filter was saved; filter again',
    '这个文件不是模块文件': 'This is not a module file',
    '质控总名单有重复的列': 'The Master QC list has duplicate columns',
    '项目内容已经更新，请刷新项目后再试': 'The project has been updated; refresh it and try again',
    '请先点“刷新项目”，再保存。': 'Choose “Refresh project” first, then save again.',
    '模块文件不见了': 'Module files are missing',
    '设置里还留着一份，要恢复吗？选“否”就从项目里去掉它们。两种选择都不动评分。': 'The settings still have a copy. Restore them? “No” takes them off the project. Ratings are not touched either way.',
    '找不到这条质控记录，请刷新结果后再试': 'This QC record was not found; refresh the results and try again',
    '质控模块没有查看器命令': 'The QC module has no viewer command',
    '查看器命令是空的': 'The viewer command is empty',
    '质控名单里没有条目': 'The QC list has no entries',
    '质控名单没有 easyqcid 列': 'The QC list has no easyqcid column',
    '质控窗口已关闭': 'The QC window is closed',
    '没有填写质控员，质控窗口是只读的': 'No rater is entered; the QC window is read-only',
    '评分还没有保存，不能切换条目': 'The rating is not saved; the entry cannot be changed',
    '评分文件的 scores 格式不对': 'scores in the rating file is not in the right format',
    '评分文件的格式不对': 'The rating file is not in the right format',
    '评分文件的 schema_version 不是 3': 'schema_version in the rating file is not 3',
    '评分文件没有 easyqcid': 'The rating file has no easyqcid',
    '另一个 EasyQC 正在写这个项目的评分，请稍后再试': 'Another EasyQC is writing ratings of this project; try again in a moment',
    '保存位置的文件夹不存在': 'The folder to save in does not exist',
    '保存位置是一个文件夹，请填文件名': 'The place to save is a folder; enter a file name',
    '新列名后缀里有不认识的占位符，只能用 {value}、{value:column} 和 {index}': 'The output name suffix has an unknown placeholder; only {value}, {value:column} and {index} can be used',
    '新列名后缀的 {value:…} 里没有写列名': '{value:…} in the output name suffix names no column',
    '新列名后缀不能同时写 {value} 和 {index}': 'The output name suffix cannot hold both {value} and {index}',
    '新列名后缀里不能有空格或点': 'The output name suffix cannot contain a space or a dot',
    '新列名后缀里要有 {value} 或 {index}，否则几个来源会得到同一个列名': 'The output name suffix must hold {value} or {index}; without them several sources would get the same column name',
    '选了区分列才能写新列名后缀': 'The output name suffix needs a discriminator column',
    'easyqcid 不能作区分列': 'easyqcid cannot be the discriminator column',
    'EasyQC 可以照常使用，但日志文件写不了，出错时没有记录可查。': 'EasyQC works as usual, but the log file cannot be written, so errors leave no record.',
}

PATTERNS: tuple[tuple[str, str], ...] = (
    ('正则表达式“{pattern}”可能让程序长时间卡住，已拒绝执行：{msg_detail}', 'The regular expression “{pattern}” could make the program freeze, so it was not run: {msg_detail}'),
    ('函数 ROUND 的参数 digits 必须在 -{limit} 到 {limit2} 之间', 'The digits of ROUND must be between -{limit} and {limit2}'),
    ('关联“{name}”：区分列有 {values} 种取值，会生成 {count} 列，超过上限 {limit} 列。请换一列取值较少的列来区分', 'Association “{name}”: the column that tells rows apart has {values} different values and would make {count} columns, more than the limit of {limit}. Choose a column with fewer values'),
    ('表头有 {names} 列，数据却有 {cells} 列；请补全表头或删去多余的分隔符', 'The header has {names} columns but the rows have {cells}; complete the header or remove the extra separators'),
    ('评分文件缺少 {key}', 'The rating file has no {key}'),
    ('评分文件的 {key} 必须是对象', '{key} in the rating file must be an object'),
    ('评分文件的 {key} 必须是文本', '{key} in the rating file must be text'),
    # core/code_executor.py
    ('无法拆分参数：{detail}', 'The arguments cannot be split: {detail}'),
    # core/code_executor.py
    ('EasyQC 警告：直接执行按字面参数传递 Shell 分隔符 {shown_seps}；该命令不会被拆分成多条执行（保存时的警告已确认过此写法）', 'EasyQC warning: direct execution passes the Shell separators {shown_seps} as literal arguments; the command is not split into several commands (this was confirmed when the warning was shown on saving)'),
    # core/command_values.py
    ('值 {value} 里有换行，不能放进 MATLAB 的字符串', 'The value {value} contains a line break and cannot be put into a MATLAB string'),
    ('值 {value} 里有 {mark}，不能放进 r"(…)" 字符串；请用普通的引号', 'The value {value} contains {mark} and cannot be put into an r"(…)" string; use ordinary quotation marks'),
    ('值 {value} 里有引号或换行，不能放进 r"…" 字符串；请去掉引号前的 r', 'The value {value} contains a quotation mark or a line break and cannot be put into an r"…" string; remove the r before the quotation mark'),
    # core/configuration_service.py
    ('质控名单普通列名不能包含点号「.」：评分结果列使用 模块.评分者.字段 命名，同名列会在结果合并时冲突: {dotted}', 'QC list column names cannot contain a dot ".": rating result columns are named module.rater.field, and a column with such a name would clash when results are merged: {dotted}'),
    # core/rating_service.py
    ('重复的评分身份(easyqcid/module/rater),F-RAT-3 不变量被破坏: {offenders}', 'Duplicate rating identity (easyqcid/module/rater); invariant F-RAT-3 is broken: {offenders}'),
    # models/folder_match.py
    ('{msg_label}必须是有效字段名（只能包含字母、数字和下划线，不能以数字开头，也不能是 Python 关键字）', '{msg_label} must be a valid field name (letters, digits and underscores only; it cannot start with a digit or be a Python keyword)'),
    # core/python_table_session.py
    ('这里不能增加或删除行，也不能修改 easyqcid （原有 {count} 行，df 现在 {count2} 行）', 'Rows cannot be added or removed here, and easyqcid cannot be changed (originally {count} rows, df now has {count2})'),
    # gui_qt/derived_column_dialog.py
    ('将用当前数据(含最新已保存评分)重新计算并覆盖列“{name}”的现有值;该操作不可撤销。继续?', 'The existing values of column "{name}" will be recalculated from the current data (including the latest saved ratings) and overwritten. This cannot be undone. Continue?'),
    # core/python_table_session.py
    ('这里不能删除或改名已有列：{items_list}（删除列请用工具栏“删除列”，改名请用“重命名列”）', 'Existing columns cannot be deleted or renamed here: {items_list} (use "Delete columns" or "Rename column" on the toolbar)'),
    # core/formula_engine.py
    ('函数 REGEXEXTRACT 的参数 group 超出分组数量（共 {groups} 组）', 'The group argument of REGEXEXTRACT is greater than the number of groups ({groups})'),
    # core/rating_service.py
    ('重复的评分身份(easyqcid/module_name/rater): {offenders}', 'Duplicate rating identity (easyqcid/module_name/rater): {offenders}'),
    # core/configuration_service.py
    ('列名不能包含点号「.」（与评分结果列 模块.评分者.字段 命名冲突）: {new_name}', 'Column names cannot contain a dot "." (it clashes with rating result columns named module.rater.field): {new_name}'),
    # core/configuration_service.py
    ('列名不能包含点号「.」（与评分结果列 模块.评分者.字段 命名冲突）: {column}', 'Column names cannot contain a dot "." (it clashes with rating result columns named module.rater.field): {column}'),
    # core/shorthand_filter.py
    ("derive 表达式必须含 '='(格式: 新列名 = 表达式): {der}", "A derive expression must contain '=' (format: new_column = expression): {der}"),
    # core/shorthand_filter.py
    ("rename 表达式必须含 '->'(格式: 旧名 -> 新名): {pair}", "A rename expression must contain '->' (format: old_name -> new_name): {pair}"),
    # gui_qt/qc_list_import_page.py
    ('将从当前导入草稿删除 {count} 个列：{names_list}。\n现有评分记录不会被删除。是否继续？', 'Delete {count} columns from the current import draft: {names_list}.\nExisting rating records will be retained. Continue?'),
    # core/journal_service.py
    ('工作日志由更新版本的 EasyQC 创建（版本 {version}），请升级后再打开', 'The journal was created by a newer version of EasyQC (version {version}); update EasyQC to open it'),
    # core/project_service.py
    ('目录 {output_dir} 不是合法项目路径（缺少 settings_*.json）', 'Folder {output_dir} is not a valid project (no settings_*.json)'),
    # core/rating_service.py
    ('质控名单列与评分结果列同名，无法合并（请移除名单中的点号列）: {overlapping}', 'QC list columns have the same names as rating result columns and cannot be merged (remove the columns with dots from the list): {overlapping}'),
    # core/table_view_service.py
    ("筛选组 '{group_id}' 的条件 #{value} 必须是 FilterCondition", "Condition #{value} of filter group '{group_id}' must be a FilterCondition"),
    # core/configuration_service.py
    ('列已存在: {column_name}(如需以当前评分重新计算并覆盖,请勾选覆盖同名列)', 'Column already exists: {column_name} (to recompute it from the current ratings and overwrite it, tick "Overwrite column of the same name")'),
    # core/configuration_service.py
    ('质控名单包含 case-only easyqcid 冲突: {sorted}', 'The QC list has easyqcid values that differ only in letter case: {sorted}'),
    # core/rating_service.py
    ('Master QC list 包含重复 easyqcid: {offenders}', 'The master QC list has duplicate easyqcid values: {offenders}'),
    # models/subject_table.py
    ('受试者表包含 case-only easyqcid 冲突: {sorted}', 'The subject table has easyqcid values that differ only in letter case: {sorted}'),
    # core/project_service.py
    ('项目目录必须包含唯一的 settings_*.json: {output_dir}', 'The project folder must contain exactly one settings_*.json: {output_dir}'),
    # core/configuration_service.py
    ('结果派生列名不能包含点号(.): {column_name};点号保留给评分结果列', 'Derived result column names cannot contain a dot (.): {column_name}; dots are reserved for rating result columns'),
    # core/custom_functions.py
    ('只能有一个大写名称的函数（找到 {names_list}）；辅助函数请用小写名称', 'Only one function may have an upper-case name (found {names_list}); give helper functions lower-case names'),
    # core/table_view_service.py
    ("筛选组 '{group_id}' 的条件 #{value} 缺少 condition_id", "Condition #{value} of filter group '{group_id}' has no condition_id"),
    # core/journal_service.py
    ('工作日志{msg_label}的 auto 必须是 true 或 false', 'The auto field of journal {msg_label} must be true or false'),
    # core/project_service.py
    ('项目设置必须使用 schema_version 3: {settings_path}', 'Project settings must use schema_version 3: {settings_path}'),
    # core/journal_service.py
    ('工作日志文件已损坏，未做任何修改: {path}（第 {lineno} 行: {detail}）', 'The journal file is damaged and was not changed: {path} (line {lineno}: {detail})'),
    # models/subject_table.py
    ("受试者表缺少必需列 'easyqcid';现有列: {list}", "The subject table has no required column 'easyqcid'; existing columns: {list}"),
    # models/subject_table.py
    ('受试者表第 {row} 行 easyqcid 必须是字符串: {value}', 'Row {row} of the subject table: easyqcid must be a string: {value}'),
    # gui_qt/qc_list_import_page.py
    ('将使用导入草稿替换现有质控总名单（{count} 行 → {count2} 行）。', 'The import draft will replace the current master QC list ({count} rows → {count2} rows).'),
    # core/formula_engine.py
    ('函数 REGEXREPLACE 的替换文本无效: {msg_exc}', 'Invalid replacement text in REGEXREPLACE: {msg_exc}'),
    # core/python_table_session.py
    ('新列名不能包含点号(.)；点号保留给评分结果列: {items_list}', 'New column names cannot contain a dot (.); dots are reserved for rating result columns: {items_list}'),
    # core/python_table_session.py
    ('不能增加或删除行（原有 {count} 行，df 现在 {count2} 行）', 'Rows cannot be added or removed (originally {count} rows, df now has {count2})'),
    # core/table_view_service.py
    ('QC 行键 {joined} 在源表中不唯一，无法安全打开 QC', 'QC row key {joined} is not unique in the source table, so QC cannot be opened safely'),
    # core/table_view_service.py
    ('{msg_label} 的组合方式必须是 all 或 any，收到: {value}', '{msg_label}: the combination must be all or any, got: {value}'),
    # core/rating_service.py
    ('Master QC list 包含重复列名: {duplicates}', 'The master QC list has duplicate column names: {duplicates}'),
    # core/table_view_service.py
    ("列 '{name}' 需要 true/false，收到: {value}", "Column '{name}' needs true/false, got: {value}"),
    # models/subject_table.py
    ('受试者表第 {row} 行 easyqcid 不合法: {value}', 'Row {row} of the subject table: invalid easyqcid: {value}'),
    # gui_qt/derived_column_dialog.py
    ('列已存在: {name}(勾选“覆盖同名列”可重新计算)', 'Column already exists: {name} (tick "Overwrite column of the same name" to recalculate it)'),
    # core/configuration_service.py
    ('请先修改结果关联 {name}；缺少关联列 {sorted}，重名列 {sorted2}', 'Edit the result association {name} first; missing association columns {sorted}, clashing columns {sorted2}'),
    # core/formula_engine.py
    ('自定义函数 {name} 返回了 {count} 个值，表格有 {count2} 行', 'Custom function {name} returned {count} values; the table has {count2} rows'),
    # core/journal_service.py
    ('工作日志文件缺少 entries 列表: {path}', 'The journal file has no entries list: {path}'),
    # core/table_view_service.py
    ("{id_column} '{identity}' 在源表中不唯一，无法安全打开 QC", "{id_column} '{identity}' is not unique in the source table, so QC cannot be opened safely"),
    # core/table_view_service.py
    ("{id_column} '{duplicate}' 在源表中不唯一，无法安全打开 QC", "{id_column} '{duplicate}' is not unique in the source table, so QC cannot be opened safely"),
    # core/table_view_service.py
    ('筛选组 #{value} 必须是 FilterGroup', 'Filter group #{value} must be a FilterGroup'),
    # core/table_view_service.py
    ('筛选组 #{value} 的 group_id 不能为空', 'The group_id of filter group #{value} cannot be empty'),
    # core/code_executor.py: before the next two, whose {detail} would take it in
    ('{msg_failure}\n“设置 › 环境变量”改了：{names_list}', '{msg_failure}\nChanged under “Settings › Environment variables”: {names_list}'),
    # core/code_executor.py
    ('查看器启动后立即退出: {command_label} (exit={returncode})', 'The viewer exited right after starting: {command_label} (exit={returncode})'),
    # core/code_executor.py: with the viewer's own error output (kept as is)
    ('查看器启动后立即退出: {command_label} (exit={returncode}): {detail}', 'The viewer exited right after starting: {command_label} (exit={returncode}): {detail}'),
    # gui_qt/qc_list_import_page.py
    ('新名单里没有这些模块要用的列：{modules}', 'The new list lacks columns that these modules use: {modules}'),
    # core/formula_engine.py
    ('自定义函数 {name} 必须返回一列，不能返回表格', 'Custom function {name} must return one column, not a table'),
    # core/formula_engine.py
    ('自定义函数 {name} 返回了 {count} 行，表格有 {count2} 行', 'Custom function {name} returned {count} rows; the table has {count2} rows'),
    # core/formula_engine.py
    ('自定义函数 {name} 返回的序列要与输入的列一一对应（索引相同）', 'Custom function {name} must return a series that lines up with the input columns one to one (the same index)'),
    # core/formula_parser.py
    ('数字太大：{value}', 'Number too large: {value}'),
    # core/project_service.py
    ('schema-v3 项目缺少模块目录: {root}', 'The schema-v3 project has no modules folder: {root}'),
    # core/project_service.py
    ('请先关闭所有 EasyQC 窗口，再把其中一个备份目录改名为 {name}', 'Close all EasyQC windows first, then rename one of the backup folders to {name}'),
    # core/project_service.py
    ('请先关闭所有 EasyQC 窗口，再把 {backup} 改名为 {name}', 'Close all EasyQC windows first, then rename {backup} to {name}'),
    # core/project_service.py, core/table_service.py
    ('项目文件夹不在原来的位置：{path}。请在“项目管理”里重新导入，或把文件夹改回去', 'The project folder is no longer where it was: {path}. Re-import it under Project management, or rename the folder back'),
    # core/rating_service.py
    ('这个评分文件在打开之后被改过（可能是在外部编辑，或另一个窗口保存的），这次没有保存：{path}。请关闭并重新打开质控窗口，或先刷新项目。', 'This rating file was changed after it was opened (it may have been edited outside EasyQC, or saved by another window), so it was not saved this time: {path}. Close and reopen the QC window, or refresh the project first.'),
    # core/project_service.py
    ('项目设置写入失败，且模块目录回滚失败: {msg_rollback}', 'Could not write the project settings, and restoring the modules folder also failed: {msg_rollback}'),
    # core/project_service.py
    ('不是合法的 JSON：{msg_detail}', 'not valid JSON: {msg_detail}'),
    # core/project_service.py
    ('项目列表文件 {registry} 被改坏了，读不出来（{msg_reason}），这次没有保存，该文件没有被改。请手工修复它；EasyQC 不会用内存里的项目列表覆盖它。', 'The project list file {registry} is damaged and cannot be read ({msg_reason}); nothing was saved and the file was not changed. Repair it by hand; EasyQC will not overwrite it with the project list it holds in memory.'),
    # core/project_service.py
    ('项目列表文件 {registry} 在 EasyQC 运行期间被外部改过：项目 {names_list} 在文件里的登记和 EasyQC 里的不一样，无法合并。这次操作已撤销，该文件没有被改；请重新打开 EasyQC 后再试。', 'The project list file {registry} was changed outside EasyQC while it was running: project {names_list} is registered differently in the file and in EasyQC, so they cannot be merged. This operation was undone and the file was not changed; reopen EasyQC and try again.'),
    # core/project_service.py
    ('项目列表里没有项目“{name}”。projects.json 可能被手动改过，请到“项目管理”里重新导入。', 'The project list has no project "{name}". projects.json may have been edited by hand; import the project again in "Project management".'),
    # core/assignment.py
    ('分层列 {strata} 存在 {count} 个空值，无法分层分配', 'Stratification column {strata} has {count} empty values; rows cannot be assigned by stratum'),
    # core/configuration_service.py
    ('质控名单包含重复 easyqcid: {duplicates}', 'The QC list has duplicate easyqcid values: {duplicates}'),
    # core/configuration_service.py
    ('质控名单导入方式 {mode} 不支持冲突策略: {conflict_policy}', 'QC list import mode {mode} does not support the conflict policy {conflict_policy}'),
    # core/configuration_service.py
    ('质控名单包含重复 easyqcid: {sorted}', 'The QC list has duplicate easyqcid values: {sorted}'),
    # core/custom_functions.py
    ('{name} 与内置函数或关键字重名，请换一个名称', '{name} has the same name as a built-in function or keyword; choose another name'),
    # core/custom_functions.py
    ('Python 语法错误（第 {lineno} 行）: {detail}', 'Python syntax error (line {lineno}): {detail}'),
    # core/table_transform.py
    ('表格行数 {count} 超过限制 {max_rows}，未生成截断结果', 'The table has {count} rows, more than the limit of {max_rows}; no truncated result was produced'),
    # core/table_transform.py
    ('表格列数 {count} 超过限制 {max_columns}，未生成截断结果', 'The table has {count} columns, more than the limit of {max_columns}; no truncated result was produced'),
    # core/table_view_service.py
    ("列 '{column}' ({value}) 不支持筛选操作符 '{operator}'", "Column '{column}' ({value}) does not support the filter operator '{operator}'"),
    # core/template_service.py
    ('代码中的函数名是 {name}，与保存的名称不一致', 'The function name in the code is {name}, which differs from the saved name'),
    # models/subject_table.py
    ('受试者表包含重复 easyqcid: {duplicates}', 'The subject table has duplicate easyqcid values: {duplicates}'),
    # core/journal_service.py
    ('工作日志{msg_label}的 module 必须是文本', 'The module of journal {msg_label} must be text'),
    ('工作日志{msg_label}的 easyqc 必须是文本', 'The easyqc field of journal {msg_label} must be text'),
    ('工作日志{msg_label}的 comments 必须是批注列表', 'The comments of journal {msg_label} must be a list of comments'),
    # core/table_transform.py
    ('条件 {operator} 不接受 compare_to', 'Condition {operator} does not accept compare_to'),
    # gui_qt/qc_list_import_page.py
    ('{msg_detail}\n现有评分记录不会被删除。是否继续？', '{msg_detail}\nExisting rating records will be retained. Continue?'),
    # core/code_executor.py
    ('命令输出上下文类型无效，命令键: {invalid_contexts}', 'Command output context has an invalid type for command keys: {invalid_contexts}'),
    # core/journal_service.py
    ('工作日志{msg_label}的 ids 必须是文本列表', 'The ids of journal {msg_label} must be a list of text'),
    # core/python_table_session.py
    ('这里只能增加新列，不能修改已有列：{items_list}', 'Only new columns can be added here; existing columns cannot be changed: {items_list}'),
    # core/table_transform.py
    ('不支持的旧 SELECT 条件: {raw_condition}', 'Unsupported legacy SELECT condition: {raw_condition}'),
    # core/table_transform.py
    ('参数 {parameter} 必须选择当前值、列或固定值', 'Parameter {parameter} must be the current value, a column or a fixed value'),
    # core/table_transform.py
    ('条件 {operator} 缺少 compare_to', 'Condition {operator} needs compare_to'),
    # core/table_view_service.py
    ('所选记录的 {id_column} 为空，无法打开 QC', 'The {id_column} of the selected record is empty, so QC cannot be opened'),
    # core/table_view_service.py
    ("筛选列 '{name}' 的区间必须包含两个值", "The range of filter column '{name}' must have two values"),
    # core/table_view_service.py
    ("列 '{name}' 需要日期/时间，收到: {value}", "Column '{name}' needs a date/time, got: {value}"),
    # gui_qt/qc_list_import_page.py
    ('已删除 {count} 个导入草稿列：{names_list}；尚未写入', 'Deleted {count} import-draft columns: {names_list}; not written yet'),
    # core/custom_functions.py
    ('自定义函数代码不能超过 {max_custom_function_source} 个字符', 'Custom function code cannot exceed {max_custom_function_source} characters'),
    # core/formula_engine.py
    ('函数 {function_name} 的参数 {parameter_name} 必须是固定整数', 'The {parameter_name} argument of {function_name} must be a fixed integer'),
    # core/formula_engine.py
    ('函数 {function_name} 的参数 {parameter_name} 必须是固定文本', 'The {parameter_name} argument of {function_name} must be fixed text'),
    # core/journal_service.py
    ('工作日志{msg_label}的 text 必须是文本', 'The text of journal {msg_label} must be text'),
    # core/table_view_service.py
    ("筛选组 '{group_id}' 最多包含 {max_filter_conditions_per_group} 个条件", "Filter group '{group_id}' can contain at most {max_filter_conditions_per_group} conditions"),
    # core/formula_engine.py
    ('函数 {name} 参数数量必须是 {low} 到 {high}', 'Function {name} takes {low} to {high} arguments'),
    # core/cli_service.py
    ('项目不存在: {project_name}; 可用项目: {list_all}', 'Project not found: {project_name}; available projects: {list_all}'),
    # core/cli_service.py
    ('模块不存在: {module_name}; 可用模块: {available_modules}', 'Module not found: {module_name}; available modules: {available_modules}'),
    # core/configuration_service.py
    ('质控前名单行不存在或已变化: {missing}', 'Master QC list rows not found or changed: {missing}'),
    # core/configuration_service.py
    ('质控前名单列不存在或已变化: {missing}', 'Master QC list columns not found or changed: {missing}'),
    # core/configuration_service.py
    ('质控前名单列不存在或已变化: {old_name}', 'Master QC list column not found or changed: {old_name}'),
    # core/journal_service.py
    ('工作日志{msg_label}的 time 无效: {values}', 'Journal {msg_label} has an invalid time: {values}'),
    # core/rating_service.py
    ('{msg_source} easyqcid 必须是标量', '{msg_source}: easyqcid must be a single value'),
    # core/shorthand_filter.py
    ('derive 表达式不完整: {der}', 'Incomplete derive expression: {der}'),
    # core/shorthand_filter.py
    ('rename 表达式不完整: {pair}', 'Incomplete rename expression: {pair}'),
    # core/table_view_service.py
    ("筛选列 '{name}' 的值列表不能为空", "The value list of filter column '{name}' cannot be empty"),
    # core/code_executor.py
    ('命令输出上下文缺少命令键: {missing_contexts}', 'Command output context is missing command keys: {missing_contexts}'),
    # core/configuration_service.py
    ('不支持的质控名单导入方式: {mode}', 'Unsupported QC list import mode: {mode}'),
    # core/formula_engine.py
    ('函数 {function_name} 的参数 {parameter_name} 不能小于 {minimum}', 'The {parameter_name} argument of {function_name} cannot be less than {minimum}'),
    # core/formula_engine.py
    ('函数 {name} 的正则表达式无效: {msg_exc}', 'Invalid regular expression in {name}: {msg_exc}'),
    # core/formula_engine.py
    ('函数 {name} 的正则表达式“{pattern}”可能让程序长时间卡住，已拒绝执行：{msg_detail}。请改写这个正则后再试，例如把重复的字符合并进一个字符类（如把“(a+)+”写成“a+”）、去掉外层的重复，或合并能匹配同样文本的分支。', 'The regular expression “{pattern}” of {name} could make the program freeze, so it was not run: {msg_detail}. Rewrite it and try again, for example by moving repeated characters into one character class (“(a+)+” becomes “a+”), removing the outer repetition, or merging alternatives that match the same text.'),
    # core/formula_engine.py
    ('可无限重复的部分“{part}”的结尾与下一轮的开头能匹配同样的字符（如“{witness}”），同一段文本有很多种切法', 'The endlessly repeated part “{part}” can end with the same character its next round starts with (for example “{witness}”), so one piece of text can be split in many ways'),
    # core/formula_engine.py
    ('可无限重复的部分“{part}”里，“{left}”与紧随其后的“{right}”能匹配同样的字符（如“{witness}”），同一段文本有很多种切法', 'Inside the endlessly repeated part “{part}”, “{left}” and the “{right}” that follows it can match the same character (for example “{witness}”), so one piece of text can be split in many ways'),
    # core/formula_engine.py
    ('可无限重复的部分“{part}”里有两个分支能匹配同样的文本：“{left}”与“{right}”', 'The endlessly repeated part “{part}” has two alternatives that can match the same text: “{left}” and “{right}”'),
    # core/formula_engine.py
    ('无法检查函数 {name} 的正则表达式的结构，已拒绝执行', 'The structure of the regular expression of {name} could not be checked, so it was not run'),
    # core/journal_service.py
    ('工作日志{msg_label}的 tag 无效: {values}', 'Journal {msg_label} has an invalid tag: {values}'),
    # core/table_transform.py
    ('第 {step_number} 步“{operation}”包含未知参数: {unknown}', 'Step {step_number} "{operation}" has unknown parameters: {unknown}'),
    # core/table_transform.py
    ('第 {step_number} 步“{operation}”没有返回逐行结果', 'Step {step_number} "{operation}" did not return one result per row'),
    # core/table_transform.py
    ('第 {step_number} 步“{operation}”有 {invalid_count} 行无法处理', 'Step {step_number} "{operation}" could not process {invalid_count} rows'),
    # core/table_view_service.py
    ("表格缺少 QC 身份列 '{id_column}'", "The table has no QC identity column '{id_column}'"),
    # core/table_view_service.py
    ('源表的 QC 行键列 {column} 为空', 'QC row key column {column} of the source table is empty'),
    # core/table_view_service.py
    ("列 '{name}' 需要数值，收到: {value}", "Column '{name}' needs a number, got: {value}"),
    # gui_qt/derived_column_dialog.py
    (' ｜ 按 {strata} 分层（层内均衡）', ' | stratified by {strata} (balanced within strata)'),
    # gui_qt/derived_column_dialog.py (只计算筛选出的行)
    ('只给这 {n} 行分配评分者；其余 {m} 行留空。', 'Raters are assigned to these {n} rows only; the other {m} rows stay blank.'),
    # gui_qt/derived_column_dialog.py
    ('只重新分配这 {n} 行；其余 {m} 行保留原来的分配，均衡时计入它们已分到的数量。', 'Only these {n} rows are reassigned; the other {m} rows keep their raters, and what they were given counts towards the balance.'),
    # gui_qt/derived_column_dialog.py
    ('预览统计（全部 {count} 行）: {stats} ｜ {rows} 行 × 每条 {per_item} 人 ≈ 每人 {expected} 条{msg_strata_note}', 'Preview stats (all {count} rows): {stats} | {rows} rows × {per_item} raters per row ≈ {expected} rows per rater{msg_strata_note}'),
    # gui_qt/derived_column_dialog.py
    ('预览统计（筛选出的 {count} 行）: {stats} ｜ 筛选出的 {rows} 行 × 每条 {per_item} 人 ≈ 每人 {expected} 条{msg_strata_note}', 'Preview stats ({count} filtered rows): {stats} | {rows} filtered rows × {per_item} raters per row ≈ {expected} rows per rater{msg_strata_note}'),
    # gui_qt/derived_column_dialog.py
    ('预览统计（筛选出的 {count} 行）: {stats} ｜ 连同其余行原来的分配，每人合计 {totals}{msg_strata_note}', 'Preview stats ({count} filtered rows): {stats} | with the other rows\' existing assignments, totals per rater {totals}{msg_strata_note}'),
    # gui_qt/derived_column_dialog.py
    ('将重新分配并覆盖列“{name}”的现有值；该操作不可撤销。继续?', 'Column "{name}" will be reassigned and its existing values overwritten. This cannot be undone. Continue?'),
    # gui_qt/derived_column_dialog.py
    ('将重新分配筛选出的 {count} 行，覆盖列“{name}”在这些行的现有值；其余 {rest} 行保留原来的分配，均衡时计入它们已分到的数量。该操作不可撤销。继续?', 'The {count} filtered rows of column "{name}" will be reassigned and their values overwritten; the other {rest} rows keep their raters, and what they were given counts towards the balance. This cannot be undone. Continue?'),
    # gui_qt/derived_column_dialog.py, core/configuration_service.py
    ('列已存在: {name}(勾选“覆盖同名列”可重新分配)', 'Column already exists: {name} (tick "Overwrite existing column" to reassign it)'),
    # core/assignment.py, core/configuration_service.py, gui_qt/derived_column_dialog.py
    ('每条的评分人数({per_item})不能超过评分者数({count})', 'Raters per row ({per_item}) cannot exceed the number of raters ({count})'),
    # core/assignment.py
    ('每条的评分人数必须 >= 1: {value}', 'Raters per row must be at least 1: {value}'),
    # core/configuration_service.py
    ('每条的评分人数必须为不小于1的整数: {value}', 'Raters per row must be an integer of at least 1: {value}'),
    # core/assignment.py
    ('评分者名字要和模块里的质控员写法一致（1–32 个英文字母、数字或下划线）：{name}', 'Rater names must be written like the module\'s rater (1–32 ASCII letters, digits or underscores): {name}'),
    # core/assignment.py
    ('评分者名字重复（不区分大小写）：{name} 与 {other}', 'Rater names repeat (ignoring case): {name} and {other}'),
    # core/assignment.py
    ('评分者名字“{name}”是“{other}”的一部分：按“包含”筛选前者时，分给后者的条目也会被选出来；请给其中一位换个名字', 'Rater name "{name}" is part of "{other}": filtering with "contains" for the first would also pick the rows given to the second; rename one of them'),
    ('当前筛选没有匹配的行，将对全部 {total} 行计算。', 'The current filter matches no rows; all {total} rows will be computed.'),
    # gui_qt/derived_column_dialog.py
    ('表格当前没有筛选，将对全部 {total} 行计算。', 'The table has no filter; all {total} rows will be computed.'),
    # gui_qt/derived_column_dialog.py
    ('只计算筛选出的 {count} 个 easyqcid（表格中 {rows} 行）', 'Compute only the {count} filtered easyqcids ({rows} rows in the table)'),
    # gui_qt/derived_column_dialog.py
    ('只计算筛选出的 {count} 行', 'Compute only the {count} filtered rows'),
    # gui_qt/derived_column_dialog.py
    ('未勾选：对全部 {total} 行计算，筛选不影响结果。', 'Not ticked: all {total} rows are computed; the filter does not change the result.'),
    # gui_qt/derived_column_dialog.py
    ('筛选出的就是全部 {count} 行，结果与不勾选相同。', 'The filter shows all {count} rows; the result is the same as when not ticked.'),
    # gui_qt/derived_column_dialog.py
    ('df 只含这 {n} 行，均值、排名等整列运算也只在这些行内算；其余 {m} 行的新列留空。', 'df holds only these {n} rows, so whole-column operations such as means and ranks use only them; new columns stay blank in the other {m} rows.'),
    # gui_qt/derived_column_dialog.py
    ('df 只含这 {n} 行，均值、排名等整列运算也只在这些行内算；其余 {m} 行：新增的列留空，修改的列保留原值。', 'df holds only these {n} rows, so whole-column operations such as means and ranks use only them. In the other {m} rows, new columns stay blank and changed columns keep their values.'),
    # gui_qt/derived_column_dialog.py
    ('只重新计算这 {n} 行；其余 {m} 行不计算，保留原值。', 'Only these {n} rows are recomputed; the other {m} rows are not, and keep their values.'),
    # gui_qt/derived_column_dialog.py
    ('只计算这 {n} 行；其余 {m} 行不计算，新列在这些行留空。', 'Only these {n} rows are computed; the other {m} rows are not, and the new column stays blank there.'),
    # gui_qt/derived_column_dialog.py
    ('点「预览结果」对筛选出的 {count} 行计算；结果和逐行错误在单独窗口中查看。', 'Click Preview results to compute the {count} filtered rows; see results and row errors in a separate window.'),
    # gui_qt/derived_column_dialog.py
    ('预览（筛选出的 {count} 行）', 'Preview ({count} filtered rows)'),
    # gui_qt/derived_column_dialog.py
    ('将用当前数据(含最新已保存评分)重新计算筛选出的 {count} 行，覆盖列“{name}”在这些行的现有值；其余 {rest} 行保留原值。该操作不可撤销。继续?', 'Column "{name}" will be recalculated from the current data (including the latest saved ratings) for the {count} filtered rows, and its values in those rows overwritten; the other {rest} rows keep their values. This cannot be undone. Continue?'),
    # gui_qt/derived_column_dialog.py
    ('评分结果列不可覆盖或同名: {name}', 'Rating result columns cannot be overwritten or reused as names: {name}'),
    # gui_qt/sort_dialog.py, gui_qt/table_workspace.py
    ('每一列只能用于一条排序规则：{items_list}', 'Each column can be used in only one sort rule: {items_list}'),
    # core/configuration_service.py
    ('导入目录不存在或不可用: {directory}', 'Import folder not found or not accessible: {directory}'),
    # core/configuration_service.py
    ('质控名单字段与常量冲突: {constant_collisions}', 'QC list fields clash with constants: {constant_collisions}'),
    # core/configuration_service.py
    ('列名与已有列或常量冲突: {new_name}', 'The column name clashes with an existing column or constant: {new_name}'),
    # core/configuration_service.py
    ('关联列与现有结果列重名: {sorted}', 'Association columns clash with existing result columns: {sorted}'),
    # core/formula_engine.py
    ('函数 {function_name} 的参数 {parameter_name} 不能为空', 'The {parameter_name} argument of {function_name} cannot be empty'),
    # core/journal_service.py
    ('工作日志{msg_label}的 id 无效: {values}', 'Journal {msg_label} has an invalid id: {values}'),
    # core/journal_service.py
    ('工作日志文件缺少版本号: {path}', 'The journal file has no version number: {path}'),
    # core/journal_service.py
    ('工作日志包含重复 id: {id}', 'The journal has a duplicate id: {id}'),
    # core/python_table_session.py
    ('评分结果列只读，不能修改：{items_list}', 'Rating result columns are read-only: {items_list}'),
    # core/table_transform.py
    ('第 {step_number} 步不是有效的转换步骤', 'Step {step_number} is not a valid transformation step'),
    # core/table_view_service.py
    ('表格缺少 QC 行键列: {missing}', 'The table has no QC row key columns: {missing}'),
    # core/table_view_service.py
    ("筛选列 '{name}' 的值不能为空", "The value of filter column '{name}' cannot be empty"),
    # core/configuration_service.py
    ('不支持的导入文件格式: {value}', 'Unsupported import file format: {value}'),
    # core/formula_engine.py
    ('函数 {name} 参数数量必须是 {expected}', 'Function {name} takes {expected} arguments'),
    # core/journal_service.py
    ('工作日志文件格式无效: {path}', 'Invalid journal file format: {path}'),
    # core/project_context_service.py
    ('无效的项目数据版本号: {expected_context_revision}', 'Invalid project data revision: {expected_context_revision}'),
    # core/project_service.py
    ('不支持的设置变更事件: {change_event}', 'Unsupported settings change event: {change_event}'),
    # core/project_service.py
    ('不支持的项目变更事件: {event}', 'Unsupported project change event: {event}'),
    # core/project_service.py
    ('项目模块目录包含错误: {msg_errors}', "The project's modules folder has errors: {msg_errors}"),
    # core/rating_service.py
    ('评分长表包含重复列名: {duplicates}', 'The rating long table has duplicate column names: {duplicates}'),
    # core/rating_service.py
    ('{msg_source} easyqcid 为空', '{msg_source}: easyqcid is empty'),
    # core/subject_import.py
    ('未匹配行的处理方式无效：{unmatched}', 'Invalid handling of unmatched rows: {unmatched}'),
    # core/table_transform.py
    ('第 {step_number} 步“{operation}”缺少参数: {missing}', 'Step {step_number} "{operation}" is missing parameters: {missing}'),
    # core/table_transform.py
    ('第 {step_number} 步“{operation}”改变了行索引', 'Step {step_number} "{operation}" changed the row index'),
    # core/table_transform.py
    ('第 {step_number} 步“{operation}”执行失败: {msg_exc}', 'Step {step_number} "{operation}" failed: {msg_exc}'),
    # core/table_transform.py
    ('不支持的表格转换操作: {op_type}', 'Unsupported table transformation: {op_type}'),
    # core/table_view_service.py
    ('筛选条件 ID 重复: {condition_id}', 'Duplicate filter condition ID: {condition_id}'),
    # gui_qt/main_window.py
    ('不支持的质控启动阶段: {phase}', 'Unsupported QC start phase: {phase}'),
    # gui_qt/qc_list_import_page.py
    ('写入方式：{msg_mode}；冲突处理：{msg_policy}。', 'Write mode: {msg_mode}; conflict handling: {msg_policy}.'),
    # core/custom_functions.py
    ('备注不能超过 {max_function_note} 个字符', 'The note cannot exceed {max_function_note} characters'),
    # core/custom_functions.py
    ('定义 {name} 时出错: {name2}: {msg_exc}', 'Error while defining {name}: {name2}: {msg_exc}'),
    # core/expression_parser.py
    ('不支持的表达式节点: {name}', 'Unsupported expression element: {name}'),
    # core/expression_parser.py
    ('不允许的一元运算符: {name}', 'Unary operator not allowed: {name}'),
    # core/expression_parser.py
    ('不允许的比较运算符: {name}', 'Comparison operator not allowed: {name}'),
    # core/expression_parser.py
    ('不允许的表达式节点: {name}', 'Expression element not allowed: {name}'),
    # core/expression_parser.py
    ('不允许的布尔运算符: {name}', 'Boolean operator not allowed: {name}'),
    # core/journal_service.py
    ('内容不能超过 {max_text_length} 个字符', 'The content cannot exceed {max_text_length} characters'),
    # core/journal_service.py
    ('标题不能超过 {max_title_length} 个字符', 'The title cannot exceed {max_title_length} characters'),
    # core/journal_service.py
    ('关联条目不能超过 {max_related_ids} 个', 'There can be at most {max_related_ids} related items'),
    # core/journal_service.py
    ('工作日志{msg_label}缺少文本字段 {key}', 'Journal {msg_label} is missing the text field {key}'),
    # core/journal_service.py
    ('无法写入工作日志 {path}: {msg_exc}', 'Cannot write the journal {path}: {msg_exc}'),
    ('无法读取工作日志 {path}: {msg_exc}', 'Cannot read the journal {path}: {msg_exc}'),
    # core/project_context_service.py
    ('关联列与现有列重名: {column}', 'Association column clashes with an existing column: {column}'),
    # core/project_service.py
    ('项目设置必须是对象: {settings_path}', 'Project settings must be an object: {settings_path}'),
    # core/project_service.py
    ('项目模块写入失败 {root}: {msg_exc}', 'Could not write the project modules {root}: {msg_exc}'),
    # core/python_table_session.py
    ('代码不能超过 {max_code_chars} 个字符', 'The code cannot exceed {max_code_chars} characters'),
    # core/python_table_session.py
    ('列名必须是非空文本: {items_list}', 'Column names must be non-empty text: {items_list}'),
    # core/rating_service.py
    ('评分长表缺少身份列: {missing_identity}', 'The rating long table is missing identity columns: {missing_identity}'),
    # core/rating_service.py
    ('评分长表身份列 {column} 为空', 'Identity column {column} of the rating long table is empty'),
    # core/table_service.py
    ('表格类型记录无效 {types_path}: {msg_error}', 'Invalid table type record {types_path}: {msg_error}'),
    # core/table_service.py
    ('表格文件 {csv_path} 的列与类型记录 {types_path} 保存的对不上（名称或顺序不同，多半是在 EasyQC 之外改过），无法确定每一列是文本还是数字。请把列恢复成原来的名称和顺序，或删除这个类型记录，再重新导入这份文件。', 'The columns of the table file {csv_path} do not match the ones saved in its type record {types_path} (different names or order, most likely after an edit outside EasyQC), so it cannot be told which columns are text and which are numbers. Restore the original column names and order, or delete this type record and import the file again.'),
    # core/table_service.py
    ('表格文件 {path} 是空的，没有表头，读不出有哪些列。请重新导入这份文件。', 'The table file {path} is empty: it has no header, so its columns cannot be read. Import this file again.'),
    # core/table_transform.py, core/table_view_service.py
    ('不支持的筛选操作符: {operator}', 'Unsupported filter operator: {operator}'),
    # core/table_transform.py
    ('不支持的新增列操作: {operation}', 'Unsupported new-column operation: {operation}'),
    # core/table_transform.py
    ('不支持的条件操作符: {operator}', 'Unsupported condition operator: {operator}'),
    # core/table_transform.py
    ('合并关系 {relationship} 不成立: {msg_message}', 'The merge relationship {relationship} does not hold: {msg_message}'),
    # core/table_transform.py
    ('合并结果包含重复列: {msg_message}', 'The merge result has duplicate columns: {msg_message}'),
    # core/table_view_service.py
    ('筛选组 ID 重复: {group_id}', 'Duplicate filter group ID: {group_id}'),
    # core/template_service.py
    ('自定义函数 {name} 没有代码', 'Custom function {name} has no code'),
    # core/template_service.py
    ('{name}: 代码中的函数名是 {name2}', '{name}: the function name in the code is {name2}'),
    # core/template_service.py
    ('{path}: 自定义函数重名: {name}', '{path}: duplicate custom function name: {name}'),
    # models/column_recipe.py
    ('不支持的配方值类型: {kind}', 'Unsupported recipe value type: {kind}'),
    # models/formula_function.py
    ('函数 {name} 的参数范围无效', 'Invalid argument range for function {name}'),
    # models/formula_function.py
    ('函数 {name} 的 {field_name} 不能为空', 'The {field_name} of function {name} cannot be empty'),
    # core/code_executor.py
    ('命令启动失败: {command_label}: {msg_exc}', 'Could not start the command: {command_label}: {msg_exc}'),
    # core/configuration_service.py
    ('读取导入文件失败: {msg_exc}', 'Could not read the import file: {msg_exc}'),
    # core/table_type_metadata.py
    ('文件不是 {encoding} 编码（第 {offset} 字节起无法解码）；请用 Excel“另存为 CSV UTF-8”或编辑器转换编码后再导入', 'The file is not {encoding}-encoded (it cannot be decoded from byte {offset} on); save it as “CSV UTF-8” in Excel or convert the encoding in an editor, then import it again'),
    # core/custom_functions.py
    ('返回值类型不支持: {name}', 'Unsupported return value type: {name}'),
    # core/expression_parser.py
    ('函数不在白名单中: {name}', 'Function not allowed: {name}'),
    # core/expression_parser.py
    ('函数不在白名单中: {id}', 'Function not allowed: {id}'),
    # core/formula_engine.py
    ('自定义函数出错 — {msg_detail}', 'Custom function error — {msg_detail}'),
    # core/journal_service.py
    ('不是自动记录标签: {tag}', 'Not an automatic entry tag: {tag}'),
    # core/journal_service.py
    ('无法获取项目写锁: {msg_exc}', 'Could not get the project write lock: {msg_exc}'),
    # core/module_filter.py, core/table_view_service.py
    ('表格包含重复列名: {duplicates}', 'The table has duplicate column names: {duplicates}'),
    # core/project_service.py
    ('项目目标不是目录: {project_path}', 'The project target is not a folder: {project_path}'),
    # core/project_service.py
    ('项目目标目录非空: {project_path}', 'The project target folder is not empty: {project_path}'),
    # core/python_table_session.py
    ('df 有重复列名: {items_list}', 'df has duplicate column names: {items_list}'),
    # core/subject_import.py
    ('导入表中没有匹配列 {key_column}', 'The imported table has no match column {key_column}'),
    # core/subject_import.py
    ('导入表中没有这些列：{items_list}', 'The imported table does not have these columns: {items_list}'),
    # core/subject_import.py
    ('质控总名单中没有匹配列 {column}', 'The Master QC list has no match column {column}'),
    # core/result_association.py
    (
        '关联“{name}”：{count} 个目标行对上了多个来源（{examples}）。不设区分列时，一个目标行只能对上一个来源；选一个区分列把这些来源分开（每个来源一组新列），或用来源筛选只留一个',
        'Link “{name}”: {count} target rows match more than one source ({examples}). Without a discriminator column a target row takes one source only: pick a discriminator column to tell these sources apart (each source gets its own new columns), or keep only one with the source filter',
    ),
    # gui_qt/table_workspace.py: conditions on columns that are gone
    ('筛选用到的列已经不在表里，去掉了这些条件：{items_list}', 'Columns used by the filter are no longer in the table; these conditions were removed: {items_list}'),
    # gui_qt/table_workspace.py: a kept filter or sorting that fails on the present data
    ('原来的筛选和排序用不了，已经去掉：{msg_reason}', 'The earlier filter and sorting cannot be used any more and were removed: {msg_reason}'),
    # core/result_association.py: a refresh leaves out a rule whose names clash
    ('关联“{name}”这次没有生成新列：{msg_reason}', 'Link “{name}” made no new columns this time: {msg_reason}'),
    # core/project_context_service.py: a rule's conflict found while reading the project
    ('{msg_problem}。这些目标行的关联列暂时留空', '{msg_problem}. The linked columns of those target rows are left blank for now'),
    # core/project_context_service.py
    ('这些关联列与名单中的列或常量重名，没有显示：{items_list}。请在结果关联里改新列名，或改掉名单中的列名、常量名', 'These linked columns share a name with a list column or a constant and are not shown: {items_list}. Rename them in Result links, or rename the list column or the constant'),
    # core/result_association.py
    ('关联“{name}”：新列名里不能有点：{names}', 'Link “{name}”: a new column name cannot contain a dot: {names}'),
    # core/result_association.py
    ('结果关联用到的列不在总表中：{column}', 'A column used by a result link is not in the results table: {column}'),
    # core/result_association.py
    ('关联的新列名与总表中的列重名：{column}', 'A result link output has the same name as a results table column: {column}'),
    # core/subject_import.py
    ('匹配列重复：{items_list}', 'Match column used twice: {items_list}'),
    # core/subject_import.py
    (
        '导入表中有 {count} 行的匹配值重复，名单里对应的条目不知道用哪一行：{keys_list}。请先在导入草稿里去重或改正再写入',
        'The import has {count} rows with a repeated match key, so the list entries they match would get more than one row: {keys_list}. Remove or correct the repeats in the import draft before writing',
    ),
    # core/table_transform.py
    ('不支持的筛选逻辑: {logic}', 'Unsupported filter logic: {logic}'),
    # core/table_transform.py
    ('不支持的合并方式: {how}', 'Unsupported merge type: {how}'),
    # core/table_transform.py
    ('不支持的合并关系: {relationship}', 'Unsupported merge relationship: {relationship}'),
    # core/table_transform.py
    ('不支持的聚合函数: {unknown}', 'Unsupported aggregation function: {unknown}'),
    # core/table_view_service.py
    ('不支持的表格密度: {density}', 'Unsupported table density: {density}'),
    # core/template_service.py
    ('自定义函数不存在: {old_name}', 'Custom function not found: {old_name}'),
    # core/template_service.py
    ('自定义函数已存在: {name}', 'Custom function already exists: {name}'),
    # models/column_recipe.py
    ('不支持的错误策略: {on_error}', 'Unsupported error policy: {on_error}'),
    # core/configuration_service.py
    ('导入目录不存在: {directory}', 'Import folder not found: {directory}'),
    # core/configuration_service.py
    ('导入文件不存在: {source}', 'Import file not found: {source}'),
    # core/configuration_service.py
    ('正则表达式无效: {msg_exc}', 'Invalid regular expression: {msg_exc}'),
    # core/configuration_service.py
    ('无法读取目录 {parent}: {msg_exc}', 'Cannot read folder {parent}: {msg_exc}'),
    # core/configuration_service.py
    ('无法读取路径 {entry}: {msg_exc}', 'Cannot read path {entry}: {msg_exc}'),
    # core/custom_functions.py
    ('参数不能超过 {max_custom_function_args} 个', 'A function can have at most {max_custom_function_args} parameters'),
    # core/custom_functions.py, core/template_service.py
    ('未知的计算方式: {mode}', 'Unknown calculation mode: {mode}'),
    # core/custom_functions.py
    ('{name} 不是可调用的函数', '{name} is not a callable function'),
    # core/custom_functions.py
    ('自定义函数重名: {name}', 'Duplicate custom function name: {name}'),
    # core/expression_parser.py
    ('表达式语法错误: {expression}', 'Expression syntax error: {expression}'),
    # core/expression_parser.py
    ('不允许的运算符: {name}', 'Operator not allowed: {name}'),
    # core/journal_service.py
    ('无效的记录类型: {tag}', 'Invalid entry type: {tag}'),
    # core/project_service.py
    ('不允许更新字段: {sorted}', 'These fields cannot be updated: {sorted}'),
    # core/project_service.py
    ('项目路径已登记: {output_dir}', 'Project path already registered: {output_dir}'),
    # core/project_service.py
    ('模块索引不合法: {key}', 'Invalid module index: {key}'),
    # core/project_service.py
    ('模块 {key} 必须是对象', 'Module {key} must be an object'),
    # core/table_transform.py
    ('参数 {name} 必须是文本', 'Parameter {name} must be text'),
    # core/table_transform.py
    ('参数 {name} 必须是整数', 'Parameter {name} must be an integer'),
    # core/table_view_service.py
    ('固定列不能隐藏: {hidden_pinned}', 'Pinned columns cannot be hidden: {hidden_pinned}'),
    # gui_qt/project_config_workspace.py
    ('所选常量已不存在：{name}', 'The selected constant no longer exists: {name}'),
    # gui_qt/table_model.py
    ('排序优先级 {priority} · {msg_direction}', 'Sort priority {priority} · {msg_direction}'),
    # core/assignment.py, gui_qt/derived_column_dialog.py
    ('分层列不存在: {strata}', 'Stratification column not found: {strata}'),
    # core/formula_engine.py
    ('自定义函数 {name} 的{msg_exc}', 'Custom function {name}: {msg_exc}'),
    # core/journal_service.py
    ('工作日志{msg_label}不是对象', 'Journal {msg_label} is not an object'),
    # core/project_service.py
    ('项目名不合法: {name}', 'Invalid project name: {name}'),
    # core/project_service.py
    ('项目名不合法: {project_name}', 'Invalid project name: {project_name}'),
    # core/table_transform.py
    ('参数 {name} 不能为空', 'Parameter {name} cannot be empty'),
    # core/table_view_service.py
    ('隐藏列不存在: {unknown_hidden}', 'Hidden columns not found: {unknown_hidden}'),
    # core/table_view_service.py
    ('固定列不存在: {unknown_pinned}', 'Pinned columns not found: {unknown_pinned}'),
    # core/template_service.py
    ('包含未知字段: {items_list}', 'Unknown fields: {items_list}'),
    # core/template_service.py
    ('不是内置函数: {name}', 'Not a built-in function: {name}'),
    # core/formula_engine.py
    ('{name} 未找到分隔符', '{name}: delimiter not found'),
    # core/project_service.py
    ('模块已存在: {name}', 'Module already exists: {name}'),
    # core/project_service.py
    ('项目已存在: {project_name}', 'Project already exists: {project_name}'),
    # core/project_service.py
    ('项目已存在: {name}', 'Project already exists: {name}'),
    # core/table_transform.py
    ('新列已存在: {name}', 'New column already exists: {name}'),
    # core/table_transform.py
    ('{msg_context}包含重复列: {duplicates}', 'The {msg_context} has duplicate columns: {duplicates}'),
    # core/table_transform.py
    ('未知来源列: {column}', 'Unknown source column: {column}'),
    # core/table_transform.py
    ('未知引用列: {column}', 'Unknown referenced column: {column}'),
    # models/column_recipe.py
    ('{msg_label}必须是非空文本', '{msg_label} must be non-empty text'),
    # core/code_executor.py
    ('命令超时: {command_label}', 'The command timed out: {command_label}'),
    # core/configuration_service.py
    ('命令组 {index}: {msg_exc}', 'Command group {index}: {msg_exc}'),
    # core/expression_parser.py
    ('未知列名: {id}', 'Unknown column name: {id}'),
    # core/journal_service.py
    ('第 {position} 条记录', 'entry {position}'),
    # core/table_transform.py
    ('列不存在: {missing}', 'Column not found: {missing}'),
    # core/table_view_service.py
    ("筛选组 '{group_id}'", "Filter group '{group_id}'"),
    # core/table_view_service.py
    ('列不存在: {column}', 'Column not found: {column}'),
    # models/qc_row_context.py
    ('{name}必须是字符串', '{name} must be a string'),
    # core/configuration_service.py
    ('列已存在: {value}', 'Column already exists: {value}'),
    # models/folder_match.py
    ('{msg_label}必须是文本', '{msg_label} must be text'),
    # gui_qt/formula_editor.py
    ('{name}（自定义）', '{name} (custom)'),
    # models/qc_row_context.py
    ('{msg_label}不能为空', '{msg_label} cannot be empty'),
    # gui_qt/qc_results_page.py, gui_qt/table_workspace.py
    ('列 {visible}/{column_total}', 'Columns {visible}/{column_total}'),
    # gui_qt/table_workspace.py (筛选后隐藏整列为空的列)
    ('列 {shown}/{total}（{emptied} 列筛选后为空，未显示）', 'Columns {shown}/{total} ({emptied} blank after filtering, not shown)'),
    # gui_qt/columns_panel.py
    ('{column}   · 筛选后为空，未显示', '{column}   · blank after filtering, not shown'),
    # core/list_generator.py, core/configuration_service.py (QC list code)
    ('项目代码模板无效: {msg_error}', 'Invalid project code templates: {msg_error}'),
    ('不支持的代码语言: {value}', 'Unsupported code language: {value}'),
    ('软件名、版本和操作系统各不能超过 {count} 个字符', 'The program, the version and the operating system can have at most {count} characters each'),
    ('模板名称不能超过 {count} 个字符', 'The template name cannot be longer than {count} characters'),
    ('代码模板含有未知字段: {fields}', 'The code template has unknown fields: {fields}'),
    ('代码模板重名: {name}', 'Two code templates have the same name: {name}'),
    ('代码模板不存在: {name}', 'There is no code template with this name: {name}'),
    ('代码模板已存在: {name}', 'A code template with this name already exists: {name}'),
    ('无法按表格读取命令输出: {detail}', 'Could not read the command output as a table: {detail}'),
    ('无法启动 Shell: {detail}', 'Could not start the Shell: {detail}'),
    ('命令超过 {seconds} 秒仍未结束，已停止', 'The command was still running after {seconds} s and was stopped'),
    ('命令以错误退出 (exit={returncode})', 'The command exited with an error (exit={returncode})'),
    ('命令以错误退出 (exit={returncode}): {detail}', 'The command exited with an error (exit={returncode}): {detail}'),
    ('以下常量没有作为环境变量传入（与系统变量同名或不是英文名）：{names_list}；请用 {{名字}} 引用', 'These constants were not passed as environment variables (a system variable has the same name, or the name is not plain English): {names_list}; refer to them as {{NAME}}'),
    # core/project_context_service.py
    ('模块文件不见了：{names_list}（{path}）。', 'Module files are missing: {names_list} ({path}).'),
    ('设置文件不见了：{path}。名单、模块和评分都还在；常量、结果关联和本项目的代码模板请检查一遍。有备份就放回去，再点“刷新项目”；没有的话，下次保存设置时会重新写出这个文件。',
     'The settings file is missing: {path}. The list, the modules and the ratings are still there; please check the constants, the result associations and the code templates of this project. If you have a backup, put it back and choose “Refresh project”; otherwise the file is written again the next time you save a setting.'),
    ('质控总名单的文件不见了：{path}。请把备份放回去再点“刷新项目”，或重新导入名单。评分没有动，easyqcid 相同的会自动对上。',
     'The file of the Master QC list is missing: {path}. Put a backup back and choose “Refresh project”, or import the list again. The ratings are untouched; those with the same easyqcid match again.'),
    # gui_qt/main_window.py
    ('这些模块的文件不见了：{names_list}。', 'The files of these modules are missing: {names_list}.'),
    # core/module_repository.py
    ('模块目录里有不认识的文件：{name}。EasyQC 只认文件名是模块编号的小写 .json 文件；备份或副本请移出这个目录，改过名的模块文件请改回原名', "The modules folder has a file EasyQC does not recognize: {name}. EasyQC reads only lowercase .json files named after a module's own ID; move backups and copies out of this folder, and give a renamed module file its original name back"),
    # core/project_service.py, core/module_repository.py
    ('项目模块目录包含错误: 模块目录里有不认识的文件：{name}。EasyQC 只认文件名是模块编号的小写 .json 文件；备份或副本请移出这个目录，改过名的模块文件请改回原名', "The project's modules folder has errors: The modules folder has a file EasyQC does not recognize: {name}. EasyQC reads only lowercase .json files named after a module's own ID; move backups and copies out of this folder, and give a renamed module file its original name back"),
    # core/rating_service.py
    ('评分文件扫描失败：{msg_details}', 'Rating scan failed: {msg_details}'),
    # core/rating_service.py
    ('文件 {path}（{code}）：{msg_message}', 'File {path} ({code}): {msg_message}'),
    # utils/file_utils.py
    ('无法解析 {path}：{msg_reason}', 'Cannot parse {path}: {msg_reason}'),
    # core/rating_service.py
    ('评分文件的内容和文件名对不上：{path}', 'The content of the rating file does not match its name: {path}'),
    ('评分目录里有不认识的文件：{path}。请把它移出 RatingFiles（备份请放到别处）', 'The rating folder has a file EasyQC does not recognize: {path}. Move it out of RatingFiles (keep backups somewhere else)'),
    # core/rating_service.py
    ('评分目录里有不认识的文件：{path}。请把它移出 RatingFiles（备份请放到别处）。原因：{msg_reason}', 'The rating folder has a file EasyQC does not recognize: {path}. Move it out of RatingFiles (keep backups somewhere else). Reason: {msg_reason}'),
    # core/rating_service.py
    ('评分路径里有符号链接：{current}', 'The rating path contains a symbolic link: {current}'),
    # core/rating_service.py
    ('评分路径是符号链接：{path}', 'The rating path is a symbolic link: {path}'),
    # core/rating_service.py
    ('只差大小写的评分身份冲突（{fields}）：{paths}', 'Case-insensitive identity collision in {fields}: {paths}'),
    # core/rating_service.py
    ('评分身份重复 {module}/{rater}/{easyqcid}：{paths}', 'Duplicate rating identity {module}/{rater}/{easyqcid}: {paths}'),
    # models/qcmodule.py
    ('模块的 {field} 必须是对象', 'The {field} of the module must be an object'),
    # gui_qt/main_window.py
    ('工作日志文件无法写入，本次运行不会自动记录（{msg_reason}）。打开“工作日志”窗口可查看详情。', 'The journal file cannot be written, so nothing is recorded automatically in this session ({msg_reason}). Open the "Work journal" window for details.'),
    # core/project_service.py
    ('找不到项目的设置文件：{path}。文件可能被移走了，或磁盘没有挂上。放回去以后再打开项目。', 'Cannot find the settings file of the project: {path}. It may have been moved, or the disk is not connected. Put it back, then open the project again.'),

    # core/rating_service.py
    ('没有覆盖评分文件 {path}：{msg_reason}', 'Rating file {path} was not overwritten: {msg_reason}'),
    # core/rating_service.py
    ('模块名与已有的 {name} 只差大小写', 'The module name differs from the existing {name} only in letter case'),
    # core/rating_service.py
    ('评分者与已有的 {name} 只差大小写', 'The rater differs from the existing {name} only in letter case'),
    # core/rating_service.py
    ('评分身份与已有文件 {path} 只差大小写', 'The rating identity differs from the existing file {path} only in letter case'),
    # core/rating_service.py
    ('现有的评分文件无法校验：{msg_error}', 'The existing rating file cannot be checked: {msg_error}'),
    # core/module_repository.py
    ('模块文件内容不合法：{msg_error}', 'The content of the module file is not valid: {msg_error}'),
    # core/module_repository.py
    ('模块文件 {path} 内容不合法：{msg_error}', 'Module file {path} is not valid: {msg_error}'),
    # core/configuration_service.py, core/project_context_service.py
    ('关联列与常量重名: {names}', 'Associated columns share a name with constants: {names}'),
    # core/result_association.py
    (
        '关联“{name}”：{count} 个目标行对上的来源行在区分列上重复（{examples}）。同一个目标行对上的来源行，区分列的值必须互不相同；换一列区分，或用来源筛选把重复的行分开',
        'Link “{name}”: {count} target rows match source rows that repeat a discriminator value ({examples}). Source rows matched to one target row must differ in the discriminator column; use another discriminator column, or split the repeated rows with the source filter',
    ),
    # core/result_association.py
    ('关联“{name}”：新列名重复：{names}', 'Link “{name}”: new column names repeat: {names}'),
    # core/result_association.py
    ('关联“{name}”：几个不同的区分列组合展开成了同一个后缀（{examples}）。区分列的值里含有下划线时，用值写的后缀会把它们连混：后缀改用 {{index}}，或者把各列的值分开写', 'Link “{name}”: different combinations of discriminator values expand to the same suffix ({examples}). When a discriminator value holds an underscore, a suffix written with the values joins them into one: write the suffix with {{index}} instead, or write the values of the columns apart'),
    # core/result_association.py
    ('关联“{name}”：新列名里不能有点：{names}。区分列的值带小数点时，后缀改用 {{index}}', 'Link “{name}”: a new column name cannot contain a dot: {names}. When values of the discriminator column contain a decimal point, use the {{index}} placeholder in the suffix'),
    # core/result_association.py
    ('关联“{name}”：新列名是保留名字：{names}', 'Link “{name}”: a new column name is a reserved name: {names}'),
    # errors of core/, models/ and gui_qt/ (2026-12-23: both languages)
    ('合并的列与名单中的列重名: {items_list}', 'Merged columns are already in the list: {items_list}'),
    ('常量名不合法: {name}', 'Invalid constant name: {name}'),
    ('常量已存在: {name}', 'Constant already exists: {name}'),
    # core/configuration_service.py
    ('{name} 是软件自带的名字，代表项目所在的文件夹，不能再添加', '{name} is a built-in name for the folder of the project; it cannot be added'),
    # core/configuration_service.py
    ('常量互相引用成了一圈，算不出值：{circle}', 'These constants use each other in a circle, so they have no value: {circle}'),
    # core/project_context_service.py
    ('常量互相引用成了一圈，算不出值：{circle}。用到它们的命令会出错，请在“常量设置”里改正', 'These constants use each other in a circle, so they have no value: {circle}. Commands that use them will fail; correct them under Constants'),
    ('常量与名单中的列重名: {name}', 'Constant has the name of a list column: {name}'),
    ('常量不存在: {name}', 'Constant does not exist: {name}'),
    ('常量模板不存在: {name}', 'Constant template does not exist: {name}'),
    ('常量模板已存在: {name}', 'Constant template already exists: {name}'),
    ('模块模板已存在: {name}', 'Module template already exists: {name}'),
    ('这个文件不是模块文件: {path}', 'This is not a module file: {path}'),
    ('模块模板目录有问题: {msg_errors}', 'Problems in the folder of module templates: {msg_errors}'),
    ('模块目录有问题: {msg_errors}', 'Problems in the modules folder: {msg_errors}'),
    ('模块名已被已有的评分文件占用: {name} ({path})', 'Existing rating files already use this module name: {name} ({path})'),
    ('不能写入模块目录: {exc}', 'Cannot write to the modules folder: {exc}'),
    ('模块目录不见了: {path}', 'The modules folder is missing: {path}'),
    ('模块已有评分，不能改名: {name}', 'The module has ratings and cannot be renamed: {name}'),
    ('质控总名单有重复的 easyqcid: {items}', 'The Master QC list has duplicate easyqcid values: {items}'),
    ('质控总名单有只差大小写的 easyqcid: {items}', 'The Master QC list has easyqcid values that differ only in letter case: {items}'),
    ('质控总名单的列与常量重名: {items}', 'List columns have the names of constants: {items}'),
    ('当前项目里没有这一条: {identity}', 'This entry is not in the current project: {identity}'),
    ('当前项目里有几条同名的: {identity}', 'Several entries of the current project have this name: {identity}'),
    ('模块筛选没有匹配的条目: {name}', 'The module filter matches no entries: {name}'),
    ('这一条不在模块的质控名单里: {identity}', 'This entry is not in the QC list of the module: {identity}'),
    ("质控模块 '{name}' 的筛选无效: {msg_exc}", "The filter of QC module '{name}' is not valid: {msg_exc}"),
    ("质控模块 '{name}' 的筛选或排序无效: {msg_exc}", "The filter or order of QC module '{name}' is not valid: {msg_exc}"),
    ('不支持的质控顺序: {name}', 'Unsupported QC order: {name}'),
    ('常量与名单中的列重名，命令不知道用哪一个: {items}', 'Constants have the names of list columns, so the command cannot tell which to use: {items}'),
    ('质控名单有重复的 easyqcid: {items}', 'The QC list has duplicate easyqcid values: {items}'),
    ('质控名单有只差大小写的 easyqcid: {items}', 'The QC list has easyqcid values that differ only in letter case: {items}'),
    ('质控窗口是只读的: {msg_reason}', 'The QC window is read-only: {msg_reason}'),
    ('{label} 不能取 {value}，可以取: {allowed}', '{label} cannot be {value}; allowed: {allowed}'),
    ('这一条不在质控队列里: {identity}', 'This entry is not in the QC queue: {identity}'),
    ('评分项 {key} 没有保存选项', 'Score {key} has no saved options'),
    ('评分项 {key} 的值 {value} 不在保存的选项里: {allowed}', 'The value {value} of score {key} is not among its saved options: {allowed}'),
    ('不能读取评分文件夹 {path}: {exc}', 'Cannot read the rating folder {path}: {exc}'),
    ('不能写入评分文件夹: {exc}', 'Cannot write to the rating folder: {exc}'),
    ('不能写入评分文件夹 {path}: {exc}', 'Cannot write to the rating folder {path}: {exc}'),
    ('不能写入名单文件: {exc}', 'Cannot write the list file: {exc}'),
    ('表格没有导出: {msg_exc}', 'The table was not exported: {msg_exc}'),
    ('没有导出完的临时文件删不掉: {exc}', 'The temporary file of the unfinished export could not be removed: {exc}'),
    ('新列名后缀里写的列不是这条规则的区分列: {column}', 'The output name suffix names a column that is not a discriminator column of the rule: {column}'),
    ('新列名是保留的名字: {name}', 'Reserved column name: {name}'),
    ('新列名重复: {name}', 'Repeated new column name: {name}'),
    ('对接变量重复: {name}', 'Repeated matching column: {name}'),
    ('还有查看器进程没有结束，PID: {ids}', 'Viewer processes are still running, PID: {ids}'),
    ('关闭命令输出的日志文件时出错（{error}）', 'Closing the command output log failed ({error})'),
    ('命令输出的日志文件写不进去（{error}），这次运行的输出只留在内存里', 'The command output log cannot be written ({error}); the output of this run stays in memory only'),
    ('命令输出没有日志文件，这次运行的输出放在临时位置: {problem}', 'There is no command output log; the output of this run is kept in a temporary place: {problem}'),
    ('没有清理过期的命令输出（{error}）', 'Expired command output was not cleaned up ({error})'),
    ('有过期的命令输出文件删不掉（{error}）', 'An expired command output file could not be removed ({error})'),
    # columns added to the results table
    ('结果表里已有同名的列: {name}', 'The results table already has a column of this name: {name}'),
    ('{names}：没有符合筛选条件的行', '{names}: no row meets the filter'),
    ('{names} 重新运行出错：{msg_reason}', '{names}: running it again failed: {msg_reason}'),
    ('代码没有生成这些列：{names}', 'The code did not make these columns: {names}'),
    ('结果表里已经有新增的列 {name}；要改它，请到“管理新增列”', 'The results table already has an added column {name}; to change it, use “Manage added columns”'),
    ('{name} 是结果长表自带的列名，请换一个', '{name} is a column name of the long results table; choose another'),
    ('{names} 用到了 {used}，请先改掉或删除它', '{names} uses {used}; change or delete it first'),
    ('现在的筛选不能用在结果宽表上：{msg_exc}。请切换为宽表再筛选，或取消“只计算筛选出的行”', 'The present filter cannot be used on the wide results table: {msg_exc}. Switch to the wide table and filter there, or untick “Compute only the filtered rows”'),
    ('有 {count} 行算不出来，暂时留空：{msg_reason}', '{count} rows cannot be worked out and are blank for now: {msg_reason}'),
    ('与表里已有的列重名，没有显示：{names}', 'Not shown, because the table has columns of the same name: {names}'),
    ('只算符合这个筛选条件的行（现在 {n} 行），其余 {m} 行留空；以后按同样的条件重新判断。', 'Computes only the rows that meet this filter ({n} now); the other {m} stay blank. The same condition is applied again later.'),
    ('df 只含符合这个筛选条件的行（现在 {n} 行），其余 {m} 行留空；重新运行时按同样的条件再选一次。', 'df holds only the rows that meet this filter ({n} now); the other {m} stay blank. Running it again applies the same condition again.'),
    ('列已存在: {name}。要改结果表里新增的列，请到“管理新增列”', 'The column exists: {name}. To change a column added to the results table, use “Manage added columns”'),
)
