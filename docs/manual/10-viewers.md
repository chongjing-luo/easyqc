# 10 查看器配置

常用查看器的命令写法如下。命令写在模块的命令组中（[第 9 章](09-modules.md) 9.7 节），每个示例注明执行方式。查看器的参数以各软件的官方文档为准，示例中的路径和列名替换成自己的。

示例假设名单和常量如下：

| 名字 | 类型 | 示例值 |
|---|---|---|
| `DATA_ROOT` | 常量 | `/data/study` |
| `SUBJECTS_DIR` | 常量 | `/data/study/derivatives/freesurfer` |
| `easyqcid` | 名单列 | `sub-01_ses-01` |
| `t1_path` | 名单列 | `/data/study/sub-01_ses-01/anat/T1w.nii.gz` |
| `mask_path` | 名单列 | `/data/study/sub-01_ses-01/anat/brain_mask.nii.gz` |
| `fs_subject` | 名单列 | `sub-01_ses-01` |

路径中可能有空格时，给占位符加双引号，例如 `"{t1_path}"`。

## 10.1 准备工作

1. 在终端中运行一次命令，确认查看器能打开图像。
2. 查看器所在的目录不在启动 EasyQC 时的 `PATH` 中时（例如从桌面图标启动 EasyQC，而 FreeSurfer、FSL 的环境写在 `~/.bashrc` 中），在命令中写查看器的完整路径，或把完整路径设为常量。完整路径用 `which 程序名`（Windows 为 `where 程序名`）查找。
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

Freeview 需要 FreeSurfer 的环境变量。从已执行 `source $FREESURFER_HOME/SetUpFreeSurfer.sh` 的终端中启动 EasyQC。

## 10.4 FSLeyes

查看 T1 像，并以红色、40% 不透明度叠加掩膜（直接执行）：

```text
fsleyes "{t1_path}" "{mask_path}" -cm red -a 40
```

FSLeyes 装在 conda 环境中时，写该环境中程序的完整路径：

```text
/home/user/miniconda3/envs/fsl/bin/fsleyes "{t1_path}"
```

或用 Shell 执行方式：

```text
conda run -n fsl fsleyes "{t1_path}"
```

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
| 提示找不到程序 | 在命令中写查看器的完整路径（10.1 节） |
| 查看器打开后立即退出 | 质控窗口底部点"调试"，在"运行输出"中查看查看器的报错；在终端中运行"展开结果"中的命令 |
| 查看器打开了但找不到文件 | 在调试窗口的"展开结果"中检查路径；确认常量和名单中这一条的路径列正确 |
| 路径被拆开 | 给占位符加双引号 |
| 每换一条，旧窗口不关闭 | 勾选模块的"重新启动前关闭由 EasyQC 管理的查看器"；命令通过 `open`、`xdg-open` 等启动时改为直接调用程序 |
