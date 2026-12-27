# 6 Viewers and cases

EasyQC does not display images. It starts the programs you know, with the command of the module. This chapter shows how to write that command for each program. Every section begins with the shortest command and **adds only a few arguments per step**, in four steps at most. Each step works on its own, so stop where it is enough for you.

| Program | Good for | What the steps add | Section |
| --- | --- | --- | --- |
| Freeview | surfaces and parcellations on slices | image → surfaces → parcellation and colors → mask and window | [6.2](#62-freeview) |
| MRIcroGL | raw images, transparent overlays, many slices at once | image → mask → colors and window → mosaic | [6.3](#63-mricrogl) |
| wb_view (Connectome Workbench) | surfaces and CIFTI files, always in the same layout | image → several files and window → scene → scene for maps | [6.5](#65-connectome-workbench-wb_view) |
| FSLeyes | raw images, statistical maps, masks | image → mask → display range, outline and layout | [6.6](#66-fsleyes) |
| ITK-SNAP | checking and editing segmentations | image → segmentation → window and zoom | [6.7](#67-itk-snap) |
| mrview, Surf Ice, DSI Studio | white-matter bundles | image or surface → bundles → direction, colors and window | [6.8](#68-white-matter-mrview-surf-ice-dsi-studio) |
| File manager, picture viewer, browser | result folders, check images, web reports | — | [6.9](#69-folders-pictures-and-web-pages) |

The four modules of the example project ISYB use three of these programs:

| Module | What is checked | Program | Described in |
| --- | --- | --- | --- |
| `anatomy` | only opens the raw T1 image | Freeview | [6.2](#62-freeview), step 1 |
| `anatprep` | head motion, skull stripping, surface reconstruction | MRIcroGL and Freeview | [6.4](#64-two-programs-for-one-item) |
| `coregistrationHCP` | whether the functional image matches the surfaces | wb_view | [6.5](#65-connectome-workbench-wb_view), step 3 |
| `checkSFC` | quality of the connectivity maps | wb_view | [6.5](#65-connectome-workbench-wb_view), step 4 |

Every step has one picture. It is real and shows what the command opened for subject 001 of ISYB. The three systems show the same content and differ only in the frame of the window, so there is no picture for each system.

To try them at once: in the example data, the projects `easyqc_viewers_linux`, `_mac` and `_windows` have every command below as a module. Import the one for your system ([how to download it](02-isyb-example.md#22-data-and-software)).

## 6.1 Ways to start a program

### One command for three systems

Above every piece of code you find the system it is for and the execution mode to choose ([section 5.6](05-modules.md#56-four-ways-to-run)):

- “The same on all three systems” means that you use it on Linux, macOS and Windows without changing a character. Only the values of the constants differ. This holds for most programs.
- Where the code is given separately, take the one for your system. There are three such cases: on Windows, Freeview and FSLeyes run inside WSL; the scenes of wb_view need a file to be changed first, and the tools for that differ; the commands that open folders and web pages have different names.

To write a command of your own that works on all three systems:

1. **Put the location of the program into a constant** and write `"${wb_view}"` in the command. On another computer you change only the constant.
2. **Write all paths with `/`** and put double quotes around the whole path: `"${subjects_dir}/${sub}/…"`. Windows accepts `/` too, and the quotes protect paths with spaces.
3. **Choose “Direct” as the execution mode.** If the command is long, end a line with `\` and continue on the next one; this works on all three systems. On Linux and macOS a new command starts with “Shell”; commands marked “Direct” below also run if you leave it that way.

To write a new command, first get it to work for one image in the terminal. Then replace the parts of the paths that change with placeholders, and choose “Run” in the debug window.

### Set the constants first

On the Constants page, make one constant per program. Its value is where the program is on your computer. These are the usual places:

| Constant | Program | Linux | macOS | Windows |
| --- | --- | --- | --- | --- |
| `mricrogl_dir` | MRIcroGL | `/opt/MRIcroGL/MRIcroGL` | `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL` | `C:/MRIcroGL/MRIcroGL.exe` |
| `wb_view` | Connectome Workbench | `wb_view` | `/Applications/workbench/bin_macosxub/wb_view` | `C:/workbench/bin_windows64/wb_view.exe` |
| `fsleyes` | FSLeyes | `/usr/local/fsl/bin/fsleyes` | `/usr/local/fsl/bin/fsleyes` | not needed, it is in WSL |
| `itksnap` | ITK-SNAP | `itksnap` | `/Applications/ITK-SNAP.app/Contents/MacOS/ITK-SNAP` | `C:/Program Files/ITK-SNAP 4.6/bin/ITK-SNAP.exe` |
| `mrview` | MRtrix3 | `mrview` | `/Applications/mrtrix3/bin/mrview` | `C:/msys64/mingw64/bin/mrview.exe` |
| `surfice` | Surf Ice | `/opt/Surf_Ice/surfice` | `/Applications/Surfice/surfice.app/Contents/MacOS/surfice` | `C:/Surf_Ice/surfice.exe` |
| `dsi_studio` | DSI Studio | `/opt/dsi-studio/dsi_studio` | `/Applications/dsi_studio.app/Contents/MacOS/dsi_studio` | `C:/dsi_studio/dsi_studio.exe` |
| `browser` | web browser | `firefox` | `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` | `C:/Program Files/Google/Chrome/Application/chrome.exe` |
| `wsl_data_dir` | the data as WSL sees it | — | — | `/mnt/c/ISYB` (for data in `C:/ISYB`) |

- If you do not know where a program is, ask in a terminal: `which wb_view` on Linux and macOS, `where wb_view` on Windows.
- If the name of the program alone works in your terminal, the name is enough as the value, like `wb_view` in the Linux column. Freeview has no constant; write `freeview` ([section 6.2](#62-freeview) says why).
- On macOS the value is the program inside the `.app`, not the `.app` itself. Do not use `open -a`, or the old window cannot be closed when you go to the next item.
- Leave out quotation marks in the value; they belong in the command.
- `${subjects_dir}`, `${hcp_dir}` and so on are the data folders of ISYB, also constants; `${sub}`, `${moddir}`, `${easyqcid}` and so on are columns of its list. Use your own instead.

### Preparing WSL on Windows

Only Freeview and FSLeyes need this. They have no good version for Windows, but you can install them in the Linux subsystem of Windows (WSL), and their windows appear on the Windows desktop like any other. You do it once:

1. Open PowerShell as administrator, run `wsl --install`, restart, and create a user when asked.
2. Open the WSL terminal and install FreeSurfer ([official steps](https://surfer.nmr.mgh.harvard.edu/fswiki/FS7_wsl_ubuntu)) and FSLeyes ([official steps](https://fsl.fmrib.ox.ac.uk/fsl/docs/utilities/fsleyes.html)) as on Linux.
3. Write their locations into `~/.bashrc` inside WSL, for example:

   ```bash
   export FREESURFER_HOME=/usr/local/freesurfer/7.4.1
   export PATH="$FREESURFER_HOME/bin:$HOME/miniconda3/envs/fsleyes/bin:$PATH"
   ```
4. Try it in PowerShell. If it prints a version, you are done:

   ```text
   wsl.exe -- bash -lic "freeview --version"
   ```
5. In EasyQC, set the constant `wsl_data_dir` to the place of your data inside WSL: `C:\ISYB` is `/mnt/c/ISYB`, `D:\data` is `/mnt/d/data`.

From then on the commands have the form `wsl.exe -- bash -lic "…"`. Between the quotes stands the Linux command, with `${wsl_data_dir}/SUBJECTS_DIR` instead of `${subjects_dir}`. `-lic` makes it read `~/.bashrc` first. There can be no other double quotes inside, so the path of your data must not contain spaces. When you go to another item or close the window, EasyQC also ends the program inside WSL.

### The ways to start

The same program can be started in several ways. Here they are for opening one image:

| Way | Command | Execution mode | Notes |
| --- | --- | --- | --- |
| Program name | `freeview -v ${img}` | Direct | The shortest. The program is found through the settings of your terminal ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)) |
| Full path | `/opt/workbench/bin_linux64/wb_view ${img}` | Direct | Depends on no settings and is always this version |
| Path in a constant | `"${mricrogl_dir}" "${img}"` | Direct | The same, and on another computer you change only the constant. **Recommended** |
| Set up the environment first | `export FREESURFER_HOME=… && export PATH=… && freeview -v ${img}` | Shell | For programs that need other variables, and for modules you give away ([section 6.2](#62-freeview)) |
| Program in WSL | `wsl.exe -- bash -lic "freeview -v …"` | Direct | Freeview and FSLeyes on Windows |
| Program in a conda environment | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes ${img}` | Direct | Point into the `bin` folder of the environment; no activation needed ([section 6.10](#610-conda-environments-and-docker)) |
| Container | `docker run --rm --init … image …` | Shell | The program does not have to be installed ([section 6.10](#610-conda-environments-and-docker)) |
| Script | `${mricrogl_dir}` as the program, and a script in the field | Temporary script | MRIcroGL and Surf Ice, or your own Python, MATLAB or R code ([section 6.12](#612-plots-from-your-own-code)) |
| Default program of the system | `xdg-open`, `open`, `explorer` | Direct | Folders, pictures, web pages ([section 6.9](#69-folders-pictures-and-web-pages)) |

## 6.2 Freeview

Freeview comes with FreeSurfer. It is good at drawing surfaces on slices and also shows them in 3D.

**Install it first.** For Linux and macOS, get the installer from the [FreeSurfer website](https://surfer.nmr.mgh.harvard.edu/fswiki/DownloadAndInstall). On Windows it goes into WSL ([section 6.1](#61-ways-to-start-a-program)). Freeview finds its own files through `FREESURFER_HOME` and `PATH`, so its full path alone is not enough. If `freeview` works in your terminal, it works in EasyQC too; if not, see [another way to open it](#another-way-to-open-it-set-up-the-environment-in-the-command) in this section.

A command has the form `freeview [window options] -v volume:option:option … -f surface:option:option …`. **Options follow the file after a colon**, without spaces.

### Step 1: open an image

**Linux and macOS** (Direct):

```text
freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz
```

**Windows** (Direct):

```text
wsl.exe -- bash -lic "freeview -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz"
```

![Freeview with a T1 image](../images/view-freeview-1.png)

After `-v` come one or more volumes. This is enough to go through raw images quickly and look for ghosts, stripes, signal loss and coverage. The module `anatomy` of ISYB is exactly this line.

### Step 2: add the surfaces

**Linux and macOS** (Direct):

```bash
freeview \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz \
  -f ${subjects_dir}/${sub}/surf/lh.white \
     ${subjects_dir}/${sub}/surf/rh.white \
     ${subjects_dir}/${sub}/surf/lh.pial \
     ${subjects_dir}/${sub}/surf/rh.pial
```

**Windows** (Direct):

```bash
wsl.exe -- bash -lic "freeview \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial"
```

![White and pial surfaces added, all outlines in yellow](../images/view-freeview-2.png)

After `-f` come the surfaces, drawn as outlines on the slices. All four are yellow, so you cannot tell the white surface from the pial surface. Step 3 solves this.

### Step 3: add the parcellation, colors and contrast

**Linux and macOS** (Direct):

```bash
freeview \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

**Windows** (Direct):

```bash
wsl.exe -- bash -lic "freeview \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot"
```

![White surface in red, pial surface colored by region](../images/view-freeview-3.png)

| New part | What it does |
| --- | --- |
| `:edgecolor=red` | The color of the outline; red for the white surface |
| `:annot=…` | Loads a parcellation, which colors the regions in the 3D view |
| `:edgecolor=overlay` | The outline takes the colors of the parcellation, so you check the border and the regions together. Freeview 6.0 does not know this value and keeps a yellow line; everything else works. Version 7.3.2 on macOS also showed a yellow line |
| `:grayscale=0,3500` | A fixed display range, so that every item has the same brightness. Choose the numbers for your own data (see [the end of this section](#a-tip-the-image-is-too-white-or-too-dark)) |

### Step 4: add the mask and fix the window

**Linux and macOS** (Direct):

```bash
freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

**Windows** (Direct):

```bash
wsl.exe -- bash -lic "freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot"
```

![Four views with a large axial one, a transparent mask, and only the cortex in 3D](../images/view-freeview-4.png)

| New part | What it does |
| --- | --- |
| `-layout 4 -viewport axial` | Four views, the axial one large |
| `-viewsize 800 750` | Width and height of the large view in pixels; the window follows |
| `-zoom 1.5` | Magnifies 1.5 times |
| `-hide-3d-slices` | Leaves only the cortex in the 3D view, which makes holes and spikes visible |
| `:colormap=heat:heatscale=0.1,0.5,1` | Shows the mask in heat colors and leaves out values below 0.1, so that nothing outside the mask is colored |
| `:opacity=0.3` | Transparent, so you still see the image below |

What to look at: whether the red line follows the border of gray and white matter, whether the colored line follows the border to the cerebrospinal fluid, and whether the mask misses brain or includes skull. Errors are most common at the temporal poles, the orbitofrontal cortex and the occipital lobe.

The more you load, the longer it takes: two or three seconds for one image, about twenty for this step. [Section 6.13](#613-faster-opening) shows how to save time.

### Another way to open it: set up the environment in the command

If `freeview` does not work in your terminal, or if you give the module to others, let the command bring its own settings.

**Linux** (Shell):

```bash
export FREESURFER_HOME=/usr/local/freesurfer/7.4.1 &&
export PATH="$FREESURFER_HOME/bin:$PATH" &&
freeview -v "${subjects_dir}/${sub}/mri/orig/001.mgz"
```

**macOS** (Shell), only the location in the first line differs:

```bash
export FREESURFER_HOME=/Applications/freesurfer/7.4.1 &&
export PATH="$FREESURFER_HOME/bin:$PATH" &&
freeview -v "${subjects_dir}/${sub}/mri/orig/001.mgz"
```

**Windows** needs nothing else: the settings are in `~/.bashrc` inside WSL, and `bash -lic` reads them every time.

You can put the first two lines into a constant `fs_env` and use it in several modules ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)). All four steps can be written this way; replace the last line with the command of the step.

### Common options

Window and view. One or two hyphens both work (`-layout`, `--layout`):

| Option | What it does | Example |
| --- | --- | --- |
| `-layout n` | How the window is divided. 1 is a single view; 2, 3 and 4 are three ways to arrange four views | `-layout 1` |
| `-viewport name` | The main view: `axial`, `coronal`, `sagittal`, `3d` | `-viewport coronal` |
| `-ras x y z`, `-slice x y z` | Puts the cursor at these coordinates, or at these slices | `-ras 0 -20 10` |
| `-cc` | Centers the views at the cursor | `-ras 0 -20 10 -cc` |
| `-nocursor`, `-colorscale` | Hides the cursor; shows a color bar | |

Options for volumes (`-v`). Later volumes lie on top of earlier ones:

| Option | What it does | Example |
| --- | --- | --- |
| `:opacity=` | **Opacity from 0 to 1.** Use 0.3–0.6 for overlays | `:opacity=0.3` |
| `:colormap=` | Colors: `grayscale`, `heat`, `jet`, `gecolor`, `nih`, `pet`, `lut`, `binary` | `:colormap=jet` |
| `:heatscale=min,mid,max` | The thresholds of the heat map; values below the minimum are not drawn | `:heatscale=2,3,6` |
| `:outline=1` | Draws labels as outlines, together with `lut` | `aseg.mgz:colormap=lut:outline=1` |
| `:name=`, `:visible=0` | The name of the layer; loads it without showing it | `:name=mean_func` |

Options for surfaces (`-f`):

| Option | What it does | Example |
| --- | --- | --- |
| `:edgecolor=` | The color of the outline: a name, `red,green,blue` as numbers, or `overlay` | `:edgecolor=255,200,0` |
| `:edgethickness=` | The width of the outline; 0 draws none | `:edgethickness=2` |
| `:annot=`, `:annot_outline=1` | A parcellation; only its borders | |
| `:overlay=`, `:overlay_threshold=` | A statistical map on the surface, and its threshold | `:overlay=lh.sig.mgh:overlay_threshold=2,5` |
| `:color=`, `:opacity=` | The color and opacity of the surface in the 3D view | `:opacity=0.6` |
| `:curvature_method=off` | Hides the light and dark colors of gyri and sulci | |

`freeview --help` lists all options of your version.

**There is no option for the position of the window.** Freeview remembers the position and size of its window when it ends normally and opens the same way next time: arrange it once by hand and quit from its own menu. Write the size, the layout and the main view into the command, because they affect what you see and should not depend on the last session.

**On a Mac with two screens** Freeview has a defect (in FreeSurfer 7.3.2 and 7.4.1): it crashes when the mouse pointer is not on the main screen at the moment it opens, and sometimes leaves an icon in the Dock that bounces and cannot be opened. EasyQC therefore puts the pointer on the main screen when it starts Freeview and puts it back once Freeview is open, usually in less than a second. When you run Freeview in a terminal yourself, move the pointer to the main screen first.

### Checking the registration of the functional image to the structural image

Lay the mean functional image, registered to the structural image (a result of CCS in `${ccs_dir}`), transparently over the T1 image and add the outline of the white surface:

**Linux and macOS** (Direct):

```bash
freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red
```

**Windows** (Direct):

```bash
wsl.exe -- bash -lic "freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${wsl_data_dir}/CCS_DIR/${sub}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6 \
  -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red \
     ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red"
```

Check whether the border of the brain and the ventricles match the outlines. If the whole image is shifted or rotated, the registration failed. Signal loss at the base of the frontal lobe and at the temporal poles belongs to the functional image and is not a registration error.

### A tip: the image is too white or too dark

If a volume is almost white or almost black, the image is usually not damaged; **the display range does not fit**. `:grayscale=min,max` decides how values are shown: everything up to the minimum is black, everything from the maximum on is white, and the values in between are shades of gray.

| What you see | Possible reason | What to change |
| --- | --- | --- |
| Too white, gray and white matter look the same | The maximum is too small, and most of the brain is above it | Raise the maximum |
| Too dark, almost nothing visible | The maximum is too large. Without `grayscale`, very bright parts such as fat and vessels make the automatic range too wide | Lower the maximum |
| Grayish, the background is not black | The minimum is too small | Raise the minimum |
| Fine for some subjects, too white or dark for others | The scans have different intensity units, and one pair of numbers does not fit all | Use percentiles, see below |

To find the numbers:

1. Select the volume at the left of Freeview and move `Min` and `Max` until you can tell gray matter, white matter and cerebrospinal fluid apart.
2. Write both numbers into the command, for example `001.mgz:grayscale=0,3500`. From now on every item opens this way.
3. Look at two or three other subjects. If they differ much, write `:percentile=1:grayscale=2,98`, which means from the 2nd to the 98th percentile of each image.

`grayscale` changes only the display, not the data. If one side stays bright and the other dark whatever you do, or if an area has no signal, the problem is in the image itself; rate what you see.

## 6.3 MRIcroGL

MRIcroGL starts fast, shows transparent overlays clearly and runs on all three systems, with exactly the same commands.

**Install it first.** Download it from [GitHub](https://github.com/rordenlab/MRIcroGL/releases) and unpack it; it needs nothing else. Put its location into the constant `mricrogl_dir` ([section 6.1](#61-ways-to-start-a-program)).

There are two ways to open it: step 1 simply opens a file; from step 2 on a script decides the colors, the position and the window.

### Step 1: open an image

**The same on all three systems** (Direct):

```text
"${mricrogl_dir}" "${bids_dir}/${path2file}/${filename}"
```

![MRIcroGL with the raw T1 image](../images/view-mricrogl-1.png)

For a single image the file is enough.

### Step 2: add the mask

Choose “Temporary script” as the execution mode and Python as the language, enter `${mricrogl_dir}` under “Run with” and write the script into the field. EasyQC stores it in a temporary file and hands it to MRIcroGL ([section 5.6](05-modules.md#56-four-ways-to-run)), so the script is the same on all three systems. Write all paths with `/`.

**The same on all three systems** (Temporary script, Python, run with `${mricrogl_dir}`):

```python
import gl
gl.loadimage("{subjects_dir}/{sub}/mri/orig/001.mgz")
gl.overlayload("{subjects_dir}/{sub}/mri/mask.nii.gz")
gl.opacity(1, 30)
```

![The transparent brain mask on the T1 image](../images/view-mricrogl-2.png)

`loadimage` loads the background image, which is number 0. Every `overlayload` adds a layer, numbered 1, 2 and so on. `opacity(1, 30)` sets the opacity of layer 1 to 30%. 0 is invisible and 100 is solid; use 20–40 to judge borders.

### Step 3: fix the colors, the position and the window

**The same on all three systems** (Temporary script, Python, run with `${mricrogl_dir}`):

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

![A large window without toolbar, three slices at the same coordinates](../images/view-mricrogl-3.png)

| New line | What it does |
| --- | --- |
| `gl.windowposition(0, 0, 1400, 1000)` | **Position and size of the window**: left, top, width, height. With two screens, set left to the width of the first screen to open it on the second |
| `gl.toolformvisible(0)`, `gl.scriptformvisible(0)` | Hide the toolbar and the script window to make room for the image |
| `gl.minmax(0, 0, 3500)` | The display range of layer 0, the same as `grayscale` in Freeview |
| `gl.colorname(1, "1red")` | The colors of layer 1, by their names in the menu Color |
| `gl.colorbarposition(0)` | Hides the color bar |
| `gl.orthoviewmm(15, -10, 115)` | Puts the three slices at these coordinates in millimeters, so that you begin at the same place in every item |

### Step 4: many slices at once

Replace the last line above with:

```python
gl.mosaic("A 65 80 95 110; 125 140 155 170")
```

![Eight axial slices in two rows](../images/view-mricrogl-4.png)

`A`, `C` and `S` are the directions axial, coronal and sagittal, the numbers are coordinates in millimeters, and a semicolon starts a new row. This is the fastest way to go through the borders of many masks: see whether red misses the temporal poles, the frontal poles or the cerebellum, and whether it includes the dura or the eyes.

The coordinates are those of the image. In standard space the origin is near the anterior commissure, and numbers such as `A -24 -8 8 24` fit. Raw images have different origins; open one first and read the coordinates in the title of the window.

## 6.4 Two programs for one item

A check often needs two views. The module `anatprep` of ISYB has two command groups: the first opens the raw T1 image in MRIcroGL to judge head motion, the second uses Freeview for skull stripping and surface reconstruction. Both windows open together, and you rate all three items in one go.

![The QC window on the left, MRIcroGL and Freeview with the same item](images/view-both.png)

First group, **the same on all three systems** (Temporary script, Python, run with `${mricrogl_dir}`):

```python
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

The second group is the Freeview command of step 4 in [section 6.2](#62-freeview), in the form for your system.

- Choose “Add command group” on the module page to add the second one. The groups run independently, and either may open first. Commands that depend on each other belong in one Shell group.
- Use `gl.windowposition` to put MRIcroGL on one side and move Freeview to the other, which it remembers. Then they do not cover each other.
- When you go to another item, both windows close and open again, as long as “Close viewers managed by EasyQC before relaunching” is checked in the module.

## 6.5 Connectome Workbench (wb_view)

wb_view is made for HCP-style data: CIFTI, GIFTI and `fs_LR` meshes.

**Install it first.** Download it from the [HCP website](https://www.humanconnectome.org/software/get-connectome-workbench) for any of the three systems and unpack it. Put the location of `wb_view` into the constant `wb_view` ([section 6.1](#61-ways-to-start-a-program)).

There are two ways to open it: steps 1 and 2 list files in the command; from step 3 on you use a **scene**: you arrange the display for one item, save it, and all other items look the same. Scenes are its most useful feature.

### Step 1: open an image

**The same on all three systems** (Direct):

```text
"${wb_view}" -style Fusion "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

![wb_view with the T1 image in standard space](../images/view-wbview-1.png)

`-style Fusion` only changes the look of buttons and frames, not the image. **On Windows you should always add it**: the window appears after two or three seconds instead of about seven (Workbench 2.2.1). On Linux and macOS it makes no difference and does no harm, so all commands below have it.

### Step 2: open several files and fix the window

**The same on all three systems** (Direct):

```bash
"${wb_view}" -style Fusion -no-recent-files-dialog -window-size 1400 900 -window-pos 50 50 \
  "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  "${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/${moddir}.nii.gz" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.white.164k_fs_LR.surf.gii" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.R.white.164k_fs_LR.surf.gii" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.pial.164k_fs_LR.surf.gii" \
  "${hcp_dir}/${sub}/MNINonLinear/${sub}.R.pial.164k_fs_LR.surf.gii"
```

![All files are loaded, but nothing is arranged yet](../images/view-wbview-2.png)

| Part | What it does |
| --- | --- |
| The files | Volumes, surfaces and CIFTI files to open |
| `-no-recent-files-dialog` | Skips the dialog with recent files |
| `-window-size width height`, `-window-pos left top` | **Size and position of the window** |

All files are loaded, but you still have to switch to the volume view, choose layers, draw outlines and set colors, and **there are no command-line options for colors, opacity and layers**. This is fine for a few items. For dozens of them use a scene.

### Step 3: arrange it once, use it for every item

This is `coregistrationHCP` of ISYB. It draws the white surface (green) and the pial surface (blue) on the functional image in standard space, to check the registration.

**Linux and macOS** (Shell):

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  "${wb_view}" -style Fusion -scene-load-hd "$SCENE" 1
```

**Windows** (Batch):

```bat
set "SCENE=${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
powershell -NoProfile -Command "[IO.File]::WriteAllText('%SCENE%', ([IO.File]::ReadAllText('${TEMPLATE_SCENE}') -creplace '001','${sub}' -creplace 'rest','${moddir}'))" && ^
"${wb_view}" -style Fusion -scene-load-hd "%SCENE%" 1
```

![With the scene: the colored functional image and the outlines, three slices side by side](../images/view-wbview-3.png)

Scenes are a feature of wb_view. A scene is a text file that records which files are open and how they are shown. The command above replaces the number 001 in the template with the current subject, saves the result as the scene of this item, and opens it. Both forms do the same with different tools:

| What happens | Linux and macOS | Windows |
| --- | --- | --- |
| Where the scene of this item goes | `SCENE="…/hcp_qc.scene"` | `set "SCENE=…/hcp_qc.scene"` |
| Every `001` of the template becomes the current subject, and `rest` the current run folder | `sed "s/001/${sub}/g; …"` | `-creplace '001','${sub}' …`, done by PowerShell; upper and lower case matter |
| The new file is written, and only then the command continues | `> "$SCENE" &&` | `WriteAllText('%SCENE%', …)` and `&& ^` |
| The first scene is opened, and the scene dialog closes when it has been read | `-scene-load-hd "$SCENE" 1` | `-scene-load-hd "%SCENE%" 1` |

- On macOS a small window named Scenes comes first and closes by itself when the scene has been read. Only then does the main window show the display you arranged, after 9 to 12 seconds.
- The position and size of the window are part of the scene. `-window-pos` and `-window-size` have no effect here.

**How to make the template**, once:

1. Open `001_rest01` with the command of step 2 and arrange it: choose the volume view, take the functional image as the background and set its colors, check the white and pial surfaces of both hemispheres and set the color and width of their outlines, and adjust the size of the window.
2. Open the scene window (the clapperboard in the toolbar, or Window › Scenes). Choose New to create a scene file and save it in **the result folder of this item**: `/data/ISYB/HCP_DIR/001/MNINonLinear/Results/rest/template.scene`.
3. Choose Add to add a scene and give it a name. **If you changed the colors of an image, check “Add modified palette color mapping to scene”**; otherwise the colors are not part of the scene. Then choose Save.
4. When you close wb_view, do not save the image files. If the colors are stored in the image of 001, only 001 is colored and everybody else is gray.
5. Put the path of the template into the constant `TEMPLATE_SCENE`, start the module and **look at a second subject**. With 001 alone you cannot see problems with colors or paths.

**Three common mistakes:**

- **The new scene must be at the same depth as the template.** The paths inside a scene are relative, such as `../../001.L.white.164k_fs_LR.surf.gii`, which means two folders above the scene file. In `/tmp` or at another level wb_view does not find the files. The command above puts the scene into `Results/rest/` of each subject, which is right.
- **The replaced text must not appear anywhere else by chance.** In the scenes of ISYB, `001` occurs in file names and, by chance, in the code of the small preview picture. From the second subject on, the Scenes window therefore has no preview, and Run output has a line `libpng error: IDAT: CRC error`. The image and the outlines are not affected; ignore it. If your identifiers are short or common (`1`, `01`, `test`), replace only that part of the file name. Linux and macOS:

  ```bash
  sed "s#001\.\([LR]\)\.#${sub}.\1.#g; s#rest\.nii#${moddir}.nii#g" "${TEMPLATE_SCENE}" > "$SCENE"
  ```

  On Windows, use these two `-creplace` parts instead:

  ```text
  -creplace '001\.([LR])\.','${sub}.$1.' -creplace 'rest\.nii','${moddir}.nii'
  ```
- **The result folder must be writable.** If the data is read-only, change the paths of the template to absolute ones, once. The new scenes can then go elsewhere, for example to `/tmp/${easyqcid}.scene`:

  ```bash
  D=/data/ISYB/HCP_DIR/001/MNINonLinear
  sed "s#>\.\./\.\./#>$D/#g; s#>rest\.nii\.gz<#>$D/Results/rest/rest.nii.gz<#g" template.scene > template_abs.scene
  ```

After you change the template, every item you open from then on uses the new layout; the module stays as it is. **When you share this module, give `template.scene` away with it.** The same template works on all three systems.

### Step 4: maps on a standard surface

There are two ways to open maps on the surface (`.dscalar.nii`, `.dtseries.nii`). The first opens them together with a standard surface:

**The same on all three systems** (Direct):

```bash
"${wb_view}" -style Fusion -no-recent-files-dialog \
  "${surfmodalL}" "${surfmodalR}" \
  "${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii"
```

The two standard surfaces are the same for all items, so they are constants. The map differs, and its path is built from `easyqcid`. At first you see a gray surface; check On in the Overlay ToolBox below to show the map.

The second way uses a scene again, so that you do not have to do this for every item. It is written as in step 3, with another template and another text to replace:

**Linux and macOS** (Shell):

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
sed "s/001_rest01/${easyqcid}/g" "${TEMPLATE_SFC}" > "$SCENE" &&
  "${wb_view}" -style Fusion -scene-load-hd "$SCENE" 1
```

**Windows** (Batch):

```bat
set "SCENE=${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
powershell -NoProfile -Command "[IO.File]::WriteAllText('%SCENE%', ([IO.File]::ReadAllText('${TEMPLATE_SFC}') -creplace '001_rest01','${easyqcid}'))" && ^
"${wb_view}" -style Fusion -scene-load-hd "%SCENE%" 1
```

![Connectivity maps from four directions](../images/view-wbview-4.png)

If a file holds several maps, here four seeds, switch between them in the column Map of the Overlay ToolBox. Look for a continuous large-scale network, and for scattered patches or widespread positive correlation.

## 6.6 FSLeyes

FSLeyes shows volumes, statistical maps and masks and has many command-line options.

**Install it first.** The value of the constant `fsleyes` depends on how you installed it:

| Installed | Value of the constant `fsleyes` |
| --- | --- |
| with FSL (Linux, macOS) | `/usr/local/fsl/bin/fsleyes` |
| alone, in a conda environment: `conda create -n fsleyes -c conda-forge fsleyes` | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes`; on macOS `/Users/me/miniconda3/envs/fsleyes/bin/fsleyes` |
| in WSL (Windows) | not needed; write `fsleyes` in the command ([section 6.1](#61-ways-to-start-a-program)) |

Without FSL, FSLeyes shows the message “$FSLDIR is not set” at every start. Choose Skip; the image is not affected.

### Step 1: open an image

**Linux and macOS** (Direct):

```text
"${fsleyes}" "${bids_dir}/${path2file}/${filename}"
```

**Windows** (Direct):

```text
wsl.exe -- bash -lic "fsleyes ${wsl_data_dir}/BIDS/${path2file}/${filename}"
```

![FSLeyes with the raw T1 image, rather dark](../images/view-fsleyes-1.png)

The image looks dark because the display range follows the largest value in the image, and a few very bright voxels are enough to darken everything else. Step 3 fixes the range with `-dr`.

### Step 2: add the mask

**Linux and macOS** (Direct):

```text
"${fsleyes}" "${subjects_dir}/${sub}/mri/orig/001.mgz" "${subjects_dir}/${sub}/mri/mask.nii.gz" -cm red -a 30
```

**Windows** (Direct):

```text
wsl.exe -- bash -lic "fsleyes ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz -cm red -a 30"
```

![The mask in transparent red](../images/view-fsleyes-2.png)

**Options follow the file they belong to.** `-cm red -a 30` only affects the mask: red, with an opacity of 30 out of 100. If the two images cover different areas, a red message appears at the lower right; they are still aligned by their coordinates.

### Step 3: fix the range, draw outlines, arrange the slices

**Linux and macOS** (Direct):

```bash
"${fsleyes}" -s ortho -lo horizontal -hc \
  "${subjects_dir}/${sub}/mri/orig/001.mgz" -dr 0 3500 \
  "${subjects_dir}/${sub}/mri/mask.nii.gz" -ot mask -mc 1 0 0 -o -w 3
```

**Windows** (Direct):

```bash
wsl.exe -- bash -lic "fsleyes \
  ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz -dr 0 3500 \
  ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz -ot mask -mc 1 0 0 -o -w 3"
```

![Three slices in a row, the mask as a red outline](../images/view-fsleyes-3.png)

The command for Windows leaves out the three window options of the first line. With `-s ortho`, the window of FSLeyes 1.20.2 stays black in WSL, also without EasyQC. On Windows you therefore get the standard window, with the same fixed range and outline.

| New part | What it does |
| --- | --- |
| `-s ortho` | Three slices without toolbars. The others are `lightbox` (many slices) and `3d` |
| `-lo horizontal` | The slices in a row; `vertical` puts them in a column, `grid` in a square |
| `-hc` | Hides the cursor |
| `-dr 0 3500` | The display range, after the background image |
| `-ot mask -mc 1 0 0` | Treats the file as a mask in red (red, green and blue from 0 to 1) |
| `-o -w 3` | Only the outline, 3 wide |

Other common options:

| Option | What it does | Example |
| --- | --- | --- |
| `-cr low high` | Hides values outside this range; for statistical maps | `-cm red-yellow -dr 2.3 6 -cr 2.3 100` |
| `-n` | The name of the layer | `-n mean_func` |
| `-vl x y z`, `-wl x y z` | Puts the cursor at this voxel, or at these coordinates | `-wl 0 -20 10` |
| `-xh`, `-yh`, `-zh` | Hide the sagittal, coronal and axial slice | |
| `-rr` | Leaves out extreme values when it sets the range | goes first |

`fsleyes --fullhelp` lists all options.

## 6.7 ITK-SNAP

ITK-SNAP shows segmentations and lets you edit them. It reads NIfTI (`.nii`, `.nii.gz`); convert `.mgz` files to NIfTI first.

**Install it first.** Download it from the Downloads page of itksnap.org for any of the three systems. Put its location into the constant `itksnap` ([section 6.1](#61-ways-to-start-a-program)). Open it once by hand: it asks whether to look for updates by itself. Choose not to, and the question will not cover your images later. The commands are exactly the same on all three systems.

### Step 1: open an image

**The same on all three systems** (Direct):

```text
"${itksnap}" -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz"
```

![ITK-SNAP with the mean functional image](../images/view-itksnap-1.png)

`-g` is the main image, here the mean functional image registered to the structural image.

### Step 2: add the segmentation

**The same on all three systems** (Direct):

```text
"${itksnap}" -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz" -s "${subjects_dir}/${sub}/mri/mask.nii.gz"
```

![The brain mask as a segmentation](../images/view-itksnap-2.png)

`-s` is the segmentation. It must have as many voxels as the main image. The brain mask shows here whether the functional image covers the whole brain.

### Step 3: fix the window and the zoom

**The same on all three systems** (Direct):

```bash
"${itksnap}" --geometry 1400x950+0+0 -z 2 \
  -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz" \
  -s "${subjects_dir}/${sub}/mri/mask.nii.gz"
```

![A larger window, slices magnified](../images/view-itksnap-3.png)

| Option | What it does |
| --- | --- |
| `--geometry WIDTHxHEIGHT+LEFT+TOP` | **Size and position of the window.** The height is used as written; the width is adjusted to the shape of the view |
| `-z 2` | The zoom, in screen pixels per millimeter |
| `-o file …` | Adds more images |
| `-l file` | The names and colors of the labels |
| `-w file` | Opens a saved workspace; not together with `-g`, `-s`, `-o` or `-l` |

**If you edit the segmentation in ITK-SNAP**, clear “Close viewers managed by EasyQC before relaunching”, or save before you go to another item; otherwise the window is closed. The changes are in the segmentation file, and EasyQC does not know about them, so mention them in the note.

## 6.8 White matter: mrview, Surf Ice, DSI Studio

When you check tractography, look at the course and position of the bundles: whether they reach the cortex they should reach, and whether they run through the ventricles, cross to the other side or end halfway. The three programs have different strengths:

| Program | Good at | Reads |
| --- | --- | --- |
| mrview, part of MRtrix3 | bundles together with anatomy on slices | `.tck` |
| Surf Ice | the whole shape of a bundle through the cortex; good for figures | `.tck`, `.trk` and others |
| DSI Studio | its own `.fz` and `.fib.gz` reconstructions and bundles | `.tt.gz`, `.trk`, `.tck` |

ISYB has no diffusion data. The bundles in this section come from the HCP1065 population atlas ([Yeh, 2022](https://doi.org/10.1038/s41467-022-32595-4), CC BY-SA 4.0), converted to `.tck` from the atlas file that comes with DSI Studio. They lie on the image of subject 001 in standard space, only to explain the commands. `${tracts_dir}` is the folder with the bundles, in the example data `viewer_examples/tracts`. For your own data, the bundles and the image must be in the same space.

### mrview

**Install it first.** Follow the [MRtrix3 website](https://www.mrtrix.org/download/): conda on Linux, an installer or conda on macOS, MSYS2 on Windows. Put the location of `mrview` into the constant `mrview` ([section 6.1](#61-ways-to-start-a-program)). On Windows you also have to set `HOME`, or it ends at once ([section 11.3](11-faq.md#113-opening-images)). The commands are exactly the same on all three systems.

**Step 1: open an image.** For several images, write them one after the other and switch between them in the menu Image:

**The same on all three systems** (Direct):

```text
"${mrview}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

![mrview with the T1 image in standard space](../images/view-mrview-1.png)

**Step 2: load bundles.** A slice only shows the points where fibers pass through it. The color is the direction: red for left–right, green for front–back, blue for up–down.

**The same on all three systems** (Direct):

```bash
"${mrview}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  -tractography.load "${tracts_dir}/CST.tck"
```

![On an axial slice the corticospinal tracts are two small clusters](../images/view-mrview-2.png)

**Step 3: three slices, a thicker slab, a fixed window.**

**The same on all three systems** (Direct):

```bash
"${mrview}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  -mode 2 -size 1200,900 -position 0,0 -intensity_range 0,200 -focus 24,-20,20 \
  -tractography.load "${tracts_dir}/CST.tck" -tractography.slab 10 -tractography.thickness 0.2 \
  -tractography.load "${tracts_dir}/CC.tck" -tractography.slab 10
```

![Corticospinal tracts and corpus callosum on three slices](../images/view-mrview-3.png)

| Option | What it does |
| --- | --- |
| `-mode 2` | The display: 1 for one slice, 2 for three slices, 4 for many slices |
| `-size width,height`, `-position left,top` | **Size of the view and position of the window** |
| `-intensity_range min,max` | The display range |
| `-focus x,y,z` | Puts the cursor at these coordinates in millimeters |
| `-tractography.slab 10` | Shows fibers within a slab of 10 mm around the slice; `-1` shows all |
| `-tractography.thickness`, `-tractography.opacity` | Width of the lines (−1 to 1) and opacity (0 to 1) |
| `-overlay.load file`, `-overlay.opacity`, `-overlay.colourmap` | Adds another image on top |

**The order matters.** The images come first, and `-tractography.…` options follow the `-tractography.load` they belong to.

### Surf Ice

**Install it first.** Download it from [NITRC](https://www.nitrc.org/projects/surfice/) for any of the three systems and unpack it. Put its location into the constant `surfice` ([section 6.1](#61-ways-to-start-a-program)). The commands are exactly the same on all three systems.

Step 1 only needs a file. From step 2 on use a script: “Temporary script”, Python as the language, and `${surfice}` under “Run with”. The scripts are similar to those of MRIcroGL.

**Step 1: open a surface.**

**The same on all three systems** (Direct):

```text
"${surfice}" "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.pial.164k_fs_LR.surf.gii"
```

![Surf Ice with the left pial surface](../images/view-surfice-1.png)

**Step 2: load a bundle and make the cortex transparent.** Through a solid cortex you cannot see the bundle inside it.

**The same on all three systems** (Temporary script, Python, run with `${surfice}`):

```python
import gl
gl.meshload("{hcp_dir}/{sub}/MNINonLinear/{sub}.L.pial.164k_fs_LR.surf.gii")
gl.trackload("{tracts_dir}/AF_left.tck")
gl.shaderxray(0.7, 0.6)
```

![The left arcuate fasciculus seen through the cortex](../images/view-surfice-2.png)

Both numbers of `shaderxray` lie between 0 and 1. The first is the opacity of the cortex, the second is how much of the bundle shows through.

**Step 3: fix the direction, the colors and the width.**

**The same on all three systems** (Temporary script, Python, run with `${surfice}`):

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

![White background, left side, thicker lines](../images/view-surfice-3.png)

| Line | What it does |
| --- | --- |
| `gl.trackprefs(20, 3, 0.5)` | Hides fibers shorter than 20 mm, draws lines 3 wide and varies the color by 0.5 |
| `gl.azimuthelevation(270, 10)` | Where you look from: 270 is the left side, 90 the right side; the second number is the elevation |
| `gl.meshcolor(…)`, `gl.backcolor(…)` | The colors of the cortex and the background |
| `gl.orientcubevisible(0)`, `gl.scriptformvisible(0)` | Hide the orientation cube and the script window |

> If you see no bundle and “Poor Quality” appears at the left, the quality is set too low for transparency. Open Edit › Preferences and set Quality to Better. On Linux with a Mesa graphics driver, Surf Ice chooses the low quality by itself at its first start.

### DSI Studio

**Install it first.** Download it from the [DSI Studio website](https://dsi-studio.labsolver.org/download.html) for any of the three systems. Put its location into the constant `dsi_studio` ([section 6.1](#61-ways-to-start-a-program)). Open it once by hand and read the license agreement before you decide whether to accept it. Accepting also signs you in to the server of DSI Studio; until you accept, the agreement comes first at every start and covers the image.

There are two ways to open it: step 1 opens a file; from step 2 on, `--action=vis` also loads bundles and sets the direction. The commands are exactly the same on all three systems.

**Step 1: open a file.** Images, `.fz`, `.fib.gz` and bundles all open this way:

**The same on all three systems** (Direct):

```text
"${dsi_studio}" "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

On Windows, version 2026.7.25 only shows its start page this way, without the image. Use the command of step 2 there, without `--cmd` if you only want the image. On macOS, a DSI Studio that is already open takes the image and shows it behind its main window; close it before you start QC.

**Step 2: load a bundle on top of an image.** For your own diffusion data, `--source` is the reconstruction, `.fz` or `.fib.gz`:

**The same on all three systems** (Direct):

```bash
"${dsi_studio}" --action=vis --stay_open=1 \
  --source="${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  --cmd="open_tract,${tracts_dir}/CST.tck"
```

**Step 3: fix the direction and the zoom.**

**The same on all three systems** (Direct):

```bash
"${dsi_studio}" --action=vis --stay_open=1 \
  --source="${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  --cmd="open_tract,${tracts_dir}/CST.tck+set_view,1+set_zoom,1"
```

| Part | What it does |
| --- | --- |
| `--action=vis --source=…` | Opens the viewer with this file as the background |
| `--cmd="…"` | What to do after the window opens. Actions are joined by `+`, and an action and its values by commas, so the paths cannot contain `+` or a comma |
| `open_tract,file` | Loads a bundle |
| `set_view,1` | The view: 0 sagittal, 1 coronal, 2 axial |
| `set_zoom,1` | The zoom |
| `--stay_open=1` | Keeps the window open afterwards; without it the program ends at once. Ignore the message in Run output that it is not recognized |

With `--action=vis`, the window takes about ten seconds to appear.

## 6.9 Folders, pictures and web pages

Not every check needs an image viewer. For folders, pictures and web pages the programs of your system are enough, and the ratings go into EasyQC in the same way. The command has a different name on each system: `xdg-open` on Linux, `open` on macOS, `explorer` on Windows. The path is written the same way; on Windows you can also write `/`, which EasyQC changes to `\` for `explorer`.

These commands hand the file to another program and end, so **EasyQC cannot close the window**; you close it yourself. With many items, use the second form below for web pages. If you use several desktops at the same time on Linux, such as the screen and VNC, the window may open on another one; see the [FAQ](11-faq.md#113-opening-images).

When Windows opens a `.png` or `.html` file for the first time, it may ask which program to use. Double-click one such file in its folder before you start QC, choose the program and tell Windows to always use it.

### Folders: did the processing finish?

**Linux** (Direct):

```text
xdg-open "${subjects_dir}/${sub}"
```

**macOS** (Direct):

```text
open "${subjects_dir}/${sub}"
```

**Windows** (Direct):

```text
explorer "${subjects_dir}/${sub}"
```

![The file manager with the results of this subject](../images/view-folder.png)

Use this to check whether the processing finished and whether the important files are there. It also shows that a module does not have to be about images: anything that means opening something and recording a judgement can be set up this way.

### Pictures: the check images of a pipeline

Many pipelines write PNG or SVG images for checking. With one picture per item, write its path with placeholders:

**Linux** (Direct):

```text
xdg-open "${pictures_dir}/${easyqcid}.png"
```

**macOS** (Direct):

```text
open "${pictures_dir}/${easyqcid}.png"
```

**Windows** (Direct):

```text
explorer "${pictures_dir}/${easyqcid}.png"
```

![The picture viewer with the check image of this item](../images/view-picture.png)

If EasyQC should close the previous picture when you go on, write the name of the picture viewer itself, such as `eog "…"` on GNOME.

### Web pages: the reports of fMRIPrep, QSIPrep and MRIQC

**Linux** (Direct):

```text
xdg-open "${reports_dir}/${easyqcid}.html"
```

**macOS** (Direct):

```text
open "${reports_dir}/${easyqcid}.html"
```

**Windows** (Direct):

```text
explorer "${reports_dir}/${easyqcid}.html"
```

The default browser opens a tab for every item, and they pile up. With the name of the browser and `--new-window`, every item gets its own window:

**The same on all three systems** (Direct):

```text
"${browser}" --new-window "${reports_dir}/${easyqcid}.html"
```

![The browser with the web page of this item](../images/view-web.png)

`${browser}` is the location of your browser ([section 6.1](#61-ways-to-start-a-program)). Firefox, Chrome and Edge all know `--new-window`. If the browser is already running, the new window belongs to it, and EasyQC still cannot close it. To have only one window, close your other browser windows before you start QC.

| Pipeline | Where the report is | Command |
| --- | --- | --- |
| fMRIPrep | `sub-001.html` in the output folder | `"${browser}" --new-window "${fmriprep_dir}/sub-${sub}.html"` |
| QSIPrep | `sub-001.html` in the output folder | `"${browser}" --new-window "${qsiprep_dir}/sub-${sub}.html"` |
| MRIQC | `sub-001_T1w.html` in the output folder | `"${browser}" --new-window "${mriqc_dir}/${report_name}"` |

The reports refer to their figures by relative paths, so keep the HTML file together with the folder `figures` beside it. Reports on a web server open the same way; write the address instead of the path, for example `"${browser}" --new-window "https://…/sub-${sub}.html"`.

The file `group_T1w.tsv` of MRIQC holds the metrics of every item. Merge it into the list ([section 4.5](04-lists.md#45-write-to-the-master-qc-list)) and use the metrics to filter the items that need a closer look.

## 6.10 conda environments and Docker

### Programs in a conda environment

Usually **you do not have to activate the environment; the full path of the program inside it is enough**. Activate the environment once in a terminal and find the path:

```bash
conda activate mriqc
which mriqc          # Windows: where mriqc
```

| System | Python in the environment `qc` | Other programs in the environment |
| --- | --- | --- |
| Linux | `/home/me/miniconda3/envs/qc/bin/python` | `/home/me/miniconda3/envs/qc/bin/…` |
| macOS | `/Users/me/miniconda3/envs/qc/bin/python` | `/Users/me/miniconda3/envs/qc/bin/…` |
| Windows | `C:/Users/me/miniconda3/envs/qc/python.exe` | `C:/Users/me/miniconda3/envs/qc/Scripts/….exe` |

There are three ways, shown here for Linux; on the other systems use the places above:

| Way | Command | Good for |
| --- | --- | --- |
| Full path (Direct) | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes "${t1}"` | most Python programs |
| `conda run` (Direct) | `/home/me/miniconda3/bin/conda run --no-capture-output -n mriqc mriqc --version` | programs that need an active environment. `--no-capture-output` shows their output while they run |
| Activate, then run (Shell) | `. /home/me/miniconda3/etc/profile.d/conda.sh && conda activate mriqc && mriqc …`; Batch on Windows: `call C:\Users\me\miniconda3\condabin\conda.bat activate mriqc && mriqc …` | several programs of the environment in one command |

Your own scripts work the same way: `/home/me/miniconda3/envs/qc/bin/python /home/me/scripts/plot_fd.py "${confounds}"`. A script can draw a figure and open a window, and EasyQC treats it like any viewer.

The conda environment of FSL is an exception. `conda run` does not set `FSLDIR`, so its command-line tools still need way 2 of [section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment).

### Process this item with a program in Docker

This runs MRIQC for the current item.

**Linux** (Shell):

```bash
docker run --rm --init -u "$(id -u):$(id -g)" -e HOME=/work/home \
  -v "${bids_dir}":/data:ro -v "${mriqc_dir}":/out -v "${work_dir}":/work \
  nipreps/mriqc:24.0.2 /data /out participant \
  --participant-label ${sub} -m T1w --no-sub -w /work
```

**macOS and Windows** (Direct). Files written by Docker Desktop belong to you anyway, so `-u` and `HOME` are not needed:

```bash
docker run --rm --init \
  -v "${bids_dir}:/data:ro" -v "${mriqc_dir}:/out" -v "${work_dir}:/work" \
  nipreps/mriqc:24.0.2 /data /out participant \
  --participant-label ${sub} -m T1w --no-sub -w /work
```

| Option | Why |
| --- | --- |
| `--init` | **Always add it.** Without it, going to another item or closing the window only stops the `docker` command, and the container keeps running in the background |
| `--rm` | Deletes the container when it ends |
| `-v "host path":container path` | Gives the data to the container. The arguments after the image use the paths **inside the container** (`/data`), not those of the host. Add `:ro` for data that must not change |
| `-u "$(id -u):$(id -g)"` | Writes files as you; otherwise they belong to root. HOME inside the container may then be read-only; point it to a writable place with `-e HOME=…` |
| `:24.0.2` | A fixed version instead of `latest` |

`docker` must run without `sudo`. One item takes several minutes; follow it under “Run output” in the debug window.

On Linux, a program with windows inside a container, such as Freeview in a FreeSurfer image, also needs your display: add `-e DISPLAY="$DISPLAY" -v /tmp/.X11-unix:/tmp/.X11-unix:ro` and run `xhost +si:localuser:"$(id -un)"` once before. If you can install the program on your computer, that is easier.

Singularity and Apptainer, common on clusters, are similar:

```bash
apptainer exec -B ${bids_dir}:/data:ro /opt/images/freesurfer.sif freeview -v "/data/sub-${sub}/anat/sub-${sub}_T1w.nii.gz"
```

## 6.11 When something does not open

| What you see | Look here first |
| --- | --- |
| Program not found, exit code 127 | Write the full path of the program, or add to the environment as in [section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment) |
| It opens and disappears at once | “Run output” in the debug window. Often a variable such as `FREESURFER_HOME` is missing |
| It opens but cannot find a file | The path in “Expanded command”, piece by piece. Is the constant right? Is the column right for this item? |
| The path is cut at a space | Put double quotes around the whole path |
| `source: not found` | Write `.` instead, or use `bash -c '…'` |
| The scene opens without images | The new scene and the template are not at the same folder depth ([section 6.5](#65-connectome-workbench-wb_view)) |
| The old window stays when you go on | Check “Close viewers managed by EasyQC before relaunching”, and do not start the program through `open` or `xdg-open` |
| The window is closed, but the container still runs | Add `--init` to `docker run` |

## 6.12 Plots from your own code

If there is no check image, let the module run a few lines of code that draw one. Choose “Temporary script” and a language ([section 5.6](05-modules.md#56-four-ways-to-run)). The three scripts below do the same: they read the head motion file `rest_mc.1D` of ISYB, with one row per time point, three columns of rotation and three of translation, and draw the curves so that you see sudden jumps.

![Two rows of curves: rotation above, translation below](../images/view-plot.png)

The code is the same on all three systems. Only the program under “Run with” differs:

| Language | Linux | macOS | Windows |
| --- | --- | --- | --- |
| Python (with matplotlib) | `/home/me/miniconda3/envs/qc/bin/python` | `/Users/me/miniconda3/envs/qc/bin/python` | `C:/Users/me/miniconda3/envs/qc/python.exe` |
| MATLAB | `matlab` | `/Applications/MATLAB_R2023b.app/bin/matlab` | `matlab` |
| R | `Rscript` | `Rscript` | `C:/Program Files/R/R-4.3.1/bin/Rscript.exe` |

**Python**:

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

If no window appears and there is no error, this Python has nothing to show figures with. Run `pip install PyQt6`.

**MATLAB**. On Windows use R2020a or newer. Earlier versions read code in the encoding of the system and garble Chinese and other non-English characters in the code or in paths.

```matlab
mc = load('-ascii', '${ccs_dir}/${sub}/${moddir}/rest_mc.1D');
figure('Position', [100 100 1000 600]);
subplot(2, 1, 1); plot(mc(:, 1:3)); ylabel('rotation (deg)');
title('${easyqcid}', 'Interpreter', 'none'); legend('roll', 'pitch', 'yaw');
subplot(2, 1, 2); plot(mc(:, 4:6)); ylabel('shift (mm)'); xlabel('volume');
legend('superior', 'left', 'posterior');
```

**R**:

```r
mc <- as.matrix(read.table("${ccs_dir}/${sub}/${moddir}/rest_mc.1D"))
par(mfrow = c(2, 1), mar = c(4, 4, 2, 1))
matplot(mc[, 1:3], type = "l", lty = 1, main = "${easyqcid}", xlab = "", ylab = "rotation (deg)")
legend("bottomleft", c("roll", "pitch", "yaw"), col = 1:3, lty = 1, bty = "n")
matplot(mc[, 4:6], type = "l", lty = 1, xlab = "volume", ylab = "shift (mm)")
legend("bottomleft", c("superior", "left", "posterior"), col = 1:3, lty = 1, bty = "n")
```

The program ends when you close the figure, and EasyQC closes it when you go to the next item. If the code is long or several modules use it, save it as a script and write one line in the module, for example `python3 /data/ISYB/scripts/plot_motion.py "${ccs_dir}/${sub}/${moddir}/rest_mc.1D"`.

## 6.13 Faster opening

After you choose the next item, almost all of the waiting is for the viewer to start and read its files. The table was measured with ISYB, in seconds from the click until the picture stands still, for the first item / the following items:

| What is opened | Windows | macOS | Linux |
| --- | --- | --- | --- |
| MRIcroGL, one image | 2.0 / 2.6 | 2.4 / 2.6 | 1.5 / 1.6 |
| Freeview, one image | 7.2 / 3.5 | 2.5 / 2.6 | 2.1 / 2.3 |
| Freeview, with four surfaces | 11.5 / 12.4 | 9.2 / 10.0 | 14.7 / – |
| Freeview, with parcellation | 14.1 / 15.2 | 11.3 / 12.1 | 14.9 / – |
| Freeview, with mask and window options | 17.2 / 18.5 | 17.8 / 17.8 | 22.3 / – |
| wb_view, one image | 8.3 / 8.7 | 2.2 / 1.9 | 1.9 / 1.9 |
| wb_view, one image, `-style Fusion` | 3.6 / 4.3 | 1.8 / 1.8 | 1.7 / 2.0 |
| wb_view, scene for the registration | 11.3 / 11.6 | 11.2 / 9.2 | 4.3 / 4.1 |
| wb_view, scene for the registration, `-style Fusion` | 6.8 / 7.4 | as in the row above | 4.0 / 4.2 |
| wb_view, scene for maps, `-style Fusion` | 5.0 / 5.4 | 2.2 / 2.2 | 2.8 / 2.5 |
| FSLeyes, one image | 11.0 / 2.3 | 7.2 / 8.1 | 2.4 / 3.4 |
| ITK-SNAP, one image | 2.6 / 3.4 | 2.7 / 2.2 | 2.5 / 1.7 |
| mrview, one image | 1.1 / 1.4 | 0.9 / 0.5 | 0.3 / 0.4 |
| Surf Ice, one surface | 1.1 / 1.6 | 1.3 / 1.1 | 0.6 / 0.8 |

Windows is a laptop with a Ryzen 7 4800H (Freeview and FSLeyes in WSL), macOS an M1 Max, and Linux a VNC desktop on a Xeon 6330 server, drawn by the processor and not by a graphics card. The columns therefore do not tell which system is faster; compare the rows within a column to see what saves time.

“–” was not measured correctly: Freeview 6.0 on this Linux computer shows the image, pauses for some seconds and then draws the surfaces, and the measurement ended in the pause. Five items in a row with the same files, as in the example of the article, took 18 to 24 seconds each.

- **Load only what the check needs.** In Freeview, the four surfaces, the parcellation and the mask take several seconds each and turn two or three seconds into about twenty. For head motion use MRIcroGL or step 1 of Freeview, and keep step 4 for the surface reconstruction.
- **Add `-style Fusion` to wb_view on Windows.** It saves four or five seconds per item.
- **With many items, go through them with a fast module first.** If an item opens two programs, you wait for the slower one. Use a module that opens only the raw image to take out what is clearly not good enough, and let the slow module show only the rest ([section 5.3](05-modules.md#53-which-items-to-check)).
- **The first item is slower.** After the computer starts, WSL has to start as well. Open any item before you begin; after that it is faster.
- **Get rid of windows that come up at the start.** Open ITK-SNAP (updates) and DSI Studio (license agreement) once by hand.
- **MATLAB starts anew for every item**, which takes from a few seconds to half a minute. With many items use Python or R, which need about a second.

To find out how long your own module takes, choose “Run” in the debug window and count the seconds until the image is there. Then leave out a file and compare.

> **What was checked.** The following were started by EasyQC and looked at one by one; on macOS the scene for the registration was looked at in a terminal.
>
> - **Linux** (Ubuntu 22.04): Freeview of FreeSurfer 6.0.0, MRIcroGL 1.2, wb_view 1.5.0, FSLeyes of FSL 6.0.7, ITK-SNAP 4.6.0, mrview 3.0.8, Surf Ice 1.0, the picture viewer, Chrome, and the plots in Python and R. Also looked at on a computer with Ubuntu 24.04: Freeview from the source code of December 2026, the file manager, the registration of the functional image in Freeview, and the plot in Octave.
> - **macOS** (15.5, Apple silicon): Freeview 7.3.2, MRIcroGL 1.2, wb_view 2.0.1, FSLeyes 1.20.2, ITK-SNAP 4.6.0, mrview 3.0.8, Surf Ice 1.0, Finder, Preview, Chrome, and the plots in Python and R.
> - **Windows** (10 22H2): Freeview 7.4.1 and FSLeyes 1.20.2 in WSL, MRIcroGL 1.2, wb_view 2.2.1, ITK-SNAP 4.6.0, mrview 3.0.8, Surf Ice 1.0, the file explorer, web pages in Chrome, and the plots in R and MATLAB R2019b.
>
> DSI Studio was checked on Ubuntu 24.04 for opening an image and loading a bundle; the direction and the zoom follow its source code. On macOS and Windows it stopped at the license agreement, and no image was seen. Version 6.0 of Freeview has all options used here except `edgecolor=overlay` ([section 6.2](#step-3-add-the-parcellation-colors-and-contrast)). Temporary scripts in MATLAB R2026b were checked on Linux for starting, placeholders, errors and plots. `conda run`, the setup scripts of FSL, and `--init` and `-u` of Docker were checked on Ubuntu.
>
> Not checked: opening pictures and web pages with `explorer` on Windows, which stopped at the question which program to use; step 3 of FSLeyes on Windows without the window options; the registration in Freeview and the map without a scene on macOS and Windows; the PowerShell form that replaces only file names; the forms for conda and Docker on macOS and Windows; the plot in Python on Windows; that MATLAB ends when its figures are closed; `bash -lc 'module load …'`; the `bash -c` form for the tools of FreeSurfer; programs with windows in containers; and Apptainer.
