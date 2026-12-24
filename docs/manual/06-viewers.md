# 6 查看器和案例

这一章讲两件事：每个软件的命令怎样写、有哪些有用的参数；以及 ISYB 的 11 个模块为什么这样配。各模块可以直接拿去改成自己的。只想抄一条命令时看 [6.12 节](#612-按软件查直接复制的命令)。

| ISYB 的模块                                           | 检查什么                       | 软件               | 执行方式   | 讲解                                  |
| ----------------------------------------------------- | ------------------------------ | ------------------ | ---------- | ------------------------------------- |
| `openCCS_DIR`、`openSUBJECT_DIR`、`openHCP_DIR` | 处理有没有跑完、文件齐不齐     | 文件管理器         | Shell      | [6.9](#69-文件夹和图片)                |
| `anatomy`                                           | T1 原图的质量                  | Freeview           | 直接执行   | [6.2](#62-freeview)                    |
| `skullstriping`                                     | 颅骨剥离                       | MRIcroGL           | 临时脚本   | [6.3](#63-mricrogl)                    |
| `reconstruction`                                    | 皮层重建                       | Freeview           | Shell      | [6.2](#62-freeview)                    |
| `coregistration_fs`                                 | 功能像到结构像的配准           | Freeview           | Shell      | [6.2](#62-freeview)                    |
| `AnatAll`                                           | 上面几项放在一起看             | MRIcroGL＋Freeview | 两个命令组 | [6.4](#64-一条同时打开两个软件)        |
| `CoregistrationHCP`                                 | 标准空间里的配准，直接打开文件 | wb_view            | Shell      | [6.5](#65-connectome-workbenchwb_view) |
| `CoregistrationHCP2`                                | 同上，用保存好的布局           | wb_view＋scene     | Shell      | [6.5](#65-connectome-workbenchwb_view) |
| `openSFC`                                           | 皮层上的统计图                 | wb_view            | Shell      | [6.5](#65-connectome-workbenchwb_view) |

## 6.1 几种启动写法

同一个软件可以有好几种启动写法。以“打开 001 的 T1 像”为例：

| 写法               | 命令                                                                  | 执行方式 | 特点                                                                  |
| ------------------ | --------------------------------------------------------------------- | -------- | --------------------------------------------------------------------- |
| 程序名             | `freeview -v ${img}`                                                | 直接执行 | 最短。靠终端里的设置找到程序（[5.7 节](05-modules.md)）                |
| 完整路径           | `/opt/workbench/bin_linux64/wb_view ${img}`                         | 直接执行 | 不靠任何设置，一定是这个版本                                          |
| 路径存成常量       | `${mricrogl_dir} ${img}`                                            | 直接执行 | 同上，换电脑只改常量。**推荐**                                  |
| 先设环境再运行     | `export FREESURFER_HOME=… && export PATH=… && freeview -v ${img}` | Shell    | 软件还需要别的变量时；给别人用时                                      |
| 环境段存成常量     | `${fs_env} && freeview -v ${img}`                                   | Shell    | 同上，几个模块共用                                                    |
| conda 环境里的程序 | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes ${img}`               | 直接执行 | 写到环境的 `bin` 里，不用激活（[6.10 节](#610-conda-环境和-docker)） |
| 容器               | `docker run --rm --init … 镜像 …`                                 | Shell    | 本机不用装这个软件（[6.10 节](#610-conda-环境和-docker)）              |
| 脚本控制           | 程序填 `${mricrogl_dir}`，框里写脚本                                | 临时脚本 | MRIcroGL 等；也可以是自己的 MATLAB、R 代码                            |
| 系统默认程序       | `xdg-open`、`open`、`explorer`                                  | 直接执行 | 文件夹、图片、网页                                                    |

写新命令的顺序：先在终端里对一条数据试通，再把路径里会变的部分换成占位符，然后在调试窗口里点“运行”。

下面的命令为了好读没有给路径加引号；路径里可能有空格时，写成 `"${subjects_dir}/${subses}/…"`，或者只给常量加：`"${subjects_dir}"/${subses}/…`。发布的 ISYB 项目用后一种写法，所以解压到带空格的文件夹里也能用。

## 6.2 Freeview

Freeview 是 FreeSurfer 自带的，擅长在切面上叠加皮层面，也能看三维。要用它，`FREESURFER_HOME` 和 `PATH` 必须设好（[5.7 节](05-modules.md)）。官方没有 Windows 版。

命令的结构是 `freeview [窗口参数] -v 体数据:选项:选项 … -f 皮层面:选项:选项 …`。**选项用冒号接在文件后面**，中间不能有空格。

### 窗口和视图

| 参数                | 作用                                                 | 例子                   |
| ------------------- | ---------------------------------------------------- | ---------------------- |
| `-layout n`       | 分格方式。1 是单格；2、3、4 是三种四格排法           | `-layout 4`          |
| `-viewport 名字`  | 主视图：`axial`、`coronal`、`sagittal`、`3d` | `-viewport axial`    |
| `-viewsize 宽 高` | 主视图的大小（像素），整个窗口跟着变                 | `-viewsize 900 800`  |
| `-zoom 倍数`      | 主视图放大多少                                       | `-zoom 1.5`          |
| `-ras x y z`      | 十字光标放在这个坐标                                 | `-ras 0 -20 10`      |
| `-slice x y z`    | 光标放在第几层（按第一个体数据）                     | `-slice 128 128 100` |
| `-cc`             | 视图以光标为中心                                     | `-ras 0 -20 10 -cc`  |
| `-hide-3d-slices` | 三维视图里不显示切面，只看皮层                       |                        |
| `-nocursor`       | 不显示十字光标                                       |                        |
| `-colorscale`     | 显示颜色条                                           |                        |

单横线和双横线都可以（`-layout`、`--layout`）。

**窗口位置**：Freeview 没有设定位置的参数。它在正常退出时记住窗口的位置和大小、以及分格方式，下次照样打开。所以想固定位置：手动打开一次，摆好，从它自己的菜单里退出。大小、分格和主视图则最好写在命令里：这些会影响你看到什么，不要依赖上次留下的状态。

### 体数据（`-v`）的选项

| 选项                     | 作用                                                                                       | 例子                        |
| ------------------------ | ------------------------------------------------------------------------------------------ | --------------------------- |
| `:opacity=`            | **不透明度，0 到 1**。叠加层设 0.3–0.6，能同时看到下面的图                          | `:opacity=0.3`            |
| `:colormap=`           | 配色：`grayscale`、`heat`、`jet`、`gecolor`、`nih`、`pet`、`lut`、`binary` | `:colormap=jet`           |
| `:grayscale=最小,最大` | 显示范围。图像太白或太黑时用（见本节末尾）                                                           | `:grayscale=0,2000`       |
| `:heatscale=小,中,大`  | 热力图的阈值                                                                               | `:heatscale=2,3,6`        |
| `:lut=`                | 分割图的颜色表                                                                             | `aseg.mgz:colormap=lut`   |
| `:outline=1`           | 标签只画轮廓                                                                               | `:colormap=lut:outline=1` |
| `:name=`               | 图层显示的名字                                                                             | `:name=功能像均值`        |
| `:visible=0`           | 先载入、但不显示，需要时自己勾选                                                           |                             |

先写的图层在下面，后写的在上面。

### 皮层面（`-f`）的选项

| 选项                                   | 作用                                                                                   | 例子                                          |
| -------------------------------------- | -------------------------------------------------------------------------------------- | --------------------------------------------- |
| `:edgecolor=`                        | **切面上轮廓线的颜色**：颜色名、`红,绿,蓝`，或 `overlay`（用叠加数据的颜色） | `:edgecolor=red`、`:edgecolor=255,200,0`  |
| `:edgethickness=`                    | 轮廓线粗细，0 为不画                                                                   | `:edgethickness=2`                          |
| `:annot=`                            | 载入分区文件，按脑区上色                                                               | `:annot=…/label/lh.aparc.annot`            |
| `:annot_outline=1`                   | 分区只画边界                                                                           |                                               |
| `:overlay=`、`:overlay_threshold=` | 在皮层上叠加统计图和它的阈值                                                           | `:overlay=lh.sig.mgh:overlay_threshold=2,5` |
| `:color=`、`:opacity=`             | 三维视图里皮层面的底色和不透明度                                                       | `:opacity=0.6`                              |
| `:curvature_method=off`              | 不显示沟回的深浅色                                                                     |                                               |

`freeview --help` 列出你这个版本的全部参数。

### 案例一：`anatomy`，只看一张图

```text
freeview -v {subjects_dir}/{subses}/mri/orig/001.mgz
```

直接执行，一个文件、不带选项。评分项只有一个（1、2、3），可以用数字键打分，适合先快速过一遍原图：有没有重影、头动条纹、信号丢失、扫描范围不够。

名单里有功能像的行，但它们的 `subses` 也能拼出同一个结构像的路径，所以会重复打开。给这个模块加筛选 `mod` 等于 `anat` 就只剩 5 条。

### 案例二：`reconstruction`，检查皮层重建

这个模块只检查 `moddir` 以 `anat` 开头的条目，评三项：头动、颅骨剥离、皮层重建。

```bash
freeview --layout 4 --viewsize 900 800 \
  -viewport axial \
  -v ${subjects_dir}/${subses}/mri/orig/001.mgz:opacity=1 \
  -zoom 1.5 \
  -f ${subjects_dir}/${subses}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${subses}/label/lh.aparc.annot \
     ${subjects_dir}/${subses}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${subses}/label/rh.aparc.annot \
     ${subjects_dir}/${subses}/surf/lh.white:edgecolor=red:annot=${subjects_dir}/${subses}/label/lh.aparc.annot \
     ${subjects_dir}/${subses}/surf/rh.white:edgecolor=red:annot=${subjects_dir}/${subses}/label/rh.aparc.annot \
  --hide-3d-slices
```

| 部分                                              | 为什么这样写                                             |
| ------------------------------------------------- | -------------------------------------------------------- |
| Shell 执行                                        | 用 `\` 把长命令分成几行                                |
| `--layout 4 --viewsize 900 800 -viewport axial` | 每一条都以同样的四格、同样的大小、轴位为主打开，前后可比 |
| `001.mgz:opacity=1`                             | 原始 T1 像放在最下面，不透明                             |
| `lh.pial:edgecolor=overlay:annot=…`            | 软膜面的轮廓按脑区上色，既看边界准不准，也看分区对不对   |
| `lh.white:edgecolor=red`                        | 白质面用红色，和软膜面一眼分开                           |
| `--hide-3d-slices`                              | 三维视图里只留皮层，方便看有没有破洞和尖刺               |

看什么：切面上红线是否贴着灰白质交界，彩色线是否贴着脑脊液边界；颞极、眶额、枕叶最容易出错。再看三维视图的表面是否平滑。

想改成更简洁的样子，例如白质面黄色、软膜面红色、线粗一点、只用一格冠状位大图：

```bash
freeview -layout 1 -viewport coronal -viewsize 1000 900 \
  -v ${subjects_dir}/${subses}/mri/brainmask.mgz \
  -f ${subjects_dir}/${subses}/surf/lh.white:edgecolor=yellow:edgethickness=2 \
     ${subjects_dir}/${subses}/surf/lh.pial:edgecolor=red:edgethickness=2 \
     ${subjects_dir}/${subses}/surf/rh.white:edgecolor=yellow:edgethickness=2 \
     ${subjects_dir}/${subses}/surf/rh.pial:edgecolor=red:edgethickness=2
```

看皮下分割，把 `aseg` 半透明叠上去：

```text
freeview -v ${subjects_dir}/${subses}/mri/brainmask.mgz ${subjects_dir}/${subses}/mri/aseg.mgz:colormap=lut:opacity=0.35
```

### 案例三：`coregistration_fs`，功能像到结构像的配准

检查 `mod` 等于 `func` 的条目：把配准到结构像空间的功能像均值图，叠在 T1 像和皮层面上。

```bash
freeview --layout 4 --viewsize 400 300 \
  -viewport axial \
  -v ${subjects_dir}/${anat_fsrecon_dir}/mri/orig/001.mgz:opacity=1:grayscale=0,2000 \
     ${subjects_dir}/${anat_fsrecon_dir}/mri/mask.nii.gz:colormap=jet:opacity=0.3 \
     ${ccs_dir}/${subses}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6 \
  -f ${subjects_dir}/${subses}/surf/lh.pial:edgecolor=overlay:annot=… \
     … \
  -zoom 1.5 \
  --hide-3d-slices
```

值得注意的几点：

- **三层图的透明度不同**：T1 像 1，掩膜 0.3，功能像 0.6。功能像盖在上面，仍能透过去看到结构。
- `grayscale=0,2000` 固定灰度窗宽，不同被试亮度不同时也容易比较。值按自己的数据定。
- **`${anat_fsrecon_dir}` 不是名单的列**，是“结果关联”从同一次扫描的结构像那一行带过来的：功能像的行里没有重建目录，结构像的行里有（[8.5 节](08-results.md#85-结果关联在一行里用到另一行的数据)）。用关联的好处是，一个被试有几次扫描、几个 run 时，每个功能像总能找到自己那次的结构像。

看什么：功能像的脑边界、脑室是否与皮层轮廓吻合。整体平移或旋转说明配准失败；额叶底部和颞极的信号丢失是功能像本身的问题，不算配准错误。

### 小提示：图像太白或太黑

体数据整片发白或发黑，多半不是图像坏了，而是**显示范围不合适**。`:grayscale=最小,最大` 决定怎样显示：不超过最小值的全黑，不低于最大值的全白，中间按比例变灰。

| 现象 | 可能的原因 | 怎样调 |
|---|---|---|
| 太白，灰质白质分不开 | 最大值设小了，大部分脑组织都超过它 | 调大最大值 |
| 太黑，几乎看不见 | 最大值设大了；没写 `grayscale` 时，图里特别亮的部分较多（脂肪、血管），软件自动定的范围偏大 | 调小最大值 |
| 发灰，背景不黑 | 最小值设小了 | 调大最小值 |
| 有的被试正常，有的太白或太黑 | 各次扫描的强度单位不同，同一组数值不能通用 | 改用百分位，见下 |

调的方法：

1. 在 Freeview 左侧选中这个体数据，拖动 `Min` 和 `Max`，到灰质、白质、脑脊液能分清为止；
2. 把这两个数写进命令，例如 `001.mgz:grayscale=0,800`，以后每条都这样打开；
3. 换两三个被试看看是否都合适。差别大时写 `:percentile=1:grayscale=2,98`，意思是从每张图自己的第 2 到第 98 百分位。

调 `grayscale` 只改变显示，不改数据。怎么调都是一边亮一边暗，或者某一块没有信号，那是图像本身的问题，要照实评分。

## 6.3 MRIcroGL

启动快，半透明叠加清楚，三个系统都有。它不需要环境变量，写完整路径即可；macOS 写到 `.app` 里面：`/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL`。

只叠一两张图时用命令行就够：

```text
${mricrogl_dir} "${t1}" "${zmap}" -cm actc -dr 2 5
```

`-cm` 是前一张图的配色，`-dr` 是显示范围。要控制窗口位置、透明度，用脚本。

### 案例：`skullstriping`，检查颅骨剥离

执行方式选“临时脚本”，语言 Python，“用这个程序运行”填 `{mricrogl_dir}`，框里写：

```python
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("{subjects_dir}/{subses}/mri/orig/001.mgz")
gl.overlayload("{subjects_dir}/{subses}/mri/mask.nii.gz")
gl.opacity(1,30)
```

EasyQC 把这几行存成临时文件，再用 MRIcroGL 运行它（[5.6 节](05-modules.md)）。

| 行                                   | 作用                                                    | 可以怎样改                                           |
| ------------------------------------ | ------------------------------------------------------- | ---------------------------------------------------- |
| `gl.windowposition(0,0,1400,1000)` | **窗口位置和大小**：左、上、宽、高                | 两块屏幕时，左边设成第一块屏幕的宽度，就开在第二块上 |
| `gl.loadimage(…)`                 | 载入底图，编号 0                                        |                                                      |
| `gl.overlayload(…)`               | 叠加一层，编号依次为 1、2……                           | 可以叠几层                                           |
| `gl.opacity(1,30)`                 | **第 1 层的不透明度为 30%**，0 全透明，100 不透明 | 看边界用 20–40                                      |

常用的还有：

| 写法                                                   | 作用                                                                 |
| ------------------------------------------------------ | -------------------------------------------------------------------- |
| `gl.colorname(1,"1red")`                             | 第 1 层的配色，名字与软件菜单 Color 中相同                           |
| `gl.minmax(0, 0, 800)`                               | 第 0 层的显示范围（窗宽）                                            |
| `gl.view(1)`、`2`、`4`、`16`、`64`           | 只看轴位、冠状、矢状、多平面、三维                                   |
| `gl.orthoviewmm(0,-20,10)`                           | 三个切面，停在这个坐标（毫米）                                       |
| `gl.mosaic("A -24 -8 8 24; 40 56 S 0 C 0")`          | 一次排出很多层：`A`、`C`、`S` 是方向，数字是毫米坐标，分号换行 |
| `gl.toolformvisible(0)`、`gl.scriptformvisible(0)` | 隐藏工具栏和脚本窗口，画面更大                                       |

例如要逐层快速扫过掩膜边界，把最后两行换成：

```python
gl.colorname(1,"1red")
gl.opacity(1,30)
gl.toolformvisible(0)
gl.mosaic("A -40 -28 -16 -4; 8 20 32 44; 56 68 80 92")
```

看什么：红色有没有漏掉脑组织（常见于颞极、额极、小脑），有没有把硬脑膜、眼球算进去。

## 6.4 一条同时打开两个软件

`AnatAll` 有两个命令组：第一组是上一节的 MRIcroGL 脚本，第二组是 `reconstruction` 的 Freeview 命令。启动时两个窗口一起打开，左边看掩膜，右边看皮层面，三个评分项一次评完。

- 两组各自运行，谁先打开都可以。需要先后顺序的命令要放在同一个 Shell 组里。
- 用 `gl.windowposition` 把 MRIcroGL 放在左半边，Freeview 记住的位置放在右半边，就不会互相遮住。
- 换条目时两个窗口都会关掉再重开（模块勾选了“重新启动前关闭由 EasyQC 管理的查看器”）。
- 评分前把质控员换成自己的代号。

## 6.5 Connectome Workbench（wb_view）

HCP 风格数据（CIFTI、GIFTI、`fs_LR` 网格）用它看。不需要环境变量，写完整路径即可。

| 参数                                          | 作用                               |
| --------------------------------------------- | ---------------------------------- |
| 直接列出文件                                  | 打开这些体数据、皮层面、CIFTI 文件 |
| `-no-recent-files-dialog`                   | 不弹出“最近打开的文件”           |
| `-window-size 宽 高`、`-window-pos 左 上` | **窗口大小和位置**           |
| `-spec-load-all 文件.spec`                  | 载入 spec 里的全部文件             |
| `-scene-load 文件 编号或名字`               | 打开场景文件里的一个场景           |
| `-scene-load-hd 文件 编号或名字`            | 同上，并隐藏场景对话框，屏幕更干净 |

颜色、透明度、图层顺序没有对应的命令行参数，要用场景来固定。

### 案例一：`CoregistrationHCP`，直接打开文件

```bash
wb_view \
${hcp_dir}/${subses}/MNINonLinear/Results/${moddir}/${moddir}.nii.gz \
${hcp_dir}/${subses}/MNINonLinear/T1w.nii.gz \
${hcp_dir}/${subses}/MNINonLinear/${subses}.L.pial.164k_fs_LR.surf.gii \
${hcp_dir}/${subses}/MNINonLinear/${subses}.R.pial.164k_fs_LR.surf.gii \
${hcp_dir}/${subses}/MNINonLinear/${subses}.L.white.164k_fs_LR.surf.gii \
${hcp_dir}/${subses}/MNINonLinear/${subses}.R.white.164k_fs_LR.surf.gii
```

文件都载入了，但每一条都要自己点到切面视图、勾选轮廓、调颜色。只看几条可以，看几十条就该用场景。

### 案例二：`CoregistrationHCP2`，保存一次布局，每条自动套用

**场景（scene）是 wb_view 自己的功能**：把当前打开了哪些文件、怎样显示，全部存进一个文本文件，以后可以原样恢复。我们为第一个条目调好一次，存成场景，打开其他条目时把里面的编号换掉。

**第一步：为 001 做模板**

1. 用案例一的模块打开 `001_rest01`。
2. 调成想要的样子：在 Montage 或 Volume 视图中选轴位、几层并排；底图选功能像；勾选左右脑的白质面和软膜面，轮廓设成不同颜色、合适的粗细；调好窗宽和窗口大小。
3. 打开场景窗口（工具栏的场记板图标，或菜单 Window › Scenes），点 New 新建场景文件，保存到**这个条目自己的结果文件夹**：

   ```text
   /data/ISYB/HCP_DIR/001/MNINonLinear/Results/rest/template.scene
   ```
4. 点 Add 添加一个场景，起个名字，再点 Save 保存文件。
5. 关掉 wb_view，在终端里检查一次能否恢复：`wb_view -scene-load-hd …/template.scene 1`。

**第二步：把模板路径设成常量**：`TEMPLATE_SCENE = {hcp_dir}/001/MNINonLinear/Results/rest/template.scene`。

**第三步：模块的命令**（Shell）

```bash
TEMP_SCENE="${hcp_dir}/${subses}/MNINonLinear/Results/${moddir}/hcp_qc.scene"; sed "s/001/${subses}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$TEMP_SCENE" &&
  wb_view -scene-load-hd "$TEMP_SCENE" 1
```

| 部分                                       | 作用                                                                |
| ------------------------------------------ | ------------------------------------------------------------------- |
| `TEMP_SCENE="…/hcp_qc.scene"`           | 这一条自己的场景文件放在哪里                                        |
| `sed "s/001/${subses}/g; …"`            | 把模板里的 `001` 全部换成当前被试，`rest` 换成当前的 run 文件夹 |
| `> "$TEMP_SCENE" &&`                     | 写成新文件，成功后才继续                                            |
| `wb_view -scene-load-hd "$TEMP_SCENE" 1` | 打开其中第 1 个场景                                                 |

打开 `003_rest01` 时，实际运行的是把 `001` 换成 `003` 后的场景，画面布局和 001 完全一样，只是数据换了。

**三个容易出错的地方**：

- **新场景必须和模板放在同样深的位置。** 场景里记的文件路径是相对的，例如 `../../001.L.white.164k_fs_LR.surf.gii`，意思是“从场景文件往上两层”。写到 `/tmp` 或别的层级，wb_view 就找不到文件。上面的写法把它放进每个被试自己的 `Results/rest/`，所以是对的。
- **被换掉的文字不能碰巧出现在别的地方。** `001` 在 ISYB 的场景里只出现在文件名中，直接替换没有问题。你的编号如果很短或很常见（`1`、`01`、`test`），把替换写得更具体，只替换文件名那一段：

  ```bash
  sed "s#001\.\([LR]\)\.#${subses}.\1.#g; s#rest\.nii#${moddir}.nii#g" "${TEMPLATE_SCENE}" > "$TEMP_SCENE"
  ```
- **结果文件夹要能写。** 数据只读时，先把模板改成绝对路径（只需一次），新场景就可以放到别处，例如 `/tmp/${easyqcid}.scene`：

  ```bash
  D=/data/ISYB/HCP_DIR/001/MNINonLinear
  sed "s#>\.\./\.\./#>$D/#g; s#>rest\.nii\.gz<#>$D/Results/rest/rest.nii.gz<#g" template.scene > template_abs.scene
  ```

模板改了以后，之后打开的条目自动用新布局，不用动模块。**分享这个模块时，要把 `template.scene` 一起给对方。**

> Windows 没有 `sed`，可以装 Git for Windows 后用它自带的 `bash -c "…"`，或者写一个小的 Python 脚本做替换。

### 案例三：`openSFC`，在标准皮层上看统计图

```bash
wb_view -no-recent-files-dialog $surfmodalL $surfmodalR $sfc_dir/$easyqcid/wholemaps.dscalar.nii
```

两个标准皮层面对所有条目都相同，所以放在常量里；统计图每条不同，路径用 `easyqcid` 拼出来，这里正好每个条目一个文件夹。这是“公用的放常量、各自的放名单”的一个例子。

## 6.6 FSLeyes

体数据、统计图、纤维都能看，命令行参数很全。FSL 6.0.6 以后 FSLeyes 装在 FSL 的 conda 环境里，写完整路径 `/usr/local/fsl/bin/fsleyes` 就能启动，不需要设 `FSLDIR`。

选项写在它作用的文件**后面**：

```text
fsleyes "${t1}" "${mask}" -cm red -a 40
```

| 参数                      | 作用                                                    | 例子                        |
| ------------------------- | ------------------------------------------------------- | --------------------------- |
| `-a`                    | 不透明度，**0 到 100**                            | `-a 40`                   |
| `-cm`                   | 配色                                                    | `-cm red-yellow`          |
| `-dr 低 高`             | 显示范围                                                | `-dr 2.3 6`               |
| `-cr 低 高`             | 超出范围的不显示                                        | `-cr 2.3 100`             |
| `-ot`                   | 这个文件当成什么：`volume`、`mask`、`label` 等    | `-ot mask`                |
| `-n`                    | 图层名字                                                | `-n 功能像`               |
| `-s`                    | 视图：`ortho`（三切面）、`lightbox`（多层）、`3d` | `-s lightbox`，写在最前面 |
| `-lo`                   | 三个切面的排法：`horizontal`、`vertical`、`grid`  | `-lo horizontal`          |
| `-xh`、`-yh`、`-zh` | 隐藏矢状、冠状、轴位                                    |                             |
| `-vl x y z`             | 光标放在这个体素                                        | `-vl 45 60 30`            |
| `-hc`                   | 不显示光标                                              |                             |

检查颅骨剥离，三个切面并排，掩膜只画红色半透明：

```text
fsleyes -s ortho -lo horizontal "${t1}" -dr 0 800 "${mask}" -ot mask -mc 1 0 0 -a 30
```

`fsleyes --fullhelp` 列出全部参数。

## 6.7 ITK-SNAP

看分割结果，并可以直接修改。`-g` 是底图，`-s` 是分割：

```text
itksnap -g "${t1}" -s "${seg}"
```

要在 ITK-SNAP 里改分割并保存时，取消勾选“重新启动前关闭由 EasyQC 管理的查看器”，或者保存好再换条目，以免窗口被关掉。

## 6.8 网页报告（fMRIPrep、QSIPrep、MRIQC）

这些流程为每个被试生成一个 HTML 报告，用浏览器打开即可，评分照样记在 EasyQC 里。

| 流程     | 报告在哪里                      | 命令                                                       |
| -------- | ------------------------------- | ---------------------------------------------------------- |
| fMRIPrep | 输出目录下 `sub-001.html`     | `firefox --new-window "${fmriprep_dir}/sub-${sub}.html"` |
| QSIPrep  | 输出目录下 `sub-001.html`     | `firefox --new-window "${qsiprep_dir}/sub-${sub}.html"`  |
| MRIQC    | 输出目录下 `sub-001_T1w.html` | `firefox --new-window "${mriqc_dir}/${report_name}"`     |

也可以用系统默认浏览器：Linux `xdg-open "…"`，macOS `open "…"`，Windows（Shell）`start "" "…"`。区别是默认浏览器的标签页 EasyQC 关不掉，条目多了会越开越多。

报告里的图是相对路径，HTML 文件要和它旁边的 `figures` 文件夹在一起。

MRIQC 的 `group_T1w.tsv` 里有每条的指标，可以合并进名单（[4.5 节](04-lists.md)），再用它筛选出要重点看的。

## 6.9 文件夹和图片

`openCCS_DIR`、`openSUBJECT_DIR`、`openHCP_DIR` 直接打开这一条的结果文件夹：

```text
open ${ccs_dir}/{sub}/{moddir}
```

用来检查处理有没有跑完、关键文件在不在，评分项就叫 `prepdone`。这也说明模块不一定要看图：任何“打开某个东西、记下一个判断”的检查都可以这样配。

| 系统    | 打开文件夹或图片                                |
| ------- | ----------------------------------------------- |
| Linux   | `xdg-open "${路径}"`（有的系统也有 `open`） |
| macOS   | `open "${路径}"`                              |
| Windows | `explorer "${路径}"`                          |

上游流程生成的 PNG、SVG 检查图也这样打开。这几个命令把文件交给别的程序后自己就退出，打开的窗口要手动关。Windows 的 `explorer` 打开成功后也常返回非零退出码，质控窗口底部会显示失败，不影响使用。

## 6.10 conda 环境和 Docker

### conda 环境里的程序

多数情况**不用激活环境，写环境里那个程序的完整路径就行**。先在终端里激活环境，用 `which` 查出来：

```bash
conda activate mriqc
which mriqc          # /home/me/miniconda3/envs/mriqc/bin/mriqc
```

| 写法                      | 命令                                                                                 | 适合                                                       |
| ------------------------- | ------------------------------------------------------------------------------------ | ---------------------------------------------------------- |
| 完整路径（直接执行）      | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes "${t1}"`                             | 大多数 Python 程序                                         |
| `conda run`（直接执行） | `/home/me/miniconda3/bin/conda run --no-capture-output -n mriqc mriqc --version`   | 程序要求环境已激活。`--no-capture-output` 让输出实时显示 |
| 先激活再运行（Shell）     | `. /home/me/miniconda3/etc/profile.d/conda.sh && conda activate mriqc && mriqc …` | 一段里要运行环境里的几个程序                               |

运行自己写的检查脚本也一样：`/home/me/miniconda3/envs/qc/bin/python /home/me/scripts/plot_fd.py "${confounds}"`。脚本可以画一张图、弹一个窗口，EasyQC 把它当成普通的查看器。

FSL 装成的 conda 环境例外：`conda run` 不会设 `FSLDIR`，它的命令行工具仍然要按 [5.7 节](05-modules.md)的办法 2。

### 用 Docker 里的程序处理这一条

例如为当前条目运行 MRIQC（Shell）：

```bash
docker run --rm --init -u "$(id -u):$(id -g)" -e HOME=/work/home \
  -v "${bids_dir}":/data:ro -v "${mriqc_dir}":/out -v "${work_dir}":/work \
  nipreps/mriqc:24.0.2 /data /out participant \
  --participant-label ${sub} -m T1w --no-sub -w /work
```

| 参数                       | 为什么                                                                                            |
| -------------------------- | ------------------------------------------------------------------------------------------------- |
| `--init`                 | **一定要加**。不加时，换条目或关窗口只停掉 `docker` 命令本身，容器还在后台跑              |
| `--rm`                   | 结束后删掉容器                                                                                    |
| `-v "主机路径":容器路径` | 把数据交给容器。后面的参数写**容器里**的路径（`/data`），不是主机的；只读数据加 `:ro`   |
| `-u "$(id -u):$(id -g)"` | 以你的身份写文件，否则输出归 root。这时容器里的 HOME 可能不能写，用 `-e HOME=…` 指到能写的地方 |
| `:24.0.2`                | 固定版本，不用 `latest`                                                                         |

前提是不加 `sudo` 就能运行 `docker`。跑一条要几分钟，看进度在调试窗口的“运行输出”。

容器里带界面的软件（例如装了 FreeSurfer 的镜像里的 Freeview）还要把显示传进去，加上 `-e DISPLAY="$DISPLAY" -v /tmp/.X11-unix:/tmp/.X11-unix:ro`，并先运行一次 `xhost +si:localuser:"$(id -un)"`。能在本机安装时，直接装更省事。

Singularity / Apptainer 的写法类似，超算上常用：

```bash
apptainer exec -B ${bids_dir}:/data:ro /opt/images/freesurfer.sif freeview -v "/data/sub-${sub}/anat/sub-${sub}_T1w.nii.gz"
```

## 6.11 打不开时先查什么

| 现象                   | 先看                                                             |
| ---------------------- | ---------------------------------------------------------------- |
| 找不到程序，退出码 127 | 程序名写全路径，或按 [5.7 节](05-modules.md)补环境                |
| 打开后马上消失         | 调试窗口的“运行输出”；常见是缺 `FREESURFER_HOME` 之类的变量  |
| 打开了，但说找不到文件 | “展开结果”里的路径，逐段对照；常量改了吗，这一条的列对吗       |
| 路径在空格处断开       | 给整段路径加双引号                                               |
| `source: not found`  | 写成 `.`，或放进 `bash -c '…'`                              |
| 场景打开了但没有图     | 新场景和模板的文件夹深度不同（6.5 节）                           |
| 换条目后旧窗口不关     | 勾选“重新启动前关闭……”；不要通过 `open`、`xdg-open` 启动 |
| 关了窗口，容器还在     | `docker run` 加 `--init`                                     |

## 6.12 按软件查：直接复制的命令

软件里点代码右上角的按钮就能复制，然后粘到模块的命令框，执行方式保持默认的“Shell 执行”就行，除非另有说明。`${t1}`、`${mask}`、`${seg}` 换成你自己的路径写法，例如 `${subjects_dir}/${subses}/mri/orig/001.mgz`。

**Freeview：一张图**

```bash
freeview -v "${t1}"
```

**Freeview：掩膜叠加**

```bash
freeview -v "${t1}" "${mask}":colormap=jet:opacity=0.3
```

**Freeview：皮层重建**

```bash
freeview -v "${subjects_dir}/${sub}/mri/orig.mgz" -f "${subjects_dir}/${sub}/surf/lh.pial:edgecolor=red" "${subjects_dir}/${sub}/surf/lh.white:edgecolor=blue"
```

**MRIcroGL：掩膜叠加。执行方式选“临时脚本”，语言 Python，程序填 `${mricrogl_dir}`（程序的完整路径，设成常量）**

```python
import gl
gl.loadimage("${t1}")
gl.overlayload("${mask}")
gl.opacity(1, 30)
```

**MATLAB：头动曲线。执行方式选“临时脚本”，语言 MATLAB，程序填 `matlab`**

```matlab
fd = load('${fd_file}');
figure('Position', [100 100 1200 400]);
plot(fd); hold on; plot([1 numel(fd)], [0.5 0.5], 'r--');
title('${easyqcid}', 'Interpreter', 'none'); ylabel('FD (mm)');
```

**R：头动曲线。执行方式选“临时脚本”，语言 R，程序填 `Rscript`**

```r
fd <- read.table("${fd_file}")
plot(fd$V1, type = "l", main = "${easyqcid}", ylab = "FD (mm)")
abline(h = 0.5, col = "red", lty = 2)
```

**FSLeyes：掩膜叠加**

```bash
fsleyes "${t1}" "${mask}" -ot mask -mc 1 0 0 -a 30
```

**ITK-SNAP：分割**

```bash
itksnap -g "${t1}" -s "${seg}"
```

**wb_view：皮层上的统计图**

```bash
wb_view -no-recent-files-dialog "${surf_left}" "${surf_right}" "${result}"
```

**浏览器：fMRIPrep、QSIPrep 的报告**

```bash
firefox --new-window "${fmriprep_dir}/sub-${sub}.html"
```

**文件管理器：文件齐不齐（Linux）**

```bash
xdg-open "${folder}"
```

**文件管理器：文件齐不齐（macOS）**

```bash
open "${folder}"
```

每个软件更多的参数和案例见 6.2–6.8 节；想要整套配好的模块，导入示例项目 ISYB（[10.9 节](10-worked-example.md)）。

> **核对情况。** 参数取自各软件的源码和官方说明：Freeview 6.0.0 与当前开发版、MRIcroGL 1.2、wb_view、FSLeyes 1.20。ISYB 的模块在 Ubuntu 上由作者实际使用；完整路径、`conda run`、FSL 的设置脚本、Docker 的 `--init` 和 `-u` 用 EasyQC 的启动代码在 Ubuntu 上核对过；R 4.3 和 Octave 8.4 的临时脚本在 Ubuntu 上实际运行过。MATLAB R2026b 的临时脚本在 Linux 上核对过启动、变量替换、报错和画图。没有核对过的：MATLAB 关掉图形窗口后自动退出、Windows 和 macOS 上的写法、`bash -lc 'module load …'`、FreeSurfer 处理工具的 `bash -c` 写法、容器里带界面的软件、Apptainer。
