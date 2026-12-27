# 10 Worked example: from the example data to an inclusion list

This chapter goes through the whole process with the ISYB example data. It starts from the images and processing results of five subjects, checks structural images, registration and functional connectivity, and ends with a table that says which data can be used. Every step tells you what to enter, what you should see and why. With your own data the steps are the same.

You will create a new project called `demo`. The finished project `ISYB` in the data uses the same data and the same modules, so you can compare them at the end ([section 10.10](#1010-compare-with-the-finished-project-isyb)).

## 10.1 What is in the example data

Five subjects (`001`–`005`) with one scan each: a T1 image and a resting-state functional image. Besides the raw data there are the results of three pipelines, so you can practise QC at every stage of processing.

```text
/data/ISYB/
├── easyqc_ISYB_linux/ …_mac/ …_windows/          the finished EasyQC project, one for each system
├── easyqc_viewers_linux/ …_mac/ …_windows/       every command of chapter 6 as a module
├── viewer_examples/     streamlines, pictures and web pages for chapter 6
├── BIDS/                raw data
│   └── sub-001/
│       ├── anat/sub-001_T1w.nii.gz
│       └── func/sub-001_task-rest_bold.nii.gz
├── SUBJECTS_DIR/        surface reconstruction by FreeSurfer
│   └── 001/
│       ├── mri/orig/001.mgz, mri/mask.nii.gz
│       ├── surf/lh.white, lh.pial, rh.white, rh.pial
│       └── label/lh.aparc.annot, rh.aparc.annot
├── CCS_DIR/             preprocessing of the functional images
│   └── 001/rest/
│       ├── rest_mc.1D                         head motion
│       └── reg/mean_func2norm.nii.gz          mean functional image, registered to the T1 image
├── HCP_DIR/             images and surfaces in standard space
│   └── 001/MNINonLinear/
│       ├── T1w.nii.gz, 001.L.white.164k_fs_LR.surf.gii …
│       └── Results/rest/rest.nii.gz, template.scene, template_sfc.scene
├── SFC/                 functional connectivity
│   ├── 001_rest01/wholemaps.dscalar.nii
│   └── sfc_isyb.csv     metrics, one row per functional image; fd_mean is the mean head motion
├── surfmodels/          standard surfaces
└── scripts/             the code that processed the data
```

### Download

Download `EasyQC-ISYB.zip` from the [download page](https://github.com/chongjing-luo/easyqc-isyb/releases/latest) (about 870 MB, about 1 GB when unpacked) and unpack it to get the folder `ISYB`. You can also download it in a terminal; if it breaks off, run the command again and it continues:

```bash
cd /data
curl -L -C - -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip
curl -L -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip.sha256
sha256sum --check EasyQC-ISYB.zip.sha256    # OK means complete; on macOS: shasum -a 256 -c
unzip EasyQC-ISYB.zip                       # gives /data/ISYB
```

The [repository of the data](https://github.com/chongjing-luo/easyqc-isyb) holds only the description, the projects and the code; the images are in the zip file. The data has its own version numbers, which are not those of EasyQC, and the download page says what changed in each version. When you write a paper, note which version you used. This documentation needs version 1.1.0 or later of the data; 1.0.0 has only the project for Linux, and neither `easyqc_viewers_…` nor `viewer_examples`.

In the following, the data is in `/data/ISYB`. If yours is elsewhere, create the project there as well; nothing else changes.

### Programs for viewing

You need Freeview (part of FreeSurfer), MRIcroGL and wb_view (Connectome Workbench). First check in a terminal that they open an image:

```bash
freeview -v /data/ISYB/BIDS/sub-001/anat/sub-001_T1w.nii.gz
```

Without these programs you can still do every step, only without seeing the images, because a missing image does not prevent you from rating.

### Source and citation

| Content | Source | When you use it |
|---|---|---|
| Images and results | Five subjects of the public dataset [ISYB](https://doi.org/10.11922/sciencedb.00740); faces removed, subjects renumbered | Follow the terms of ISYB and cite the paper below |
| `surfmodels/` | S1200 group-average surfaces of the Human Connectome Project (HCP) | Follow the HCP open access terms; papers must acknowledge the HCP |
| `viewer_examples/tracts/` | Streamlines of the [HCP1065 atlas](https://doi.org/10.1038/s41467-022-32595-4), in another format | CC BY-SA 4.0: name the source, pass them on under the same licence |
| `scripts/` | Partly from [CCS](https://github.com/zuoxinian/CCS), modified | GPL version 2; EasyQC does not need this code |

> Gao, P., Dong, H.-M., Liu, S.-M., et al. (2022). A Chinese multi-modal neuroimaging data release for increasing diversity of human brain mapping. *Scientific Data*, 9, 286. https://doi.org/10.1038/s41597-022-01413-3

Do not try to identify the subjects. The full terms are in [DATA_TERMS.md](https://github.com/chongjing-luo/easyqc-isyb/blob/main/DATA_TERMS.md), which is also in the zip file.

## 10.2 Think first: what to check, and what passes

Each stage of processing builds on the previous one, and QC follows the same order. Every check is a module of its own, because the checks need different programs, different views and different items:

| Order | Module | What to look at | Rating items | Items | Program |
| --- | --- | --- | --- | --- | --- |
| 1 | `anatprep` | head motion, skull stripping, surface reconstruction | `headmotion`, `skullstrip`, `fsrecon` | 5 structural images | MRIcroGL and Freeview |
| 2 | `coregistrationHCP` | whether the functional image matches the surfaces | `coregistrationHCP` | 5 functional images | wb_view |
| 3 | `checkSFC` | whether the connectivity maps look like large-scale networks | `quality` | 5 functional images | wb_view |

All five rating items use 0–3, described in [section 5.4](05-modules.md#rating-criteria): 0 complete failure, 1 severe flaw, 2 slight flaw, 3 no visible flaw. **Set the final rule now: a functional image is included only if none of its five ratings is below 2.** With the rule fixed before you look at the images, the results are less likely to influence your judgement.

A row of the list is one image, so there are 10 rows: one structural and one functional image per person.

## 10.3 Create the project and set constants

1. On the page “Project management” choose “New project”, enter the name `demo` and choose `/data/ISYB` as the location.
2. On the page “Constants” add one after the other:

   | Constant name | Value | Used for |
   | --- | --- | --- |
   | `data_dir` | `{project_dir}/..` | the root of the data; the next ones start from it |
   | `bids_dir` | `{data_dir}/BIDS` | building the list, viewing raw images |
   | `subjects_dir` | `{data_dir}/SUBJECTS_DIR` | skull stripping, surface reconstruction |
   | `hcp_dir` | `{data_dir}/HCP_DIR` | registration, functional connectivity |
   | `TEMPLATE_SCENE` | `{hcp_dir}/001/MNINonLinear/Results/rest/template.scene` | the layout for the registration |
   | `TEMPLATE_SFC` | `{hcp_dir}/001/MNINonLinear/Results/rest/template_sfc.scene` | the layout for the connectivity maps |
   | `mricrogl_dir` | `/opt/MRIcroGL/MRIcroGL` | the full path of MRIcroGL on your computer |

`{project_dir}` stands for the folder of the project, `/data/ISYB/easyqc_demo`, and the folder above it is the data folder. “Actual value” should show `/data/ISYB/BIDS` and so on. If the data and the project are not kept together, write the full path into `data_dir`.

The commands contain only the names of constants. If the data moves later, you change only `data_dir` ([section 3.4](03-projects-constants.md#34-constants)).

## 10.4 Make the list

### Read 10 rows from the BIDS folder

The raw data is in BIDS format, so the built-in template does the work without any code of yours:

1. On the page “QC list import” choose the source “Code”, then “Templates › Built-in › ReadFromBIDS”. It finds the data through the constant `bids_dir`.
2. Choose “Read and preview” (Ctrl+Enter). The preview has 10 rows and 8 columns:

   | easyqcid | sub | task | suffix | ext | mod | path2file | filename |
   | --- | --- | --- | --- | --- | --- | --- | --- |
   | 001_anat01 | 001 |  | T1w | nii.gz | anat | sub-001/anat | sub-001_T1w.nii.gz |
   | 001_rest01 | 001 | rest | bold | nii.gz | func | sub-001/func | sub-001_task-rest_bold.nii.gz |
   | 002_anat01 | 002 |  | T1w | nii.gz | anat | sub-002/anat | sub-002_T1w.nii.gz |

3. The result folders are called `rest`, not `func`, and you need this name for the paths. In the preview choose “New column”, enter the name `moddir`, choose “Advanced formula”, enter the formula below and choose “Create column”. Structural images get `anat`, functional images get `rest`:

   ```text
   IF([mod] = "func", [task], "anat")
   ```

4. Close the preview, choose “Write to Master QC list” and confirm.

![The list made from BIDS with the built-in template](images/example-list.png)

Every column has a use: `easyqcid` is the identifier, `mod` is for filters, and `sub`, `moddir`, `path2file` and `filename` are for paths. If your data is not in BIDS format or has its own folder rules, write a few lines of code ([section 4.3](04-lists.md#43-build-the-list-with-code)).

### Add the head motion metric

Nobody has to look at mean head motion; the pipeline has already computed it. Merge it into the list as a column, and you can filter and sort by it later:

1. Choose the source “File”, select `/data/ISYB/SFC/sfc_isyb.csv` and choose “Read and preview”. The table has 5 rows and 20 columns, one row per functional image. Have a look and close the preview.
2. Leave “Write mode” at “Merge columns”.
3. Set the match columns to `easyqcid = rest`, because this table keeps the identifiers in the column `rest`.
4. Under “Columns written” choose “Select none” and then check only `fd_mean`.
5. The line below shows 5 matched and 0 new items, so all five functional images were found. Choose “Write to Master QC list”.

![Merging fd_mean by easyqcid = rest](images/example-merge.png)

Look at the result on the page “Master QC list”. The new column `fd_mean` has values for functional images (0.063–0.115) and is empty for structural ones.

## 10.5 Check the structural images: anatprep

On the page “QC modules” choose “New module”:

| Setting | What to enter |
| --- | --- |
| Name, Display label | `anatprep` |
| Rater | your identifier, here `rater1` |
| Filter | `mod` equals `anat` |
| Rating items | `headmotion`, `skullstrip`, `fsrecon`, all with the options `0-3` |
| Tags | `needreview`, `prepfailed` |

Choose “Save module” before you set the filter.

The module opens two programs, so it has two command groups.

**Command group 1: the raw T1 image, for head motion.** Choose “Debug” in this row, then “Temporary script” as the execution mode and Python as the language, enter `${mricrogl_dir}` under “Run with” and write into the field:

```python
import gl
gl.windowposition(0,0,1400,1000)
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

Choose “Run”. When MRIcroGL opens the raw image of 001, the path is right; then choose “Apply and save module”.

**Command group 2: the mask and the surfaces, for skull stripping and reconstruction.** Choose “Add command group”, then “Debug”, and use “Shell”:

```bash
freeview -layout 4 -viewport axial -viewsize 900 800 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

[Section 6.2](06-viewers.md#62-freeview) builds this command step by step. Again choose “Run” first and then “Apply and save module”.

Now choose “Start QC” in the row of the module. Both programs open together:

| Rating item | Where to look | What to look for |
| --- | --- | --- |
| `headmotion` | MRIcroGL | whether tissue borders are clear; ringing and blurring |
| `skullstrip` | the transparent mask in Freeview | whether the temporal poles, the frontal poles or the cerebellum are missing, and whether dura or eyes are included |
| `fsrecon` | the outlines in Freeview | whether the red line follows the border of gray and white matter and the colored line the border to the cerebrospinal fluid; holes and spikes in the 3D view |

![The QC window and the two viewers](images/view-both.png)

Choose a score for each of the three, and press Ctrl+Enter to save and open the next item. If you find a problem, write its place into the note, for example “part of the white surface is missing at the left temporal pole”; it helps when you correct it later. After five items, close the window.

To see an effect later, give one item a low score. The results below assume that `fsrecon` of `003_anat01` was rated 1.

## 10.6 Check the functional images: coregistrationHCP and checkSFC

Both modules use scenes of wb_view. Someone has arranged the display for 001 and saved it as a template. For other items the identifier in it is replaced, and they look exactly the same. [Section 6.5](06-viewers.md#65-connectome-workbench-wb_view) explains how this works and how to make a template.

**coregistrationHCP**: filter `mod` equals `func`; one rating item, `coregistrationHCP`, with the options `0-3`; the same tags. The command (Shell):

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

The colored image is the functional image in standard space, the green line is the white surface and the blue line the pial surface. Check whether the outlines match the borders of the functional image. If the whole image is shifted or rotated, the registration failed. Missing signal at the base of the frontal lobe and at the temporal poles belongs to the functional image and does not count.

**checkSFC**: choose “Save as new module” to copy the previous one, change the name to `checkSFC` and the rating item to `quality`, and replace the command with:

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/sfc_qc.scene"
sed "s/001_rest01/${easyqcid}/g" "${TEMPLATE_SFC}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

You see the cortex from four directions with a connectivity map on it. The file holds four maps for four seeds; switch between them in the column Map below. Look for continuous large-scale networks, and for scattered patches or widespread positive correlation.

Rate five items in each module. The results below assume that the registration of `004_rest01` was rated 1 and everything else 2 or higher.

![All three modules are ready](images/example-modules.png)

## 10.7 Bring the ratings of the structural image to the functional image

To decide about a functional image you need its own two ratings and the three ratings of the structural image of the same subject, which are in **another row**. “Result associations” brings them over ([section 8.5](08-results.md#85-result-associations-use-data-from-another-row) has all the rules).

On the page “Master QC list” or “QC results” choose “Result associations”, then “Add rule”:

| Setting | What to enter |
| --- | --- |
| Association name | `anat` |
| Source filter | `mod` equals `anat` |
| Target filter | `mod` equals `func` |
| Join columns | `sub = sub` |
| Columns to show on target rows | `anatprep.rater1.score1`, `score2`, `score3`, with the new names `headmotion`, `skullstrip`, `fsrecon` in this order |

The line below the join columns says “5 of 5 target rows match the source group”. Choose “Apply”. Every functional row now has these three columns, and `fsrecon` of `003_rest01` is 1. If you rate the structural image again, the value follows.

> With many items this saves a lot of time: rate the structural images first, set up the association, and then add the condition `fsrecon` is one of `2`, `3` to the filters of both functional modules. Functional images of subjects whose reconstruction failed do not enter the queue; here 4 items remain. Ratings are text, so use “Is one of” and not “Greater than or equal”.

## 10.8 Get the inclusion list

Go to the page “QC results” and press F5. Each item is a row, with the ratings of all modules at the right.

First look for missing ratings: filter `mod` equals `func` and see whether any of the five rating columns has empty cells.

Then write the rule of [section 10.2](#102-think-first-what-to-check-and-what-passes) as a formula. Choose “New column”, enter the name `final`, choose “Advanced formula” and leave “Keep in” at “Results table only”:

```text
IF([mod] <> "func", BLANK(),
  IF(COUNT([headmotion], [skullstrip], [fsrecon], [coregistrationHCP.rater1.score1], [checkSFC.rater1.score1]) < 5, "unrated",
    IF(MIN(VALUE([headmotion]), VALUE([skullstrip]), VALUE([fsrecon]), VALUE([coregistrationHCP.rater1.score1]), VALUE([checkSFC.rater1.score1])) >= 2, "include", "exclude")))
```

It decides only for functional images. If one of the five is not rated, it writes `unrated`. If the lowest rating is at least 2, the image is included, otherwise excluded. Do not leave out the line with `COUNT`: `MIN` skips empty values, so an item with missing ratings would pass. Choose “Preview” first and then “Create column”.

With the ratings above the result is:

| easyqcid | headmotion | skullstrip | fsrecon | coregistrationHCP.rater1.score1 | checkSFC.rater1.score1 | final |
| --- | --- | --- | --- | --- | --- | --- |
| 001_rest01 | 3 | 3 | 3 | 3 | 3 | include |
| 002_rest01 | 3 | 2 | 3 | 3 | 2 | include |
| 003_rest01 | 3 | 2 | 1 | 2 | 2 | exclude |
| 004_rest01 | 2 | 3 | 2 | 1 | 2 | exclude |
| 005_rest01 | 3 | 3 | 3 | 3 | 3 | include |

![The results and the final decision](images/example-results.png)

Choose the cut-off for your own study. You can add other conditions, such as a mean head motion of at most 0.2: write `AND [fd_mean] <= 0.2` after `>= 2`.

If ratings change, `final` is computed again by itself. Once everything is settled, click the small arrow to the right of “New column”, choose “Manage added columns…”, select `final` and choose “Write to master list…”. It becomes one of the list's own columns and no longer changes.

At the end:

1. Filter for a non-empty `final`, keep the columns you need under “Columns”, and choose “Export…”. The CSV file tells your analysis which data to use.
2. Open “Work journal”. It already records where the list came from, which column was merged, how each module was changed and the formula of `final`; you can turn this into the methods section of a paper.
3. Copy the whole folder `easyqc_demo` as a backup.

## 10.9 Several raters and their agreement

After one person has rated everything, let another one rate a part of it. Only then do you know whether the criteria are reliable.

1. In the module `anatprep` choose “Save as new module”, with the name `anatprep_r2` and the rater `rater2`.
2. Let the second person rate this module without seeing the scores of the first.
3. On the page “QC results” choose “New column” and compute the difference between the two ratings of the reconstruction. It follows when either person changes a rating:

   ```text
   ABS(VALUE([anatprep.rater1.score3]) - VALUE([anatprep_r2.rater2.score3]))
   ```

4. Look together at items that differ by 2 or more, write the conclusions into the work journal, and correct criteria that can be read in two ways.

With many items, divide them at random among several people with “New column › Rater assignment” ([section 7.7](07-run-qc.md#77-several-raters)).

## 10.10 Compare with the finished project ISYB

The example data has a finished project for each system: `easyqc_ISYB_linux`, `easyqc_ISYB_mac` and `easyqc_ISYB_windows`. The list, the modules and the rating items are the same; only the commands and the locations of the programs differ.

Next to them, also one for each system, is `easyqc_viewers_…`, in which every command of [chapter 6](06-viewers.md) is a module that you can try.

On the page “Project management” choose “Import project”, select the folder for your system, and choose “Open project”.

- The paths of the data start from the folder of the project, so nothing has to be changed. Keep the project beside the data.
- On the Constants page, check where the programs are ([section 6.1](06-viewers.md#set-the-constants-first)): `mricrogl_dir`, and on Windows also `wb_view` and `wsl_data_dir`.
- On Linux and macOS, `freeview` and `wb_view` must run in a terminal; if they do not, see [section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment). On Windows, Freeview runs in WSL ([how to prepare it](06-viewers.md#preparing-wsl-on-windows)).
- `coregistrationHCP` writes scene files into `HCP_DIR`, so the folder of the data must be writable.
- In the project for Linux, a few items already have a rating by `rater1`, as examples. Before you rate, change the rater of the modules to your own identifier.

Its modules and its association are much the same as in this chapter. The differences are:

| Difference | Explanation |
| --- | --- |
| One more module, `anatomy` | One command and one rating item, good for getting started |
| `checkSFC` opens the map directly, without a scene | A shorter command, but you check On for every item; both ways are in [section 6.5, step 4](06-viewers.md#step-4-maps-on-a-standard-surface) |
| More columns in the list, such as `run` and `fsrecon_dir` | How to write a list with several runs, or with reconstruction folders of other names |
| More constants: `ccs_dir`, `sfc_dir`, `surfmodalL`, `surfmodalR` | Paths used by other commands in [chapter 6](06-viewers.md) |

## 10.11 Use your own data

| What to change | How |
| --- | --- |
| Constants | Your own folders and paths of programs |
| List | Use the same template for data in BIDS format; it writes sessions and runs into `easyqcid` so that identifiers stay unique. For other structures write a few lines of code |
| Commands of the modules | The parts of the paths that differ. Try one item in the terminal first, then put in the placeholders |
| Scenes of wb_view | Make the template again with one of your own subjects ([section 6.5](06-viewers.md#65-connectome-workbench-wb_view)) |
| Rating criteria | Rate and discuss about 20 items before you start, and leave the criteria alone afterwards |
| Final rule | The column names and the cut-off in the formula |

You can export modules from `demo` or the finished `ISYB` and import them into your own project ([section 5.10](05-modules.md#510-save-and-reuse)) instead of setting them up again.
