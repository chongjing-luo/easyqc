# EasyQC 用户手册

<p><a href="../en/README.md">English</a> | 简体中文</p>

软件里也能看：点导航栏左下角的“说明文档”，或按 F1。那里可以搜索全部内容。

## 一、认识 EasyQC

- [1 项目介绍](../../../README.zh-CN.md)：EasyQC 做什么、能看什么、怎样得到它，示例数据里有什么。就是仓库首页的 README
- [2 快速开始](02-quickstart.md)：先弄懂它怎样工作，再用示例数据一步步走完：建项目、导入名单、三个模块、标记合格的功能像、导出

## 二、分项说明

按使用的顺序：准备（3、4）、配置（5、6）、质控（7）、结果（8）。

- [3 项目和常量](03-projects-constants.md)：[新建、导入](03-projects-constants.md#32-新建打开导入)和[复制](03-projects-constants.md#33-复制项目)项目；[路径怎样设](03-projects-constants.md#34-常量)；[换电脑](03-projects-constants.md#36-备份换电脑分享)和[多人共用](03-projects-constants.md#35-多人共用一个项目)
- [4 名单表格](04-lists.md)：[四种导入来源](04-lists.md#42-导入来源)，[用代码生成](04-lists.md#43-用代码生成名单)；[整理](04-lists.md#44-预览与整理)和[写入](04-lists.md#45-写入质控总名单)；[筛选、排序](04-lists.md#46-筛选排序列显示)、[新增列](04-lists.md#47-新增列)
- [5 模块配置](05-modules.md)：[查哪些](05-modules.md#53-检查哪些条目)、[评什么](05-modules.md#54-评什么)、[命令怎样写](05-modules.md#55-命令怎样写)；[程序找不到时怎么办](05-modules.md#57-程序怎样找到环境变量怎样传进去)；[调试](05-modules.md#58-调试窗口)；[软件版本](05-modules.md#59-记下软件版本)
- [6 查看器和案例](06-viewers.md)：每个软件从一条最短的命令开始，一步步加参数，配真实截图。[Freeview](06-viewers.md#62-freeview)、[MRIcroGL](06-viewers.md#63-mricrogl)、[wb_view](06-viewers.md#65-connectome-workbenchwb_view)、[FSLeyes](06-viewers.md#66-fsleyes)、[ITK-SNAP](06-viewers.md#67-itk-snap)；[白质纤维](06-viewers.md#68-白质纤维mrviewsurf-icedsi-studio)（mrview、Surf Ice、DSI Studio）；[文件夹、图片和网页](06-viewers.md#69-文件夹图片和网页)；[conda 和 Docker](06-viewers.md#610-conda-环境和-docker)；[自己画图的代码](06-viewers.md#612-用自己的代码画图)
- [7 质控](07-run-qc.md)：[质控窗口](07-run-qc.md#72-质控窗口)、[保存规则](07-run-qc.md#73-保存的规则)、[评分日志](07-run-qc.md#评分日志什么时候看的改过什么)、[只读](07-run-qc.md#74-只读)和[复查](07-run-qc.md#75-复查从名单和结果回到图像)、[多人评分](07-run-qc.md#77-几个人一起评)
- [8 结果表格](08-results.md)：[查漏评](08-results.md#83-常用操作)、[比较评分人](08-results.md#84-比较几个评分人)、[导出](08-results.md#86-导出)；[结果关联](08-results.md#85-结果关联在一行里用到另一行的数据)：把结构像的评分带到功能像
- [9 其他机制](09-mechanisms.md)：[窗口](09-mechanisms.md#91-界面和窗口)、[设置](09-mechanisms.md#92-设置对本机所有项目生效)、[函数库](09-mechanisms.md#93-函数库给公式加自己的函数)、[工作日志](09-mechanisms.md#94-工作日志记录做过什么怎么做的)、[数据文件](09-mechanisms.md#95-项目文件)和[安全](09-mechanisms.md#97-写入怎样保证安全)

## 三、完整示例

- [10 从示例数据到纳入名单](10-worked-example.md)：用 ISYB 示例数据把整个过程做一遍：三个模块、五个评分项、一条规则；[下载示例数据](10-worked-example.md#下载)

## 四、帮助

- [11 安装](11-install.md)：三个系统的[安装包和解压即用的压缩包](11-install.md#112-安装-easyqc)、[源码](11-install.md#113-从源码安装)；[三个系统的差别](11-install.md#115-三个系统的差别)；[升级和卸载](11-install.md#116-升级数据位置和卸载)；[Docker](11-install.md#117-用-docker-运行-easyqc)
- [12 常见问题](12-faq.md)：按现象查原因和处理方法，例如[图像打不开](12-faq.md#123-打开图像)、[评分和保存](12-faq.md#124-评分和保存)
- [13 公式和函数](13-formula.md)：[公式写法](13-formula.md#131-写法)、[41 个函数](13-formula.md#134-函数)、[常用的例子](13-formula.md#135-常用写法)
- [14 速查](14-reference.md)：[命令行](14-reference.md#141-命令行)、[快捷键](14-reference.md#142-快捷键)、[中英文对照](14-reference.md#143-中英文术语对照)、[名字的规则](14-reference.md#144-名字的规则)

## 关于这本手册

对应 EasyQC 1.4.1 之后的版本。仍在用 1.4.1 时，个别界面会不同。

全书用同一份示例：ISYB 数据集中的 5 名被试（`001`–`005`），每人一个 T1 像和一个静息态功能像，已经过 FreeSurfer、CCS 和 HCP 流程处理；用它配好的项目叫 `easyqc_ISYB_linux`。数据和项目都在[这里下载](https://github.com/chongjing-luo/easyqc-isyb/releases/latest)，说明见 [10.1 节](10-worked-example.md#下载)。各章的模块名、列名和 0–3 分的标准都来自这个项目，手册里的路径写作 `/data/ISYB/…`，换成你自己的位置即可。看图软件的截图是打开这份数据得到的；截图里的评分是模拟的。

手册没有讲清楚的地方，请在 [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues) 告诉我们。
