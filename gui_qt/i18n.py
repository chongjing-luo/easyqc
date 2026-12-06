"""Runtime localization for the Qt product without touching business data."""

from __future__ import annotations

import re
import weakref
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QLibraryInfo,
    QObject,
    QSettings,
    QTimer,
    QTranslator,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QTabWidget,
    QTableWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from models.formula_function import FORMULA_FUNCTION_CATALOG

DEFAULT_LANGUAGE = "zh_CN"
SUPPORTED_LANGUAGES = ("zh_CN", "en")
LANGUAGE_SETTING_KEY = "ui/language"
USER_TEXT_PROPERTIES = "_easyqc_user_text_properties"
TRANSLATABLE_TABLE_COLUMNS_PROPERTY = "_easyqc_translatable_table_columns"
_LOCALIZABLE_PROPERTY_NAMES = frozenset(
    {
        "accessibleDescription",
        "accessibleName",
        "headers",
        "items",
        "placeholder",
        "tabs",
        "text",
        "title",
        "toolTip",
        "windowTitle",
    }
)


MESSAGES: Mapping[str, Mapping[str, str]] = {
    "app.workspace": {"zh_CN": "EasyQC 工作区", "en": "EasyQC workspace"},
    "command_output.accessible.clear": {
        "zh_CN": "清空当前命令输出显示",
        "en": "Clear the current command output display",
    },
    "command_output.accessible.collapse": {
        "zh_CN": "收起命令输出",
        "en": "Collapse command output",
    },
    "command_output.accessible.copy": {
        "zh_CN": "复制全部命令输出",
        "en": "Copy all command output",
    },
    "command_output.accessible.expand": {
        "zh_CN": "展开命令输出",
        "en": "Expand command output",
    },
    "command_output.accessible.open_log": {
        "zh_CN": "使用系统应用打开完整命令日志",
        "en": "Open the complete command log with the system application",
    },
    "command_output.accessible.panel": {
        "zh_CN": "命令输出面板",
        "en": "Command output panel",
    },
    "command_output.accessible.running": {
        "zh_CN": "运行中的查看器命令数量",
        "en": "Number of running viewer commands",
    },
    "command_output.accessible.status": {
        "zh_CN": "命令输出和文件日志状态",
        "en": "Command output and file log status",
    },
    "command_output.accessible.timeline": {
        "zh_CN": "查看器命令输出时间线",
        "en": "Viewer command output timeline",
    },
    "command_output.accessible.title": {
        "zh_CN": "命令输出标题",
        "en": "Command output title",
    },
    "command_output.action.clear": {
        "zh_CN": "清空显示",
        "en": "Clear display",
    },
    "command_output.action.collapse": {"zh_CN": "收起", "en": "Collapse"},
    "command_output.action.copy": {"zh_CN": "复制全部", "en": "Copy all"},
    "command_output.action.expand": {"zh_CN": "展开", "en": "Expand"},
    "command_output.action.open_log": {
        "zh_CN": "打开日志",
        "en": "Open log",
    },
    "command_output.running": {
        "zh_CN": "运行中 {count}",
        "en": "Running {count}",
    },
    "command_output.status.log_available": {
        "zh_CN": "文件日志可用",
        "en": "File log available",
    },
    "command_output.status.log_unavailable": {
        "zh_CN": "文件日志不可用",
        "en": "File log unavailable",
    },
    "command_output.status.log_unavailable_memory_continues": {
        "zh_CN": "文件日志不可用；内存显示仍在继续",
        "en": "File log unavailable; in-memory display continues",
    },
    "command_output.status.open_failed": {
        "zh_CN": "无法打开命令日志：{error}",
        "en": "Could not open the command log: {error}",
    },
    "command_output.status.open_failed_without_detail": {
        "zh_CN": "无法打开命令日志",
        "en": "Could not open the command log",
    },
    "command_output.status.refresh_failed": {
        "zh_CN": "命令输出刷新失败：{error}",
        "en": "Command output refresh failed: {error}",
    },
    "command_output.status.truncated": {
        "zh_CN": "较早的内存输出已不可用",
        "en": "Earlier in-memory output is no longer available",
    },
    "command_output.status.waiting": {
        "zh_CN": "等待命令输出",
        "en": "Waiting for command output",
    },
    "clone.browse": {"zh_CN": "浏览…", "en": "Browse…"},
    "clone.cancel": {"zh_CN": "取消", "en": "Cancel"},
    "clone.constants": {"zh_CN": "项目常量", "en": "Project constants"},
    "clone.constants.name": {"zh_CN": "常量名", "en": "Name"},
    "clone.constants.value": {"zh_CN": "值", "en": "Value"},
    "clone.constants_hint": {
        "zh_CN": "勾选要复制的常量；值可以直接修改，例如换成新项目的数据路径。",
        "en": "Tick the constants to copy. Values can be edited, for example to point at the new project's data.",
    },
    "clone.intro": {
        "zh_CN": "以「{source}」为基础创建一个新项目。源项目不会被修改。",
        "en": "Create a new project based on “{source}”. The source project is not changed.",
    },
    "clone.issue.constant_invalid": {
        "zh_CN": "常量名不合法：{name}",
        "en": "Invalid constant name: {name}",
    },
    "clone.issue.constant_path_missing": {
        "zh_CN": "常量 {name} 指向的路径在本机不存在：{path}",
        "en": "Constant {name} points to a path that does not exist on this computer: {path}",
    },
    "clone.issue.constant_path_missing_many": {
        "zh_CN": "{count} 个常量指向的路径在本机不存在：{names}",
        "en": "{count} constants point to paths that do not exist on this computer: {names}",
    },
    "clone.issue.filter_columns_missing_many": {
        "zh_CN": "{count} 个模块的质控名单筛选引用了新项目中不存在的列：{items}",
        "en": "The list filters of {count} modules use columns missing in the new project: {items}",
    },
    "clone.issue.disk_space": {
        "zh_CN": "磁盘空间不足：需要约 {required}，可用 {available}",
        "en": "Not enough disk space: about {required} needed, {available} available",
    },
    "clone.issue.failed": {"zh_CN": "复制失败：{error}", "en": "Clone failed: {error}"},
    "clone.issue.filter_columns_missing": {
        "zh_CN": "模块 {module} 的质控名单筛选引用了新项目中不存在的列：{columns}",
        "en": "The list filter of module {module} uses columns missing in the new project: {columns}",
    },
    "clone.issue.location_missing": {
        "zh_CN": "存放位置不存在：{path}",
        "en": "Location does not exist: {path}",
    },
    "clone.issue.master_list_missing": {
        "zh_CN": "源项目没有质控总名单，只能选择“不复制”。",
        "en": "The source project has no master QC list; choose “Do not copy”.",
    },
    "clone.issue.master_list_mode": {
        "zh_CN": "无效的名单复制方式：{mode}",
        "en": "Invalid list copy mode: {mode}",
    },
    "clone.issue.module_missing": {
        "zh_CN": "源项目中找不到模块：{module_id}",
        "en": "Module not found in the source project: {module_id}",
    },
    "clone.issue.name_exists": {
        "zh_CN": "已有同名项目：{name}",
        "en": "A project with this name already exists: {name}",
    },
    "clone.issue.name_invalid": {
        "zh_CN": "项目名不合法：只能使用字母、数字、下划线、点和连字符。",
        "en": "Invalid project name: use only letters, digits, underscores, dots and hyphens.",
    },
    "clone.issue.path_registered": {
        "zh_CN": "该目录已登记为其他项目：{path}",
        "en": "This folder is already registered as another project: {path}",
    },
    "clone.issue.source_missing": {
        "zh_CN": "源项目未登记：{name}",
        "en": "Source project is not registered: {name}",
    },
    "clone.issue.table_missing": {
        "zh_CN": "源项目中找不到表格：{file}",
        "en": "Table not found in the source project: {file}",
    },
    "clone.issue.target_is_file": {
        "zh_CN": "目标路径是一个文件：{path}",
        "en": "The target path is a file: {path}",
    },
    "clone.issue.target_not_empty": {
        "zh_CN": "目标目录已存在且不为空：{path}",
        "en": "The target folder already exists and is not empty: {path}",
    },
    "clone.keep_filters": {
        "zh_CN": "保留模块的质控名单筛选",
        "en": "Keep module list filters",
    },
    "clone.keep_raters": {"zh_CN": "保留评分人", "en": "Keep raters"},
    "clone.location": {"zh_CN": "存放位置", "en": "Location"},
    "clone.master.full": {
        "zh_CN": "完整复制质控总名单（{size}）",
        "en": "Copy the full master QC list ({size})",
    },
    "clone.master.none": {
        "zh_CN": "不复制质控总名单（新项目名单为空）",
        "en": "Do not copy the master QC list (start empty)",
    },
    "clone.master.structure": {
        "zh_CN": "只复制总名单的列结构（0 行，保留列类型）",
        "en": "Copy master list columns only (0 rows, types kept)",
    },
    "clone.modules": {"zh_CN": "质控模块", "en": "QC modules"},
    "clone.name": {"zh_CN": "项目名称", "en": "Project name"},
    "clone.open_after": {
        "zh_CN": "完成后打开新项目",
        "en": "Open the new project when done",
    },
    "clone.other_settings": {
        "zh_CN": "复制其他项目设置（变量、旧版名单筛选等）",
        "en": "Copy other project settings (variables, legacy list filter, …)",
    },
    "clone.other_tables": {
        "zh_CN": "其他表格（勾选要复制的）",
        "en": "Other tables (tick to copy)",
    },
    "clone.ratings": {
        "zh_CN": "同时复制所选模块的评分结果（约 {size}）",
        "en": "Also copy ratings of the selected modules (about {size})",
    },
    "clone.section.target": {"zh_CN": "新项目", "en": "New project"},
    "clone.submit": {"zh_CN": "复制项目", "en": "Clone project"},
    "clone.summary": {
        "zh_CN": "检查通过：将创建 {files} 个文件，约 {size}",
        "en": "Ready: {files} files, about {size}",
    },
    "clone.tables": {"zh_CN": "表格与设置", "en": "Tables and settings"},
    "clone.target_path": {"zh_CN": "将创建：{path}", "en": "Will create: {path}"},
    "clone.title": {"zh_CN": "复制项目", "en": "Clone project"},
    "command_output.accessible.summary": {
        "zh_CN": "最近命令状态",
        "en": "Latest command status",
    },
    "command_output.state.attention": {"zh_CN": "需要注意", "en": "Needs attention"},
    "command_output.state.failed": {"zh_CN": "上次命令失败", "en": "Last command failed"},
    "command_output.state.idle": {"zh_CN": "空闲", "en": "Idle"},
    "command_output.state.running": {"zh_CN": "命令运行中", "en": "Command running"},
    "command_output.state.stopped": {"zh_CN": "上次命令已关闭", "en": "Last command closed"},
    "command_output.state.success": {"zh_CN": "上次命令已完成", "en": "Last command finished"},
    "command_output.summary.failed": {
        "zh_CN": "上次命令失败（退出码 {code}）· {time}",
        "en": "Last command failed (exit {code}) · {time}",
    },
    "command_output.summary.finished": {
        "zh_CN": "上次命令已完成 · {time}",
        "en": "Last command finished · {time}",
    },
    "command_output.summary.log_unavailable": {
        "zh_CN": "文件日志不可用",
        "en": "File log unavailable",
    },
    "command_output.summary.refresh_failed": {
        "zh_CN": "输出刷新失败",
        "en": "Output refresh failed",
    },
    "command_output.summary.running": {
        "zh_CN": "{name} 运行中",
        "en": "{name} running",
    },
    "command_output.summary.stopped": {
        "zh_CN": "上次命令已关闭 · {time}",
        "en": "Last command closed · {time}",
    },
    "command_output.summary.warning": {
        "zh_CN": "有警告，展开查看",
        "en": "Warning, expand to view",
    },
    "command_output.title": {"zh_CN": "命令输出", "en": "Command output"},
    "field.easyqcid": {"zh_CN": "easyqcid", "en": "easyqcid"},
    "journal.title": {"zh_CN": "工作日志", "en": "Work journal"},
    "journal.open": {"zh_CN": "工作日志", "en": "Work journal"},
    "journal.open.tooltip": {"zh_CN": "打开工作日志：查看和书写项目记录", "en": "Open the work journal to read and write project entries"},
    "journal.qc.button": {"zh_CN": "工作日志", "en": "Journal"},
    "journal.qc.tooltip": {"zh_CN": "为当前条目写工作日志（Ctrl+J）", "en": "Write a journal entry about the current item (Ctrl+J)"},
    "journal.menu.write": {"zh_CN": "写工作日志…", "en": "Write journal entry…"},
    "journal.author": {"zh_CN": "记录人", "en": "Recorder"},
    "journal.author.hint": {"zh_CN": "自动记录和手写记录都使用这个名字；留空则使用系统登录名", "en": "Used for automatic and written entries; leave empty to use your login name"},
    "journal.search": {"zh_CN": "搜索标题、内容、记录人或 easyqcid", "en": "Search title, content, recorder or easyqcid"},
    "journal.new": {"zh_CN": "新建记录", "en": "New entry"},
    "journal.new.tooltip": {"zh_CN": "新建一条工作日志（Ctrl+N）", "en": "Write a new journal entry (Ctrl+N)"},
    "journal.new.heading": {"zh_CN": "新建记录", "en": "New entry"},
    "journal.edit.heading": {"zh_CN": "编辑记录", "en": "Edit entry"},
    "journal.list": {"zh_CN": "工作日志列表", "en": "Journal entries"},
    "journal.list.ids": {"zh_CN": "{count} 个条目", "en": "{count} items"},
    "journal.filter": {"zh_CN": "记录类型", "en": "Entry type"},
    "journal.filter.all": {"zh_CN": "全部记录", "en": "All entries"},
    "journal.filter.manual": {"zh_CN": "手写记录", "en": "Written entries"},
    "journal.filter.auto": {"zh_CN": "自动记录", "en": "Automatic entries"},
    "journal.filter.and": {"zh_CN": "且", "en": "and"},
    "journal.filter.or": {"zh_CN": "或", "en": "or"},
    "journal.edit": {"zh_CN": "编辑", "en": "Edit"},
    "journal.delete": {"zh_CN": "删除", "en": "Delete"},
    "journal.delete.confirm": {"zh_CN": "删除记录“{title}”？此操作不能撤销。", "en": "Delete the entry \"{title}\"? This cannot be undone."},
    "journal.discard": {"zh_CN": "放弃尚未保存的记录？", "en": "Discard the unsaved entry?"},
    "journal.field.type": {"zh_CN": "类型", "en": "Type"},
    "journal.field.title": {"zh_CN": "标题", "en": "Title"},
    "journal.field.ids": {"zh_CN": "关联条目", "en": "Items"},
    "journal.field.ids.placeholder": {"zh_CN": "easyqcid，多个用逗号分隔", "en": "easyqcid; separate several with commas"},
    "journal.field.module": {"zh_CN": "模块", "en": "Module"},
    "journal.field.text": {"zh_CN": "内容", "en": "Content"},
    "journal.cancel": {"zh_CN": "取消", "en": "Cancel"},
    "journal.save": {"zh_CN": "保存", "en": "Save"},
    "journal.edit.hint": {"zh_CN": "Ctrl+S 保存 · Esc 取消", "en": "Ctrl+S to save · Esc to cancel"},
    "journal.empty.title": {"zh_CN": "还没有工作日志", "en": "No journal entries yet"},
    "journal.empty.hint": {"zh_CN": "导入名单、新增或删除变量时会自动记录；也可以随时新建记录。", "en": "Imports and column changes are recorded automatically; you can also write an entry at any time."},
    "journal.empty.no_project.title": {"zh_CN": "未打开项目", "en": "No project open"},
    "journal.empty.no_project.hint": {"zh_CN": "请先在主窗口打开项目。", "en": "Open a project in the main window first."},
    "journal.empty.no_match.title": {"zh_CN": "没有匹配的记录", "en": "No matching entries"},
    "journal.empty.no_match.hint": {"zh_CN": "换个关键词或类型试试。", "en": "Try another keyword or type."},
    "journal.count": {"zh_CN": "共 {total} 条", "en": "{total} entries"},
    "journal.count.filtered": {"zh_CN": "显示 {shown} / {total} 条", "en": "Showing {shown} of {total}"},
    "journal.error.load": {"zh_CN": "无法读取工作日志：{message}", "en": "Cannot read the work journal: {message}"},
    "journal.error.auto": {"zh_CN": "最近一次自动记录没有写入：{message}", "en": "The last automatic entry was not saved: {message}"},
    "journal.placeholder.no_project": {"zh_CN": "请先在主窗口打开项目", "en": "Open a project in the main window first"},
    "journal.placeholder.select": {"zh_CN": "选择左侧的一条记录查看", "en": "Select an entry on the left to view it"},
    "journal.placeholder.empty": {"zh_CN": "还没有记录。点击“新建记录”写第一条。", "en": "No entries yet. Click \"New entry\" to write the first one."},
    "journal.kind.auto": {"zh_CN": "自动记录", "en": "Automatic"},
    "journal.kind.manual": {"zh_CN": "手写记录", "en": "Written"},
    "journal.related.ids": {"zh_CN": "关联条目：{ids}", "en": "Items: {ids}"},
    "journal.related.module": {"zh_CN": "模块：{module}", "en": "Module: {module}"},
    "journal.auto.hint": {"zh_CN": "自动记录不能修改；需要补充说明时可以新建一条记录。", "en": "Automatic entries are read-only; write a new entry to add notes."},
    "journal.tag.table.create": {"zh_CN": "创建表格", "en": "Create table"},
    "journal.tag.table.merge": {"zh_CN": "并入新表格", "en": "Merge table"},
    "journal.tag.table.replace": {"zh_CN": "替换表格", "en": "Replace table"},
    "journal.tag.column.add": {"zh_CN": "新增变量", "en": "Add column"},
    "journal.tag.column.delete": {"zh_CN": "删除变量", "en": "Delete column"},
    "journal.tag.column.rename": {"zh_CN": "重命名变量", "en": "Rename column"},
    "journal.tag.row.delete": {"zh_CN": "删除行", "en": "Delete rows"},
    "journal.tag.note": {"zh_CN": "自由记录", "en": "Note"},
    "journal.tag.issue": {"zh_CN": "数据问题", "en": "Data issue"},
    "journal.tag.meeting": {"zh_CN": "会议纪要", "en": "Meeting notes"},
    "journal.tag.change": {"zh_CN": "变更", "en": "Change"},
    "journal.template.issue": {"zh_CN": "现象：\n影响范围：\n处理建议：\n状态：", "en": "Observation:\nScope:\nSuggested action:\nStatus:"},
    "journal.template.meeting": {"zh_CN": "参会人：\n讨论事项：\n决定：\n待办：", "en": "Attendees:\nTopics:\nDecisions:\nTo do:"},
    "journal.template.change": {"zh_CN": "变更内容：\n原因：\n影响的模块或数据：\n生效时间：", "en": "Change:\nReason:\nAffected modules or data:\nEffective from:"},
    "journal.step.derive": {"zh_CN": "新增变量 {name} = {expression}", "en": "Add column {name} = {expression}"},
    "journal.step.insert_row": {"zh_CN": "插入 1 个空行", "en": "Insert 1 blank row"},
    "journal.step.delete_rows": {"zh_CN": "按条件删除 {count} 行：{condition}", "en": "Delete {count} rows where {condition}"},
    "journal.step.delete_columns": {"zh_CN": "删除变量 {names}", "en": "Delete columns {names}"},
    "journal.step.rename": {"zh_CN": "重命名变量 {old} → {new}", "en": "Rename column {old} → {new}"},
    "journal.source.text": {"zh_CN": "粘贴的文本", "en": "Pasted text"},
    "journal.tag.python.run": {"zh_CN": "Python 命令", "en": "Python command"},
    "journal.tag.constant.add": {"zh_CN": "新增常量", "en": "Add constant"},
    "journal.tag.constant.change": {"zh_CN": "修改常量", "en": "Change constant"},
    "journal.tag.constant.delete": {"zh_CN": "删除常量", "en": "Delete constant"},
    "journal.tag.module.add": {"zh_CN": "新增模块", "en": "Add module"},
    "journal.tag.module.change": {"zh_CN": "修改模块", "en": "Change module"},
    "journal.tag.module.filter": {"zh_CN": "模块名单筛选", "en": "Module list filter"},
    "journal.tag.module.delete": {"zh_CN": "删除模块", "en": "Delete module"},
    "journal.tag.project.clone": {"zh_CN": "复制项目", "en": "Project copied"},
    "journal.export": {"zh_CN": "导出", "en": "Export"},
    "journal.export.tooltip": {
        "zh_CN": "把列表中当前显示的记录导出为 Markdown 或 JSON 文件",
        "en": "Export the entries shown in the list as a Markdown or JSON file",
    },
    "journal.export.title": {"zh_CN": "导出工作日志", "en": "Export work journal"},
    "journal.export.done": {
        "zh_CN": "已导出 {count} 条记录到 {path}",
        "en": "Exported {count} entries to {path}",
    },
    "journal.export.failed": {"zh_CN": "导出失败：{message}", "en": "Export failed: {message}"},
    "python.help.master": {
        "zh_CN": (
            "df 是质控总名单的副本（含只读的评分结果列，easyqcid 为文本），还可用 pd、np、re、math、"
            "const（项目常量）和自定义函数。可以增加列、修改已有列；不能增删行、删除列或修改 easyqcid。"
            "每次运行都从当前表格重新开始；应用时这段代码会记入工作日志。代码以本机 Python 的完整权限运行。"
        ),
        "en": (
            "df is a copy of the master QC list (rating result columns are read-only; easyqcid is text); "
            "pd, np, re, math, const (project constants) and custom functions are also available. You can "
            "add columns and change existing ones, but not add or remove rows, delete columns or change "
            "easyqcid. Every run starts again from the current table, and the code is recorded in the work "
            "journal when applied. The code runs with the full rights of Python on this computer."
        ),
    },
    "python.help.draft": {
        "zh_CN": (
            "df 是导入临时表的副本，还可用 pd、np、re、math、const（项目常量）和自定义函数。可以任意增删行列、"
            "改列名；应用后仍在临时表中，并入主表时一起写入，这段代码会记为一个临时区步骤。"
            "代码以本机 Python 的完整权限运行。"
        ),
        "en": (
            "df is a copy of the import draft; pd, np, re, math, const (project constants) and custom "
            "functions are also available. You can add or remove rows and columns and rename columns; the "
            "result stays in the draft until it is merged, and the code is recorded as a staging step. "
            "The code runs with the full rights of Python on this computer."
        ),
    },
    "python.help.results": {
        "zh_CN": (
            "df 是质控结果宽表的副本，还可用 pd、np、re、math、const（项目常量）和自定义函数。只能增加新列；"
            "新列只出现在结果视图中，用于导出，不会写入评分文件或总名单；结果刷新后需要重新运行。"
            "代码以本机 Python 的完整权限运行。"
        ),
        "en": (
            "df is a copy of the wide QC results table; pd, np, re, math, const (project constants) and "
            "custom functions are also available. You can only add columns; they appear in the results view "
            "for export and are not written to rating files or the master list. Run again after the results "
            "are refreshed. The code runs with the full rights of Python on this computer."
        ),
    },
    "python.output_placeholder": {
        "zh_CN": "运行输出：print 的内容和错误信息会显示在这里。",
        "en": "Run output: printed text and errors appear here.",
    },
    "python.placeholder.master": {
        "zh_CN": "# 例如：从 easyqcid 提取站点，再看各站点的行数\ndf['site'] = df['easyqcid'].str.extract(r'^([A-Z]+)')[0]\ndf['site'].value_counts()",
        "en": "# For example: extract the site from easyqcid, then count rows per site\ndf['site'] = df['easyqcid'].str.extract(r'^([A-Z]+)')[0]\ndf['site'].value_counts()",
    },
    "python.placeholder.draft": {
        "zh_CN": "# 例如：去掉重复行，统一列名\ndf = df.drop_duplicates()\ndf.columns = [c.strip().lower() for c in df.columns]",
        "en": "# For example: drop duplicate rows and tidy column names\ndf = df.drop_duplicates()\ndf.columns = [c.strip().lower() for c in df.columns]",
    },
    "python.placeholder.results": {
        "zh_CN": "# 例如：两位评分者的分数差\ndf['diff'] = df['Anat.r1.score1'] - df['Anat.r2.score1']",
        "en": "# For example: score difference between two raters\ndf['diff'] = df['Anat.r1.score1'] - df['Anat.r2.score1']",
    },
    "python.apply.master": {"zh_CN": "应用到总名单", "en": "Apply to master list"},
    "python.apply.draft": {"zh_CN": "应用到临时表", "en": "Apply to draft"},
    "python.apply.results": {"zh_CN": "添加到结果视图", "en": "Add to results view"},
    "python.run": {"zh_CN": "运行", "en": "Run"},
    "python.run_tip": {"zh_CN": "运行代码（Ctrl+Enter）", "en": "Run the code (Ctrl+Enter)"},
    "python.stop": {"zh_CN": "停止", "en": "Stop"},
    "python.history": {"zh_CN": "历史代码…", "en": "History…"},
    "python.running": {"zh_CN": "运行中…", "en": "Running…"},
    "python.stopping": {"zh_CN": "正在停止…", "en": "Stopping…"},
    "python.done": {"zh_CN": "完成 · {seconds} 秒", "en": "Done · {seconds} s"},
    "python.failed": {"zh_CN": "出错 · {seconds} 秒", "en": "Error · {seconds} s"},
    "python.stopped": {"zh_CN": "已停止", "en": "Stopped"},
    "python.stopped_note": {"zh_CN": "（已停止）", "en": "(Stopped)"},
    "python.output_truncated": {"zh_CN": "（输出过长，已截断）", "en": "(Output truncated)"},
    "python.load_failed": {"zh_CN": "无法载入表格", "en": "Could not load the table"},
    "python.no_run": {
        "zh_CN": "运行代码后，这里会显示将要应用的变化。",
        "en": "After a run, the changes to apply appear here.",
    },
    "python.fix_error": {
        "zh_CN": "代码出错或被停止，修改后重新运行。",
        "en": "The code failed or was stopped; fix it and run again.",
    },
    "python.no_changes": {
        "zh_CN": "df 与当前表格相同，没有需要应用的变化。",
        "en": "df matches the current table; nothing to apply.",
    },
    "python.code_edited": {
        "zh_CN": "（代码已修改，请重新运行后再应用）",
        "en": "(The code changed; run it again before applying)",
    },
    "python.will_add": {"zh_CN": "新增列：{columns}", "en": "New columns: {columns}"},
    "python.will_modify": {"zh_CN": "修改列：{columns}", "en": "Changed columns: {columns}"},
    "python.will_drop": {"zh_CN": "删除列：{columns}", "en": "Removed columns: {columns}"},
    "python.rows": {"zh_CN": "行：{before} → {after}", "en": "Rows: {before} → {after}"},
    "python.reordered": {"zh_CN": "调整了列顺序", "en": "Column order changed"},
    "python.confirm_modify": {
        "zh_CN": "将修改总名单中已有列的值：{columns}。\n这段代码会记入工作日志。确定应用？",
        "en": "This changes values in existing master-list columns: {columns}.\nThe code is recorded in the work journal. Apply now?",
    },
    "python.applied.master": {"zh_CN": "已应用 Python：{summary}", "en": "Python applied: {summary}"},
    "python.applied.draft": {"zh_CN": "已在临时表应用 Python：{summary}；尚未写入", "en": "Python applied to the draft: {summary}; not written yet"},
    "python.applied.results": {
        "zh_CN": "已添加到结果视图：{columns}（只用于查看和导出，刷新结果后需重新运行）",
        "en": "Added to the results view: {columns} (for viewing and export only; run again after refreshing results)",
    },
    "python.results_cleared": {
        "zh_CN": "结果已刷新，Python 添加的列（{columns}）已清除；可在新增列 › Python 的历史代码中重新运行",
        "en": "Results refreshed; the columns added by Python ({columns}) were cleared. Run the code again from New column › Python › History",
    },
    "python.results_stale": {
        "zh_CN": "结果在运行后已刷新，请重新运行后再添加",
        "en": "The results were refreshed after the run; run the code again before adding",
    },
    "journal.step.python": {
        "zh_CN": "运行 Python（{summary}）：\n{code}",
        "en": "Run Python ({summary}):\n{code}",
    },
    "cross.custom_functions_tab": {"zh_CN": "函数库", "en": "Function library"},
    "func.intro": {
        "zh_CN": (
            "这里是“新增列 › 高级公式”可用的全部函数，所有项目通用。内置函数的名字和计算方式固定，"
            "可以给它写备注；也可以用 Python 新建函数，和内置函数一样在公式中嵌套使用。"
        ),
        "en": (
            "Every function available in “New column › Advanced formula”, shared by all projects. "
            "Built-in functions have a fixed name and calculation, and you can add a note to them; "
            "you can also write new functions in Python and nest them like built-in ones."
        ),
    },
    "func.search_placeholder": {"zh_CN": "搜索函数名、用法或备注", "en": "Search names, usage or notes"},
    "func.category.all": {"zh_CN": "全部类别", "en": "All categories"},
    "func.category.custom": {"zh_CN": "自定义", "en": "Custom"},
    "func.category.text": {"zh_CN": "文本", "en": "Text"},
    "func.category.numeric": {"zh_CN": "数值", "en": "Numeric"},
    "func.category.aggregate": {"zh_CN": "统计", "en": "Statistics"},
    "func.category.path": {"zh_CN": "路径", "en": "Path"},
    "func.category.control": {"zh_CN": "条件与空值", "en": "Conditions and blanks"},
    "func.section": {"zh_CN": "{category} · {count}", "en": "{category} · {count}"},
    "func.no_match": {"zh_CN": "没有符合条件的函数", "en": "No matching functions"},
    "func.new": {"zh_CN": "新建函数 ▾", "en": "New function ▾"},
    "func.new_title": {"zh_CN": "新函数", "en": "New function"},
    "func.starter.blank_row": {"zh_CN": "空白函数（逐行）", "en": "Blank function (per row)"},
    "func.starter.blank_column": {"zh_CN": "空白函数（整列）", "en": "Blank function (whole column)"},
    "func.starter.tonumber": {
        "zh_CN": "示例：TONUMBER 带单位文本转数字",
        "en": "Example: TONUMBER, text with units to number",
    },
    "func.starter.contains_any": {
        "zh_CN": "示例：CONTAINS_ANY 包含任意关键词",
        "en": "Example: CONTAINS_ANY, contains any keyword",
    },
    "func.starter.zscore_by": {
        "zh_CN": "示例：ZSCORE_BY 组内 z 分数（整列）",
        "en": "Example: ZSCORE_BY, z-score within groups (whole column)",
    },
    "func.more": {"zh_CN": "更多 ▾", "en": "More ▾"},
    "func.import": {"zh_CN": "导入函数…", "en": "Import functions…"},
    "func.export": {"zh_CN": "导出自定义函数…", "en": "Export custom functions…"},
    "func.badge_builtin": {"zh_CN": "内置", "en": "Built-in"},
    "func.badge_custom": {"zh_CN": "自定义", "en": "Custom"},
    "func.badge_new": {"zh_CN": "未保存", "en": "Unsaved"},
    "func.badge_failed": {"zh_CN": "⚠ 不可用", "en": "⚠ Unavailable"},
    "func.badge_row": {"zh_CN": "逐行", "en": "Per row"},
    "func.badge_column": {"zh_CN": "整列", "en": "Whole column"},
    "func.edit": {"zh_CN": "编辑", "en": "Edit"},
    "func.collapse": {"zh_CN": "收起", "en": "Close"},
    "func.note_prefix": {"zh_CN": "备注：{note}", "en": "Note: {note}"},
    "func.example_line": {"zh_CN": "示例：{example}", "en": "Example: {example}"},
    "func.note": {"zh_CN": "备注", "en": "Note"},
    "func.builtin_note_placeholder": {
        "zh_CN": "例如：本组只用它处理 site 列",
        "en": "For example: we only use this for the site column",
    },
    "func.note_placeholder": {
        "zh_CN": "这个函数做什么、怎么用；会显示在公式编辑器里",
        "en": "What the function does and how to use it; shown in the formula editor",
    },
    "func.builtin_locked": {
        "zh_CN": "内置函数的名字和计算方式是固定的，只能修改备注。备注会显示在公式编辑器的函数说明里。",
        "en": "Built-in functions have a fixed name and calculation; only the note can be changed. The note is shown with the function in the formula editor.",
    },
    "func.clear_note": {"zh_CN": "清除备注", "en": "Clear note"},
    "func.save_note": {"zh_CN": "保存备注", "en": "Save note"},
    "func.name": {"zh_CN": "名称", "en": "Name"},
    "func.name_placeholder": {"zh_CN": "大写字母开头，例如 TONUMBER", "en": "Starts with a letter, e.g. TONUMBER"},
    "func.code": {
        "zh_CN": "Python 代码（一个 def；可直接用 re、math、np、pd，以本机 Python 的完整权限运行）",
        "en": "Python code (one def; re, math, np and pd are available; runs with the full rights of Python on this computer)",
    },
    "func.name_mismatch": {
        "zh_CN": "名称 {name} 和代码里的 def {code} 不一致",
        "en": "The name {name} does not match def {code} in the code",
    },
    "func.saved": {"zh_CN": "已保存 {name}，所有项目的高级公式都可以使用", "en": "Saved {name}; advanced formulas in every project can use it"},
    "func.unsaved_title": {"zh_CN": "尚未保存", "en": "Not saved"},
    "func.unsaved_text": {"zh_CN": "{name} 的修改还没有保存。要保存吗？", "en": "Changes to {name} are not saved yet. Save them?"},
    "func.unsaved_save": {"zh_CN": "保存", "en": "Save"},
    "func.unsaved_discard": {"zh_CN": "不保存", "en": "Don't save"},
    "func.unsaved_keep": {"zh_CN": "继续编辑", "en": "Keep editing"},
    "func.delete": {"zh_CN": "删除", "en": "Delete"},
    "func.delete_confirm": {
        "zh_CN": "删除自定义函数 {name}？用它生成过的列不受影响，但以后的公式不能再用它。",
        "en": "Delete custom function {name}? Columns it produced are kept, but formulas can no longer use it.",
    },
    "func.import_conflict": {
        "zh_CN": "这些函数已经存在：{names}。\n是：用文件中的版本替换；否：保留现有的，只导入其他函数。",
        "en": "These functions already exist: {names}.\nYes: replace them with the file's version; No: keep the existing ones and import the rest.",
    },
    "func.imported": {
        "zh_CN": "已导入 {count} 个函数，跳过 {skipped} 个",
        "en": "Imported {count} functions, skipped {skipped}",
    },
    "func.exported": {"zh_CN": "已导出到 {path}", "en": "Exported to {path}"},
    "func.column_mode": {"zh_CN": "按整列计算", "en": "Whole-column function"},
    "func.column_mode_tip": {
        "zh_CN": "不勾选：每行调用一次，空值行直接返回空，某行出错只标记这一行（可用 IFERROR 处理）。勾选：参数是整列数据（pandas Series），函数返回同样长度的一列，用于分组统计、站点内离群等跨行计算",
        "en": "Unchecked: called once per row; empty rows return empty and an error marks only that row (use IFERROR). Checked: arguments are whole columns (pandas Series) and the function returns a column of the same length, for cross-row calculations such as group statistics",
    },
    "func.mode_row": {"zh_CN": "逐行", "en": "per row"},
    "func.mode_column": {"zh_CN": "整列", "en": "whole column"},
    "func.usage": {"zh_CN": "公式中写作 {signature} · {mode}", "en": "Use in formulas as {signature} · {mode}"},
    "func.trial": {"zh_CN": "试算", "en": "Try"},
    "func.trial_run": {"zh_CN": "试算", "en": "Try"},
    "func.trial_placeholder_row": {
        "zh_CN": '参数，例如 "0.35mm"',
        "en": 'Arguments, e.g. "0.35mm"',
    },
    "func.trial_placeholder_column": {
        "zh_CN": '整列参数用列表，例如 [0.1, 0.3, 0.2], ["a", "a", "b"]',
        "en": 'Use lists for columns, e.g. [0.1, 0.3, 0.2], ["a", "a", "b"]',
    },
    "func.trial_bad_args": {
        "zh_CN": "参数写法不对（用 Python 字面量，逗号分隔）：{error}",
        "en": "Arguments must be Python literals separated by commas: {error}",
    },
    "func.save": {"zh_CN": "保存", "en": "Save"},
    "import.preview_count_all": {"zh_CN": "共 {total} 行", "en": "{total} rows"},
    "import.preview_count": {"zh_CN": "显示 {shown} / {total} 行", "en": "Showing {shown} of {total} rows"},
    "import.source_summary": {
        "zh_CN": "来源：{source} · {rows} 行 × {columns} 列",
        "en": "Source: {source} · {rows} rows × {columns} columns",
    },
    "import.match_summary": {"zh_CN": "匹配 {matched} · 新条目 {new}", "en": "Matched {matched} · new {new}"},
    "import.match_duplicate": {"zh_CN": "编号重复 {count}", "en": "Duplicate IDs {count}"},
    "import.match_blank": {"zh_CN": "编号为空 {count}", "en": "Blank IDs {count}"},
    "import.draft_empty": {
        "zh_CN": "还没有读取导入数据。选择来源后点「读取并预览」。",
        "en": "Nothing has been read yet. Choose a source, then click Read and preview.",
    },
    "import.draft_steps": {
        "zh_CN": "已做的整理（{count} 步）：{steps}",
        "en": "Tidy-up so far ({count} steps): {steps}",
    },
    "import.draft_no_steps": {
        "zh_CN": "还没有整理。在「预览与整理」窗口里可以筛选、排序、新增列、删除行；这些只改导入草稿，不改质控总名单。",
        "en": "No tidy-up yet. In Preview and tidy up you can filter, sort, add columns or delete rows; this changes only the import draft, not the Master QC list.",
    },
    "import.empty_title": {"zh_CN": "还没有导入数据", "en": "Nothing imported yet"},
    "import.empty_hint": {
        "zh_CN": "选择文件、文件夹或直接输入名单，点「读取并预览」后，全部行会显示在这里，可先整理再写入质控总名单。",
        "en": "Choose a file or folder, or type a list, then click Read and preview. Every row appears here so you can tidy it before writing to the Master QC list.",
    },
    "derive.preview_empty_title": {"zh_CN": "还没有预览", "en": "No preview yet"},
    "derive.preview_empty_hint": {
        "zh_CN": "点「预览结果」，对全部行计算这一列，出错和为空的行会单独标出。",
        "en": "Click Preview results to compute this column for every row; rows with errors or empty results are marked.",
    },
    "derive.preview_python_hint": {
        "zh_CN": "运行代码后，这里显示新增或改动的列。",
        "en": "Run the code to see the added or changed columns here.",
    },
    "language.label": {"zh_CN": "语言", "en": "Language"},
    "language.switch_to_english": {
        "zh_CN": "将界面切换为英文",
        "en": "Switch the interface to English",
    },
    "language.switch_to_chinese": {
        "zh_CN": "将界面切换为中文",
        "en": "Switch the interface to Chinese",
    },
    "navigation.collapse": {
        "zh_CN": "收起导航",
        "en": "Collapse navigation",
    },
    "navigation.expand": {
        "zh_CN": "展开导航",
        "en": "Expand navigation",
    },
    "settings.accessible": {
        "zh_CN": "外部查看器执行设置",
        "en": "External viewer execution settings",
    },
    "settings.button": {"zh_CN": "设置", "en": "Settings"},
    "settings.button_description": {
        "zh_CN": "设置外部查看器命令执行方式",
        "en": "Configure external viewer command execution",
    },
    "settings.cancel": {"zh_CN": "取消", "en": "Cancel"},
    "settings.direct_detail": {
        "zh_CN": "直接启动程序并传入参数；管道、重定向和命令连接符不会被解释。",
        "en": (
            "Launch the program with its arguments directly; pipes, redirection "
            "and command chaining are not interpreted."
        ),
    },
    "settings.direct_title": {
        "zh_CN": "直接执行（shell=False）",
        "en": "Direct execution (shell=False)",
    },
    "settings.no_gate": {
        "zh_CN": (
            "EasyQC 不限制可执行程序名称或后缀。Shell 模式会按当前操作系统的 "
            "Shell 规则解释整条命令。"
        ),
        "en": (
            "EasyQC does not restrict executable names or suffixes. Shell mode "
            "interprets the complete command using the current operating system."
        ),
    },
    "settings.open_action": {
        "zh_CN": "打开跨项目设置",
        "en": "Open cross-project settings",
    },
    "settings.save": {"zh_CN": "保存", "en": "Save"},
    "settings.shell_detail": {
        "zh_CN": "通过系统 Shell 执行完整命令，支持管道、重定向、变量展开和命令连接。",
        "en": (
            "Run the complete command through the system Shell, including pipes, "
            "redirection, variable expansion and command chaining."
        ),
    },
    "settings.shell_title": {
        "zh_CN": "Shell 执行（shell=True）",
        "en": "Shell execution (shell=True)",
    },
    "settings.title": {"zh_CN": "设置", "en": "Settings"},
    "settings.viewer_group": {
        "zh_CN": "外部查看器命令",
        "en": "External viewer commands",
    },
    "settings.viewer_intro": {
        "zh_CN": "选择 EasyQC 启动外部图像查看器时使用的命令执行方式。",
        "en": (
            "Choose how EasyQC executes commands when launching external image "
            "viewers."
        ),
    },
    "cross.add_constant": {"zh_CN": "添加模板", "en": "Add template"},
    "cross.add_from_template": {
        "zh_CN": "从模板添加",
        "en": "Add from template",
    },
    "cross.add_score": {"zh_CN": "添加评分项", "en": "Add score"},
    "cross.add_command_group": {
        "zh_CN": "添加命令组",
        "en": "Add command group",
    },
    "cross.command_group": {
        "zh_CN": "命令组 {index}",
        "en": "Command group {index}",
    },
    "cross.command_group_editor": {
        "zh_CN": "命令组 {index} 的命令模板",
        "en": "Command template for group {index}",
    },
    "cross.command_direct_hint": {
        "zh_CN": "直接启动程序；不会解释管道、重定向或 Shell 变量。",
        "en": "Start the program directly; pipes, redirection and Shell variables are not interpreted.",
    },
    "cross.command_shell_hint": {
        "zh_CN": "使用系统 Shell 执行脚本；仅运行你理解并信任的命令。",
        "en": "Run the script with the system Shell; only run commands you understand and trust.",
    },
    "cross.command_groups_hint": {
        "zh_CN": "每组独立选择执行方式，未知占位符保持原样。各组独立启动；有先后依赖或共享临时变量的命令请放在同一个 Shell 组。",
        "en": "Choose an execution mode for each group. Unknown placeholders are preserved. Groups launch independently; keep dependent commands or shared Shell variables in the same Shell group.",
    },
    "cross.remove_command_group": {
        "zh_CN": "删除命令组",
        "en": "Remove command group",
    },
    "cross.move_command_group_up": {
        "zh_CN": "上移命令组",
        "en": "Move command group up",
    },
    "cross.move_command_group_down": {
        "zh_CN": "下移命令组",
        "en": "Move command group down",
    },
    "cross.no_command_groups": {
        "zh_CN": "还没有命令组：该模块将只记录评分，不启动查看器",
        "en": (
            "No command group yet: this module records ratings "
            "without launching a viewer"
        ),
    },
    "cross.move_score_down": {
        "zh_CN": "下移评分项",
        "en": "Move score down",
    },
    "cross.move_score_up": {
        "zh_CN": "上移评分项",
        "en": "Move score up",
    },
    "cross.add_tag": {"zh_CN": "添加标签", "en": "Add tag"},
    "cross.cancel": {"zh_CN": "取消", "en": "Cancel"},
    "cross.copy_constant_title": {
        "zh_CN": "从常量模板添加",
        "en": "Add from constant template",
    },
    "cross.copy_module_title": {
        "zh_CN": "从质控模块模板添加",
        "en": "Add from QC module template",
    },
    "cross.copy_to_project": {
        "zh_CN": "添加到项目",
        "en": "Add to project",
    },
    "cross.constant_name": {
        "zh_CN": "常量名",
        "en": "Constant name",
    },
    "cross.constant_value": {
        "zh_CN": "模板值",
        "en": "Template value",
    },
    "cross.constants_tab": {
        "zh_CN": "常量模板",
        "en": "Constant templates",
    },
    "cross.delete_constant": {
        "zh_CN": "删除选中模板",
        "en": "Delete selected template",
    },
    "cross.delete_module": {
        "zh_CN": "删除模块",
        "en": "Delete module",
    },
    "cross.delete_module_confirm": {
        "zh_CN": "删除选中的质控模块模板？项目中的既有副本不会改变。",
        "en": (
            "Delete the selected QC module template? Existing project copies "
            "will not change."
        ),
    },
    "cross.discard": {"zh_CN": "放弃更改", "en": "Discard changes"},
    "cross.execution_mode_label": {
        "zh_CN": "命令执行方式",
        "en": "Execution mode",
    },
    "cross.export_module": {
        "zh_CN": "导出模块",
        "en": "Export module",
    },
    "cross.import_module": {
        "zh_CN": "导入模块",
        "en": "Import module",
    },
    "cross.json_files": {
        "zh_CN": "JSON 文件 (*.json)",
        "en": "JSON files (*.json)",
    },
    "cross.label": {"zh_CN": "显示标签", "en": "Display label"},
    "cross.language_en": {"zh_CN": "English", "en": "English"},
    "cross.language_group": {
        "zh_CN": "界面语言",
        "en": "Interface language",
    },
    "cross.language_intro": {
        "zh_CN": "选择界面显示语言。切换立即生效并自动保存。",
        "en": (
            "Choose the interface language. Switching applies immediately "
            "and is saved automatically."
        ),
    },
    "cross.language_tab": {"zh_CN": "语言", "en": "Language"},
    "cross.language_zh": {"zh_CN": "中文", "en": "中文"},
    "cross.module_editor": {
        "zh_CN": "模块编辑",
        "en": "Module editor",
    },
    "cross.module_editor_accessible": {
        "zh_CN": "质控模块模板编辑器",
        "en": "QC module template editor",
    },
    "cross.module_label_placeholder": {
        "zh_CN": "界面中显示的名称",
        "en": "Name shown in the interface",
    },
    "cross.module_list": {
        "zh_CN": "模块模板",
        "en": "Module templates",
    },
    "cross.module_name_placeholder": {
        "zh_CN": "模块名称（内部 ID）",
        "en": "Module name (internal ID)",
    },
    "cross.module_name_required": {
        "zh_CN": "模块名称不能为空",
        "en": "Module name is required",
    },
    "cross.module_rater_placeholder": {
        "zh_CN": "可留空，复制后仍可修改",
        "en": "Optional and editable after copying",
    },
    "cross.modules_tab": {
        "zh_CN": "质控模块模板",
        "en": "QC module templates",
    },
    "cross.name": {"zh_CN": "名称", "en": "Name"},
    "cross.new_module": {
        "zh_CN": "新建模块",
        "en": "New module",
    },
    "cross.no_constants": {
        "zh_CN": "还没有常量模板",
        "en": "No constant templates yet",
    },
    "cross.no_modules": {
        "zh_CN": "还没有质控模块模板",
        "en": "No QC module templates yet",
    },
    "cross.page_accessible": {
        "zh_CN": "EasyQC 跨项目设置",
        "en": "EasyQC cross-project settings",
    },
    "cross.rater": {"zh_CN": "质控员", "en": "Rater"},
    "cross.refresh": {"zh_CN": "刷新", "en": "Refresh"},
    "cross.remove_score": {
        "zh_CN": "删除评分项",
        "en": "Remove score",
    },
    "cross.remove_tag": {
        "zh_CN": "删除标签",
        "en": "Remove tag",
    },
    "cross.save_changes": {
        "zh_CN": "保存更改",
        "en": "Save changes",
    },
    "cross.save_module": {
        "zh_CN": "保存模块",
        "en": "Save module",
    },
    "cross.score_label": {
        "zh_CN": "评分项",
        "en": "Score label",
    },
    "cross.score_values": {
        "zh_CN": "选项（逗号分隔）",
        "en": "Options (comma-separated)",
    },
    "cross.scores": {"zh_CN": "评分项", "en": "Scores"},
    "cross.search_constants": {
        "zh_CN": "搜索常量名或值",
        "en": "Search names or values",
    },
    "cross.tag_label": {"zh_CN": "标签", "en": "Tag label"},
    "cross.tags": {"zh_CN": "标签", "en": "Tags"},
    "module_tags.add_title": {
        "zh_CN": "添加标签",
        "en": "Add tag",
    },
    "module_tags.blank_error": {
        "zh_CN": "标签不能为空",
        "en": "Tag label cannot be blank",
    },
    "module_tags.edit_accessible": {
        "zh_CN": "编辑标签 {label}",
        "en": "Edit tag {label}",
    },
    "module_tags.edit_title": {
        "zh_CN": "编辑标签",
        "en": "Edit tag",
    },
    "module_tags.label_prompt": {
        "zh_CN": "标签名称",
        "en": "Tag label",
    },
    "module_tags.remove_accessible": {
        "zh_CN": "删除标签 {label}",
        "en": "Remove tag {label}",
    },
    "cross.template_source": {
        "zh_CN": "选择模板",
        "en": "Select template",
    },
    "cross.value": {"zh_CN": "值", "en": "Value"},
    "cross.viewer": {
        "zh_CN": "外部图像查看器",
        "en": "External image viewer",
    },
    "cross.viewer_control": {
        "zh_CN": "重新启动前关闭由 EasyQC 管理的查看器",
        "en": "Close EasyQC-managed viewers before restarting",
    },
    "cross.viewer_placeholder": {
        "zh_CN": "查看器命令模板，例如：freeview {{image}} --title {{easyqcid}}",
        "en": (
            "Viewer command template, for example: "
            "freeview {{image}} --title {{easyqcid}}"
        ),
    },
    "empty.constants.hint": {
        "zh_CN": "在上方填写常量名和值；启动命令中可用 ${{name}} 引用。",
        "en": "Enter a name and value above, then use ${{name}} in launch commands.",
    },
    "empty.constants.title": {
        "zh_CN": "还没有项目常量",
        "en": "No project constants yet",
    },
    "empty.modules.hint": {
        "zh_CN": "使用“新建模块”“导入模块”或“从模板添加”创建质控任务。",
        "en": "Create a QC task with New module, Import module or Add from template.",
    },
    "empty.modules.title": {
        "zh_CN": "还没有质控模块",
        "en": "No QC modules yet",
    },
    "empty.projects.hint": {
        "zh_CN": "使用“新建项目”创建，或用“导入项目”登记已有的 EasyQC 项目目录。",
        "en": "Use New project to create one, or Import project to register an existing EasyQC project folder.",
    },
    "empty.projects.title": {
        "zh_CN": "还没有登记项目",
        "en": "No projects yet",
    },
    "nav.constants": {"zh_CN": "常量设置", "en": "Constants"},
    "nav.cross_project": {
        "zh_CN": "跨项目设置",
        "en": "Cross-project settings",
    },
    "nav.import": {"zh_CN": "质控名单导入", "en": "QC list import"},
    "nav.modules": {"zh_CN": "质控模块", "en": "QC modules"},
    "nav.pre_qc": {"zh_CN": "质控总名单", "en": "Master QC list"},
    "nav.projects": {"zh_CN": "项目管理", "en": "Project management"},
    "nav.results": {"zh_CN": "质控结果", "en": "QC results"},
    "qc.header.shortcuts": {
        "zh_CN": "{save_next} 保存并下一个 · {previous} / {next} 切换条目",
        "en": "{save_next} save and next · {previous} / {next} switch item",
    },
    "qc.header.shortcuts_scores": {
        "zh_CN": (
            "数字键 {keys} 快速评分 · {save_next} 保存并下一个 · "
            "{previous} / {next} 切换条目"
        ),
        "en": (
            "Press {keys} to rate · {save_next} save and next · "
            "{previous} / {next} switch item"
        ),
    },
    "qc.score.key_hint": {"zh_CN": "键盘 {keys}", "en": "Keys {keys}"},
    "startup.version": {"zh_CN": "版本 {version}", "en": "Version {version}"},
    "startup.accessible": {"zh_CN": "EasyQC 启动", "en": "EasyQC startup"},
    "startup.loading_project": {
        "zh_CN": "正在加载项目数据…",
        "en": "Loading project data…",
    },
    "startup.preparing": {
        "zh_CN": "正在准备工作区…",
        "en": "Preparing workspace…",
    },
    "startup.subtitle": {
        "zh_CN": "可靠质控，专注工作本身。",
        "en": "Reliable quality control, focused on the work.",
    },
    "status.project_loaded": {
        "zh_CN": "已加载项目：{project_name}",
        "en": "Project loaded: {project_name}",
    },
    "table.filter.remove": {
        "zh_CN": "移除筛选 {summary}",
        "en": "Remove filter {summary}",
    },
    "table.sort.ascending": {"zh_CN": "升序", "en": "Ascending"},
    "table.sort.descending": {"zh_CN": "降序", "en": "Descending"},
    "table.sort.tooltip": {
        "zh_CN": "排序优先级 {priority} · {direction}",
        "en": "Sort priority {priority} · {direction}",
    },
}


# Existing v6 widgets predate the catalog. This explicit compatibility registry
# lets them participate in runtime switching while owners are migrated to stable
# message keys. Longer phrases are applied before shorter terms.
SOURCE_TRANSLATIONS: Mapping[str, str] = {
    "工作日志": "Journal",
    "为当前条目写工作日志": "Write a journal entry about the current item",
    "写工作日志…": "Write journal entry…",
    "公式": "Formula",
    "新增列方式": "New column mode",
    "评分者名单": "Rater list",
    "随机种子": "Random seed",
    "例如：张三, 李四, 王五, 赵六": "e.g. Alice, Bob, Carol, Dave",
    "按当前表格行顺序编号分组（建议先排序），生成从 1 开始的组号。":
        "Groups are numbered over the current row order (sort first), "
        "starting from 1.",
    "请输入非空列名": "Please enter a non-empty column name",
    "当前表格不能新增编组列": "This table cannot add a grouping column",
    "当前表格不能分配评分者": "This table cannot assign raters",
    "编组任务没有返回正确的列名": "The grouping task did not return the column name",
    "评分者分配任务没有返回成功结果": "The rater assignment task did not succeed",
    "编组": "Grouping",
    "覆盖同名列": "Overwrite existing column",
    "覆盖同名列(以当前数据重新计算并替换现有值)": (
        "Overwrite existing column (recompute and replace values with current data)"
    ),
    "评分者分配": "Rater assignment",
    "每组行数": "Rows per group",
    "分组方式": "Grouping mode",
    "顺序": "Sequential",
    "倒序": "Reverse",
    "随机": "Random",
    "顺序：按当前表格行顺序编号分组（建议先排序）；倒序：从最后一行开始编号；"
    "随机：成员随机进入各组，每组人数相同。":
        "Sequential: number groups over the current row order (sort first); "
        "Reverse: numbering starts at the last row; Random: members are "
        "randomly assigned so every group has the same size.",
    "评分者（逗号分隔）": "Raters (comma-separated)",
    "每图评分人数": "Raters per image",
    "随机种子（可选）": "Random seed (optional)",
    "分配结果列名": "Assignment column",
    "预览前20行": "Preview first 20 rows",
    "生成分配表": "Generate assignment table",
    "按当前表格行顺序编号分组（建议先排序），数据值和评分记录保持不变。":
        "Groups are numbered over the current row order (sort first); "
        "data values and ratings are preserved.",
    "每张图像随机分配给多位评分者（每图不重复），总量在评分者之间均衡；"
    "选择分层列后每层内部也均衡（分层列有空值的行会报错）。"
    "结果导出为独立分配表（easyqcid 会按每图人数重复出现），不写回质控前名单。":
        "Each image is randomly assigned to several distinct raters with "
        "balanced totals; with a stratum column selected, every stratum is "
        "balanced as well (rows with a blank stratum value raise an error). "
        "The result is exported to a standalone assignment table (easyqcid "
        "repeats per rater); it is never written back to the pre-QC list.",
    "分层列（可选）": "Stratum column (optional)",
    "分层列": "Stratum column",
    "（不分层）": "(no stratification)",
    "Shell 语法警告": "Shell syntax warning",
    "仍要保存该模块吗？": "Save this module anyway?",
    "MULTICMD 前缀写法需要 Shell 解释器：请将模块切换为 shell 模式，或移除 MULTICMD 之前的命令": (
        "MULTICMD prefixes require Shell execution. Switch this group to Shell "
        "or remove the commands before MULTICMD."
    ),
    "留空则每次随机": "Leave empty for a fresh random draw",
    "请输入评分者名单": "Please enter the rater list",
    "每图人数不能超过评分者数": "Raters per image cannot exceed the number of raters",
    "随机种子必须是整数": "Random seed must be an integer",
    "复制": "Copy",
    "命令输出": "Command output",
    "打开质控页": "Open QC page",
    "仅执行命令": "Execute command only",
    "打开质控页并执行命令": "Open QC page and execute command",
    "命令或项目任务正在启动，请稍候": "A command or project task is starting. Please wait.",
    "结果关联": "Result associations",
    "关联规则": "Association rules",
    "添加规则": "Add rule",
    "删除规则": "Delete rule",
    "关联名称": "Association name",
    "来源模块": "Source module",
    "来源评分者": "Source rater",
    "来源匹配列": "Source match column",
    "目标匹配列": "Target match column",
    "来源筛选…": "Source filter…",
    "目标筛选…": "Target filter…",
    "选择来源字段并填写新列名；关联只读，不会复制或修改评分。": "Select source fields and name the new columns. Associations are read-only and do not copy or modify ratings.",
    "新增规则后配置关联；应用时保存全部规则。": "Add a rule to configure associations; Apply saves all rules.",
    "启用": "Enabled",
    "来源字段": "Source field",
    "输出列名": "Output column name",
    "新关联": "New association",
    "关联规则名称、模块、评分者和匹配列不能为空": "Association name, module, rater and match columns are required",
    "至少选择一个来源字段并填写输出列名": "Select at least one source field and provide its output column name",
    "输出列名不能重复或覆盖现有列": "Output column names must be unique and cannot replace existing columns",
    "EasyQC 功能导航": "EasyQC feature navigation",
    "EasyQC 当前功能页": "Current EasyQC page",
    "EasyQC 表格预览": "EasyQC table preview",
    "EasyQC 工作区": "EasyQC workspace",
    "向右滚动": "Scroll right",
    "向左滚动": "Scroll left",
    "向上滚动": "Scroll up",
    "向下滚动": "Scroll down",
    "EasyQC 质控控制器窗口": "EasyQC QC controller window",
    "EasyQC 质控控制器": "EasyQC QC controller",
    "仅查看，不修改评分": "View only; ratings cannot be changed",
    "质控标签": "QC tag",
    "质控备注": "QC notes",
    "尚未打开项目，请在“项目管理”中创建或导入项目。": (
        "No project is open. Create or import one in Project management."
    ),
    "只读质控结果；筛选、排序和列设置作用于完整结果。": (
        "Read-only QC results. Filters, sorting and column settings apply to "
        "the complete result."
    ),
    "只读名单；筛选和排序作用于完整结果。": (
        "Read-only list. Filters and sorting apply to the complete result."
    ),
    "查看总名单": "View master list",
    "查看筛选名单": "View filtered list",
    "写入前会校验 easyqcid、重复行和字段冲突；失败不会修改原名单。": (
        "Before writing, EasyQC validates easyqcid, duplicate rows and field "
        "conflicts. A failure leaves the original list unchanged."
    ),
    "支持算术、比较以及 abs、round、isna、notna、fillna、contains、"
    "startswith、endswith、isin；不支持 Python 代码或 SQL。": (
        "Supports arithmetic, comparisons, abs, round, isna, notna, fillna, "
        "contains, startswith, endswith and isin. Python code and SQL are not supported."
    ),
    "勾选要显示的列；固定列始终位于表格最前面。": (
        "Select columns to show. Pinned columns always stay at the start of the table."
    ),
    "从上到下依次应用排序规则。": "Sort rules are applied from top to bottom.",
    "排序优先级": "Sort priority",
    "使用质控总名单中的已有列生成普通新列": (
        "Create a regular new column from existing Master QC list columns"
    ),
    "使用导入草稿中的已有列生成普通新列": (
        "Create a regular new column from existing import-draft columns"
    ),
    "使用已有列生成新列": "Create a new column from existing columns",
    "使用导入草稿中的已有列或固定值生成普通新列": (
        "Create a regular new column from an existing import-draft column or "
        "a fixed value"
    ),
    "仅删除当前导入草稿；评分记录不会被删除": (
        "Delete only from the current import draft; rating records are retained"
    ),
    "删除当前单元格所在的导入草稿列；评分记录不会被删除": (
        "Delete the import-draft column containing the current cell; rating "
        "records are retained"
    ),
    "使用已有列或固定值生成新列": (
        "Create a new column from an existing column or fixed value"
    ),
    "放弃当前未保存的质控修改并关闭 EasyQC？": (
        "Discard the unsaved QC changes and close EasyQC?"
    ),
    "放弃当前未保存的质控修改并关闭？": (
        "Discard the unsaved QC changes and close?"
    ),
    "请先保存或放弃当前质控修改，再打开其他名单": (
        "Save or discard the current QC changes before opening another list."
    ),
    "请先保存或放弃当前质控修改，再切换项目": (
        "Save or discard the current QC changes before switching projects."
    ),
    "请先保存或放弃当前质控修改，再刷新项目": (
        "Save or discard the current QC changes before refreshing the project."
    ),
    "请先保存或放弃当前质控修改，再刷新结果": (
        "Save or discard the current QC changes before refreshing results."
    ),
    "请先保存或放弃当前模块更改，再设置或清除质控名单筛选": (
        "Save or discard the module changes before changing its QC-list filter."
    ),
    "重新启动前关闭由 EasyQC 管理的查看器": (
        "Close viewers managed by EasyQC before relaunching"
    ),
    "查看器命令模板，例如：freeview {image} --title {easyqcid}": (
        "Viewer command template, for example: freeview {image} --title {easyqcid}"
    ),
    "写入：质控总名单": "Write to Master QC list",
    "写入质控总名单": "Write to Master QC list",
    "质控名单筛选事务正在完成，请稍候": (
        "The QC-list filter transaction is finishing. Please wait."
    ),
    "模块质控名单筛选事务正在完成，请稍候": (
        "The module QC-list filter transaction is finishing. Please wait."
    ),
    "另一项质控名单筛选任务仍在运行": (
        "Another QC-list filter task is still running."
    ),
    "另一项质控名单任务仍在运行": "Another QC-list task is still running.",
    "另一项名单导入任务仍在运行": "Another list import task is still running.",
    "另一项配置任务仍在运行": "Another configuration task is still running.",
    "另一项项目加载任务仍在运行": "Another project load is still running.",
    "项目配置任务仍在运行，请稍后重试": (
        "A project configuration task is still running. Try again shortly."
    ),
    "项目内容已改变；请先保存或放弃当前质控修改，再刷新": (
        "The project changed. Save or discard the current QC changes before refreshing."
    ),
    "外部图像查看器命令模板": "External image viewer command template",
    "外部图像查看器": "External image viewer",
    "质控名单筛选摘要": "QC-list filter summary",
    "质控名单筛选错误": "QC-list filter error",
    "质控名单导入错误": "QC list import error",
    "删除导入草稿选中行": "Delete selected import-draft rows",
    "删除导入草稿当前列": "Delete current import-draft column",
    "删除质控总名单选中行": "Delete selected Master QC list rows",
    "删除质控总名单当前列": "Delete current Master QC list column",
    "按条件删除导入草稿行": "Delete import-draft rows by condition",
    "使用筛选条件删除当前导入草稿行；评分记录不会被删除": (
        "Delete current import-draft rows with filter conditions; "
        "rating records will be retained"
    ),
    "选择删除导入草稿列": "Select import-draft columns to delete",
    "从列清单选择一个或多个导入草稿列；评分记录不会被删除": (
        "Select one or more import-draft columns from the list; "
        "rating records will be retained"
    ),
    "按条件删除质控总名单行": "Delete Master QC list rows by condition",
    "选择删除质控总名单列": "Select Master QC list columns to delete",
    "按条件删除行": "Delete rows by condition",
    "按条件删除行…": "Delete rows by condition…",
    "按筛选条件删除表格行": "Delete table rows by filter conditions",
    "设置要删除行必须满足的条件。空条件不能执行删除。": (
        "Set the conditions that rows must match for deletion. "
        "An empty condition cannot delete rows."
    ),
    "删除匹配行": "Delete matching rows",
    "确认删除条件草稿": "Confirm row-deletion conditions",
    "取消删除行": "Cancel row deletion",
    "重置删除行条件": "Reset row-deletion conditions",
    "至少添加一个删除条件": "Add at least one deletion condition.",
    "选择要删除的表格列": "Select table columns to delete",
    "勾选要删除的列；可以一次删除多列。": (
        "Check the columns to delete; multiple columns can be deleted at once."
    ),
    "搜索可删除列": "Search deletable columns",
    "要删除的表格列": "Table columns to delete",
    "删除列错误": "Column-deletion error",
    "删除所选列": "Delete checked columns",
    "确认删除所选列": "Confirm checked-column deletion",
    "取消删除列": "Cancel column deletion",
    "清除删除列选择": "Clear column-deletion selection",
    "至少选择一个要删除的列": "Select at least one column to delete.",
    "写入方式": "Write mode",
    "质控名单写入方式": "QC-list write mode",
    "冲突处理": "Conflict handling",
    "质控名单冲突处理": "QC-list conflict handling",
    "按 easyqcid 合并列": "Merge columns by easyqcid",
    "追加行": "Append rows",
    "替换现有名单": "Replace current list",
    "保留已有值": "Keep existing values",
    "用导入值更新": "Update from imported values",
    "去除重复": "Remove duplicates",
    "用导入行替换": "Replace with imported rows",
    "写入方式：{mode}；冲突处理：{policy}。": "Import mode: {mode}; conflict policy: {policy}.",
    "同名列对齐，新列保留；新行缺少的字段留空。": "Align matching columns and keep new columns; missing fields in new rows are left blank.",
    "重复编号：只更新导入表提供的列（含空值），未提供的列保留旧值。": "Duplicate IDs: update supplied columns (including blanks); keep existing values in omitted columns.",
    "重复编号整行跳过，不补写新字段。": "Skip duplicate rows entirely, without filling their new fields.",
    "现有评分记录不会被删除。是否继续？": "Existing rating records will not be deleted. Continue?",
    "匹配 {matched} · 新增 {added} · 草稿问题 {issues} · 重复行 {duplicates} · {policy} · 新增列 {columns}": "Matched {matched} · new {added} · draft issues {issues} · duplicate rows {duplicates} · {policy} · new columns {columns}",
    "确认写入质控总名单": "Confirm Master QC list write",
    "重复列 {overlap} · {policy} · 新增列 {columns}": "Shared columns {overlap} · {policy} · new columns {columns}",
    "{policy} · 新增列 {columns}": "{policy} · new columns {columns}",
    "替换现有名单 · {before} 行 → {after} 行": "Replace current list · {before} → {after} rows",
    "请选择匹配列（对应 easyqcid）": "Choose the match column (for easyqcid)",
    "请先选择匹配列：导入表中哪一列对应 easyqcid": "Choose the match column first: which import column holds easyqcid",
    "没匹配上的行": "Unmatched rows",
    "作为新条目加入": "Add as new entries",
    "忽略": "Ignore",
    "匹配列": "Match column",
    "对应 easyqcid 的匹配列": "Match column for easyqcid",
    "导入表中的哪一列对应质控总名单的 easyqcid；写入时这一列的值作为 easyqcid。": (
        "Which import column corresponds to easyqcid in the Master QC list; its values are written as easyqcid."
    ),
    "选择对应 easyqcid 的列": "Choose the column for easyqcid",
    "忽略首尾空格": "Ignore surrounding spaces",
    "忽略大小写": "Ignore case",
    "大小写不同的编号也算同一条；匹配上的行沿用质控总名单里原来的写法。": (
        "IDs that differ only in case match; matched rows keep the Master QC list's spelling."
    ),
    "选择要写入质控总名单的列": "Choose the columns written to the Master QC list",
    "只在预览中显示这些行；再点一次显示全部": "Show only these rows in the preview; click again to show all",
    "查看会改动的值…": "Show values that change…",
    "匹配 {count}": "Matched {count}",
    "新条目 {count}": "New {count}",
    "编号重复 {count}": "Duplicate IDs {count}",
    "编号为空 {count}": "Blank IDs {count}",
    "只在名单里 {count}": "Only in list {count}",
    "质控总名单中有、导入表中没有的条目：{ids}": "Entries in the Master QC list but not in the import: {ids}",
    "质控总名单的条目都在导入表中": "Every Master QC list entry is in the import",
    "写入的列：全部 {count} 列": "Columns written: all {count}",
    "写入的列：{written}/{total} 列": "Columns written: {written}/{total}",
    "预览显示全部 {count} 行": "Preview shows all {count} rows",
    "预览只显示“{tag}”的 {count} 行；再点一次显示全部": "Preview shows only the {count} “{tag}” rows; click again to show all",
    "匹配": "Matched",
    "新条目": "New",
    "编号重复": "Duplicate IDs",
    "编号为空": "Blank IDs",
    "写入的列": "Columns to write",
    "只写入勾选的列；不勾选的列留在导入表中，不写入质控总名单。": (
        "Only checked columns are written; unchecked columns stay in the import and are not written."
    ),
    "全不选": "Select none",
    "会改动的已有值": "Existing values that change",
    "共 {count} 处：{columns}": "{count} cells: {columns}",
    "{column} {count} 处": "{column} {count} cells",
    "写入不会改动质控总名单中已有的值。": "Writing changes no existing values in the Master QC list.",
    "原来的值": "Current value",
    "导入后的值": "Value after import",
    "只显示前 {count} 处": "Only the first {count} cells are shown",
    "不会改动质控总名单中已有的值。": "No existing values in the Master QC list change.",
    "等 {count} 列": " and more ({count} columns)",
    "将改动已有值 {count} 处：{columns}": "{count} existing values change: {columns}",
    "例如 {identity} 的 {column}：{old} → {new}": "For example {column} of {identity}: {old} → {new}",
    "可以先用“查看会改动的值…”查看全部。": "Use “Show values that change…” to see all of them first.",
    "（空）": "(blank)",
    "、": ", ",
    "名单删除状态": "List deletion status",
    "质控名单导入": "QC list import",
    "质控名单筛选信息仍在加载": "QC-list filter information is still loading.",
    "质控名单筛选窗口返回了无效草稿": (
        "The QC-list filter dialog returned an invalid draft."
    ),
    "质控名单筛选任务返回了无效结果": (
        "The QC-list filter task returned an invalid result."
    ),
    "质控名单筛选保存任务返回了无效结果": (
        "Saving the QC-list filter returned an invalid result."
    ),
    "质控名单筛选保存结果与所选模块不一致": (
        "The saved QC-list filter does not match the selected module."
    ),
    "质控名单筛选准备任务返回了无效结果": (
        "Preparing the QC-list filter returned an invalid result."
    ),
    "质控名单筛选准备结果已失效": (
        "The prepared QC-list filter result is no longer current."
    ),
    "质控名单筛选所属的控制器或项目上下文已变化": (
        "The controller or project context for this QC-list filter has changed."
    ),
    "质控候选工作流任务返回了无效结果": (
        "The candidate QC workflow task returned an invalid result."
    ),
    "质控候选工作流结果已失效": "The candidate QC workflow is no longer current.",
    "所选模块已变化，请重新打开质控名单筛选": (
        "The selected module changed. Reopen its QC-list filter."
    ),
    "所选记录不在当前视图中": "The selected record is not in the current view.",
    "所选记录引用已失效，请重新选择": (
        "The selected record is no longer current. Select it again."
    ),
    "请先选择要删除的导入草稿行": "Select import-draft rows to delete first.",
    "请先选择要删除的质控总名单行": "Select Master QC list rows to delete first.",
    "请先选择要删除列中的一个单元格": (
        "Select a cell in the column to delete first."
    ),
    "当前表格不能删除名单行": "Rows cannot be deleted from this table.",
    "当前表格不能删除名单列": "Columns cannot be deleted from this table.",
    "删除行窗口返回了无效条件": (
        "The row-deletion dialog returned invalid conditions."
    ),
    "删除列窗口返回了无效选择": (
        "The column-deletion dialog returned an invalid selection."
    ),
    "删除条件没有匹配任何质控总名单行": (
        "The deletion conditions matched no Master QC list rows."
    ),
    "当前没有可删除的质控总名单列": (
        "There are no deletable Master QC list columns."
    ),
    "名单行删除返回了无效结果": "Row deletion returned an invalid result.",
    "名单列删除返回了无效结果": "Column deletion returned an invalid result.",
    "另一项名单删除任务仍在运行": "Another list deletion is still running.",
    "名单删除失败": "List deletion failed",
    "正在删除名单…": "Deleting list data…",
    "重命名列": "Rename column",
    "原列名": "Current column name",
    "新列名": "New column name",
    "只修改列名，数据值和评分记录保持不变。": "Only the column name changes; values and rating records are preserved.",
    "请输入不同的非空新列名": "Enter a different, non-empty column name.",
    "新列名已存在": "The new column name already exists.",
    "新列名与常量冲突": "The new column name conflicts with a constant.",
    "正在重命名列…": "Renaming column…",
    "导入草稿列已重命名；尚未写入": "Import-draft column renamed; not yet written to the master list.",
    "列已重命名；评分记录已保留": "Column renamed; rating records preserved.",
    "列重命名失败": "Column rename failed",
    "名单已变化，请重新打开重命名列": "The list has changed. Reopen Rename column.",
    "导入草稿已变化，请重新打开重命名列": "The import draft has changed. Reopen Rename column.",
    "所选模块已不存在，请重新选择": "The selected module no longer exists. Select it again.",
    "未知占位符保持原样；多行脚本、分号和重定向需将本模块设为 Shell 执行。": "Unknown placeholders are preserved. For multi-line scripts, command separators and redirection, set this module to Shell execution.",
    "名单删除正在完成，请稍候": (
        "List deletion is finishing. Please wait."
    ),
    "所选名单行包含重复 easyqcid": (
        "The selected list rows contain duplicate easyqcid values."
    ),
    "当前没有可维护的质控总名单": (
        "There is no current Master QC list to maintain."
    ),
    "项目数据正在刷新，请稍后重试": (
        "Project data is refreshing. Try again shortly."
    ),
    "已应用视图发生变化，请重新打开视图设置后再试。": (
        "The applied view changed. Reopen View settings and try again."
    ),
    "表格导出任务仍在运行": "A table export is still running.",
    "后台表格导出任务返回了无效回执": (
        "The background table export returned an invalid receipt."
    ),
    "后台表格查询返回了无效结果": (
        "The background table query returned an invalid result."
    ),
    "当前表格不能写入新增列": "This table cannot write a new column.",
    "新增列保存任务没有返回正确的列名": (
        "Saving the new column did not return the expected column name."
    ),
    "新增列名必须是不含空格或标点的有效字段名": (
        "The new column name must be a valid field name without spaces or punctuation."
    ),
    "新增列表达式不能为空": "The new-column expression cannot be empty.",
    "新增列名不能为空": "The new column name cannot be empty.",
    "新增列预览来源必须是表格": "The new-column preview source must be a table.",
    "当前结果中没有 easyqcid 列": "The current result has no easyqcid column.",
    "easyqcid 必须保持在第一列、可见且固定": (
        "easyqcid must remain first, visible and pinned."
    ),
    "easyqcid 必须保持为第一列": "easyqcid must remain the first column.",
    "固定列必须组成连续的前置列区": (
        "Pinned columns must form one continuous leading block."
    ),
    "隐藏列或固定列列表中包含重复项": (
        "The hidden or pinned column list contains duplicates."
    ),
    "列设置中包含重复列": "Column settings contain duplicate columns.",
    "全选": "Select all",
    "取消全选": "Deselect all",
    "显示全部非固定列": "Show all non-pinned columns",
    "隐藏全部非固定列": "Hide all non-pinned columns",
    "列设置窗口返回了无效草稿": (
        "The column settings dialog returned an invalid draft."
    ),
    "排序窗口返回了无效草稿": "The sort dialog returned an invalid draft.",
    "筛选窗口返回了无效草稿": "The filter dialog returned an invalid draft.",
    "筛选最多包含": "A filter can contain at most",
    "每个筛选组最多包含": "Each filter group can contain at most",
    "排序规则数不能超过列数": (
        "The number of sort rules cannot exceed the number of columns."
    ),
    "每一列只能用于一条排序规则：": "Each column can be used by only one sort rule:",
    "项目目录不存在": "Project directory does not exist",
    "无法打开项目目录": "Cannot open project directory",
    "项目预览信息不可用": "Project preview information is unavailable",
    "项目打开请求未被接受": "The project-open request was not accepted.",
    "项目加载任务返回了无效快照": (
        "The project load task returned an invalid snapshot."
    ),
    "项目加载失败": "Project load failed",
    "名单写入任务返回了无效表格": "The list write task returned an invalid table.",
    "名单预览任务返回了无效结果": (
        "The list preview task returned an invalid result."
    ),
    "名单读取任务缺少导入草稿": "The list read task has no import draft.",
    "模块导入任务返回了无效模块列表": (
        "The module import task returned an invalid module list."
    ),
    "质控结果刷新请求未启动": "The QC-results refresh did not start.",
    "当前只读表格不能打开质控": "This read-only table cannot start QC.",
    "当前状态无法启动质控": "QC cannot start in the current state.",
    "当前质控控制器已关闭": "The current QC controller is closed.",
    "启动失败：当前界面无法启动质控": (
        "Start failed: this window cannot start QC."
    ),
    "启动失败：质控启动请求未被接受": (
        "Start failed: the QC start request was not accepted."
    ),
    "保存后的质控名单与候选工作流不一致": (
        "The saved QC list does not match the candidate workflow."
    ),
    "质控名单候选控制器不存在": "The candidate QC-list controller is missing.",
    "质控名单候选缺少筛选表达式": (
        "The candidate QC list has no filter expression."
    ),
    "取消登记 {name}？项目文件不会被删除。": (
        "Unregister {name}? Project files will not be deleted."
    ),
    "新建 EasyQC 项目": "Create EasyQC project",
    "选择 EasyQC 项目目录": "Select EasyQC project folder",
    "选择包含名单目录的文件夹": "Select the folder containing list files",
    "选择 CSV、TSV、Excel、TXT 或 LIST 文件": (
        "Select a CSV, TSV, Excel, TXT or LIST file"
    ),
    "导入质控模块": "Import QC module",
    "导出质控模块": "Export QC module",
    "删除质控模块": "Delete QC module",
    "命令执行方式": "Execution mode",
    "直接执行（shell=False）": "Direct execution (shell=False)",
    "Shell 执行（shell=True）": "Shell execution (shell=True)",
    "新建项目": "New project",
    "导入项目": "Import project",
    "复制项目…": "Clone project…",
    "复制为新项目…": "Clone as new project…",
    "正在复制项目…": "Cloning project…",
    "项目复制完成": "Project cloned",
    "打开项目": "Open project",
    "项目管理": "Project management",
    "项目列表": "Projects",
    "项目信息": "Project details",
    "项目名称": "Project name",
    "项目目录": "Project folder",
    "当前打开": "Open now",
    "最近打开": "Recently opened",
    "已登记": "Registered",
    "尚未加载项目": "No project loaded",
    "刷新项目": "Refresh project",
    "打开目录": "Open folder",
    "取消登记": "Unregister",
    "取消项目登记": "Unregister project",
    "常量设置": "Constants",
    "常量名": "Constant name",
    "常量值": "Value",
    "添加常量": "Add constant",
    "搜索常量名或值": "Search name or value",
    "搜索常量": "Search constants",
    "质控总名单": "Master QC list",
    "质控结果": "QC results",
    "质控模块": "QC modules",
    "已有质控记录": "Existing QC records",
    "没有可用的质控模块": "No QC modules are available",
    "没有已有质控记录": "No existing QC records",
    "此模块将以只读模式打开": "This module will open read-only",
    "该条目不在此模块的独立质控名单中": (
        "This item is not in the module's independent QC list"
    ),
    "当前表格不能打开质控菜单": "This table cannot open the QC menu.",
    "当前质控表格不能打开质控菜单": (
        "The current QC table cannot open the QC menu."
    ),
    "模块列表": "Modules",
    "模块编辑": "Module editor",
    "模块名称（内部 ID）": "Module name (internal ID)",
    "显示标签": "Display label",
    "质控员（留空为只读）": "Rater (leave blank for read-only)",
    "基本信息": "Basic information",
    "评分项": "Rating items",
    "选项（逗号分隔）": "Options (comma-separated)",
    "外部图像查看器": "External image viewer",
    "新建模块": "New module",
    "导入模块": "Import module",
    "导出模块": "Export module",
    "存为模板": "Save as template",
    "另存为新模块": "Save as new module",
    "覆盖模块模板": "Overwrite module template",
    "保存模块模板": "Save module template",
    "覆盖常量模板": "Overwrite constant template",
    "保存常量模板": "Save constant template",
    "模板服务不可用，无法保存模块模板": (
        "Template service unavailable; cannot save the module template"
    ),
    "模板服务不可用，无法保存常量模板": (
        "Template service unavailable; cannot save the constant template"
    ),
    "常量模板已保存": "Constant template saved",
    "删除常量": "Delete constant",
    "删除模块": "Delete module",
    "保存模块": "Save module",
    "放弃更改": "Discard changes",
    "启动质控": "Start QC",
    "设置筛选": "Set filter",
    "清除筛选": "Clear filter",
    "全部名单": "Entire list",
    "未选择模块": "No module selected",
    "请先保存模块": "Save the module first",
    "质控名单": "QC list",
    "只读": "Read only",
    "只读模式": "Read-only mode",
    "上一个": "Previous",
    "下一个": "Next",
    "保存并下一个": "Save and next",
    "保存": "Save",
    "序号": "No.",
    "评分": "Rating",
    "未评": "Not rated",
    "标签": "Tags",
    "备注": "Notes",
    "填写简短备注…": "Add a short note…",
    "筛选": "Filter",
    "排序": "Sort",
    "列显示": "Columns",
    "新增列": "New column",
    "刷新结果": "Refresh results",
    "切换为长表": "Switch to long view",
    "切换为宽表": "Switch to wide view",
    "将质控结果切换为长表": "Switch QC results to long view",
    "将质控结果切换为宽表": "Switch QC results to wide view",
    "导出…": "Export…",
    "查找": "Find",
    "搜索 easyqcid": "Search easyqcid",
    "上一页": "Previous page",
    "下一页": "Next page",
    "每页": "Per page",
    "每页行数必须是正整数；留空显示全部行": (
        "Rows per page must be a positive integer; leave blank to show every row"
    ),
    "留空显示全部": "blank shows all",
    "确定": "OK",
    "视图设置": "View settings",
    "关闭": "Close",
    "重置": "Reset",
    "取消": "Cancel",
    "应用": "Apply",
    "筛选行": "Filter rows",
    "排序行": "Sort rows",
    "列设置": "Column settings",
    "添加组": "Add group",
    "添加条件": "Add condition",
    "删除组": "Remove group",
    "组间关系": "Between groups",
    "组内关系": "Within group",
    "满足全部": "Match all",
    "满足任一": "Match any",
    "满足全部组": "Match all groups",
    "满足任一组": "Match any group",
    "列": "Column",
    "条件": "Condition",
    "值": "Value",
    "选项": "Options",
    "等于": "Equals",
    "不等于": "Does not equal",
    "包含": "Contains",
    "开头为": "Starts with",
    "结尾为": "Ends with",
    "为空": "Is empty",
    "不为空": "Is not empty",
    "公式为真": "Formula is true",
    "用公式排序…": "Sort by formula…",
    "例如 ABS([fd_mean] - 0.3)": "For example ABS([fd_mean] - 0.3)",
    "按公式的结果排序，写法与“新增列 › 高级公式”相同；只影响当前视图，不改表格。": (
        "Sort by the formula's result, written like “New column › Advanced formula”; "
        "only the current view changes, not the table."
    ),
    "排序规则太多": "Too many sort rules",
    "公式条件不能为空": "The formula condition is empty",
    "排序公式不能为空": "The sort formula is empty",
    "多列排序不能重复使用同一列": "A column can be used only once when sorting",
    "多列排序不能重复使用同一个公式": "A formula can be used only once when sorting",
    "使用了自定义函数": "Custom functions used",
    "公式函数备注": "Formula function note",
    "用公式筛选…": "Filter by formula…",
    '例如 [fd_mean] > 0.5 AND [site] = "A"': 'For example [fd_mean] > 0.5 AND [site] = "A"',
    "写法与“新增列 › 高级公式”相同，结果为真的行会保留；"
    "可以使用内置函数和“设置 › 函数库”中的自定义函数。": (
        "Written like “New column › Advanced formula”; rows where it is true are "
        "kept. Built-in functions and custom functions from “Settings › Function "
        "library” can be used."
    ),
    "大于": "Greater than",
    "大于或等于": "Greater than or equal",
    "小于": "Less than",
    "小于或等于": "Less than or equal",
    "属于": "Is one of",
    "不属于": "Is not one of",
    "范围": "Range",
    "从": "From",
    "到": "To",
    "添加排序": "Add sort",
    "优先级": "Priority",
    "方向": "Direction",
    "升序": "Ascending",
    "降序": "Descending",
    "上移": "Move up",
    "下移": "Move down",
    "删除": "Delete",
    "清空": "Clear",
    "搜索列": "Search columns",
    "固定": "Pin",
    "取消固定": "Unpin",
    "新列名": "New column name",
    "计算表达式": "Expression",
    "生成列": "Create column",
    "使用快捷模板或 EasyQC 公式生成新列": (
        "Create a new column with a quick template or EasyQC Formula"
    ),
    "例如：scan_key 或 QC 分组": "For example: scan_key or QC group",
    "快捷模板和高级公式共用同一套计算规则，只写入最终普通列。"
    "需要的函数没有时，可以在“设置 › 函数库”里用 Python 添加。": (
        "Quick templates and advanced formulas use the same calculation rules; "
        "only the final ordinary column is written. If a function you need is "
        "missing, add it in Python under Settings › Function library."
    ),
    "新增列公式编辑器": "New-column formula editor",
    "预览新增列结果和逐行错误": (
        "Preview the new-column result and row errors"
    ),
    "新增列前二十行公式预览": (
        "First twenty rows of the new-column formula preview"
    ),
    "确认计算完整数据并写入新列": (
        "Calculate the full data and write the new column"
    ),
    "EasyQC 公式编辑器": "EasyQC Formula editor",
    "公式输入方式": "Formula input mode",
    "快捷模板": "Quick templates",
    "高级公式": "Advanced formula",
    "快捷公式模板": "Quick formula templates",
    "快捷模板类型": "Quick-template type",
    "模板": "Template",
    "快捷模板参数": "Quick-template parameters",
    "生成公式": "Generate formula",
    "用快捷模板生成公式": "Generate a formula from the quick template",
    "固定值类型": "Fixed-value type",
    "固定值内容": "Fixed-value content",
    "固定布尔值": "Fixed Boolean value",
    "固定值必须是整数": "Fixed value must be an integer",
    "固定值必须是小数": "Fixed value must be a decimal number",
    "请输入固定数值": "Enter a fixed number",
    "固定数值格式无效": "The fixed-number format is invalid",
    "类型": "Type",
    "连接两列": "Concatenate two columns",
    "连接左列": "Left column for concatenation",
    "连接分隔文本": "Concatenation separator text",
    "连接右列": "Right column for concatenation",
    "左列": "Left column",
    "中间文本": "Separator text",
    "右列": "Right column",
    "按分隔符提取": "Extract by delimiter",
    "提取来源列": "Extraction source column",
    "提取分隔符": "Extraction delimiter",
    "提取位置": "Extraction position",
    "来源列": "Source column",
    "保留": "Keep",
    "分隔符之前": "Before delimiter",
    "分隔符之后": "After delimiter",
    "条件生成": "Conditional value",
    "条件来源列": "Condition source column",
    "条件比较符": "Condition comparison operator",
    "条件比较文本": "Condition comparison text",
    "条件成立文本": "Text when true",
    "条件不成立文本": "Text when false",
    "比较": "Compare",
    "等于文本": "Text to match",
    "成立时": "When true",
    "不成立时": "When false",
    "文本清理与大小写": "Text cleanup and case",
    "文本清理来源列": "Text-cleanup source column",
    "文本清理方式": "Text-cleanup operation",
    "处理": "Operation",
    "去除首尾空白": "Trim leading and trailing whitespace",
    "转为大写": "Convert to uppercase",
    "转为小写": "Convert to lowercase",
    "去空白并转大写": "Trim and convert to uppercase",
    "去空白并转小写": "Trim and convert to lowercase",
    "数值计算": "Numeric calculation",
    "数值计算左列": "Left column for numeric calculation",
    "数值运算符": "Numeric operator",
    "数值计算右值类型": "Right-value type for numeric calculation",
    "数值计算右列": "Right column for numeric calculation",
    "数值计算固定数值": "Fixed value for numeric calculation",
    "运算": "Operator",
    "右值类型": "Right-value type",
    "固定数值": "Fixed number",
    "例如：12 或 0.5": "For example: 12 or 0.5",
    "随机数": "Random numbers",
    "种子": "Seed",
    "随机种子": "Random seed",
    "换一个种子": "Generate another seed",
    "生成并显示另一个随机种子": "Generate and display another random seed",
    "随机种子必须是 0 到 4294967295 之间的整数": (
        "Random seed must be an integer from 0 to 4294967295"
    ),
    "当前公式": "Current formula",
    "公式只计算当前表格中的值；除内置函数（含 REGEX 正则函数）外，还可以使用“设置 › 函数库”中用 Python 添加的函数。": (
        "The formula calculates only values in the current table. Besides the "
        "built-in functions (including the REGEX functions), you can use functions "
        "added in Python under Settings › Function library."
    ),
    "当前 EasyQC 公式": "Current EasyQC Formula",
    '例如：IF([site] = "A", UPPER([filename]), [filename])': (
        'For example: IF([site] = "A", UPPER([filename]), [filename])'
    ),
    "请输入公式": "Enter a formula",
    "公式语法状态": "Formula syntax status",
    "高级公式插入工具": "Advanced formula insertion tools",
    "要插入的表格列": "Table column to insert",
    "插入列": "Insert column",
    "在光标处插入所选列": "Insert the selected column at the cursor",
    "表格列": "Table column",
    "要插入的公式函数": "Formula function to insert",
    "插入函数": "Insert function",
    "在光标处插入所选函数": "Insert the selected function at the cursor",
    "函数": "Function",
    "函数说明": "Function details",
    "公式函数签名": "Formula function signature",
    "公式函数说明": "Formula function description",
    "公式函数示例": "Formula function example",
    "VALUE 无法转换为数值": "VALUE cannot convert the value to a number",
    "IF 条件需要布尔值": "IF condition requires Boolean values",
    "除数不能为零": "The divisor cannot be zero",
    "FIND 未找到文本": "FIND cannot find the requested text",
    "公式缺少运算对象": "The formula is missing an operand",
    "公式不能为空": "The formula cannot be empty",
    "公式没有产生有效表达式": (
        "The formula did not produce a valid expression"
    ),
    "现有列（双击插入）": "Existing columns (double-click to insert)",
    "预览结果": "Preview",
    "例如：scan_key": "For example: scan_key",
    "选择已有列或固定值作为起始值，再按顺序添加转换步骤。路径操作只处理单元格文本，"
    "不会读取文件；配方和中间结果不会保存。": (
        "Choose an existing column or fixed value as the starting value, then "
        "add transformations in order. "
        "Path operations process cell text only and never read files; recipes "
        "and intermediate values are not saved."
    ),
    "新增列转换步骤编辑器": "New-column transformation editor",
    "前 20 行预览": "First 20 rows",
    "新增列前二十行预览": "First twenty rows of the new-column preview",
    "起始值": "Starting value",
    "新增列起始值": "Starting value for the new column",
    "新增列已有来源列": "Existing source column for the new column",
    "已有列": "Existing column",
    "行": "Row",
    "新增列错误": "New-column error",
    "确认生成并写入新列": "Create and write the new column",
    "取消新增列": "Cancel new column",
    "主要来源列": "Primary source column",
    "新增列主要来源列": "Primary source column for the new column",
    "添加步骤": "Add step",
    "添加所选转换步骤": "Add the selected transformation step",
    "转换步骤（从上到下执行）": "Transformation steps (run top to bottom)",
    "有序转换步骤": "Ordered transformation steps",
    "步骤设置": "Step settings",
    "文本 · 去除首尾空格": "Text · Trim whitespace",
    "文本 · 转为小写": "Text · Convert to lowercase",
    "文本 · 转为大写": "Text · Convert to uppercase",
    "文本 · 单词首字母大写": "Text · Title case",
    "文本 · 计算长度": "Text · Length",
    "文本 · 替换固定内容": "Text · Replace literal text",
    "文本 · 删除前缀": "Text · Remove prefix",
    "文本 · 删除后缀": "Text · Remove suffix",
    "提取 · 按位置截取": "Extract · Slice by position",
    "提取 · 分隔后取一段": "Extract · Split and take segment",
    "提取 · 取分隔符之前": "Extract · Text before delimiter",
    "提取 · 取分隔符之后": "Extract · Text after delimiter",
    "提取 · 取两个标记之间": "Extract · Text between markers",
    "路径文本 · 文件名": "Path text · File name",
    "路径文本 · 上级路径": "Path text · Parent path",
    "路径文本 · 扩展名": "Path text · Extension",
    "路径文本 · 去掉最后一个扩展名": "Path text · Remove last extension",
    "组合 · 在前面添加": "Combine · Prepend",
    "组合 · 在后面添加": "Combine · Append",
    "数值 · 转为数值": "Number · Convert to number",
    "数值 · 加": "Number · Add",
    "数值 · 减": "Number · Subtract",
    "数值 · 乘": "Number · Multiply",
    "数值 · 除": "Number · Divide",
    "数值 · 绝对值": "Number · Absolute value",
    "数值 · 四舍五入": "Number · Round",
    "空值 · 填充空值": "Missing · Fill missing values",
    "条件 · 根据判断生成值": "Condition · Generate a value",
    "替换为": "Replace with",
    "前缀": "Prefix",
    "后缀": "Suffix",
    "起始位置": "Start position",
    "结束位置": "End position",
    "分隔符": "Delimiter",
    "段序号（从 0 开始）": "Segment index (starting at 0)",
    "起始标记": "Start marker",
    "结束标记": "End marker",
    "添加内容": "Value to add",
    "加数": "Addend",
    "减数": "Subtrahend",
    "乘数": "Multiplier",
    "除数": "Divisor",
    "小数位数": "Decimal places",
    "填充值": "Fill value",
    "判断方式": "Condition",
    "比较对象": "Compare with",
    "条件成立": "When true",
    "条件不成立": "When false",
    "当前步骤值": "Current step value",
    "其他列": "Another column",
    "固定值": "Fixed value",
    "使用上一步的结果": "Use the previous step result",
    "文本": "Text",
    "整数": "Integer",
    "小数": "Decimal",
    "布尔值": "Boolean",
    "空值": "Blank",
    "输入固定值": "Enter a fixed value",
    "添加并选择一个步骤后，可在这里设置参数。\n"
    "不添加步骤时会直接使用起始值。": (
        "Add and select a step to configure it here.\n"
        "With no steps, the starting value is used directly."
    ),
    "遇到错误时停止": "Stop on error",
    "错误行置空": "Set error rows to blank",
    "错误行保留本步输入": "Keep this step's input for error rows",
    "错误处理": "Error handling",
    "留空表示不限": "Leave blank for no limit",
    "大于等于": "Greater than or equal",
    "小于等于": "Less than or equal",
    "以此开头": "Starts with",
    "以此结尾": "Ends with",
    "操作": "Actions",
    "刷新": "Refresh",
    "浏览…": "Browse…",
    "文件夹": "Folder",
    "文件": "File",
    "文件夹读取": "Folder reading",
    "直接下一级文件夹": "Immediate child folders",
    "模式匹配": "Pattern matching",
    "目标类型": "Target type",
    "文件夹和文件": "Folders and files",
    "匹配方式": "Match method",
    "开头是": "Starts with",
    "结尾是": "Ends with",
    "通配符": "Wildcard",
    "正则": "Regular expression",
    "匹配模式": "Match pattern",
    "输入名称匹配模式": "Enter a name pattern",
    "查找范围": "Search scope",
    "直接下一级": "Immediate children",
    "指定层级": "Exact level",
    "所有层级": "All levels",
    "层级": "Level",
    "父路径": "Parent path",
    "输出相对父路径": "Output relative parent path",
    "相对父路径字段名": "Relative-parent field name",
    "直接输入": "Direct input",
    "读取并预览": "Read and preview",
    "导入方式": "Import mode",
    "导入来源": "Import source",
    "导入草稿": "Import draft",
    "新增列预览": "Column preview",
    "点「运行」后，新增或改动的列可以在单独窗口中查看。": "After you click Run, the added or changed columns can be viewed in a separate window.",
    "查看全部行…": "View all rows…",
    "在单独窗口中查看新增列全部行预览": "View every row of the new-column preview in a separate window",
    "在可最大化的窗口中查看每一行的结果和错误": "See every row's result and error in a window you can maximize",
    "点「预览结果」对全部行计算；结果和逐行错误在单独窗口中查看。": "Click Preview results to compute every row; see results and row errors in a separate window.",
    "预览与整理…": "Preview and tidy up…",
    "在独立窗口中查看全部行，并筛选、排序、新增列或删除行；只改导入草稿": "See every row in a separate window and filter, sort, add columns or delete rows; only the import draft changes",
    "导入草稿：查看与整理": "Import draft: view and tidy up",
    "这里的整理只改导入草稿；写入在「质控名单导入」页面完成。": "Changes here affect only the import draft; write to the list from the QC list import page.",
    "按 easyqcid 合并列": "Merge columns by easyqcid",
    "追加行": "Append rows",
    "增加空行": "Add blank row",
    "删除选中行": "Delete selected rows",
    "清空导入数据": "Clear import data",
    "写入前需包含 easyqcid": "easyqcid is required before writing",
    "预览（全部行）": "Preview (all rows)",
    "显示全部行": "All rows",
    "只看出错的行": "Rows with errors",
    "只看结果为空的行": "Rows with empty results",
    "预览显示哪些行": "Rows shown in the preview",
    "对全部行计算并预览新增列结果和逐行错误": "Compute the new column for every row and preview results and row errors",
    "新增列全部行预览": "New column preview of every row",
    "收起": "Collapse",
    "更换来源…": "Change source…",
    "收起导入来源，把空间留给预览": "Fold the import source to give the preview more room",
    "新窗口查看": "Open in window",
    "在可最大化的独立窗口中查看导入预览": "View the import preview in a separate window that can be maximized",
    "写入设置": "Write settings",
    "展开或收起写入方式、匹配列和写入的列": "Show or hide the write mode, match column and written columns",
    "导入预览": "Import preview",
    "前 10 行预览": "First 10 rows",
    "名称": "Name",
    "状态": "Status",
    "目录": "Folder",
    "错误": "Error",
    "日志记录受限": "Limited logging",
    "配置错误": "Configuration error",
    "项目操作错误": "Project action error",
    "项目状态": "Project status",
    "表格操作错误": "Table action error",
    "质控操作错误": "QC action error",
    "质控结果错误": "QC results error",
    "新增列错误": "New-column error",
    "筛选编辑错误": "Filter error",
    "排序草稿错误": "Sort draft error",
    "列设置草稿错误": "Column-settings draft error",
    "正在准备工作区…": "Preparing workspace…",
    "正在加载项目数据…": "Loading project data…",
    "正在加载项目…": "Loading project…",
    "正在加载配置…": "Loading configuration…",
    "正在刷新质控结果…": "Refreshing QC results…",
    "正在读取导入预览…": "Reading import preview…",
    "正在搜索导入预览…": "Searching import preview…",
    "正在写入质控总名单…": "Writing Master QC list…",
    "正在计算…": "Calculating…",
    "正在应用…": "Applying…",
    "正在等待筛选保存…": "Waiting for the filter to be saved…",
    "刷新中…": "Refreshing…",
    "导出完成": "Export complete",
    "导出失败": "Export failed",
    "导出已取消": "Export cancelled",
    "配置已加载": "Configuration loaded",
    "项目已加载": "Project loaded",
    "项目导入完成": "Project import complete",
    "质控模块导入完成": "QC module import complete",
    "质控结果已刷新": "QC results refreshed",
    "已应用筛选": "Filter applied",
    "已应用视图": "View applied",
    "未选择记录": "No record selected",
    "没有可显示的质控总名单。": "No Master QC list records to display.",
    "没有可显示的质控结果": "No QC results to display.",
    "请输入精确的 easyqcid": "Enter an exact easyqcid",
    "没有匹配的 easyqcid": "No matching easyqcid",
    "请选择要打开的项目": "Select a project to open.",
    "请先打开项目": "Open a project first.",
    "请先启动质控": "Start QC first.",
    "请先选择一行": "Select a row first.",
    "请先读取导入数据": "Read import data first.",
    "请先保存当前修改，再进入只读模式": (
        "Save the current changes before entering read-only mode."
    ),
    "尚未保存": "Unsaved changes",
    "质量": "Quality",
    "差,一般,好": "Poor,Fair,Good",
    "需要复核": "Needs review",
    "EasyQC 项目配置": "EasyQC project configuration",
    "已登记项目": "Registered project",
    "配置任务状态": "Configuration task status",
    "直接输入名单": "Direct-entry list",
    "为质控总名单新增列": "Add a column to the Master QC list",
    "为导入草稿新增列": "Add a column to the import draft",
    "仅在导入单列数据时使用": "Use only when importing one data column",
    "例如 easyqcid 或 scanner_model": "For example: easyqcid or scanner_model",
    "单列字段名": "Single-column field name",
    "可滚动质控名单导入页": "Scrollable QC list import page",
    "导入来源路径": "Import source path",
    "尚未读取导入数据": "No import data has been read",
    "搜索导入预览": "Search import preview",
    "搜索预览": "Search preview",
    "用空格、逗号或换行分隔": "Separate with spaces, commas or new lines",
    "EasyQC 表格工作区": "EasyQC table workspace",
    "表格与视图设置": "Table and view settings",
    "表格视图设置": "Table view settings",
    "表格视图设置错误": "Table view settings error",
    "筛选、排序和列设置草稿": "Filter, sort and column-setting draft",
    "可滚动表格视图草稿": "Scrollable table-view draft",
    "表格列顺序与可见性": "Table column order and visibility",
    "表格操作": "Table actions",
    "表格导出状态": "Table export status",
    "表格横向滚动": "Horizontal table scroll",
    "表格纵向滚动": "Vertical table scroll",
    "表格行数": "Table row count",
    "关闭表格视图设置": "Close table view settings",
    "应用表格视图草稿": "Apply table-view draft",
    "取消表格视图编辑": "Cancel table-view editing",
    "重置全部视图草稿": "Reset all view drafts",
    "取消导出": "Cancel export",
    "搜索表格列": "Search table columns",
    "添加筛选组": "Add filter group",
    "分组筛选编辑器": "Grouped filter editor",
    "筛选组之间的关系": "Relationship between filter groups",
    "启用": "Enabled",
    "无需填写值": "No value required",
    "每行一个值": "One value per line",
    "固定所选列": "Pin selected column",
    "取消固定所选列": "Unpin selected column",
    "上移所选列": "Move selected column up",
    "下移所选列": "Move selected column down",
    "添加排序规则": "Add sort rule",
    "清空排序规则": "Clear sort rules",
    "查找精确 easyqcid": "Find exact easyqcid",
    "项目常量": "Project constants",
    "常量操作错误": "Constant action error",
    "取消编辑": "Cancel editing",
    "质控模块列表": "QC module list",
    "质控模块编辑操作": "QC module edit actions",
    "质控模块质控员": "QC module rater",
    "当前质控模块": "Current QC module",
    "模块条目操作": "Module row actions",
    "添加评分项": "Add rating item",
    "删除评分项": "Delete rating item",
    "添加标签": "Add tag",
    "删除标签": "Delete tag",
    "设置质控名单筛选": "Set QC-list filter",
    "清除质控名单筛选": "Clear QC-list filter",
    "质控启动状态": "QC start status",
    "质控结果表格": "QC results table",
    "质控结果表格工具": "QC results table tools",
    "导出当前质控结果视图": "Export current QC-results view",
    "搜索精确 easyqcid": "Search exact easyqcid",
    "选择导入文件夹": "Select import folder",
    "选择导入文件": "Select import file",
    "所有文件 (*)": "All files (*)",
    "项目加载错误": "Project loading error",
    "项目加载失败；请返回项目管理页重新加载。": (
        "Project loading failed. Return to project management and reload the project."
    ),
    "名单文件 (*.csv *.tsv *.xlsx *.xls *.txt *.list)": (
        "List files (*.csv *.tsv *.xlsx *.xls *.txt *.list)"
    ),
    "选择项目上级目录": "Select project parent folder",
    "选择 EasyQC 项目目录": "Select EasyQC project folder",
    "新建 EasyQC 项目": "Create EasyQC project",
    "项目名称": "Project name",
    "导入质控模块": "Import QC module",
    "导出质控模块": "Export QC module",
    "JSON 文件 (*.json)": "JSON files (*.json)",
    "CSV 文件 (*.csv)": "CSV files (*.csv)",
    "导出当前表格视图": "Export current table view",
    "正在取消导出…": "Cancelling export…",
    "导出位置必须是文件路径": "The export destination must be a file path.",
    "选择列": "Choose columns",
    "选择表格列": "Choose table columns",
    "应用筛选草稿": "Apply filter draft",
    "取消筛选编辑": "Cancel filter editing",
    "重置筛选草稿": "Reset filter draft",
    "筛选表格行": "Filter table rows",
    "应用排序草稿": "Apply sort draft",
    "取消排序编辑": "Cancel sort editing",
    "清空排序草稿": "Clear sort draft",
    "排序表格行": "Sort table rows",
    "应用列设置草稿": "Apply column-settings draft",
    "取消列设置编辑": "Cancel column-settings editing",
    "恢复默认列设置": "Restore default column settings",
    "例如：age + 1": "For example: age + 1",
    "例如：age_next": "For example: age_next",
    "确认生成并写入新列": "Create and write the new column",
    "新增列前十行预览": "First ten rows of the new-column preview",
    "可用于表达式的现有列": "Existing columns available to the expression",
    "预览新增列结果": "Preview new-column result",
    "新增列计算表达式": "New-column expression",
    "取消新增列": "Cancel new column",
    "新增列状态": "New-column status",
    "EasyQC 启动": "EasyQC startup",
    "EasyQC 质控总名单": "EasyQC Master QC list",
    "确认删除": "Confirm deletion",
    "删除行": "Delete rows",
    "删除列": "Delete columns",
    "界面语言": "Interface language",
    "质控工作台": "Quality control workspace",
    "筛选组": "Filter group",
    "排序列": "Sort column",
    "排序方向": "Sort direction",
    "数值": "Number",
    "是": "Yes",
    "否": "No",
    "编辑": "Edit",
    "启动失败": "Start failed",
    "未知错误": "Unknown error",
    "质控总名单为空": "The Master QC list is empty.",
    "配置任务失败": "Configuration task failed",
    "名单导入任务失败": "List import task failed",
    "筛选不可用": "Filtering unavailable",
    "只读导入预览": "Read-only import preview",
    "项目列表操作": "Project-list actions",
    "项目信息操作": "Project-detail actions",
    "模块列表操作": "Module-list actions",
    "模块编辑操作": "Module-edit actions",
    "模块保存操作": "Module-save actions",
    "质控模块名称": "QC module name",
    "质控模块显示标签": "QC module display label",
    "固定 easyqcid 列": "Pinned easyqcid column",
    "刷新质控结果": "Refresh QC results",
    "正在导入项目…": "Importing project…",
    "正在导入质控模块…": "Importing QC module…",
    "正在保存模块模板…": "Saving module template…",
    "模块模板已保存": "Module template saved",
    "正在导出质控模块…": "Exporting QC module…",
    "请先保存或放弃当前质控修改": (
        "Save or discard the current QC changes first."
    ),
    "该表格操作属于已失效的项目上下文": (
        "This table action belongs to an obsolete project context."
    ),
    "兼容性错误：旧版筛选不可用": (
        "Compatibility error: the legacy filter is unavailable."
    ),
    "已清空导入草稿；质控总名单未改变": (
        "The import draft was cleared; the Master QC list was not changed."
    ),
    "该列名包含空格或标点，不能直接用于表达式": (
        "This column name contains spaces or punctuation and cannot be used "
        "directly in an expression."
    ),
    **{
        spec.description_zh: spec.description_en
        for spec in FORMULA_FUNCTION_CATALOG
    },
}


_SOURCE_PATTERNS = (
    (re.compile(r"^导入草稿 — (?P<name>.+)$"), "Import draft — {name}"),
    (re.compile(r"^新增列预览 — (?P<name>.+)$"), "Column preview — {name}"),
    (re.compile(r"^示例：(?P<row>.*) → (?P<value>.*)$"), "Example: {row} → {value}"),
    (
        re.compile(
            r"^共 (?P<rows>[0-9,]+) 行 · 出错 (?P<errors>[0-9,]+) 行 · "
            r"结果为空 (?P<empty>[0-9,]+) 行$"
        ),
        "{rows} rows · {errors} with errors · {empty} empty",
    ),
    (re.compile(r"^共 (?P<rows>[0-9,]+) 行$"), "{rows} rows"),
    (
        re.compile(
            r"^预览统计（全部 (?P<preview>[0-9,]+) 行）: (?P<stats>.*) ｜ "
            r"全表 (?P<rows>[0-9]+) 行 × 每图 (?P<per>[0-9]+) 人 ≈ "
            r"每人 (?P<expected>[0-9]+) 张 ｜ 按 (?P<strata>.*) 分层（层内均衡）$"
        ),
        "Preview stats (all {preview} rows): {stats} | {rows} rows × "
        "{per} raters/image ≈ {expected} per rater | stratified by "
        "{strata}, balanced within each stratum",
    ),
    (
        re.compile(
            r"^预览统计（全部 (?P<preview>[0-9,]+) 行）: (?P<stats>.*) ｜ "
            r"全表 (?P<rows>[0-9]+) 行 × 每图 (?P<per>[0-9]+) 人 ≈ "
            r"每人 (?P<expected>[0-9]+) 张$"
        ),
        "Preview stats (all {preview} rows): {stats} | {rows} rows × "
        "{per} raters/image ≈ {expected} per rater",
    ),
    (
        re.compile(r"^当前表格 (?P<rows>[0-9]+) 行，每组 (?P<size>[0-9]+) 行，将生成 (?P<groups>[0-9]+) 组。$"),
        "Current table has {rows} rows; {size} rows per group "
        "produces {groups} groups.",
    ),
    (
        re.compile(r"^关联规则已保存，但界面刷新失败：(?P<value>.*)$", re.DOTALL),
        "Association rules were saved, but refreshing the view failed: {value}",
    ),
    (
        re.compile(r"^项目加载失败；请返回项目管理页重新加载。\n(?P<detail>[\s\S]+)$"),
        "Project loading failed. Return to project management and reload "
        "the project.\n{detail}",
    ),
    (
        re.compile(r"^质控总名单：(?P<module>.*)$"),
        "Master QC list — {module}",
    ),
    (
        re.compile(r"^筛选质控名单：(?P<module>.*)$"),
        "Filtered QC list — {module}",
    ),
    (
        re.compile(r"^示例：(?P<value>.*)$"),
        "Example: {value}",
    ),
    (
        re.compile(
            r"^公式语法错误（第 (?P<line>\d+) 行，第 (?P<column>\d+) 列）$"
        ),
        "Formula syntax error (line {line}, column {column})",
    ),
    (
        re.compile(r"^未知列: (?P<value>.*)$"),
        "Unknown column: {value}",
    ),
    (
        re.compile(r"^未知函数: (?P<value>.*)$"),
        "Unknown function: {value}",
    ),
    (
        re.compile(r"^未知快捷模板: (?P<value>.*)$"),
        "Unknown quick template: {value}",
    ),
    (
        re.compile(r"^质控总名单不能删除 (?P<column>.*)$"),
        "The Master QC list cannot delete {column}.",
    ),
    (
        re.compile(r"^质控总名单不能删除受保护列: (?P<value>.*)$"),
        "The Master QC list cannot delete protected columns: {value}.",
    ),
    (
        re.compile(r"^质控总名单行不存在或已变化: (?P<value>.*)$"),
        "Master QC list rows are missing or changed: {value}",
    ),
    (
        re.compile(r"^质控总名单列不存在或已变化: (?P<value>.*)$"),
        "Master QC list columns are missing or changed: {value}",
    ),
    (
        re.compile(r"^(?P<column>.*)   · 受保护$"),
        "{column}   · protected",
    ),
    (
        re.compile(r"^公式不能超过 (?P<count>[\d,]+) 个字符$"),
        "The formula cannot exceed {count} characters",
    ),
    (
        re.compile(r"^公式节点不能超过 (?P<count>[\d,]+) 个$"),
        "The formula cannot exceed {count} syntax nodes",
    ),
    (
        re.compile(r"^公式嵌套不能超过 (?P<count>[\d,]+) 层$"),
        "The formula cannot exceed {count} levels of nesting",
    ),
    (
        re.compile(r"^公式解析失败: (?P<value>.*)$"),
        "Formula parsing failed: {value}",
    ),
    (
        re.compile(r"^不支持的公式节点: (?P<value>.*)$"),
        "Unsupported formula node: {value}",
    ),
    (
        re.compile(r"^不支持的一元运算符: (?P<value>.*)$"),
        "Unsupported unary operator: {value}",
    ),
    (
        re.compile(r"^不支持的运算符: (?P<value>.*)$"),
        "Unsupported operator: {value}",
    ),
    (
        re.compile(r"^不支持的函数: (?P<value>.*)$"),
        "Unsupported function: {value}",
    ),
    (
        re.compile(r"^函数尚未实现: (?P<value>.*)$"),
        "Formula function is not implemented: {value}",
    ),
    (
        re.compile(r"^(?P<function>[A-Z]+) 未找到分隔符$"),
        "{function} cannot find the delimiter",
    ),
    (
        re.compile(r"^(?P<operator>.+) 需要数值$"),
        "{operator} requires numeric values",
    ),
    (
        re.compile(r"^(?P<operator>.+) 需要布尔值$"),
        "{operator} requires Boolean values",
    ),
    (
        re.compile(r"^(?P<operator>.+) 无法比较$"),
        "{operator} cannot compare these values",
    ),
    (
        re.compile(r"^质控操作：(?P<value>.*)$"),
        "QC actions: {value}",
    ),
    (re.compile(r"^已加载项目：(?P<value>.*)$"), "Project loaded: {value}"),
    (re.compile(r"^质控标签: (?P<value>.*)$"), "QC tag: {value}"),
    (re.compile(r"^(?P<label>.*): 未评$"), "{label}: Not rated"),
    (re.compile(r"^已启动质控：(?P<value>.*)$"), "QC started: {value}"),
    (re.compile(r"^已更新质控名单：(?P<value>.*)$"), "QC list updated: {value}"),
    (re.compile(r"^已生成列：(?P<value>.*)$"), "Column created: {value}"),
    (re.compile(r"^备注：(?P<value>.*)$", re.S), "Note: {value}"),
    (re.compile(r"^(?P<value>[A-Z][A-Z0-9_]*)（自定义）$"), "{value} (custom)"),
    (
        re.compile(r"^已生成质控总名单列：(?P<value>.*)$"),
        "Master QC list column created: {value}",
    ),
    (
        re.compile(r"^当前模块筛选匹配 (?P<count>[\d,]+) 条$"),
        "Current module filter matches {count} records",
    ),
    (
        re.compile(r"^全部质控名单 · (?P<count>[\d,]+) 条$"),
        "Entire QC list · {count} records",
    ),
    (re.compile(r"^已筛选：(?P<count>[\d,]+) 条$"), "Filtered: {count} records"),
    (
        re.compile(r"^筛选 \((?P<count>\d+)\)$"),
        "Filter ({count})",
    ),
    (re.compile(r"^排序 \((?P<count>\d+)\)$"), "Sort ({count})"),
    (
        re.compile(r"^列显示 \((?P<visible>\d+)/(?P<total>\d+)\)$"),
        "Columns ({visible}/{total})",
    ),
    (
        re.compile(r"^(?P<matched>[\d,]+) / (?P<total>[\d,]+) 行$"),
        "{matched} / {total} rows",
    ),
    (
        re.compile(r"^第 (?P<start>[\d,]+)–(?P<end>[\d,]+) 行$"),
        "Rows {start}–{end}",
    ),
    (
        re.compile(r"^列 (?P<visible>\d+)/(?P<total>\d+)$"),
        "Columns {visible}/{total}",
    ),
    (
        re.compile(r"^已选原始第 (?P<row>[\d,]+) 行$"),
        "Selected source row {row}",
    ),
    (
        re.compile(r"^排序优先级 (?P<priority>\d+) · (?P<direction>.*)$"),
        "Sort priority {priority} · {direction}",
    ),
    (re.compile(r"^第 (?P<index>\d+) 组$"), "Group {index}"),
    (
        re.compile(r"^已导出 (?P<rows>[\d,]+) 行 · (?P<name>.*)$"),
        "Exported {rows} rows · {name}",
    ),
    (
        re.compile(r"^正在导出 (?P<done>[\d,]+) / (?P<total>[\d,]+) 行…$"),
        "Exporting {done} / {total} rows…",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的列$"),
        "Column for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的判断方式$"),
        "Operator for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的值$"),
        "Value for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的公式$"),
        "Formula for filter condition {suffix}",
    ),
    (
        re.compile(
            r"^这个质控名单筛选用到了自定义函数 (?P<names>.+)。自定义函数保存在本机的函数库里："
            r"换一台电脑、或在函数库中删除或修改这些函数后，这个模块的名单可能无法计算或结果不同。仍要保存吗？$"
        ),
        "This QC list filter uses the custom functions {names}. Custom functions live in this "
        "computer's function library: on another computer, or after they are deleted or changed "
        "there, this module's list may fail to calculate or give different results. Save anyway?",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的多个值，每行一个$"),
        "Values for filter condition {suffix}, one per line",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的起始值$"),
        "Start value for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的结束值$"),
        "End value for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的日期时间$"),
        "Date and time for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的起始日期时间$"),
        "Start date and time for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的结束日期时间$"),
        "End date and time for filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选条件 (?P<suffix>.+) 的选项$"),
        "Options for filter condition {suffix}",
    ),
    (
        re.compile(r"^启用筛选条件 (?P<suffix>.+)$"),
        "Enable filter condition {suffix}",
    ),
    (
        re.compile(r"^筛选组 (?P<group>.+) 的组内关系$"),
        "Relationship within filter group {group}",
    ),
    (
        re.compile(r"^筛选组 (?P<group>.+) 错误$"),
        "Filter group {group} error",
    ),
    (
        re.compile(r"^向筛选组 (?P<group>.+) 添加条件$"),
        "Add a condition to filter group {group}",
    ),
    (
        re.compile(r"^删除筛选组 (?P<group>.+)$"),
        "Delete filter group {group}",
    ),
    (
        re.compile(r"^(?P<column>[\s\S]*) {3}· 已固定$"),
        "{column}   · pinned",
    ),
    (
        re.compile(r"^取消登记 (?P<name>.+)？项目文件不会被删除。$"),
        "Unregister {name}? Project files will not be deleted.",
    ),
    (
        re.compile(r"^排序优先级 (?P<priority>\d+) 的列$"),
        "Column for sort priority {priority}",
    ),
    (
        re.compile(r"^排序优先级 (?P<priority>\d+) 的方向$"),
        "Direction for sort priority {priority}",
    ),
    (
        re.compile(r"^排序优先级 (?P<priority>\d+) 的公式$"),
        "Formula for sort priority {priority}",
    ),
    (re.compile(r"^匹配 (?P<count>[\d,]+)$"), "Matched {count}"),
    (re.compile(r"^新条目 (?P<count>[\d,]+)$"), "New {count}"),
    (re.compile(r"^编号重复 (?P<count>[\d,]+)$"), "Duplicate IDs {count}"),
    (re.compile(r"^编号为空 (?P<count>[\d,]+)$"), "Blank IDs {count}"),
    (re.compile(r"^只在名单里 (?P<count>[\d,]+)$"), "Only in list {count}"),
    (re.compile(r"^写入的列：全部 (?P<count>\d+) 列$"), "Columns written: all {count}"),
    (
        re.compile(r"^写入的列：(?P<written>\d+)/(?P<total>\d+) 列$"),
        "Columns written: {written}/{total}",
    ),
    (
        re.compile(r"^列设置中包含未知列：(?P<value>.*)$"),
        "Column settings contain unknown columns: {value}",
    ),
    (
        re.compile(r"^列不能同时隐藏和固定：(?P<value>.*)$"),
        "Columns cannot be both hidden and pinned: {value}",
    ),
    (
        re.compile(r"^列已存在: (?P<value>.*)$"),
        "Column already exists: {value}",
    ),
    (
        re.compile(
            r"^列名 '(?P<value>.*)' 包含空格或标点，不能直接用于表达式$"
        ),
        "Column name '{value}' contains spaces or punctuation and cannot be "
        "used directly in an expression.",
    ),
    (
        re.compile(r"^每个筛选组最多包含 (?P<count>\d+) 个条件$"),
        "Each filter group can contain at most {count} conditions.",
    ),
    (
        re.compile(r"^筛选最多包含 (?P<count>\d+) 个组$"),
        "A filter can contain at most {count} groups.",
    ),
    (
        re.compile(r"^筛选最多包含 (?P<count>\d+) 个条件$"),
        "A filter can contain at most {count} conditions.",
    ),
    (
        re.compile(r"^启动失败：(?P<value>.*)$"),
        "Start failed: {value}",
    ),
    (
        re.compile(r"^质控模块不存在: (?P<value>.*)$"),
        "QC module does not exist: {value}",
    ),
    (
        re.compile(r"^不支持的质控名单筛选阶段: (?P<value>.*)$"),
        "Unsupported QC-list filter stage: {value}",
    ),
    (
        re.compile(r"^不支持的质控名单筛选任务: (?P<value>.*)$"),
        "Unsupported QC-list filter task: {value}",
    ),
    (
        re.compile(r"^已读取 (?P<rows>[\d,]+) 条、(?P<columns>[\d,]+) 列；尚未写入$"),
        "Read {rows} records and {columns} columns; nothing has been written yet.",
    ),
    (
        re.compile(r"^预览搜索完成，匹配 (?P<count>[\d,]+) 条$"),
        "Preview search complete; matched {count} records.",
    ),
    (
        re.compile(r"^已写入质控总名单，共 (?P<count>[\d,]+) 条$"),
        "Wrote {count} records to the Master QC list.",
    ),
    (
        re.compile(r"^已生成导入草稿列：(?P<name>.+)；尚未写入$"),
        "Generated import-draft column {name}; nothing has been written yet.",
    ),
    (
        re.compile(r"^已增加 (?P<count>[\d,]+) 行导入草稿；尚未写入$"),
        "Added {count} import-draft row; nothing has been written yet.",
    ),
    (
        re.compile(r"^已删除 (?P<count>[\d,]+) 行导入草稿；尚未写入$"),
        "Deleted {count} import-draft rows; nothing has been written yet.",
    ),
    (
        re.compile(r"^已删除导入草稿列：(?P<column>.*)；尚未写入$"),
        "Deleted import-draft column {column}; nothing has been written yet.",
    ),
    (
        re.compile(
            r"^已从质控总名单删除 (?P<count>[\d,]+) 行；评分记录已保留$"
        ),
        "Deleted {count} Master QC list rows; rating records were retained.",
    ),
    (
        re.compile(
            r"^已从质控总名单删除列：(?P<column>.*)；评分记录已保留$"
        ),
        "Deleted Master QC list column {column}; rating records were retained.",
    ),
    (
        re.compile(
            r"^已从质控总名单删除 (?P<count>[\d,]+) 列："
            r"(?P<columns>.*)；评分记录已保留$"
        ),
        "Deleted {count} Master QC list columns: {columns}; "
        "rating records were retained.",
    ),
    (
        re.compile(
            r"^将从当前导入草稿删除 (?P<count>[\d,]+) 行。\n"
            r"现有评分记录不会被删除。是否继续？$"
        ),
        "Delete {count} rows from the current import draft.\n"
        "Existing rating records will be retained. Continue?",
    ),
    (
        re.compile(
            r"^将从当前导入草稿删除列“(?P<column>.*)”。\n"
            r"现有评分记录不会被删除。是否继续？$"
        ),
        "Delete column “{column}” from the current import draft.\n"
        "Existing rating records will be retained. Continue?",
    ),
    (
        re.compile(
            r"^将从质控总名单删除 (?P<count>[\d,]+) 行。\n"
            r"现有评分记录不会被删除。是否继续？$"
        ),
        "Delete {count} rows from the Master QC list.\n"
        "Existing rating records will be retained. Continue?",
    ),
    (
        re.compile(
            r"^将从质控总名单删除 (?P<count>[\d,]+) 列："
            r"(?P<columns>.*)。\n"
            r"现有评分记录不会被删除。是否继续？$"
        ),
        "Delete {count} columns from the Master QC list: {columns}.\n"
        "Existing rating records will be retained. Continue?",
    ),
    (
        re.compile(
            r"^将从质控总名单删除列“(?P<column>.*)”。\n"
            r"现有评分记录不会被删除。是否继续？$"
        ),
        "Delete column “{column}” from the Master QC list.\n"
        "Existing rating records will be retained. Continue?",
    ),
    (
        re.compile(
            r"^匹配 (?P<matched>[\d,]+) · 新增 (?P<added>[\d,]+) · "
            r"冲突 (?P<conflicts>[\d,]+)$"
        ),
        "Matched {matched} · new {added} · conflicts {conflicts}",
    ),
    (
        re.compile(r"^(?P<value>.*)（旧评分值，不在当前选项中）$"),
        "{value} (legacy rating value; not in the current options)",
    ),
    (
        re.compile(
            r"^(?P<label>.*): (?P<value>.*)，旧评分值，不在当前选项中$"
        ),
        "{label}: {value}, legacy rating value; not in the current options",
    ),
    (
        re.compile(r"^移除筛选 (?P<value>.*)$"),
        "Remove filter {value}",
    ),
    (
        re.compile(r"^删除筛选条件 (?P<value>.*)$"),
        "Delete filter condition {value}",
    ),
    (
        re.compile(r"^筛选条件 (?P<value>.*) 错误$"),
        "Filter condition {value} error",
    ),
    (
        re.compile(r"^项目管理，当前项目 (?P<value>.*)$"),
        "Project management, current project {value}",
    ),
    (
        re.compile(r"^删除模块 (?P<value>.*)？该操作不可撤销。$"),
        "Delete module {value}? This cannot be undone.",
    ),
    (
        re.compile(r"^模板库中已存在同名模板 (?P<value>.*)。用当前模块内容覆盖它？$"),
        "A module template named {value} already exists. "
        "Overwrite it with the current module?",
    ),
    (
        re.compile(r"^将当前模块 (?P<value>.*) 保存为安装模板？$"),
        "Save the current module {value} as an installation template?",
    ),
    (
        re.compile(r"^删除常量 (?P<value>.*)？该操作不可撤销。$"),
        "Delete constant {value}? This cannot be undone.",
    ),
    (
        re.compile(r"^将常量 (?P<value>.*) 保存为安装模板？$"),
        "Save constant {value} as an installation template?",
    ),
    (
        re.compile(r"^模板库中已存在同名常量模板 (?P<value>.*)。用当前值覆盖它？$"),
        "A constant template named {value} already exists. "
        "Overwrite it with the current value?",
    ),
    (
        re.compile(r"^名字与当前模块 (?P<name>.*) 相同。以 (?P<suggested>.*) 为名保存一个副本？$"),
        "The name is the same as the current module {name}. "
        "Save a copy named {suggested}?",
    ),
    (
        re.compile(r"^名字 (?P<name>.*) 与现有模块重复，已改为 (?P<suggested>.*)；确认或修改后再点保存。$"),
        "The name {name} already exists in the module list; "
        "it has been changed to {suggested}. Confirm or adjust it, "
        "then save again.",
    ),
    (
        re.compile(r"^没有可用的模块副本名字：(?P<name>.*)$"),
        "No free module copy name is available: {name}",
    ),
    (
        re.compile(r"^项目目录不存在: (?P<value>.*)$"),
        "Project folder does not exist: {value}",
    ),
    (
        re.compile(r"^无法打开项目目录: (?P<value>.*)$"),
        "Cannot open project folder: {value}",
    ),
    (
        re.compile(r"^项目预览信息不可用：(?P<value>.*)$"),
        "Project preview information is unavailable: {value}",
    ),
    (
        re.compile(r"^上移排序优先级 (?P<priority>\d+)$"),
        "Move sort priority {priority} up",
    ),
    (
        re.compile(r"^下移排序优先级 (?P<priority>\d+)$"),
        "Move sort priority {priority} down",
    ),
    (
        re.compile(r"^删除排序优先级 (?P<priority>\d+)$"),
        "Delete sort priority {priority}",
    ),
    (
        re.compile(r"^没有匹配的 easyqcid：(?P<value>.*)$"),
        "No matching easyqcid: {value}",
    ),
    (
        re.compile(r"^筛选 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Filter ({shortcut})",
    ),
    (
        re.compile(r"^排序 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Sort ({shortcut})",
    ),
    (
        re.compile(r"^列显示 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Columns ({shortcut})",
    ),
    (
        re.compile(r"^新增列 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "New column ({shortcut})",
    ),
    (
        re.compile(r"^删除行 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Delete rows ({shortcut})",
    ),
    (
        re.compile(r"^删除列 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Delete column ({shortcut})",
    ),
    (
        re.compile(r"^查找 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Find ({shortcut})",
    ),
    (
        re.compile(r"^导出… \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Export… ({shortcut})",
    ),
    (
        re.compile(r"^取消导出 \((?P<shortcut>[A-Za-z0-9+]+)\)$"),
        "Cancel export ({shortcut})",
    ),
)

_HAN_RE = re.compile(r"[\u3400-\u9fff]")
_EMPTY_COMMAND_COLUMNS_RE = re.compile(
    r"\u8fd9\u4e00\u6761\u7684\u5217 (?P<columns>.+) \u4e3a\u7a7a\uff0c\u547d\u4ee4\u8981\u7528\u5230\u5b83\uff0c\u6ca1\u6709\u542f\u52a8\u67e5\u770b\u5668"
)
_DIRECT_SHELL_WARNING_RE = re.compile(
    r"直接执行不支持 Shell 分隔符 "
    r"(?P<separators>(?:「[;&|]」|「换行」)(?:、(?:「[;&|]」|「换行」))*)"
    r"：多命令请改用 MULTICMD 与 ;\| 分隔，或切换为 Shell 解释器"
    r"（该字符放入引号内可作普通字符）"
)
_FORMULA_VALID_RE = re.compile(
    r"^公式有效 · 引用 (?P<count>\d+) 列$"
)
_FORMULA_ROW_ERROR_RE = re.compile(
    r"^公式有 (?P<count>\d+) 行无法处理（(?P<examples>.*)）$"
)
_FORMULA_ROW_EXAMPLE_RE = re.compile(
    r"^索引 (?P<index>[^:]+): (?P<message>.*)$"
)
_FORMULA_FILTER_INVALID_RE = re.compile(
    r"^(?P<noun>公式条件|排序公式)无效：(?P<detail>.+)$", re.S
)
_FORMULA_NOUNS = {"公式条件": "formula condition", "排序公式": "sort formula"}
_FORMULA_SORT_KINDS_RE = re.compile(
    r"^排序公式的结果类型不一致（(?P<kinds>.+)），无法比较大小；"
    r"可以用 TEXT 或 VALUE 把结果统一成一种类型$"
)
_FORMULA_SORT_KIND_NAMES = {"文本": "text", "数字": "numbers", "真假": "true/false", "日期": "dates"}
_FORMULA_FILTER_ROWS_RE = re.compile(
    r"^(?P<noun>公式条件|排序公式)有 (?P<count>[\d,]+) 行出错，例如 (?P<examples>.+)。"
    r"可以用 IFERROR 给出错的行一个结果$",
    re.S,
)
_FORMULA_FILTER_BOOLEAN_RE = re.compile(
    r"^公式条件必须得到真或假（例如 \[fd_mean\] > 0\.5），"
    r"现在得到的是 (?P<dtype>.+) 类型的值$"
)


def _format_message(template: str, values: Mapping[str, Any]) -> str:
    """Format strictly so missing or unexpected variables fail during development."""

    expected = {
        field_name
        for _literal, field_name, _format_spec, _conversion in __import__(
            "string"
        ).Formatter().parse(template)
        if field_name
    }
    received = set(values)
    if expected != received:
        missing = sorted(expected - received)
        unexpected = sorted(received - expected)
        raise KeyError(
            f"Translation arguments mismatch; missing={missing}, unexpected={unexpected}"
        )
    return template.format(**values)


def protect_user_text(obj: QObject, *properties: str) -> None:
    """Mark Qt presentation properties whose values are owned by project data."""

    if not isinstance(obj, QObject):
        raise TypeError("User-text protection requires a QObject")
    requested = {str(name) for name in properties}
    unsupported = sorted(requested - _LOCALIZABLE_PROPERTY_NAMES)
    if unsupported:
        raise ValueError(f"Unsupported user-text properties: {unsupported}")
    existing = obj.property(USER_TEXT_PROPERTIES)
    retained = (
        {str(name) for name in existing}
        if isinstance(existing, (list, tuple, set, frozenset))
        else ({existing} if isinstance(existing, str) and existing else set())
    )
    obj.setProperty(USER_TEXT_PROPERTIES, tuple(sorted(retained | requested)))


def set_translatable_table_columns(
    table: QTableWidget,
    *columns: int,
) -> None:
    """Mark table columns whose cell text is UI diagnostics, not user data."""

    if not isinstance(table, QTableWidget):
        raise TypeError("Translatable table columns require QTableWidget")
    normalized = tuple(int(column) for column in columns)
    if len(set(normalized)) != len(normalized):
        raise ValueError("Translatable table columns cannot contain duplicates")
    if any(
        column < 0 or column >= table.columnCount()
        for column in normalized
    ):
        raise ValueError("Translatable table column is outside the table")
    table.setProperty(
        TRANSLATABLE_TABLE_COLUMNS_PROPERTY,
        normalized,
    )


class LanguageController(QObject):
    """Own the effective Qt language, persistence and presentation bindings."""

    languageChanged = Signal(str)

    def __init__(
        self,
        *,
        settings: QSettings | None = None,
        language: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings or QSettings()
        self._roots: list[weakref.ReferenceType[QWidget]] = []
        self._application_ref: weakref.ReferenceType[QApplication] | None = None
        self._qt_translator: QTranslator | None = None
        self._localizing = False
        if language is None:
            stored = str(
                self._settings.value(LANGUAGE_SETTING_KEY, DEFAULT_LANGUAGE)
            )
            self._language = (
                stored if stored in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
            )
            if stored not in SUPPORTED_LANGUAGES:
                self._settings.setValue(LANGUAGE_SETTING_KEY, self._language)
        else:
            self._validate_language(language)
            self._language = language

    @property
    def language(self) -> str:
        return self._language

    @property
    def supported_languages(self) -> tuple[str, ...]:
        return SUPPORTED_LANGUAGES

    def language_display_name(self, language: str) -> str:
        self._validate_language(language)
        return {"zh_CN": "中文", "en": "English"}[language]

    def tr(self, key: str, **values: Any) -> str:
        try:
            localized = MESSAGES[key][self._language]
        except KeyError as exc:
            raise KeyError(f"Unknown EasyQC translation key: {key}") from exc
        return _format_message(localized, values)

    def set_language(self, language: str) -> None:
        self._validate_language(language)
        if language == self._language:
            return
        self._language = language
        self._settings.setValue(LANGUAGE_SETTING_KEY, language)
        self._settings.sync()
        self._apply_qt_translation()
        self.languageChanged.emit(language)
        self._localize_registered_roots()

    def register_root(self, root: QWidget) -> None:
        if not isinstance(root, QWidget):
            raise TypeError("Localized root must be a QWidget")
        live_roots = [reference() for reference in self._roots]
        if root not in live_roots:
            self._roots.append(weakref.ref(root))
        root.setProperty("easyqcLocalizable", True)
        self.localize_widget_tree(root)

    def unregister_root(self, root: QWidget) -> None:
        self._roots = [
            reference
            for reference in self._roots
            if reference() is not None and reference() is not root
        ]

    def translate_source(self, source: str) -> str:
        """Translate one existing v6 presentation string without touching data."""

        if self._language == "zh_CN" or not source or not _HAN_RE.search(source):
            return source
        valid_match = _FORMULA_VALID_RE.fullmatch(source)
        if valid_match is not None:
            count = int(valid_match.group("count"))
            noun = "column" if count == 1 else "columns"
            return f"Formula valid · {count} {noun} referenced"
        row_error_match = _FORMULA_ROW_ERROR_RE.fullmatch(source)
        if row_error_match is not None:
            count = int(row_error_match.group("count"))
            translated_examples: list[str] = []
            for example in row_error_match.group("examples").split("; "):
                example_match = _FORMULA_ROW_EXAMPLE_RE.fullmatch(example)
                if example_match is None:
                    return source
                translated_examples.append(
                    "index "
                    f"{example_match.group('index')}: "
                    f"{self.translate_source(example_match.group('message'))}"
                )
            noun = "row" if count == 1 else "rows"
            return (
                f"Formula cannot process {count} {noun} "
                f"({'; '.join(translated_examples)})"
            )
        filter_invalid = _FORMULA_FILTER_INVALID_RE.fullmatch(source)
        if filter_invalid is not None:
            noun = _FORMULA_NOUNS[filter_invalid.group("noun")]
            return f"Invalid {noun}: " + self.translate_source(
                filter_invalid.group("detail")
            )
        sort_kinds = _FORMULA_SORT_KINDS_RE.fullmatch(source)
        if sort_kinds is not None:
            kinds = ", ".join(
                _FORMULA_SORT_KIND_NAMES.get(kind, kind)
                for kind in sort_kinds.group("kinds").split("、")
            )
            return (
                f"The sort formula gives values of different types ({kinds}) that cannot be "
                "compared; use TEXT or VALUE to give them one type"
            )
        filter_rows = _FORMULA_FILTER_ROWS_RE.fullmatch(source)
        if filter_rows is not None:
            examples = []
            for example in filter_rows.group("examples").split("；"):
                label, separator, message = example.partition("：")
                if separator:
                    label = re.sub(r"^第 (\d+) 行$", r"row \1", label)
                    examples.append(f"{label}: {self.translate_source(message)}")
                else:
                    examples.append(example)
            noun = _FORMULA_NOUNS[filter_rows.group("noun")]
            return (
                f"The {noun} fails on {filter_rows.group('count')} rows, "
                f"for example {'; '.join(examples)}. Use IFERROR to give failing rows a result"
            )
        filter_boolean = _FORMULA_FILTER_BOOLEAN_RE.fullmatch(source)
        if filter_boolean is not None:
            return (
                "A formula condition must give true or false (for example "
                f"[fd_mean] > 0.5); it gives values of type {filter_boolean.group('dtype')}"
            )
        shell_warning = _DIRECT_SHELL_WARNING_RE.fullmatch(source)
        if shell_warning:
            separators = shell_warning.group("separators").replace("换行", "newline").replace("、", ", ")
            return (
                f"Direct execution does not interpret Shell separators {separators}. "
                "Use separate command groups, MULTICMD with ;|, or Shell execution. "
                "Quoted characters are treated as literal arguments."
            )
        empty_columns = _EMPTY_COMMAND_COLUMNS_RE.fullmatch(source)
        if empty_columns:
            names = empty_columns.group("columns").split("、")
            single = len(names) == 1
            return (
                f"{'Column' if single else 'Columns'} {', '.join(names)} "
                f"{'is' if single else 'are'} empty for this entry and the command "
                f"uses {'it' if single else 'them'}; the viewer was not started"
            )
        exact = SOURCE_TRANSLATIONS.get(source)
        if exact is not None:
            return exact
        for pattern, template in _SOURCE_PATTERNS:
            match = pattern.fullmatch(source)
            if match:
                return template.format(**match.groupdict())
        # Unknown mixed text may contain project-defined identifiers that happen
        # to equal interface vocabulary. Partial replacement would corrupt that
        # business text, so only catalogued whole strings and structured
        # patterns are translated.
        return source

    def install_application(self, app: QApplication) -> None:
        """Localize newly shown EasyQC dialogs and dynamic labels."""

        if not isinstance(app, QApplication):
            raise TypeError("LanguageController requires a QApplication")
        previous = getattr(app, "_easyqc_language_controller", None)
        if previous is self:
            return
        if isinstance(previous, LanguageController):
            app.removeEventFilter(previous)
        app.installEventFilter(self)
        app._easyqc_language_controller = self
        self._application_ref = weakref.ref(app)
        self._apply_qt_translation()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self._localizing or self._language == "zh_CN":
            return False
        event_type = event.type()
        if isinstance(watched, QWidget) and self._is_easyqc_widget(watched):
            if event_type == QEvent.Type.Paint and isinstance(
                watched,
                (
                    QAbstractButton,
                    QComboBox,
                    QGroupBox,
                    QLabel,
                    QLineEdit,
                    QPlainTextEdit,
                    QTextEdit,
                ),
            ):
                self._localizing = True
                try:
                    self._localize_object(watched)
                finally:
                    self._localizing = False
            elif event_type == QEvent.Type.Show and watched.isWindow():
                reference = weakref.ref(watched.window())

                def localize_shown_root() -> None:
                    root = reference()
                    if root is not None:
                        self.localize_widget_tree(root)

                QTimer.singleShot(0, localize_shown_root)
        return False

    def localize_widget_tree(self, root: QWidget) -> None:
        """Retranslate supported Qt presentation properties in-place."""

        if self._localizing:
            return
        self._localizing = True
        try:
            self._localize_object(root)
            for child in root.findChildren(QObject):
                self._localize_object(child)
        finally:
            self._localizing = False

    def _localize_registered_roots(self) -> None:
        live: list[weakref.ReferenceType[QWidget]] = []
        for reference in self._roots:
            root = reference()
            if root is None:
                continue
            live.append(reference)
            self.localize_widget_tree(root)
        self._roots = live

    def _localize_object(self, obj: QObject) -> None:
        if isinstance(obj, QWidget):
            self._localize_property(
                obj,
                "accessibleDescription",
                obj.accessibleDescription,
                obj.setAccessibleDescription,
            )
            self._localize_property(
                obj,
                "accessibleName",
                obj.accessibleName,
                obj.setAccessibleName,
            )
            self._localize_property(obj, "toolTip", obj.toolTip, obj.setToolTip)
            self._localize_property(
                obj,
                "windowTitle",
                obj.windowTitle,
                obj.setWindowTitle,
            )
        if isinstance(obj, QLabel):
            self._localize_property(obj, "text", obj.text, obj.setText)
        elif isinstance(obj, QAbstractButton):
            self._localize_property(obj, "text", obj.text, obj.setText)
        if isinstance(obj, QGroupBox):
            self._localize_property(obj, "title", obj.title, obj.setTitle)
        if isinstance(obj, QLineEdit):
            self._localize_property(
                obj,
                "placeholder",
                obj.placeholderText,
                obj.setPlaceholderText,
            )
        if isinstance(obj, (QTextEdit, QPlainTextEdit)):
            self._localize_property(
                obj,
                "placeholder",
                obj.placeholderText,
                obj.setPlaceholderText,
            )
        if isinstance(obj, QAction):
            self._localize_property(obj, "text", obj.text, obj.setText)
            self._localize_property(obj, "toolTip", obj.toolTip, obj.setToolTip)
        if isinstance(obj, QComboBox):
            self._localize_combo(obj)
        if isinstance(obj, QListWidget):
            self._localize_list(obj)
        if isinstance(obj, QTreeWidget):
            self._localize_tree(obj)
        if isinstance(obj, QTabWidget):
            self._localize_tabs(obj)
        if isinstance(obj, QTableWidget):
            self._localize_table_headers(obj)
        elif isinstance(obj, QAbstractItemView):
            # Models that carry interface text (e.g. preview headers "行" /
            # "错误") translate themselves through this controller.
            localize = getattr(obj.model(), "localize", None)
            if callable(localize):
                localize(self)
        # Painted widgets (e.g. empty-state overlays) follow whichever
        # controller localizes their window.
        follow = getattr(obj, "follow_language", None)
        if callable(follow):
            follow(self)

    def _localize_property(self, obj, name, getter, setter) -> None:
        if self._is_user_text_property(obj, name):
            return
        current = getter()
        if not isinstance(current, str) or not current:
            return
        sources = getattr(obj, "_easyqc_i18n_sources", None)
        if sources is None:
            sources = {}
            setattr(obj, "_easyqc_i18n_sources", sources)
        source, last = sources.get(name, (current, None))
        if last is not None and current != last:
            source = current
        localized = self.translate_source(source)
        if localized != current:
            setter(localized)
        sources[name] = (source, localized)

    def _localize_combo(self, combo: QComboBox) -> None:
        if self._is_user_text_property(combo, "items"):
            return
        sources = getattr(combo, "_easyqc_i18n_item_sources", {})
        updated: dict[int, tuple[str, str]] = {}
        for index in range(combo.count()):
            current = combo.itemText(index)
            source, last = sources.get(index, (current, None))
            if last is not None and current != last:
                source = current
            payload = combo.itemData(index, Qt.ItemDataRole.UserRole)
            localized = (
                source
                if self._matches_user_payload(source, payload)
                else self.translate_source(source)
            )
            if localized != current:
                combo.setItemText(index, localized)
            updated[index] = (source, localized)
        combo._easyqc_i18n_item_sources = updated

    def _localize_list(self, widget: QListWidget) -> None:
        if self._is_user_text_property(widget, "items"):
            return
        for index in range(widget.count()):
            self._localize_flat_item(widget.item(index))

    def _localize_tree(self, widget: QTreeWidget) -> None:
        if self._is_user_text_property(widget, "items"):
            return

        def visit(item) -> None:
            self._localize_tree_item(item, columns=item.columnCount())
            for child_index in range(item.childCount()):
                visit(item.child(child_index))

        for index in range(widget.topLevelItemCount()):
            visit(widget.topLevelItem(index))
        header = widget.headerItem()
        if header is not None:
            self._localize_tree_item(header, columns=header.columnCount())

    def _localize_flat_item(self, item) -> None:
        if item is None:
            return
        role = int(Qt.ItemDataRole.UserRole) + 197
        sources = item.data(role)
        if not isinstance(sources, dict):
            sources = {}
        current = item.text()
        source, last = sources.get(0, (current, None))
        if last is not None and current != last:
            source = current
        payload = item.data(Qt.ItemDataRole.UserRole)
        localized = (
            source
            if self._matches_user_payload(source, payload)
            else self.translate_source(source)
        )
        if localized != current:
            item.setText(localized)
        updated_sources = {0: (source, localized)}
        accessible_current = item.data(Qt.ItemDataRole.AccessibleTextRole)
        if isinstance(accessible_current, str) and accessible_current:
            accessible_source, accessible_last = sources.get(
                "accessible",
                (accessible_current, None),
            )
            if (
                accessible_last is not None
                and accessible_current != accessible_last
            ):
                accessible_source = accessible_current
            accessible_localized = (
                accessible_source
                if self._matches_user_payload(accessible_source, payload)
                else self.translate_source(accessible_source)
            )
            if accessible_localized != accessible_current:
                item.setData(
                    Qt.ItemDataRole.AccessibleTextRole,
                    accessible_localized,
                )
            updated_sources["accessible"] = (
                accessible_source,
                accessible_localized,
            )
        item.setData(role, updated_sources)

    def _localize_tree_item(
        self,
        item: QTreeWidgetItem,
        *,
        columns: int,
    ) -> None:
        role = int(Qt.ItemDataRole.UserRole) + 197
        sources = item.data(0, role)
        if not isinstance(sources, dict):
            sources = {}
        updated = {}
        for column in range(columns):
            current = item.text(column)
            source, last = sources.get(column, (current, None))
            if last is not None and current != last:
                source = current
            localized = self.translate_source(source)
            if localized != current:
                item.setText(column, localized)
            updated[column] = (source, localized)
        item.setData(0, role, updated)

    def _localize_tabs(self, tabs: QTabWidget) -> None:
        if self._is_user_text_property(tabs, "tabs"):
            return
        sources = getattr(tabs, "_easyqc_i18n_tab_sources", {})
        updated = {}
        for index in range(tabs.count()):
            current = tabs.tabText(index)
            source, last = sources.get(index, (current, None))
            if last is not None and current != last:
                source = current
            localized = self.translate_source(source)
            if localized != current:
                tabs.setTabText(index, localized)
            updated[index] = (source, localized)
        tabs._easyqc_i18n_tab_sources = updated

    def _localize_table_headers(self, table: QTableWidget) -> None:
        if self._is_user_text_property(table, "headers"):
            return
        translatable_columns = table.property(
            TRANSLATABLE_TABLE_COLUMNS_PROPERTY
        )
        translatable = (
            {
                int(column)
                for column in translatable_columns
                if isinstance(column, int)
            }
            if isinstance(translatable_columns, (list, tuple))
            else set()
        )
        for index in range(table.columnCount()):
            item = table.horizontalHeaderItem(index)
            if item is not None:
                self._localize_flat_item(item)
            if index in translatable:
                for row in range(table.rowCount()):
                    self._localize_flat_item(table.item(row, index))
        for index in range(table.rowCount()):
            item = table.verticalHeaderItem(index)
            if item is not None:
                self._localize_flat_item(item)

    @staticmethod
    def _is_user_text_property(obj: QObject, name: str) -> bool:
        retained = obj.property(USER_TEXT_PROPERTIES)
        if isinstance(retained, str):
            return retained == name
        return isinstance(retained, (list, tuple, set, frozenset)) and name in retained

    @staticmethod
    def _matches_user_payload(source: str, payload: Any) -> bool:
        return payload is not None and source == str(payload)

    @staticmethod
    def _validate_language(language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported EasyQC UI language: {language!r}")

    def _apply_qt_translation(self) -> None:
        """Align standard Qt dialog buttons with the EasyQC language."""

        application = (
            self._application_ref()
            if self._application_ref is not None
            else None
        )
        if application is None:
            return
        if self._qt_translator is not None:
            application.removeTranslator(self._qt_translator)
            self._qt_translator.deleteLater()
            self._qt_translator = None
        translations = Path(
            QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        )
        translator = QTranslator(self)
        if translator.load(str(translations / f"qtbase_{self._language}.qm")):
            application.installTranslator(translator)
            self._qt_translator = translator
        else:
            translator.deleteLater()

    @staticmethod
    def _is_easyqc_widget(widget: QWidget) -> bool:
        current: QWidget | None = widget
        while current is not None:
            if bool(current.property("easyqcLocalizable")):
                return True
            parent = current.parentWidget()
            current = parent
        return False


def get_or_create_language_controller(
    app: QApplication | None = None,
) -> LanguageController:
    """Return the process-local controller backed by the normal QSettings scope."""

    application = app or QApplication.instance()
    if not isinstance(application, QApplication):
        raise RuntimeError("A QApplication is required before localization")
    existing = getattr(application, "_easyqc_language_controller", None)
    if isinstance(existing, LanguageController):
        return existing
    controller = LanguageController()
    controller.install_application(application)
    return controller


def translate_ui_text(source: str) -> str:
    """Translate native-dialog arguments through the active controller."""

    application = QApplication.instance()
    controller = (
        getattr(application, "_easyqc_language_controller", None)
        if isinstance(application, QApplication)
        else None
    )
    return (
        controller.translate_source(source)
        if isinstance(controller, LanguageController)
        else source
    )


__all__ = [
    "DEFAULT_LANGUAGE",
    "LANGUAGE_SETTING_KEY",
    "LanguageController",
    "MESSAGES",
    "SOURCE_TRANSLATIONS",
    "SUPPORTED_LANGUAGES",
    "TRANSLATABLE_TABLE_COLUMNS_PROPERTY",
    "USER_TEXT_PROPERTIES",
    "get_or_create_language_controller",
    "protect_user_text",
    "set_translatable_table_columns",
    "translate_ui_text",
]
