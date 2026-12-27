# 2 快速开始

用 ISYB 示例数据把一次质控从头走到尾：新建项目、导入名单、配好三个模块、评分，最后得到一张表，标明哪些功能像合格。

这里只写每一步做什么。想知道为什么这样做、还能怎样设，点各处“详细说明”里的链接；在软件里点窗口上方的“‹”（或按 Alt+←）回到原来的位置。[第 10 章](10-worked-example.md)用同一份数据讲得更细。

## 2.1 EasyQC 怎样工作

![准备名单和常量，配置模块，在质控窗口评分，得到结果表](images/logic.png)

一项质控工作分四步，左侧导航栏按同样的顺序排列：

| 步骤 | 做什么 | 得到什么 | 详细说明 |
|---|---|---|---|
| 1 准备 | 新建项目，设好公用路径，导入名单 | 一张名单，一行一个要检查的条目 | [第 3 章](03-projects-constants.md)、[第 4 章](04-lists.md) |
| 2 配置 | 选定检查哪些条目，定评分项，写打开图像的命令 | 一个或几个质控模块 | [第 5 章](05-modules.md)、[第 6 章](06-viewers.md) |
| 3 质控 | 看图、评分、保存、下一条 | 每条评分一个文件 | [第 7 章](07-run-qc.md) |
| 4 结果 | 查漏评、复查、比较评分人、导出 | 长表和宽表 | [第 8 章](08-results.md) |

### 核心：一条命令，打开所有条目

命令里会变的部分写成占位符，打开每一条时换成它自己的值：

```text
模块里的命令      freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz

subjects_dir     来自常量，所有条目相同：/data/ISYB/SUBJECTS_DIR
sub              来自名单，每行不同：001、002、003 ……

打开 001_anat01   freeview -v /data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz
打开 002_anat01   freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz
```

凡是能在终端里用命令打开的东西，都能这样接进来。EasyQC 只负责“打开哪一条、记下评分、汇总结果”，图像由外部软件显示。

详细说明：[占位符怎样写](05-modules.md#占位符)、[几种启动写法](06-viewers.md#61-几种启动写法)、[各个软件的命令](06-viewers.md)。

### 几个词

点左边的词看详细说明。

| 词 | 意思 | 手册里的例子 |
|---|---|---|
| [项目](03-projects-constants.md#31-项目是什么) | 一项质控工作的全部内容，磁盘上是一个文件夹 | `easyqc_ISYB` |
| [条目](04-lists.md#41-一行是一个条目) | 名单中的一行，一次检查的对象。可以是一次扫描、一个 run、一次重建 | 被试 001 的 T1 像 |
| [`easyqcid`](04-lists.md#41-一行是一个条目) | 条目的编号，项目内不重复。评分靠它和条目对应 | `001_anat01` |
| [质控总名单](08-results.md#和质控总名单有什么不同) | 项目的条目表，一行一个条目，一列一个变量 | 10 行，每行一幅图像 |
| [常量](03-projects-constants.md#34-常量) | 所有条目共用的值，例如数据根目录 | `subjects_dir` |
| [模块](05-modules.md) | 一项检查任务：检查哪些条目、评什么、用什么命令打开 | `anatprep` |
| [质控员](05-modules.md#52-名称显示标签质控员) | 评分人的标识 | `rater1` |
| [结果关联](08-results.md#85-结果关联在一行里用到另一行的数据) | 把一行的评分或路径带到对应的另一行，例如功能像用到同一名被试的结构像评分 | `fsrecon` |
| [评分记录](09-mechanisms.md#96-评分文件里有什么) | 一位质控员对一个条目在一个模块里的评分，一个 JSON 文件 | — |

### 三条数据规则

1. **评分通过 `easyqcid` 与条目对应。** 改了条目的 `easyqcid`，原来的评分文件还在，但结果里不再显示（[4.5 节](04-lists.md#写入方式)）。
2. **同一条目、同一模块、同一质控员只有一份评分。** 再次保存就换成新的，原来的值留在[评分日志](07-run-qc.md#评分日志什么时候看的改过什么)里。
3. **项目文件夹包含全部质控数据**，[备份或搬家](03-projects-constants.md#36-备份换电脑分享)时复制整个文件夹。图像不在其中，名单和常量记录的是图像的路径。

## 2.2 准备数据和软件

ISYB 示例数据有五名被试（`001`–`005`），每人一幅 T1 像和一次静息态功能像，都已经处理好。在[下载页](https://github.com/chongjing-luo/easyqc-isyb/releases/latest)下载 `EasyQC-ISYB.zip`（约 870 MB），解压得到 `ISYB` 文件夹。下面假设它在 `/data/ISYB`，用到其中五个文件夹：

| 文件夹 | 里面是什么 | 用来检查 |
|---|---|---|
| `BIDS` | 原始图像 | 头动 |
| `SUBJECTS_DIR` | FreeSurfer 重建结果 | 颅骨剥离、皮层重建 |
| `HCP_DIR` | 标准空间的皮层表面和功能像 | 结构-功能配准 |
| `SFC` | 种子点功能连接图 | 功能连接 |
| `surfmodels` | 标准皮层表面 | 功能连接 |

看图用三个软件：[MRIcroGL](06-viewers.md#63-mricrogl)、[Freeview](06-viewers.md#62-freeview)（FreeSurfer）和 [wb_view](06-viewers.md#65-connectome-workbenchwb_view)（Connectome Workbench）。没有装也能跟着做，只是看不到图像，评分照常。

详细说明：[安装 EasyQC](11-install.md#112-安装-easyqc)、[安装看图的软件](11-install.md#111-看图的软件)、[示例数据里有什么](10-worked-example.md#101-示例数据里有什么)、[用命令下载并核对](10-worked-example.md#下载)、[数据的来源和引用](10-worked-example.md#来源和引用)。

> 想先看做好的样子：“项目管理”页点“导入项目”，选择数据里自己系统的文件夹（如 `easyqc_ISYB_linux`），再点“打开项目”。模块都已配好，可以直接“启动质控”。这个项目里有什么，见 [10.10 节](10-worked-example.md#1010-对照配好的项目-isyb)。

## 2.3 新建项目，导入名单

### 第 1 步：新建项目

“项目管理”页点“新建项目”，名称填 `demo`，选一个存放的位置。EasyQC 在那里建立 `easyqc_demo` 文件夹。

详细说明：[新建、打开、导入项目](03-projects-constants.md#32-新建打开导入)、[项目文件夹里有什么](03-projects-constants.md#31-项目是什么)、[复制项目](03-projects-constants.md#33-复制项目)。

### 第 2 步：设常量

常量是所有条目共用的路径。在“常量设置”页逐个添加：

| 常量名 | 值 |
|---|---|
| `data_dir` | `/data/ISYB`（换成你解压的位置） |
| `bids_dir` | `${data_dir}/BIDS` |
| `subjects_dir` | `${data_dir}/SUBJECTS_DIR` |
| `hcp_dir` | `${data_dir}/HCP_DIR` |
| `sfc_dir` | `${data_dir}/SFC` |
| `TEMPLATE_SCENE` | `${hcp_dir}/001/MNINonLinear/Results/rest/template.scene` |
| `surfmodalL` | `${data_dir}/surfmodels/S1200.L.inflated_MSMAll.32k_fs_LR.surf.gii` |
| `surfmodalR` | `${data_dir}/surfmodels/S1200.R.inflated_MSMAll.32k_fs_LR.surf.gii` |
| `mricrogl_dir` | MRIcroGL 的完整路径，例如 `/opt/MRIcroGL/MRIcroGL` |

详细说明：[常量](03-projects-constants.md#34-常量)、[常量里用别的常量](03-projects-constants.md#常量里用别的常量)、[存成模板，给别的项目用](03-projects-constants.md#常量模板)。

### 第 3 步：导入名单

1. “质控名单导入”页，来源选“代码生成”，点“模板 › 内置 › ReadFromBIDS”。它读取 `bids_dir` 里的所有图像。
2. 点“读取并预览”。预览有 10 行，每人一行结构像、一行功能像：

   | easyqcid | sub | mod | path2file | filename |
   |---|---|---|---|---|
   | 001_anat01 | 001 | anat | sub-001/anat | sub-001_T1w.nii.gz |
   | 001_rest01 | 001 | func | sub-001/func | sub-001_task-rest_bold.nii.gz |

3. 关掉预览，点“写入质控总名单”并确认。“质控总名单”页里就有这 10 行：

![质控总名单](images/quickstart-list.png)

详细说明：[四种导入来源](04-lists.md#42-导入来源)、[用代码生成名单](04-lists.md#43-用代码生成名单)、[预览与整理](04-lists.md#44-预览与整理)、[写入质控总名单](04-lists.md#45-写入质控总名单)。

## 2.4 头动、颅骨剥离与皮层重建

### 第 4 步：建立模块 anatprep

1. “质控模块”页点“新建模块”，填好下面几项，点“保存模块”（Ctrl+S）：

   | 设置 | 填什么 |
   |---|---|
   | 名称、显示标签 | `anatprep` |
   | 质控员 | 你的代号，例如 `rater1` |
   | 评分项 | `headmotion`、`skullstrip`、`fsrecon`，选项都填 `0-3` |
   | 标签 | `needreview` |

2. 点“设置筛选”，设 `mod` 等于 `anat`，点“应用”。这个模块只检查 5 幅结构像。

详细说明：[名称和质控员](05-modules.md#52-名称显示标签质控员)、[评分项的写法](05-modules.md#评分项)、[标签和备注](05-modules.md#标签和备注)、[筛选条目](05-modules.md#53-检查哪些条目)、[检查的顺序，可以随机](05-modules.md#按什么顺序检查)。

### 第 5 步：写打开图像的命令

这个模块同时打开两个软件，各用一个命令组。

**命令组 1，MRIcroGL 打开原始 T1 像。** 点“调试”，执行方式选“临时脚本”，语言选 Python，“用这个程序运行”填 `${mricrogl_dir}`，框里写：

```python
import gl
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

**命令组 2，Freeview 叠加脑掩膜和皮层表面。** 点“添加命令组”，再点“调试”，执行方式选“Shell 执行”：

```bash
freeview -layout 4 -viewport axial -viewsize 900 800 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

每写完一个，先点“运行”，图像打开了再点“应用并保存模块”。配好后是这样：

![配好的 anatprep 模块](images/quickstart-module.png)

详细说明：[命令怎样写](05-modules.md#55-命令怎样写)、[四种执行方式](05-modules.md#56-四种执行方式)、[调试窗口](05-modules.md#58-调试窗口)、[同时打开两个软件](06-viewers.md#64-一条同时打开两个软件)、[MRIcroGL 的命令](06-viewers.md#63-mricrogl)、[Freeview 的命令](06-viewers.md#62-freeview)。

遇到问题时：

| 现象 | 看哪里 |
|---|---|
| 报“找不到程序”，终端里却能打开 | [程序怎样找到](05-modules.md#57-程序怎样找到环境变量怎样传进去) |
| 图像没有打开 | [打不开时先查什么](06-viewers.md#611-打不开时先查什么) |
| 图像太白或太黑 | [怎样调灰度范围](06-viewers.md#小提示图像太白或太黑) |
| 用的是 Windows | [Windows 上怎样写命令](05-modules.md#在-windows-上写命令) |

### 第 6 步：评分

点 `anatprep` 一行的“启动质控”，质控窗口和两个软件一起打开：

![质控窗口、MRIcroGL 和 Freeview](images/view-both.png)

| 评分项 | 在哪里看 | 看什么 |
|---|---|---|
| `headmotion` | MRIcroGL | 组织边界是否清晰，有没有波纹、模糊 |
| `skullstrip` | Freeview，半透明的掩膜 | 有没有漏掉脑组织，有没有残留脑外组织 |
| `fsrecon` | Freeview，轮廓线 | 白质表面（红线）是否贴合灰白质边界，软膜表面是否贴合脑的外缘 |

每项选一个分数：0 完全失败，1 严重瑕疵，2 轻微瑕疵，3 未见瑕疵（[每个分数的具体标准](05-modules.md#评分标准)）。需要时勾标签、写备注，再点“保存并下一个”（Ctrl+Enter）。五条评完，关掉质控窗口。

详细说明：[质控窗口和快捷键](07-run-qc.md#72-质控窗口)、[保存的规则](07-run-qc.md#73-保存的规则)、[回头复查](07-run-qc.md#75-复查从名单和结果回到图像)、[几个人一起评](07-run-qc.md#77-几个人一起评)。

## 2.5 结构-功能配准

### 第 7 步：建立模块 coregistrationHCP 并评分

再新建一个模块：名称 `coregistrationHCP`，评分项 `coregistrationHCP`，选项 `0-3`，质控员和标签同上。保存后设筛选：`mod` 等于 `func`。命令用“Shell 执行”：

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/rest/hcp_qc.scene"
sed "s/001/${sub}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

`template.scene` 是为被试 `001` 调好的画面。命令把里面的编号换成当前被试，所以每一条都用同样的画面打开。

![功能像上的白质表面和软膜表面](../images/view-wbview-3.png)

绿线是白质表面，蓝线是软膜表面。看轮廓和功能像是否吻合，有没有整体偏移或局部错位。五条评完，关掉窗口。

详细说明：[场景模板怎样做](06-viewers.md#第-3-步调好一次每条自动套用)、[用 Freeview 看配准](06-viewers.md#检查功能像到结构像的配准)。

## 2.6 种子点功能连接

### 第 8 步：建立模块 checkSFC 并评分

选中 `coregistrationHCP`，把名称和显示标签改成 `checkSFC`，评分项改成 `quality`，点“另存为新模块”。筛选不用再设，只把命令换成：

```bash
wb_view -no-recent-files-dialog ${surfmodalL} ${surfmodalR} ${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii
```

刚打开时皮层是灰色的：在下方 Overlay ToolBox 的第一行勾上 On，就显示功能连接图。文件里有四幅图，对应四个种子点，在同一行的 Map 里切换。

![皮层表面上的功能连接图](../images/view-wbview-4.png)

看有没有连贯的大尺度网络，有没有零散的斑块或大范围的正相关。五条评完，关掉窗口。

详细说明：[保存和复用模块](05-modules.md#510-保存和复用)、[不用每条都勾 On 的写法](06-viewers.md#第-4-步在标准皮层上看统计图)。

## 2.7 整理和导出结果

### 第 9 步：把结构像的评分带到功能像

判断功能像是否合格，还要看同一名被试的结构像评分，而它在另一行上。“质控结果”页点“结果关联”，再点“添加规则”：

| 设置 | 填什么 |
|---|---|
| 关联名称 | `anat` |
| 来源筛选 | `mod` 等于 `anat` |
| 目标筛选 | `mod` 等于 `func` |
| 对接变量 | `sub = sub` |
| 带到目标行的列 | `anatprep.rater1.score1`、`score2`、`score3`，新列名依次填 `headmotion`、`skullstrip`、`fsrecon` |

![结果关联](images/association.png)

看到“目标组 5 行中 5 行对上来源组”，点“应用”。

详细说明：[结果关联能做什么](08-results.md#85-结果关联在一行里用到另一行的数据)、[每一项的意思](08-results.md#设置步骤)、[一人有几次扫描时](08-results.md#一对一一对多多对一)、[停用和删除](08-results.md#停用和删除)。

### 第 10 步：标记合格的功能像

合格的条件：五项评分都不低于 2 分。点“新增列”，选“Python”，粘贴下面的代码，点“运行”，再点“加到结果表”：

```python
cols = ["headmotion", "skullstrip", "fsrecon",
        "coregistrationHCP.rater1.score1", "checkSFC.rater1.score1"]
scores = df[cols].apply(pd.to_numeric, errors="coerce")
done = (df["mod"] == "func") & scores.notna().all(axis=1)
df["passQC"] = (scores >= 2).all(axis=1).where(done)
```

表里多了一列 `passQC`：合格是 `True`，不合格是 `False`，五项没有评全的留空。代码里的 `rater1` 要和你填的质控员一致。新列在表格最右边：

![结果表和 passQC](images/quickstart-results.png)

这一列留在结果表里，重开软件还在。以后评分改了，表格上方会提示，点“重新运行”就更新。结果定下来后，可以[写进总名单](08-results.md#新增列存到哪里)。

详细说明：[查漏评和其他常用操作](08-results.md#83-常用操作)、[新增列的几种方法](04-lists.md#47-新增列)、[公式和函数](13-formula.md)、[比较几个评分人](08-results.md#84-比较几个评分人)。

### 第 11 步：导出

点“筛选”，设 `mod` 等于 `func`，再点“导出…”（Ctrl+E）保存为 CSV。导出的就是现在看到的行和列。

详细说明：[导出，并读进 Excel、R 或 Python](08-results.md#86-导出)、[筛选、排序、列显示](04-lists.md#46-筛选排序列显示)、[宽表和长表](08-results.md#82-宽表和长表)。

到这里就走完了一轮。换成自己的数据，步骤相同，要改的是常量、名单、命令里的路径和评分标准，见[换成自己的数据](10-worked-example.md#1011-换成自己的数据)。

## 2.8 接下来

| 想做的事 | 看哪里 |
|---|---|
| 弄清楚上面每一步的原因 | [第 10 章 完整示例](10-worked-example.md) |
| 换成自己的数据 | [10.11 节](10-worked-example.md#1011-换成自己的数据) |
| 数据不是 BIDS 格式，用别的办法生成名单 | [4.2 节](04-lists.md#42-导入来源)、[4.3 节](04-lists.md#43-用代码生成名单) |
| 把头动等指标加进名单，用来筛选 | [10.4 节](10-worked-example.md#把头动指标并进来) |
| 换别的看图软件，或固定窗口、颜色和透明度 | [第 6 章 查看器和案例](06-viewers.md) |
| 看 fMRIPrep、QSIPrep、MRIQC 的网页报告 | [6.9 节](06-viewers.md#网页fmriprepqsiprepmriqc-的报告) |
| 定自己的评分标准 | [5.4 节](05-modules.md#评分标准) |
| 几个人一起评，检查一致性 | [7.7 节](07-run-qc.md#77-几个人一起评)、[10.9 节](10-worked-example.md#109-几个人评检查一致性) |
| 记下看图软件的版本 | [5.9 节](05-modules.md#59-记下软件版本) |
| 查以前做过什么、名单是怎么来的 | [9.4 节](09-mechanisms.md#94-工作日志记录做过什么怎么做的) |
| 出了问题 | [第 12 章 常见问题](12-faq.md) |
