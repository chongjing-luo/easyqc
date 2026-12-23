# 11 安装

EasyQC 本身不显示图像，所以要准备两样东西：EasyQC，以及你用来看图的软件。

## 11.1 看图的软件

常用的有 Freeview（FreeSurfer 自带）、MRIcroGL、wb_view（Connectome Workbench）、FSLeyes（FSL 自带）、ITK-SNAP，以及打开 fMRIPrep、QSIPrep 等网页报告的浏览器。按各软件的官方说明安装，EasyQC 不附带它们。

装好后先在终端里打开一张图，例如：

```bash
freeview -v /data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz
```

终端里能打开，EasyQC 里一般就能打开：它运行的是同一条命令，只是把路径换成当前条目的。

## 11.2 安装 EasyQC

| 方式 | 适合 | 需要自己装 Python 吗 |
|---|---|---|
| 安装包（推荐） | 日常使用 | 不需要 |
| 源码 | 想看或改代码，或系统没有对应的安装包 | 需要 3.10 或更高版本 |
| Docker 镜像 | Linux 服务器上不方便安装时 | 不需要，但容器里没有看图的软件，见 11.4 节 |

安装包在 [GitHub 的 Releases 页面](https://github.com/chongjing-luo/easyqc/releases)下载，下面的 `<版本>` 换成实际的版本号。

### Ubuntu 22.04 / 24.04（x86_64）

在下载目录中运行，文件名前的 `./` 不能省，否则 apt 会到软件源里去找：

```bash
sudo apt install ./EasyQC-<版本>-linux-x86_64.deb
```

装好后在应用菜单中打开 EasyQC，或在终端输入 `easyqc`。

### Windows 11（x86_64）

双击 `EasyQC-<版本>-windows-x86_64-setup.exe`。默认装在当前用户目录下，不需要管理员权限；可以勾选创建桌面快捷方式。

安装包没有购买代码签名，第一次运行时可能提示“Windows 已保护你的电脑”：点“更多信息”，再点“仍要运行”。

### macOS 13 及以上（Apple 芯片）

打开 `EasyQC-<版本>-macos-arm64.dmg`，把 `EasyQC.app` 拖到“应用程序”。

第一次打开时系统会说无法验证开发者：打开“系统设置 › 隐私与安全性”，在 EasyQC 一条旁点“仍要打开”。

### 核对下载是否完整（可选）

每个安装包旁边有 `SHA256SUMS`。在下载目录中运行 `sha256sum --check SHA256SUMS`（macOS 用 `shasum -a 256 -c SHA256SUMS`），显示 `OK` 即完整。

## 11.3 从源码安装

Linux 和 macOS：

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # 只需一次：建立 .venv 并安装依赖
./start.sh      # 以后每次用它启动
```

`./setup.sh -check` 只检查环境；`./setup.sh -force` 删除旧环境重新安装。Ubuntu 和 Debian 还需要一个系统库：`sudo apt install libxcb-cursor0`。

Windows（先从 python.org 安装 Python，安装时勾选“Add Python to PATH”），在 PowerShell 中：

```powershell
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python easyqc.py
```

以后每次进入 `easyqc` 文件夹，先运行 `.venv\Scripts\activate`，再运行 `python easyqc.py`。

## 11.4 用 Docker 运行 EasyQC

EasyQC 的镜像把界面显示到本机的 X11 桌面上，只用于 Linux x86_64：

```bash
xhost +si:localuser:"$(id -un)"        # 允许本机当前用户的程序在桌面上开窗口
mkdir -p "$HOME/EasyQC-docker-data"    # 必须先建好，否则会归 root 所有、写不进去

docker run --rm --name easyqc \
  -e DISPLAY="$DISPLAY" \
  -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
  --ipc=host \
  --user="$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$HOME/EasyQC-docker-data:/data" \
  ghcr.io/chongjing-luo/easyqc:<版本>
```

要注意：

- **容器里没有 Freeview 等看图软件**，模块的命令在容器里找不到它们。这种方式适合整理名单、只记录评分或查看结果；要看图，用安装包或源码方式。
- 拉不到镜像时，在源码文件夹中运行 `python build.py --docker-image` 自己构建，得到本机标签 `easyqc:<版本>`。
- 容器只看得到用 `-v` 挂进去的文件夹。项目要放在挂载的目录里，数据目录也要另外挂载。

这里说的是“把 EasyQC 装进容器”。让 EasyQC 去调用容器里的 MRIQC 等软件是另一回事，见 [6.10 节](06-viewers.md)。

## 11.5 启动

| 系统 | 从图标启动 | 从终端启动 |
|---|---|---|
| Ubuntu 安装包 | 应用菜单中的 EasyQC | `easyqc` |
| Windows 安装包 | 开始菜单或桌面快捷方式 | — |
| macOS 安装包 | “应用程序”中的 EasyQC | `/Applications/EasyQC.app/Contents/MacOS/EasyQC` |
| 源码 | — | `./start.sh`，Windows 为 `python easyqc.py` |

两种启动方式都能用终端里设置好的环境变量：EasyQC 启动时会在后台读取它们（[5.7 节](05-modules.md)）。启动后自动打开上次用的项目。

界面语言跟随系统，中文系统显示中文，其他系统显示英文；在“设置 › 语言”中可以随时切换。语言只影响界面和说明，EasyQC 写进文件的内容（工作日志、评分日志、运行日志、默认的名字和示例代码）一律是英文；你自己填的文字原样保存。界面只有一种浅色外观，系统设成深色模式也不变，保证各系统上看到的颜色相同。文字大小跟随系统，系统字体小于 13 像素时按 13 像素显示。

### 从命令行直接打开某一条

```bash
easyqc ISYB reconstruction rater1 001_anat01        # 安装包
./start.sh ISYB reconstruction rater1 001_anat01    # 源码
```

四个参数依次是项目、模块、质控员和条目，必须同时给出。适合做成每位评分人的快捷方式，或从自己的脚本里调用。`--version` 显示版本，`--help` 显示帮助。

## 11.6 三个系统的差别

项目文件夹在三个系统之间可以直接互换，差别在命令和路径上：

| | Linux | macOS | Windows |
|---|---|---|---|
| Shell 方式使用 | `/bin/sh` | `/bin/sh` | `cmd.exe` |
| 路径写法 | `/data/ISYB` | `/Volumes/data/ISYB`、`/Users/…` | `D:\ISYB` |
| 环境变量写法（Shell 方式） | `$HOME` | `$HOME` | `%USERPROFILE%` |
| 用默认程序打开文件或文件夹 | `xdg-open 路径` | `open 路径` | `explorer 路径` |
| 程序装在 `.app` 里 | — | 写到里面的程序本身：`/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL` | — |
| 查一个程序的完整路径 | `which freeview` | `which freeview` | `where MRIcroGL` |
| EasyQC 从哪里读环境变量 | `~/.bashrc`、`~/.profile` 等，由你的 shell 决定 | `~/.zshrc`、`~/.zprofile` 等 | 系统和用户环境变量 |
| 快捷键 | Ctrl | Cmd | Ctrl |
| Freeview | 有 | 有 | 官方没有 Windows 版，在 WSL 或 Linux 上用 |

因此，要在几个系统之间共用的模块，把**程序路径和数据根目录都设成常量**：换电脑时只改常量，命令不动（[3.6 节](03-projects-constants.md)）。

`open` 在 Linux 上也常见，但含义因系统而异：有的发行版里它等于 `xdg-open`，有的没有。要在各系统通用时，把这个命令也设成常量，例如 `opener = xdg-open`，命令写 `{opener} {subjects_dir}/{subses}`。

## 11.7 升级、数据位置和卸载

**升级**：安装新版本的安装包即可，不必先卸载；源码安装在 `easyqc` 文件夹中运行 `git pull` 和 `./setup.sh`。

**项目**保存在你自己选的位置，升级和卸载都不影响。**本机的登记和模板**（项目列表、常量模板、模块模板、自定义函数等）保存在 EasyQC 的数据目录：

| 安装方式 | 数据目录 |
|---|---|
| 源码 | `easyqc` 文件夹里的 `userdata/` |
| Ubuntu 安装包 | `~/.local/share/EasyQC/native-<版本>/` |
| Windows 安装包 | 通常是 `%LOCALAPPDATA%\EasyQC\native-<版本>\` |
| macOS 安装包 | `~/Library/Application Support/EasyQC/native-<版本>/` |

源码安装：删掉或重新下载 `easyqc` 文件夹之前，先把 `userdata/` 复制出来，再放进新的文件夹。1.4.0 及以前，这些文件直接放在 `easyqc` 文件夹里；升级后第一次启动时自动复制到 `userdata/`，原来的留着，确认没问题后可以删掉。

安装包每个版本用自己的 `native-<版本>` 文件夹，升级后项目列表和模板看起来会是空的：把旧文件夹里的文件复制到新文件夹即可，项目也可以重新“导入项目”。不想每次复制，就把环境变量 `EASYQC_DATA_ROOT` 设成一个固定文件夹的绝对路径（路径中不能有符号链接或 `..`），所有版本共用它。几个系统账号要共用同一份项目列表和模板时，也这样设，并给文件夹组写权限。

**卸载**：Ubuntu 用 `sudo apt remove easyqc`；Windows 在“设置 › 应用 › 已安装的应用”中卸载；macOS 把 `EasyQC.app` 移到废纸篓。项目文件夹都会保留。

> 安装、启动和卸载在 Ubuntu 22.04、Windows Server 2022 和 macOS 15 的自动构建中逐版检查。Windows 和 macOS 上的数据目录位置按 Qt 的规则写出，未在实机上核对。
