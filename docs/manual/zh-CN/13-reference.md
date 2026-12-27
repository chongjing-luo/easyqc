# 13 速查

## 13.1 命令行

```bash
./start.sh                                       # 源码安装：启动主界面
python easyqc.py                                 # 源码安装（所有系统）：启动主界面
easyqc                                           # Ubuntu 安装包：启动主界面

./start.sh 项目名 模块名 质控员 easyqcid           # 直接打开这一条的质控窗口
./start.sh --version                             # 显示版本
./start.sh --help                                # 显示帮助
./start.sh --script 文件.py                       # 启动后运行一个 Python 文件，然后退出
```

直接打开质控窗口时，四个参数必须同时提供。命令行中的质控员覆盖模块中设置的质控员。帮助和报错使用界面语言。

`--script` 用来测试装好的 EasyQC：文件里可以直接用 `window`（主窗口）、`app` 和 `arguments`（写在文件名后面的内容）。测试时再设两个环境变量，就不会碰到你自己的项目列表和界面设置：`EASYQC_DATA_ROOT` 是数据文件夹，`EASYQC_SETTINGS_DIR` 是界面设置的文件夹。

## 13.2 快捷键

macOS 上 Ctrl 对应 Cmd（按 Qt 的默认行为，未在 macOS 实机核对）。

### 任何页面

| 快捷键 | 作用 |
|---|---|
| F1 | 说明文档；在它的窗口里，Ctrl+F 搜索，Esc 回到目录 |

### 项目管理

| 快捷键 | 作用 |
|---|---|
| Ctrl+N | 新建项目 |
| Ctrl+I | 导入项目 |
| Ctrl+L | 打开所选项目 |
| Ctrl+Shift+Delete | 取消登记所选项目 |
| Ctrl+R | 从磁盘重新读取当前项目 |

### 表格（质控总名单、质控结果、导入草稿）

| 快捷键 | 作用 |
|---|---|
| Ctrl+Shift+F | 筛选 |
| Ctrl+Shift+S | 排序 |
| Ctrl+Shift+C | 列显示 |
| Ctrl+Shift+D | 新增列 |
| Ctrl+Shift+Backspace | 删除行 |
| Ctrl+Alt+Backspace | 删除列 |
| Ctrl+F | 查找 `easyqcid` |
| Ctrl+E | 导出 |
| Ctrl+Shift+E | 取消导出 |
| Ctrl+C | 复制选中的单元格 |

### 新增列

| 快捷键 | 作用 |
|---|---|
| Ctrl+Enter | Python 页签：运行代码 |

### 质控名单导入

| 快捷键 | 作用 |
|---|---|
| Ctrl+Enter | 代码生成：运行代码并预览 |

### 质控模块

| 快捷键 | 作用 |
|---|---|
| Ctrl+Shift+N | 新建模块 |
| Ctrl+Shift+I | 导入模块 |
| Ctrl+E | 导出模块 |
| Ctrl+Delete | 删除模块 |
| Ctrl+S | 保存模块 |

### 质控窗口

| 快捷键 | 作用 |
|---|---|
| Ctrl+Enter | 保存并下一个 |
| Ctrl+S | 保存 |
| Alt+→ | 下一个 |
| Alt+← | 上一个 |
| 数字键 | 只有一个评分项时选择评分（[7.2 节](07-run-qc.md#72-质控窗口)） |
| Ctrl+J | 为当前条目写工作日志 |
| Ctrl+Shift+D | 打开调试窗口 |

### 质控结果

| 快捷键 | 作用 |
|---|---|
| F5 | 刷新结果 |
| Ctrl+Shift+L | 切换长表和宽表 |

### 工作日志

| 快捷键 | 作用 |
|---|---|
| Ctrl+N | 新建记录 |
| Ctrl+F | 搜索 |
| Ctrl+S | 保存 |
| Esc | 取消编辑 |

## 13.3 中英文术语对照

界面切换为英文后，主要名称如下：

| 中文 | English |
|---|---|
| 项目管理 | Project management |
| 常量设置 | Constants |
| 质控名单导入 | QC list import |
| 质控总名单 | Master QC list |
| 质控模块 | QC modules |
| 质控结果 | QC results |
| 设置 | Settings |
| 已评 / 条目、进度（项目页） | Rated / items, Progress |
| 质控员 | Rater |
| 评分项 | Rating items |
| 标签 | Tags |
| 备注 | Notes |
| 启动质控 | Start QC |
| 保存并下一个 | Save and next |
| 只读 | Read only |
| 调试 | Debug |
| 直接执行 / Shell 执行 | Direct / Shell |
| 批处理（cmd），Windows 上的 Shell 执行 | Batch (cmd) |
| 重新启动前关闭由 EasyQC 管理的查看器 | Close viewers managed by EasyQC before relaunching |
| 导入草稿 | Import draft |
| 预览与整理… | Preview and tidy up… |
| 单列字段名 | Single-column field name |
| 代码生成 | Code |
| 写入质控总名单 | Write to Master QC list |
| 合并列 / 追加行 / 替换现有名单 | Merge columns / Append rows / Replace current list |
| 匹配列 | Match column |
| 冲突处理 | Conflict handling |
| 筛选 / 排序 / 列显示 | Filter / Sort / Columns |
| 新增列 | New column |
| 快捷模板 / 高级公式 / 评分者分配 | Quick templates / Advanced formula / Rater assignment |
| 覆盖同名列 | Overwrite existing column |
| 存到：只在结果表 / 写进总名单 | Keep in: Results table only / Write to master list |
| 管理新增列… | Manage added columns… |
| 只计算筛选出的行 | Compute only the filtered rows |
| 打开质控页 | Open QC page |
| 仅执行命令 | Execute command only |
| 已有质控记录 | Existing QC records |
| 刷新结果 | Refresh results |
| 切换为长表 | Switch to long view |
| 结果关联 | Result associations |
| 工作日志 | Work journal（主窗口按钮）；Journal（质控窗口按钮） |
| 常量模板 / 质控模块模板 / 函数库 / 名单代码 / 质控窗口 | Constant templates / QC module templates / Function library / List code / QC window |

## 13.4 名字的规则

| 名字 | 规则 | 示例 |
|---|---|---|
| 项目名 | 英文字母、数字、下划线、点、连字符 | `ISYB` |
| `easyqcid` | 英文字母、数字、`_ . -`，最长 128 个字符；不区分大小写也不能重复 | `001_anat01` |
| 列名 | 宜用英文字母、数字和下划线；不能含点号，不能与常量同名 | `fsrecon_dir` |
| 单列字段名、常量名 | 英文字母、数字和下划线，不能以数字开头 | `subjects_dir` |
| 模块名称、质控员 | 1–32 个英文字母、数字或下划线 | `anatprep`、`rater1` |
| 自定义函数名 | 大写字母开头，与代码中 `def` 后的名字一致 | `TONUMBER` |
