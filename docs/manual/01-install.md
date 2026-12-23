# 1 安装与启动

## 1.1 查看器

EasyQC 通过命令调用外部查看器显示图像，常用的有 Freeview（FreeSurfer）、FSLeyes（FSL）、MRIcroGL、wb_view（Connectome Workbench），以及打开 fMRIPrep、QSIPrep 等 HTML 报告的浏览器。安装 EasyQC 前，先确认所用查看器能在终端中打开图像，例如：

```bash
freeview -v /data/study/sub-01_ses-01/T1w.nii.gz
```

EasyQC 运行同样的命令，其中的路径替换为当前条目的路径。

## 1.2 安装

EasyQC 有三种使用方式：

| 方式     | 适用                                   | Python               |
| -------- | -------------------------------------- | -------------------- |
| 开箱即用 | 一般使用；没有安装权限的电脑也能用     | 已内置               |
| 安装包   | 一般使用                               | 已内置               |
| 源码     | 查看或修改代码，或系统不支持以上两种   | 需要 3.10 或更高版本 |

### 开箱即用

开箱即用的版本解压后直接运行，不需要安装，也不需要管理员权限。程序不往自己的文件夹里写东西，设置保存在你的用户目录下；删掉文件夹就是卸载。

发布在 GitHub 的 Releases 页面：[https://github.com/chongjing-luo/easyqc/releases](https://github.com/chongjing-luo/easyqc/releases)。

| 系统                           | 文件                                              | 用法                                                                                                   |
| ------------------------------ | ------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Ubuntu 22.04 的 64 位桌面版 | `EasyQC-<版本号>-linux-x86_64-ubuntu-22.04.zip` | 解压，进入 `EasyQC` 文件夹，双击 `EasyQC`；或在该文件夹里运行 `./EasyQC`。                            |
| Ubuntu 24.04 的 64 位桌面版 | `EasyQC-<版本号>-linux-x86_64-ubuntu-24.04.zip` | 同上。 |
| Windows 11（x86_64）           | `EasyQC-<版本号>-windows-x86_64.zip`            | 解压，进入 `EasyQC` 文件夹，双击 `EasyQC.exe`。                                                        |
| macOS 13 及以上（Apple 芯片）  | `EasyQC-<版本号>-macos-arm64.zip`               | 解压，进入 `EasyQC` 文件夹，双击 `EasyQC.app`；也可以把 `EasyQC.app` 拖入"应用程序"。                 |
| macOS 13 及以上（Intel 芯片）  | `EasyQC-<版本号>-macos-x86_64.zip`                | 同上。 |

- 整个 `EasyQC` 文件夹要一起保留，不要只挪出里面的单个文件。
- Ubuntu 上双击没有反应时，在文件管理器里右键 `EasyQC` › 属性 › 权限，勾选"允许作为程序执行"后再试。它需要带图形界面的桌面系统，极简系统或服务器上打不开。
- 设置的位置：Ubuntu 为 `~/.local/share/EasyQC/`，Windows 为 `%LOCALAPPDATA%\EasyQC\`，macOS 为 `~/Library/Application Support/EasyQC/`，各在下面以 `native-<版本号>` 命名的文件夹里。
- 程序未经开发者签名，首次打开时系统会弹出提示，处理方法和下面"安装包"一节相同。

压缩包里附有一份 `HOW-TO-RUN.txt`，写的就是上面这些。

### 安装包

安装包发布在 GitHub 的 Releases 页面：[https://github.com/chongjing-luo/easyqc/releases](https://github.com/chongjing-luo/easyqc/releases)。页面上还没有对应系统的文件时，按下面的源码方式安装。

| 系统                           | 文件                                         | 安装方法                                                                                                               |
| ------------------------------ | -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Ubuntu 22.04 / 24.04（x86_64） | `EasyQC-<版本号>-linux-x86_64.deb`         | 运行 `sudo apt install ./EasyQC-<版本号>-linux-x86_64.deb`。安装后在应用菜单中打开 EasyQC，或在终端输入 `easyqc`。 |
| Windows 11（x86_64）           | `EasyQC-<版本号>-windows-x86_64-setup.exe` | 双击安装，默认安装到当前用户目录，无需管理员权限。安装后在开始菜单中打开 EasyQC。                                      |
| macOS 13 及以上（Apple 芯片）  | `EasyQC-<版本号>-macos-arm64.dmg`          | 打开 dmg，把 `EasyQC.app` 拖入"应用程序"。                                                                           |

当前安装包未经开发者签名，首次打开时系统会弹出提示：

- Windows 提示"Windows 已保护你的电脑"：点"更多信息"，再点"仍要运行"。
- macOS 提示无法验证开发者：打开"系统设置 › 隐私与安全性"，在 EasyQC 一条旁点"仍要打开"。

Release 上的 `SHA256SUMS` 列出每个文件的校验和，用于核对下载是否完整。在下载目录中运行 `sha256sum --check SHA256SUMS`（macOS 为 `shasum -a 256 -c SHA256SUMS`）；只下载了其中一个文件时，只看它对应的那一行，结果为 `OK` 即文件完整。

卸载方法：Ubuntu 运行 `sudo apt remove easyqc`；Windows 在"设置 › 应用 › 已安装的应用"中卸载；macOS 把 `EasyQC.app` 移到废纸篓。卸载只删除程序，项目文件夹保留在原处。

### 源码

Linux 和 macOS：

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # 在 easyqc 文件夹中创建 .venv 虚拟环境并安装依赖
./start.sh      # 启动
```

`setup.sh` 只需运行一次，之后用 `./start.sh` 启动。`./setup.sh -check` 检查环境而不安装，`./setup.sh -force` 删除旧环境后重新安装。

Ubuntu 和 Debian 需要先安装 Qt 界面依赖的系统库：

```bash
sudo apt install libxcb-cursor0
```

Windows：从 python.org 安装 Python 3.10 或更高版本（安装时勾选"Add Python to PATH"），然后在 PowerShell 中运行：

```powershell
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python easyqc.py
```

之后每次启动：进入 `easyqc` 文件夹，运行 `.venv\Scripts\activate`，再运行 `python easyqc.py`。

## 1.3 启动方式与查看器路径

EasyQC 用启动时的环境变量（包括 `PATH`）运行查看器命令。从终端启动时，查看器命令的效果与在该终端中手动输入相同；从桌面图标或开始菜单启动时，`~/.bashrc`、`~/.zshrc` 和 conda 环境中设置的路径不生效，命令会报"找不到程序"。

解决方法有两种：

- 在已设置好环境的终端中启动 EasyQC：源码安装用 `./start.sh`，Ubuntu 安装包用 `easyqc`；
- 在模块命令中写查看器的完整路径，例如 `/usr/local/freesurfer/bin/freeview`。完整路径可以在终端中用 `which freeview` 查到（Windows 用 `where`）。

各查看器的配置方法见[第 10 章](10-viewers.md)。

## 1.4 主界面

启动后显示"项目管理"页。左侧导航栏依次为：

| 页面           | 用途                                                                 |
| -------------- | -------------------------------------------------------------------- |
| 项目管理       | 新建、导入、切换项目                                                 |
| 常量设置       | 设置所有条目共用的值，例如数据根目录                                 |
| 质控名单导入   | 从文件夹、表格文件、直接输入或代码生成名单                           |
| 质控总名单     | 查看和整理名单：筛选、排序、新增列、删改                             |
| 质控模块       | 配置检查任务，启动质控                                               |
| 质控结果       | 查看评分汇总，复查，导出                                             |
| 设置（左下角） | 跨项目的模板、自定义函数、质控窗口选项、外部命令的环境变量、界面语言 |

新建或导入项目后，其余页面显示该项目的内容。导航栏可以收起为图标，为右侧表格留出空间。

## 1.5 界面语言

首次启动时，界面语言跟随系统：中文系统显示中文，其他系统显示英文。

更改语言：点"设置"，选"语言"分页，选"中文"或"English"。更改立即生效并自动保存。

界面语言只影响界面文字。评分项、标签等由用户输入的内容保持输入时的文字。

## 1.6 命令行启动

在命令行中指定项目、模块、质控员和条目，可以直接打开该条目的质控窗口：

```bash
./start.sh demo T1_QC rater1 sub-01_ses-01          # 源码
easyqc demo T1_QC rater1 sub-01_ses-01               # Ubuntu 安装包
```

四个参数依次为项目名、模块名、质控员和条目的 `easyqcid`。这种方式适合制作桌面快捷方式或从脚本调用。`--version` 显示版本，`--help` 显示帮助。

下一章用三条示例数据完成一次完整流程。
