# 14 Quick reference

## 14.1 Command line

```bash
./start.sh                                       # source code: opens the main window
python easyqc.py                                 # source code, any system: opens the main window
easyqc                                           # Ubuntu installer: opens the main window

./start.sh project module rater easyqcid         # opens the QC window of this item
./start.sh --version                             # shows the version
./start.sh --help                                # shows the help
./start.sh --script file.py                      # runs a Python file once EasyQC is open, then quits
```

To open a QC window directly, all four arguments are needed. The rater on the command line replaces the one set in the module. Help and errors are in the language of the interface.

`--script` is for testing an installed EasyQC. The file can use `window` (the main window), `app` and `arguments` (what stands behind the file). Two environment variables keep such a test away from your own list of projects and settings: `EASYQC_DATA_ROOT` is the data folder, and `EASYQC_SETTINGS_DIR` the folder of the interface settings.

## 14.2 Shortcuts

On macOS, Ctrl means Cmd (this is how Qt works by default; it was not checked on a real Mac).

### Any page

| Keys | What they do |
|---|---|
| F1 | Documentation. In its window, Ctrl+F searches and Esc returns to the contents |

### Project management

| Keys | What they do |
|---|---|
| Ctrl+N | New project |
| Ctrl+I | Import project |
| Ctrl+L | Open the selected project |
| Ctrl+Shift+Delete | Unregister the selected project |
| Ctrl+R | Read the current project from disk again |

### Tables (Master QC list, QC results, import draft)

| Keys | What they do |
|---|---|
| Ctrl+Shift+F | Filter |
| Ctrl+Shift+S | Sort |
| Ctrl+Shift+C | Columns |
| Ctrl+Shift+D | New column |
| Ctrl+Shift+Backspace | Delete rows |
| Ctrl+Alt+Backspace | Delete columns |
| Ctrl+F | Find an `easyqcid` |
| Ctrl+E | Export |
| Ctrl+Shift+E | Cancel export |
| Ctrl+C | Copy the selected cells |

### New column

| Keys | What they do |
|---|---|
| Ctrl+Enter | On the Python tab: run the code |

### QC list import

| Keys | What they do |
|---|---|
| Ctrl+Enter | With the source Code: run the code and show the preview |

### QC modules

| Keys | What they do |
|---|---|
| Ctrl+Shift+N | New module |
| Ctrl+Shift+I | Import module |
| Ctrl+E | Export module |
| Ctrl+Delete | Delete module |
| Ctrl+S | Save module |

### QC window

| Keys | What they do |
|---|---|
| Ctrl+Enter | Save and next |
| Ctrl+S | Save |
| Alt+→ | Next |
| Alt+← | Previous |
| Number keys | Choose a score if there is only one rating item ([section 7.2](07-run-qc.md#72-the-qc-window)) |
| Ctrl+J | Write a journal entry about the current item |
| Ctrl+Shift+D | Open the debug window |

### QC results

| Keys | What they do |
|---|---|
| F5 | Refresh results |
| Ctrl+Shift+L | Switch between the long and the wide view |

### Work journal

| Keys | What they do |
|---|---|
| Ctrl+N | New entry |
| Ctrl+F | Search |
| Ctrl+S | Save |
| Esc | Cancel editing |

## 14.3 English and Chinese names

These are the main names in both languages of the interface, for groups that use both:

| English | 中文 |
|---|---|
| Project management | 项目管理 |
| Constants | 常量设置 |
| QC list import | 质控名单导入 |
| Master QC list | 质控总名单 |
| QC modules | 质控模块 |
| QC results | 质控结果 |
| Settings | 设置 |
| Rated / items, Progress (project page) | 已评 / 条目、进度 |
| Rater | 质控员 |
| Rating items | 评分项 |
| Tags | 标签 |
| Notes | 备注 |
| Start QC | 启动质控 |
| Save and next | 保存并下一个 |
| Read only | 只读 |
| Debug | 调试 |
| Direct / Shell | 直接执行 / Shell 执行 |
| Batch (cmd), which is Shell on Windows | 批处理（cmd） |
| Close viewers managed by EasyQC before relaunching | 重新启动前关闭由 EasyQC 管理的查看器 |
| Import draft | 导入草稿 |
| Preview and tidy up… | 预览与整理… |
| Single-column field name | 单列字段名 |
| Code | 代码生成 |
| Write to Master QC list | 写入质控总名单 |
| Merge columns / Append rows / Replace current list | 合并列 / 追加行 / 替换现有名单 |
| Match column | 匹配列 |
| Conflict handling | 冲突处理 |
| Filter / Sort / Columns | 筛选 / 排序 / 列显示 |
| New column | 新增列 |
| Quick templates / Advanced formula / Rater assignment | 快捷模板 / 高级公式 / 评分者分配 |
| Overwrite existing column | 覆盖同名列 |
| Keep in: Results table only / Write to master list | 存到：只在结果表 / 写进总名单 |
| Manage added columns… | 管理新增列… |
| Compute only the filtered rows | 只计算筛选出的行 |
| Open QC page | 打开质控页 |
| Execute command only | 仅执行命令 |
| Existing QC records | 已有质控记录 |
| Refresh results | 刷新结果 |
| Switch to long view | 切换为长表 |
| Result associations | 结果关联 |
| Work journal (main window), Journal (QC window) | 工作日志 |
| Constant templates / QC module templates / Function library / List code / QC window | 常量模板 / 质控模块模板 / 函数库 / 名单代码 / 质控窗口 |

## 14.4 Rules for names

| Name | Rule | Example |
|---|---|---|
| Project name | English letters, digits, underscores, dots, hyphens | `ISYB` |
| `easyqcid` | English letters, digits and `_ . -`, up to 128 characters; unique also without regard to upper and lower case | `001_anat01` |
| Column name | English letters, digits and underscores are best; no dot, and not the name of a constant | `fsrecon_dir` |
| Single-column field name, constant name | English letters, digits and underscores, not starting with a digit | `subjects_dir` |
| Module name, rater | 1–32 English letters, digits or underscores | `anatprep`, `rater1` |
| Name of your own function | Begins with a capital letter and is the same as the name after `def` in the code | `TONUMBER` |
