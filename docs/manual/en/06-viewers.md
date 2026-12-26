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

The pictures are real: each shows what the command opened for subject 001 of ISYB.

## 6.1 Ways to start a program

The same program can be started in several ways. Here they are for opening one image:

| Way | Command | Execution mode | Notes |
| --- | --- | --- | --- |
| Program name | `freeview -v ${img}` | Direct | The shortest. The program is found through the settings of your terminal ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)) |
| Full path | `/opt/workbench/bin_linux64/wb_view ${img}` | Direct | Depends on no settings and is always this version |
| Path in a constant | `${mricrogl_dir} ${img}` | Direct | The same, and on another computer you change only the constant. **Recommended** |
| Set up the environment first | `export FREESURFER_HOME=… && export PATH=… && freeview -v ${img}` | Shell | For programs that need other variables, and for modules you give away |
| Setup in a constant | `${fs_env} && freeview -v ${img}` | Shell | The same, shared by several modules |
| Program in a conda environment | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes ${img}` | Direct | Point into the `bin` folder of the environment; no activation needed ([section 6.10](#610-conda-environments-and-docker)) |
| Container | `docker run --rm --init … image …` | Shell | The program does not have to be installed ([section 6.10](#610-conda-environments-and-docker)) |
| Script | `${mricrogl_dir}` as the program, and a script in the field | Temporary script | MRIcroGL and Surf Ice, or your own MATLAB or R code ([section 6.12](#612-plots-from-your-own-code)) |
| Default program of the system | `xdg-open`, `open`, `explorer` | Direct | Folders, pictures, web pages ([section 6.9](#69-folders-pictures-and-web-pages)) |

To write a new command, first get it to work for one image in the terminal. Then replace the parts of the paths that change with placeholders, and choose “Run” in the debug window.

- `${subjects_dir}`, `${hcp_dir}` and so on are constants of ISYB; `${sub}`, `${moddir}` and so on are columns of its list. Use your own instead.
- `${fsleyes}`, `${itksnap}`, `${mrview}`, `${surfice}`, `${dsi_studio}` and `${browser}` are constants too. Their value is the full path of the program, or just its name if that works in your terminal.
- For commands on several lines, which end in `\`, choose “Shell”. For one line keep the default. Where the text says “Temporary script”, follow the description.
- If a path may contain spaces, put double quotes around all of it: `"${subjects_dir}/${sub}/…"`.

## 6.2 Freeview

Freeview comes with FreeSurfer. It is good at drawing surfaces on slices and also shows them in 3D. `FREESURFER_HOME` and `PATH` must be set ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)). There is no official version for Windows.

A command has the form `freeview [window options] -v volume:option:option … -f surface:option:option …`. **Options follow the file after a colon**, without spaces.

### Step 1: open an image

```text
freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz
```

![Freeview with a T1 image](../images/view-freeview-1.png)

After `-v` come one or more volumes. This is enough to go through raw images quickly and look for ghosts, stripes, signal loss and coverage. The module `anatomy` of ISYB is exactly this line.

### Step 2: add the surfaces

```bash
freeview \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz \
  -f ${subjects_dir}/${sub}/surf/lh.white \
     ${subjects_dir}/${sub}/surf/rh.white \
     ${subjects_dir}/${sub}/surf/lh.pial \
     ${subjects_dir}/${sub}/surf/rh.pial
```

![White and pial surfaces added, all outlines in yellow](../images/view-freeview-2.png)

After `-f` come the surfaces, drawn as outlines on the slices. All four are yellow, so you cannot tell the white surface from the pial surface. Step 3 solves this.

### Step 3: add the parcellation, colors and contrast

```bash
freeview \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

![White surface in red, pial surface colored by region](../images/view-freeview-3.png)

| New part | What it does |
| --- | --- |
| `:edgecolor=red` | The color of the outline; red for the white surface |
| `:annot=…` | Loads a parcellation, which colors the regions in the 3D view |
| `:edgecolor=overlay` | The outline takes the colors of the parcellation, so you check the border and the regions together |
| `:grayscale=0,3500` | A fixed display range, so that every item has the same brightness. Choose the numbers for your own data (see [the end of this section](#a-tip-the-image-is-too-white-or-too-dark)) |

### Step 4: add the mask and fix the window

```bash
freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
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

```bash
freeview -layout 4 -viewport axial -viewsize 800 750 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red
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

MRIcroGL starts fast, shows transparent overlays clearly and runs on all three systems. It needs no environment variables; put its full path into the constant `mricrogl_dir`. On macOS the path goes into the `.app`: `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL`.

### Step 1: open an image

```text
${mricrogl_dir} "${bids_dir}/${path2file}/${filename}"
```

![MRIcroGL with the raw T1 image](../images/view-mricrogl-1.png)

For a single image the file is enough. From step 2 on, a script controls the overlay, the colors and the window. Choose “Temporary script” as the execution mode and Python as the language, enter `${mricrogl_dir}` under “Run with” and write the script into the field. EasyQC stores it in a temporary file and hands it to MRIcroGL ([section 5.6](05-modules.md#56-four-ways-to-run)).

### Step 2: add the mask

```python
import gl
gl.loadimage("{subjects_dir}/{sub}/mri/orig/001.mgz")
gl.overlayload("{subjects_dir}/{sub}/mri/mask.nii.gz")
gl.opacity(1, 30)
```

![The transparent brain mask on the T1 image](../images/view-mricrogl-2.png)

`loadimage` loads the background image, which is number 0. Every `overlayload` adds a layer, numbered 1, 2 and so on. `opacity(1, 30)` sets the opacity of layer 1 to 30%. 0 is invisible and 100 is solid; use 20–40 to judge borders.

### Step 3: fix the colors, the position and the window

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

First group, a temporary script with the program `${mricrogl_dir}`:

```python
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

The second group is the Freeview command of step 4 in [section 6.2](#62-freeview).

- Choose “Add command group” on the module page to add the second one. The groups run independently, and either may open first. Commands that depend on each other belong in one Shell group.
- Use `gl.windowposition` to put MRIcroGL on one side and move Freeview to the other, which it remembers. Then they do not cover each other.
- When you go to another item, both windows close and open again, as long as “Close viewers managed by EasyQC before relaunching” is checked in the module.

## 6.5 Connectome Workbench (wb_view)

wb_view is made for HCP-style data: CIFTI, GIFTI and `fs_LR` meshes. It needs no environment variables, so the full path is enough. Its most useful feature is the **scene**: you arrange the display for one item, save it, and all other items look the same.

### Step 1: open an image

```text
wb_view ${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz
```

![wb_view with the T1 image in standard space](../images/view-wbview-1.png)

### Step 2: open several files and fix the window

```bash
wb_view -no-recent-files-dialog -window-size 1400 900 -window-pos 50 50 \
  ${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz \
  ${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/${moddir}.nii.gz \
  ${hcp_dir}/${sub}/MNINonLinear/${sub}.L.white.164k_fs_LR.surf.gii \
  ${hcp_dir}/${sub}/MNINonLinear/${sub}.R.white.164k_fs_LR.surf.gii \
  ${hcp_dir}/${sub}/MNINonLinear/${sub}.L.pial.164k_fs_LR.surf.gii \
  ${hcp_dir}/${sub}/MNINonLinear/${sub}.R.pial.164k_fs_LR.surf.gii
```

![All files are loaded, but nothing is arranged yet](../images/view-wbview-2.png)

| Part | What it does |
| --- | --- |
| The files | Volumes, surfaces and CIFTI files to open |
| `-no-recent-files-dialog` | Skips the dialog with recent files |
| `-window-size width height`, `-window-pos left top` | **Size and position of the window** |
| `-style Fusion` | Another look. On Windows, Workbench 2.2.1 needs seven or eight seconds to show its window, and two or three with this option |

All files are loaded, but you still have to switch to the volume view, choose layers, draw outlines and set colors, and **there are no command-line options for colors, opacity and layers**. This is fine for a few items. For dozens of them use a scene.

### Step 3: arrange it once, use it for every item

This is `coregistrationHCP` of ISYB. It draws the white surface (green) and the pial surface (blue) on the functional image in standard space, to check the registration.

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

![With the scene: the colored functional image and the outlines, three slices side by side](../images/view-wbview-3.png)

Scenes are a feature of wb_view. A scene is a text file that records which files are open and how they are shown. The command above replaces the number 001 in the template with the current subject, saves the result as the scene of this item, and opens it.

| Part | What it does |
| --- | --- |
| `SCENE="…/hcp_qc.scene"` | Where the scene of this item goes |
| `sed "s/001/${sub}/g; …"` | Replaces every `001` of the template with the current subject, and `rest` with the current run folder |
| `> "$SCENE" &&` | Writes the new file, and continues only if that worked |
| `wb_view -scene-load-hd "$SCENE" 1` | Opens its first scene and hides the scene dialog |

**How to make the template**, once:

1. Open `001_rest01` with the command of step 2 and arrange it: choose the volume view, take the functional image as the background and set its colors, check the white and pial surfaces of both hemispheres and set the color and width of their outlines, and adjust the size of the window.
2. Open the scene window (the clapperboard in the toolbar, or Window › Scenes). Choose New to create a scene file and save it in **the result folder of this item**: `/data/ISYB/HCP_DIR/001/MNINonLinear/Results/rest/template.scene`.
3. Choose Add to add a scene and give it a name. **If you changed the colors of an image, check “Add modified palette color mapping to scene”**; otherwise the colors are not part of the scene. Then choose Save.
4. When you close wb_view, do not save the image files. If the colors are stored in the image of 001, only 001 is colored and everybody else is gray.
5. Put the path of the template into the constant `TEMPLATE_SCENE`, start the module and **look at a second subject**. With 001 alone you cannot see problems with colors or paths.

**Three common mistakes:**

- **The new scene must be at the same depth as the template.** The paths inside a scene are relative, such as `../../001.L.white.164k_fs_LR.surf.gii`, which means two folders above the scene file. In `/tmp` or at another level wb_view does not find the files. The command above puts the scene into `Results/rest/` of each subject, which is right.
- **The replaced text must not appear anywhere else by chance.** In the scenes of ISYB, `001` occurs only in file names, so replacing it is safe. If your identifiers are short or common (`1`, `01`, `test`), replace only that part of the file name:

  ```bash
  sed "s#001\.\([LR]\)\.#${sub}.\1.#g; s#rest\.nii#${moddir}.nii#g" "${TEMPLATE_SCENE}" > "$SCENE"
  ```
- **The result folder must be writable.** If the data is read-only, change the paths of the template to absolute ones, once. The new scenes can then go elsewhere, for example to `/tmp/${easyqcid}.scene`:

  ```bash
  D=/data/ISYB/HCP_DIR/001/MNINonLinear
  sed "s#>\.\./\.\./#>$D/#g; s#>rest\.nii\.gz<#>$D/Results/rest/rest.nii.gz<#g" template.scene > template_abs.scene
  ```

After you change the template, every item you open from then on uses the new layout; the module stays as it is. **When you share this module, give `template.scene` away with it.** Windows has no `sed`: install Git for Windows and use its `bash -c "…"`, or replace the text with a small Python script.

### Step 4: maps on a standard surface

Maps on the surface (`.dscalar.nii`, `.dtseries.nii`) can be opened together with a standard surface:

```text
wb_view -no-recent-files-dialog ${surfmodalL} ${surfmodalR} ${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii
```

The two standard surfaces are the same for all items, so they are constants. The map differs, and its path is built from `easyqcid`. At first you see a gray surface; check On in the Overlay ToolBox below to show the map. To avoid doing this for every item, use a scene again. This is `checkSFC` of ISYB:

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
sed "s/001_rest01/${easyqcid}/g" "${TEMPLATE_SFC}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

![Connectivity maps from four directions](../images/view-wbview-4.png)

If a file holds several maps, here four seeds, switch between them in the column Map of the Overlay ToolBox. Look for a continuous large-scale network, and for scattered patches or widespread positive correlation.

## 6.6 FSLeyes

FSLeyes shows volumes, statistical maps and masks and has many command-line options. Since FSL 6.0.6 it is part of the conda environment of FSL, with the full path `/usr/local/fsl/bin/fsleyes`. It does not need `FSLDIR`; close the message “$FSLDIR is not set” if it appears.

### Step 1: open an image

```text
${fsleyes} "${bids_dir}/${path2file}/${filename}"
```

![FSLeyes with the raw T1 image, rather dark](../images/view-fsleyes-1.png)

The image looks dark because the display range follows the largest value in the image, and a few very bright voxels are enough to darken everything else. Step 3 fixes the range with `-dr`.

### Step 2: add the mask

```text
${fsleyes} "${subjects_dir}/${sub}/mri/orig/001.mgz" "${subjects_dir}/${sub}/mri/mask.nii.gz" -cm red -a 30
```

![The mask in transparent red](../images/view-fsleyes-2.png)

**Options follow the file they belong to.** `-cm red -a 30` only affects the mask: red, with an opacity of 30 out of 100. If the two images cover different areas, a red message appears at the lower right; they are still aligned by their coordinates.

### Step 3: fix the range, draw outlines, arrange the slices

```bash
${fsleyes} -s ortho -lo horizontal -hc \
  "${subjects_dir}/${sub}/mri/orig/001.mgz" -dr 0 3500 \
  "${subjects_dir}/${sub}/mri/mask.nii.gz" -ot mask -mc 1 0 0 -o -w 3
```

![Three slices in a row, the mask as a red outline](../images/view-fsleyes-3.png)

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

ITK-SNAP shows segmentations and lets you edit them. The full path is enough to start it. It reads NIfTI (`.nii`, `.nii.gz`); convert `.mgz` files to NIfTI first.

### Step 1: open an image

```text
${itksnap} -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz"
```

![ITK-SNAP with the mean functional image](../images/view-itksnap-1.png)

`-g` is the main image, here the mean functional image registered to the structural image.

### Step 2: add the segmentation

```text
${itksnap} -g "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz" -s "${subjects_dir}/${sub}/mri/mask.nii.gz"
```

![The brain mask as a segmentation](../images/view-itksnap-2.png)

`-s` is the segmentation. It must have as many voxels as the main image. The brain mask shows here whether the functional image covers the whole brain.

### Step 3: fix the window and the zoom

```bash
${itksnap} --geometry 1400x950+0+0 -z 2 \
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

ISYB has no diffusion data. The bundles in this section come from the HCP1065 population atlas ([Yeh, 2022](https://doi.org/10.1038/s41467-022-32595-4), CC BY-SA 4.0), converted to `.tck` from the atlas file that comes with DSI Studio. They lie on the image of subject 001 in standard space, only to explain the commands. `${tracts_dir}` is the folder with the bundles. For your own data, the bundles and the image must be in the same space.

### mrview

**Step 1: open an image.** For several images, write them one after the other and switch between them in the menu Image:

```text
${mrview} "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

![mrview with the T1 image in standard space](../images/view-mrview-1.png)

**Step 2: load bundles.** A slice only shows the points where fibers pass through it. The color is the direction: red for left–right, green for front–back, blue for up–down.

```bash
${mrview} "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  -tractography.load "${tracts_dir}/CST.tck"
```

![On an axial slice the corticospinal tracts are two small clusters](../images/view-mrview-2.png)

**Step 3: three slices, a thicker slab, a fixed window.**

```bash
${mrview} "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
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

Step 1 only needs a file. From step 2 on use a script: “Temporary script”, Python as the language, and `${surfice}` under “Run with”. The scripts are similar to those of MRIcroGL.

**Step 1: open a surface.**

```text
${surfice} "${hcp_dir}/${sub}/MNINonLinear/${sub}.L.pial.164k_fs_LR.surf.gii"
```

![Surf Ice with the left pial surface](../images/view-surfice-1.png)

**Step 2: load a bundle and make the cortex transparent.** Through a solid cortex you cannot see the bundle inside it.

```python
import gl
gl.meshload("{hcp_dir}/{sub}/MNINonLinear/{sub}.L.pial.164k_fs_LR.surf.gii")
gl.trackload("{tracts_dir}/AF_left.tck")
gl.shaderxray(0.7, 0.6)
```

![The left arcuate fasciculus seen through the cortex](../images/view-surfice-2.png)

Both numbers of `shaderxray` lie between 0 and 1. The first is the opacity of the cortex, the second is how much of the bundle shows through.

**Step 3: fix the direction, the colors and the width.**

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

**Step 1: open a file.** Images, `.fz`, `.fib.gz` and bundles all open this way:

```text
${dsi_studio} "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

On Windows, version 2026.7.25 only shows its start page this way, without the image. Use the command of step 2 there, without `--cmd` if you only want the image.

**Step 2: load a bundle on top of an image.** For your own diffusion data, `--source` is the reconstruction, `.fz` or `.fib.gz`:

```bash
${dsi_studio} --action=vis --stay_open=1 \
  --source="${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz" \
  --cmd="open_tract,${tracts_dir}/CST.tck"
```

**Step 3: fix the direction and the zoom.**

```bash
${dsi_studio} --action=vis --stay_open=1 \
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

With `--action=vis`, the window takes about ten seconds to appear. The window with the license agreement comes up at every start until you accept it there. Read it first; accepting also signs you in to the server of DSI Studio.

## 6.9 Folders, pictures and web pages

Not every check needs an image viewer. For the following ones the programs of your system are enough, and the ratings go into EasyQC in the same way:

| System | Command |
| --- | --- |
| Linux | `xdg-open "path"` (some systems also have `open`) |
| macOS | `open "path"` |
| Windows | `explorer "path"`, with `\` in the path |

These commands hand the file to another program and end, so **EasyQC cannot close the window**; you close it yourself. With many items, use the second form below for pictures and web pages.

### Folders: did the processing finish?

```text
xdg-open "${subjects_dir}/${sub}"
```

![The file manager with the results of this subject](../images/view-folder.png)

Use this to check whether the processing finished and whether the important files are there. It also shows that a module does not have to be about images: anything that means opening something and recording a judgement can be set up this way.

### Pictures: the check images of a pipeline

Many pipelines write PNG or SVG images for checking. With one picture per item, write its path with placeholders:

```text
xdg-open "${pictures_dir}/${easyqcid}.png"
```

![The picture viewer with the check image of this item](../images/view-picture.png)

If EasyQC should close the previous picture when you go on, write the name of the picture viewer itself, such as `eog "…"` on GNOME.

### Web pages: the reports of fMRIPrep, QSIPrep and MRIQC

```text
xdg-open "${reports_dir}/${easyqcid}.html"
```

The default browser opens a tab for every item, and they pile up. With the name of the browser and `--new-window`, every item gets its own window:

```text
${browser} --new-window "${reports_dir}/${easyqcid}.html"
```

![The browser with the web page of this item](../images/view-web.png)

`${browser}` is `firefox`, `google-chrome` or another browser. If the browser is already running, the new window belongs to it, and EasyQC still cannot close it. To have only one window, close your other browser windows before you start QC.

| Pipeline | Where the report is | Command |
| --- | --- | --- |
| fMRIPrep | `sub-001.html` in the output folder | `${browser} --new-window "${fmriprep_dir}/sub-${sub}.html"` |
| QSIPrep | `sub-001.html` in the output folder | `${browser} --new-window "${qsiprep_dir}/sub-${sub}.html"` |
| MRIQC | `sub-001_T1w.html` in the output folder | `${browser} --new-window "${mriqc_dir}/${report_name}"` |

The reports refer to their figures by relative paths, so keep the HTML file together with the folder `figures` beside it. Reports on a web server open the same way; write the address instead of the path, for example `${browser} --new-window "https://…/sub-${sub}.html"`.

The file `group_T1w.tsv` of MRIQC holds the metrics of every item. Merge it into the list ([section 4.5](04-lists.md#45-write-to-the-master-qc-list)) and use the metrics to filter the items that need a closer look.

## 6.10 conda environments and Docker

### Programs in a conda environment

Usually **you do not have to activate the environment; the full path of the program inside it is enough**. Activate the environment once in a terminal and find the path with `which`:

```bash
conda activate mriqc
which mriqc          # /home/me/miniconda3/envs/mriqc/bin/mriqc
```

| Way | Command | Good for |
| --- | --- | --- |
| Full path (Direct) | `/home/me/miniconda3/envs/fsleyes/bin/fsleyes "${t1}"` | most Python programs |
| `conda run` (Direct) | `/home/me/miniconda3/bin/conda run --no-capture-output -n mriqc mriqc --version` | programs that need an active environment. `--no-capture-output` shows their output while they run |
| Activate, then run (Shell) | `. /home/me/miniconda3/etc/profile.d/conda.sh && conda activate mriqc && mriqc …` | several programs of the environment in one command |

Your own scripts work the same way: `/home/me/miniconda3/envs/qc/bin/python /home/me/scripts/plot_fd.py "${confounds}"`. A script can draw a figure and open a window, and EasyQC treats it like any viewer.

The conda environment of FSL is an exception. `conda run` does not set `FSLDIR`, so its command-line tools still need way 2 of [section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment).

### Process this item with a program in Docker

This runs MRIQC for the current item (Shell):

```bash
docker run --rm --init -u "$(id -u):$(id -g)" -e HOME=/work/home \
  -v "${bids_dir}":/data:ro -v "${mriqc_dir}":/out -v "${work_dir}":/work \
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

A program with windows inside a container, such as Freeview in a FreeSurfer image, also needs your display: add `-e DISPLAY="$DISPLAY" -v /tmp/.X11-unix:/tmp/.X11-unix:ro` and run `xhost +si:localuser:"$(id -un)"` once before. If you can install the program on your computer, that is easier.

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

**Python**. The program is a Python that has matplotlib, such as `/home/me/miniconda3/envs/qc/bin/python`:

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

**MATLAB**. The program is `matlab`:

```matlab
mc = load('-ascii', '${ccs_dir}/${sub}/${moddir}/rest_mc.1D');
figure('Position', [100 100 1000 600]);
subplot(2, 1, 1); plot(mc(:, 1:3)); ylabel('rotation (deg)');
title('${easyqcid}', 'Interpreter', 'none'); legend('roll', 'pitch', 'yaw');
subplot(2, 1, 2); plot(mc(:, 4:6)); ylabel('shift (mm)'); xlabel('volume');
legend('superior', 'left', 'posterior');
```

**R**. The program is `Rscript`:

```r
mc <- as.matrix(read.table("${ccs_dir}/${sub}/${moddir}/rest_mc.1D"))
par(mfrow = c(2, 1), mar = c(4, 4, 2, 1))
matplot(mc[, 1:3], type = "l", lty = 1, main = "${easyqcid}", xlab = "", ylab = "rotation (deg)")
legend("bottomleft", c("roll", "pitch", "yaw"), col = 1:3, lty = 1, bty = "n")
matplot(mc[, 4:6], type = "l", lty = 1, xlab = "volume", ylab = "shift (mm)")
legend("bottomleft", c("superior", "left", "posterior"), col = 1:3, lty = 1, bty = "n")
```

The program ends when you close the figure, and EasyQC closes it when you go to the next item. If the code is long or several modules use it, save it as a script and write one line in the module, for example `python3 /data/ISYB/scripts/plot_motion.py "${ccs_dir}/${sub}/${moddir}/rest_mc.1D"`.

> **What was checked.** The commands and pictures of this chapter were started by EasyQC on Ubuntu 24.04 and looked at one by one: Freeview (source code of December 2026), MRIcroGL 1.2, wb_view 1.5.0, FSLeyes 1.20, ITK-SNAP 4.2.2, mrview 3.0.4, Surf Ice 1.0, the file manager, the picture viewer, the browser, and the plots in Python, R and Octave. Version 6.0 of Freeview has all options used here. For DSI Studio (December 2026) only opening an image and loading a bundle were checked; the direction and the zoom follow its source code. Temporary scripts in MATLAB R2026b were checked on Linux for starting, placeholders, errors and plots. `conda run`, the setup scripts of FSL, and `--init` and `-u` of Docker were checked on Ubuntu with the code that EasyQC uses to start programs. Not checked: that MATLAB ends when its figures are closed, the forms for Windows and macOS, `bash -lc 'module load …'`, the `bash -c` form for the tools of FreeSurfer, programs with windows in containers, and Apptainer.
