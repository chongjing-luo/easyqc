# 6 查看器和案例

EasyQC 不显示图像，它按模块里的命令启动你熟悉的软件。这一章讲每个软件的命令怎样写。每个软件都从最短的一条命令开始，**一步只加几个参数**，最多四步；每一步都能直接用，够用了就停在那里。

| 软件 | 适合看 | 一步步加什么 | 节 |
| --- | --- | --- | --- |
| Freeview | 切面上叠加皮层面和分区 | 图像 → 皮层面 → 分区和颜色 → 掩膜和窗口 | [6.2](#62-freeview) |
| MRIcroGL | 原图、半透明叠加、一次看很多层 | 图像 → 掩膜 → 颜色和窗口 → 多层排列 | [6.3](#63-mricrogl) |
| wb_view（Connectome Workbench） | 皮层面、CIFTI，画面固定不变 | 图像 → 多个文件和窗口 → 场景 → 统计图的场景 | [6.5](#65-connectome-workbenchwb_view) |
| FSLeyes | 原图、统计图、掩膜 | 图像 → 掩膜 → 显示范围、轮廓和排列 | [6.6](#66-fsleyes) |
| ITK-SNAP | 检查并修改分割 | 图像 → 分割 → 窗口和放大 | [6.7](#67-itk-snap) |
| mrview、Surf Ice、DSI Studio | 白质纤维束 | 图像或皮层 → 纤维束 → 方向、颜色和窗口 | [6.8](#68-白质纤维mrviewsurf-icedsi-studio) |
| 文件管理器、图片查看器、浏览器 | 结果文件夹、检查图、网页报告 | — | [6.9](#69-文件夹图片和网页) |

示例项目 ISYB 的四个模块分别用到其中三个软件：

| 模块 | 检查什么 | 软件 | 讲解 |
| --- | --- | --- | --- |
| `anatomy` | 只打开 T1 原图 | Freeview | [6.2](#62-freeview) 第 1 步 |
| `anatprep` | 头动、颅骨剥离、皮层重建 | MRIcroGL＋Freeview | [6.4](#64-一条同时打开两个软件) |
| `coregistrationHCP` | 功能像和皮层面对没对上 | wb_view | [6.5](#65-connectome-workbenchwb_view) 第 3 步 |
| `checkSFC` | 功能连接图的质量 | wb_view | [6.5](#65-connectome-workbenchwb_view) 第 4 步 |

每一步放一张截图，是用命令打开 ISYB 的 001 号被试得到的真实画面。三个系统打开的内容相同，只有窗口的边框不一样，所以不按系统重复放。

想直接试：示例数据里的 `easyqc_viewers_linux`、`_mac`、`_windows` 把下面的每条命令都做成了模块，导入自己系统的那个就行（[下载方法](02-isyb-example.md#22-数据与软件)）。

## 6.1 几种启动写法

### 一份命令，三个系统

每段代码上面写着它用在哪个系统、选哪种执行方式（[5.6 节](05-modules.md#56-四种执行方式)）：

- 写着“三个系统相同”的，在 Linux、macOS 和 Windows 上一个字都不用改，不同的只是常量的值。大多数软件都这样。
- 分开写的，各用各的。有三种情况：Freeview 和 FSLeyes 在 Windows 上要放进 WSL 运行；wb_view 的场景要先改一个文件，两边改文件的命令不同；打开文件夹和网页的系统命令，名字各不相同。

自己写命令时，做到下面三点，同一条命令就能在三个系统上用：

1. **程序的位置存成常量**，命令里写 `"${wb_view}"`。换电脑只改常量。
2. **路径都写 `/`**，整段加双引号：`"${subjects_dir}/${sub}/…"`。Windows 也认 `/`，加了引号就不怕路径里有空格。
3. **执行方式选“直接执行”**。命令太长时行尾写 `\` 接下一行，三个系统都行。Linux、macOS 上新命令默认是“Shell 执行”，下面标着“直接执行”的命令，不改也能运行。

写新命令的顺序：先在终端里对一条数据试通，再把路径里会变的部分换成占位符，然后在调试窗口里点“运行”。

### 先设好常量

在“常量设置”页，一个软件一个常量，值是它在你电脑上的位置。下面是常见的位置：

| 常量 | 软件 | Linux | macOS | Windows |
| --- | --- | --- | --- | --- |
| `mricrogl_dir` | MRIcroGL | `/opt/MRIcroGL/MRIcroGL` | `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL` | `C:/MRIcroGL/MRIcroGL.exe` |
| `wb_view` | Connectome Workbench | `wb_view` | `/Applications/workbench/bin_macosxub/wb_view` | `C:/workbench/bin_windows64/wb_view.exe` |
| `fsleyes` | FSLeyes | `/usr/local/fsl/bin/fsleyes` | `/usr/local/fsl/bin/fsleyes` | 不用设，在 WSL 里 |
| `itksnap` | ITK-SNAP | `itksnap` | `/Applications/ITK-SNAP.app/Contents/MacOS/ITK-SNAP` | `C:/Program Files/ITK-SNAP 4.6/bin/ITK-SNAP.exe` |
| `mrview` | MRtrix3 | `mrview` | `/Applications/mrtrix3/bin/mrview` | `C:/msys64/mingw64/bin/mrview.exe` |
| `surfice` | Surf Ice | `/opt/Surf_Ice/surfice` | `/Applications/Surfice/surfice.app/Contents/MacOS/surfice` | `C:/Surf_Ice/surfice.exe` |
| `dsi_studio` | DSI Studio | `/opt/dsi-studio/dsi_studio` | `/Applications/dsi_studio.app/Contents/MacOS/dsi_studio` | `C:/dsi_studio/dsi_studio.exe` |
| `browser` | 浏览器 | `firefox` | `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` | `C:/Program Files/Google/Chrome/Application/chrome.exe` |
| `wsl_data_dir` | 数据在 WSL 里的位置 | — | — | `/mnt/c/ISYB`（数据在 `C:/ISYB`） |

- 不知道装在哪里时，在终端里查：Linux、macOS 用 `which wb_view`，Windows 用 `where wb_view`。
- 终端里能直接打的程序，值写程序名就行，如 Linux 一列的 `wb_view`。Freeview 不设常量，直接写 `freeview`，原因见 [6.2 节](#62-freeview)。
- macOS 的软件要写到 `.app` 里面的那个程序，不要写 `.app` 本身，也不要用 `open -a`，否则换条目时关不掉旧窗口。
- 值里不加引号，引号写在命令里。
- `${subjects_dir}`、`${hcp_dir}` 等是 ISYB 的数据文件夹，也是常量；`${sub}`、`${moddir}`、`${easyqcid}` 等是名单的列。换成你自己的即可。

### 在 Windows 上准备 WSL

只有 Freeview 和 FSLeyes 需要。它们没有好用的 Windows 版，但可以装在 Windows 自带的 Linux 子系统（WSL）里，窗口照样显示在 Windows 桌面上。做一次就好：

1. 用管理员身份打开 PowerShell，运行 `wsl --install`，重启，按提示建一个用户。
2. 打开 WSL 的终端，按 Linux 的方法安装 FreeSurfer（[官方步骤](https://surfer.nmr.mgh.harvard.edu/fswiki/FS7_wsl_ubuntu)）和 FSLeyes（[官方步骤](https://fsl.fmrib.ox.ac.uk/fsl/docs/utilities/fsleyes.html)）。
3. 把它们的位置写进 WSL 里的 `~/.bashrc`，例如：

   ```bash
   export FREESURFER_HOME=/usr/local/freesurfer/7.4.1
   export PATH="$FREESURFER_HOME/bin:$HOME/miniconda3/envs/fsleyes/bin:$PATH"
   ```
4. 在 PowerShell 里试一下，能打印出版本号就好了：

   ```text
   wsl.exe -- bash -lic "freeview --version"
   ```
5. 在 EasyQC 里把常量 `wsl_data_dir` 设成数据在 WSL 里的位置：`C:\ISYB` 是 `/mnt/c/ISYB`，`D:\data` 是 `/mnt/d/data`。

之后的命令都是 `wsl.exe -- bash -lic "…"` 的样子，引号里就是 Linux 的命令，只把 `${subjects_dir}` 换成 `${wsl_data_dir}/SUBJECTS_DIR`。`-lic` 让它先读 `~/.bashrc`。引号里不能再写双引号，所以数据的路径里不要有空格。换条目、关窗口时，EasyQC 会把 WSL 里的程序一起结束。

### 有哪些启动写法

同一个软件可以有好几种启动写法。以“打开一张图”为例：

| 写法 | 命令 | 执行方式 | 特点 |
| --- | --- | --- | --- |
| 程序名 | `freeview -v ${img}` | 直接执行 | 最短。靠终端里的设置找到程序（[5.7 节](05-modules.md#57-程序怎样找到环境变量怎样传进去)） |
| 完整路径 | `/opt/workbench/bin_linux64/wb_view ${img}` | 直接执行 | 不靠任何设置，一定是这个版本 |
| 路径存成常量 | `"${mricrogl_dir}" "${img}"` | 直接执行 | 同上，换电脑只改常量。**推荐** |
| 先设环境再运行 | `export FREESURFER_HOME=… && export PATH=… && freeview -v ${img}` | Shell | 软件还需要别的变量时；给别人用时（[6.2 节](#62-freeview)） |
| WSL 里的程序 | `wsl.exe -- bash -lic "freeview -v …"` | 直接执行 | Windows 上的 Freeview、FSLeyes |
| conda 环境里的程序 | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes ${img}` | 直接执行 | 写到环境的 `bin` 里，不用激活（[6.10 节](#610-conda-环境和-docker)） |
| 容器 | `docker run --rm --init … 镜像 …` | Shell | 本机不用装这个软件（[6.10 节](#610-conda-环境和-docker)） |
| 脚本控制 | 程序填 `${mricrogl_dir}`，框里写脚本 | 临时脚本 | MRIcroGL、Surf Ice；也可以是自己的 Python、MATLAB、R 代码（[6.12 节](#612-用自己的代码画图)） |
| 系统默认程序 | `xdg-open`、`open`、`explorer` | 直接执行 | 文件夹、图片、网页（[6.9 节](#69-文件夹图片和网页)） |

## 6.2 Freeview

FreeSurfer 自带，擅长在切面上叠加皮层面，也能看三维。

**先装好。** Linux 和 macOS 从 [FreeSurfer 网站](https://surfer.nmr.mgh.harvard.edu/fswiki/DownloadAndInstall)下载安装包；Windows 装在 WSL 里（[6.1 节](#61-几种启动写法)）。它要靠 `FREESURFER_HOME` 和 `PATH` 找到自己的文件，所以只写完整路径不行。终端里能用 `freeview` 打开时，EasyQC 里也能；不能时，用本节的[另一种打开方式](#另一种打开方式在命令里设好环境)。

命令的结构是 `freeview [窗口参数] -v 体数据:选项:选项 … -f 皮层面:选项:选项 …`。**选项用冒号接在文件后面**，中间不能有空格。

### 第 1 步：打开一张图

**Linux、macOS**（直接执行）：

```text
freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz
```

**Windows**（直接执行）：

```text
wsl.exe -- bash -lic "freeview -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz"
```

![Freeview 打开一张 T1 像](../images/view-freeview-1.png)

`-v` 后面写体数据，可以写几个。快速过一遍原图，看重影、条纹、信号丢失、扫描范围，这样就够了。ISYB 的 `anatomy` 模块就是这一条。

### 第 2 步：加上皮层面

**Linux、macOS**（直接执行）：

```bash
freeview \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz \
  -f ${subjects_dir}/${sub}/surf/lh.white \
     ${subjects_dir}/${sub}/surf/rh.white \
     ${subjects_dir}/${sub}/surf/lh.pial \
     ${subjects_dir}/${sub}/surf/rh.pial
```

**Windows**（直接执行）：

```bash
wsl.exe -- bash -lic "freeview \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial"
```

![加上白质面和软膜面，轮廓都是黄色](../images/view-freeview-2.png)

`-f` 后面写皮层面，在切面上显示成轮廓线。四个面都是黄线，分不清哪条是白质面、哪条是软膜面，所以有第 3 步。

### 第 3 步：加上分区、颜色和灰度

**Linux、macOS**（直接执行）：

```bash
freeview \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

**Windows**（直接执行）：

```bash
wsl.exe -- bash -lic "freeview \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot"
```

![白质面红色，软膜面按脑区上色](../images/view-freeview-3.png)

| 新加的部分 | 作用 |
| --- | --- |
| `:edgecolor=red` | 轮廓线的颜色，白质面用红色 |
| `:annot=…` | 载入分区文件，三维视图里按脑区上色 |
| `:edgecolor=overlay` | 轮廓线用分区的颜色：既看边界准不准，也看分区对不对。Freeview 6.0 不认识这个写法，仍画成黄线，其他不受影响；macOS 上的 7.3.2 也显示黄线 |
| `:grayscale=0,3500` | 固定显示范围，每一条的明暗一致。数值按自己的数据定（见[本节末尾](#小提示图像太白或太黑)） |

### 第 4 步：加上掩膜，固定窗口

**Linux、macOS**（直接执行）：

```bash
freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

**Windows**（直接执行）：

```bash
wsl.exe -- bash -lic "freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot"
```

![轴位为主的四格，半透明掩膜，三维视图里只有皮层](../images/view-freeview-4.png)

| 新加的部分 | 作用 |
| --- | --- |
| `-layout 4 -viewport axial` | 四格，轴位占大格 |
| `-viewsize 800 750` | 大格的宽和高（像素），整个窗口跟着变 |
| `-zoom 1.5` | 放大 1.5 倍 |
| `-hide-3d-slices` | 三维视图里只留皮层，方便看有没有破洞和尖刺 |
| `:colormap=heat:heatscale=0.1,0.5,1` | 掩膜用热力色，低于 0.1 的不画，所以掩膜外面不上色 |
| `:opacity=0.3` | 半透明，能看到下面的图 |

看什么：红线是否贴着灰白质交界，彩色线是否贴着脑脊液边界，掩膜有没有缺脑或多出颅骨；颞极、眶额、枕叶最容易出错。

加得越多，打开越慢：只有一张图时两三秒，到这一步要 20 秒左右。怎样加快见 [6.13 节](#613-加快打开)。

### 另一种打开方式：在命令里设好环境

终端里打不开 `freeview`，或要把模块交给别人时，让命令自己带上设置。

**Linux**（Shell 执行）：

```bash
export FREESURFER_HOME=/usr/local/freesurfer/7.4.1 &&
export PATH="$FREESURFER_HOME/bin:$PATH" &&
freeview -v "${subjects_dir}/${sub}/mri/orig/001.mgz"
```

**macOS**（Shell 执行），只有第一行的位置不同：

```bash
export FREESURFER_HOME=/Applications/freesurfer/7.4.1 &&
export PATH="$FREESURFER_HOME/bin:$PATH" &&
freeview -v "${subjects_dir}/${sub}/mri/orig/001.mgz"
```

**Windows** 不用另写：设置在 WSL 的 `~/.bashrc` 里，`bash -lic` 每次都会读。

前两行可以存成常量 `fs_env`，几个模块共用（[5.7 节](05-modules.md#57-程序怎样找到环境变量怎样传进去)）。上面四步都可以这样写，把最后一行换成那一步的命令。

### 常用参数

窗口和视图，单横线和双横线都可以（`-layout`、`--layout`）：

| 参数 | 作用 | 例子 |
| --- | --- | --- |
| `-layout n` | 分格方式。1 是单格；2、3、4 是三种四格排法 | `-layout 1` |
| `-viewport 名字` | 主视图：`axial`、`coronal`、`sagittal`、`3d` | `-viewport coronal` |
| `-ras x y z`、`-slice x y z` | 十字光标放在这个坐标，或第几层 | `-ras 0 -20 10` |
| `-cc` | 视图以光标为中心 | `-ras 0 -20 10 -cc` |
| `-nocursor`、`-colorscale` | 不显示光标；显示颜色条 | |

体数据（`-v`）的选项。先写的图层在下面，后写的在上面：

| 选项 | 作用 | 例子 |
| --- | --- | --- |
| `:opacity=` | **不透明度，0 到 1**。叠加层设 0.3–0.6 | `:opacity=0.3` |
| `:colormap=` | 配色：`grayscale`、`heat`、`jet`、`gecolor`、`nih`、`pet`、`lut`、`binary` | `:colormap=jet` |
| `:heatscale=小,中,大` | 热力图的阈值，低于“小”的不画 | `:heatscale=2,3,6` |
| `:outline=1` | 标签只画轮廓，配合 `lut` 使用 | `aseg.mgz:colormap=lut:outline=1` |
| `:name=`、`:visible=0` | 图层的名字；先载入但不显示 | `:name=mean_func` |

皮层面（`-f`）的选项：

| 选项 | 作用 | 例子 |
| --- | --- | --- |
| `:edgecolor=` | 轮廓线颜色：颜色名、`红,绿,蓝`，或 `overlay` | `:edgecolor=255,200,0` |
| `:edgethickness=` | 轮廓线粗细，0 为不画 | `:edgethickness=2` |
| `:annot=`、`:annot_outline=1` | 分区；分区只画边界 | |
| `:overlay=`、`:overlay_threshold=` | 在皮层上叠加统计图和它的阈值 | `:overlay=lh.sig.mgh:overlay_threshold=2,5` |
| `:color=`、`:opacity=` | 三维视图里皮层面的底色和不透明度 | `:opacity=0.6` |
| `:curvature_method=off` | 不显示沟回的深浅色 | |

`freeview --help` 列出你这个版本的全部参数。

**窗口位置**没有对应的参数。Freeview 在正常退出时记住窗口的位置和大小，下次照样打开：手动摆好一次，从它自己的菜单里退出即可。大小、分格和主视图最好写在命令里，它们影响你看到什么，不要依赖上次留下的状态。

**Mac 接了两块屏幕时**，Freeview 有一个缺陷（FreeSurfer 7.3.2 和 7.4.1 都有）：它打开的那一刻鼠标指针不在主屏上，就会崩溃，有时还在程序坞里留下一个跳动、点不开的图标。所以 EasyQC 启动 Freeview 时，会把指针放到主屏，等它打开再放回原处，一般不到一秒。在终端里自己运行 Freeview 时，先把指针移到主屏。

### 检查功能像到结构像的配准

把配准到结构像空间的平均功能像（`${ccs_dir}` 里 CCS 的结果）半透明地盖在 T1 像上，再加白质面的轮廓：

**Linux、macOS**（直接执行）：

```bash
freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red
```

**Windows**（直接执行）：

```bash
wsl.exe -- bash -lic "freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${wsl_data_dir}/CCS_DIR/${sub}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6 \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red"
```

看脑边界、脑室是否与皮层轮廓吻合。整体平移或旋转说明配准失败；额叶底部和颞极的信号丢失是功能像本身的问题，不算配准错误。

### 小提示：图像太白或太黑

体数据整片发白或发黑，多半不是图像坏了，而是**显示范围不合适**。`:grayscale=最小,最大` 决定怎样显示：不超过最小值的全黑，不低于最大值的全白，中间按比例变灰。

| 现象 | 可能的原因 | 怎样调 |
| --- | --- | --- |
| 太白，灰质白质分不开 | 最大值设小了，大部分脑组织都超过它 | 调大最大值 |
| 太黑，几乎看不见 | 最大值设大了；没写 `grayscale` 时，图里特别亮的部分较多（脂肪、血管），软件自动定的范围偏大 | 调小最大值 |
| 发灰，背景不黑 | 最小值设小了 | 调大最小值 |
| 有的被试正常，有的太白或太黑 | 各次扫描的强度单位不同，同一组数值不能通用 | 改用百分位，见下 |

调的方法：

1. 在 Freeview 左侧选中这个体数据，拖动 `Min` 和 `Max`，到灰质、白质、脑脊液能分清为止；
2. 把这两个数写进命令，例如 `001.mgz:grayscale=0,3500`，以后每条都这样打开；
3. 换两三个被试看看是否都合适。差别大时写 `:percentile=1:grayscale=2,98`，意思是从每张图自己的第 2 到第 98 百分位。

调 `grayscale` 只改变显示，不改数据。怎么调都是一边亮一边暗，或者某一块没有信号，那是图像本身的问题，要照实评分。

## 6.3 MRIcroGL

启动快，半透明叠加清楚，三个系统都有，命令也完全相同。

**先装好。** 从 [GitHub](https://github.com/rordenlab/MRIcroGL/releases) 下载，解压即可，不用装别的。把程序的位置存成常量 `mricrogl_dir`（[6.1 节](#61-几种启动写法)）。

它有两种打开方式：第 1 步直接打开文件；从第 2 步起用脚本，颜色、位置和窗口都由脚本决定。

### 第 1 步：打开一张图

**三个系统相同**（直接执行）：

```text
"${mricrogl_dir}" "${bids_dir}/${path2file}/${filename}"
```

![MRIcroGL 打开原始 T1 像](../images/view-mricrogl-1.png)

只看一张图，写文件就行。

### 第 2 步：叠加掩膜

执行方式选“临时脚本”，语言 Python，“用这个程序运行”填 `${mricrogl_dir}`，框里写脚本。EasyQC 把它存成临时文件交给 MRIcroGL（[5.6 节](05-modules.md#56-四种执行方式)），所以三个系统写法一样，路径都写 `/`。

**三个系统相同**（临时脚本，Python，程序填 `${mricrogl_dir}`）：

```python
import gl
gl.loadimage("{subjects_dir}/{sub}/mri/orig/001.mgz")
gl.overlayload("{subjects_dir}/{sub}/mri/mask.nii.gz")
gl.opacity(1, 30)
```

![半透明的脑掩膜盖在 T1 像上](../images/view-mricrogl-2.png)

`loadimage` 载入底图，编号 0；`overlayload` 叠加一层，编号依次为 1、2……；`opacity(1, 30)` 把第 1 层的不透明度设为 30%。0 全透明，100 不透明，看边界用 20–40。

### 第 3 步：固定颜色、位置和窗口

**三个系统相同**（临时脚本，Python，程序填 `${mricrogl_dir}`）：

```python
import gl
gl.windowposition(0, 0, 1400, 1000)
gl.toolformvisible(0)
gl.scriptformvisible(0)
gl.loadimage("{subjects_dir}/{sub}/mri/orig/001.mgz")
gl.minmax(0, 0, 3500)
gl.overlayload("{subjects_dir}/{sub}/mri/mask.nii.gz")
gl.colorname(1, "1red")
gl.opacity(1, 30)
gl.colorbarposition(0)
gl.orthoviewmm(15, -10, 115)
```

![没有工具栏的大窗口，三个切面停在同一个坐标](../images/view-mricrogl-3.png)

| 新加的行 | 作用 |
| --- | --- |
| `gl.windowposition(0, 0, 1400, 1000)` | **窗口位置和大小**：左、上、宽、高。两块屏幕时，左边设成第一块屏幕的宽度，就开在第二块上 |
| `gl.toolformvisible(0)`、`gl.scriptformvisible(0)` | 隐藏工具栏和脚本窗口，画面更大 |
| `gl.minmax(0, 0, 3500)` | 第 0 层的显示范围，和 Freeview 的 `grayscale` 是一回事 |
| `gl.colorname(1, "1red")` | 第 1 层的配色，名字与软件菜单 Color 中相同 |
| `gl.colorbarposition(0)` | 不显示颜色条 |
| `gl.orthoviewmm(15, -10, 115)` | 三个切面停在这个坐标（毫米）。每一条都从同一个位置看起 |

### 第 4 步：一次看很多层

把上面最后一行换成：

```python
gl.mosaic("A 65 80 95 110; 125 140 155 170")
```

![八层轴位切面排成两行](../images/view-mricrogl-4.png)

`A`、`C`、`S` 是方向（轴位、冠状、矢状），数字是毫米坐标，分号换行。逐条扫过掩膜边界时最快：看红色有没有漏掉颞极、额极和小脑，有没有把硬脑膜、眼球算进去。

坐标用的是图像自己的毫米坐标。标准空间的图像原点在前连合附近，写 `A -24 -8 8 24` 这样的数；原始图像的原点各不相同，先打开一条，看窗口标题里的坐标再填。

## 6.4 一条同时打开两个软件

一项检查常常要看两样东西。ISYB 的 `anatprep` 有两个命令组：第一组用 MRIcroGL 打开原始 T1 像，看头动；第二组用 Freeview 看颅骨剥离和皮层重建。启动时两个窗口一起打开，三个评分项一次评完。

![质控窗口在左边，MRIcroGL 和 Freeview 同时打开这一条](images/view-both.png)

第一组，**三个系统相同**（临时脚本，Python，程序填 `${mricrogl_dir}`）：

```python
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

第二组就是 [6.2 节](#62-freeview)第 4 步的 Freeview 命令，用自己系统的那一段。

- 在模块页点“添加命令组”加第二组。两组各自运行，谁先打开都可以；需要先后顺序的命令要放在同一个 Shell 组里。
- 用 `gl.windowposition` 把 MRIcroGL 放在一边，Freeview 摆在另一边（它会记住），就不会互相遮住。
- 换条目时两个窗口都会关掉再重开（模块勾选了“重新启动前关闭由 EasyQC 管理的查看器”）。

## 6.5 Connectome Workbench（wb_view）

HCP 风格的数据（CIFTI、GIFTI、`fs_LR` 网格）用它看。

**先装好。** 从 [HCP 网站](https://www.humanconnectome.org/software/get-connectome-workbench)下载，解压即可，三个系统都有。把 `wb_view` 的位置存成常量 `wb_view`（[6.1 节](#61-几种启动写法)）。

它有两种打开方式：第 1、2 步在命令里列出文件；第 3 步起用**场景**，把一条的画面调好、存下来，其他条目照样显示。场景是它最有用的地方。

### 第 1 步：打开一张图

**三个系统相同**（直接执行）：

```text
"${wb_view}" -style Fusion "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

![wb_view 打开标准空间的 T1 像](../images/view-wbview-1.png)

`-style Fusion` 只换按钮和边框的样子，图像不变。**Windows 上一定要加**：窗口从七秒左右缩短到两三秒就出来（Workbench 2.2.1）。Linux 和 macOS 上快慢没有差别，留着也没有坏处，所以下面的命令都带着它。

### 第 2 步：打开几个文件，固定窗口

**三个系统相同**（直接执行）：

```bash
"${wb_view}" -style Fusion -no-recent-files-dialog -window-size 1400 900 -window-pos 50 50 \
  "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  "${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/${moddir}.nii.gz" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.white.164k_fs_LR.surf.gii" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.R.white.164k_fs_LR.surf.gii" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.pial.164k_fs_LR.surf.gii" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.R.pial.164k_fs_LR.surf.gii"
```

![文件都载入了，但画面还没有布置](../images/view-wbview-2.png)

| 参数 | 作用 |
| --- | --- |
| 直接列出文件 | 打开这些体数据、皮层面、CIFTI 文件 |
| `-no-recent-files-dialog` | 不弹出“最近打开的文件” |
| `-window-size 宽 高`、`-window-pos 左 上` | **窗口大小和位置** |

文件都载入了，可是要自己切到体数据视图、勾选图层、画出轮廓、调颜色，而且**颜色、透明度和图层没有对应的命令行参数**。只看几条可以，看几十条就该用场景。

### 第 3 步：调好一次，每条自动套用

这是 ISYB 的 `coregistrationHCP`：在标准空间的功能像上画出白质面（绿）和软膜面（蓝）的轮廓，看配准。

**Linux、macOS**（Shell 执行）：

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  "${wb_view}" -style Fusion -scene-load-hd "$SCENE" 1
```

**Windows**（批处理）：

```bat
set "SCENE=${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
powershell -NoProfile -Command "[IO.File]::WriteAllText('%SCENE%', ([IO.File]::ReadAllText('${TEMPLATE_SCENE}') -creplace '001','${sub}' -creplace 'rest','${moddir}'))" && ^
"${wb_view}" -style Fusion -scene-load-hd "%SCENE%" 1
```

![套用场景以后：彩色的功能像和皮层轮廓，三个切面并排](../images/view-wbview-3.png)

场景是 wb_view 自己的功能：把打开了哪些文件、怎样显示，全部存进一个文本文件。上面的命令把模板里 001 的编号换成当前被试，存成这一条自己的场景，再打开。两边做的事一样，只是改文件的工具不同：

| 做什么 | Linux、macOS | Windows |
| --- | --- | --- |
| 这一条自己的场景放在哪里 | `SCENE="…/hcp_qc.scene"` | `set "SCENE=…/hcp_qc.scene"` |
| 把模板里的 `001` 全部换成当前被试，`rest` 换成当前的 run 文件夹 | `sed "s/001/${sub}/g; …"` | `-creplace '001','${sub}' …`，由 PowerShell 执行，区分大小写 |
| 写成新文件，成功后才继续 | `> "$SCENE" &&` | `WriteAllText('%SCENE%', …)` 和 `&& ^` |
| 打开其中第 1 个场景，读完后关掉场景对话框 | `-scene-load-hd "$SCENE" 1` | `-scene-load-hd "%SCENE%" 1` |

- macOS 上先出现一个 Scenes 小窗口，读完场景才自己关掉，主窗口这时才是调好的画面，要等 9–12 秒。
- 窗口的位置和大小也存在场景里，命令里再写 `-window-pos`、`-window-size` 不起作用。

**模板怎样做**，只需一次：

1. 用第 2 步的命令打开 `001_rest01`，调成想要的样子：选体数据视图，底图选功能像、设好配色，勾选左右脑的白质面和软膜面、设好轮廓的颜色和粗细，摆好窗口大小。
2. 打开场景窗口（工具栏的场记板图标，或菜单 Window › Scenes），点 New 新建场景文件，保存到**这个条目自己的结果文件夹**：`/data/ISYB/HCP_DIR/001/MNINonLinear/Results/rest/template.scene`。
3. 点 Add 添加一个场景，起个名字。**改过图像的配色时，勾选 “Add modified palette color mapping to scene”**，否则配色不进场景。再点 Save 保存。
4. 关掉 wb_view 时不要保存图像文件本身。配色存进 001 的图像文件，只有 001 有颜色，其他人都是灰的。
5. 把模板的路径设成常量 `TEMPLATE_SCENE`，启动模块，**换到第二个被试看一眼**：只看 001 发现不了配色和路径的问题。

**三个容易出错的地方**：

- **新场景必须和模板放在同样深的位置。** 场景里记的文件路径是相对的，例如 `../../001.L.white.164k_fs_LR.surf.gii`，意思是“从场景文件往上两层”。写到 `/tmp` 或别的层级，wb_view 就找不到文件。上面的写法把它放进每个被试自己的 `Results/rest/`，所以是对的。
- **被换掉的文字不能碰巧出现在别的地方。** 在 ISYB 的场景里，`001` 除了文件名，还碰巧出现在缩略图的编码里：从第二名被试起，Scenes 窗口里没有缩略图，“运行输出”里有一行 `libpng error: IDAT: CRC error`。图像和轮廓不受影响，不用管。你的编号如果很短或很常见（`1`、`01`、`test`），把替换写得更具体，只替换文件名那一段。Linux、macOS：

  ```bash
  sed "s#001\.\([LR]\)\.#${sub}.\1.#g; s#rest\.nii#${moddir}.nii#g" "${TEMPLATE_SCENE}" > "$SCENE"
  ```

  Windows 上把 `-creplace` 的两段换成：

  ```text
  -creplace '001\.([LR])\.','${sub}.$1.' -creplace 'rest\.nii','${moddir}.nii'
  ```
- **结果文件夹要能写。** 数据只读时，先把模板改成绝对路径（只需一次），新场景就可以放到别处，例如 `/tmp/${easyqcid}.scene`：

  ```bash
  D=/data/ISYB/HCP_DIR/001/MNINonLinear
  sed "s#>\.\./\.\./#>$D/#g; s#>rest\.nii\.gz<#>$D/Results/rest/rest.nii.gz<#g" template.scene > template_abs.scene
  ```

模板改了以后，之后打开的条目自动用新布局，不用动模块。**分享这个模块时，要把 `template.scene` 一起给对方。** 同一个模板三个系统都能用。

### 第 4 步：在标准皮层上看统计图

皮层上的统计图（`.dscalar.nii`、`.dtseries.nii`）有两种打开方式。第一种，和标准皮层面一起直接打开：

**三个系统相同**（直接执行）：

```bash
"${wb_view}" -style Fusion -no-recent-files-dialog \
  "${surfmodalL}" "${surfmodalR}" \
  "${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii"
```

两个标准皮层面对所有条目都相同，所以放在常量里；统计图每条不同，用 `easyqcid` 拼出来。打开后先看到灰色的皮层：要在下方 Overlay ToolBox 里勾选 On，图才显示。

第二种，不想每条都勾一次，就同样用场景。写法和第 3 步相同，只换模板和被替换的文字：

**Linux、macOS**（Shell 执行）：

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
sed "s/001_rest01/${easyqcid}/g" "${TEMPLATE_SFC}" > "$SCENE" &&
  "${wb_view}" -style Fusion -scene-load-hd "$SCENE" 1
```

**Windows**（批处理）：

```bat
set "SCENE=${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
powershell -NoProfile -Command "[IO.File]::WriteAllText('%SCENE%', ([IO.File]::ReadAllText('${TEMPLATE_SFC}') -creplace '001_rest01','${easyqcid}'))" && ^
"${wb_view}" -style Fusion -scene-load-hd "%SCENE%" 1
```

![四个角度的功能连接图](../images/view-wbview-4.png)

一个文件里有几幅图时（这里是四个种子点），在 Overlay ToolBox 的 Map 一栏切换。看有没有连贯的大尺度网络，有没有零散的斑块或大片正相关。

## 6.6 FSLeyes

体数据、统计图、掩膜都能看，命令行参数很全。

**先装好**，常量 `fsleyes` 的值跟着装法走：

| 装法 | 常量 `fsleyes` 的值 |
| --- | --- |
| 随 FSL 一起装（Linux、macOS） | `/usr/local/fsl/bin/fsleyes` |
| 单独装进 conda 环境：`conda create -n fsleyes -c conda-forge fsleyes` | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes`，macOS 上是 `/Users/me/miniconda3/envs/fsleyes/bin/fsleyes` |
| 装在 WSL 里（Windows） | 不用设，命令里直接写 `fsleyes`（[6.1 节](#61-几种启动写法)） |

单独装的 FSLeyes 每次都弹出 “$FSLDIR is not set”，点 Skip 即可，图像不受影响。

### 第 1 步：打开一张图

**Linux、macOS**（直接执行）：

```text
"${fsleyes}" "${bids_dir}/${path2file}/${filename}"
```

**Windows**（直接执行）：

```text
wsl.exe -- bash -lic "fsleyes ${wsl_data_dir}/BIDS/${path2file}/${filename}"
```

![FSLeyes 打开原始 T1 像，画面偏暗](../images/view-fsleyes-1.png)

画面偏暗，是因为默认按图像的最大值定显示范围，几个特别亮的体素就会把整张图压暗。第 3 步用 `-dr` 固定。

### 第 2 步：叠加掩膜

**Linux、macOS**（直接执行）：

```text
"${fsleyes}" "${subjects_dir}/${sub}/mri/orig/001.mgz" "${subjects_dir}/${sub}/mri/mask.nii.gz" -cm red -a 30
```

**Windows**（直接执行）：

```text
wsl.exe -- bash -lic "fsleyes ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz -cm red -a 30"
```

![红色半透明的掩膜](../images/view-fsleyes-2.png)

**选项写在它作用的文件后面。** `-cm red -a 30` 只作用于掩膜：红色，不透明度 30（0 到 100）。两个图像的范围不同时右下角有红字提示，它们仍按毫米坐标对齐。

### 第 3 步：固定范围、只画轮廓、排好切面

**Linux、macOS**（直接执行）：

```bash
"${fsleyes}" -s ortho -lo horizontal -hc \
  "${subjects_dir}/${sub}/mri/orig/001.mgz" -dr 0 3500 \
  "${subjects_dir}/${sub}/mri/mask.nii.gz" -ot mask -mc 1 0 0 -o -w 3
```

**Windows**（直接执行）：

```bash
wsl.exe -- bash -lic "fsleyes \
  ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz -dr 0 3500 \
  ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz -ot mask -mc 1 0 0 -o -w 3"
```

![三个切面横排，掩膜只画红色轮廓](../images/view-fsleyes-3.png)

Windows 的命令少了第一行的三个窗口参数：FSLeyes 1.20.2 在 WSL 里加上 `-s ortho`，窗口是黑的，不经过 EasyQC 也一样。所以 Windows 上用默认的窗口，显示范围和轮廓照样固定。

| 新加的部分 | 作用 |
| --- | --- |
| `-s ortho` | 三切面视图，不带工具栏。还有 `lightbox`（多层）、`3d` |
| `-lo horizontal` | 三个切面横排；`vertical` 竖排，`grid` 田字 |
| `-hc` | 不显示光标 |
| `-dr 0 3500` | 显示范围，写在底图后面 |
| `-ot mask -mc 1 0 0` | 把文件当成掩膜，颜色是红（红、绿、蓝，0 到 1） |
| `-o -w 3` | 只画轮廓，线宽 3 |

其他常用的：

| 参数 | 作用 | 例子 |
| --- | --- | --- |
| `-cr 低 高` | 超出范围的不显示，用于统计图 | `-cm red-yellow -dr 2.3 6 -cr 2.3 100` |
| `-n` | 图层名字 | `-n mean_func` |
| `-vl x y z`、`-wl x y z` | 光标放在这个体素、这个坐标 | `-wl 0 -20 10` |
| `-xh`、`-yh`、`-zh` | 隐藏矢状、冠状、轴位 | |
| `-rr` | 自动去掉极端值再定显示范围 | 写在最前面 |

`fsleyes --fullhelp` 列出全部参数。

## 6.7 ITK-SNAP

看分割结果，并可以直接修改。读 NIfTI（`.nii`、`.nii.gz`）；`.mgz` 先转成 NIfTI。

**先装好。** 从 itksnap.org 的 Downloads 页下载，三个系统都有。把程序的位置存成常量 `itksnap`（[6.1 节](#61-几种启动写法)）。先手动打开一次：它会问是否自动检查更新，选不检查，以后就不会弹出来挡住图像。三个系统的命令完全相同。

### 第 1 步：打开一张图

**三个系统相同**（直接执行）：

```text
"${itksnap}" -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz"
```

![ITK-SNAP 打开平均功能像](../images/view-itksnap-1.png)

`-g` 是主图像。这里是配准到结构像空间的平均功能像。

### 第 2 步：加上分割

**三个系统相同**（直接执行）：

```text
"${itksnap}" -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz" -s "${subjects_dir}/${sub}/mri/mask.nii.gz"
```

![脑掩膜作为分割叠加在上面](../images/view-itksnap-2.png)

`-s` 是分割，体素个数必须和主图像相同。这里用脑掩膜，看功能像有没有盖住整个大脑。

### 第 3 步：固定窗口和放大倍数

**三个系统相同**（直接执行）：

```bash
"${itksnap}" --geometry 1400x950+0+0 -z 2 \
  -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz" \
  -s "${subjects_dir}/${sub}/mri/mask.nii.gz"
```

![更大的窗口，切面放大](../images/view-itksnap-3.png)

| 参数 | 作用 |
| --- | --- |
| `--geometry 宽x高+左+上` | **窗口大小和位置**。高度照写的来，宽度会按画面的比例自动调整 |
| `-z 2` | 放大倍数：每毫米几个屏幕像素 |
| `-o 文件 …` | 再叠加几张图像 |
| `-l 文件` | 标签的名字和颜色 |
| `-w 文件` | 打开保存过的工作区，不能和 `-g`、`-s`、`-o`、`-l` 一起用 |

**要在 ITK-SNAP 里改分割时**，取消勾选“重新启动前关闭由 EasyQC 管理的查看器”，或者保存好再换条目，以免窗口被关掉。改动存在分割文件里，EasyQC 不知道，在备注里写一句。

## 6.8 白质纤维：mrview、Surf Ice、DSI Studio

检查纤维追踪的结果时，主要看纤维束的走向和位置是否合理：该到的皮层有没有到，有没有穿过脑室、跨到对侧，或者中途断掉。三个软件各有所长：

| 软件 | 擅长 | 能读的纤维文件 |
| --- | --- | --- |
| mrview（MRtrix3 自带） | 在切面上看纤维和解剖结构的关系 | `.tck` |
| Surf Ice | 透过皮层看纤维束的整体形状，画面适合做图 | `.tck`、`.trk` 等 |
| DSI Studio | 查看它自己重建的 `.fz`、`.fib.gz` 和纤维 | `.tt.gz`、`.trk`、`.tck` |

ISYB 没有扩散数据。本节用的纤维束取自 HCP1065 人群平均图谱（[Yeh, 2022](https://doi.org/10.1038/s41467-022-32595-4)，CC BY-SA 4.0，由 DSI Studio 自带的图谱文件转成 `.tck`），叠在 001 标准空间的图像上，只用来说明命令。`${tracts_dir}` 是存放纤维文件的文件夹，示例数据里是 `viewer_examples/tracts`；检查自己的数据时，纤维和底图要在同一个空间里。

### mrview

**先装好。** 按 [MRtrix3 网站](https://www.mrtrix.org/download/)的说明装：Linux 用 conda，macOS 用安装包或 conda，Windows 用 MSYS2。把 `mrview` 的位置存成常量 `mrview`（[6.1 节](#61-几种启动写法)）。Windows 上还要设 `HOME`，否则它一打开就退出（[11.3 节](11-faq.md#113-打开图像)）。三个系统的命令完全相同。

**第 1 步：打开一张图。** 需要几张时依次写在后面，用菜单 Image 切换：

**三个系统相同**（直接执行）：

```text
"${mrview}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

![mrview 打开标准空间的 T1 像](../images/view-mrview-1.png)

**第 2 步：载入纤维。** 切面上只看到纤维穿过的点，颜色表示方向：左右为红，前后为绿，上下为蓝。

**三个系统相同**（直接执行）：

```bash
"${mrview}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  -tractography.load "${tracts_dir}/CST.tck"
```

![轴位切面上，皮质脊髓束是左右两小簇](../images/view-mrview-2.png)

**第 3 步：三个切面、加厚纤维层、固定窗口。**

**三个系统相同**（直接执行）：

```bash
"${mrview}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  -mode 2 -size 1200,900 -position 0,0 -intensity_range 0,200 -focus 24,-20,20 \
  -tractography.load "${tracts_dir}/CST.tck" -tractography.slab 10 -tractography.thickness 0.2 \
  -tractography.load "${tracts_dir}/CC.tck" -tractography.slab 10
```

![三个切面上的皮质脊髓束和胼胝体](../images/view-mrview-3.png)

| 参数 | 作用 |
| --- | --- |
| `-mode 2` | 显示方式：1 单个切面，2 三个切面，4 多层排列 |
| `-size 宽,高`、`-position 左,上` | **画面大小和窗口位置** |
| `-intensity_range 小,大` | 显示范围 |
| `-focus x,y,z` | 光标停在这个坐标（毫米） |
| `-tractography.slab 10` | 显示切面前后共 10 毫米厚的纤维；`-1` 显示全部 |
| `-tractography.thickness`、`-tractography.opacity` | 线的粗细（−1 到 1）、不透明度（0 到 1） |
| `-overlay.load 文件`、`-overlay.opacity`、`-overlay.colourmap` | 叠加另一张图 |

**顺序有讲究**：图像写在最前面；`-tractography.…` 的选项写在它作用的那个 `-tractography.load` 后面。

### Surf Ice

**先装好。** 从 [NITRC](https://www.nitrc.org/projects/surfice/) 下载，解压即可，三个系统都有。把程序的位置存成常量 `surfice`（[6.1 节](#61-几种启动写法)）。三个系统的命令完全相同。

第 1 步只写文件；从第 2 步起用脚本，执行方式选“临时脚本”，语言 Python，“用这个程序运行”填 `${surfice}`。写法和 MRIcroGL 相近。

**第 1 步：打开一个皮层面。**

**三个系统相同**（直接执行）：

```text
"${surfice}" "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.pial.164k_fs_LR.surf.gii"
```

![Surf Ice 打开左侧软膜面](../images/view-surfice-1.png)

**第 2 步：载入纤维，让皮层透明。** 不透明时纤维藏在皮层里面，看不见。

**三个系统相同**（临时脚本，Python，程序填 `${surfice}`）：

```python
import gl
gl.meshload("{hcp_dir}/{sub}/MNINonLinear/{sub}.L.pial.164k_fs_LR.surf.gii")
gl.trackload("{tracts_dir}/AF_left.tck")
gl.shaderxray(0.7, 0.6)
```

![透过皮层看到左侧弓状束](../images/view-surfice-2.png)

`shaderxray` 的两个数都在 0 到 1 之间：第一个是皮层自己的不透明度，第二个是里面的纤维透出来多少。

**第 3 步：固定方向、颜色和粗细。**

**三个系统相同**（临时脚本，Python，程序填 `${surfice}`）：

```python
import gl
gl.meshload("{hcp_dir}/{sub}/MNINonLinear/{sub}.L.pial.164k_fs_LR.surf.gii")
gl.meshcolor(190, 190, 190)
gl.trackload("{tracts_dir}/AF_left.tck")
gl.trackprefs(20, 3, 0.5)
gl.shaderxray(0.5, 0.7)
gl.azimuthelevation(270, 10)
gl.backcolor(255, 255, 255)
gl.orientcubevisible(0)
gl.scriptformvisible(0)
```

![白底，左外侧，纤维加粗](../images/view-surfice-3.png)

| 行 | 作用 |
| --- | --- |
| `gl.trackprefs(20, 3, 0.5)` | 短于 20 毫米的不显示，线宽 3，颜色深浅变化 0.5 |
| `gl.azimuthelevation(270, 10)` | 从哪个方向看：270 是左外侧，90 是右外侧；后一个数是俯仰角 |
| `gl.meshcolor(…)`、`gl.backcolor(…)` | 皮层、背景的颜色 |
| `gl.orientcubevisible(0)`、`gl.scriptformvisible(0)` | 不显示方向块和脚本窗口 |

> 看不到纤维，左侧又写着 “Poor Quality”：画质设低了，透明不起作用。打开 Edit › Preferences，把 Quality 改成 Better。Linux 上用 Mesa 显卡驱动时，它第一次启动会自己设成低画质。

### DSI Studio

**先装好。** 从 [DSI Studio 网站](https://dsi-studio.labsolver.org/download.html)下载，三个系统都有。把程序的位置存成常量 `dsi_studio`（[6.1 节](#61-几种启动写法)）。先手动打开一次，读完许可协议再决定是否接受。它会登录 DSI Studio 的服务器；没有接受时，每次打开都先弹出协议，挡住图像。

它有两种打开方式：第 1 步直接打开文件；第 2 步起用 `--action=vis`，可以同时载入纤维、设好方向。三个系统的命令完全相同。

**第 1 步：打开一个文件。** 图像、`.fz`、`.fib.gz`、纤维都这样打开：

**三个系统相同**（直接执行）：

```text
"${dsi_studio}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

Windows 上 2026.7.25 版这样只打开起始页，看不到图像；直接用第 2 步的写法，只看图像时去掉 `--cmd`。macOS 上已经开着一个 DSI Studio 时，图像会交给它，开在它的主窗口后面；质控前先把它关掉。

**第 2 步：以图像为底，载入纤维。** 自己的扩散数据把 `--source` 换成重建结果 `.fz` 或 `.fib.gz`：

**三个系统相同**（直接执行）：

```bash
"${dsi_studio}" --action=vis --stay_open=1 \
  --source="${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  --cmd="open_tract,${tracts_dir}/CST.tck"
```

**第 3 步：固定方向和放大倍数。**

**三个系统相同**（直接执行）：

```bash
"${dsi_studio}" --action=vis --stay_open=1 \
  --source="${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  --cmd="open_tract,${tracts_dir}/CST.tck+set_view,1+set_zoom,1"
```

| 部分 | 作用 |
| --- | --- |
| `--action=vis --source=…` | 打开查看窗口，底图是这个文件 |
| `--cmd="…"` | 窗口打开后依次执行的操作：操作之间用 `+` 连接，操作和它的参数之间用逗号。所以路径里不能有 `+` 和逗号 |
| `open_tract,文件` | 载入纤维 |
| `set_view,1` | 观看方向：0 矢状，1 冠状，2 轴位 |
| `set_zoom,1` | 放大倍数 |
| `--stay_open=1` | 执行完以后窗口留着。不写就会马上退出。“运行输出”里说不认识它，不用管 |

带 `--action=vis` 时，要等十来秒才出窗口。

## 6.9 文件夹、图片和网页

不是所有检查都要打开专门的看图软件。文件夹、图片和网页用系统自带的程序就行，评分照样记在 EasyQC 里。三个系统的命令名字不同：Linux 是 `xdg-open`，macOS 是 `open`，Windows 是 `explorer`；后面的路径写法一样，Windows 上也写 `/`，EasyQC 会替 `explorer` 换成 `\`。

这几个命令把文件交给别的程序后自己就退出，**打开的窗口 EasyQC 关不掉**，要手动关。条目多时，网页改用下面第二种写法。Linux 上同时用着几个桌面（本机屏幕、VNC）时，窗口可能开在另一个桌面上，见[常见问题](11-faq.md#113-打开图像)。

Windows 第一次打开 `.png` 或 `.html` 时可能会问“你要如何打开这个文件？”。先在文件夹里双击一个，选好程序并勾选“始终使用”，再开始质控。

### 文件夹：处理有没有跑完

**Linux**（直接执行）：

```text
xdg-open "${subjects_dir}/${sub}"
```

**macOS**（直接执行）：

```text
open "${subjects_dir}/${sub}"
```

**Windows**（直接执行）：

```text
explorer "${subjects_dir}/${sub}"
```

![文件管理器打开这名被试的结果文件夹](../images/view-folder.png)

用来检查处理有没有跑完、关键文件在不在。这也说明模块不一定要看图：任何“打开某个东西、记下一个判断”的检查都可以这样配。

### 图片：看流程生成的检查图

很多流程会输出 PNG、SVG 检查图。每条一张时，把路径写成占位符：

**Linux**（直接执行）：

```text
xdg-open "${pictures_dir}/${easyqcid}.png"
```

**macOS**（直接执行）：

```text
open "${pictures_dir}/${easyqcid}.png"
```

**Windows**（直接执行）：

```text
explorer "${pictures_dir}/${easyqcid}.png"
```

![图片查看器打开这一条的检查图](../images/view-picture.png)

想让 EasyQC 在换条目时关掉上一张，直接写看图程序的名字，例如 GNOME 桌面的 `eog "…"`。

### 网页：fMRIPrep、QSIPrep、MRIQC 的报告

**Linux**（直接执行）：

```text
xdg-open "${reports_dir}/${easyqcid}.html"
```

**macOS**（直接执行）：

```text
open "${reports_dir}/${easyqcid}.html"
```

**Windows**（直接执行）：

```text
explorer "${reports_dir}/${easyqcid}.html"
```

默认浏览器会把每条开成一个标签页，越积越多。写浏览器的名字，加上 `--new-window`，每条开一个新窗口：

**三个系统相同**（直接执行）：

```text
"${browser}" --new-window "${reports_dir}/${easyqcid}.html"
```

![浏览器打开这一条的网页](../images/view-web.png)

`${browser}` 是浏览器的位置（[6.1 节](#61-几种启动写法)），Firefox、Chrome、Edge 都认 `--new-window`。浏览器已经开着时，新窗口归原来的浏览器管，EasyQC 仍然关不掉它；只想看一个窗口时，先关掉别的浏览器窗口再启动质控。

| 流程 | 报告在哪里 | 命令 |
| --- | --- | --- |
| fMRIPrep | 输出目录下 `sub-001.html` | `"${browser}" --new-window "${fmriprep_dir}/sub-${sub}.html"` |
| QSIPrep | 输出目录下 `sub-001.html` | `"${browser}" --new-window "${qsiprep_dir}/sub-${sub}.html"` |
| MRIQC | 输出目录下 `sub-001_T1w.html` | `"${browser}" --new-window "${mriqc_dir}/${report_name}"` |

报告里的图是相对路径，HTML 文件要和它旁边的 `figures` 文件夹在一起。放在网上的报告同样打开，把路径换成网址即可，例如 `"${browser}" --new-window "https://…/sub-${sub}.html"`。

MRIQC 的 `group_T1w.tsv` 里有每条的指标，可以合并进名单（[4.5 节](04-lists.md#45-写入质控总名单)），再用它筛选出要重点看的。

## 6.10 conda 环境和 Docker

### conda 环境里的程序

多数情况**不用激活环境，写环境里那个程序的完整路径就行**。先在终端里激活环境，再查出位置：

```bash
conda activate mriqc
which mriqc          # Windows: where mriqc
```

| 系统 | 环境 `qc` 里的 Python | 环境里的其他程序 |
| --- | --- | --- |
| Linux | `/home/me/miniconda3/envs/qc/bin/python` | `/home/me/miniconda3/envs/qc/bin/…` |
| macOS | `/Users/me/miniconda3/envs/qc/bin/python` | `/Users/me/miniconda3/envs/qc/bin/…` |
| Windows | `C:/Users/me/miniconda3/envs/qc/python.exe` | `C:/Users/me/miniconda3/envs/qc/Scripts/….exe` |

三种写法，下面以 Linux 为例，其他系统换成上表的位置：

| 写法 | 命令 | 适合 |
| --- | --- | --- |
| 完整路径（直接执行） | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes "${t1}"` | 大多数 Python 程序 |
| `conda run`（直接执行） | `/home/me/miniconda3/bin/conda run --no-capture-output -n mriqc mriqc --version` | 程序要求环境已激活。`--no-capture-output` 让输出实时显示 |
| 先激活再运行（Shell） | `. /home/me/miniconda3/etc/profile.d/conda.sh && conda activate mriqc && mriqc …`；Windows 批处理：`call C:\Users\me\miniconda3\condabin\conda.bat activate mriqc && mriqc …` | 一段里要运行环境里的几个程序 |

运行自己写的检查脚本也一样：`/home/me/miniconda3/envs/qc/bin/python /home/me/scripts/plot_fd.py "${confounds}"`。脚本可以画一张图、弹一个窗口，EasyQC 把它当成普通的查看器。

FSL 装成的 conda 环境例外：`conda run` 不会设 `FSLDIR`，它的命令行工具仍然要按 [5.7 节](05-modules.md#57-程序怎样找到环境变量怎样传进去)的办法 2。

### 用 Docker 里的程序处理这一条

例如为当前条目运行 MRIQC。

**Linux**（Shell 执行）：

```bash
docker run --rm --init -u "$(id -u):$(id -g)" -e HOME=/work/home \
  -v "${bids_dir}":/data:ro -v "${mriqc_dir}":/out -v "${work_dir}":/work \
  nipreps/mriqc:24.0.2 /data /out participant \
  --participant-label ${sub} -m T1w --no-sub -w /work
```

**macOS、Windows**（直接执行）。Docker Desktop 写出的文件本来就归你，不用 `-u` 和 `HOME`：

```bash
docker run --rm --init \
  -v "${bids_dir}:/data:ro" -v "${mriqc_dir}:/out" -v "${work_dir}:/work" \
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

容器里带界面的软件（例如装了 FreeSurfer 的镜像里的 Freeview）在 Linux 上还要把显示传进去，加上 `-e DISPLAY="$DISPLAY" -v /tmp/.X11-unix:/tmp/.X11-unix:ro`，并先运行一次 `xhost +si:localuser:"$(id -un)"`。能在本机安装时，直接装更省事。

Singularity / Apptainer 的写法类似，超算上常用：

```bash
apptainer exec -B ${bids_dir}:/data:ro /opt/images/freesurfer.sif freeview -v "/data/sub-${sub}/anat/sub-${sub}_T1w.nii.gz"
```

## 6.11 打不开时先查什么

| 现象                   | 先看                                                             |
| ---------------------- | ---------------------------------------------------------------- |
| 找不到程序，退出码 127 | 程序名写全路径，或按 [5.7 节](05-modules.md#57-程序怎样找到环境变量怎样传进去)补环境                |
| 打开后马上消失         | 调试窗口的“运行输出”；常见是缺 `FREESURFER_HOME` 之类的变量  |
| 打开了，但说找不到文件 | “展开结果”里的路径，逐段对照；常量改了吗，这一条的列对吗       |
| 路径在空格处断开       | 给整段路径加双引号                                               |
| `source: not found`  | 写成 `.`，或放进 `bash -c '…'`                              |
| 场景打开了但没有图     | 新场景和模板的文件夹深度不同（[6.5 节](#65-connectome-workbenchwb_view)）                           |
| 换条目后旧窗口不关     | 勾选“重新启动前关闭……”；不要通过 `open`、`xdg-open` 启动 |
| 关了窗口，容器还在     | `docker run` 加 `--init`                                     |

## 6.12 用自己的代码画图

没有现成的检查图时，让模块运行一小段代码，当场画出来。执行方式选“临时脚本”，再选语言（[5.6 节](05-modules.md#56-四种执行方式)）。下面三段做同一件事：读 ISYB 的头动文件 `rest_mc.1D`（每个时间点一行，前三列是转动，后三列是平移），画成曲线，看有没有突然的跳动。

![两排曲线：上面是转动，下面是平移](../images/view-plot.png)

代码三个系统相同，只有“用这个程序运行”填的不同：

| 语言 | Linux | macOS | Windows |
| --- | --- | --- | --- |
| Python（要装有 matplotlib） | `/home/me/miniconda3/envs/qc/bin/python` | `/Users/me/miniconda3/envs/qc/bin/python` | `C:/Users/me/miniconda3/envs/qc/python.exe` |
| MATLAB | `matlab` | `/Applications/MATLAB_R2023b.app/bin/matlab` | `matlab` |
| R | `Rscript` | `Rscript` | `C:/Program Files/R/R-4.3.1/bin/Rscript.exe` |

**Python**：

```python
import matplotlib.pyplot as plt
import numpy as np

mc = np.loadtxt("${ccs_dir}/${sub}/${moddir}/rest_mc.1D")
fig, (top, bottom) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
top.plot(mc[:, :3])
top.set(title="${easyqcid}", ylabel="rotation (deg)")
top.legend(["roll", "pitch", "yaw"])
bottom.plot(mc[:, 3:])
bottom.set(xlabel="volume", ylabel="shift (mm)")
bottom.legend(["superior", "left", "posterior"])
plt.show()
```

没有弹出窗口、程序也没有报错时，是这个 Python 缺少显示图形的部件，运行 `pip install PyQt6` 装上。

**MATLAB**。Windows 上要用 R2020a 或更新的版本：更早的版本按系统编码读代码，代码或路径里有中文时会变成乱码。

```matlab
mc = load('-ascii', '${ccs_dir}/${sub}/${moddir}/rest_mc.1D');
figure('Position', [100 100 1000 600]);
subplot(2, 1, 1); plot(mc(:, 1:3)); ylabel('rotation (deg)');
title('${easyqcid}', 'Interpreter', 'none'); legend('roll', 'pitch', 'yaw');
subplot(2, 1, 2); plot(mc(:, 4:6)); ylabel('shift (mm)'); xlabel('volume');
legend('superior', 'left', 'posterior');
```

**R**：

```r
mc <- as.matrix(read.table("${ccs_dir}/${sub}/${moddir}/rest_mc.1D"))
par(mfrow = c(2, 1), mar = c(4, 4, 2, 1))
matplot(mc[, 1:3], type = "l", lty = 1, main = "${easyqcid}", xlab = "", ylab = "rotation (deg)")
legend("bottomleft", c("roll", "pitch", "yaw"), col = 1:3, lty = 1, bty = "n")
matplot(mc[, 4:6], type = "l", lty = 1, xlab = "volume", ylab = "shift (mm)")
legend("bottomleft", c("superior", "left", "posterior"), col = 1:3, lty = 1, bty = "n")
```

关掉图形窗口，程序就结束；换条目时由 EasyQC 关掉。代码较长、几个模块都要用时，存成脚本文件，模块里只写一行，例如 `python3 /data/ISYB/scripts/plot_motion.py "${ccs_dir}/${sub}/${moddir}/rest_mc.1D"`。

## 6.13 加快打开

点“下一个”以后要等的，几乎都是看图软件自己启动和读文件的时间。下面是用 ISYB 量的，单位是秒，从点下去到画面不再变化；“第一条 / 之后”：

| 打开什么 | Windows | macOS | Linux |
| --- | --- | --- | --- |
| MRIcroGL，一张图 | 2.0 / 2.6 | 2.4 / 2.6 | 1.5 / 1.6 |
| Freeview，一张图 | 7.2 / 3.5 | 2.5 / 2.6 | 2.1 / 2.3 |
| Freeview，加四个皮层面 | 11.5 / 12.4 | 9.2 / 10.0 | 14.7 / – |
| Freeview，再加分区 | 14.1 / 15.2 | 11.3 / 12.1 | 14.9 / – |
| Freeview，再加掩膜和窗口参数 | 17.2 / 18.5 | 17.8 / 17.8 | 22.3 / – |
| wb_view，一张图 | 8.3 / 8.7 | 2.2 / 1.9 | 1.9 / 1.9 |
| wb_view，一张图，`-style Fusion` | 3.6 / 4.3 | 1.8 / 1.8 | 1.7 / 2.0 |
| wb_view，配准的场景 | 11.3 / 11.6 | 11.2 / 9.2 | 4.3 / 4.1 |
| wb_view，配准的场景，`-style Fusion` | 6.8 / 7.4 | 和上一行相同 | 4.0 / 4.2 |
| wb_view，统计图的场景，`-style Fusion` | 5.0 / 5.4 | 2.2 / 2.2 | 2.8 / 2.5 |
| FSLeyes，一张图 | 11.0 / 2.3 | 7.2 / 8.1 | 2.4 / 3.4 |
| ITK-SNAP，一张图 | 2.6 / 3.4 | 2.7 / 2.2 | 2.5 / 1.7 |
| mrview，一张图 | 1.1 / 1.4 | 0.9 / 0.5 | 0.3 / 0.4 |
| Surf Ice，一个皮层面 | 1.1 / 1.6 | 1.3 / 1.1 | 0.6 / 0.8 |

Windows 是 Ryzen 7 4800H 笔记本（Freeview、FSLeyes 在 WSL 里），macOS 是 M1 Max，Linux 是 Xeon 6330 服务器的 VNC 远程桌面，图像由处理器画，不用显卡。所以三列之间不能比快慢，要看同一列里哪种写法省时间。

“–”是没有量准：这台 Linux 上的 Freeview 6.0 先显示图像，停几秒再画皮层面，测量在中间就结束了。用文章案例的同样几个文件连看五条，每条 18 到 24 秒。

- **只载入这项检查要看的。** Freeview 的四个皮层面、分区、掩膜各要几秒，加在一起从两三秒变成 20 秒左右。只看头动，用 MRIcroGL 或 Freeview 第 1 步；看重建时再用第 4 步。
- **Windows 上 wb_view 加 `-style Fusion`**，每条省四五秒。
- **条目很多时，先用快的模块筛一遍。** 一条同时打开两个软件，要等的是慢的那个。先用只开原图的模块去掉明显不合格的，再让慢的模块只看剩下的（[5.3 节](05-modules.md#53-检查哪些条目)）。
- **第一条慢是正常的。** 刚开机时 WSL 自己要先启动。开始质控前先随便打开一条，之后就快了。
- **关掉会弹出来的窗口。** ITK-SNAP 的检查更新、DSI Studio 的许可协议，先手动打开一次处理好。
- **MATLAB 每条都要重新启动**，要几秒到几十秒。条目多时换成 Python 或 R，一秒左右。

想知道自己的模块要多久：调试窗口里点“运行”，看画面出来要几秒，再去掉一个文件比一比。

> **核对情况。** 下面这些由 EasyQC 启动，逐条看过画面；macOS 上配准的场景是在终端里看的。
>
> - **Linux**（Ubuntu 22.04）：FreeSurfer 6.0.0 的 Freeview、MRIcroGL 1.2、wb_view 1.5.0、FSL 6.0.7 的 FSLeyes、ITK-SNAP 4.6.0、mrview 3.0.8、Surf Ice 1.0、图片查看器、Chrome，以及 Python 和 R 的画图代码。在一台 Ubuntu 24.04 上还看过：2026 年 12 月源码的 Freeview、文件管理器、“检查功能像到结构像的配准”、Octave 的画图代码。
> - **macOS**（15.5，Apple 芯片）：Freeview 7.3.2、MRIcroGL 1.2、wb_view 2.0.1、FSLeyes 1.20.2、ITK-SNAP 4.6.0、mrview 3.0.8、Surf Ice 1.0、Finder、预览、Chrome，以及 Python 和 R 的画图代码。
> - **Windows**（10 22H2）：WSL 里的 Freeview 7.4.1 和 FSLeyes 1.20.2，MRIcroGL 1.2、wb_view 2.2.1、ITK-SNAP 4.6.0、mrview 3.0.8、Surf Ice 1.0、资源管理器、用 Chrome 打开网页，以及 R 和 MATLAB R2019b 的画图代码。
>
> DSI Studio 在 Ubuntu 24.04 上核对过打开图像和载入纤维，方向和放大倍数按它的源码写成；macOS 和 Windows 上停在许可协议的窗口，没有看到图像。Freeview 用到的参数，6.0 版只缺 `edgecolor=overlay`（[6.2 节](#第-3-步加上分区颜色和灰度)）。MATLAB R2026b 的临时脚本在 Linux 上核对过启动、变量替换、报错和画图。`conda run`、FSL 的设置脚本、Docker 的 `--init` 和 `-u` 在 Ubuntu 上核对过。
>
> 没有核对过的：Windows 上用 `explorer` 打开图片和网页（停在“你要如何打开这个文件？”），FSLeyes 第 3 步去掉窗口参数后的写法，macOS 和 Windows 上“检查功能像到结构像的配准”和不用场景的统计图、只替换文件名的 PowerShell 写法、conda 和 Docker 的写法，Windows 上 Python 的画图代码，MATLAB 关掉图形窗口后自动退出，`bash -lc 'module load …'`，FreeSurfer 处理工具的 `bash -c` 写法，容器里带界面的软件，Apptainer。
