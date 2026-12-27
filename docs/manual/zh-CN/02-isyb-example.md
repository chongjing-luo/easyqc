# 2 应用示例：ISYB 数据集

本章以 ISYB 数据集中五名被试的 T1 加权像和静息态功能像为例，逐步说明如何用 EasyQC 完成三项质控任务：结构像的头动、颅骨剥离与皮层重建，结构-功能配准，以及种子点功能连接。各节按质控的实际次序排列：准备数据与软件，新建项目并导入条目，依次配置三个模块并评分，最后整理和导出结果。

文中引号内为界面文字，等宽字体为需要填写的内容、字段名和命令。操作按 Linux 编写；macOS 和 Windows 的不同之处见 [2.8 节](#28-在-macos-和-windows-上运行)。

## 2.1 示例设计

三项任务对应数据处理的先后阶段（表 2.1）。功能像的配准和皮层投影以结构像的处理结果为基础，因此先检查结构像，再检查功能像。头动、颅骨剥离与皮层重建的检查对象是同一批结构像，因此合为一个模块，分设三个评分项。

**表 2.1　三项质控任务**

| 模块 | 检查内容 | 条目 | 评分项 | 外部程序 |
|---|---|---|---|---|
| `anatprep` | 头动、颅骨剥离、皮层重建 | 5 个结构像 | `headmotion`、`skullstrip`、`fsrecon` | MRIcroGL、Freeview |
| `coregistrationHCP` | 结构-功能配准 | 5 个功能像 | `coregistrationHCP` | Connectome Workbench |
| `checkSFC` | 种子点功能连接 | 5 个功能像 | `quality` | Connectome Workbench |

五个评分项均采用 0–3 分，各级的具体标准见表 2.2。若功能像的两项评分和同一被试结构像的三项评分均不低于 2 分，则判该功能像合格。评分标准和合格条件应在评分开始之前确定。

**表 2.2　评分标准**

| 评分项 | 0：完全失败 | 1：严重缺陷 | 2：中度缺陷 | 3：没有缺陷，或可以忽略 |
|---|---|---|---|---|
| 头动（`headmotion`） | 大部分组织边界难以辨认 | 波纹和模糊严重，部分组织边界不清 | 波纹明显，个别边界略模糊 | 没有波纹和模糊，或只有轻微波纹；组织边界清楚 |
| 颅骨剥离（`skullstrip`） | 大部分脑组织缺失或大部分颅骨残留；或头动严重，无法判断 | 掩膜切入脑组织超过 3 mm，深入白质；或残留的非脑组织影响软膜面 | 掩膜切入约 2 mm；或残留少量非脑组织，不影响皮层 | 掩膜与脑边界吻合，或切入小于 1 mm |
| 皮层重建（`fsrecon`） | 重建失败：大半个脑叶或全脑的脑回缺失，偏差超过 1 cm | 单个脑区严重缺失，或全脑缺损较多，偏差 3 mm–1 cm | 个别脑区缺损较多、全脑断裂较多，或有大块附着物，偏差约 3 mm | 没有错误，或只有少量断裂、小块附着物或局部分区错误，偏差不超过 2 mm |
| 结构-功能配准（`coregistrationHCP`） | 轮廓与功能像整体错位 | 偏离超过 3 mm | 偏离 2–3 mm；局部可以超过 3 mm，整体不超过 | 没有偏离，或偏离约 1 mm |
| 种子点功能连接（`quality`） | 看不到网络结构，细碎的斑块布满皮层 | 网络勉强可见，碎片明显，或大范围正相关 | 网络可以辨认，局部中断 | 网络清楚、连续，正、负相关区域成片 |

0 分的条目无法使用；1 分的条目应当干预后再评；2 分的条目谨慎使用。同一条目有几种问题时，取最低的分数。上述标准根据本实验室的质控经验制定，只适用于本例中的健康成年人；样本或研究目的不同时，应重新制定（[5.4 节](05-modules.md#评分标准)）。

## 2.2 数据与软件

### 示例数据

示例数据包括五名被试（`001`–`005`），每人一幅 T1 加权像和一次静息态功能像扫描。T1 加权像已去除面部特征，被试已重新编号。图像用 Connectome Computation System（CCS）预处理，并计算了四个种子点的全皮层功能连接；种子点分别位于左、右半球动作模式网络的背侧前扣带皮层和默认网络的楔前叶。各文件夹的内容见表 2.3。

**表 2.3　示例数据的文件夹**

| 文件夹 | 内容 | 本章用途 |
|---|---|---|
| `BIDS` | 按 Brain Imaging Data Structure（BIDS）存放的原始图像 | 生成质控总名单；头动 |
| `SUBJECTS_DIR` | FreeSurfer 重建结果 | 颅骨剥离与皮层重建 |
| `CCS_DIR` | CCS 的中间结果 | 不直接使用 |
| `HCP_DIR` | MNI152 空间的皮层表面和功能像，以及场景文件模板 | 结构-功能配准 |
| `SFC` | 种子点功能连接图 | 种子点功能连接 |
| `surfmodels` | 充气的标准皮层表面 | 种子点功能连接 |
| `easyqc_ISYB_linux`、`easyqc_ISYB_mac`、`easyqc_ISYB_windows` | 为三个操作系统配好的 EasyQC 项目 | 对照 |
| `scripts` | 图像处理代码 | 不直接使用 |

其余文件夹（`easyqc_viewers_…` 和 `viewer_examples`）供[第 6 章](06-viewers.md)使用，其中的项目将该章的每条命令配置为一个模块。

### 下载

从[下载页](https://github.com/chongjing-luo/easyqc-isyb/releases/latest)获取 `EasyQC-ISYB.zip`（约 870 MB，解压后约 1 GB），解压得到 `ISYB` 文件夹。也可以在终端中下载并校验；下载中断后重新运行，将从中断处继续：

```bash
cd /data
curl -L -C - -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip
curl -L -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip.sha256
sha256sum --check EasyQC-ISYB.zip.sha256    # 显示 OK 表示文件完整；macOS 用 shasum -a 256 -c
unzip EasyQC-ISYB.zip                       # 得到 /data/ISYB
```

本章假设数据位于 `/data/ISYB`。示例数据单独编号，与 EasyQC 的版本无关；本手册对应 1.1.0 及以后的版本，1.0.0 版只附有 Linux 的项目。在论文中使用这份数据时，请注明版本。

### 软件

除 EasyQC（1.5.0 或以后的版本，[安装方法](10-install.md#102-安装-easyqc)）外，本章使用三个外部程序：

- MRIcroGL，显示原始 T1 加权像（[6.3 节](06-viewers.md#63-mricrogl)）；
- Freeview，随 FreeSurfer 安装，叠加显示脑掩膜和皮层表面（[6.2 节](06-viewers.md#62-freeview)）；
- Connectome Workbench 的 `wb_view`，显示配准结果和功能连接图（[6.5 节](06-viewers.md#65-connectome-workbenchwb_view)）。

开始之前，应先在终端中确认 `freeview` 和 `wb_view` 能够打开图像。未安装某一程序时，对应的图像无法显示，但其余步骤仍可完成。

### 配好的项目

数据中附有按本章设置配好的项目。在“项目管理”页点击“导入项目”，选择与操作系统对应的文件夹（如 `easyqc_ISYB_linux`），再点击“打开项目”，即可直接启动各模块，或在逐步操作时对照设置。项目与数据位于同一文件夹，数据路径无需修改，通常只需将 `mricrogl_dir` 改为本机 MRIcroGL 的路径。

配好的项目另有一个只打开 T1 加权像的模块 `anatomy`，用于介绍模块配置（[第 5 章](05-modules.md)）。Linux 项目中的部分条目附有 `rater1` 的示例评分；评分之前，应先将模块的“质控员”改为自己的代号。

### 来源与引用

| 内容 | 来源 | 使用条件 |
|---|---|---|
| 影像和处理结果 | [ISYB 数据集](https://doi.org/10.11922/sciencedb.00740)中的五名被试 | 遵守 ISYB 的使用条款，并引用下列论文 |
| `surfmodels` | 人类连接组计划（HCP）S1200 平均皮层表面 | 遵守 HCP 开放数据条款，并在论文中致谢 HCP |
| `viewer_examples/tracts` | [HCP1065 图谱](https://doi.org/10.1038/s41467-022-32595-4)的纤维束，格式经过转换 | CC BY-SA 4.0：注明来源，以相同方式共享 |
| `scripts` | 部分取自 [CCS](https://github.com/zuoxinian/CCS)，有修改 | GPL 第 2 版 |

> Gao, P., Dong, H.-M., Liu, S.-M., et al. (2022). A Chinese multi-modal neuroimaging data release for increasing diversity of human brain mapping. *Scientific Data*, 9, 286. https://doi.org/10.1038/s41597-022-01413-3

使用者不得尝试识别被试的身份。条款全文见数据中的 [DATA_TERMS.md](https://github.com/chongjing-luo/easyqc-isyb/blob/main/DATA_TERMS.md)。

## 2.3 项目创建与数据准备

### 新建项目

在“项目管理”页点击“新建项目”，名称填写 `demo`，位置选择 `/data/ISYB`。EasyQC 在该处建立项目文件夹 `easyqc_demo`，用于保存质控总名单、项目常量、模块配置和评分记录。

### 设置项目常量

项目常量是整个项目共用的路径和参数。在“常量设置”页逐一添加表 2.4 中的常量。

**表 2.4　项目常量**

| 常量名 | 值 | 内容 |
|---|---|---|
| `data_dir` | `{project_dir}/..` | 示例数据的根目录 |
| `bids_dir` | `${data_dir}/BIDS` | 原始图像 |
| `ccs_dir` | `${data_dir}/CCS_DIR` | CCS 的中间结果 |
| `subjects_dir` | `${data_dir}/SUBJECTS_DIR` | FreeSurfer 重建结果 |
| `hcp_dir` | `${data_dir}/HCP_DIR` | MNI152 空间的皮层表面和功能像 |
| `sfc_dir` | `${data_dir}/SFC` | 种子点功能连接图 |
| `TEMPLATE_SCENE` | `${data_dir}/HCP_DIR/001/MNINonLinear/Results/rest/template.scene` | Connectome Workbench 的场景文件模板 |
| `surfmodalL` | `${data_dir}/surfmodels/S1200.L.inflated_MSMAll.32k_fs_LR.surf.gii` | 左半球充气标准表面 |
| `surfmodalR` | `${data_dir}/surfmodels/S1200.R.inflated_MSMAll.32k_fs_LR.surf.gii` | 右半球充气标准表面 |
| `mricrogl_dir` | `/opt/MRIcroGL/MRIcroGL` | MRIcroGL 程序的完整路径，按本机填写 |

`project_dir` 由 EasyQC 提供，为项目文件夹的路径；本例的项目位于数据文件夹中，其上一级即数据的根目录。其他数据路径均以 `data_dir` 开头，因此数据移动后只需修改这一个常量。添加完成后，“实际值”一栏显示展开后的路径（图 2.1），应与数据的实际位置一致。

![常量设置页](images/isyb-constants.png)

**图 2.1　项目常量。** “值”为用户填写的内容，可以引用其他常量；“实际值”为展开后的路径。

### 导入质控条目

本例由 BIDS 目录生成质控总名单，每名被试一个结构像条目和一个功能像条目。

1. 在“质控名单导入”页，来源选择“代码生成”，点击“模板 › 内置 › ReadFromBIDS”，载入内置的 Python 代码模板。该代码读取常量 `bids_dir` 指向的目录。
2. 点击“读取并预览”。预览中有 10 个条目，字段包括条目编号 `easyqcid`、被试编号 `sub`、模态 `mod`、任务名 `task`，以及图像的位置 `path2file` 和 `filename`。
3. 处理后的结构像和功能像分别位于名为 `anat` 和 `rest` 的文件夹中，后续命令需要用到这一名称。在预览窗口点击“新增列”，名称填写 `moddir`，选择“高级公式”，填入下面的公式，点击“生成列”。结构像条目得到 `anat`，功能像条目得到 `rest`。

   ```text
   IF([mod] = "func", [task], "anat")
   ```

4. 关闭预览窗口，点击“写入质控总名单”并确认。“质控总名单”页随即显示这 10 个条目（图 2.2）。

![质控总名单，10 个条目](images/isyb-list.png)

**图 2.2　质控总名单。** 每行为一个质控条目，每列为一个字段。

详见：[常量](03-projects-constants.md#34-常量)、[用代码生成名单](04-lists.md#43-用代码生成名单)、[写入质控总名单](04-lists.md#45-写入质控总名单)、[新增列](04-lists.md#47-新增列)。

## 2.4 头动、颅骨剥离与皮层重建

### 模块设置

1. 在“质控模块”页点击“新建模块”，按表 2.5 填写名称、显示标签、质控员、评分项和标签，点击“保存模块”。
2. 点击“设置筛选”，填写筛选条件并点击“应用”。“质控名单”一栏显示已筛选出 5 个条目。

**表 2.5　模块 `anatprep` 的设置**

| 设置 | 内容 |
|---|---|
| 名称、显示标签 | `anatprep` |
| 质控员 | 评分者的代号，此处为 `rater1` |
| 评分项 | `headmotion`、`skullstrip`、`fsrecon`，选项均为 `0,1,2,3` |
| 标签 | `needreview`（需要复查）、`prepfailed`（预处理失败） |
| 筛选条件 | `moddir` 开头为 `anat` |

### 启动命令

该模块有两条启动命令，同时打开两个程序：MRIcroGL 显示原始 T1 加权像，用于评价头动；Freeview 将脑掩膜以及双侧半球的白质表面和软膜表面叠加在去噪后的 T1 加权像上，用于评价颅骨剥离与皮层重建。命令中的占位符在运行时替换为项目常量和当前条目的字段值；`${name}`、`{name}` 和 `$name` 三种写法等价。

1. 在“外部图像查看器”一栏点击命令组 1 的“调试”，打开调试窗口。执行方式选择“临时脚本”，语言选择 Python，“用这个程序运行”填写 `{mricrogl_dir}`，再填入命令 1：

   ```python
   import gl
   gl.windowposition(0,0,1400,1000)
   gl.loadimage("{bids_dir}/${path2file}/${filename}")
   ```

2. 窗口下方显示代入当前条目后的命令，据此核对图像的路径。点击“运行”，MRIcroGL 打开该条目的图像后，点击“应用并保存模块”。
3. 点击“添加命令组”，再点击命令组 2 的“调试”。执行方式选择“Shell 执行”，填入命令 2（图 2.3），同样在试运行后应用并保存（图 2.4）：

   ```bash
   freeview --layout 4 --viewsize 900 800 \
     -viewport axial \
     -v ${subjects_dir}/${sub}/mri/orig/001.mgz:opacity=1:grayscale=0,3500  \
      {subjects_dir}/{sub}/mri/mask.nii.gz:colormap=jet:opacity=0.3 \
     -zoom 1.5 \
     -f ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
        ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot \
        ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
        ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red:annot=${subjects_dir}/${sub}/label/rh.aparc.annot \
     --hide-3d-slices
   ```

命令 2 同时规定了显示设置：`--layout`、`-viewport` 和 `-zoom` 设定窗口的布局和视图；`grayscale=0,3500` 固定灰度范围，使各条目的明暗可以比较，取值应根据数据确定；`opacity=0.3` 使掩膜半透明；`edgecolor` 设定表面轮廓的颜色。“软件版本（可选）”一栏可以登记外部程序的版本，版本随模块和评分记录保存。

![调试窗口中的命令 2](images/isyb-debug.png)

**图 2.3　调试窗口。** 自上而下为条目及其字段值和项目常量、启动命令、软件版本，以及代入条目 `001_anat01` 后的命令。

![配置完成的 anatprep 模块](images/isyb-module.png)

**图 2.4　配置完成的模块 `anatprep`。** 左侧为模块列表，右侧自上而下为名称和质控员、质控名单的筛选、评分项、标签和两条启动命令。

### 评分

点击 `anatprep` 一行的“启动质控”。EasyQC 打开质控窗口，并在 MRIcroGL 和 Freeview 中显示第一个条目（图 2.5）。评分者浏览各方向的切片，对照表 2.2 逐项评分：

- **头动**（MRIcroGL）：组织边界是否清晰，有无头动造成的波纹或模糊。
- **颅骨剥离**（Freeview，半透明的掩膜）：掩膜是否与脑边界吻合，有无遗漏的脑组织或残留的脑外组织。
- **皮层重建**（Freeview，轮廓线）：白质表面和软膜表面是否分别与灰质的内、外边界吻合，沟回是否光滑、连续，有无异常突起。

需要复查的条目勾选标签 `needreview`，并在备注中写明异常的位置或评分的理由。点击“保存并下一个”后，EasyQC 保存评分记录，关闭两个程序，并打开下一个条目；也可以返回上一个条目，或双击队列中的任一条目。五个条目评完后，关闭质控窗口。

![质控窗口、MRIcroGL 和 Freeview](images/view-both.png)

**图 2.5　模块 `anatprep` 的质控窗口与外部程序。** 左：质控窗口，自上而下为质控队列、评分项、标签和备注。中：MRIcroGL 显示原始 T1 加权像。右：Freeview 在去噪后的 T1 加权像上叠加脑掩膜（半透明红色）、白质表面（红色轮廓）和软膜表面。图中为较新版本的 Freeview，软膜表面的轮廓按脑区着色，掩膜以外显示为半透明蓝色；在 Freeview 6.0 中，软膜表面为黄色轮廓，掩膜以外不着色。图中的评分为演示而设，不代表图像质量。

详见：[评分项的写法](05-modules.md#评分项)、[筛选条目](05-modules.md#53-检查哪些条目)、[四种执行方式](05-modules.md#56-四种执行方式)、[调试窗口](05-modules.md#58-调试窗口)、[图像打不开时](06-viewers.md#611-打不开时先查什么)、[质控窗口和快捷键](07-run-qc.md#72-质控窗口)、[多名评分者](07-run-qc.md#77-几个人一起评)。

## 2.5 结构-功能配准

### 模块设置

新建模块 `coregistrationHCP`，按表 2.6 填写，保存后设置筛选条件。

**表 2.6　模块 `coregistrationHCP` 的设置**

| 设置 | 内容 |
|---|---|
| 名称、显示标签 | `coregistrationHCP` |
| 质控员 | `rater1` |
| 评分项 | `coregistrationHCP`，选项为 `0,1,2,3` |
| 标签 | `needreview`、`prepfailed` |
| 筛选条件 | `mod` 等于 `func` |

### 启动命令

该模块利用 Connectome Workbench 的场景文件，使各条目以相同的视图显示。场景文件记录所打开的文件和显示设置。示例数据中的 `template.scene` 用被试 `001` 的数据制作：将双侧半球的白质表面和软膜表面叠加在功能像上，调整视图后保存。打开其他条目时，启动命令将模板中的被试编号和文件夹名替换为当前条目的字段值，存为新的场景文件 `hcp_qc.scene`，再用 `wb_view` 打开。

执行方式选择“Shell 执行”，填入以下命令，试运行后应用并保存：

```bash
TEMP_SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"; sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$TEMP_SCENE" &&
  wb_view -scene-load-hd "$TEMP_SCENE" 1
```

新的场景文件写入功能像所在的文件夹，因此该文件夹须有写入权限。场景文件按相对位置查找图像，新文件与模板应处于相同的目录层级。

### 评分

启动模块 `coregistrationHCP`。评分者浏览三个正交平面上的切片，查看表面轮廓是否与功能像吻合，有无整体偏移或局部错位（图 2.6），并按表 2.2 评分。

![功能像上的白质表面和软膜表面](../images/view-wbview-3.png)

**图 2.6　结构-功能配准。** Connectome Workbench 将白质表面（绿色轮廓）和软膜表面（蓝色轮廓）叠加在 MNI152 模板空间的功能像上。

详见：[制作场景文件模板](06-viewers.md#第-3-步调好一次每条自动套用)、[用 Freeview 检查配准](06-viewers.md#检查功能像到结构像的配准)。

## 2.6 种子点功能连接

### 模块设置

模块 `checkSFC` 与 `coregistrationHCP` 检查相同的条目，可以由后者复制得到：选中 `coregistrationHCP`，将名称和显示标签改为 `checkSFC`，评分项改为 `quality`，标签只保留 `needreview`，点击“另存为新模块”。筛选条件随之复制。

**表 2.7　模块 `checkSFC` 的设置**

| 设置 | 内容 |
|---|---|
| 名称、显示标签 | `checkSFC` |
| 质控员 | `rater1` |
| 评分项 | `quality`，选项为 `0,1,2,3` |
| 标签 | `needreview` |
| 筛选条件 | `mod` 等于 `func` |

### 启动命令

Connectome Workbench 打开两个充气的标准皮层表面和当前条目的功能连接文件。标准皮层表面为各条目共用，由项目常量给出；功能连接文件的位置由 `easyqcid` 确定。执行方式选择“Shell 执行”，将原有命令替换为：

```bash
wb_view -no-recent-files-dialog $surfmodalL $surfmodalR $sfc_dir/$easyqcid/wholemaps.dscalar.nii
```

### 评分

启动模块 `checkSFC`。程序打开时，皮层表面为灰色；在窗口下方的 Overlay ToolBox 中勾选第一行的 On，显示功能连接图。文件中有四幅图，分别对应左、右半球动作模式网络和默认网络的种子点，在同一行的 Map 栏切换。评分者依次查看四幅图是否呈现连贯的大尺度网络，有无零散的斑块或大范围的正相关（图 2.7），并给出一个综合评分。

![皮层表面上的功能连接图](../images/view-wbview-4.png)

**图 2.7　种子点功能连接。** Connectome Workbench 在充气的标准皮层表面上显示一名被试的功能连接图，种子点位于左半球的动作模式网络。

详见：[在标准皮层上显示统计图](06-viewers.md#第-4-步在标准皮层上看统计图)、[保存和复用模块](05-modules.md#510-保存和复用)。

## 2.7 结果整理与导出

三个模块评分完成后，“质控结果”页以宽表列出全部条目，每行一个条目，各模块的评分排在不同的列中。

### 关联结构像的评分

功能像是否合格，还取决于同一被试结构像的质量，而结构像的评分属于另一个条目。结果关联按被试编号将结构像条目的三项评分带到功能像条目，作为其新字段。在“质控结果”页点击“结果关联”，再点击“添加规则”，按表 2.8 填写（图 2.8）。窗口显示“目标组 5 行中 5 行对上来源组”后，点击“应用”。

**表 2.8　结果关联的设置**

| 设置 | 内容 |
|---|---|
| 关联名称 | `anat` |
| 来源筛选 | `mod` 等于 `anat` |
| 目标筛选 | `mod` 等于 `func` |
| 对接变量 | `sub` = `sub` |
| 带到目标行的列 | `anatprep.rater1.score1` 命名为 `headmotion`，`anatprep.rater1.score2` 命名为 `skullstrip`，`anatprep.rater1.score3` 命名为 `fsrecon` |

![结果关联窗口](images/association.png)

**图 2.8　结果关联。** 按被试编号 `sub`，将结构像条目的三项评分带到对应的功能像条目。

### 标记合格的功能像

点击“新增列”，选择“Python”，填入以下代码，点击“运行”，再点击“加到结果表”：

```python
cols = ["headmotion", "skullstrip", "fsrecon",
        "coregistrationHCP.rater1.score1", "checkSFC.rater1.score1"]
scores = df[cols].apply(pd.to_numeric, errors="coerce")
done = (df["mod"] == "func") & scores.notna().all(axis=1)
df["passQC"] = (scores >= 2).all(axis=1).where(done)
```

新字段 `passQC` 标记功能像条目是否合格：五项评分均不低于 2 分时为 `True`；任一项低于 2 分时为 `False`；评分不全时为空（图 2.9）。代码中的 `rater1` 应与模块中填写的质控员一致。评分修改后，表格上方提示该列尚未更新，点击“重新运行”即可。

![宽表与 passQC](images/isyb-results.png)

**图 2.9　宽表格式的结果表。** 筛选为功能像条目，并选择显示的列。`headmotion`、`skullstrip` 和 `fsrecon` 来自结构像条目，`passQC` 由五项评分计算。图中的评分为演示而设，不代表图像质量。

### 导出

点击“导出…”，将结果表保存为 CSV 文件，用于后续分析。文件包含当前显示的行和列；需要整张表时，应先清除筛选条件。

名单的来源、模块的修改和 `passQC` 的计算代码均由工作日志自动记录，可供撰写论文的方法部分时核对。

详见：[结果关联](08-results.md#85-结果关联在一行里用到另一行的数据)、[用公式代替代码](08-results.md#带过来的列用在哪里)、[比较评分者](08-results.md#84-比较几个评分人)、[导出](08-results.md#86-导出)、[工作日志](09-mechanisms.md#94-工作日志记录做过什么怎么做的)。

## 2.8 在 macOS 和 Windows 上运行

三个操作系统使用相同的项目设置、评分标准和结果处理方法，只有程序的位置和部分启动命令不同。

**macOS。** 启动命令与 Linux 相同。常量 `mricrogl_dir` 填写应用内部的程序，例如 `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL`。

**Windows。** FreeSurfer 不提供 Windows 安装包，因此 Freeview 在 Windows 的 Linux 子系统（WSL）中运行（[安装方法](06-viewers.md#在-windows-上准备-wsl)）。除表 2.4 外，还需要两个常量：`wb_view` 为 Connectome Workbench 程序的完整路径，例如 `C:/workbench/bin_windows64/wb_view.exe`；`wsl_data_dir` 为示例数据在 WSL 中的路径，例如 `C:/ISYB` 对应 `/mnt/c/ISYB`。`anatprep` 的命令 1 不变，其余三条命令如下。

`anatprep` 的命令 2，执行方式为“直接执行”：

```text
wsl.exe -- bash -lic "freeview --layout 4 --viewsize 900 800 -viewport axial -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:opacity=1:grayscale=0,3500 ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz:colormap=jet:opacity=0.3 -zoom 1.5 -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot --hide-3d-slices"
```

`coregistrationHCP` 的命令，执行方式为“批处理（cmd）”，其中用 PowerShell 代替 `sed` 生成场景文件：

```bat
set "SCENE=${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
powershell -NoProfile -Command "[IO.File]::WriteAllText('%SCENE%', ([IO.File]::ReadAllText('${TEMPLATE_SCENE}') -creplace '001','${sub}' -creplace 'rest','${moddir}'))" && ^
"${wb_view}" -style Fusion -scene-load-hd "%SCENE%" 1
```

`checkSFC` 的命令，执行方式为“直接执行”：

```text
"${wb_view}" -style Fusion -no-recent-files-dialog "${surfmodalL}" "${surfmodalR}" "${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii"
```

## 2.9 应用于其他数据

将本例用于其他数据时，工作流不变，需要修改的内容见表 2.9。模块可以导出为 JSON 文件并导入其他项目，不必重新填写。

**表 2.9　用于其他数据时需要修改的内容**

| 内容 | 修改方法 |
|---|---|
| 项目常量 | 改为数据目录和程序的实际路径 |
| 质控总名单 | BIDS 数据仍可使用 ReadFromBIDS 模板；其他结构可以从文件夹或表格导入，或用代码生成（[4.2 节](04-lists.md#42-导入来源)） |
| 启动命令 | 修改文件路径和显示设置；先在终端中对一个条目运行成功，再将随条目变化的部分改为占位符（[5.5 节](05-modules.md#55-命令怎样写)） |
| 场景文件模板 | 用其中一名被试重新制作（[6.5 节](06-viewers.md#第-3-步调好一次每条自动套用)） |
| 评分标准 | 根据样本和研究目的制定，经少量条目试评后确定（[5.4 节](05-modules.md#评分标准)） |
| 合格条件 | 修改代码中的字段名和分数界限 |
