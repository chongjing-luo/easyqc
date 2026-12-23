# 10 完整示例：从示例数据到纳入名单

这一章用示例数据 demodata 把整个过程做一遍：从五名被试的影像和处理结果出发，检查原图、颅骨剥离、皮层重建和功能像配准，最后得到一张“哪些数据可以用”的表。每一步都写明填什么、应该看到什么、为什么这样做。换成自己的数据，步骤相同。

跟着做会得到一个叫 `demo` 的新项目。已经配好的项目 `easyqc_ISYB` 用的是同一份数据，做完可以对照（[10.9 节](#109-对照配好的项目-isyb)）。

## 10.1 示例数据里有什么

demodata 有五名被试（`001`–`005`），每人一次扫描：一个 T1 结构像、一个静息态功能像。除了原始数据，还带着三个流程的结果，所以能练习各个处理阶段的质控。

```text
/data/ISYB/
├── BIDS/                原始数据
│   └── sub-001/
│       ├── anat/sub-001_T1w.nii.gz
│       └── func/sub-001_task-rest_bold.nii.gz
├── SUBJECTS_DIR/        FreeSurfer 皮层重建
│   └── 001/
│       ├── mri/orig/001.mgz、mask.nii.gz
│       ├── surf/lh.white、lh.pial、rh.white、rh.pial
│       └── label/lh.aparc.annot、rh.aparc.annot
├── CCS_DIR/             功能像预处理
│   └── 001/rest/reg/mean_func2norm.nii.gz     配准到结构像的平均功能像
├── HCP_DIR/             标准空间的结果
│   └── 001/MNINonLinear/…
└── SFC/                 功能连接结果
    ├── 001_rest01/wholemaps.dscalar.nii
    └── sfc_isyb.csv     每个功能像一行的指标，其中 fd_mean 是平均头动
```

下面假设数据放在 `/data/ISYB`。放在别处时，项目也建在那里，其余不用改。

需要的软件：Freeview（FreeSurfer 自带）和 MRIcroGL。先在终端里确认能打开一张图：

```bash
freeview -v /data/ISYB/BIDS/sub-001/anat/sub-001_T1w.nii.gz
```

没有装 FreeSurfer 时，照样可以做完全部步骤，只是看不到图：图像打不开不影响评分。

## 10.2 先想清楚：查什么、按什么顺序

数据处理是一环扣一环的，质控也要按同样的顺序，前一步不合格的，后一步不用看：

| 顺序 | 模块               | 看什么                        | 检查哪些条目               | 不合格意味着                 |
| ---- | ------------------ | ----------------------------- | -------------------------- | ---------------------------- |
| 1    | `anatomy`        | T1 原图：头动、伪影、覆盖范围 | 5 个结构像                 | 后面的结果都不可靠           |
| 2    | `skullstrip`     | 脑掩膜有没有缺脑、残留颅骨    | 5 个结构像                 | 皮层重建可能出错             |
| 3    | `reconstruction` | 白质面和软膜面贴不贴合        | 5 个结构像                 | 不能做皮层分析               |
| 4    | `coregistration` | 功能像和结构像对没对上        | **重建合格**的功能像 | 功能像的信号对不到正确的位置 |

一项检查一个模块，是因为它们要用不同的软件、不同的视图，合格标准也不同。

名单的一行代表一次扫描，所以共 10 行：每人一行结构像、一行功能像。

## 10.3 建项目、设常量

1. “项目管理”页点“新建项目”，名称 `demo`，位置选 `/data/ISYB`。
2. 到“常量设置”页，逐个添加：
   | 常量名           | 值                          | 用在哪里                              |
   | ---------------- | --------------------------- | ------------------------------------- |
   | `data_dir`     | `{project_dir}/..`        | 数据的根目录，后面三个从它写起        |
   | `bids_dir`     | `{data_dir}/BIDS`         | 生成名单、看原图                      |
   | `subjects_dir` | `{data_dir}/SUBJECTS_DIR` | 颅骨剥离、皮层重建、配准              |
   | `ccs_dir`      | `{data_dir}/CCS_DIR`      | 配准                                  |
   | `mricrogl_dir` | `/opt/MRIcroGL/MRIcroGL`  | MRIcroGL 程序的完整路径，填你电脑上的 |

`{project_dir}` 代表项目所在的文件夹 `/data/ISYB/easyqc_demo`，它的上一级就是数据目录。“实际值”一栏应当显示 `/data/ISYB/BIDS` 等。数据不和项目放在一起时，`data_dir` 直接填完整路径。

命令里只写常量名。以后数据搬家，只改 `data_dir`（[3.4 节](03-projects-constants.md)）。

## 10.4 生成名单

### 从文件名生成 10 行

到“质控名单导入”页，来源选“代码生成”，语言选 Python，粘贴：

```python
root = Path(const["bids_dir"])
kinds = {"T1w": ("anat", "anat"), "bold": ("func", "rest")}
rows = []
for nii in sorted(root.glob("sub-*/*/*.nii.gz")):
    sub = nii.name.split("_")[0].replace("sub-", "")       # 001
    mod, moddir = kinds[nii.name.split("_")[-1].split(".")[0]]
    rows.append({
        "easyqcid": f"{sub}_{moddir}01",
        "subses": sub,
        "mod": mod,
        "moddir": moddir,
        "run": "01",
        "fsrecon_dir": sub if mod == "anat" else None,
        "bids_path": nii.relative_to(root).as_posix(),
    })
df = pd.DataFrame(rows)
print(len(df), "rows")
```

点“读取并预览”（Ctrl+Enter）。运行输出是 `10 rows`，弹出的预览窗口里是这张表：

| easyqcid   | subses | mod  | moddir | run | fsrecon_dir | bids_path                                  |
| ---------- | ------ | ---- | ------ | --- | ----------- | ------------------------------------------ |
| 001_anat01 | 001    | anat | anat   | 01  | 001         | sub-001/anat/sub-001_T1w.nii.gz            |
| 001_rest01 | 001    | func | rest   | 01  |             | sub-001/func/sub-001_task-rest_bold.nii.gz |
| 002_anat01 | 002    | anat | anat   | 01  | 002         | sub-002/anat/sub-002_T1w.nii.gz            |

![用代码生成名单](images/example-list.png)

只需要文件名里的字段时，可以直接用内置模板 `ReadFromBIDS`（[4.3 节](04-lists.md)），不用写代码。这里多要 `subses`、`moddir`、`fsrecon_dir` 几列，所以自己写。

每一列都有用处：`easyqcid` 是编号；`mod` 用来筛选；`subses`、`moddir`、`bids_path` 用来拼路径；`fsrecon_dir` 只有结构像才有，10.6 节会把它带给功能像。

关掉预览窗口，点“写入质控总名单”，确认。

### 把头动指标并进来

头动不用人看，流程已经算好了。把它作为一列并进名单，以后可以用来筛选和做决定：

1. 来源选“文件”，选 `/data/ISYB/SFC/sfc_isyb.csv`，点“读取并预览”。表里 5 行 20 列，每个功能像一行。看一眼就可以关掉预览窗口。
2. “写入方式”保持“合并列”。
3. 匹配列设成 `easyqcid = rest`：这张表里，编号写在 `rest` 列。
4. 点“写入的列”，先点“全不选”，再只勾选 `fd_mean`。
5. 下方显示“匹配 5　新条目 0”，说明 5 个功能像都对上了。点“写入质控总名单”。

![按 easyqcid = rest 合并 fd_mean](images/example-merge.png)

到“质控总名单”页看结果：多了 `fd_mean` 一列，功能像有值（0.063–0.115），结构像为空。

## 10.5 配置并评三个结构像模块

### anatomy：T1 原图

“质控模块”页点“新建模块”：

| 设置           | 填什么                               |
| -------------- | ------------------------------------ |
| 名称、显示标签 | `anatomy`、`T1 原图`             |
| 质控员         | 你的代号，这里用 `rater1`          |
| 筛选           | `mod` 等于 `anat`                |
| 评分项         | `Quality`，选项 `Poor,Fair,Good` |
| 标签           | `Motion`、`Artifact`             |

在命令组一行点“调试”，输入命令：

```text
freeview -v "${bids_dir}/${bids_path}"
```

“展开结果”里应该是 `freeview -v "/data/ISYB/BIDS/sub-001/anat/sub-001_T1w.nii.gz"`。点“运行”，图像打开，再点“应用并保存模块”。

然后点这一行的“启动质控”。每条看三件事：有没有一圈圈的重影（头动），有没有条纹和信号缺失，顶部和小脑有没有扫全。选 `Poor`、`Fair` 或 `Good`（也可以按 1、2、3），Ctrl+Enter 保存并打开下一条。五条评完关掉窗口。

### skullstrip：颅骨剥离

换用 MRIcroGL，把脑掩膜半透明地叠在原图上。新建模块 `skullstrip`，筛选同上，评分项 `skullstrip`，选项 `0-4`，标签 `Missing brain`、`Residual skull`。命令组的运行方式保持直接执行，命令是：

```text
SCRIPT ${mricrogl_dir}
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("${subjects_dir}/${subses}/mri/orig/001.mgz")
gl.overlayload("${subjects_dir}/${subses}/mri/mask.nii.gz")
gl.opacity(1,30)
```

`SCRIPT` 表示把下面几行交给 MRIcroGL 作为脚本运行（[6.3 节](06-viewers.md)）。看掩膜有没有漏掉颞极、额极和小脑，有没有把硬脑膜、眼球算进去。0–4 分的含义见 [5.4 节](05-modules.md)。

### reconstruction：皮层重建

新建模块 `reconstruction`，筛选同上，两个评分项 `white`、`pial`（白质面、软膜面），选项都是 `0-4`，标签 `Needs edit`。命令较长，运行方式改成“Shell 执行”，这样可以用 `\` 换行：

```bash
freeview -layout 4 -viewsize 900 800 -viewport coronal -zoom 1.5 \
  -v "${subjects_dir}/${subses}/mri/orig/001.mgz" \
  -f "${subjects_dir}/${subses}/surf/lh.white:edgecolor=yellow" \
     "${subjects_dir}/${subses}/surf/rh.white:edgecolor=yellow" \
     "${subjects_dir}/${subses}/surf/lh.pial:edgecolor=red" \
     "${subjects_dir}/${subses}/surf/rh.pial:edgecolor=red"
```

黄线是白质面，应贴着灰白质交界；红线是软膜面，应贴着脑脊液边界。发现问题时在备注里写清楚位置，例如“左侧颞极皮层缺失”，以后修正时用得上。

为了看到后面的效果，练习时至少给一条打低分。下面的结果假设 `003_anat01` 的两项都打了 1 分。

## 10.6 让配准模块只看重建合格的

配准模块检查功能像，但命令要用到结构像的重建目录，筛选要用到结构像的评分，而这两样都在**另一行**上。“结果关联”把它们带过来（原理和全部规则见 [8.5 节](08-results.md#85-结果关联在一行里用到另一行的数据)）。

在“质控总名单”页点“结果关联”，“添加规则”：

| 设置           | 填什么                                                                                                |
| -------------- | ----------------------------------------------------------------------------------------------------- |
| 名称           | `anat`                                                                                              |
| 来源筛选       | `mod` 等于 `anat`                                                                                 |
| 目标筛选       | `mod` 等于 `func`                                                                                 |
| 对接变量       | `subses = subses`                                                                                   |
| 带到目标行的列 | `reconstruction.rater1.score1`，新列名 `anat_white`；`fsrecon_dir`，新列名 `anat_fsrecon_dir` |

对接变量下面显示目标组 5 行都对上来源组，点“应用”。现在 `003_rest01` 这一行的 `anat_white` 是 1，其余功能像是 3 或 4。以后重评结构像，这里会跟着变。

新建模块 `coregistration`，评分项 `coregistration`，选项 `0-4`，标签 `Signal dropout`，筛选设两个条件，“满足全部”：

- `mod` 等于 `func`
- `anat_white` 属于 `2`、`3`、`4`

命令（Shell 执行）：

```bash
freeview -layout 4 -viewsize 900 800 -viewport axial -zoom 1.5 \
  -v "${subjects_dir}/${anat_fsrecon_dir}/mri/orig/001.mgz" \
     "${ccs_dir}/${subses}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6" \
  -f "${subjects_dir}/${anat_fsrecon_dir}/surf/lh.white:edgecolor=yellow" \
     "${subjects_dir}/${anat_fsrecon_dir}/surf/rh.white:edgecolor=yellow"
```

`-viewport axial` 让每一条都从轴位开始，`opacity=0.6` 让功能像半透明、能看到下面的结构像。

启动质控，队列里是 **4 条而不是 5 条**：`003_rest01` 因为皮层重建不合格，没有进来。看脑室和皮层轮廓是否吻合；整体平移或旋转说明配准失败，额叶底部的信号缺失不算。

![四个模块，配准模块的筛选用到了结构像的评分](images/example-modules.png)

## 10.7 几个人评、检查一致性

一个人评完，再请另一个人评一部分，才知道标准是否可靠。

1. 在 `reconstruction` 模块里点“另存为新模块”，名称 `reconstruction_r2`，质控员 `rater2`。
2. 由第二个人评这个模块。不要让他看到第一个人的分数。
3. 在“质控结果”页点“新增列”，用公式算最大分差：

   ```text
   MAX(VALUE([reconstruction.rater1.score1]), VALUE([reconstruction_r2.rater2.score1])) - MIN(VALUE([reconstruction.rater1.score1]), VALUE([reconstruction_r2.rater2.score1]))
   ```
4. 分差大于等于 2 的一起重看，把结论写进工作日志，标准有歧义的地方改清楚。

条目多时，用“新增列 › 评分者分配”把任务随机分给几个人（[7.7 节](07-run-qc.md)）。

## 10.8 得到纳入名单

到“质控结果”页，按 F5 刷新。一行一个条目，各模块的评分并排在右边。

先看有没有漏评：筛选 `mod` 等于 `anat`，再看 `anatomy.rater1.score1`、`skullstrip.rater1.score1`、`reconstruction.rater1.score1` 有没有空的。

再决定哪些功能像可以用。规则写成一个公式，比逐条决定更清楚，也能写进论文。点“新增列”，列名 `final`，选“高级公式”：

```text
IF([mod] <> "func", BLANK(), IF(VALUE(COALESCE([coregistration.rater1.score1], "0")) >= 2 AND [fd_mean] <= 0.2, "include", "exclude"))
```

意思是：功能像的配准评分在 2 以上、平均头动不超过 0.2，就纳入；没有进入配准检查的（没有评分），算不合格。阈值按你的研究来定。先点“预览结果”，再点“生成列”。

按上面的评分，结果是：

| easyqcid   | fd_mean | anat_white | coregistration.rater1.score1 | final   |
| ---------- | ------- | ---------- | ---------------------------- | ------- |
| 001_rest01 | 0.063   | 4          | 4                            | include |
| 002_rest01 | 0.097   | 3          | 3                            | include |
| 003_rest01 | 0.108   | 1          |                              | exclude |
| 004_rest01 | 0.085   | 4          | 1                            | exclude |
| 005_rest01 | 0.115   | 3          | 3                            | include |

![质控结果和最终决定](images/example-results.png)

`final` 保存的是生成时算出来的值。之后改了评分，要勾选“覆盖同名列”重新生成。

最后：

1. 筛选 `final` 不为空，用“列显示”留下需要的列，点“导出…”，得到 `demo_qc_日期.csv`；
2. 打开“工作日志”。名单怎么来的、合并了哪一列、每个模块怎样改过、`final` 用的公式，都已经自动记好，可以直接整理成论文的方法部分；
3. 复制整个 `easyqc_demo` 文件夹作为备份。

## 10.9 对照配好的项目 ISYB

用同一份数据配好的项目随数据一起发布，和数据在同一个文件夹里：

| 系统  | 导入哪个文件夹        | MRIcroGL 的路径                                               |
| ----- | --------------------- | ------------------------------------------------------------- |
| Linux | `easyqc_ISYB_linux` | `/opt/MRIcroGL/MRIcroGL`，装在别处时改常量 `mricrogl_dir` |
| macOS | `easyqc_ISYB_mac`   | `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL`        |

在“项目管理”页用“导入项目”打开就能用，数据路径从项目所在的位置算起，不用改。看图的软件要自己装；没装的，对应的模块打不开图。两个项目只有上面这一处不同，本书合称 `easyqc_ISYB`。它比 `demo` 多了几种用法，第 6 章逐个讲解：

| 想看                             | 打开哪个模块                                     |
| -------------------------------- | ------------------------------------------------ |
| 皮层按脑区上色，三项一起评       | `reconstruction`（[6.2 节](06-viewers.md)）     |
| 一条同时打开两个软件             | `AnatAll`（[6.4 节](06-viewers.md)）            |
| wb_view 用保存好的布局打开每一条 | `CoregistrationHCP2`（[6.5 节](06-viewers.md)） |
| 在标准皮层上看功能连接的结果     | `openSFC`（[6.5 节](06-viewers.md)）            |
| 不看图，只检查文件齐不齐         | `openCCS_DIR` 等三个（[6.9 节](06-viewers.md)） |

## 10.10 换成自己的数据

| 要改的     | 怎样改                                                                                                       |
| ---------- | ------------------------------------------------------------------------------------------------------------ |
| 常量       | 换成自己的目录和程序路径                                                                                     |
| 名单代码   | 改 `glob` 的模式和拆文件名的几行。有多个访视或 run 时，把 `ses`、`run` 也写进 `easyqcid`，保证不重复 |
| 模块的命令 | 路径中不同的部分。先在终端里对一条试通，再换成占位符                                                         |
| 评分标准   | 正式开始前，先用 20 条左右试评、讨论，定下来以后不再改                                                       |
| 最终规则   | 公式里的列名和阈值                                                                                           |

模块可以从 `demo` 或 `easyqc_ISYB` 导出，再导入自己的项目（[5.10 节](05-modules.md)），不必重新配置。
