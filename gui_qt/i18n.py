"""Runtime localization for the Qt product without touching business data."""

from __future__ import annotations

import platform
import re
import string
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
from shiboken6 import isValid

from gui_qt import i18n_sources
from models.formula_function import FORMULA_FUNCTION_CATALOG
from utils import ui_language as _ui_language

# The language choice before any window exists lives in utils.ui_language,
# shared with the command line. FALLBACK_LANGUAGE: no choice yet and the
# system is not Chinese.
from utils.record_text import set_english_translation
from utils.ui_language import (
    FALLBACK_LANGUAGE,
    LANGUAGE_SETTING_KEY,
    SUPPORTED_LANGUAGES,
    language_for_locale,
)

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
    "command_output.running.tooltip": {
        "zh_CN": "点击查看或结束正在运行的命令",
        "en": "Click to see or stop the running commands",
    },
    "running.title": {"zh_CN": "正在运行的命令", "en": "Running commands"},
    "running.intro": {
        "zh_CN": (
            "这些是 EasyQC 启动、目前仍在运行的查看器命令。关掉查看器窗口后，"
            "EasyQC 会自动发现并把它从这里去掉；还留在这里的，说明程序本身仍在运行"
            "（例如 macOS 上关掉窗口不一定退出程序；Windows 上通过 Shell 启动的程序无法自动判断）。"
            "勾选后点「结束所选」会关闭对应的程序。"
        ),
        "en": (
            "These viewer commands were started by EasyQC and are still running. "
            "When you close a viewer window, EasyQC notices and removes it from "
            "this list; what remains here is a program that is still running "
            "(for example, closing a window on macOS does not always quit the "
            "program, and programs started through a Shell on Windows cannot be "
            "checked automatically). Select them and click “Stop selected” to "
            "close those programs."
        ),
    },
    "running.column.item": {"zh_CN": "条目", "en": "Item"},
    "running.column.program": {"zh_CN": "命令", "en": "Command"},
    "running.column.started": {"zh_CN": "启动时间", "en": "Started"},
    "running.column.state": {"zh_CN": "状态", "en": "State"},
    "running.state.running": {"zh_CN": "运行中", "en": "Running"},
    "running.state.background": {
        "zh_CN": "后台运行（启动命令已退出）",
        "en": "In background (launch command exited)",
    },
    "running.empty": {"zh_CN": "没有正在运行的命令", "en": "No running commands"},
    "running.select_all": {"zh_CN": "全选", "en": "Select all"},
    "running.refresh": {"zh_CN": "刷新", "en": "Refresh"},
    "running.stop_selected": {"zh_CN": "结束所选", "en": "Stop selected"},
    "running.close": {"zh_CN": "关闭", "en": "Close"},
    "running.stopped": {"zh_CN": "已结束 {count} 个命令", "en": "Stopped {count} command(s)"},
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
        "zh_CN": "{count} 个模块的质控名单筛选或排序引用了新项目中不存在的列：{items}",
        "en": "The list filters or orders of {count} modules use columns missing in the new project: {items}",
    },
    "clone.issue.disk_space": {
        "zh_CN": "磁盘空间不足：需要约 {required}，可用 {available}",
        "en": "Not enough disk space: about {required} needed, {available} available",
    },
    "clone.issue.failed": {"zh_CN": "复制失败：{error}", "en": "Clone failed: {error}"},
    "clone.issue.filter_columns_missing": {
        "zh_CN": "模块 {module} 的质控名单筛选或排序引用了新项目中不存在的列：{columns}",
        "en": "The list filter or order of module {module} uses columns missing in the new project: {columns}",
    },
    "clone.issue.association_columns_missing": {
        "zh_CN": "结果关联“{name}”用到了新项目中不存在的列：{columns}。新项目可以打开，但这条关联不生效；名单有了这些列就会恢复",
        "en": "Result link “{name}” uses columns missing in the new project: {columns}. The new project opens, but this link does nothing until its list has these columns",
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
    "clone.issue.rating_dir_unreadable": {
        "zh_CN": "评分目录无法读取，不能复制评分：{path}",
        "en": "Rating folder cannot be read, so ratings cannot be copied: {path}",
    },
    "clone.issue.rating_preview_undercounted": {
        "zh_CN": "评分目录无法读取，显示的评分大小偏小（复制评分前需恢复读取权限）：{path}",
        "en": "This rating folder cannot be read, so the rating size shown is too small (make it readable before copying ratings): {path}",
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
    "manual.open": {"zh_CN": "说明文档", "en": "Documentation"},
    "manual.open.tooltip": {"zh_CN": "打开说明文档：项目介绍、快速开始、各部分说明、完整示例和常见问题（F1）", "en": "Open the documentation: introduction, quick start, every part explained, a worked example and the FAQ (F1)"},
    "manual.title": {"zh_CN": "说明文档 - EasyQC", "en": "Documentation - EasyQC"},
    "manual.search": {"zh_CN": "搜索全部说明文档", "en": "Search the documentation"},
    "manual.search.none": {"zh_CN": "没有找到", "en": "Nothing found"},
    "manual.unfold": {"zh_CN": "展开全部章节", "en": "Expand all chapters"},
    "manual.fold": {"zh_CN": "收起全部章节", "en": "Collapse all chapters"},
    "manual.navigation.hide": {"zh_CN": "收起导航栏", "en": "Hide the navigation"},
    "manual.navigation.show": {"zh_CN": "展开导航栏", "en": "Show the navigation"},
    "manual.back": {"zh_CN": "后退", "en": "Back"},
    "manual.forward": {"zh_CN": "前进", "en": "Forward"},
    "manual.copy": {"zh_CN": "复制这段代码", "en": "Copy this code"},
    "manual.copied": {"zh_CN": "已复制", "en": "Copied"},
    "manual.copy.click": {"zh_CN": "点一下复制", "en": "Click to copy"},
    "manual.feedback": {"zh_CN": "反馈问题或建议", "en": "Report a problem or idea"},
    "manual.feedback.tooltip": {"zh_CN": "在浏览器中打开 GitHub 的 Issues 页面", "en": "Open the GitHub Issues page in the browser"},
    "journal.title": {"zh_CN": "工作日志", "en": "Work journal"},
    "journal.open": {"zh_CN": "工作日志", "en": "Work journal"},
    "journal.open.tooltip": {"zh_CN": "打开工作日志：查看和书写项目记录", "en": "Open the work journal to read and write project entries"},
    "journal.qc.button": {"zh_CN": "工作日志", "en": "Journal"},
    "journal.qc.tooltip": {"zh_CN": "为当前条目写工作日志（Ctrl+J）", "en": "Write a journal entry about the current item (Ctrl+J)"},
    "journal.menu.write": {"zh_CN": "写工作日志…", "en": "Write journal entry…"},
    "journal.author": {"zh_CN": "记录人", "en": "Recorder"},
    "journal.author.hint": {"zh_CN": "自动记录和手写记录都使用这个名字；留空则使用系统登录名", "en": "Used for automatic and written entries; leave empty to use your login name"},
    "journal.search": {"zh_CN": "搜索标题、内容、批注、记录人或 easyqcid", "en": "Search title, content, comments, recorder or easyqcid"},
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
    "journal.conflict.way_out": {"zh_CN": "要保留你的修改：先复制编辑框里的内容，点“取消”退出编辑，再重新打开这条记录（若它已被删除就新建一条），粘贴后保存。", "en": "To keep your changes: first copy the text in the editor, click \"Cancel\" to leave the editor, open this entry again (add a new entry if it was deleted), then paste and save."},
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
    "journal.auto.hint": {"zh_CN": "自动记录不能修改；需要说明时可以添加批注。", "en": "Automatic entries are read-only; add a comment to explain one."},
    "journal.comments": {"zh_CN": "批注 {count}", "en": "Comments {count}"},
    "journal.comment.add": {"zh_CN": "添加批注", "en": "Add comment"},
    "journal.comment.add.tooltip": {"zh_CN": "给这条自动记录写说明，例如为什么这样改；原记录不变", "en": "Explain this automatic entry, for example why the change was made; the entry itself stays as it is"},
    "journal.comment.edit": {"zh_CN": "编辑批注", "en": "Edit comment"},
    "journal.comment.prompt": {"zh_CN": "批注“{title}”：", "en": "Comment on \"{title}\":"},
    "journal.comment.delete": {"zh_CN": "删除批注", "en": "Delete comment"},
    "journal.comment.delete.confirm": {"zh_CN": "删除这条批注？此操作不能撤销。", "en": "Delete this comment? This cannot be undone."},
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
    "journal.step.derive": {"zh_CN": "新增变量 {name} = {expression}", "en": "Add column {name} = {expression}"},
    "journal.step.insert_row": {"zh_CN": "插入 1 个空行", "en": "Insert 1 blank row"},
    "journal.step.delete_rows": {"zh_CN": "按条件删除 {count} 行：{condition}", "en": "Delete {count} rows where {condition}"},
    "journal.step.delete_columns": {"zh_CN": "删除变量 {names}", "en": "Delete columns {names}"},
    "journal.step.rename": {"zh_CN": "重命名变量 {old} → {new}", "en": "Rename column {old} → {new}"},
    "journal.source.text": {"zh_CN": "粘贴的文本", "en": "Pasted text"},
    "journal.source.code": {"zh_CN": "{language} 代码", "en": "{language} code"},
    "journal.source.code_template": {
        "zh_CN": "{language} 代码（模板「{name}」）",
        "en": "{language} code (template “{name}”)",
    },
    "journal.tag.python.run": {"zh_CN": "Python 命令", "en": "Python command"},
    "journal.tag.constant.add": {"zh_CN": "新增常量", "en": "Add constant"},
    "journal.tag.constant.change": {"zh_CN": "修改常量", "en": "Change constant"},
    "journal.tag.constant.delete": {"zh_CN": "删除常量", "en": "Delete constant"},
    "journal.tag.module.add": {"zh_CN": "新增模块", "en": "Add module"},
    "journal.tag.module.change": {"zh_CN": "修改模块", "en": "Change module"},
    "journal.tag.module.filter": {"zh_CN": "模块名单筛选", "en": "Module list filter"},
    "journal.tag.module.delete": {"zh_CN": "删除模块", "en": "Delete module"},
    "journal.tag.association.change": {"zh_CN": "结果关联", "en": "Result associations"},
    "journal.tag.result_column.add": {"zh_CN": "结果表加列", "en": "Add results column"},
    "journal.tag.result_column.change": {"zh_CN": "结果表改列", "en": "Change results column"},
    "journal.tag.result_column.delete": {"zh_CN": "结果表删列", "en": "Delete results column"},
    "journal.tag.table.export": {"zh_CN": "导出表格", "en": "Export table"},
    "journal.tag.project.create": {"zh_CN": "新建项目", "en": "Create project"},
    "journal.tag.project.import": {"zh_CN": "导入项目", "en": "Import project"},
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
            "df 是质控结果宽表的副本，还可用 pd、np、re、math、const（项目常量）和自定义函数。"
            "只能增加新列。代码以本机 Python 的完整权限运行。"
        ),
        "en": (
            "df is a copy of the wide QC results table; pd, np, re, math, const (project constants) and "
            "custom functions are also available. You can only add columns. "
            "The code runs with the full rights of Python on this computer."
        ),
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
    "python.apply.results": {"zh_CN": "加到结果表", "en": "Add to results table"},
    "python.run": {"zh_CN": "运行", "en": "Run"},
    "python.run_tip": {"zh_CN": "运行代码（Ctrl+Enter）", "en": "Run the code (Ctrl+Enter)"},
    "python.stop": {"zh_CN": "停止", "en": "Stop"},
    "python.insert_column": {"zh_CN": "插入变量", "en": "Insert column"},
    "python.insert_column.search": {"zh_CN": "搜索列名", "en": "Search columns"},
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
    "python.confirm_modify_rows": {
        "zh_CN": "将修改总名单中已有列的值：{columns}（只改筛选出的 {count} 行，其余行不变）。\n这段代码会记入工作日志。确定应用？",
        "en": "This changes values in existing master-list columns: {columns} (only in the {count} filtered rows; the other rows stay as they are).\nThe code is recorded in the work journal. Apply now?",
    },
    "python.applied.master": {"zh_CN": "已应用 Python：{summary}", "en": "Python applied: {summary}"},
    "python.applied.draft": {"zh_CN": "已在临时表应用 Python：{summary}；尚未写入", "en": "Python applied to the draft: {summary}; not written yet"},
    "python.applied.results": {
        "zh_CN": "已加到结果表：{columns}",
        "en": "Added to the results table: {columns}",
    },
    "resultcols.title": {"zh_CN": "管理新增列", "en": "Manage added columns"},
    "resultcols.name": {"zh_CN": "列", "en": "Column"},
    "resultcols.how": {"zh_CN": "方式", "en": "Made by"},
    "resultcols.state": {"zh_CN": "状态", "en": "State"},
    "resultcols.formula": {"zh_CN": "公式", "en": "Formula"},
    "resultcols.live": {"zh_CN": "自动更新", "en": "Updates by itself"},
    "resultcols.fresh": {"zh_CN": "最新", "en": "Up to date"},
    "resultcols.stale": {"zh_CN": "需重新运行", "en": "Run again"},
    "resultcols.rows": {"zh_CN": "只算这些行：{filter}", "en": "Only rows that meet: {filter}"},
    "resultcols.change": {"zh_CN": "修改…", "en": "Change…"},
    "resultcols.run": {"zh_CN": "重新运行", "en": "Run again"},
    "resultcols.run_help": {
        "zh_CN": "用现在的结果重新运行保存的 Python 代码。代码有本机 Python 的完整权限，可以先在“管理新增列”里看。",
        "en": "Runs the kept Python code on the present results. It has the full rights of Python on this computer; you can read it under “Manage added columns” first.",
    },
    "resultcols.stop": {"zh_CN": "停止", "en": "Stop"},
    "resultcols.running": {"zh_CN": "正在处理新增的列…", "en": "Working on the added columns…"},
    "resultcols.show": {"zh_CN": "查看…", "en": "Show…"},
    "resultcols.notice_stale": {
        "zh_CN": "表已经变了，这些 Python 列还是上次运行的值：{names}",
        "en": "The table has changed; these Python columns still have the values of their last run: {names}",
    },
    "resultcols.notice_broken": {
        "zh_CN": "这些新增的列有问题：{names}",
        "en": "Something is wrong with these added columns: {names}",
    },
    "resultcols.list": {"zh_CN": "写进总名单…", "en": "Write to master list…"},
    "resultcols.list_question": {
        "zh_CN": "把 {names} 现在的值写进总名单？它会变成名单自己的列，以后评分改了也不变。",
        "en": "Write the present values of {names} to the master list? It becomes one of the list’s own columns and no longer changes with the ratings.",
    },
    "resultcols.delete": {"zh_CN": "删除…", "en": "Delete…"},
    "resultcols.delete_question": {
        "zh_CN": "从结果表删除 {names}？评分和总名单不变。",
        "en": "Delete {names} from the results table? Ratings and the master list stay as they are.",
    },
    "resultcols.close": {"zh_CN": "关闭", "en": "Close"},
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
    "func.trial_stopped": {
        "zh_CN": "{call} 运行超过 {seconds} 秒，已停止。检查函数里有没有停不下来的循环。",
        "en": "{call} ran for more than {seconds} seconds and was stopped. Check the function for a loop that never ends.",
    },
    "unsaved.title": {"zh_CN": "尚未保存", "en": "Not saved"},
    "unsaved.text": {"zh_CN": "{name} 的修改还没有保存。要保存吗？", "en": "Changes to {name} are not saved yet. Save them?"},
    "unsaved.save": {"zh_CN": "保存", "en": "Save"},
    "unsaved.discard": {"zh_CN": "不保存", "en": "Don't save"},
    "unsaved.keep": {"zh_CN": "继续编辑", "en": "Keep editing"},
    "unsaved.new_module": {"zh_CN": "新模块", "en": "the new module"},
    "unsaved.new_template": {"zh_CN": "新模板", "en": "the new template"},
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
    "import.join_summary": {
        "zh_CN": "对上 {matched} 行，写入名单 {rows} 行 · 跳过 {skipped} 行",
        "en": "Matched {matched} rows, filling {rows} list rows · skipped {skipped}",
    },
    "import.join_duplicate": {
        "zh_CN": "匹配值重复 {count} 行（先去重才能写入）",
        "en": "Repeated keys in {count} rows (make them unique before writing)",
    },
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
    "derive.preview_empty_hint_rows": {
        "zh_CN": "点「预览结果」，对筛选出的行计算这一列，出错和为空的行会单独标出。",
        "en": "Click Preview results to compute this column for the filtered rows; rows with errors or empty results are marked.",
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
        "zh_CN": "直接执行",
        "en": "Direct execution",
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
        "zh_CN": "Shell 执行",
        "en": "Shell execution",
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
    "cross.add_command_group_hint": {
        "zh_CN": "打开调试窗口写新命令组；点「应用」后才加入",
        "en": "Write a new command group in the debug window; it is added when you click Apply",
    },
    "cross.debug_command_group": {"zh_CN": "调试", "en": "Debug"},
    "cross.debug_command_group_name": {
        "zh_CN": "调试命令组 {index}",
        "en": "Debug command group {index}",
    },
    "cross.debug_command_group_hint": {
        "zh_CN": "打开调试窗口：编辑命令，选一个条目查看展开后的命令，也可以真正运行一次",
        "en": "Open the debug window: edit the command, pick an entry to see the expanded command, or run it once",
    },
    "cross.command_mode_direct": {"zh_CN": "直接执行", "en": "Direct"},
    "cross.command_mode_shell": {"zh_CN": "Shell", "en": "Shell"},
    "cross.command_mode_shell.windows": {"zh_CN": "批处理（cmd）", "en": "Batch (cmd)"},
    "cross.command_mode_script": {"zh_CN": "{language} 脚本", "en": "{language} script"},
    "cross.command_group_empty": {"zh_CN": "（空）", "en": "(empty)"},
    "cross.command_group_lines": {
        "zh_CN": "（共 {count} 行）",
        "en": "({count} lines)",
    },
    "debug.title_module": {"zh_CN": "调试命令 · {module}", "en": "Debug commands · {module}"},
    "debug.title_plain": {"zh_CN": "调试命令", "en": "Debug commands"},
    "debug.binding.draft": {
        "zh_CN": "模块：{module} · 在模块页编辑：「应用」写回模块页，仍需保存模块",
        "en": "Module: {module} · editing on the module page: Apply copies back to the page; save the module there",
    },
    "debug.binding.draft_save": {
        "zh_CN": "模块：{module} · 「应用并保存模块」把这里的命令写回模块页，并保存整个模块",
        "en": "Module: {module} · Apply and save module copies these commands to the module page and saves the module",
    },
    "debug.binding.session": {
        "zh_CN": "模块：{module} · 与这个质控窗口相连：条目是它的质控队列，运行和输出都是它的",
        "en": "Module: {module} · linked to this QC window: entries are its queue, runs and output are its own",
    },
    "debug.binding.shared": {
        "zh_CN": "模块：{module} · 名单右键「仅执行命令」的运行和输出",
        "en": "Module: {module} · runs and output of Execute command only in the list",
    },
    "debug.follow": {"zh_CN": "跟随质控当前条目", "en": "Follow the QC entry"},
    "debug.follow_hint": {
        "zh_CN": "质控窗口换到别的条目时，这里也跟着换；在这里手动选了别的条目后不再跟随",
        "en": "Show the QC window's current entry as it moves; picking another entry here stops following",
    },
    "debug.source.queue": {
        "zh_CN": "本窗口的质控队列（{count} 条）",
        "en": "This window's QC queue ({count})",
    },
    "debug.group.all": {"zh_CN": "全部", "en": "All"},
    "debug.group.new": {"zh_CN": "新命令组", "en": "New group"},
    "debug.group.all_empty": {"zh_CN": "还没有命令", "en": "No commands yet"},
    "debug.group.numbered": {"zh_CN": "命令组 {index}", "en": "Group {index}"},
    "debug.mode": {"zh_CN": "执行方式", "en": "Execution mode"},
    "debug.mode.shell": {"zh_CN": "Shell 执行", "en": "Shell"},
    "debug.mode.shell.windows": {"zh_CN": "批处理（cmd）", "en": "Batch (cmd)"},
    "debug.mode.direct": {"zh_CN": "直接执行", "en": "Direct"},
    "debug.mode.script": {"zh_CN": "临时脚本", "en": "Temporary script"},
    "debug.script.language": {"zh_CN": "语言", "en": "Language"},
    "debug.script.program": {"zh_CN": "用这个程序运行", "en": "Run with"},
    "debug.script.run_with": {
        "zh_CN": "{language} 脚本，用 {program} 运行",
        "en": "{language} script, run with {program}",
    },
    "debug.script.program.python": {
        "zh_CN": "例如 {{mricrogl_dir}} 或 python3",
        "en": "e.g. {{mricrogl_dir}} or python3",
    },
    "debug.script.program.matlab": {
        "zh_CN": "例如 matlab 或 /usr/local/MATLAB/R2024b/bin/matlab",
        "en": "e.g. matlab or /usr/local/MATLAB/R2024b/bin/matlab",
    },
    "debug.script.program.r": {
        "zh_CN": "例如 Rscript 或 /usr/bin/Rscript",
        "en": "e.g. Rscript or /usr/bin/Rscript",
    },
    "debug.script.hint.python": {
        "zh_CN": "下面只写 Python 代码。运行时存成临时 .py 文件交给上面的程序，用完删除。变量写 {{名字}}。",
        "en": "Write only Python code below. It is saved as a temporary .py file for the program above and "
        "deleted afterwards. Write variables as {{name}}.",
    },
    "debug.script.hint.matlab": {
        "zh_CN": "下面只写 MATLAB 代码，变量写在引号里，例如 '{{sub}}'；引号外只认 ${{sub}}，所以 c{{k}} 不受影响。图形窗口都关掉后 MATLAB 自动退出。",
        "en": "Write only MATLAB code below. Put variables in quotes, e.g. '{{sub}}'; outside quotes only "
        "${{sub}} is one, so c{{k}} is left alone. MATLAB quits when all figure windows are closed.",
    },
    "debug.script.hint.r": {
        "zh_CN": "下面只写 R 代码，变量写在引号里，例如 \"{{sub}}\"；引号外只认 ${{sub}}，所以 df$age 不受影响。图形窗口都关掉后 R 自动退出。",
        "en": "Write only R code below. Put variables in quotes, e.g. \"{{sub}}\"; outside quotes only "
        "${{sub}} is one, so df$age is left alone. R quits when all plot windows are closed.",
    },
    "debug.script.example.python": {
        "zh_CN": "import gl\ngl.loadimage(\"{{subjects_dir}}/{{sub}}/mri/T1.mgz\")",
        "en": "import gl\ngl.loadimage(\"{{subjects_dir}}/{{sub}}/mri/T1.mgz\")",
    },
    "debug.script.example.matlab": {
        "zh_CN": "V = niftiread('{{bids_dir}}/sub-{{sub}}/anat/T1w.nii.gz');\nimagesc(V(:,:,round(end/2))); axis image; title('{{sub}}')",
        "en": "V = niftiread('{{bids_dir}}/sub-{{sub}}/anat/T1w.nii.gz');\nimagesc(V(:,:,round(end/2))); axis image; title('{{sub}}')",
    },
    "debug.script.example.r": {
        "zh_CN": "fd <- read.table(\"{{fmri_dir}}/{{sub}}/fd.txt\")\nplot(fd$V1, type = \"l\", main = \"{{sub}}\")",
        "en": "fd <- read.table(\"{{fmri_dir}}/{{sub}}/fd.txt\")\nplot(fd$V1, type = \"l\", main = \"{{sub}}\")",
    },
    "debug.script.example.python.windows": {
        "zh_CN": "import gl\ngl.loadimage(r\"{{subjects_dir}}\\{{sub}}\\mri\\T1.mgz\")",
        "en": "import gl\ngl.loadimage(r\"{{subjects_dir}}\\{{sub}}\\mri\\T1.mgz\")",
    },
    "debug.script.example.matlab.windows": {
        "zh_CN": "V = niftiread('{{bids_dir}}\\sub-{{sub}}\\anat\\T1w.nii.gz');\nimagesc(V(:,:,round(end/2))); axis image; title('{{sub}}')",
        "en": "V = niftiread('{{bids_dir}}\\sub-{{sub}}\\anat\\T1w.nii.gz');\nimagesc(V(:,:,round(end/2))); axis image; title('{{sub}}')",
    },
    "debug.script.example.r.windows": {
        "zh_CN": "fd <- read.table(\"{{fmri_dir}}/{{sub}}/fd.txt\")\nplot(fd$V1, type = \"l\", main = \"{{sub}}\")",
        "en": "fd <- read.table(\"{{fmri_dir}}/{{sub}}/fd.txt\")\nplot(fd$V1, type = \"l\", main = \"{{sub}}\")",
    },
    "debug.windows_paths.python": {
        "zh_CN": "路径写成 r\"D:\\data\\T1.nii.gz\"（引号前有 r）或 \"D:/data/T1.nii.gz\"。",
        "en": "Write a path as r\"D:\\data\\T1.nii.gz\" (with an r before the quote) or \"D:/data/T1.nii.gz\".",
    },
    "debug.windows_paths.r": {
        "zh_CN": "路径写成 \"D:/data/T1.nii.gz\" 或 r\"(D:\\data\\T1.nii.gz)\"。",
        "en": "Write a path as \"D:/data/T1.nii.gz\" or r\"(D:\\data\\T1.nii.gz)\".",
    },
    "debug.windows_paths.matlab": {
        "zh_CN": "路径写成 'D:\\data\\T1.nii.gz' 或 'D:/data/T1.nii.gz'。",
        "en": "Write a path as 'D:\\data\\T1.nii.gz' or 'D:/data/T1.nii.gz'.",
    },
    "debug.windows_paths.direct": {
        "zh_CN": "路径用双引号，例如 \"D:\\data\\T1.nii.gz\"。",
        "en": "Put a path in double quotes, e.g. \"D:\\data\\T1.nii.gz\".",
    },
    "debug.windows_paths.shell": {
        "zh_CN": "路径用双引号，例如 \"D:\\data\\T1.nii.gz\"。",
        "en": "Put a path in double quotes, e.g. \"D:\\data\\T1.nii.gz\".",
    },
    "debug.overview_heading": {"zh_CN": "{title}（{mode}）", "en": "{title} ({mode})"},
    "debug.run_hint.draft": {
        "zh_CN": "对所选条目真正执行一次；再次运行前，先关闭上一次在这里打开的程序",
        "en": "Run once for the selected entry; programs opened by the previous run here are closed first",
    },
    "debug.run_hint.session": {
        "zh_CN": "用这个质控窗口为所选条目打开查看器；模块开着「重新启动前关闭」时先关掉旧的查看器",
        "en": "Open the viewer for the selected entry through this QC window; with close-before-restart on, its old viewers close first",
    },
    "debug.run_hint.shared": {
        "zh_CN": "对所选条目执行一次，和名单右键「仅执行命令」一样",
        "en": "Run once for the selected entry, like Execute command only in the list",
    },
    "debug.stop_hint.draft": {
        "zh_CN": "关闭从这个窗口运行、仍在运行的程序",
        "en": "Close the programs started from this window that are still running",
    },
    "debug.stop_hint.session": {
        "zh_CN": "关闭这个质控窗口打开的查看器",
        "en": "Close the viewers this QC window opened",
    },
    "debug.stop_hint.shared": {
        "zh_CN": "关闭从名单右键和这里打开、仍在运行的程序",
        "en": "Close the programs started from the list menu and from here that are still running",
    },
    "debug.close": {"zh_CN": "关闭", "en": "Close"},
    "debug.save": {"zh_CN": "保存到模块", "en": "Save to module"},
    "debug.save_hint": {
        "zh_CN": "把各命令组写进模块配置并立即生效：打开着的质控窗口下一次打开查看器就用新命令",
        "en": "Write the command groups to the module configuration; open QC windows use them from their next viewer launch",
    },
    "debug.status.saved": {
        "zh_CN": "已保存到模块；打开着的质控窗口从下一次打开查看器起使用新命令",
        "en": "Saved to the module; open QC windows use the new commands from their next viewer launch",
    },
    "debug.status.save_failed": {"zh_CN": "保存失败：{detail}", "en": "Could not save: {detail}"},
    "debug.discard_message_save": {
        "zh_CN": "这个窗口里的修改还没有保存到模块。放弃这些修改吗？",
        "en": "The changes in this window have not been saved to the module. Discard them?",
    },
    "debug.save.module_dirty": {
        "zh_CN": "模块页里这个模块有未保存的修改，请先在模块页保存或放弃",
        "en": "This module has unsaved changes on the module page; save or discard them there first",
    },
    "debug.save.unknown_module": {
        "zh_CN": "模块不存在：{name}",
        "en": "Unknown module: {name}",
    },
    "command_output.open_debug": {
        "zh_CN": "点击打开调试窗口查看完整输出",
        "en": "Click to open the debug window with the full output",
    },
    "qc.saved_elsewhere.title": {"zh_CN": "这一条已在别处保存过", "en": "Already saved elsewhere"},
    "qc.saved_elsewhere.text": {
        "zh_CN": "在这个窗口打开“{easyqcid}”之后，另一个窗口或另一个 EasyQC 保存了它的评分。",
        "en": "Another window or another EasyQC saved a rating of \"{easyqcid}\" after it was opened here.",
    },
    "qc.saved_elsewhere.rating": {
        "zh_CN": "评分 {scores}；标签 {tags}；备注 {notes}",
        "en": "Score {scores}; tags {tags}; notes {notes}",
    },
    "qc.saved_elsewhere.detail": {
        "zh_CN": "已保存（{time}）：\n{saved}\n\n这个窗口：\n{mine}",
        "en": "Saved ({time}):\n{saved}\n\nThis window:\n{mine}",
    },
    "qc.saved_elsewhere.blank": {"zh_CN": "无", "en": "none"},
    "qc.saved_elsewhere.keep": {"zh_CN": "保留已保存的", "en": "Keep the saved one"},
    "qc.saved_elsewhere.replace": {"zh_CN": "换成这个窗口的", "en": "Use this window's"},
    "qc.saved_elsewhere.back": {"zh_CN": "返回", "en": "Go back"},
    "qc.saved_elsewhere.unsaved": {
        "zh_CN": "没有保存：这一条已在另一个窗口保存过",
        "en": "Not saved: this item was already saved in another window",
    },
    "qc.history.open": {"zh_CN": "评分日志", "en": "Rating history"},
    "qc.history.open_hint": {
        "zh_CN": "当前条目每次打开、离开的时间和每次保存的改动",
        "en": "When the current item was opened and left, and what each save changed",
    },
    "qc.history.title": {"zh_CN": "评分日志 · {subject}", "en": "Rating history · {subject}"},
    "qc.history.not_written": {
        "zh_CN": "上一条的进入和离开时间还没有写进评分文件，稍后会再试；已保存的评分不受影响。原因：{reason}",
        "en": "The times of opening and leaving the previous item are not in its rating file yet and will be tried again; saved ratings are not affected. Reason: {reason}",
    },
    "qc.debug_commands": {"zh_CN": "调试", "en": "Debug"},
    "qc.debug_commands_hint": {
        "zh_CN": "打开调试窗口：当前条目展开后的命令、完整输出，可重新运行或修改命令（Ctrl+Shift+D）",
        "en": "Open the debug window: the current entry's expanded commands and full output; run again or change the commands (Ctrl+Shift+D)",
    },
    "debug.entry": {"zh_CN": "条目", "en": "Entry"},
    "debug.source": {"zh_CN": "来源", "en": "From"},
    "debug.source.master": {
        "zh_CN": "质控总名单（{count} 条）",
        "en": "Master QC list ({count})",
    },
    "debug.source.module": {
        "zh_CN": "本模块质控名单（{count} 条）",
        "en": "This module's QC list ({count})",
    },
    "debug.source.module_unavailable": {
        "zh_CN": "本模块质控名单（无）",
        "en": "This module's QC list (none)",
    },
    "debug.source.module_same": {
        "zh_CN": "本模块没有设质控名单筛选，质控名单就是总名单",
        "en": "This module has no QC-list filter, so its QC list is the master QC list",
    },
    "debug.source.module_failed": {
        "zh_CN": "本模块的质控名单打不开，下面是总名单：{reason}",
        "en": "The QC list of this module cannot be made, the master QC list is shown: {reason}",
    },
    "debug.source.module_unsaved": {
        "zh_CN": "模块还没有保存，没有质控名单筛选",
        "en": "The module has not been saved yet, so it has no QC-list filter",
    },
    "debug.source.module_invalid": {
        "zh_CN": "本模块的质控名单筛选无法使用：{detail}",
        "en": "This module's QC-list filter cannot be used: {detail}",
    },
    "debug.search": {
        "zh_CN": "搜索条目（任意列）",
        "en": "Search entries (any column)",
    },
    "debug.matches": {"zh_CN": "共 {count} 条", "en": "{count} entries"},
    "debug.matches_capped": {
        "zh_CN": "显示前 {shown} 条，共 {total} 条；输入搜索可缩小范围",
        "en": "Showing the first {shown} of {total} entries; type to narrow the list",
    },
    "debug.no_matches": {"zh_CN": "没有匹配的条目", "en": "No matching entries"},
    "debug.no_entries": {"zh_CN": "名单里没有条目", "en": "The list has no entries"},
    "debug.no_project": {
        "zh_CN": "模板不属于任何项目，没有条目可选。",
        "en": "A template belongs to no project, so there is no entry to choose.",
    },
    "debug.variables": {"zh_CN": "变量（粗体为命令用到的）", "en": "Variables (bold: used by the command)"},
    "debug.column.name": {"zh_CN": "变量", "en": "Variable"},
    "debug.column.value": {"zh_CN": "值", "en": "Value"},
    "debug.column.origin": {"zh_CN": "来源", "en": "From"},
    "debug.origin.column": {"zh_CN": "名单列", "en": "List column"},
    "debug.origin.constant": {"zh_CN": "常量", "en": "Constant"},
    "debug.origin.builtin": {"zh_CN": "软件自带", "en": "Built in"},
    "constants.problem.unknown": {
        "zh_CN": "没有叫 {name} 的常量",
        "en": "There is no constant called {name}",
    },
    "constants.problem.column": {
        "zh_CN": "{name} 是名单的列，不能用在常量里",
        "en": "{name} is a list column and cannot be used in a constant",
    },
    "constants.problem.empty": {
        "zh_CN": "用到的常量 {name} 是空的",
        "en": "It uses the constant {name}, which is empty",
    },
    "constants.problem.separator": {"zh_CN": "；", "en": "; "},
    "constants.delete.used": {
        "zh_CN": "这些常量的值里用到了它，删除后会算不出来：{names}",
        "en": "These constants use it in their values, which will no longer work out: {names}",
    },
    "debug.value_empty": {"zh_CN": "（空）", "en": "(empty)"},
    "debug.command": {"zh_CN": "命令", "en": "Command"},
    "debug.tab.result": {"zh_CN": "展开结果", "en": "Expanded command"},
    "debug.tab.output": {"zh_CN": "运行输出", "en": "Run output"},
    "debug.output_empty": {
        "zh_CN": "还没有运行。点「运行」对所选条目执行一次，查看器会真的打开。",
        "en": "Not run yet. Click Run to run the command once for the selected entry; the viewer really opens.",
    },
    "debug.run": {"zh_CN": "运行", "en": "Run"},
    "debug.stop": {"zh_CN": "停止", "en": "Stop"},
    "debug.cancel": {"zh_CN": "取消", "en": "Cancel"},
    "debug.apply": {"zh_CN": "应用", "en": "Apply"},
    "debug.apply_hint": {
        "zh_CN": "把命令和执行方式写回模块页；仍需点「保存模块」才会保存",
        "en": "Copy the command and execution mode back to the module page; click Save module to keep them",
    },
    "debug.apply_save": {"zh_CN": "应用并保存模块", "en": "Apply and save module"},
    "debug.apply_save_hint": {
        "zh_CN": "把命令和执行方式写回表单，并按表单当前的内容保存模块；表单有错时这次不保存，窗口留着，原因显示在表单里",
        "en": "Copy the command and execution mode back to the form and save the module as the form stands; if the form is invalid nothing is saved, this window stays and the form shows why",
    },
    "debug.status.empty": {"zh_CN": "命令为空", "en": "The command is empty"},
    "debug.status.no_entry": {
        "zh_CN": "没有选中条目；下面只检查命令本身",
        "en": "No entry is selected; only the command itself is checked below",
    },
    "debug.status.template": {
        "zh_CN": "模板没有条目可代入：下面只检查命令本身，不能运行",
        "en": "A template has no entry to fill in: only the command itself is checked below, and it cannot be run",
    },
    "debug.status.error": {"zh_CN": "无法运行：{detail}", "en": "Cannot run: {detail}"},
    "debug.status.ready": {
        "zh_CN": "可以运行：展开为 {count} 条命令",
        "en": "Ready to run: expands to {count} command(s)",
    },
    "debug.status.ready_notes": {
        "zh_CN": "可以运行，有 {count} 条提示，见下方",
        "en": "Ready to run, with {count} note(s) below",
    },
    "debug.status.started": {
        "zh_CN": "已对 {entry} 启动 {count} 条命令，输出见「运行输出」",
        "en": "Started {count} command(s) for {entry}; see Run output",
    },
    "debug.status.stopped": {
        "zh_CN": "已关闭从这里运行的程序",
        "en": "The programs started from here were closed",
    },
    "debug.status.run_failed": {"zh_CN": "运行失败：{detail}", "en": "Run failed: {detail}"},
    "debug.result.command": {
        "zh_CN": "命令 {index}（{mode}）",
        "en": "Command {index} ({mode})",
    },
    "debug.result.mode.direct": {"zh_CN": "直接执行", "en": "direct execution"},
    "debug.result.mode.shell": {"zh_CN": "Shell 执行", "en": "Shell execution"},
    "debug.result.mode.shell.windows": {"zh_CN": "批处理", "en": "batch file"},
    "debug.result.mode.script": {
        "zh_CN": "临时脚本，直接启动程序",
        "en": "Temporary script, the program is started directly",
    },
    "debug.result.arguments": {
        "zh_CN": "传给程序的参数：",
        "en": "Arguments passed to the program:",
    },
    "debug.result.shell_note": {
        "zh_CN": "整段交给系统 Shell 执行。",
        "en": "The whole text is passed to the system Shell.",
    },
    "debug.result.shell_note.windows": {
        "zh_CN": "整段存成批处理文件，由 cmd.exe 运行。",
        "en": "The whole text is saved as a batch file and run by cmd.exe.",
    },
    "debug.result.script_file": {"zh_CN": "<临时脚本文件>", "en": "<temporary script file>"},
    "debug.result.script_body": {
        "zh_CN": "写入临时脚本文件的内容：",
        "en": "Written to the temporary script file:",
    },
    "debug.result.notes": {"zh_CN": "提示", "en": "Notes"},
    "debug.result.unknown": {
        "zh_CN": "变量 {name} 既不是名单列也不是常量，按原样保留（Shell 执行时由 Shell 解释）",
        "en": "The variable {name} is neither a list column nor a constant and is kept as written (with Shell execution, the Shell interprets it)",
    },
    "debug.result.unknown.windows": {
        "zh_CN": "变量 {name} 既不是名单列也不是常量，按原样保留",
        "en": "The variable {name} is neither a list column nor a constant and is kept as written",
    },
    "debug.result.used": {
        "zh_CN": "命令用到的变量：{names}",
        "en": "Variables used by the command: {names}",
    },
    "debug.result.no_variables": {
        "zh_CN": "命令没有用到变量",
        "en": "The command uses no variables",
    },
    "debug.discard_title": {"zh_CN": "放弃修改？", "en": "Discard changes?"},
    "debug.discard_message": {
        "zh_CN": "这个窗口里的修改还没有应用到模块。放弃这些修改吗？",
        "en": "The changes in this window have not been applied to the module. Discard them?",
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
    "cross.command_direct_hint.windows": {
        "zh_CN": "直接启动程序；不会解释管道、重定向或 %变量%。",
        "en": "Start the program directly; pipes, redirection and %VARIABLES% are not interpreted.",
    },
    "cross.command_shell_hint": {
        "zh_CN": "整段交给系统 Shell，可以用管道、重定向、&& 和 Shell 变量；仅运行你理解并信任的命令。",
        "en": "Handed to the system Shell as a whole: pipes, redirection, && and Shell variables work. Only run commands you understand and trust.",
    },
    "cross.command_shell_hint.windows": {
        "zh_CN": "整段存成批处理文件，由 cmd.exe 运行。写法和 .bat 文件一样，可以写多行；仅运行你理解并信任的命令。",
        "en": "Saved as a batch file and run by cmd.exe. Written as in a .bat file, also over several lines. "
        "Only run commands you understand and trust.",
    },
    "cross.command_script_hint": {
        "zh_CN": "写一段 Python、MATLAB 或 R 脚本，运行时存成临时文件，用指定的程序打开；不经过 Shell。例如用 MRIcroGL 运行一段 Python。",
        "en": "Write a Python, MATLAB or R script. It is saved as a temporary file and opened with the program "
        "you name, without a Shell, e.g. a Python script run by MRIcroGL.",
    },
    "cross.remove_command_group": {
        "zh_CN": "删除命令组",
        "en": "Remove command group",
    },
    "cross.remove_command_group_title": {
        "zh_CN": "删除命令组 {index}？",
        "en": "Remove command group {index}?",
    },
    "cross.remove_command_group_confirm": {
        "zh_CN": "确定删除命令组 {index}？\n\n{command}\n\n删除后保存模块才会写入；保存前可以放弃更改恢复。",
        "en": "Remove command group {index}?\n\n{command}\n\nThe change is written when the module is saved; until then, discarding the changes restores it.",
    },
    "cross.remove_command_group_unapplied": {
        "zh_CN": "调试窗口里这个命令组还有没应用的修改，也会一起丢弃。",
        "en": "Changes to this group in the debug window that were not applied are discarded too.",
    },
    "cross.remove_command_group_keep": {
        "zh_CN": "保留",
        "en": "Keep",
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
    "cross.delete_module_confirm_dirty": {
        "zh_CN": (
            "删除选中的质控模块模板？它尚未保存的修改会一起删除，"
            "项目中的既有副本不会改变。"
        ),
        "en": (
            "Delete the selected QC module template? Its unsaved changes will "
            "be deleted with it. Existing project copies will not change."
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
    "environment.tab": {"zh_CN": "环境变量", "en": "Environment"},
    "environment.intro": {
        "zh_CN": (
            "查看器和 Shell 命令启动时得到的环境变量（PATH、FSLDIR、FREESURFER_HOME 等）。按自动读取、环境文件、代码的顺序执行，"
            "后面的覆盖前面的；只影响外部命令，不影响 EasyQC 自己。只保存在本机，对所有项目生效。"
        ),
        "en": (
            "The environment variables viewers and Shell commands are started with (PATH, FSLDIR, "
            "FREESURFER_HOME …). The automatic step, the environment file and the code run in this order, each going over the one before. "
            "Only external commands are affected, not EasyQC itself. Kept on this computer, for all projects."
        ),
    },
    "environment.automatic_group": {"zh_CN": "1. 自动读取", "en": "1. Automatic"},
    "environment.enable": {
        "zh_CN": "让外部命令使用终端里的环境变量",
        "en": "Give external commands the environment variables of your terminal",
    },
    "environment.hint.posix": {
        "zh_CN": (
            "默认勾选：EasyQC 启动时在后台运行你的 shell，由它自己决定读哪些设置文件"
            "（~/.bashrc、~/.profile、~/.bash_profile、~/.zshrc 等）。终端里能用的程序，从桌面图标启动时也能找到。"
            "改了这些文件之后点「重新读取」。"
        ),
        "en": (
            "Checked by default: when EasyQC starts it runs your shell in the background and leaves it to "
            "the shell which files it reads (~/.bashrc, ~/.profile, ~/.bash_profile, ~/.zshrc …). Programs that "
            "work in a terminal are then found too when EasyQC was opened from a desktop icon. After changing "
            "these files, click “Read again”."
        ),
    },
    "environment.hint.windows": {
        "zh_CN": (
            "默认勾选：读取 Windows 里保存的系统和用户环境变量。在系统设置里新增变量或 PATH 目录之后点「重新读取」，"
            "不用重启 EasyQC；改了已有变量的值要重启 EasyQC 才生效。"
        ),
        "en": (
            "Checked by default: reads the system and user environment variables saved in Windows. After adding a "
            "variable or a PATH folder in the system settings, click “Read again” instead of restarting EasyQC; a "
            "changed value of an existing variable needs a restart."
        ),
    },
    "environment.reload": {"zh_CN": "重新读取", "en": "Read again"},
    "environment.show": {"zh_CN": "查看变量…", "en": "Show variables…"},
    "environment.custom_group": {
        "zh_CN": "2. 环境文件和代码（可选）",
        "en": "2. Environment file and code (optional)",
    },
    "environment.custom_hint": {
        "zh_CN": (
            "自动读取缺了什么，在这里补。先执行环境文件，再执行代码；点「应用」才执行。"
            "代码以你的权限在本机执行，并以明文保存，不要写密码。"
        ),
        "en": (
            "Add here what the automatic step misses. The environment file runs first, then the code, when you "
            "click “Apply”. The code runs with your rights on this computer and is stored as plain text: do not "
            "put passwords in it."
        ),
    },
    "environment.file": {"zh_CN": "环境文件", "en": "Environment file"},
    "environment.file_placeholder.posix": {
        "zh_CN": "例如 /opt/lab/env.sh；~/.bashrc 等已由第 1 步读取，不用填",
        "en": "e.g. /opt/lab/env.sh; ~/.bashrc and the like are read in step 1",
    },
    "environment.file_placeholder.windows": {
        "zh_CN": "例如 D:\\lab\\env.bat（.bat 或 .cmd）",
        "en": "e.g. D:\\lab\\env.bat (.bat or .cmd)",
    },
    "environment.browse": {"zh_CN": "浏览…", "en": "Browse…"},
    "environment.choose_file": {"zh_CN": "选择环境文件", "en": "Choose an environment file"},
    "environment.code": {"zh_CN": "代码", "en": "Code"},
    "environment.code_placeholder.posix": {
        "zh_CN": (
            "例如：\n"
            "export FREESURFER_HOME=/opt/freesurfer\n"
            "export PATH=\"$FREESURFER_HOME/bin:$PATH\"\n"
            "module load fsl"
        ),
        "en": (
            "For example:\n"
            "export FREESURFER_HOME=/opt/freesurfer\n"
            "export PATH=\"$FREESURFER_HOME/bin:$PATH\"\n"
            "module load fsl"
        ),
    },
    "environment.code_placeholder.windows": {
        "zh_CN": (
            "例如：\n"
            "set \"PATH=D:\\MRIcroGL;%PATH%\"\n"
            "call D:\\miniconda3\\condabin\\conda.bat activate fsleyes"
        ),
        "en": (
            "For example:\n"
            "set \"PATH=D:\\MRIcroGL;%PATH%\"\n"
            "call D:\\miniconda3\\condabin\\conda.bat activate fsleyes"
        ),
    },
    "environment.apply": {"zh_CN": "应用", "en": "Apply"},
    "environment.discard": {"zh_CN": "放弃修改", "en": "Discard changes"},
    "environment.unapplied": {"zh_CN": "有未应用的修改", "en": "Changes not applied yet"},
    "environment.output": {"zh_CN": "输出", "en": "Output"},
    "environment.custom.running": {"zh_CN": "正在执行…", "en": "Running…"},
    "environment.custom.ready": {
        "zh_CN": "已生效，改动了 {count} 个变量：{names}",
        "en": "In effect; {count} variables changed: {names}",
    },
    "environment.custom.ready_none": {
        "zh_CN": "已执行，没有改动任何变量。变量前面要写 {keyword}。",
        "en": "Run, but no variable changed. Variables need {keyword} in front.",
    },
    "environment.custom.stage.file": {"zh_CN": "环境文件", "en": "the environment file"},
    "environment.custom.stage.code": {"zh_CN": "代码", "en": "the code"},
    "environment.custom.stage.both": {"zh_CN": "环境文件和代码", "en": "the environment file and the code"},
    "environment.custom.no_file": {
        "zh_CN": "没有生效：找不到环境文件。",
        "en": "Not in effect: the environment file was not found.",
    },
    "environment.custom.timeout": {
        "zh_CN": "没有生效：{stage}超过 {seconds} 秒没有执行完。",
        "en": "Not in effect: {stage} took longer than {seconds} seconds.",
    },
    "environment.custom.error": {
        "zh_CN": "没有生效：{stage}执行出错，见下面的输出。",
        "en": "Not in effect: {stage} ended with an error; see the output below.",
    },
    "environment.custom.no_result": {
        "zh_CN": "没有生效：{stage}中途退出了 shell（例如写了 exit）。",
        "en": "Not in effect: {stage} ended the shell early (for example with exit).",
    },
    "environment.custom.no_shell": {
        "zh_CN": "没有生效：找不到可以执行它的 shell。",
        "en": "Not in effect: no shell was found to run it.",
    },
    "environment.custom.previous_kept": {
        "zh_CN": "继续使用上一次生效的结果。",
        "en": "The last result that worked stays in use.",
    },
    "environment.status.off": {
        "zh_CN": "没有自动读取：外部命令从 EasyQC 启动时已有的变量开始。",
        "en": "Not read automatically: external commands start from the variables EasyQC was started with.",
    },
    "environment.status.reading": {"zh_CN": "正在读取…", "en": "Reading…"},
    "environment.status.ready": {
        "zh_CN": "已从 {shell} 读取，{count} 个变量与 EasyQC 启动时不同。",
        "en": "Read from {shell}; {count} variables differ from those EasyQC was started with.",
    },
    "environment.status.ready_terminal": {
        "zh_CN": "已从 {shell} 读取。EasyQC 是从终端启动的：以那个终端里的变量为准，只补上缺少的，涉及 {count} 个变量。",
        "en": "Read from {shell}. EasyQC was started in a terminal: that terminal's variables are kept and only missing ones added; {count} variables affected.",
    },
    "environment.status.ready_windows": {
        "zh_CN": "已读取系统和用户环境变量，补上了 {count} 个变量。",
        "en": "System and user variables read; {count} variables added to.",
    },
    "environment.status.timeout": {
        "zh_CN": "没有读到：{shell} 的启动设置超过 {seconds} 秒没有执行完。",
        "en": "Nothing read: the startup files of {shell} took longer than {seconds} seconds.",
    },
    "environment.status.no_shell": {
        "zh_CN": "没有读到：无法运行终端使用的 shell。",
        "en": "Nothing read: the shell your terminal uses could not be run.",
    },
    "environment.status.no_result": {
        "zh_CN": "没有读到：{shell} 在执行启动设置时提前退出。",
        "en": "Nothing read: {shell} ended while running its startup files.",
    },
    "environment.window_title": {"zh_CN": "外部命令的环境变量", "en": "Environment variables of external commands"},
    "environment.window_intro": {
        "zh_CN": "查看器和 Shell 命令启动时得到的变量。命令里自己写的 export 优先于这里的值。",
        "en": "The variables viewers and Shell commands are started with. An export written in the command goes before these values.",
    },
    "environment.secret": {
        "zh_CN": "密码或密钥，这里不显示内容；外部命令仍然会得到它",
        "en": "A password or key: its value is not shown here, but external commands still get it",
    },
    "environment.search": {"zh_CN": "按变量名或值查找，例如 FREESURFER", "en": "Find by name or value, e.g. FREESURFER"},
    "environment.origin.terminal": {"zh_CN": "自动读取", "en": "Automatic"},
    "environment.origin.custom": {"zh_CN": "环境文件或代码", "en": "File or code"},
    "environment.origin.inherited": {"zh_CN": "EasyQC 启动时", "en": "EasyQC at startup"},
    "software.label": {"zh_CN": "软件版本（可选）", "en": "Software versions (optional)"},
    "software.none": {"zh_CN": "未填写", "en": "Not stated"},
    "software.overview": {"zh_CN": "软件版本：{text}", "en": "Software versions: {text}"},
    "software.menu_empty": {"zh_CN": "（还没有软件版本）", "en": "(No versions yet)"},
    "software.menu_edit": {"zh_CN": "添加、修改或删除…", "en": "Add, correct or remove…"},
    "software.dialog_title": {"zh_CN": "软件版本", "en": "Software versions"},
    "software.name": {"zh_CN": "软件", "en": "Program"},
    "software.name_placeholder": {"zh_CN": "例如 FSLeyes", "en": "e.g. FSLeyes"},
    "software.version": {"zh_CN": "版本", "en": "Version"},
    "software.version_placeholder": {"zh_CN": "例如 1.13.0", "en": "e.g. 1.13.0"},
    "software.system": {"zh_CN": "操作系统", "en": "Operating system"},
    "software.system_placeholder": {"zh_CN": "可以不填，例如 Ubuntu 22.04.4 LTS", "en": "Optional, e.g. Ubuntu 22.04.4 LTS"},
    "software.system_detect": {"zh_CN": "自动获取", "en": "Detect"},
    "software.system_detect_tip": {"zh_CN": "填入这台电脑的操作系统和版本", "en": "Enter the operating system and version of this computer"},
    "software.add": {"zh_CN": "添加并选用", "en": "Add and use"},
    "software.save_edit": {"zh_CN": "保存修改", "en": "Save changes"},
    "software.cancel_edit": {"zh_CN": "取消修改", "en": "Cancel"},
    "software.editing": {
        "zh_CN": "正在修改 {text}。只改这个列表，已经填写它的命令不变。",
        "en": "Correcting {text}. Only this list changes; commands that state it keep it.",
    },
    "software.list": {"zh_CN": "本机用过的软件版本", "en": "Versions used on this computer"},
    "software.list_hint": {
        "zh_CN": "填过的，以及打开过的项目里模块写明的，都会记在这里。双击一条可以修改。修改或删除后，已填写的命令、模块和评分不变。",
        "en": "Holds the versions entered here and those stated in the modules of opened projects. Double-click one to correct it. Correcting or removing one changes no command, module or rating.",
    },
    "software.remove": {"zh_CN": "从列表中删除", "en": "Remove from the list"},
    "debug.environment": {"zh_CN": "环境变量…", "en": "Environment…"},
    "debug.environment_hint": {
        "zh_CN": "查看运行命令时程序得到的环境变量（PATH、FSLDIR 等）和它们的来源",
        "en": "Show the environment variables programs get when the command runs (PATH, FSLDIR …) and where they come from",
    },
    "debug.result.terminal_program": {
        "zh_CN": "程序 {name}：{path}（靠本机的环境变量设置找到；换一台电脑可能找不到，给别人用时写完整路径）",
        "en": "Program {name}: {path} (found through this computer's environment settings; another computer may not find it — write the full path when sharing)",
    },
    "cross.qc_window_tab": {"zh_CN": "质控窗口", "en": "QC window"},
    "cross.qc_start_group": {"zh_CN": "启动质控", "en": "Starting QC"},
    "cross.row_commands_group": {
        "zh_CN": "名单右键打开图像",
        "en": "Opening images from the lists (right-click)",
    },
    "cross.row_commands_close_previous": {
        "zh_CN": "右键「仅执行命令」前，先关闭之前用右键打开的查看器",
        "en": "Close the viewers opened by right-click before “Run command only” opens the next",
    },
    "cross.row_commands_close_previous_hint": {
        "zh_CN": (
            "默认不勾选：在质控总名单、质控结果里用右键打开的图像都保留，方便几条对比；"
            "看完可在名单右键「调试命令」窗口里点「运行中」，一起结束。"
            "名单右键「调试命令」里的运行同样按这个设置。"
            "质控窗口里看图仍按模块的「重新启动前关闭由 EasyQC 管理的查看器」。"
        ),
        "en": (
            "Unchecked by default: images opened by right-click in the master QC list or the "
            "QC results all stay open, so several items can be compared; when done, end them "
            "together from “Running” in the “Debug command” window of the list's right-click "
            "menu. Runs in that window follow this setting too. QC windows still follow the "
            "module's “Close viewers managed by EasyQC before relaunching”."
        ),
    },
    "cross.auto_open_viewer": {
        "zh_CN": "启动质控时自动打开当前条目的查看器",
        "en": "Open the current item's viewer when QC starts",
    },
    "cross.auto_open_viewer_hint": {
        "zh_CN": (
            "当前条目：模块第一次启动是队列第一条，之后是上次停下的那一条。"
            "关闭后，启动质控只打开评分窗口；需要看图时双击队列中的条目"
            "（包括当前条目），或点「下一个」。模块没有配置查看器命令时不会打开查看器。"
        ),
        "en": (
            "The current item is the queue's first item the first time a module "
            "starts, and afterwards the item you stopped at. When off, starting "
            "QC opens only the rating window; to open the viewer, double-click an "
            "item in the queue (including the current one) or use “Next”. Modules "
            "without a viewer command never open one."
        ),
    },
    "help.import.folder": {
        "zh_CN": '把一个文件夹里的子文件夹（或文件）名读成名单，每个名字一行。例如 /data/study 下有 sub-01、sub-02 两个文件夹，就得到两行。',
        "en": 'Builds the list from the names of the subfolders (or files) in a folder, one row per name. For example, a folder /data/study containing sub-01 and sub-02 gives two rows.',
    },
    "help.import.file": {
        "zh_CN": '读取一个表格文件，第一行是列名。支持 CSV、TSV、Excel（.xlsx/.xls）、TXT 和 LIST。例如 subjects.csv 的第一行：easyqcid,site,t1_path',
        "en": 'Reads a table file whose first row holds the column names: CSV, TSV, Excel (.xlsx/.xls), TXT or LIST. For example, the first row of subjects.csv: easyqcid,site,t1_path',
    },
    "help.import.text": {
        "zh_CN": '直接粘贴编号，用空格、逗号或换行分隔，读成一列。例如：sub-01, sub-02, sub-03',
        "en": 'Paste IDs separated by spaces, commas or line breaks; they are read as one column. For example: sub-01, sub-02, sub-03',
    },
    "help.import.path": {
        "zh_CN": '要读取的文件或文件夹的完整路径，也可以点「浏览…」选择。例如 /data/study/subjects.csv 或 C:\\data\\study',
        "en": 'Full path of the file or folder to read; you can also choose it with “Browse…”. For example /data/study/subjects.csv or C:\\data\\study',
    },
    "help.import.single_column": {
        "zh_CN": '只读到一列数据时（直接输入、单列 TXT/LIST）用作这一列的列名。只能用字母、数字和下划线，不能以数字开头。例如 easyqcid',
        "en": 'The column name used when only one column is read (direct input, a one-column TXT/LIST). Letters, digits and underscores only, not starting with a digit. For example easyqcid',
    },
    "help.import.read": {
        "zh_CN": '读取来源，生成导入草稿；可以在「预览与整理」里检查、筛选、新增列。这一步不改动质控总名单。',
        "en": 'Reads the source into an import draft, which you can check, filter and extend under “Preview and tidy up”. The master QC list is not changed by this step.',
    },
    "help.import.clear": {
        "zh_CN": '丢弃当前导入草稿；质控总名单不受影响。',
        "en": 'Discards the current import draft; the master QC list is not affected.',
    },
    "help.import.write_mode": {
        "zh_CN": '合并列：按匹配列把导入的列加到已有条目上，例如给名单补一列 t1_path；匹配列默认是 easyqcid，也可以用名单里的其他列。追加行：把导入的行加到名单末尾。替换现有名单：用导入内容整个替换质控总名单。',
        "en": 'Merge columns: adds the imported columns to the matching entries, e.g. a t1_path column for the existing list; entries match by easyqcid by default, or by other list columns. Append rows: adds the imported rows at the end. Replace list: replaces the whole master QC list with the import.',
    },
    "help.import.match_columns": {
        "zh_CN": '左边是质控总名单的列，右边是导入表里对应的列。默认 easyqcid = 导入表的编号列。合并列时可以换成名单里的其他列，也可以加几对，像 R 的 left_join：例如名单 subject = 导入表 sub、名单 session = 导入表 ses，两对都相同才算对上；按 subject 一列匹配时，一行年龄会写到这位被试的每一次扫描。没对上的导入行跳过，导入表里同一组匹配值出现多次时要先去重。',
        "en": 'The Master QC list column on the left, the matching imported column on the right. By default easyqcid = the imported ID column. When merging columns you can pick other list columns and add more pairs, like R\'s left_join: e.g. list subject = imported sub and list session = imported ses; a row matches only when both pairs are equal. Matching by subject alone writes one age to every scan of that subject. Imported rows without a match are skipped; keys that appear more than once in the import must be made unique first.',
    },
    "help.import.conflict": {
        "zh_CN": '导入的值和名单里已有的值不同时怎么办。合并列时：保留已有值，或用导入值更新。追加行时：去掉重复的行，或用导入的行替换编号相同的行。',
        "en": 'What to do when an imported value differs from the one in the list. When merging columns: keep the existing value, or update it with the imported one. When appending rows: drop duplicate rows, or replace rows with the same ID by the imported ones.',
    },
    "help.import.unmatched": {
        "zh_CN": '合并列时，导入表里有而质控总名单里没有的编号：作为新条目加入，或忽略。按名单的其他列匹配时，没对上的行一律跳过。',
        "en": 'When merging columns: IDs that are in the import but not in the master QC list are added as new entries, or ignored. When matching by other list columns, rows without a match are always skipped.',
    },
    "help.import.trim": {
        "zh_CN": '比较编号时忽略开头和结尾的空格，例如“ sub-01 ”和“sub-01”算同一条。',
        "en": 'Ignores leading and trailing spaces when comparing IDs; for example, “ sub-01 ” and “sub-01” match.',
    },
    "help.import.folder_pattern": {
        "zh_CN": '按名称挑选要读取的文件夹或文件。例如匹配方式选「开头是」并填 sub-，只读 sub- 开头的；「通配符」可写 sub-*_ses-01；「正则」可写 ^sub-[0-9]+$。',
        "en": 'Selects the folders or files to read by name. For example, “Starts with” and sub- reads only names starting with sub-; a wildcard can be sub-*_ses-01; a regular expression can be ^sub-[0-9]+$.',
    },
    "help.import.folder_scope": {
        "zh_CN": '在哪一层查找：直接下一级；指定层级（例如 2 表示子文件夹里的子文件夹）；或所有层级。',
        "en": 'Which levels to search: the direct children; a given level (e.g. 2 means the subfolders of the subfolders); or all levels.',
    },
    "help.import.parent_column": {
        "zh_CN": '同时输出一列相对父路径，例如 sub-01/anat/T1w.nii.gz 的父路径是 sub-01/anat；之后可用「新增列」公式拼出完整路径。',
        "en": 'Also outputs a column with the relative parent path, e.g. sub-01/anat for sub-01/anat/T1w.nii.gz; “New column” formulas can then build the full path.',
    },
    "help.constant.name": {
        "zh_CN": '在查看器命令里写成 {{名字}} 使用。只能用字母、数字和下划线，不能以数字开头。例如 DATA_ROOT',
        "en": 'Used in viewer commands as {{name}}. Letters, digits and underscores only, not starting with a digit. For example DATA_ROOT',
    },
    "help.constant.value": {
        "zh_CN": '常量的值，通常是数据根目录或程序路径。例如 DATA_ROOT 设为 /data/study 时，命令 freeview {{DATA_ROOT}}/{{easyqcid}}/T1.nii.gz 会展开为 freeview /data/study/sub-01/T1.nii.gz。',
        "en": "The constant's value, usually a data root folder or a program path. For example, with DATA_ROOT set to /data/study, the command freeview {{DATA_ROOT}}/{{easyqcid}}/T1.nii.gz expands to freeview /data/study/sub-01/T1.nii.gz.",
    },
    "help.constant.order": {
        "zh_CN": "按住行号上下拖动，调整常量的顺序。例如把 data_dir 拖到第一行。只影响显示的先后，不影响常量的值。",
        "en": "Drag a row number up or down to change the order of the constants. For example, drag data_dir "
        "to the first row. Only the order shown changes, not the values.",
    },
    "help.constant.order_search": {
        "zh_CN": "清空搜索框后可以拖动行号调整顺序。",
        "en": "Clear the search box to change the order by dragging the row numbers.",
    },
    "help.constant.template": {
        "zh_CN": '从「设置 › 常量模板」选已保存的常量加入本项目，适合多个项目共用的路径。',
        "en": 'Adds constants saved under Settings › Constant templates to this project; useful for paths shared by several projects.',
    },
    "help.module.name": {
        "zh_CN": '模块的内部 ID，用在评分文件夹（RatingFiles/模块名/质控员/）和结果列名（模块名.质控员.score1）里。只能用字母、数字和下划线，最多 32 个字符。例如 T1_QC',
        "en": "The module's internal ID, used in the rating folder (RatingFiles/module/rater/) and in result column names (module.rater.score1). Letters, digits and underscores only, at most 32 characters. For example T1_QC",
    },
    "help.module.label": {
        "zh_CN": '界面上显示的名字，可以用中文和空格，随时可以改。例如 T1 结构像质控',
        "en": 'The name shown in the interface; any text, and it can be changed at any time. For example T1 structural QC',
    },
    "help.module.rater": {
        "zh_CN": '评分人。评分按质控员分开保存，多人可以各自评同一批条目。只能用字母、数字和下划线，最多 32 个字符；留空时只能只读查看。例如 rater_a',
        "en": 'Who rates. Ratings are stored per rater, so several people can rate the same items. Letters, digits and underscores only, at most 32 characters; leave it empty to open the module read-only. For example rater_a',
    },
    "help.module.filter": {
        "zh_CN": '这个模块只检查质控总名单中满足条件的条目，例如 site 等于 A，或 t1_path 不为空。不设筛选时检查全部条目。',
        "en": 'This module only checks the entries of the master QC list that meet the conditions, e.g. site equals A, or t1_path is not empty. Without a filter it checks all entries.',
    },
    "help.module.clear_filter": {
        "zh_CN": '去掉筛选，检查质控总名单的全部条目。',
        "en": 'Removes the filter, so the module checks every entry of the master QC list.',
    },
    "help.module.view_filtered": {
        "zh_CN": '在单独窗口查看本模块的质控名单：筛选出的条目，按质控时的顺序排列。',
        "en": "Shows this module's QC list in a separate window: the entries selected by the filter, in the order of the QC.",
    },
    "help.module.order": {
        "zh_CN": '质控时条目的先后。可以按名单的顺序、随机排列，或按某几列排序，例如先按 site，再按 age。',
        "en": 'The order in which the entries are checked: as in the list, random, or sorted by columns, e.g. by site, then by age.',
    },
    "help.module.drag": {
        "zh_CN": '按住一行上下拖动，调整模块的顺序。',
        "en": 'Drag a row up or down to change the order of the modules.',
    },
    "order.title": {"zh_CN": "质控顺序", "en": "QC order"},
    "order.mode.list": {"zh_CN": "按名单的顺序", "en": "As in the list"},
    "order.hint.list": {
        "zh_CN": "和质控总名单里的先后一样。",
        "en": "The same order as in the master QC list.",
    },
    "order.mode.random": {"zh_CN": "随机排序", "en": "Random"},
    "order.hint.random": {
        "zh_CN": "打乱一次后就固定下来：重新打开、换电脑、换质控员，顺序都一样。以后名单加了条目，会插在随机的位置，原有条目的先后不变。",
        "en": "Shuffled once, then fixed: the same after reopening, on another computer and for every rater. "
        "Entries added to the list later go to random places; the others keep their order.",
    },
    "order.mode.columns": {"zh_CN": "按列排序", "en": "Sort by columns"},
    "order.hint.columns": {
        "zh_CN": "每次启动质控时，按当时名单里的值排序。空值排在最后。",
        "en": "Sorted by the values in the list each time QC starts. Empty values come last.",
    },
    "order.reshuffle": {"zh_CN": "重新打乱", "en": "Shuffle again"},
    "order.reshuffled": {
        "zh_CN": "已重新打乱，点“应用”后生效",
        "en": "Shuffled again; takes effect when you click Apply",
    },
    "order.apply": {"zh_CN": "应用", "en": "Apply"},
    "order.cancel": {"zh_CN": "取消", "en": "Cancel"},
    "order.columns_gone": {
        "zh_CN": "名单里已经没有这些排序列，请重新选择：{names}",
        "en": "The list no longer has these sort columns; choose again: {names}",
    },
    "order.set": {"zh_CN": "设置顺序", "en": "Set order"},
    "order.summary.list": {"zh_CN": "顺序：按名单", "en": "Order: as in the list"},
    "order.summary.random": {"zh_CN": "顺序：随机", "en": "Order: random"},
    "order.summary.columns": {"zh_CN": "顺序：按 {names} 排序", "en": "Order: sorted by {names}"},
    "order.descending": {"zh_CN": "{name}（降序）", "en": "{name} (descending)"},
    "order.edits_first": {
        "zh_CN": "请先保存或放弃当前模块更改，再设置质控顺序",
        "en": "Save or discard the changes to this module before setting the QC order",
    },
    "help.module.scores": {
        "zh_CN": '每行一个评分项：左边是名称，中间是可选的分值。分值可以写成范围 1-5、最大值 5（等于 1 到 5），这两种是数值，可以比大小；也可以写用英文逗号分隔的选项，例如 Poor,Fair,Good，这种是类别。右边显示类型。质控时每个评分项是一排按钮。',
        "en": 'One rating item per row: its name, then its options. Options can be a range such as 1-5 or a maximum such as 5 (meaning 1 to 5), which are numbers and have an order, or options separated by commas such as Poor,Fair,Good, which are categories. The type is shown on the right. During QC each rating item is a row of buttons.',
    },
    "help.module.add_tag": {
        "zh_CN": '标签是质控时可以勾选的标记，一个条目可以勾多个。例如 motion、ghosting、needs_review',
        "en": 'Tags are marks that can be ticked during QC; an item can have several. For example motion, ghosting, needs_review',
    },
    "help.module.save_template": {
        "zh_CN": '把这个模块存到「设置 › 质控模块模板」，其他项目可以用「从模板添加」复用。',
        "en": 'Saves this module under Settings › QC module templates, so other projects can reuse it with “Add from template”.',
    },
    "help.module.save_as_new": {
        "zh_CN": '按当前内容另存为一个新模块（要用新的模块名），原模块不变。',
        "en": 'Saves the current form as a new module (with a new module name); the original module is unchanged.',
    },
    "help.module.import": {
        "zh_CN": '从导出的模块文件（.json）添加模块。',
        "en": 'Adds a module from an exported module file (.json).',
    },
    "help.module.export": {
        "zh_CN": '把选中的模块导出为 .json 文件，可在其他项目里「导入模块」。',
        "en": 'Exports the selected module as a .json file that other projects can load with “Import module”.',
    },
    "help.module.from_template": {
        "zh_CN": '从「设置 › 质控模块模板」选择一个模板，新建模块。',
        "en": 'Creates a module from one of the templates under Settings › QC module templates.',
    },
    "help.association.enabled": {
        "zh_CN": "取消勾选后，这条关联的设置都保留，但不再带过来它的列；重新勾选就恢复。"
        "模块的命令或筛选用到这些列时，会提示缺少列。例如先停用 anat，换另一条试试，不必删掉重设。",
        "en": "Untick a rule to keep all its settings without bringing its columns over; tick it again to "
        "bring them back. Module commands or filters that use these columns then report them as missing. "
        "For example, turn anat off to try another rule, instead of deleting it and setting it up again.",
    },
    "help.module.commands": {
        "zh_CN": "切换到一个条目时运行的命令，用来打开它的图像。几个命令组分别启动，不互相等待；"
        "要先后运行的命令写在同一组里，例如先生成 scene 文件，再用 wb_view 打开它。",
        "en": "The commands that run when you go to an item, to open its images. Several command groups start "
        "separately and do not wait for each other; put commands that depend on each other in one group, for "
        "example one that writes a scene file and wb_view that opens it.",
    },
    "help.module.start": {
        "zh_CN": '用这个模块开始质控：打开质控窗口，并打开当前条目的图（第一次是第一条，之后从上次停下的地方继续）。',
        "en": "Starts QC with this module: opens the QC window and the current item's viewer (the first item the first time, afterwards the item where you stopped).",
    },
    'help.formula.syntax': {
        "zh_CN": '公式对每一行算一次，结果写进新列。写法：\n• 列：写在方括号里，如 [score]、[t1_path]；列名里有 ] 时写成 ]]。\n• 文字：写在英文双引号里，如 "rest"；文字里的双引号写两次 ""。\n• 数字直接写，小数点用英文句点：0.5；真假写 TRUE、FALSE。\n• 运算：+ - * / 算数；& 连接文字；= <> < <= > >= 比较（<> 是不等于）；AND、OR、NOT 组合条件；括号决定先算哪部分。\n• 函数：名字加括号，参数用英文逗号分开，如 LEFT([filename], 6)。\n例子：IF([score] >= 3, "pass", "review")，score 为 4 的行得到 pass，为 2 的行得到 review。\n下面会实时显示公式是否有效、引用了几列。',
        "en": 'The formula is computed once per row and the result goes into the new column. How to write it:\n• Columns go in square brackets, such as [score] or [t1_path]; write ] inside a name as ]].\n• Text goes in straight double quotes, such as "rest"; a quote inside text is written twice "".\n• Numbers are written as they are, with a full stop as decimal point: 0.5; true and false are TRUE and FALSE.\n• Operators: + - * / for arithmetic; & joins text; = <> < <= > >= compare (<> means not equal); AND, OR, NOT combine conditions; brackets set what is computed first.\n• Functions: a name with brackets, arguments separated by commas, such as LEFT([filename], 6).\nExample: IF([score] >= 3, "pass", "review") gives pass on a row whose score is 4 and review where it is 2.\nThe line below shows at once whether the formula is valid and how many columns it uses.',
    },
    'help.formula.column': {
        "zh_CN": '选一列，点「插入列」把它写进公式光标处，自动加上方括号。例如选 t1_path，插入 [t1_path]。',
        "en": 'Choose a column and click “Insert column” to put it at the cursor in the formula, with its brackets. For example, choosing t1_path inserts [t1_path].',
    },
    'help.formula.insert_column': {
        "zh_CN": '把左边选中的列写到公式光标处，例如 [t1_path]。手动输入时列名必须和表头完全一致，用这个按钮可以避免拼错。',
        "en": 'Puts the column chosen on the left at the cursor in the formula, e.g. [t1_path]. Typed names must match the header exactly; this button avoids typos.',
    },
    'help.formula.function': {
        "zh_CN": '选择要插入的函数。打开下拉列表后，把鼠标停在某个函数上，不用选中就能看到它的用法、参数和带结果的例子；选中后下方「函数说明」也会显示。',
        "en": 'Choose the function to insert. With the list open, rest the mouse on a function to see its use, arguments and a worked example without choosing it; once chosen, “Function details” below shows the same.',
    },
    'help.formula.insert_function': {
        "zh_CN": '在公式光标处插入所选函数的名字和一对括号，光标停在括号里，接着填参数。例如选 LEFT 后插入 LEFT()，再填成 LEFT([filename], 6)。',
        "en": "Inserts the chosen function's name and a pair of brackets at the cursor, leaving the cursor inside them for the arguments. For example, LEFT gives LEFT(), which you complete as LEFT([filename], 6).",
    },
    'help.formula.template': {
        "zh_CN": '常见任务的填空模板：选好模板、填上参数，点「生成公式」，公式会写进右边的公式框，可以继续修改。把鼠标停在下拉列表的各项上，可以先看每个模板能做什么。',
        "en": 'Fill-in templates for common tasks: choose one, fill in its fields and click “Generate formula”; the formula goes into the formula box on the right, where you can still edit it. Rest the mouse on the items of the list to see what each template does.',
    },
    'help.formula.template.fixed': {
        "zh_CN": '每一行都填同一个值。例子：类型选文本、值填 batch1，生成 "batch1"，所有行都是 batch1。类型选空值时生成 BLANK()，得到一列空值。',
        "en": 'Puts the same value on every row. Example: type Text and value batch1 gives "batch1", so every row reads batch1. Type Blank gives BLANK(), a column of blanks.',
    },
    'help.formula.template.concatenate': {
        "zh_CN": '把两列的文字连起来，中间可以加一段文字。例子：[subject] 是 sub-01、[session] 是 ses-02、中间文本填 _，生成 [subject] & "_" & [session]，得到 sub-01_ses-02。',
        "en": 'Joins the text of two columns, with optional text between them. Example: [subject] is sub-01, [session] is ses-02 and the middle text is _, giving [subject] & "_" & [session], i.e. sub-01_ses-02.',
    },
    'help.formula.template.extract': {
        "zh_CN": '以第一个分隔符为界，取它之前或之后的文字。例子：[filename] 是 sub-01_ses-02_T1w、分隔符 _：保留“分隔符之前”得 sub-01（TEXTBEFORE），“分隔符之后”得 ses-02_T1w（TEXTAFTER）。没有分隔符的行会报错。要取中间某一段，改用高级公式的 SPLITPART。',
        "en": 'Takes the text before or after the first separator. Example: [filename] is sub-01_ses-02_T1w with separator _: “Before the separator” gives sub-01 (TEXTBEFORE), “After the separator” gives ses-02_T1w (TEXTAFTER). Rows without the separator are errors. For a part in the middle, use SPLITPART in the advanced formula.',
    },
    'help.formula.template.conditional': {
        "zh_CN": '按一列是否满足条件，填两种结果之一。例子：[site] = A 时填 include，否则填 exclude，生成 IF([site] = "A", "include", "exclude")。数值列按大小比较；选项是数字的评分项也是，例如评分 >= 3 生成 IF(VALUE([模块.质控员.score1]) >= 3, …)。类别只能用 = 或 <>。这一列为空的行按不成立处理，还没评的条目也算在内。',
        "en": 'Puts one of two results depending on whether a column meets a condition. For example, include when [site] = A and exclude otherwise gives IF([site] = "A", "include", "exclude"). Number columns are compared by size, and so are scores whose options are numbers: score >= 3 gives IF(VALUE([module.rater.score1]) >= 3, …). Categories take = or <> only. Rows where the column is blank count as not holding, items not rated yet included.',
    },
    'help.formula.template.cleanup': {
        "zh_CN": '整理文字：去掉首尾空格、转大写或小写。例子：[site] 是“ Site-A ”，选“去空白并转小写”得到 site-a。常用在匹配或比较之前，避免因为空格或大小写对不上。',
        "en": 'Tidies text: removes surrounding spaces, or converts to upper or lower case. Example: [site] is “ Site-A ”; “Trim and lowercase” gives site-a. Useful before matching or comparing, so spaces or case do not get in the way.',
    },
    'help.formula.template.numeric': {
        "zh_CN": '两列之间，或一列和一个固定数之间加减乘除。例子：[score1] + [score2]；把月龄换成年龄：[age_months] / 12。任一边为空时结果为空；除数为 0 的行报错。',
        "en": 'Adds, subtracts, multiplies or divides two columns, or a column and a fixed number. Examples: [score1] + [score2]; months to years: [age_months] / 12. A blank on either side gives a blank; dividing by 0 is a row error.',
    },
    'help.formula.template.random': {
        "zh_CN": '每行生成一个 0 到 1 之间的随机数，同一个种子每次结果都一样，方便复现和写进方法部分。例子：新列命名为 random，再筛选 random 小于 0.1，随机抽出约 10% 的条目复查。',
        "en": 'Gives each row a random number between 0 and 1; the same seed always gives the same numbers, so the draw can be reproduced and reported. Example: name the new column random, then filter random less than 0.1 to pick about 10% of the items for a second check.',
    },
    'help.formula.fixed_type': {
        "zh_CN": '固定值的类型。文本会加引号；整数如 3；小数如 0.5；布尔值是 TRUE/FALSE，可用于之后的筛选；空值生成一列空单元格。',
        "en": 'The type of the fixed value. Text is quoted; Integer such as 3; Decimal such as 0.5; Boolean is TRUE/FALSE, handy for filtering later; Blank gives empty cells.',
    },
    'help.formula.fixed_value': {
        "zh_CN": '每一行都要填的值。例如 batch1（文本）、3（整数）、0.5（小数，用英文句点）。',
        "en": 'The value put on every row, e.g. batch1 (text), 3 (integer), 0.5 (decimal, with a full stop).',
    },
    'help.formula.concat_separator': {
        "zh_CN": '放在两列中间的文字，可以留空。例如 _ 得到 sub-01_ses-02，/ 得到 sub-01/ses-02。',
        "en": 'Text placed between the two columns; it may be empty. For example _ gives sub-01_ses-02, / gives sub-01/ses-02.',
    },
    'help.formula.extract_delimiter': {
        "zh_CN": '按哪个文字切开，只看第一次出现的位置，例如 _ 或 /。区分大小写；可以是多个字符，例如 _ses-。',
        "en": 'The text to split at; only its first occurrence counts, e.g. _ or /. Case-sensitive; it may be several characters, e.g. _ses-.',
    },
    'help.formula.extract_position.before': {
        "zh_CN": '保留第一个分隔符之前的部分。例如 sub-01_ses-02 按 _ 得 sub-01。',
        "en": 'Keeps the part before the first separator. For example sub-01_ses-02 split at _ gives sub-01.',
    },
    'help.formula.extract_position.after': {
        "zh_CN": '保留第一个分隔符之后的全部内容。例如 sub-01_ses-02_T1w 按 _ 得 ses-02_T1w。',
        "en": 'Keeps everything after the first separator. For example sub-01_ses-02_T1w split at _ gives ses-02_T1w.',
    },
    'help.formula.condition_compare': {
        "zh_CN": '和这一列比较的值，例如 A、rest 或 3。来源列是数值时按大小比较，这里必须填数字（例如 3 或 2.5）；是或否的列填 TRUE 或 FALSE；其他按文字比较，区分大小写，Rest 和 rest 不相等。来源列下面写着它的类型。',
        "en": 'The value the column is compared with, e.g. A, rest or 3. Numbers are compared by size, so enter a number here (e.g. 3 or 2.5); a yes/no column takes TRUE or FALSE; otherwise the comparison is by text and case-sensitive, so Rest and rest differ. The type is written under the source column.',
    },
    'help.formula.condition_values': {
        "zh_CN": '条件成立、不成立时分别填的内容，例如 include 和 exclude。两个都是数字时（例如 1 和 0）写成数值列；只填了一个数字时，另一种情况留空。',
        "en": 'What to put when the condition holds and when it does not, e.g. include and exclude. Two numbers, such as 1 and 0, make a number column; with one number and one empty field the other case is left blank.',
    },
    'help.formula.operator.=': {
        "zh_CN": '等于。例如 [site] = A：site 是 A 的行成立。区分大小写。',
        "en": 'Equals. For example [site] = A holds on rows whose site is A. Case-sensitive.',
    },
    'help.formula.operator.<>': {
        "zh_CN": '不等于。例如 [site] <> A：site 不是 A 的行成立。',
        "en": 'Not equal. For example [site] <> A holds on rows whose site is not A.',
    },
    'help.formula.operator.<': {
        "zh_CN": '小于。文本列按文字顺序，例如 B 小于 C、10 小于 9（按文字逐个字符比）；数值列按数值大小。',
        "en": 'Less than. Text columns are compared in text order, e.g. B is less than C, and 10 is less than 9 (compared character by character); numeric columns are compared by number.',
    },
    'help.formula.operator.<=': {
        "zh_CN": '小于或等于。文本列按文字顺序；数值列按数值大小。',
        "en": 'Less than or equal. Text columns are compared in text order; numeric columns are compared by number.',
    },
    'help.formula.operator.>': {
        "zh_CN": '大于。文本列按文字顺序，例如 C 大于 B；数值列按数值大小。',
        "en": 'Greater than. Text columns are compared in text order, e.g. C is greater than B; numeric columns are compared by number.',
    },
    'help.formula.operator.>=': {
        "zh_CN": '大于或等于。文本列按文字顺序；数值列按数值大小。',
        "en": 'Greater than or equal. Text columns are compared in text order; numeric columns are compared by number.',
    },
    'help.formula.cleanup.trim': {
        "zh_CN": '去掉开头和结尾的空格，中间的保留。“ sub-01 ”得 sub-01。',
        "en": 'Removes spaces at the start and end, keeping those in the middle. “ sub-01 ” gives sub-01.',
    },
    'help.formula.cleanup.upper': {
        "zh_CN": '英文字母转大写。site-a 得 SITE-A。',
        "en": 'Converts letters to upper case. site-a gives SITE-A.',
    },
    'help.formula.cleanup.lower': {
        "zh_CN": '英文字母转小写。Site-A 得 site-a。',
        "en": 'Converts letters to lower case. Site-A gives site-a.',
    },
    'help.formula.cleanup.trim_upper': {
        "zh_CN": '先去首尾空格再转大写。“ site-a ”得 SITE-A。',
        "en": 'Removes surrounding spaces, then converts to upper case. “ site-a ” gives SITE-A.',
    },
    'help.formula.cleanup.trim_lower': {
        "zh_CN": '先去首尾空格再转小写。“ Site-A ”得 site-a。',
        "en": 'Removes surrounding spaces, then converts to lower case. “ Site-A ” gives site-a.',
    },
    'help.formula.numeric.+': {
        "zh_CN": '加。例如 [score1] + [score2]，2 和 3 得 5。',
        "en": 'Add. For example [score1] + [score2]: 2 and 3 give 5.',
    },
    'help.formula.numeric.-': {
        "zh_CN": '减。例如 [post] - [pre]，5 和 3 得 2。',
        "en": 'Subtract. For example [post] - [pre]: 5 and 3 give 2.',
    },
    'help.formula.numeric.*': {
        "zh_CN": '乘。例如 [voxels] * 0.008，把体素数换成毫升。',
        "en": 'Multiply. For example [voxels] * 0.008 turns a voxel count into millilitres.',
    },
    'help.formula.numeric./': {
        "zh_CN": '除。例如 [age_months] / 12，30 得 2.5。除数为 0 的行报错。',
        "en": 'Divide. For example [age_months] / 12: 30 gives 2.5. Dividing by 0 is a row error.',
    },
    'help.formula.numeric_kind.column': {
        "zh_CN": '右边也是一列，逐行计算，例如 [score1] + [score2]。',
        "en": 'The right side is another column, computed row by row, e.g. [score1] + [score2].',
    },
    'help.formula.numeric_kind.fixed': {
        "zh_CN": '右边是同一个固定数，例如 [age_months] / 12。',
        "en": 'The right side is one fixed number, e.g. [age_months] / 12.',
    },
    'help.formula.numeric_value': {
        "zh_CN": '右边的固定数，可以是整数或小数（英文句点），例如 12 或 0.5。',
        "en": 'The fixed number on the right, an integer or a decimal (full stop), e.g. 12 or 0.5.',
    },
    'help.formula.random_seed': {
        "zh_CN": '0 到 4294967295 之间的整数。同一个种子每次生成的随机数都一样；换种子得到另一组。建议把用到的种子记在方法部分。',
        "en": 'An integer from 0 to 4294967295. The same seed always gives the same random numbers; another seed gives another set. Note the seed you used in your methods.',
    },
    'help.formula.random_seed_button': {
        "zh_CN": '随机换一个种子填进左边，之后要点「生成公式」才会更新公式。',
        "en": 'Puts another random seed on the left; click “Generate formula” afterwards to update the formula.',
    },
    'help.formula.generate': {
        "zh_CN": '按当前模板和参数生成公式，写进右边的公式框（会替换框里已有的公式）。生成后可以在公式框里继续修改，再点「预览结果」查看每行的结果。',
        "en": 'Builds the formula from the current template and fields and writes it into the formula box on the right (replacing what is there). You can still edit it, then click “Preview result” to see each row.',
    },
    'help.derive.name': {
        "zh_CN": '新列的名字，会成为质控总名单的表头。建议只用字母、数字和下划线，例如 scan_key 或 qc_pass；在公式里引用时写成 [scan_key]。',
        "en": "The new column's name, which becomes a header of the master QC list. Letters, digits and underscores are best, e.g. scan_key or qc_pass; refer to it in formulas as [scan_key].",
    },
    'help.derive.overwrite': {
        "zh_CN": '新列名和已有的列同名时，用新算出的值替换这一列。不勾选时同名会报错，已有的列不会被改。替换前会请你确认。',
        "en": 'When the new name matches an existing column, replaces that column with the newly computed values. Unticked, a matching name is an error and the existing column is left alone. You are asked to confirm before anything is replaced.',
    },
    'help.derive.tab.quick': {
        "zh_CN": '用填空模板生成公式，适合常见任务：固定值、连接两列、按分隔符提取、条件、文本清理、数值计算、随机数。',
        "en": 'Builds a formula from fill-in templates for common tasks: fixed value, joining two columns, extracting at a separator, conditions, text cleanup, arithmetic, random numbers.',
    },
    'help.derive.tab.advanced': {
        "zh_CN": '自己写公式，可以用全部函数和自定义函数。和快捷模板共用同一个公式框：在模板里生成的公式，可以到这里继续改。',
        "en": 'Write the formula yourself, with every built-in and custom function. It shares the formula box with the quick templates: a formula generated there can be refined here.',
    },
    'help.derive.tab.python': {
        "zh_CN": '用 Python（pandas）代码计算新列，适合公式写不出来的情况。代码在你的电脑上运行、拥有和 EasyQC 相同的权限，只运行你信任的代码。',
        "en": "Computes the new column with Python (pandas) code, for what formulas cannot do. The code runs on your computer with EasyQC's rights, so run only code you trust.",
    },
    'help.derive.tab.assign': {
        "zh_CN": '把条目随机分给几位评分者，结果写成一列。例如 3 位评分者、100 个条目、每条评 2 遍，每人约分到 67 条。',
        "en": 'Randomly assigns the items to raters and writes the result as a column. For example 3 raters, 100 items, each rated twice: about 67 items per rater.',
    },
    'help.derive.preview': {
        "zh_CN": '用当前公式对全部行（勾选“只计算筛选出的行”时只算这些行）试算一遍，不改动名单。会显示结果个数、空值和出错的行数；点「查看全部行…」看每一行。',
        "en": 'Trial-computes the current formula on all rows (only the filtered rows when that box is ticked) without changing the list. Shows how many results, blanks and errors there are; “View all rows…” shows each row.',
    },
    'help.derive.view_rows': {
        "zh_CN": '在单独的窗口里看预览的每一行：原来的列、新列的结果和出错原因。窗口可以最大化，可以只看出错的行。',
        "en": 'Shows every previewed row in its own window: the original columns, the new result and why a row failed. The window can be maximised and can show only the rows with errors.',
    },
    'help.derive.preview_filter.all': {
        "zh_CN": '显示预览的全部行。',
        "en": 'Shows every previewed row.',
    },
    'help.derive.preview_filter.error': {
        "zh_CN": '只显示计算出错的行，“错误”一列写着原因，例如“TEXTBEFORE 未找到分隔符”。',
        "en": 'Shows only the rows that failed; the Error column says why, e.g. a missing separator.',
    },
    'help.derive.preview_filter.empty': {
        "zh_CN": '只显示结果为空的行，便于检查是不是来源列本来就空。',
        "en": 'Shows only rows whose result is blank, to check whether the source column was blank already.',
    },
    'help.derive.assign.raters': {
        "zh_CN": '评分者名字，用逗号分开，例如 rater1, rater2, rater3。名字要和模块里填写的质控员一致，只能用字母、数字和下划线；两个名字不能一个包含另一个（如 rater1 和 rater10），否则按“包含”筛选会混在一起。',
        "en": 'Rater names separated by commas, e.g. rater1, rater2, rater3. They must match the raters entered in the modules, with letters, digits and underscores only; one name may not contain another (such as rater1 and rater10), or filtering by “contains” would mix them up.',
    },
    'help.derive.assign.per_item': {
        "zh_CN": '每个条目由几位不同的评分者评。例如填 2，每格写两个名字，如 rater1; rater3。不能超过评分者人数。',
        "en": 'How many different raters rate each item. For example 2 puts two names in each cell, such as rater1; rater3. It cannot exceed the number of raters.',
    },
    'help.derive.assign.seed': {
        "zh_CN": '填一个整数（如 2026），同样的名单和设置每次分得一样，可以复现；留空则每次随机不同。',
        "en": 'An integer (e.g. 2026) makes the same list and settings give the same assignment every time; leave it empty for a new random assignment each time.',
    },
    'help.derive.assign.strata': {
        "zh_CN": '按这一列分层分配：每一层里各人分到的条数也尽量相同。例如选 site，每个站点的条目都均匀分给每位评分者。这一列有空值时会报错。',
        "en": "Assigns within each value of this column, so every rater also gets about the same number in each group. For example, with site every site's items are spread evenly over the raters. Blank values in this column are an error.",
    },
    'help.table.filter': {
        "zh_CN": '只显示满足条件的行，例如 site 等于 A、fd_mean 大于 0.5。条件可以分组，组内、组间分别选“满足全部”或“满足任一”。筛选只改变显示，不删除数据；筛选后整列为空的列也会暂时不显示。',
        "en": 'Shows only the rows that meet conditions, e.g. site equals A, fd_mean greater than 0.5. Conditions can be grouped, choosing “all” or “any” within and between groups. Filtering only changes what is shown and deletes nothing; columns left blank by the filter are hidden for the time being.',
    },
    'help.table.sort': {
        "zh_CN": '按一列或几列排序，例如先按 site 升序、再按 fd_mean 降序。排序只改变显示顺序，不改动名单里的数据。',
        "en": 'Sorts by one or more columns, e.g. site ascending, then fd_mean descending. Sorting only changes the display order, not the data in the list.',
    },
    'help.table.columns': {
        "zh_CN": '选择显示哪些列、调整顺序、把常用的列固定在左边。只改变显示，不删除列；导出时按这里显示的列导出。',
        "en": 'Chooses which columns are shown, their order, and which stay pinned on the left. It only changes the display and deletes nothing; exports contain the columns shown here.',
    },
    'help.table.derive': {
        "zh_CN": '按公式、Python 代码或评分者分配新增一列，例如用 [subject] & "_" & [session] 拼出扫描编号。生成前可以预览每一行的结果。',
        "en": 'Adds a column computed by a formula, Python code or rater assignment, e.g. a scan key from [subject] & "_" & [session]. Each row\'s result can be previewed first.',
    },
    'help.table.delete_rows': {
        "zh_CN": '按条件删除质控总名单里的行，例如删除 site 等于 test 的行。删除前会显示要删的行数并请你确认；已有的评分记录不会被删除。',
        "en": 'Deletes rows of the master QC list that meet conditions, e.g. rows whose site is test. You see how many rows will go and confirm first; existing rating records are not deleted.',
    },
    'help.table.delete_columns': {
        "zh_CN": '勾选要删除的列，可以一次删除多列；easyqcid 不能删除。删除前会请你确认。',
        "en": 'Tick the columns to delete, several at a time if needed; easyqcid cannot be deleted. You confirm first.',
    },
    'help.table.rename_column': {
        "zh_CN": '给一列改名，例如把 T1 改成 t1_path。引用旧列名的模块筛选、查看器命令要自己改成新名字。',
        "en": 'Renames a column, e.g. T1 to t1_path. Module filters and viewer commands that use the old name must be updated by hand.',
    },
    'help.table.export': {
        "zh_CN": '把当前看到的表格（筛选、排序、显示的列都按当前设置）导出为 CSV 文件。',
        "en": 'Exports the table as currently shown (with the current filter, sort and columns) to a CSV file.',
    },
    'help.table.find': {
        "zh_CN": '跳到左边输入的 easyqcid 所在的行（必须完整输入）。',
        "en": 'Jumps to the row of the easyqcid typed on the left (it must be complete).',
    },
    'help.filter.operator': {
        "zh_CN": '选择比较方式。打开下拉列表后把鼠标停在各项上，可以看到每种比较方式的意思和例子。',
        "en": 'Chooses how to compare. With the list open, rest the mouse on an item to see what it means, with an example.',
    },
    'help.filter.op.formula': {
        "zh_CN": '按公式筛选：公式结果为真的行保留，写法和“新增列 › 高级公式”相同。例如 [fd_mean] > 0.5 AND [site] = "A"。',
        "en": 'Filters by formula: rows where it is true are kept; written as in New column › Advanced formula. For example [fd_mean] > 0.5 AND [site] = "A".',
    },
    'help.filter.op.==': {
        "zh_CN": '和值完全相同的行保留。例如 site 等于 A。文字区分大小写。',
        "en": 'Keeps rows whose value is exactly the same. For example site equals A. Text is case-sensitive.',
    },
    'help.filter.op.!=': {
        "zh_CN": '和值不同的行保留；这一列为空的行不保留。例如 site 不等于 A。',
        "en": 'Keeps rows whose value differs; rows where the column is blank are not kept. For example site not equal to A.',
    },
    'help.filter.op.contains': {
        "zh_CN": '文字里出现这段内容的行保留，不区分大小写。例如 easyqcid 包含 rest，sub-01_REST1 也算。',
        "en": 'Keeps rows whose text contains it, ignoring case. For example easyqcid contains rest also matches sub-01_REST1.',
    },
    'help.filter.op.startswith': {
        "zh_CN": '以这段文字开头的行保留，不区分大小写。例如 easyqcid 开头为 sub-1。',
        "en": 'Keeps rows whose text starts with it, ignoring case. For example easyqcid starts with sub-1.',
    },
    'help.filter.op.endswith': {
        "zh_CN": '以这段文字结尾的行保留，不区分大小写。例如 t1_path 结尾为 .nii.gz。',
        "en": 'Keeps rows whose text ends with it, ignoring case. For example t1_path ends with .nii.gz.',
    },
    'help.filter.op.>': {
        "zh_CN": '大于这个值的行保留。例如 fd_mean 大于 0.5。',
        "en": 'Keeps rows greater than the value. For example fd_mean greater than 0.5.',
    },
    'help.filter.op.>=': {
        "zh_CN": '大于或等于这个值的行保留，等于也算。例如 score 大于或等于 3。',
        "en": 'Keeps rows greater than or equal to the value. For example score at least 3.',
    },
    'help.filter.op.<': {
        "zh_CN": '小于这个值的行保留。例如 fd_mean 小于 0.2。',
        "en": 'Keeps rows less than the value. For example fd_mean less than 0.2.',
    },
    'help.filter.op.<=': {
        "zh_CN": '小于或等于这个值的行保留，等于也算。例如 score 小于或等于 2。',
        "en": 'Keeps rows less than or equal to the value. For example score at most 2.',
    },
    'help.filter.op.between': {
        "zh_CN": '在“从”和“到”之间的行保留，两端都算。例如 age 从 18 到 60。',
        "en": 'Keeps rows between “from” and “to”, both included. For example age from 18 to 60.',
    },
    'help.filter.op.in': {
        "zh_CN": '等于列出的任意一个值的行保留，每行写一个值。例如 site 属于 A、C 两行。',
        "en": 'Keeps rows equal to any of the listed values, one value per line. For example site in A and C on two lines.',
    },
    'help.filter.op.not_in': {
        "zh_CN": '不等于列出的任何一个值的行保留，每行写一个值；这一列为空的行不保留。',
        "en": 'Keeps rows equal to none of the listed values, one per line; rows where the column is blank are not kept.',
    },
    'help.filter.op.isna': {
        "zh_CN": '这一列为空的行保留，不用填值。例如 t1_path 为空，找出还没有路径的条目。',
        "en": 'Keeps rows where the column is blank; no value needed. For example t1_path is blank finds items without a path yet.',
    },
    'help.filter.op.notna': {
        "zh_CN": '这一列不为空的行保留，不用填值。例如 t1_path 不为空。',
        "en": 'Keeps rows where the column is not blank; no value needed. For example t1_path is not blank.',
    },
    'help.derive.generate': {
        "zh_CN": '按当前设置计算全部行（勾选“只计算筛选出的行”时只算这些行），把结果写进质控总名单的新列；在结果页可以选择只留在结果表里。都会记入工作日志。公式只要有一行出错，整列都不生成，并显示出错的例子；可以先点「预览结果」查看，或用 IFERROR 处理。',
        "en": 'Computes every row with the current settings (only the filtered rows when that box is ticked), writes the result into a new column of the master QC list, or on the results page keeps it in the results table if you choose so, and records it in the work journal. If the formula fails on any row, no column is made and examples of the failures are shown; preview first, or handle them with IFERROR.',
    },
    'help.filter.enabled': {
        "zh_CN": '取消勾选时，这条条件暂时不起作用，但会保留，之后可以再勾上，不用重新填写。',
        "en": 'Untick to switch this condition off for now; it is kept, so you can tick it again later without filling it in again.',
    },
    'help.filter.membership': {
        "zh_CN": '每行写一个值，例如\nA\nC\n表示 A 或 C。值要和单元格完全一致。',
        "en": 'One value per line, e.g.\nA\nC\nmeaning A or C. Values must match the cells exactly.',
    },
    'help.filter.join.all': {
        "zh_CN": '组内的条件要同时满足，例如 site 等于 A 并且 fd_mean 小于 0.5。',
        "en": 'Every condition in the group must hold, e.g. site equals A and fd_mean below 0.5.',
    },
    'help.filter.join.any': {
        "zh_CN": '组内满足任意一条就保留，例如 site 等于 A 或者 site 等于 B。',
        "en": 'A row is kept when any condition in the group holds, e.g. site equals A or site equals B.',
    },
    'help.filter.top_join.all': {
        "zh_CN": '每一组都要满足，行才保留。',
        "en": 'A row is kept only when every group holds.',
    },
    'help.filter.top_join.any': {
        "zh_CN": '满足任意一组就保留。例如第 1 组“site 等于 A 且 score 小于 2”，第 2 组“t1_path 为空”，两类行都会显示。',
        "en": 'A row is kept when any group holds. For example group 1 “site equals A and score below 2” and group 2 “t1_path is blank” shows both kinds of rows.',
    },
    'help.filter.add_condition': {
        "zh_CN": '在这一组里再加一条条件。',
        "en": 'Adds another condition to this group.',
    },
    'help.filter.add_group': {
        "zh_CN": '再加一组条件。组和组之间用上面的“满足全部组 / 满足任一组”连接，适合“(A 且 B) 或 C”这样的筛选。',
        "en": 'Adds another group of conditions. Groups are joined by “all groups / any group” above, for filters such as “(A and B) or C”.',
    },
    'help.sort.direction.True': {
        "zh_CN": '升序：从小到大、按字母 A 到 Z；空值排在最后。',
        "en": 'Ascending: smallest first, A to Z; blanks go last.',
    },
    'help.sort.direction.False': {
        "zh_CN": '降序：从大到小、按字母 Z 到 A；空值排在最后。',
        "en": 'Descending: largest first, Z to A; blanks go last.',
    },
    'help.sort.add': {
        "zh_CN": '再加一个排序条件。排在上面的先比，相同时再按下一个比，例如先按 site，再按 fd_mean。',
        "en": 'Adds another sort key. Upper keys are compared first and the next one breaks ties, e.g. site first, then fd_mean.',
    },
    'help.columns.front': {
        "zh_CN": '把选中的列移到最前面，紧跟在固定列之后。按住 Ctrl 或 Shift 可以选几列，例如搜索 anat，选中搜到的列，再点一次。',
        "en": 'Moves the selected columns to the front, right after the pinned ones. Hold Ctrl or Shift to select several, e.g. search for anat, select the columns found and click once.',
    },
    'help.columns.pin': {
        "zh_CN": '把选中的列固定在表格最左边，左右滚动时一直看得到，例如 easyqcid 和 site。',
        "en": 'Pins the chosen columns to the left edge, so they stay in view when scrolling sideways, e.g. easyqcid and site.',
    },
    'help.columns.search': {
        "zh_CN": '输入列名的一部分，只列出匹配的列，例如 score 列出 score1、score2。',
        "en": 'Type part of a column name to list only matching columns, e.g. score lists score1 and score2.',
    },
    "help.table.find_identity": {
        "zh_CN": '输入完整的 easyqcid 后按回车，跳到这一行。例如 sub-01_ses-01',
        "en": 'Type a complete easyqcid and press Enter to jump to its row. For example sub-01_ses-01',
    },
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
    "score.type": {"zh_CN": "类型", "en": "Type"},
    "score.type.number": {"zh_CN": "数值", "en": "Number"},
    "score.type.category": {"zh_CN": "类别", "en": "Category"},
    "score.type.number.help": {
        "zh_CN": "选项都是数字，新增列和统计时可以比大小、做计算。",
        "en": "All options are numbers: new columns can compare and calculate with them.",
    },
    "score.type.category.help": {
        "zh_CN": "选项是文字，没有大小，只能判断是不是某一项。",
        "en": "The options are words without an order: only “is it this one” can be asked.",
    },
    "column.type.number": {"zh_CN": "类型：数值", "en": "Type: number"},
    "column.type.number.options": {"zh_CN": "类型：数值（{options}）", "en": "Type: number ({options})"},
    "column.type.category.options": {"zh_CN": "类型：类别（{options}）", "en": "Type: category ({options})"},
    "column.type.boolean": {
        "zh_CN": "类型：是或否，比较值填 TRUE 或 FALSE",
        "en": "Type: yes or no; compare with TRUE or FALSE",
    },
    "column.type.text": {"zh_CN": "类型：文字", "en": "Type: text"},
    "column.type.other": {"zh_CN": "类型：其他", "en": "Type: other"},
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
    "cross.viewer_control_tooltip": {
        "zh_CN": '开启后，切换条目或重新打开查看器前，先关闭 EasyQC 启动的查看器窗口，避免窗口越开越多。只能关闭 EasyQC 直接启动的程序：如果命令通过 macOS 的 open -a 或其他启动后立即退出的包装程序打开查看器，窗口无法被关闭；请改为直接调用程序本身，例如 /Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL。',
        "en": 'When on, viewer windows started by EasyQC are closed before moving to another item or reopening the viewer, so windows do not pile up. Only programs EasyQC started directly can be closed: if the command opens the viewer through macOS open -a or another launcher that exits immediately, the window cannot be closed; call the program itself instead, e.g. /Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL.',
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
    "overview.closed": {
        "zh_CN": "打开这个项目后，这里显示它的名单、模块和评分进度。",
        "en": "Open this project to see its list, modules and rating progress here.",
    },
    "overview.facts": {
        "zh_CN": "{entries} 个条目，{modules} 个模块，{constants} 个常量，{ratings} 条评分",
        "en": "{entries} items, {modules} modules, {constants} constants, {ratings} ratings",
    },
    "overview.module": {"zh_CN": "模块", "en": "Module"},
    "overview.rater": {"zh_CN": "质控员", "en": "Rater"},
    "overview.rated": {"zh_CN": "已评 / 条目", "en": "Rated / items"},
    "overview.progress": {"zh_CN": "进度", "en": "Progress"},
    "overview.read_only": {"zh_CN": "只读", "en": "Read only"},
    "overview.filter_problem": {"zh_CN": "筛选无法应用", "en": "Filter cannot be applied"},
    "overview.row_tip": {
        "zh_CN": "{name}：双击打开这个模块的设置",
        "en": "{name}: double-click to open this module's settings",
    },
    "page.constants.hint": {
        "zh_CN": "命令和代码里写 ${{常量名}} 就能用，例如 ${{bids_dir}}；换电脑时只改这里。"
        "常量的值里也能用别的常量，例如 {{data_dir}}/BIDS；{{project_dir}} 是这个项目所在的文件夹。"
        "拖动行号可以排序。",
        "en": "Use them in commands and code as ${{NAME}}, for example ${{bids_dir}}; "
        "on another computer only these need changing. A value can use other constants, "
        "for example {{data_dir}}/BIDS; {{project_dir}} is the folder of this project. "
        "Drag the row numbers to reorder.",
    },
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
    # QC window status banners.
    "qc.read_only.rater_missing": {
        "zh_CN": (
            "只读：这个模块未填写质控员，评分不会保存。"
            "请到「质控模块」页填写质控员后重新启动质控。"
        ),
        "en": (
            "Read-only: no rater is set for this module, so ratings are not "
            "saved. Enter a rater on the QC modules page and start QC again."
        ),
    },
    "qc.read_only.watch_mode": {
        "zh_CN": "只读：这个模块设为仅查看，评分不会保存。",
        "en": "Read-only: this module is set to watch mode, so ratings are not saved.",
    },
    "qc.read_only.historical": {
        "zh_CN": "只读：正在查看历史评分记录，不能修改。",
        "en": "Read-only: this is a historical rating record and cannot be changed.",
    },
    "qc.read_only.path_too_long": {
        "zh_CN": "只读：评分文件的路径太长，这一条存不了评分。请把项目移到更浅的文件夹，或缩短模块名、质控员名。",
        "en": "Read-only: the path of the rating file is too long to save this item. Move the project to a folder nearer the drive root, or shorten the module or rater name.",
    },
    "qc.read_only.other": {"zh_CN": "只读：{reason}", "en": "Read-only: {reason}"},
    "qc.rater_missing.title": {"zh_CN": "未填写质控员", "en": "No rater"},
    "qc.rater_missing.text": {
        "zh_CN": (
            "模块「{module}」还没有填写质控员。填写后评分会按质控员保存；"
            "也可以只读打开，只看不评。"
        ),
        "en": (
            "Module “{module}” has no rater yet. Enter one to save ratings "
            "under that name, or open read-only to view without rating."
        ),
    },
    "qc.rater_missing.label": {"zh_CN": "质控员", "en": "Rater"},
    "qc.rater_missing.placeholder": {"zh_CN": "例如 rater1", "en": "e.g. rater1"},
    "qc.rater_missing.rule": {
        "zh_CN": (
            "只能用英文字母、数字和下划线，最多 32 个字符。"
            "会保存到模块设置，以后启动不再询问。"
        ),
        "en": (
            "Use up to 32 English letters, digits or underscores. It is saved "
            "to the module, so you will not be asked again."
        ),
    },
    "qc.rater_missing.invalid": {
        "zh_CN": (
            "质控员只能用英文字母、数字和下划线（最多 32 个），"
            "不能用中文、空格或 CON、NUL 等系统保留名。"
        ),
        "en": (
            "A rater name can only use English letters, digits and underscores "
            "(up to 32), with no spaces or reserved names such as CON or NUL."
        ),
    },
    "qc.rater_missing.save": {"zh_CN": "保存并启动", "en": "Save and start"},
    "qc.rater_missing.read_only": {"zh_CN": "以只读方式打开", "en": "Open read-only"},
    "qc.rater_missing.cancel": {"zh_CN": "取消", "en": "Cancel"},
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
    # Pages in their own windows (gui_qt/detachable_pages.py)
    "detach.tooltip": {"zh_CN": "在单独窗口中打开这一页", "en": "Open this page in its own window"},
    "detach.dock_tooltip": {
        "zh_CN": "这一页已在单独窗口中；点击放回主窗口",
        "en": "This page is in its own window; click to put it back",
    },
    "detach.placeholder": {
        "zh_CN": "「{name}」已在单独窗口中打开",
        "en": "“{name}” is open in its own window",
    },
    "detach.placeholder_hint": {
        "zh_CN": "关闭那个窗口（右上角 ×）或点「放回主窗口」，页面就回到这里。",
        "en": "Close that window (× in its title bar) or click “Put back” to bring the page back here.",
    },
    "detach.raise": {"zh_CN": "切换到该窗口", "en": "Go to that window"},
    "detach.dock": {"zh_CN": "放回主窗口", "en": "Put back"},
    "detach.window_title": {"zh_CN": "{name} — EasyQC", "en": "{name} — EasyQC"},
    "detach.window_title_project": {
        "zh_CN": "{name} · {project} — EasyQC",
        "en": "{name} · {project} — EasyQC",
    },
    # Code boxes and their templates (gui_qt/code_templates.py): listgen.* is
    # shared, listcode.* is QC list import › 代码生成, columncode.* 新增列 › Python.
    "listgen.language": {"zh_CN": "代码语言", "en": "Code language"},
    "listcode.code": {"zh_CN": "生成名单的代码", "en": "Code that builds the list"},
    "listgen.output": {"zh_CN": "代码运行输出", "en": "Code output"},
    "listgen.templates": {"zh_CN": "模板", "en": "Templates"},
    "listgen.templates.loaded": {"zh_CN": "模板：{name}", "en": "Template: {name}"},
    "listgen.templates.changed": {"zh_CN": "模板：{name}（已修改）", "en": "Template: {name} (changed)"},
    "listgen.templates.remark": {"zh_CN": "备注：{text}", "en": "Remark: {text}"},
    "listgen.window.open": {"zh_CN": "大窗口编辑", "en": "Large window"},
    "listcode.window_title": {"zh_CN": "名单代码", "en": "List code"},
    "listcode.run": {"zh_CN": "读取并预览", "en": "Read and preview"},
    "listgen.templates.none": {"zh_CN": "（还没有保存的模板）", "en": "(No saved templates)"},
    "listgen.templates.save": {"zh_CN": "保存为模板…", "en": "Save as template…"},
    "listgen.templates.manage": {"zh_CN": "管理模板…", "en": "Manage templates…"},
    "listgen.constants": {"zh_CN": "插入常量", "en": "Insert constant"},
    "listgen.constants.none": {
        "zh_CN": "（本项目还没有常量，可在「常量设置」里添加）",
        "en": "(This project has no constants; add them under “Constants”)",
    },
    "listgen.scope.project": {"zh_CN": "本项目", "en": "This project"},
    "listgen.scope.installation": {"zh_CN": "所有项目", "en": "All projects"},
    "listgen.scope.builtin": {"zh_CN": "内置", "en": "Built-in"},
    "listgen.scope_unavailable": {
        "zh_CN": "没有可以保存到的位置：请先打开一个项目",
        "en": "There is nowhere to save it: open a project first",
    },
    "listgen.hint.python": {
        "zh_CN": "把名单赋给 df（pandas 表格），每列一个字段；常量写成 const[\"名字\"]。"
        "可以直接用 pd、np、re、os、glob、Path，project_dir 是项目文件夹。按 Ctrl+Enter 或「读取并预览」运行。",
        "en": "Assign the list to df (a pandas DataFrame), one column per field; write a "
        "constant as const[\"NAME\"]. pd, np, re, os, glob and Path are ready to use; "
        "project_dir is the project folder. Run with Ctrl+Enter or “Read and preview”.",
    },
    "listgen.language.python": {"zh_CN": "Python", "en": "Python"},
    "listgen.language.shell": {"zh_CN": "Shell", "en": "Shell"},
    "listgen.language.shell.windows": {"zh_CN": "批处理（cmd）", "en": "Batch (cmd)"},
    "listgen.hint.shell.windows": {
        "zh_CN": "代码存成批处理文件，在项目文件夹里由 cmd.exe 运行，写法和 .bat 文件一样。打印的内容就是名单：第一行含逗号或制表符时按 CSV/TSV 读取"
        "（第一行是列名），否则每行一个值，读成「单列字段名」这一列。常量写成 {{名字}}，或用环境变量 %名字%。",
        "en": "The code is saved as a batch file and run by cmd.exe in the project folder; write it as in a "
        ".bat file. What it prints is the list: when the first line has a comma or a tab it is read as CSV/TSV "
        "(first line = column names), otherwise each line is one value of the “Single-column field name” "
        "column. Write a constant as {{NAME}}, or use the environment variable %NAME%.",
    },
    "listgen.hint.shell": {
        "zh_CN": "命令在项目文件夹里运行，打印的内容就是名单：第一行含逗号或制表符时按 CSV/TSV 读取（第一行是列名），"
        "否则每行一个值，读成「单列字段名」这一列。常量写成 {{名字}}，或用环境变量 $名字。",
        "en": "The command runs in the project folder and what it prints is the list: when the "
        "first line has a comma or a tab it is read as CSV/TSV (first line = column names), "
        "otherwise each line is one value of the “Single-column field name” column. Write a "
        "constant as {{NAME}}, or use the environment variable $NAME.",
    },
    "listgen.placeholder.python": {
        "zh_CN": "# 例如：把 DATA_ROOT 下的 sub-* 文件夹读成名单\n"
        "root = Path(const[\"DATA_ROOT\"])\n"
        "names = sorted(p.name for p in root.glob(\"sub-*\") if p.is_dir())\n"
        "df = pd.DataFrame({{\"easyqcid\": names}})\n"
        "df[\"t1_path\"] = [str(root / n / \"anat\" / f\"{{n}}_T1w.nii.gz\") for n in names]",
        "en": "# For example: list the sub-* folders under DATA_ROOT\n"
        "root = Path(const[\"DATA_ROOT\"])\n"
        "names = sorted(p.name for p in root.glob(\"sub-*\") if p.is_dir())\n"
        "df = pd.DataFrame({{\"easyqcid\": names}})\n"
        "df[\"t1_path\"] = [str(root / n / \"anat\" / f\"{{n}}_T1w.nii.gz\") for n in names]",
    },
    "listgen.placeholder.shell.windows": {
        "zh_CN": "rem 例如：每个文件夹一行\n"
        "dir /b /ad \"{{DATA_ROOT}}\"\n\n"
        "rem 或者打印 CSV（第一行是列名）\n"
        "rem echo easyqcid,folder\n"
        "rem for /f \"delims=\" %%i in ('dir /b /ad \"{{DATA_ROOT}}\"') do echo %%i,{{DATA_ROOT}}\\%%i",
        "en": "rem For example: one folder per line\n"
        "dir /b /ad \"{{DATA_ROOT}}\"\n\n"
        "rem or print CSV (first line = column names)\n"
        "rem echo easyqcid,folder\n"
        "rem for /f \"delims=\" %%i in ('dir /b /ad \"{{DATA_ROOT}}\"') do echo %%i,{{DATA_ROOT}}\\%%i",
    },
    "listgen.placeholder.shell": {
        "zh_CN": "# 例如：每行一个编号\n"
        "ls {{DATA_ROOT}} | grep '^sub-'\n\n"
        "# 或者打印 CSV（第一行是列名）\n"
        "# echo \"easyqcid,t1_path\"\n"
        "# for d in \"$DATA_ROOT\"/sub-*; do echo \"$(basename \"$d\"),$d/anat/T1w.nii.gz\"; done",
        "en": "# For example: one ID per line\n"
        "ls {{DATA_ROOT}} | grep '^sub-'\n\n"
        "# or print CSV (first line = column names)\n"
        "# echo \"easyqcid,t1_path\"\n"
        "# for d in \"$DATA_ROOT\"/sub-*; do echo \"$(basename \"$d\"),$d/anat/T1w.nii.gz\"; done",
    },
    "listgen.stop": {"zh_CN": "停止运行", "en": "Stop"},
    "listgen.running": {
        "zh_CN": "正在运行代码…可以点「停止运行」中止",
        "en": "Running the code… click “Stop” to cancel",
    },
    "listgen.result.done": {
        "zh_CN": "{language} · {seconds} 秒 · 得到 {rows} 行、{columns} 列（{detected}）",
        "en": "{language} · {seconds} s · {rows} rows, {columns} columns ({detected})",
    },
    "listgen.result.failed": {
        "zh_CN": "{language} · {seconds} 秒 · 出错，没有生成草稿",
        "en": "{language} · {seconds} s · error, no draft was made",
    },
    "listgen.result.stopped": {
        "zh_CN": "{language} · 已停止，没有生成草稿",
        "en": "{language} · stopped, no draft was made",
    },
    "listgen.detected.table": {"zh_CN": "df 表格", "en": "the df table"},
    "listgen.detected.csv": {"zh_CN": "按 CSV 读取，第一行是列名", "en": "read as CSV, first line = column names"},
    "listgen.detected.tsv": {"zh_CN": "按 TSV 读取，第一行是列名", "en": "read as TSV, first line = column names"},
    "listgen.detected.lines": {"zh_CN": "每行一个值", "en": "one value per line"},
    "listgen.replace.title": {"zh_CN": "载入模板", "en": "Load template"},
    "listgen.replace.confirm": {
        "zh_CN": "用模板「{name}」替换编辑框里现有的代码？",
        "en": "Replace the code in the editor with the template “{name}”?",
    },
    "listgen.save.title": {"zh_CN": "保存代码模板", "en": "Save code template"},
    "listgen.save.name": {"zh_CN": "模板名称", "en": "Template name"},
    "listcode.name_placeholder": {"zh_CN": "例如 BIDS 被试文件夹", "en": "e.g. BIDS subject folders"},
    "listgen.save.description": {"zh_CN": "备注", "en": "Remark"},
    "listcode.remark_placeholder": {
        "zh_CN": "可选，例如 需要常量 DATA_ROOT",
        "en": "Optional, e.g. needs the constant DATA_ROOT",
    },
    "listgen.save.scope": {"zh_CN": "保存到", "en": "Save to"},
    "listgen.save.overwrite_title": {"zh_CN": "覆盖模板", "en": "Overwrite template"},
    "listgen.save.overwrite": {
        "zh_CN": "「{scope}」里已经有模板「{name}」。要用现在的代码覆盖它吗？",
        "en": "“{scope}” already has a template “{name}”. Overwrite it with this code?",
    },
    "listgen.save.done": {
        "zh_CN": "已保存模板「{name}」（{scope}）",
        "en": "Saved the template “{name}” ({scope})",
    },
    "listcode.templates_title": {"zh_CN": "名单代码模板", "en": "List code templates"},
    "listgen.manage.load": {"zh_CN": "载入到编辑框", "en": "Load into editor"},
    "listgen.manage.save": {"zh_CN": "保存修改", "en": "Save changes"},
    "listgen.manage.unsaved_title": {"zh_CN": "未保存的修改", "en": "Unsaved changes"},
    "listgen.manage.unsaved": {
        "zh_CN": "模板「{name}」的名称或备注改过，还没有保存。要保存吗？",
        "en": "The name or remark of the template “{name}” was changed but not saved. Save it?",
    },
    "listgen.manage.delete": {"zh_CN": "删除", "en": "Delete"},
    "listgen.manage.select": {"zh_CN": "选择左侧的模板查看代码", "en": "Select a template on the left to see its code"},
    "listgen.manage.delete_title": {"zh_CN": "删除模板", "en": "Delete template"},
    "listgen.manage.delete_confirm": {
        "zh_CN": "删除「{scope}」里的模板「{name}」？删除后不能恢复。",
        "en": "Delete the template “{name}” from “{scope}”? This cannot be undone.",
    },
    "listcode.no_templates": {
        "zh_CN": "这里还没有模板。在「质控名单导入 › 代码生成」写好代码后，用「模板 › 保存为模板…」保存。",
        "en": "No templates here yet. Write the code under “QC list import › Code”, then save it "
        "with “Templates › Save as template…”.",
    },
    "listgen.manage.no_project": {
        "zh_CN": "打开一个项目后才能使用本项目的模板。",
        "en": "Open a project to use this project’s templates.",
    },
    "listgen.manage.where.project": {
        "zh_CN": "保存在当前项目的设置里，只在这个项目中可用。",
        "en": "Kept in the current project’s settings and available in this project only.",
    },
    "listgen.manage.where.installation": {
        "zh_CN": "保存在这台电脑的 EasyQC 里，所有项目都能使用。",
        "en": "Kept in EasyQC on this computer and available in every project.",
    },
    "cross.list_generators_tab": {"zh_CN": "名单代码", "en": "List code"},
    "cross.column_code_tab": {"zh_CN": "新增列代码", "en": "Column code"},
    "columncode.code": {"zh_CN": "处理表格的代码", "en": "Code that changes the table"},
    "columncode.window_title": {"zh_CN": "新增列代码", "en": "Column code"},
    "columncode.run": {"zh_CN": "运行", "en": "Run"},
    "columncode.templates_title": {"zh_CN": "新增列代码模板", "en": "Column code templates"},
    "columncode.no_templates": {
        "zh_CN": "这里还没有模板。在「新增列 › Python」写好代码后，用「模板 › 保存为模板…」保存。",
        "en": "No templates here yet. Write the code under “New column › Python”, then save it "
        "with “Templates › Save as template…”.",
    },
    "columncode.name_placeholder": {"zh_CN": "例如 从编号提取站点", "en": "e.g. Site from the ID"},
    "columncode.remark_placeholder": {
        "zh_CN": "可选，例如 编号要以站点字母开头",
        "en": "Optional, e.g. IDs must start with the site letters",
    },
    "help.columncode.code": {
        "zh_CN": "用 Python 处理表格 df，例如 df[\"site\"] = df[\"easyqcid\"].str[:3] 新增一列 site。"
        "按 Ctrl+Enter 运行，确认下方的变化后再应用。运行在你的电脑上、拥有和 EasyQC 相同的权限，只运行你信任的代码。",
        "en": "Changes the table df with Python; for example, df[\"site\"] = df[\"easyqcid\"].str[:3] adds "
        "the column site. Run it with Ctrl+Enter and check the changes below before applying. The code runs "
        "on your computer with EasyQC’s rights, so run only code you trust.",
    },
    "help.columncode.templates": {
        "zh_CN": "载入、保存或管理代码模板。「本项目」的模板存在项目设置里；「所有项目」的模板存在这台电脑的 EasyQC 里。"
        "总名单、导入草稿和质控结果的 Python 页共用同一组模板，例如把提取站点的代码存到「所有项目」。",
        "en": "Loads, saves or manages code templates. “This project” templates are kept in the project "
        "settings; “All projects” templates are kept in EasyQC on this computer. The Python pages of the "
        "master list, the import draft and the QC results share them; for example, keep code that takes "
        "the site from the ID under “All projects”.",
    },
    "help.columncode.constants": {
        "zh_CN": "在光标处插入本项目的常量，例如 const[\"DATA_ROOT\"]。",
        "en": "Inserts a project constant at the cursor, for example const[\"DATA_ROOT\"].",
    },
    "help.columncode.columns": {
        "zh_CN": "在光标处插入表格里的一列，包括质控结果列，例如 df['fd_mean']、df['T1_QC.r1.score1']。"
        "列很多时先在搜索框里输入几个字。",
        "en": "Inserts one of the table’s columns at the cursor, QC results included, for example "
        "df['fd_mean'] or df['T1_QC.r1.score1']. Type a few letters in the search box when there are many.",
    },
    "help.module.software": {
        "zh_CN": (
            "这条命令用到的外部软件、版本和操作系统，例如 FSLeyes 1.13.0 on Ubuntu 22.04.4 LTS。"
            "可以不填，也可以选几个。用过一次后，以后在任何项目中都能直接选择。"
            "所选版本随模块导出，并保存到评分文件中。"
            "EasyQC 不核对填写的版本。"
        ),
        "en": (
            "The external programs this command uses, with version and operating system, for example "
            "FSLeyes 1.13.0 on Ubuntu 22.04.4 LTS. Optional; several can be chosen. A version used once "
            "can be chosen in every project. The choice is exported "
            "with the module and saved with the ratings. EasyQC does not check it."
        ),
    },
    "help.listcode.code": {
        "zh_CN": "用 Python 或 Shell 代码生成名单。Python：给 df 赋一个表格，例如 "
        "df = pd.DataFrame({{\"easyqcid\": [\"sub-01\", \"sub-02\"]}})。Shell：打印名单，例如 "
        "ls {{DATA_ROOT}}。运行在你的电脑上、拥有和 EasyQC 相同的权限，只运行你信任的代码。",
        "en": "Builds the list with Python or Shell code. Python: assign a table to df, for example "
        "df = pd.DataFrame({{\"easyqcid\": [\"sub-01\", \"sub-02\"]}}). Shell: print the list, for "
        "example ls {{DATA_ROOT}}. The code runs on your computer with EasyQC’s rights, so run only "
        "code you trust.",
    },
    "help.listcode.code.windows": {
        "zh_CN": "用 Python 或批处理代码生成名单。Python：给 df 赋一个表格，例如 "
        "df = pd.DataFrame({{\"easyqcid\": [\"sub-01\", \"sub-02\"]}})。批处理：打印名单，例如 "
        "dir /b {{DATA_ROOT}}。运行在你的电脑上、拥有和 EasyQC 相同的权限，只运行你信任的代码。",
        "en": "Builds the list with Python or batch code. Python: assign a table to df, for example "
        "df = pd.DataFrame({{\"easyqcid\": [\"sub-01\", \"sub-02\"]}}). Batch: print the list, for "
        "example dir /b {{DATA_ROOT}}. The code runs on your computer with EasyQC’s rights, so run only "
        "code you trust.",
    },
    "help.import.code_language": {
        "zh_CN": "选择代码语言。两种语言各自保留编辑框里的代码，切换不会丢失。例如先用 Shell 试 ls，再换成 Python 加列。",
        "en": "Chooses the code language. Each language keeps its own code, so switching loses "
        "nothing; for example, try ls in Shell, then switch to Python to add columns.",
    },
    "help.import.code_language.windows": {
        "zh_CN": "选择代码语言。两种语言各自保留编辑框里的代码，切换不会丢失。例如先用批处理试 dir /b，再换成 Python 加列。",
        "en": "Chooses the code language. Each language keeps its own code, so switching loses "
        "nothing; for example, try dir /b in a batch file, then switch to Python to add columns.",
    },
    "help.import.code_window": {
        "zh_CN": "在独立的大窗口中编辑同一段代码并查看输出，适合较长的代码。两处内容始终一致，例如在大窗口改一行，页面上同时改变。",
        "en": "Opens the same code and its output in a large window of its own, for long code. Both always "
        "show the same text; for example, change a line in the large window and the page changes too.",
    },
    "help.listcode.templates": {
        "zh_CN": "载入、保存或管理代码模板。「本项目」的模板存在项目设置里；「所有项目」的模板存在这台电脑的 EasyQC 里；"
        "「内置」的模板随 EasyQC 提供，例如 ReadFromBIDS 把 BIDS 数据集里的 NIfTI 文件读成名单。"
        "内置模板改动后另存到「本项目」或「所有项目」。",
        "en": "Loads, saves or manages code templates. “This project” templates are kept in the project "
        "settings; “All projects” templates are kept in EasyQC on this computer; “Built-in” templates "
        "come with EasyQC, e.g. ReadFromBIDS lists the NIfTI files of a BIDS dataset. Save a changed "
        "built-in template under “This project” or “All projects”.",
    },
    "help.listcode.constants": {
        "zh_CN": "在光标处插入本项目的常量：Python 中是 const[\"DATA_ROOT\"]，Shell 中是 {{DATA_ROOT}}。"
        "Shell 里也可以用环境变量 $DATA_ROOT。",
        "en": "Inserts a project constant at the cursor: const[\"DATA_ROOT\"] in Python, {{DATA_ROOT}} in "
        "Shell. In Shell you can also use the environment variable $DATA_ROOT.",
    },
    "help.listcode.constants.windows": {
        "zh_CN": "在光标处插入本项目的常量：Python 中是 const[\"DATA_ROOT\"]，批处理中是 {{DATA_ROOT}}。"
        "批处理里也可以用环境变量 %DATA_ROOT%。",
        "en": "Inserts a project constant at the cursor: const[\"DATA_ROOT\"] in Python, {{DATA_ROOT}} in a "
        "batch file. There you can also use the environment variable %DATA_ROOT%.",
    },
}


# Existing v6 widgets predate the catalog. This explicit compatibility registry
# lets them participate in runtime switching while owners are migrated to stable
# message keys. Longer phrases are applied before shorter terms.
SOURCE_TRANSLATIONS: Mapping[str, str] = {
    "工作日志": "Journal",
    "为当前条目写工作日志": "Write a journal entry about the current item",
    '开启后，切换条目或重新打开查看器前，先关闭 EasyQC 启动的查看器窗口，避免窗口越开越多。只能关闭 EasyQC 直接启动的程序：如果命令通过 macOS 的 open -a 或其他启动后立即退出的包装程序打开查看器，窗口无法被关闭；请改为直接调用程序本身，例如 /Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL。': (
        'When on, viewer windows started by EasyQC are closed before moving to another item or reopening the viewer, so windows do not pile up. Only programs EasyQC started directly can be closed: if the command opens the viewer through macOS open -a or another launcher that exits immediately, the window cannot be closed; call the program itself instead, e.g. /Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL.'
    ),
    "已取消启动质控": "QC start cancelled.",
    "写工作日志…": "Write journal entry…",
    "评分日志": "Rating history",
    "公式": "Formula",
    "新增列方式": "New column mode",
    "评分者名单": "Rater list",
    "随机种子": "Random seed",
    "例如：rater1, rater2, rater3": "e.g. rater1, rater2, rater3",
    "请输入非空列名": "Please enter a non-empty column name",
    "当前表格不能分配评分者": "This table cannot assign raters",
    "评分者分配任务没有返回正确的列名": "The rater assignment task did not return the column name",
    "覆盖同名列": "Overwrite existing column",
    "覆盖同名列(以当前数据重新计算并替换现有值)": (
        "Overwrite existing column (recompute and replace values with current data)"
    ),
    "评分者分配": "Rater assignment",
    "评分者（逗号分隔）": "Raters (comma-separated)",
    "每条由几人评": "Raters per row",
    "随机种子（可选）": "Random seed (optional)",
    "预览前20行": "Preview first 20 rows",
    "生成分配表": "Generate assignment table",
    "每条随机分给几位不同的评分者，每人分到的条数尽量相同；选了分层列时，"
    "每层里也尽量相同（分层列有空值会报错）。结果写进上面的新列：每格是分到的评分者，"
    "按填写的顺序用“; ”隔开，例如“rater1; rater3”。评分时，在模块的质控名单筛选里"
    "设“这一列 包含 rater1”即可。评分者名字要和模块里的质控员一致。":
        "Each row is randomly given several different raters, and every rater "
        "gets about the same number of rows; with a stratum column selected, "
        "each stratum is balanced too (a blank stratum value raises an error). "
        "The result goes into the new column above: each cell lists the row's "
        "raters in the order typed, separated by \"; \", for example "
        "\"rater1; rater3\". To rate, set the module's QC-list filter to "
        "\"this column contains rater1\". Rater names must match the module's rater.",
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
    "勾选的才应用": "Only ticked rules apply",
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
    "查看名单": "View list",
    "按列排序至少要有一条排序规则": "Sorting by columns needs at least one sort rule",
    "随机顺序的编号必须是非负整数": "The number of a random order must be a whole number, 0 or more",
    "模块里保存的质控顺序无法读取": "The QC order stored in the module cannot be read",
    "写入前会校验 easyqcid、重复行和字段冲突；失败不会修改原名单。": (
        "Before writing, EasyQC validates easyqcid, duplicate rows and field "
        "conflicts. A failure leaves the original list unchanged."
    ),
    "支持算术、比较以及 abs、round、isna、notna、fillna、contains、"
    "startswith、endswith、isin；不支持 Python 代码或 SQL。": (
        "Supports arithmetic, comparisons, abs, round, isna, notna, fillna, "
        "contains, startswith, endswith and isin. Python code and SQL are not supported."
    ),
    "勾选要显示的列，拖动改变顺序；固定列始终在最前面。": (
        "Tick the columns to show and drag them into order. Pinned columns always come first."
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
    "请先保存或放弃当前质控修改，再打开其他名单": (
        "Save or discard the current QC changes before opening another list."
    ),
    "请先保存或放弃当前质控修改，再切换项目": (
        "Save or discard the current QC changes before switching projects."
    ),
    "请先保存或放弃当前模块修改，再切换项目": (
        "Save or discard the module changes before switching projects."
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
    "对上 {count}": "Matched {count}",
    "没对上 {count}": "No match {count}",
    "匹配值重复 {count}": "Repeated keys {count}",
    "匹配值为空 {count}": "Blank keys {count}",
    "名单中没对上 {count}": "List rows not matched {count}",
    "质控总名单中没对上导入表的条目（新列留空）：{ids}": "Master QC list entries with no matching imported row (new columns stay blank): {ids}",
    "质控总名单的条目都对上了": "Every Master QC list entry has a matching imported row",
    "合并列": "Merge columns",
    "质控总名单的匹配列": "Master QC list match column",
    "质控总名单里用来匹配的列。默认 easyqcid；合并列时也可以选名单里的其他列，例如 subject。": "The Master QC list column used for matching. easyqcid by default; when merging columns you can pick another list column, e.g. subject.",
    "导入表的匹配列": "Imported match column",
    "导入表中与左边名单列对应的列；按 easyqcid 匹配时，写入时这一列的值作为 easyqcid。": "The imported column that corresponds to the list column on the left; when matching by easyqcid, its values become easyqcid.",
    "选择导入表的列": "Choose an imported column",
    "添加匹配列": "Add match column",
    "再加一对匹配列，所有对都相同才算对上，例如 subject = sub 和 session = ses": "Add another pair of match columns; rows match only when every pair is equal, e.g. subject = sub and session = ses",
    "按名单的其他列匹配（像 left join）：一行导入数据可以填名单里的多行；没对上的行跳过，不加新条目；同一组匹配值在导入表中出现多次时要先去重。": "Matching by other list columns (like a left join): one imported row can fill several list rows; imported rows without a match are skipped, not added as entries; keys that appear more than once in the import must be made unique first.",
    "去掉这一对匹配列": "Remove this pair of match columns",
    "去掉": "Remove",
    "先用筛选选出来源组和目标组，再用一对或几对“来源列 = 目标列”对接，勾选要带到目标行的列。一个来源可以对多个目标，一个目标只能对一个来源，行不会对上自己。关联列显示来源的原值，只读、实时更新，不复制也不修改评分。": "Pick a source group and a target group with filters, join them by one or more “source column = target column” pairs, and tick the columns to show on the target rows. One source can feed several targets, a target takes only one source, and a row never matches itself. Linked columns show the source's own values, are read-only and stay up to date; ratings are never copied or changed.",
    "来源组": "Source group",
    "目标组": "Target group",
    "对接变量": "Join columns",
    "添加对接变量": "Add join column",
    "只看已勾选": "Ticked only",
    "带到目标行的列": "Columns to show on target rows",
    "搜索列名": "Search columns",
    "总表中暂时没有这一列": "This column is not in the results table yet",
    "全部 {count} 行": "All {count} rows",
    "筛选后 {count} 行": "{count} rows after filtering",
    "请选好对接变量：左边是来源组的列，右边是目标组的列": "Choose the join columns: the source group column on the left, the target group column on the right",
    "目标组 {targets} 行中 {matched} 行对上来源组": "{matched} of {targets} target rows match the source group",
    "；{count} 行对上多个来源，不能应用：一个目标行只能对上一个来源，多对一请分成几条关联": "; {count} match several sources and cannot be applied: a target row takes only one source; for many-to-one, make several links",
    "关联名称不能为空": "The link name cannot be empty",
    "关联“{name}”：请选好对接变量：左边是来源组的列，右边是目标组的列": "Link “{name}”: choose the join columns: the source group column on the left, the target group column on the right",
    "关联“{name}”：对接变量重复：{columns}": "Link “{name}”: join column used twice: {columns}",
    "关联“{name}”：至少勾选一列带过去，并填写新列名": "Link “{name}”: tick at least one column to show and give it a new column name",
    "新列名不能重复，也不能和总表中的列重名：{column}": "New column names must be unique and differ from the results table columns: {column}",
    "关联“{name}”无效：{reason}": "Link “{name}” is not valid: {reason}",
    "匹配：{pairs}（名单列 = 导入表列）。": "Matching: {pairs} (list column = imported column).",
    "没对上或匹配值为空的 {count} 行不写入。": "{count} imported rows with no match or a blank key are not written.",
    "请选好每一对匹配列：左边是质控总名单的列，右边是导入表的列": "Choose every pair of match columns: the Master QC list column on the left, the imported column on the right",
    "匹配列重复：{columns}": "Match column used twice: {columns}",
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
    "导入草稿已变化，请重新整理": "The import draft has changed; make the change again",
    "所选模块已不存在，请重新选择": "The selected module no longer exists. Select it again.",
    "范围的结束不能小于起始，例如 0-4": (
        "The end of a range cannot be smaller than its start, for example 0-4"
    ),
    "数量必须是正整数，例如 4 表示 1 到 4": (
        "The count must be a positive whole number, for example 4 means 1 to 4"
    ),
    "用英文逗号分隔的选项不能为空、不能重复，也不能含换行": (
        "Options separated by commas cannot be empty or repeated, "
        "and cannot contain a line break"
    ),
    "未知占位符保持原样；多行脚本、分号和重定向需将本模块设为 Shell 执行。": "Unknown placeholders are preserved. For multi-line scripts, command separators and redirection, set this module to Shell execution.",
    "名单删除正在完成，请稍候": (
        "List deletion is finishing. Please wait."
    ),
    "名单写入正在完成，请稍候": (
        "List write is finishing. Please wait."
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
    "名单匹配任务返回了无效结果": (
        "The list match task returned an invalid result."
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
    "请先在模块列表中选择要删除的模块": "Select the module to delete in the module list first.",
    "命令执行方式": "Execution mode",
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
    "实际值": "Actual value",
    "类别没有大小，请用 = 或 <> 比较": "Categories have no order; compare with = or <>",
    "这一列只有是和否，比较值请填 TRUE 或 FALSE": "This column holds only yes and no; enter TRUE or FALSE as the value",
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
    "例如 DATA_ROOT": "e.g. DATA_ROOT",
    "例如 /data/study": "e.g. /data/study",
    "显示标签": "Display label",
    "质控员（留空为只读）": "Rater (leave blank for read-only)",
    "基本信息": "Basic information",
    "评分项": "Rating items",
    "选项（逗号分隔）": "Options (comma-separated)",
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
    "模板服务不可用": "Template service is not available",
    "模块候选无效": "Invalid QC module candidate",
    "读取常量失败": "Could not read the constants",
    "读取项目模块失败": "Could not read the project modules",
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
    "公式函数参数": "Formula function arguments",
    "公式函数结果示例": "Formula function worked example",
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
    "计算表达式": "Expression",
    "生成列": "Create column",
    "使用快捷模板或 EasyQC 公式生成新列": (
        "Create a new column with a quick template or EasyQC Formula"
    ),
    "例如：scan_key 或 qc_pass": "For example: scan_key or qc_pass",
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
    "数值列的比较值必须是数字": "The compare value of a numeric column must be a number",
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
    "比较值": "Compare value",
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
    "代码生成": "Code",
    "已停止运行代码；导入草稿未改变": "The code run was stopped; the import draft was not changed",
    "代码运行出错；导入草稿未改变": "The code failed; the import draft was not changed",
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
    "对筛选出的行计算并预览新增列结果和逐行错误": "Compute the new column for the filtered rows and preview results and row errors",
    "筛选后隐藏整列为空的列": "Hide columns that are blank after filtering",
    "设了筛选时，筛选出的行里整列为空的列不显示，导出也不含；easyqcid、固定列和筛选条件用到的列照常显示。": (
        "With a filter applied, columns that are blank in every filtered row are neither shown nor exported; "
        "easyqcid, pinned columns and columns used by filter conditions are always shown."
    ),
    "只计算筛选出的行": "Compute only the filtered rows",
    "范围是打开本窗口时表格筛选出的行（按 easyqcid 记住）。勾选后，预览和生成都只用这些行。": (
        "These are the rows the table's filter showed when this window opened (remembered by easyqcid). "
        "When ticked, both preview and generate use only these rows."
    ),
    "表格现在筛选出的行和打开本窗口时不同；这里仍按打开时的行计算。要按现在的筛选计算，请重新打开本窗口。": (
        "The rows the table's filter shows now differ from those when this window opened; "
        "this window still computes the rows it opened with. To use the current filter, open this window again."
    ),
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
    "未处理的错误": "Unhandled error",
    "发生未处理的错误，EasyQC 仍会继续运行。详细信息已写入日志文件：": (
        "An unhandled error occurred; EasyQC will keep running. "
        "Details were written to the log file:"
    ),
    "发生未处理的错误，EasyQC 仍会继续运行。日志文件不可用。": (
        "An unhandled error occurred; EasyQC will keep running. "
        "The log file is unavailable."
    ),
    "日志记录受限": "Limited logging",
    "配置错误": "Configuration error",
    "项目操作错误": "Project action error",
    "项目状态": "Project status",
    "表格操作错误": "Table action error",
    "质控操作错误": "QC action error",
    "质控结果错误": "QC results error",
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
    "正在整理导入草稿…": "Updating import draft…",
    "正在更新导入预览…": "Updating import preview…",
    "正在计算匹配…": "Calculating match…",
    "匹配结果还在按当前设置重新计算，算完后才能写入质控总名单": (
        "The match is still being recalculated for the current settings; "
        "write the Master QC list once it is done"
    ),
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
    "选择范围过大": "Selection too large",
    "选中的单元格过多，请缩小选择范围后再复制。": (
        "Too many cells are selected; narrow the selection before copying."
    ),
    "请先读取导入数据": "Read import data first.",
    "请先保存当前修改，再进入只读模式": (
        "Save the current changes before entering read-only mode."
    ),
    "尚未保存": "Unsaved changes",
    "EasyQC 项目配置": "EasyQC project configuration",
    "已登记项目": "Registered project",
    "配置任务状态": "Configuration task status",
    "直接输入名单": "Direct-entry list",
    "为质控总名单新增列": "Add a column to the Master QC list",
    "为导入草稿新增列": "Add a column to the import draft",
    "仅在导入单列数据时使用": "Use only when importing one data column",
    "例如 easyqcid 或 scanner_model": "For example: easyqcid or scanner_model",
    "单列字段名": "Single-column field name",
    # Folder/file match validation (models/folder_match.py).
    "匹配模式不能为空": "Match pattern cannot be empty",
    "精确层级必须是整数": "Exact depth must be an integer",
    "精确层级必须大于或等于 1": "Exact depth must be 1 or greater",
    "匹配项和相对父路径字段名不能相同": (
        "The matched-item and relative-parent field names must be different"
    ),
    "匹配项字段名必须是文本": "The matched-item field name must be text",
    "相对父路径字段名必须是文本": "The relative-parent field name must be text",
    "匹配项字段名必须是有效字段名"
    "（只能包含字母、数字和下划线，不能以数字开头，也不能是 Python 关键字）": (
        "The matched-item field name is not valid (use letters, digits and "
        "underscores only; it cannot start with a digit or be a Python keyword)"
    ),
    "相对父路径字段名必须是有效字段名"
    "（只能包含字母、数字和下划线，不能以数字开头，也不能是 Python 关键字）": (
        "The relative-parent field name is not valid (use letters, digits and "
        "underscores only; it cannot start with a digit or be a Python keyword)"
    ),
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
    "无需填写值": "No value required",
    "每行一个值": "One value per line",
    "固定所选列": "Pin selected column",
    "取消固定所选列": "Unpin selected column",
    "移到最前": "Move to front",
    "把所选列移到最前面": "Move selected columns to the front",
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
    "新增列前十行预览": "First ten rows of the new-column preview",
    "可用于表达式的现有列": "Existing columns available to the expression",
    "预览新增列结果": "Preview new-column result",
    "新增列计算表达式": "New-column expression",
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
    # QC list import validation (models/folder_match.py,
    # core/configuration_service.py).
    (
        re.compile(
            r"^单列字段名不合法: (?P<name>.*)"
            r"（只能包含字母、数字和下划线，且不能以数字开头）$"
        ),
        "Invalid single-column field name: {name} (use letters, digits and "
        "underscores only; it cannot start with a digit)",
    ),
    (re.compile(r"^不支持的目标类型: (?P<value>.*)$"), "Unsupported target type: {value}"),
    (re.compile(r"^不支持的匹配方式: (?P<value>.*)$"), "Unsupported match method: {value}"),
    (re.compile(r"^不支持的查找范围: (?P<value>.*)$"), "Unsupported search scope: {value}"),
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
        re.compile(r"^关联规则已保存，但界面刷新失败：(?P<value>.*)$", re.DOTALL),
        "Association rules were saved, but refreshing the view failed: {value}",
    ),
    (
        re.compile(r"^项目加载失败；请返回项目管理页重新加载。\n(?P<detail>[\s\S]+)$"),
        "Project loading failed. Return to project management and reload "
        "the project.\n{detail}",
    ),
    (
        re.compile(r"^模块质控名单：(?P<module>.*)$"),
        "QC list of the module — {module}",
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
        re.compile(r"^(?P<value>AND|OR) 写在两个条件中间，例如：(?P<name>.*)$"),
        "{value} goes between two conditions, for example: {name}",
    ),
    (
        re.compile(r"^(?P<name>.*) 已经存在，没有覆盖；要覆盖它，请写出完整的文件名$"),
        "{name} already exists and was not overwritten; to overwrite it, enter its full name",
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
    (re.compile(r"^对上 (?P<count>[\d,]+)$"), "Matched {count}"),
    (re.compile(r"^没对上 (?P<count>[\d,]+)$"), "No match {count}"),
    (re.compile(r"^匹配值重复 (?P<count>[\d,]+)$"), "Repeated keys {count}"),
    (re.compile(r"^匹配值为空 (?P<count>[\d,]+)$"), "Blank keys {count}"),
    (re.compile(r"^名单中没对上 (?P<count>[\d,]+)$"), "List rows not matched {count}"),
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
        "Added {count} import-draft rows; nothing has been written yet.",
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
            r"(?P<columns_list>.*)；评分记录已保留$"
        ),
        "Deleted {count} Master QC list columns: {columns_list}; "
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
            r"(?P<columns_list>.*)。\n"
            r"现有评分记录不会被删除。是否继续？$"
        ),
        "Delete {count} columns from the Master QC list: {columns_list}.\n"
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
        re.compile(
            r"^第 (?P<row>\d+) 行评分项的分值“(?P<value>.*)”无效：(?P<msg_reason>.*)$",
            re.S,
        ),
        "Rating item {row}: the options \"{value}\" are not valid. {msg_reason}",
    ),
    (
        re.compile(r"^范围或数量最多 (?P<max>\d+) 个选项$"),
        "A range or count gives at most {max} options",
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
    r"：多命令请改用 MULTICMD 与 ;\| 分隔，或改用 Shell 或批处理执行"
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
def _compile_message_template(template: str) -> tuple[re.Pattern[str], int]:
    """Turn ``"列 {name} 不存在"`` into a whole-text regex and its fixed length."""

    parts: list[str] = []
    fixed = 0
    for literal, field, _spec, _conversion in string.Formatter().parse(template):
        parts.append(re.escape(literal))
        fixed += len(literal)
        if field is not None:
            parts.append(f"(?P<{field}>.*?)")
    return re.compile("".join(parts), re.S), fixed


def _message_patterns() -> tuple[tuple[re.Pattern[str], str], ...]:
    compiled = [
        (*_compile_message_template(chinese), english)
        for chinese, english in i18n_sources.PATTERNS
    ]
    # Most fixed text first, so "列已存在: {v}(...)" is tried before "列已存在: {v}".
    compiled.sort(key=lambda entry: -entry[1])
    return tuple((pattern, english) for pattern, _fixed, english in compiled)


_MESSAGE_PATTERNS = _message_patterns()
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


def system_language() -> str:
    """The interface language to start with when the user has not chosen one."""

    return _ui_language.system_language()


_TRANSLATED_EVENTS = frozenset({QEvent.Type.Paint, QEvent.Type.Show})


def _message(key: str, language: str) -> str:
    """The text of ``key``; on Windows that of ``key.windows`` where there is one.

    What Linux and macOS run with the Shell is a batch file there, with a name,
    a way to write it and examples of its own.
    """

    message = MESSAGES.get(f"{key}.windows") if platform.system() == "Windows" else None
    return (message or MESSAGES[key])[language]


class LanguageController(QObject):
    """Own the effective Qt language, persistence and presentation bindings."""

    languageChanged = Signal(str)

    # Whether any controller of this process has put English into a widget.
    _translated = False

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
            stored = self._settings.value(LANGUAGE_SETTING_KEY)
            if stored is not None and str(stored) in SUPPORTED_LANGUAGES:
                self._language = str(stored)
            else:
                # No choice yet (or an unusable one): follow the system
                # language. The result is not stored, so the interface keeps
                # following the system until the user picks a language.
                if stored is not None:
                    self._settings.remove(LANGUAGE_SETTING_KEY)
                self._language = system_language()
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
            localized = _message(key, self._language)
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
        self._watch_widgets()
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
            separators = self._message_part(
                "separators_seps", shell_warning.group("separators")
            )
            return (
                f"Direct execution does not interpret Shell separators {separators}. "
                "Use separate command groups, MULTICMD with ;|, or Shell (batch file) execution. "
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
        if exact is None:
            exact = i18n_sources.EXACT.get(source)
        if exact is not None:
            return exact
        if "\n" in source:
            # Several messages shown together, each of them known: line by
            # line, or the last value of the first one would take the others.
            lines = source.split("\n")
            translated = [self.translate_source(line) for line in lines]
            if all(
                new != line or not _HAN_RE.search(line)
                for line, new in zip(lines, translated)
            ):
                return "\n".join(translated)
        for pattern, template in (*_SOURCE_PATTERNS, *_MESSAGE_PATTERNS):
            match = pattern.fullmatch(source)
            if match:
                return template.format(
                    **{
                        name: self._message_part(name, value)
                        for name, value in match.groupdict().items()
                    }
                )
        # Unknown mixed text may contain project-defined identifiers that happen
        # to equal interface vocabulary. Partial replacement would corrupt that
        # business text, so only catalogued whole strings and structured
        # patterns are translated.
        if "\n" in source:
            # Several messages reported together (e.g. more than one viewer
            # command failed at once): each line is one whole message.
            lines = source.split("\n")
            translated = [self.translate_source(line) for line in lines]
            if translated != lines:
                return "\n".join(translated)
        return source

    def list_separator(self) -> str:
        """Separator between names in running text: "、" or ", "."""

        return ", " if self._language == "en" else "、"

    def _message_part(self, name: str, value: str | None) -> str:
        """Fill one group of an ``i18n_sources`` pattern (see its conventions)."""

        text = "" if value is None else value
        if name.startswith("msg_"):
            return self.translate_source(text)
        if name.endswith("_list"):
            return text.replace("、", ", ")
        if name.endswith("_seps"):
            # Shell separators quoted as 「;」、「换行」 -> ";", newline
            return (
                text.replace("「换行」", "newline")
                .replace("「", "\"")
                .replace("」", "\"")
                .replace("、", ", ")
            )
        return text

    def install_application(self, app: QApplication) -> None:
        """Localize newly shown EasyQC dialogs and dynamic labels."""

        if not isinstance(app, QApplication):
            raise TypeError("LanguageController requires a QApplication")
        previous = getattr(app, "_easyqc_language_controller", None)
        if previous is self:
            return
        if isinstance(previous, LanguageController):
            app.removeEventFilter(previous)
        app._easyqc_language_controller = self
        self._application_ref = weakref.ref(app)
        self._watch_widgets()
        self._apply_qt_translation()

    def _watch_widgets(self) -> None:
        """See every event of the application only while texts need translating.

        The texts in the code are Chinese, so the Chinese interface needs no
        filter, and one written in Python is a cost on every event.
        """

        app = self._application_ref() if self._application_ref is not None else None
        if app is None:
            return
        app.removeEventFilter(self)
        if self._language != "zh_CN":
            app.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # The kind of event first: nearly all are of no interest, and finding
        # out whether a widget is EasyQC's walks up to its window.
        event_type = event.type()
        if event_type not in _TRANSLATED_EVENTS or self._localizing or self._language == "zh_CN":
            return False
        if isinstance(watched, QWidget) and (
            event_type == QEvent.Type.Paint or watched.isWindow()
        ) and self._is_easyqc_widget(watched):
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
                    if root is not None and isValid(root):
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
            # A closed window is destroyed by Qt while Python may still hold
            # its wrapper: there is nothing left to translate.
            if root is None or not isValid(root):
                continue
            live.append(reference)
            self.localize_widget_tree(root)
        self._roots = live

    def _localize_object(self, obj: QObject) -> None:
        if self._language == "zh_CN":
            if not LanguageController._translated:
                # Nothing was ever translated: every text still is as written.
                self._localize_painted(obj)
                return
        else:
            LanguageController._translated = True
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
        if isinstance(obj, (QLineEdit, QComboBox)):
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
        self._localize_painted(obj)

    def _localize_painted(self, obj: QObject) -> None:
        """Views and widgets that draw their own texts ask the controller."""

        if isinstance(obj, QAbstractItemView) and not isinstance(obj, QTableWidget):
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


class _EnglishTexts:
    """The English messages, whatever the interface language is.

    For everything EasyQC writes down (the work journal, logs), which is
    always English. It has what the text helpers use of a
    :class:`LanguageController`, and needs no application.
    """

    language = _language = "en"
    translate_source = LanguageController.translate_source
    _message_part = LanguageController._message_part

    @staticmethod
    def tr(key: str, **values: Any) -> str:
        return _format_message(_message(key, "en"), values)

    @staticmethod
    def list_separator() -> str:
        return ", "


ENGLISH_TEXTS = _EnglishTexts()
# Logs get the English of the errors they hold (raised in Chinese).
set_english_translation(ENGLISH_TEXTS.translate_source)


def list_separator() -> str:
    """The active controller's list separator; Chinese when there is none."""

    application = QApplication.instance()
    controller = (
        getattr(application, "_easyqc_language_controller", None)
        if isinstance(application, QApplication)
        else None
    )
    return (
        controller.list_separator()
        if isinstance(controller, LanguageController)
        else "、"
    )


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
    "ENGLISH_TEXTS",
    "FALLBACK_LANGUAGE",
    "LANGUAGE_SETTING_KEY",
    "LanguageController",
    "MESSAGES",
    "SOURCE_TRANSLATIONS",
    "SUPPORTED_LANGUAGES",
    "TRANSLATABLE_TABLE_COLUMNS_PROPERTY",
    "USER_TEXT_PROPERTIES",
    "get_or_create_language_controller",
    "list_separator",
    "language_for_locale",
    "protect_user_text",
    "set_translatable_table_columns",
    "system_language",
    "translate_ui_text",
]
