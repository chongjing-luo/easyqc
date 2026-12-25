<img src="packaging/icons/easyqc-128.png" alt="EasyQC" width="96" align="right">

# EasyQC

[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/chongjing-luo/easyqc)](https://github.com/chongjing-luo/easyqc/releases)

<p><a href="README.md">English</a> | 简体中文</p>

EasyQC 是一个在本机运行的 MRI 人工视觉质控工作台。它按名单逐条打开图像，记录你的评分，最后汇总成一张表。

看图仍然用你熟悉的软件：Freeview、MRIcroGL、wb_view、FSLeyes、ITK-SNAP、mrview，或者浏览器里的网页报告。EasyQC 负责其余的事：下一条该看谁、用什么命令打开、评了什么、什么时候改过、还差哪些没评。

![左边是 EasyQC 的质控窗口，右边是它打开的 MRIcroGL 和 Freeview](docs/manual/zh-CN/images/view-both.png)

## 它解决什么问题

人工看图往往靠一个脚本、一张 Excel 和文件夹里的截图拼起来：路径要逐条改，评分要手工抄，几个月后说不清当时用什么参数看的。EasyQC 把这些连成一条线：

- **一条命令打开所有条目。** 命令里写占位符，打开每一条时换成它自己的路径，窗口、窗宽、颜色每条都一样。
- **一项检查一个模块。** 结构像、功能像配准、功能连接，各有各的名单、评分项和打开方式，互不影响。
- **评分带着来历。** 每条评分连同实际运行的命令、软件版本、时间和改动记录存成一个文件，名单怎么来的也自动记进工作日志。
- **各项检查连得起来。** 结构像的评分可以带到同一名被试的功能像那一行，用来综合判断，或者让重建不合格的不再往下看。这叫[结果关联](docs/manual/zh-CN/08-results.md#85-结果关联在一行里用到另一行的数据)。
- **几个人一起评。** 各人的评分分开保存，在结果里并排比较。
- **数据在你手里。** 名单是 CSV，评分是 JSON，不用数据库，不联网，不上传。

EasyQC 不自动判断图像质量，也不自己显示图像。MRIQC 等工具算出的指标可以作为名单的列导入，用来挑出要重点看的条目。

## 它怎样工作

![准备名单和常量，配置模块，在质控窗口评分，得到结果表](docs/manual/zh-CN/images/logic.png)

| 步骤 | 做什么 | 详细说明 |
|---|---|---|
| 1 准备 | 导入**名单**，一行一个要检查的条目；把公用的路径设成**常量** | [项目和常量](docs/manual/zh-CN/03-projects-constants.md)、[名单表格](docs/manual/zh-CN/04-lists.md) |
| 2 配置 | 每项检查建一个**模块**：查哪些条目、评什么、用什么命令打开 | [模块配置](docs/manual/zh-CN/05-modules.md)、[查看器和案例](docs/manual/zh-CN/06-viewers.md) |
| 3 质控 | 看图、评分、下一条 | [质控](docs/manual/zh-CN/07-run-qc.md) |
| 4 结果 | 查漏评、比较评分人、按规则得到纳入名单、导出 | [结果表格](docs/manual/zh-CN/08-results.md) |

关键在第 2 步的命令。例如模块里写 `freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz`，打开条目 `002_anat01` 时，EasyQC 把 `${subjects_dir}` 换成常量、`${sub}` 换成名单里这一行的值，运行 `freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz`。你评完点“保存并下一个”，它关掉这一条，打开下一条。

## 能看什么

凡是能在终端里用命令打开的，都能接进来。手册对下面这些软件从最简单的一条命令讲起，一步步加参数，每一步都有截图：

| 要看的 | 软件 |
|---|---|
| 原始图像、掩膜叠加 | [MRIcroGL](docs/manual/zh-CN/06-viewers.md#63-mricrogl)、[FSLeyes](docs/manual/zh-CN/06-viewers.md#66-fsleyes) |
| FreeSurfer 皮层重建、分区 | [Freeview](docs/manual/zh-CN/06-viewers.md#62-freeview) |
| HCP 风格的皮层数据、每条同一个布局 | [wb_view](docs/manual/zh-CN/06-viewers.md#65-connectome-workbenchwb_view) |
| 分割，并动手修改 | [ITK-SNAP](docs/manual/zh-CN/06-viewers.md#67-itk-snap) |
| 白质纤维束 | [mrview、Surf Ice、DSI Studio](docs/manual/zh-CN/06-viewers.md#68-白质纤维mrviewsurf-icedsi-studio) |
| fMRIPrep、QSIPrep、MRIQC 的网页报告，检查图，结果文件夹 | [浏览器和系统自带的程序](docs/manual/zh-CN/06-viewers.md#69-文件夹图片和网页) |
| 自己画的图 | [Python、MATLAB、R 代码](docs/manual/zh-CN/06-viewers.md#612-用自己的代码画图) |

## 安装

在 [Releases](https://github.com/chongjing-luo/easyqc/releases) 下载安装包，不需要另装 Python：

| 系统 | 文件 | 安装 |
|---|---|---|
| Ubuntu 22.04、24.04（x86_64） | `EasyQC-<版本>-linux-x86_64.deb` | `sudo apt install ./EasyQC-<版本>-linux-x86_64.deb` |
| Windows 11（x86_64） | `EasyQC-<版本>-windows-x86_64-setup.exe` | 双击 |
| macOS 13 及以上（Apple 芯片） | `EasyQC-<版本>-macos-arm64.dmg` | 拖到“应用程序” |

安装包没有代码签名，第一次打开时 Windows 和 macOS 会提示，处理方法见[安装](docs/manual/zh-CN/11-install.md)。

从源码运行需要 Python 3.10 或更高版本：

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # 只需一次。Windows 的步骤见安装一章
./start.sh      # Windows：python easyqc.py
```

看图的软件要另外安装，EasyQC 不附带。

## 示例数据

手册全书用同一份示例：ISYB 数据集中五名被试的 T1 像和静息态功能像，带着 FreeSurfer、CCS 和 HCP 流程的处理结果。用它配好的项目 `easyqc_ISYB` 和数据放在一起，解压后导入就能用，里面有四个模块：

| 模块 | 检查什么 | 用什么看 |
|---|---|---|
| `anatomy` | 只打开 T1 原图，适合熟悉操作 | Freeview |
| `anatprep` | 头动、颅骨剥离、皮层重建 | MRIcroGL＋Freeview |
| `coregistrationHCP` | 功能像和皮层面的配准 | wb_view |
| `checkSFC` | 功能连接图的质量 | wb_view |

示例数据将另行公开，下载地址会放在这里。

## 从哪里开始

| 你想 | 看 |
|---|---|
| 先弄懂它怎样工作，走一遍 | [快速开始](docs/manual/zh-CN/02-quickstart.md) |
| 从示例数据做到纳入名单 | [完整示例](docs/manual/zh-CN/10-worked-example.md) |
| 查某个功能、某个软件的命令 | [用户手册](docs/manual/zh-CN/README.md) |
| 解决一个问题 | [常见问题](docs/manual/zh-CN/12-faq.md) |

这些内容软件里也有：点导航栏左下角的“说明文档”，或按 F1。

## 反馈和参与

- 问题和建议：[GitHub Issues](https://github.com/chongjing-luo/easyqc/issues)。请写明 EasyQC 版本、系统、做了什么、看到什么。
- 邮件：chongjing.luo@mail.bnu.edu.cn（北京师范大学认知神经科学与学习国家重点实验室）
- 参与开发：[参与开发](.github/CONTRIBUTING.md)、[源码说明](docs/development.md)、[打包](packaging/README.md)

## 引用

> Luo C. EasyQC: A configurable workstation for manual visual quality control of MRI data. https://github.com/chongjing-luo/easyqc (version 1.4.0, 2026).

也可以点 GitHub 仓库页的“Cite this repository”，内容来自 [CITATION.cff](CITATION.cff)。配套论文发表后，请以论文为主要引用。

## 许可证

EasyQC 的源码使用 [MIT 许可证](LICENSE)。安装包里的 PySide6/Qt 等第三方组件保留各自的许可证。
