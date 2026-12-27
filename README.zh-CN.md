<img src="packaging/icons/easyqc-128.png" alt="EasyQC" width="96" align="right">

# EasyQC

[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/chongjing-luo/easyqc)](https://github.com/chongjing-luo/easyqc/releases)

<p><a href="README.md">English</a> | 简体中文</p>

EasyQC 是用于磁共振成像（MRI）数据人工视觉质量控制（以下简称质控）的本地工作台，可在 Linux、Windows 和 macOS 上运行。用户按质控任务设定检查哪些条目、如何评分以及用什么程序查看；EasyQC 逐条打开图像，保存评分，并将结果汇总成表。

图像由外部程序显示，例如 Freeview、MRIcroGL、Connectome Workbench、FSLeyes、ITK-SNAP 和 mrview；已有的检查图和 HTML 报告也可以直接打开。EasyQC 不自动判断图像质量。MRIQC 等工具计算的指标可以[导入为名单的字段](docs/manual/zh-CN/04-lists.md#例并入头动指标)，用于筛选条目。

![质控窗口（左）与它打开的 MRIcroGL（中）和 Freeview（右）](docs/manual/zh-CN/images/view-both.png)

## 主要特点

- **任务可以配置。** 每项任务由一个[模块](docs/manual/zh-CN/05-modules.md)定义，包括[选择条件](docs/manual/zh-CN/05-modules.md#53-检查哪些条目)、[评分项](docs/manual/zh-CN/05-modules.md#54-评什么)和[启动命令](docs/manual/zh-CN/05-modules.md#55-命令怎样写)，因此可用于不同模态的原始图像和各处理阶段的输出。
- **使用专门的查看器。** 能在终端中用命令打开的程序都可以调用。布局、灰度范围和颜色等显示设置写在启动命令中，各条目的显示方式一致。
- **评分可以追溯。** 每条评分记录保存评分、当时的模块配置、实际运行的命令和用户登记的[软件版本](docs/manual/zh-CN/05-modules.md#59-记下软件版本)；[评分日志](docs/manual/zh-CN/07-run-qc.md#评分日志什么时候看的改过什么)记录每次修改，[工作日志](docs/manual/zh-CN/09-mechanisms.md#94-工作日志记录做过什么怎么做的)记录名单、模块和结果的操作。
- **不同条目的评分可以合并判断。** [结果关联](docs/manual/zh-CN/08-results.md#85-结果关联在一行里用到另一行的数据)将结构像的评分带到同一被试的功能像，用于综合判断，或排除重建不合格的被试。
- **支持多名评分者。** 各人的评分[分别保存](docs/manual/zh-CN/07-run-qc.md#77-几个人一起评)，并在结果表中[并列显示](docs/manual/zh-CN/08-results.md#84-比较几个评分人)。
- **数据保存在本机。** 每个[项目](docs/manual/zh-CN/03-projects-constants.md#31-项目是什么)是一个文件夹，名单为 CSV 文件，评分为 JSON 文件；不需要数据库，也不上传数据。

## 工作原理

### 四个阶段

![名单和常量用于配置模块；质控窗口逐条打开图像并保存评分；评分与名单合并为结果表](docs/manual/zh-CN/images/logic.png)

质控工作流分为四个阶段，界面左侧的导航栏按同样的次序排列：

| 阶段 | 操作 | 输出 | 说明 |
|---|---|---|---|
| 1 项目与数据准备 | 新建项目，设置项目常量，导入质控条目 | 质控总名单 | [第 3 章](docs/manual/zh-CN/03-projects-constants.md)、[第 4 章](docs/manual/zh-CN/04-lists.md) |
| 2 质控任务模块配置 | 设定选择条件、评分项和启动命令 | 一个或多个模块 | [第 5 章](docs/manual/zh-CN/05-modules.md)、[第 6 章](docs/manual/zh-CN/06-viewers.md) |
| 3 质控执行 | 逐条查看图像并评分 | 每条评分记录一个文件 | [第 7 章](docs/manual/zh-CN/07-run-qc.md) |
| 4 结果处理 | 汇总、比较、复查和导出 | 结果表 | [第 8 章](docs/manual/zh-CN/08-results.md) |

### 启动命令与占位符

EasyQC 通过启动命令打开图像。命令中随条目变化的部分写成占位符；打开某一条目时，EasyQC 将占位符替换为项目常量和该条目的字段值，再运行得到的命令：

```text
启动命令            freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz

subjects_dir        项目常量，各条目相同：/data/ISYB/SUBJECTS_DIR
sub                 名单中的字段，随条目变化：001、002、003……

条目 001_anat01     freeview -v /data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz
条目 002_anat01     freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz
```

一个模块可以设置多条启动命令，同时打开多个程序。评分者保存评分并转到下一条目时，EasyQC [关闭上一条目的程序](docs/manual/zh-CN/05-modules.md#511-切换条目时关掉上一条)，再打开新的条目。写法见[占位符](docs/manual/zh-CN/05-modules.md#占位符)和[几种启动写法](docs/manual/zh-CN/06-viewers.md#61-几种启动写法)。

### 基本概念

| 概念 | 含义 | 示例 |
|---|---|---|
| [项目](docs/manual/zh-CN/03-projects-constants.md#31-项目是什么) | 一项质控工作的名单、常量、模块和评分，保存在一个文件夹中 | `easyqc_ISYB_linux` |
| [质控条目](docs/manual/zh-CN/04-lists.md#41-一行是一个条目) | 被检查的单位，可以是一名被试、一次扫描、一幅图像或一个处理输出 | 被试 001 的 T1 加权像 |
| [`easyqcid`](docs/manual/zh-CN/04-lists.md#41-一行是一个条目) | 条目的编号，在项目内唯一 | `001_anat01` |
| [质控总名单](docs/manual/zh-CN/08-results.md#和质控总名单有什么不同) | 项目的条目表，每行是一个条目，每列是一个字段 | 10 行，每行一幅图像 |
| [项目常量](docs/manual/zh-CN/03-projects-constants.md#34-常量) | 整个项目共用的路径和参数 | `subjects_dir` |
| [模块](docs/manual/zh-CN/05-modules.md) | 一项质控任务的配置：检查哪些条目、如何评分、如何查看 | `anatprep` |
| [评分者](docs/manual/zh-CN/05-modules.md#52-名称显示标签质控员) | 评分的人，界面中称为“质控员” | `rater1` |
| [评分记录](docs/manual/zh-CN/09-mechanisms.md#96-评分文件里有什么) | 一名评分者在一个模块中对一个条目的评分 | 一个 JSON 文件 |
| [结果表](docs/manual/zh-CN/08-results.md) | 评分记录与名单合并得到的表，有长表和宽表两种格式 | 导出为 CSV |

### 数据规则

1. **评分通过 `easyqcid` 与条目对应。** 修改条目的 `easyqcid` 后，原有的评分文件仍然保留，但不再显示在结果中（[4.5 节](docs/manual/zh-CN/04-lists.md#写入方式)）。
2. **模块、评分者和条目三者唯一确定一条评分记录。** 再次保存时更新该记录，修改前的值保留在评分日志中。
3. **项目文件夹包含全部质控数据。** [备份或迁移](docs/manual/zh-CN/03-projects-constants.md#36-备份换电脑分享)时复制整个文件夹。图像不在其中，名单和常量只记录图像的路径。

## 可以使用的查看器

手册对下列程序由最短的命令讲起，逐步加入参数，并给出每一步的截图：

| 检查对象 | 程序 |
|---|---|
| 原始图像、掩膜叠加 | [MRIcroGL](docs/manual/zh-CN/06-viewers.md#63-mricrogl)、[FSLeyes](docs/manual/zh-CN/06-viewers.md#66-fsleyes) |
| FreeSurfer 皮层重建与分区 | [Freeview](docs/manual/zh-CN/06-viewers.md#62-freeview) |
| HCP 格式的皮层数据，各条目使用相同的场景 | [Connectome Workbench（wb_view）](docs/manual/zh-CN/06-viewers.md#65-connectome-workbenchwb_view) |
| 图像分割及其修改 | [ITK-SNAP](docs/manual/zh-CN/06-viewers.md#67-itk-snap) |
| 白质纤维束 | [mrview、Surf Ice、DSI Studio](docs/manual/zh-CN/06-viewers.md#68-白质纤维mrviewsurf-icedsi-studio) |
| fMRIPrep、QSIPrep 和 MRIQC 的 HTML 报告，检查图，结果文件夹 | [浏览器和系统自带的程序](docs/manual/zh-CN/06-viewers.md#69-文件夹图片和网页) |
| 用户自行绘制的图 | [Python、MATLAB 或 R 代码](docs/manual/zh-CN/06-viewers.md#612-用自己的代码画图) |

## 安装

安装包和免安装的压缩包均可从 [Releases](https://github.com/chongjing-luo/easyqc/releases) 下载，两者都不需要另装 Python：

| 系统 | 解压即用 | 安装包 |
|---|---|---|
| Ubuntu 22.04（x86_64） | `EasyQC-<版本>-linux-x86_64-ubuntu-22.04.zip` | `EasyQC-<版本>-linux-x86_64.deb`：`sudo apt install ./EasyQC-<版本>-linux-x86_64.deb` |
| Ubuntu 24.04（x86_64） | `EasyQC-<版本>-linux-x86_64-ubuntu-24.04.zip` | 同一个 `.deb` |
| Windows 11（x86_64） | `EasyQC-<版本>-windows-x86_64.zip` | `EasyQC-<版本>-windows-x86_64-setup.exe`：双击 |
| macOS 13 及以上（Apple 芯片） | `EasyQC-<版本>-macos-arm64.zip` | `EasyQC-<版本>-macos-arm64.dmg`：拖到“应用程序” |
| macOS 13 及以上（Intel 芯片） | `EasyQC-<版本>-macos-x86_64.zip` | — |

软件未经代码签名，首次打开时 Windows 和 macOS 会显示安全提示，处理方法见[安装](docs/manual/zh-CN/10-install.md#102-安装-easyqc)。三个系统的差别以及升级和卸载的方法见[10.5 节](docs/manual/zh-CN/10-install.md#105-三个系统的差别)、[10.6 节](docs/manual/zh-CN/10-install.md#106-升级数据位置和卸载)。

[从源码运行](docs/manual/zh-CN/10-install.md#103-从源码安装)需要 Python 3.10 或更高版本：

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # 只需一次。Windows 的步骤见安装一章
./start.sh      # Windows：python easyqc.py
```

[查看图像的程序](docs/manual/zh-CN/10-install.md#101-看图的软件)需要另行安装，EasyQC 不附带。终端中可以打开而 EasyQC 提示“找不到程序”时，见[程序怎样找到](docs/manual/zh-CN/05-modules.md#57-程序怎样找到环境变量怎样传进去)。

## 示例数据

手册使用同一份示例：ISYB 数据集中五名被试的 T1 加权像和静息态功能像，以及经 FreeSurfer、CCS 和 HCP 流程处理的结果。可从[数据的下载页](https://github.com/chongjing-luo/easyqc-isyb/releases/latest)获取 `EasyQC-ISYB.zip`（约 870 MB），其中附有为三个操作系统配好的项目 `easyqc_ISYB_linux`、`easyqc_ISYB_mac` 和 `easyqc_ISYB_windows`，导入后即可使用。

[第 2 章](docs/manual/zh-CN/02-isyb-example.md)以这份数据为例，逐步说明三项质控任务的配置、评分和结果整理。数据的内容、下载方法和使用条款见 [2.2 节](docs/manual/zh-CN/02-isyb-example.md#22-数据与软件)。

影像来自公开的 ISYB 数据集，使用时请引用 [Gao et al. (2022)](https://doi.org/10.1038/s41597-022-01413-3)。

## 使用文档

| 内容 | 位置 |
|---|---|
| 三项质控任务的完整示例 | [应用示例](docs/manual/zh-CN/02-isyb-example.md) |
| 将示例改用于其他数据 | [2.9 节](docs/manual/zh-CN/02-isyb-example.md#29-应用于其他数据) |
| 制定评分标准 | [评分标准](docs/manual/zh-CN/05-modules.md#评分标准) |
| 多名评分者分工 | [几个人一起评](docs/manual/zh-CN/07-run-qc.md#77-几个人一起评) |
| 各项功能和各查看器的命令 | [用户手册](docs/manual/zh-CN/README.md) |
| 快捷键、命令行和中英文名称 | [速查](docs/manual/zh-CN/13-reference.md) |
| 排除故障 | [常见问题](docs/manual/zh-CN/11-faq.md) |

软件内也附有全部文档：点击导航栏左下角的“说明文档”，或按 F1。

## 反馈与参与

- 问题和建议请提交至 [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues)，并注明 EasyQC 版本、操作系统、操作步骤和所见现象。
- 邮件：chongjing.luo@mail.bnu.edu.cn（北京师范大学认知神经科学与学习国家重点实验室）
- 参与开发：[贡献指南](.github/CONTRIBUTING.md)、[源码说明](docs/development.md)、[打包](packaging/README.md)

## 引用

> Luo C. EasyQC: A configurable workstation for manual visual quality control of MRI data. https://github.com/chongjing-luo/easyqc (version 1.5.0, 2026).

引用信息也可以从 GitHub 仓库页的“Cite this repository”获取，内容来自 [CITATION.cff](CITATION.cff)。配套论文发表后，请以论文为主要引用。使用示例数据时，请同时引用[数据集的论文](docs/manual/zh-CN/02-isyb-example.md#来源与引用)。

## 许可证

EasyQC 的源码采用 [MIT 许可证](LICENSE)。安装包中的 PySide6/Qt 等第三方组件保留各自的许可证。
