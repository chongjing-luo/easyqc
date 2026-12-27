# 开发

提交、分支和发布的规则在 [CONTRIBUTING.md](../.github/CONTRIBUTING.md)，打包在 [packaging/README.md](../packaging/README.md)，发布前在三个系统的真实电脑上测试在 [release_test/README.md](../release_test/README.md)。

## 源码布局

```text
easyqc/
├── easyqc.py           入口：图形界面和命令行
├── setup.sh、start.sh   从源码安装和启动
├── core/               业务逻辑，不依赖 Qt
├── models/             数据模型（dataclass）
├── gui_qt/             图形界面（PySide6/Qt Widgets），唯一的一套界面
├── utils/              文件、校验、日志等工具
├── docs/manual/        用户手册，也是软件里“说明文档”窗口的内容
├── packaging/          打包
├── release_test/       发布测试：测试包、结果对照，和生成示例项目的脚本
├── scripts/            维护用的小工具
├── tests/              pytest
└── userdata/           运行后才有：项目列表、模板和设置，git 忽略
```

依赖方向是 `gui_qt → core → models`、`core → utils`，不能反过来，`tests/test_architecture` 会检查。

根目录没有 `__init__.py`：`easyqc.py` 启动时把根目录放进 `sys.path`，再用 `from core.X` 这样的方式导入。所以总是运行根目录的 `python easyqc.py`，不支持 `pip install`。

**运行数据只在 `userdata/` 里**：项目列表、模板和设置。项目在用户自己选的位置，安装包用系统给每个用户的数据目录（用户手册 [10.6 节](manual/zh-CN/10-install.md)）。位置由 `core/application_paths.py` 决定；1.4.1 及以前的源码安装把这些文件直接放在根目录，第一次启动时自动复制到 `userdata/`。

## 什么放进仓库

这个仓库只放软件、它的测试、说明书和打包。其他的各有自己的地方：

| 内容 | 放在哪里 |
|---|---|
| 业务逻辑 | `core/`；只描述数据的放 `models/` |
| 界面 | `gui_qt/`，不在这里读写文件、启动程序 |
| 测试 | `tests/`，文件夹和源码对应；一个修复配一个测试，改之前会失败 |
| 看图软件的命令 | `release_test/kit/viewer_modules.json`，只写这一处 |
| 用户要知道的 | `docs/manual/`，中英文各一份 |
| 开发者要知道的 | 本页、`CONTRIBUTING.md`、`packaging/README.md`、`release_test/README.md`，一件事只写在一页 |
| 示例数据、示例项目 | 数据集 [easyqc-isyb](https://github.com/chongjing-luo/easyqc-isyb)；这里只有生成项目的脚本 |
| 测试结果、截图、安装包 | 不提交；安装包和测试包在 Releases |
| 设计讨论、审计、论文 | 不提交 |

代码、测试、截图和提交说明里，都不能有真实的项目名、被试编号、人名和本机路径；需要例子时用 ISYB（`001`–`005`、`rater1`、`/data/ISYB`）。

没有地方再用的代码直接删掉，不注释、不留“以后可能用”；需要时从 git 历史取回。

## 测试

```bash
pip install -r tests/requirements.txt
python scripts/run_test_matrix.py          # 完整测试：不依赖界面的和 Qt 的分成两个进程
python -m pytest tests/test_core/          # 只跑一部分
```

测试分三层，越往下越慢，也越接近用户：

| 层 | 在哪里跑 | 测什么 | 什么时候 |
|---|---|---|---|
| `tests/` | 本机，和 Pull Request 上的四个平台 | 逻辑、界面、打包脚本；没有看图软件 | 每次提交 |
| 安装包工作流 | GitHub，三个系统 | 能构建、安装、启动、卸载 | 发布前；改了打包时 |
| `release_test/` | 真实的 Linux、Mac、Windows 电脑 | 用发布包走完文章的案例，打开说明书的每条命令，记时间、截图 | 发布前 |

## 几个约定

- **数据**：只用 JSON 和 CSV，先写临时文件再替换。评分文件是事实，结果表每次重建。文件格式见用户手册 [9.5、9.6 节](manual/zh-CN/09-mechanisms.md)。
- **出错要说出来**：不静默退回，不吞异常。
- **命令**：外部软件只通过 `core/code_executor.py` 启动。
- **公式**：封闭语法，解析器无法表示任意代码，不用 `eval`。只保存算出来的值，公式原文记进工作日志。
- **表格**：对完整数据筛选和排序，结果只保存行的位置；界面一次只取一页。
- **语言**：界面和说明中英文可切换，每句中文界面文字都要有英文（`gui_qt/i18n.py`、`i18n_sources.py`）；写进文件的内容一律英文。

## 说明文档

窗口和 GitHub 看到的是同一份 Markdown，没有副本。

- 一种语言一个文件夹：`docs/manual/en/`、`docs/manual/zh-CN/`，同一章的文件名相同。文件夹里的 `README.md` 是目录，也是窗口左侧的导航：每个二级标题一组，以链接开头的列表项是一页。
- 第 1 章就是根目录的 README：英文 `README.md`（GitHub 首页），中文 `README.zh-CN.md`。
- EasyQC 自己的截图两种语言各一份，放在各自的 `images/`，文件名相同；看图软件的截图共用 `docs/manual/images/`。
- **看图软件的命令先改 `release_test/kit/viewer_modules.json`**，再放进两种语言的第 6 章；测试逐字比较。这样说明书、示例项目和发布测试用的总是同一条。
- **第 2 章是论文应用示例的逐步说明**，常量、三个系统的命令和代码来自 `release_test/kit/case/`，测试逐字比较；要改先改那里。同一份文字也用作论文补充材料的逐步操作，用词以论文为准。
- 看图软件的截图每种打开方式一张，不按系统重复。
- **先改中文，再改英文。** 测试会核对两种语言的章节编号、图片和命令是否一致；界面上的名称照抄软件英文界面的原文。
- 部分用“一、二、三”编号，章从 1 起连续，节是“章.节”，文件名以两位章号开头。根目录的 README 不编号，窗口给它补上第 1 章的编号。测试会检查断号和失效的链接。
- 加一章：两个文件夹里各写一份，在两个目录里各加一行。
- 指向手册以外文件的链接，在窗口里点开时转到 GitHub。
- 第 12 章的函数表由 `scripts/generate_manual_formula_reference.py` 生成，两种语言一起写。
