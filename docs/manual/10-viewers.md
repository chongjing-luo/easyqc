# 10 查看器配置

常用查看器的命令写法如下。命令写在模块的命令组中（[第 9 章](09-modules.md) 9.7 节），每个示例注明执行方式。查看器的参数以各软件的官方文档为准，示例中的路径和列名替换成自己的。

示例假设名单和常量如下：

| 名字 | 类型 | 示例值 |
|---|---|---|
| `DATA_ROOT` | 常量 | `/data/study` |
| `SUBJECTS_DIR` | 常量 | `/data/study/derivatives/freesurfer` |
| `FREESURFER_HOME` | 常量 | `/opt/freesurfer` |
| `FSLDIR` | 常量 | `/home/user/fsl` |
| `CONDA` | 常量 | `/home/user/miniconda3/bin/conda` |
| `easyqcid` | 名单列 | `sub-01_ses-01` |
| `t1_path` | 名单列 | `/data/study/sub-01_ses-01/anat/T1w.nii.gz` |
| `mask_path` | 名单列 | `/data/study/sub-01_ses-01/anat/brain_mask.nii.gz` |
| `fs_subject` | 名单列 | `sub-01_ses-01` |

路径中可能有空格时，给占位符加双引号，例如 `"{t1_path}"`。

## 10.1 准备工作

1. 在终端中运行一次命令，确认查看器能打开图像。
2. EasyQC 默认读取终端的环境变量，终端里能直接运行的程序，命令中一般直接写程序名即可。仍报"找不到程序"或启动后立即退出时，原理和解决方法见 10.11 节；通过 Docker 运行见 10.12 节。
3. 在模块调试窗口中选一个条目，查看"展开结果"，点"运行"试打开。

## 10.2 MRIcroGL

打开一个图像（直接执行）：

```text
MRIcroGL "{t1_path}"
```

macOS 上写程序本身的路径，这样"重新启动前关闭由 EasyQC 管理的查看器"能关闭上一条的窗口：

```text
/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL "{t1_path}"
```

叠加半透明的脑掩膜，用 MRIcroGL 的 Python 脚本。EasyQC 的 `SCRIPT` 写法把第一行作为查看器命令，其余各行写入一个临时脚本文件，再把脚本文件传给查看器：

```text
SCRIPT MRIcroGL
import gl
gl.resetdefaults()
gl.loadimage("{t1_path}")
gl.overlayload("{mask_path}")
gl.opacity(1, 40)
```

脚本中的占位符同样替换为当前条目的值。脚本文件在查看器退出后删除。

## 10.3 Freeview

查看 T1 像和脑掩膜（直接执行）：

```text
freeview -v "{t1_path}" "{mask_path}":colormap=heat:opacity=0.4
```

查看 FreeSurfer 的白质面和软膜面：

```text
freeview -v {SUBJECTS_DIR}/{fs_subject}/mri/T1.mgz -f {SUBJECTS_DIR}/{fs_subject}/surf/lh.white:edgecolor=blue {SUBJECTS_DIR}/{fs_subject}/surf/lh.pial:edgecolor=red {SUBJECTS_DIR}/{fs_subject}/surf/rh.white:edgecolor=blue {SUBJECTS_DIR}/{fs_subject}/surf/rh.pial:edgecolor=red
```

Freeview 靠环境变量 `FREESURFER_HOME` 找到自己的库和资源文件，它的 `bin` 目录也要在 `PATH` 中：FreeSurfer 6.0 的 `freeview` 是一个脚本，会再按名字调用同目录的 `freeview.bin`，只写完整路径会报 `freeview.bin: Command not found`。`~/.bashrc` 中已经设置好这两项时，EasyQC 会读到，直接写 `freeview` 即可。没有设置，或模块要给别人用时，在命令中设置（Shell）：

```text
export FREESURFER_HOME="{FREESURFER_HOME}" && export PATH="$FREESURFER_HOME/bin:$PATH" && freeview -v "{t1_path}" "{mask_path}":colormap=heat:opacity=0.4
```

详见 10.11 节。

## 10.4 FSLeyes

查看 T1 像，并以红色、40% 不透明度叠加掩膜（直接执行）：

```text
fsleyes "{t1_path}" "{mask_path}" -cm red -a 40
```

FSLeyes 装在 conda 环境中时（FSL 6.0.6 起整个 FSL 就装成一个 conda 环境），写该环境中程序的完整路径。FSLeyes 不需要 `FSLDIR` 等环境变量，写完整路径即可（直接执行）：

```text
/home/user/fsl/bin/fsleyes "{t1_path}"
```

FSL 的命令行工具（`bet`、`fslinfo`、`slicer` 等）只写完整路径不够，见 10.11 节。

## 10.5 ITK-SNAP

查看图像和分割（直接执行）：

```text
itksnap -g "{t1_path}" -s "{seg_path}"
```

## 10.6 Connectome Workbench（wb_view）

直接打开几个文件（直接执行）：

```text
wb_view "{func_path}" "{t1_mni_path}" "{lh_pial_path}" "{rh_pial_path}"
```

wb_view 不需要环境变量。不在启动 EasyQC 时的 `PATH` 中时，写完整路径即可，例如 `/opt/workbench/bin_linux64/wb_view`（10.11 节）。

用场景文件固定视图：先为第一个条目调好视图并保存场景文件，把场景中这个条目的编号替换为占位标记（例如 `SUBJECT_ID`），作为模板保存，模板路径设为常量 `SCENE_TEMPLATE`。打开每个条目时，用 Shell 执行方式生成这一条的场景文件并加载：

```text
sed "s/SUBJECT_ID/{easyqcid}/g" "{SCENE_TEMPLATE}" > /tmp/easyqc_{easyqcid}.scene && wb_view -scene-load /tmp/easyqc_{easyqcid}.scene 1
```

生成场景和打开查看器有先后关系，必须写在同一个 Shell 命令组中。

## 10.7 HTML 报告

fMRIPrep、QSIPrep、MRIQC 等生成的 HTML 报告用浏览器打开。用系统默认浏览器（Shell 或直接执行均可）：

| 系统 | 命令 |
|---|---|
| Linux | `xdg-open "{DATA_ROOT}/derivatives/qsiprep/{subject}.html"` |
| macOS | `open "{DATA_ROOT}/derivatives/qsiprep/{subject}.html"` |
| Windows（Shell） | `start "" "{DATA_ROOT}\derivatives\qsiprep\{subject}.html"` |

`xdg-open`、`open`、`start` 把文件交给浏览器后立即退出，EasyQC 无法关闭打开的浏览器标签页。需要每条自动关闭时，直接调用浏览器程序，例如：

```text
firefox --new-window "{DATA_ROOT}/derivatives/qsiprep/{subject}.html"
```

## 10.8 图片和文件夹

上游流程生成的 PNG、SVG 等检查图，或者整个输出文件夹，用系统默认程序打开：

| 系统 | 命令 |
|---|---|
| Linux | `xdg-open "{qc_png}"` |
| macOS | `open "{qc_png}"` |
| Windows | `explorer "{qc_png}"` |

Windows 的 `explorer` 一般在打开成功后返回非零退出码，这时质控窗口底部的状态显示为失败，文件已正常打开（据 Windows 的一般行为，未在 Windows 实机核对）。

## 10.9 一个模块打开多个查看器

一个模块可以有多个命令组，启动时按顺序全部运行，例如：

| 命令组 | 执行方式 | 命令 |
|---|---|---|
| 命令组 1 | 直接执行 | `fsleyes "{t1_path}" "{mask_path}" -cm red -a 40` |
| 命令组 2 | 直接执行 | `firefox --new-window "{report_path}"` |

各命令组是独立的进程，同时启动，不等待前一组结束。有先后依赖的命令（例如先生成文件再打开）写在同一个 Shell 命令组中，用 `&&` 连接。

## 10.10 检查命令

| 现象 | 检查 |
|---|---|
| 提示找不到程序 | 在命令中写查看器的完整路径（10.1 节）；程序在 conda 环境或容器中时见 10.11、10.12 节 |
| 终端里能用，EasyQC 里不行 | 在"设置 › 环境变量"中看是否读取成功，用"查看变量…"核对 `PATH` 等变量，见 10.11 节 |
| `source: not found` | Linux 的 Shell 方式用 `/bin/sh`，Ubuntu、Debian 上不认识 `source`：改写为 `.`，或用 `bash -c '…'`（10.11 节） |
| 报找不到 `/bin/fslhd`、`/bin/remove_ext` 等以 `/bin/` 开头的文件 | 程序需要的环境变量（如 `FSLDIR`、`FREESURFER_HOME`）没有设置：在命令中先设置环境，或写在"设置 › 环境变量"中（10.11 节方法 2、方法 4） |
| 关闭质控窗口或换条目后，`docker ps` 中容器仍在运行 | `docker run` 没有加 `--init`（10.12 节）。已残留的容器用 `docker rm -f 容器名` 删除 |
| 查看器打开后立即退出 | 质控窗口底部点"调试"，在"运行输出"中查看查看器的报错；在终端中运行"展开结果"中的命令 |
| 查看器打开了但找不到文件 | 在调试窗口的"展开结果"中检查路径；确认常量和名单中这一条的路径列正确 |
| 路径被拆开 | 给占位符加双引号 |
| 每换一条，旧窗口不关闭 | 勾选模块的"重新启动前关闭由 EasyQC 管理的查看器"；命令通过 `open`、`xdg-open` 等启动时改为直接调用程序 |

## 10.11 终端里能用、EasyQC 里报错：原理和解决方法

### 原理

**一个程序要运行起来，需要两样东西。**

| 需要 | 靠什么 | 缺了时的报错 |
|---|---|---|
| 找到程序本身 | `PATH` 中的目录，或命令中写的完整路径 | `No such file or directory: '程序名'`，EasyQC 记为退出码 127 |
| 找到程序运行时要用的库、配置和数据 | 有的程序按自己所在的位置去找；有的程序靠环境变量，例如 FSL 的 `FSLDIR`、FreeSurfer 的 `FREESURFER_HOME` | 程序启动后立即退出，报找不到某个文件，例如 `/bin/fslhd: not found`（`$FSLDIR` 为空，路径只剩后半截） |

**终端里能用，是因为终端做过设置。** 打开终端时，bash 会执行 `~/.bashrc`。其中的 `export PATH=…`、`export FREESURFER_HOME=…`、`source …/SetUpFreeSurfer.sh`，以及超算上的 `module load`，把这两样东西都准备好了。这些设置只在这个终端里有效。

**EasyQC 怎样得到这些设置。** EasyQC 启动时，在后台按打开终端的方式运行你的 shell，读取它设置好的环境变量，供外部命令（查看器命令、名单"代码生成"的 Shell 代码）使用。因此，终端里能直接运行的程序，一般在命令中直接写程序名即可，从桌面图标启动 EasyQC 时也一样。

| 启动 EasyQC 的方式 | 外部命令得到的变量 |
|---|---|
| 桌面图标、应用菜单、文件管理器中双击 | 以终端设置（`~/.bashrc` 等）中的值为准，其余沿用桌面会话的变量 |
| 在终端中运行 `./start.sh` 或 `easyqc` | 以这个终端里已有的值为准（例如刚用 `module load` 换过版本），只补上缺少的变量；`PATH` 中缺少的目录加在最后 |

- 只有外部命令使用读到的变量，EasyQC 自己的环境不变。
- 已有的 `DISPLAY` 不会被替换，查看器总是显示在 EasyQC 所在的屏幕上。
- 同一个变量有多个来源时，优先级从高到低：命令中写的 `export`；"设置 › 环境变量"中的代码；同一处的环境文件；上表中的规则。自己写的代码和文件总是优先，从终端启动 EasyQC 时也一样。
- 设置写在哪个文件中，因人和系统而异，EasyQC 不去猜文件名，而是把 `$SHELL` 指定的 shell 按两种方式各运行一次，由 shell 自己决定读哪些文件：

  | 方式 | bash 读 | zsh 读 |
  |---|---|---|
  | 打开终端窗口 | `~/.bashrc` | `~/.zshrc` |
  | 登录（如 SSH 登录、桌面登录） | `~/.bash_profile` 或 `~/.profile` | `~/.zprofile`、`~/.zshrc`、`~/.zlogin` |

  两种方式的结果合在一起。同一个变量两处的值不同时，以该系统终端的习惯为准：Linux 为终端窗口方式，macOS 为登录方式。tcsh 和 fish 同样处理。
- Windows 的图标和终端使用同一套环境变量，EasyQC 读取的是系统和用户环境变量的当前值，新增的变量不必重新启动 EasyQC 就能用。
- 修改 `~/.bashrc` 后，在"设置 › 环境变量"中点"重新读取"，或重新启动 EasyQC。同一处可以关闭这项功能，"查看变量…"列出每个变量的值和来源（[第 14 章](14-settings.md) 14.6 节）。

下面这些**读不到**，在命令中不能使用：

- 没有 `export` 的变量（`~/.bashrc` 中只写了 `FREESURFER_HOME=…`）；
- 别名（`alias freeview=…`），用 `type 程序名` 可以看出命令是不是别名；
- shell 函数，包括超算的 `module` 命令本身。写在 `~/.bashrc` 或"设置 › 环境变量"的代码中的 `module load` 的结果可以读到；
- 只在某个终端窗口中临时设置、没有写进启动文件的变量（从那个终端启动 EasyQC 时除外）。

另外：

- **Shell 执行方式本身不读 `~/.bashrc`。** Linux 和 macOS 上 Shell 方式用 `/bin/sh -c` 运行命令，它得到上面读到的变量，但不认别名和 shell 函数。Ubuntu、Debian 上 `/bin/sh` 是 dash，不认识 `source`。
- **`start.sh` 会激活 EasyQC 自己的 `.venv`**，把它放在 `PATH` 最前面。命令中直接写 `python` 时，用的是 EasyQC 的 Python，不是自己环境里的。

**不同程序需要的不同。** 下表是常见程序的情况：

| 程序 | 只写完整路径 | 还需要 |
|---|---|---|
| wb_view、wb_command | 可以 | — |
| FSLeyes | 可以 | — |
| MRIQC 等装在 conda 环境中的 Python 程序 | 可以 | — |
| FSL 命令行工具（`bet`、`fslinfo`、`slicer` 等） | 不行 | `FSLDIR`，再执行 `$FSLDIR/etc/fslconf/fsl.sh` |
| FreeSurfer 的 `freeview` | 不行 | `FREESURFER_HOME`，并把 `$FREESURFER_HOME/bin` 加进 `PATH` |
| FreeSurfer 的处理工具（`mri_convert`、`recon-all` 等） | 不行 | `FREESURFER_HOME`，再执行 `$FREESURFER_HOME/SetUpFreeSurfer.sh` |

### 解决方法

先确认"设置 › 环境变量"显示已读取。再在模块的调试窗口中选一个条目，点"运行"，看"运行输出"中的报错；点"环境变量…"可以核对程序得到的 `PATH` 等变量（[第 9 章](09-modules.md)"调试窗口"）：

| 报错 | 原因 | 用哪种方法 |
|---|---|---|
| `No such file or directory: '程序名'`，退出码 127 | 找不到程序 | 方法 1 |
| 找不到某个文件（常见的是以 `/bin/` 开头的路径）、缺少库，或程序启动后立即退出 | 程序要的环境变量没有设置 | 方法 2、方法 3 或方法 4 |
| `source: not found` | Shell 方式用的 `/bin/sh` 不认识 `source` | 方法 2 中的写法 |

**方法 1：写完整路径**（直接执行）。完整路径在终端中用 `which 程序名` 查找（Windows 为 `where 程序名`），可以设为常量：

```text
/opt/workbench/bin_linux64/wb_view "{t1_path}"
/home/user/miniconda3/envs/mriqc/bin/mriqc --version
```

需要激活 conda 环境的程序，用 `conda run`（直接执行），`conda` 本身也写完整路径：

```text
"{CONDA}" run --no-capture-output -n mriqc mriqc --version
```

`--no-capture-output` 让程序的输出实时显示在"运行输出"中。`conda run` 只激活环境，不执行软件自己的设置脚本：FSL 装成的 conda 环境用 `conda run -p "{FSLDIR}" bet …` 仍然缺 `FSLDIR`，要用方法 2。

**方法 2：在命令中先设置环境，再运行程序**（Shell）。程序只要主目录变量和 `PATH` 时，`export` 这两项即可，例如 Freeview：

```text
export FREESURFER_HOME="{FREESURFER_HOME}" && export PATH="$FREESURFER_HOME/bin:$PATH" && freeview -v "{t1_path}"
```

要用一套工具（FSL 的命令行工具、FreeSurfer 的处理工具）时，`export` 主目录，再执行软件自带的设置脚本。设置脚本会一次设好其余的变量（例如 FSL 的 `FSLOUTPUTTYPE`，FreeSurfer 的 `PATH`、`SUBJECTS_DIR`、MNI 工具的路径），不必一个个设置。

FSL，为这一条生成去颅骨检查图并打开：

```text
export FSLDIR="{FSLDIR}" && . "$FSLDIR/etc/fslconf/fsl.sh" && export PATH="$FSLDIR/share/fsl/bin:$PATH" && bet "{t1_path}" "/tmp/{easyqcid}_brain" && slicer "{t1_path}" "/tmp/{easyqcid}_brain" -a "/tmp/{easyqcid}_bet.png" && xdg-open "/tmp/{easyqcid}_bet.png"
```

FreeSurfer 的处理工具。它的设置脚本按 bash 编写（可能用到 `source` 等），在 `/bin/sh` 下可能出错，整段用 `bash -c '…'` 运行：

```text
bash -c 'export FREESURFER_HOME="{FREESURFER_HOME}" SUBJECTS_DIR="{SUBJECTS_DIR}"; source "$FREESURFER_HOME/SetUpFreeSurfer.sh"; mri_convert "{t1_path}" "/tmp/{easyqcid}_T1.mgz"'
```

在 Shell 中激活 conda 环境：

```text
. /home/user/miniconda3/etc/profile.d/conda.sh && conda activate mriqc && mriqc --version
```

写法要点：

- 用 `.` 代替 `source`，或把整段放进 `bash -c '…'`；
- 超算上要用 `module load` 时，写 `bash -lc 'module load freesurfer && freeview -v "{t1_path}"'`。`-l` 让 bash 按登录 shell 启动，读取系统的配置后才有 `module` 命令（未在超算上用 EasyQC 核对）；
- 用到自己环境中的 Python 时，写那个 Python 的完整路径。

几个模块都要用同一段设置时，把它存为常量，例如常量 `FS_ENV` 的值为：

```text
export FREESURFER_HOME=/opt/freesurfer && export PATH="/opt/freesurfer/bin:$PATH"
```

命令中写 `{FS_ENV} && freeview -v "{t1_path}"`（Shell），换电脑时只改这个常量。常量的值原样代入命令；设置脚本用到 `source` 时，把常量和命令一起放进 `bash -c '…'`。

**方法 3：把设置写进 `~/.bashrc`。** 只在自己的电脑上用时最省事。例如 FreeSurfer：

```text
export FREESURFER_HOME=/opt/freesurfer
export PATH="$FREESURFER_HOME/bin:$PATH"
```

保存后在"设置 › 环境变量"中点"重新读取"，命令中直接写 `freeview`。

**方法 4：写在"设置 › 环境变量"的代码中。** 不想改 `~/.bashrc`，或只想让 EasyQC 用某个版本时用。内容和方法 3 相同，也可以写 `source …`、`module load …`，点"应用"后立即看到结果。已有现成的设置脚本时，把它填在"环境文件"中。写法和报错的处理见[第 14 章](14-settings.md) 14.6 节。

例如超算上：

```text
module load freesurfer fsl
```

**给别人用的模块，以及需要复现的命令，用方法 1 或方法 2。** 方法 3、方法 4 只在本机有效，换一台电脑可能找不到程序；调试窗口的"展开结果"会对这样的程序注明"靠本机的环境变量设置找到"。

"设置 › 环境变量"显示没有读到时：

| 提示 | 处理 |
|---|---|
| 启动设置超过 10 秒没有执行完 | `~/.bashrc`、`~/.profile` 等文件中有很慢或等待输入的命令。移到只在需要时执行的地方，再点"重新读取" |
| 提前退出 | `~/.bashrc`、`~/.profile` 等文件中有 `exit`，或用 `exec` 换成了别的程序 |

### 核对情况

- 读取终端环境、环境文件和代码：在 Linux 上用 bash、zsh、tcsh、fish 核对过，包括不经过终端启动 EasyQC，以及 `freeview` 再调用 `freeview.bin` 这类脚本。Windows 的批处理部分只在 Linux 上用 Wine 核对过；Windows 和 macOS 未在实机核对。
- Ubuntu 上用 EasyQC 的启动代码核对过：
  - 写完整路径：FSLeyes 1.13、conda 环境中的 MRIQC 24.0.2，以及 `conda run`；
  - 方法 2：FSL 6.0.7，以及在 Shell 中激活 conda 环境；
  - `source` 在 `/bin/sh` 下报错；
  - 只写完整路径时，FSL 命令行工具报 `/bin/fslhd: not found`；
  - EasyQC 关闭命令时（关闭质控窗口，或勾选"重新启动前关闭由 EasyQC 管理的查看器"后换条目），环境中的程序一并关闭。
- 在超算上确认过：wb_view 写完整路径即可；freeview 只要再 `export FREESURFER_HOME`，不必执行 `SetUpFreeSurfer.sh`。
- 在 Ubuntu 上用 EasyQC 运行过 FreeSurfer 6.0.0：不把 `bin` 加进 `PATH` 时，直接写 `freeview` 报 `freeview: not found`，写完整路径报 `freeview.bin: Command not found`。
- 未核对：FreeSurfer 处理工具的 `bash -c` 写法、`bash -lc` 写法没有用 EasyQC 的启动代码核对；Windows（`conda` 是批处理文件）和 macOS 未在实机核对。

## 10.12 通过 Docker 运行

用容器中的程序处理当前条目，例如用 MRIQC 生成这一条的报告，再按 10.7 节打开（Shell）：

```text
docker run --rm --init -u "$(id -u):$(id -g)" -e HOME=/work/home -v "{BIDS_ROOT}":/data:ro -v "{MRIQC_OUT}":/out -v "{WORK_DIR}":/work poldracklab/mriqc:0.16.0 /data /out participant --participant-label {subject} --session-id {session} -m T1w --no-sub -w /work
```

| 参数 | 作用 |
|---|---|
| `--rm` | 程序结束后删除容器 |
| `--init` | **必须加**。不加时，EasyQC 关闭命令（关闭质控窗口、调试窗口中的"停止"，或勾选"重新启动前关闭由 EasyQC 管理的查看器"后换条目）只结束 `docker` 命令本身，容器继续在后台运行 |
| `-v "主机路径":容器路径` | 把数据目录交给容器。主机路径加双引号；容器中的程序看到的是冒号后面的路径，命令参数写容器中的路径；只读的数据加 `:ro` |
| `-u "$(id -u):$(id -g)"` | Linux 上容器默认以 root 运行，写出的文件归 root 所有。加这一项以自己的用户身份运行；`$(...)` 要用 Shell 方式。这时容器中的 HOME 可能不可写，用 `-e HOME=…` 指到可写的目录 |

Docker 要先装好，并且当前用户不加 `sudo` 就能运行 `docker`。以上写法在 Ubuntu 上用 EasyQC 的启动代码核对过（Docker 28.1，MRIQC 0.16.0）：按条目逐个运行 MRIQC，以自己的用户身份（`-u`、`-e HOME`）写出报告，每条约 7–9 分钟（带空格的挂载路径另在 Linux 上用最小镜像核对过）；加 `--init` 时 EasyQC 关闭命令后容器随之停止并删除，不加时容器继续运行。
