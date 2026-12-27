# 10 完整示例：从示例数据到纳入名单

这一章用 ISYB 示例数据把整个过程做一遍：从五名被试的影像和处理结果出发，检查结构像、功能像配准和功能连接，最后得到一张“哪些数据可以用”的表。每一步都写明填什么、应该看到什么、为什么这样做。换成自己的数据，步骤相同。

跟着做会得到一个叫 `demo` 的新项目。数据里已经配好的项目 `ISYB` 用的是同一份数据、同样的模块，做完可以对照（[10.10 节](#1010-对照配好的项目-isyb)）。

## 10.1 示例数据里有什么

五名被试（`001`–`005`），每人一次扫描：一个 T1 结构像、一个静息态功能像。除了原始数据，还带着三个流程的结果，所以能练习各个处理阶段的质控。

```text
/data/ISYB/
├── easyqc_ISYB_linux/ …_mac/ …_windows/          配好的 EasyQC 项目，三个系统各一个
├── easyqc_viewers_linux/ …_mac/ …_windows/       第 6 章的每条命令，做成一个个模块
├── viewer_examples/     纤维束、图片和网页，第 6 章用
├── BIDS/                原始数据
│   └── sub-001/
│       ├── anat/sub-001_T1w.nii.gz
│       └── func/sub-001_task-rest_bold.nii.gz
├── SUBJECTS_DIR/        FreeSurfer 皮层重建
│   └── 001/
│       ├── mri/orig/001.mgz、mri/mask.nii.gz
│       ├── surf/lh.white、lh.pial、rh.white、rh.pial
│       └── label/lh.aparc.annot、rh.aparc.annot
├── CCS_DIR/             功能像预处理
│   └── 001/rest/
│       ├── rest_mc.1D                         头动
│       └── reg/mean_func2norm.nii.gz          配准到结构像的平均功能像
├── HCP_DIR/             标准空间的图像和皮层面
│   └── 001/MNINonLinear/
│       ├── T1w.nii.gz、001.L.white.164k_fs_LR.surf.gii ……
│       └── Results/rest/rest.nii.gz、template.scene、template_sfc.scene
├── SFC/                 功能连接结果
│   ├── 001_rest01/wholemaps.dscalar.nii
│   └── sfc_isyb.csv     每个功能像一行的指标，其中 fd_mean 是平均头动
├── surfmodels/          标准皮层面
└── scripts/             处理这批数据的代码
```

### 下载

在[下载页](https://github.com/chongjing-luo/easyqc-isyb/releases/latest)下载 `EasyQC-ISYB.zip`（约 870 MB，解压后约 1 GB），解压得到 `ISYB` 文件夹。也可以在终端里下载；中途断了，再运行一次会接着下：

```bash
cd /data
curl -L -C - -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip
curl -L -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip.sha256
sha256sum --check EasyQC-ISYB.zip.sha256    # 显示 OK 即完整；macOS 用 shasum -a 256 -c
unzip EasyQC-ISYB.zip                       # 得到 /data/ISYB
```

[数据的仓库](https://github.com/chongjing-luo/easyqc-isyb)里只有说明、项目和代码，影像都在压缩包里。数据有自己的版本号，和 EasyQC 的版本无关，每一版改了什么写在下载页上；写论文时请记下用的是哪一版。这份手册用 1.1.0 或更新的数据；1.0.0 里只有 Linux 的项目，没有 `easyqc_viewers_…` 和 `viewer_examples`。

下面假设数据放在 `/data/ISYB`。放在别处时，项目也建在那里，其余不用改。

### 看图的软件

需要 Freeview（FreeSurfer 自带）、MRIcroGL 和 wb_view（Connectome Workbench）。先在终端里确认能打开一张图：

```bash
freeview -v /data/ISYB/BIDS/sub-001/anat/sub-001_T1w.nii.gz
```

没有装这些软件时，照样可以做完全部步骤，只是看不到图：图像打不开不影响评分。

### 来源和引用

| 内容 | 来源 | 使用时 |
|---|---|---|
| 影像和处理结果 | 公开数据集 [ISYB](https://doi.org/10.11922/sciencedb.00740) 中的五名被试，已去除面部、重新编号 | 遵守 ISYB 的条款，并引用下面的论文 |
| `surfmodels/` | 人类连接组计划（HCP）的 S1200 组平均表面 | 遵守 HCP 开放数据条款，论文里要致谢 HCP |
| `viewer_examples/tracts/` | [HCP1065 图谱](https://doi.org/10.1038/s41467-022-32595-4)的纤维束，格式有转换 | CC BY-SA 4.0，注明来源，按同样的许可转发 |
| `scripts/` | 部分取自 [CCS](https://github.com/zuoxinian/CCS)，有修改 | GPL 第 2 版；用 EasyQC 时不需要这些代码 |

> Gao, P., Dong, H.-M., Liu, S.-M., et al. (2022). A Chinese multi-modal neuroimaging data release for increasing diversity of human brain mapping. *Scientific Data*, 9, 286. https://doi.org/10.1038/s41597-022-01413-3

不要尝试识别被试的身份。条款全文见 [DATA_TERMS.md](https://github.com/chongjing-luo/easyqc-isyb/blob/main/DATA_TERMS.md)，压缩包里也有一份。

## 10.2 先想清楚：查什么、怎样算合格

数据处理是一环扣一环的，质控也按同样的顺序。一项检查一个模块，因为它们要用不同的软件、不同的视图，检查的条目也不同：

| 顺序 | 模块 | 看什么 | 评分项 | 检查哪些条目 | 用什么看 |
| --- | --- | --- | --- | --- | --- |
| 1 | `anatprep` | 头动、颅骨剥离、皮层重建 | `headmotion`、`skullstrip`、`fsrecon` | 5 个结构像 | MRIcroGL＋Freeview |
| 2 | `coregistrationHCP` | 功能像和皮层面对没对上 | `coregistrationHCP` | 5 个功能像 | wb_view |
| 3 | `checkSFC` | 功能连接图像不像大尺度网络 | `quality` | 5 个功能像 | wb_view |

五个评分项都用 0–3 分，含义见 [5.4 节](05-modules.md#评分标准)：0 完全失败，1 严重瑕疵，2 轻微瑕疵，3 未见瑕疵。**最后的规则现在就定下来：一个功能像的五项评分都不低于 2，才纳入。** 先定规则再看图，判断不容易被结果带着走。

名单的一行代表一次扫描，所以共 10 行：每人一行结构像、一行功能像。

## 10.3 建项目、设常量

1. “项目管理”页点“新建项目”，名称 `demo`，位置选 `/data/ISYB`。
2. 到“常量设置”页，逐个添加：

   | 常量名 | 值 | 用在哪里 |
   | --- | --- | --- |
   | `data_dir` | `{project_dir}/..` | 数据的根目录，后面几个从它写起 |
   | `bids_dir` | `{data_dir}/BIDS` | 生成名单、看原图 |
   | `subjects_dir` | `{data_dir}/SUBJECTS_DIR` | 颅骨剥离、皮层重建 |
   | `hcp_dir` | `{data_dir}/HCP_DIR` | 配准、功能连接 |
   | `TEMPLATE_SCENE` | `{hcp_dir}/001/MNINonLinear/Results/rest/template.scene` | 配准的画面布局 |
   | `TEMPLATE_SFC` | `{hcp_dir}/001/MNINonLinear/Results/rest/template_sfc.scene` | 功能连接图的画面布局 |
   | `mricrogl_dir` | `/opt/MRIcroGL/MRIcroGL` | MRIcroGL 程序的完整路径，填你电脑上的 |

`{project_dir}` 代表项目所在的文件夹 `/data/ISYB/easyqc_demo`，它的上一级就是数据目录。“实际值”一栏应当显示 `/data/ISYB/BIDS` 等。数据不和项目放在一起时，`data_dir` 直接填完整路径。

命令里只写常量名。以后数据搬家，只改 `data_dir`（[3.4 节](03-projects-constants.md#34-常量)）。

## 10.4 生成名单

### 从 BIDS 文件夹读出 10 行

原始数据按 BIDS 存放，用自带的模板就行，不用写代码：

1. 到“质控名单导入”页，来源选“代码生成”，点“模板 › 内置 › ReadFromBIDS”。它从常量 `bids_dir` 找到数据。
2. 点“读取并预览”（Ctrl+Enter），弹出的预览窗口里是 10 行 8 列：

   | easyqcid | sub | task | suffix | ext | mod | path2file | filename |
   | --- | --- | --- | --- | --- | --- | --- | --- |
   | 001_anat01 | 001 |  | T1w | nii.gz | anat | sub-001/anat | sub-001_T1w.nii.gz |
   | 001_rest01 | 001 | rest | bold | nii.gz | func | sub-001/func | sub-001_task-rest_bold.nii.gz |
   | 002_anat01 | 002 |  | T1w | nii.gz | anat | sub-002/anat | sub-002_T1w.nii.gz |

3. 处理结果的文件夹不叫 `func`，叫 `rest`，拼路径时要用。在预览窗口点“新增列”，列名 `moddir`，选“高级公式”，填下面的公式，点“生成列”。结构像得到 `anat`，功能像得到 `rest`：

   ```text
   IF([mod] = "func", [task], "anat")
   ```

4. 关掉预览窗口，点“写入质控总名单”，确认。

![用内置模板从 BIDS 生成名单](images/example-list.png)

每一列都有用处：`easyqcid` 是编号；`mod` 用来筛选；`sub`、`moddir`、`path2file`、`filename` 用来拼路径。数据不按 BIDS 存放、目录规则特殊时，自己写几行代码（[4.3 节](04-lists.md#43-用代码生成名单)）。

### 把头动指标并进来

平均头动不用人看，流程已经算好了。把它作为一列并进名单，以后可以用来筛选、排序：

1. 来源选“文件”，选 `/data/ISYB/SFC/sfc_isyb.csv`，点“读取并预览”。表里 5 行 20 列，每个功能像一行。看一眼就可以关掉预览窗口。
2. “写入方式”保持“合并列”。
3. 匹配列设成 `easyqcid = rest`：这张表里，编号写在 `rest` 列。
4. 点“写入的列”，先点“全不选”，再只勾选 `fd_mean`。
5. 下方显示“匹配 5　新条目 0”，说明 5 个功能像都对上了。点“写入质控总名单”。

![按 easyqcid = rest 合并 fd_mean](images/example-merge.png)

到“质控总名单”页看结果：多了 `fd_mean` 一列，功能像有值（0.063–0.115），结构像为空。

## 10.5 检查结构像：anatprep

“质控模块”页点“新建模块”：

| 设置 | 填什么 |
| --- | --- |
| 名称、显示标签 | `anatprep` |
| 质控员 | 你的代号，这里用 `rater1` |
| 筛选 | `mod` 等于 `anat` |
| 评分项 | `headmotion`、`skullstrip`、`fsrecon`，选项都是 `0-3` |
| 标签 | `needreview`、`prepfailed` |

填好后先点“保存模块”，再设筛选。

它要同时打开两个软件，所以有两个命令组。

**命令组 1：原始 T1 像，看头动。** 点这一行的“调试”，执行方式选“临时脚本”，语言 Python，“用这个程序运行”填 `${mricrogl_dir}`，框里写：

```python
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

点“运行”，MRIcroGL 打开 001 的原图，说明路径对了，再点“应用并保存模块”。

**命令组 2：掩膜和皮层面，看颅骨剥离和重建。** 点“添加命令组”，再点“调试”，执行方式用“Shell 执行”：

```bash
freeview -layout 4 -viewport axial -viewsize 900 800 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

这条命令怎样一步步写出来，见 [6.2 节](06-viewers.md#62-freeview)。同样先“运行”，再“应用并保存模块”。

然后点这一行的“启动质控”，两个软件一起打开：

| 评分项 | 在哪里看 | 看什么 |
| --- | --- | --- |
| `headmotion` | MRIcroGL | 组织边界清不清楚，有没有一圈圈的波纹和模糊 |
| `skullstrip` | Freeview 的半透明掩膜 | 有没有漏掉颞极、额极和小脑，有没有留下硬脑膜、眼球 |
| `fsrecon` | Freeview 的轮廓线 | 红线贴不贴灰白质交界，彩色线贴不贴脑脊液边界；三维视图里有没有破洞和尖刺 |

![质控窗口和两个看图软件](images/view-both.png)

三项各选一个分数，Ctrl+Enter 保存并打开下一条。发现问题时在备注里写清楚位置，例如“左侧颞极的白质面缺一块”，以后修正时用得上。五条评完关掉窗口。

为了看到后面的效果，练习时给一条打低分。下面的结果假设 `003_anat01` 的 `fsrecon` 打了 1 分。

## 10.6 检查功能像：coregistrationHCP 和 checkSFC

两个模块都用 wb_view 的场景：别人已经为 001 调好了画面，存成模板；打开其他条目时换掉里面的编号，画面就完全一样。原理和模板的做法见 [6.5 节](06-viewers.md#65-connectome-workbenchwb_view)。

**coregistrationHCP**：筛选 `mod` 等于 `func`，一个评分项 `coregistrationHCP`，选项 `0-3`，标签同上。命令（Shell 执行）：

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

彩色的是标准空间的功能像，绿线是白质面，蓝线是软膜面。看轮廓和功能像的边界吻不吻合：整体平移或旋转说明配准失败；额叶底部和颞极的信号缺失是功能像本身的问题，不算。

**checkSFC**：点“另存为新模块”从上一个复制，名称改成 `checkSFC`，评分项改成 `quality`，命令换成：

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
sed "s/001_rest01/${easyqcid}/g" "${TEMPLATE_SFC}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

画面是四个角度的皮层，上面是功能连接图。一个文件里有四幅图，对应四个种子点，在下方的 Map 一栏切换。看有没有连贯的大尺度网络，有没有零散的斑块、大片的正相关。

两个模块各评五条。下面的结果假设 `004_rest01` 的配准打了 1 分，其余都在 2 分以上。

![三个模块都配好了](images/example-modules.png)

## 10.7 把结构像的评分带到功能像

要决定一个功能像能不能用，得同时看它自己的两项评分和同一名被试结构像的三项评分，而后者在**另一行**上。“结果关联”把它们带过来（全部规则见 [8.5 节](08-results.md#85-结果关联在一行里用到另一行的数据)）。

在“质控总名单”或“质控结果”页点“结果关联”，“添加规则”：

| 设置 | 填什么 |
| --- | --- |
| 关联名称 | `anat` |
| 来源筛选 | `mod` 等于 `anat` |
| 目标筛选 | `mod` 等于 `func` |
| 对接变量 | `sub = sub` |
| 带到目标行的列 | `anatprep.rater1.score1`、`score2`、`score3`，新列名依次是 `headmotion`、`skullstrip`、`fsrecon` |

对接变量下面显示“目标组 5 行中 5 行对上来源组”，点“应用”。现在每个功能像的行都有这三列，`003_rest01` 的 `fsrecon` 是 1。以后重评结构像，这里会跟着变。

> 条目多时可以省下不少时间：先评完结构像，设好关联，再给两个功能像模块的筛选加一个条件“`fsrecon` 属于 `2`、`3`”。重建不合格的被试，功能像就不进队列：这里只剩 4 条。评分是文字，所以用“属于”，不能用“大于等于”。

## 10.8 得到纳入名单

到“质控结果”页，按 F5 刷新。一行一个条目，各模块的评分并排在右边。

先看有没有漏评：筛选 `mod` 等于 `func`，看五列评分有没有空的。

再把 [10.2 节](#102-先想清楚查什么怎样算合格)定下的规则写成公式。点“新增列”，列名 `final`，选“高级公式”，“存到”保持“只在结果表”：

```text
IF([mod] <> "func", BLANK(),
  IF(COUNT([headmotion], [skullstrip], [fsrecon], [coregistrationHCP.rater1.score1], [checkSFC.rater1.score1]) < 5, "unrated",
    IF(MIN(VALUE([headmotion]), VALUE([skullstrip]), VALUE([fsrecon]), VALUE([coregistrationHCP.rater1.score1]), VALUE([checkSFC.rater1.score1])) >= 2, "include", "exclude")))
```

意思是：只判断功能像；五项里还有没评的，写 `unrated`；最低的一项不低于 2，纳入，否则排除。`COUNT` 那一行不能省：`MIN` 会跳过空值，漏评的条目会被当成合格。先点“预览结果”，再点“生成列”。

按上面的评分，结果是：

| easyqcid | headmotion | skullstrip | fsrecon | coregistrationHCP.rater1.score1 | checkSFC.rater1.score1 | final |
| --- | --- | --- | --- | --- | --- | --- |
| 001_rest01 | 3 | 3 | 3 | 3 | 3 | include |
| 002_rest01 | 3 | 2 | 3 | 3 | 2 | include |
| 003_rest01 | 3 | 2 | 1 | 2 | 2 | exclude |
| 004_rest01 | 2 | 3 | 2 | 1 | 2 | exclude |
| 005_rest01 | 3 | 3 | 3 | 3 | 3 | include |

![质控结果和最终决定](images/example-results.png)

阈值按你的研究来定，也可以加上别的条件，例如平均头动不超过 0.2：在 `>= 2` 后面接 `AND [fd_mean] <= 0.2`。

评分改了，`final` 会自动重算。全部定下来以后，点“新增列”右边的小箭头，选“管理新增列…”，选中 `final`，点“写进总名单…”：它变成名单自己的一列，不再改变。

最后：

1. 筛选 `final` 不为空，用“列显示”留下需要的列，点“导出…”，得到一个 CSV，后面的分析按它选数据；
2. 打开“工作日志”。名单怎么来的、合并了哪一列、每个模块怎样改过、`final` 用的公式，都已经自动记好，可以直接整理成论文的方法部分；
3. 复制整个 `easyqc_demo` 文件夹作为备份。

## 10.9 几个人评、检查一致性

一个人评完，再请另一个人评一部分，才知道标准是否可靠。

1. 在 `anatprep` 模块里点“另存为新模块”，名称 `anatprep_r2`，质控员 `rater2`。
2. 由第二个人评这个模块。不要让他看到第一个人的分数。
3. 在“质控结果”页点“新增列”，用公式算两人皮层重建评分的差，谁改了分都会跟着变：

   ```text
   ABS(VALUE([anatprep.rater1.score3]) - VALUE([anatprep_r2.rater2.score3]))
   ```

4. 相差 2 分以上的一起重看，把结论写进工作日志，标准有歧义的地方改清楚。

条目多时，用“新增列 › 评分者分配”把任务随机分给几个人（[7.7 节](07-run-qc.md#77-几个人一起评)）。

## 10.10 对照配好的项目 ISYB

示例数据里有配好的项目，三个系统各一个：`easyqc_ISYB_linux`、`easyqc_ISYB_mac`、`easyqc_ISYB_windows`。名单、模块和评分项完全相同，只有命令和软件的位置不同。

旁边还有 `easyqc_viewers_…`，也是一个系统一个：[第 6 章](06-viewers.md)的每条命令都做成了一个模块，可以直接试。

在“项目管理”页点“导入项目”，选自己系统的那个文件夹，再点“打开项目”。

- 数据路径从项目所在的位置算起，不用改。项目要和数据放在一起。
- 在“常量设置”里核对软件的位置（[6.1 节](06-viewers.md#先设好常量)）：`mricrogl_dir`；Windows 上还有 `wb_view` 和 `wsl_data_dir`。
- Linux、macOS 上 `freeview` 和 `wb_view` 要能在终端里运行；不能时看 [5.7 节](05-modules.md#57-程序怎样找到环境变量怎样传进去)。Windows 上 Freeview 在 WSL 里（[怎样准备](06-viewers.md#在-windows-上准备-wsl)）。
- `coregistrationHCP` 会在 `HCP_DIR` 里写场景文件，所以数据文件夹要能写。
- Linux 的项目里少数条目已有 `rater1` 的评分，作为示例。自己评之前，把模块的质控员改成你的代号。

它的模块、关联和这一章做的大体相同，不同的有：

| 不同的地方 | 说明 |
| --- | --- |
| 多一个模块 `anatomy` | 只有一条命令、一个评分项，适合先熟悉操作 |
| `checkSFC` 直接打开统计图，不用场景 | 命令短，但每条都要勾一次 On；两种写法见 [6.5 节第 4 步](06-viewers.md#第-4-步在标准皮层上看统计图) |
| 名单多了 `run`、`fsrecon_dir` 等几列 | 数据有多个 run、重建目录另外命名时怎样写 |
| 常量多了 `ccs_dir`、`sfc_dir`、`surfmodalL`、`surfmodalR` | [第 6 章](06-viewers.md)里其他命令用到的路径 |

## 10.11 换成自己的数据

| 要改的 | 怎样改 |
| --- | --- |
| 常量 | 换成自己的目录和程序路径 |
| 名单 | 按 BIDS 存放的，用同一个模板；有多次访视或几个 run 时，它会写进 `easyqcid`，保证不重复。其他结构自己写几行代码 |
| 模块的命令 | 路径中不同的部分。先在终端里对一条试通，再换成占位符 |
| wb_view 的场景 | 用自己的一名被试重新做模板（[6.5 节](06-viewers.md#65-connectome-workbenchwb_view)） |
| 评分标准 | 正式开始前，先用 20 条左右试评、讨论，定下来以后不再改 |
| 最终规则 | 公式里的列名和阈值 |

模块可以从 `demo` 或配好的 `ISYB` 导出，再导入自己的项目（[5.10 节](05-modules.md#510-保存和复用)），不必重新配置。
