# 2 Quick start

Take the ISYB example data through one complete round of QC: create a project, import the list, set up three modules, rate, and end with a table that says which functional images pass.

This chapter only says what to do in each step. For the reasons and the other choices, follow the links after “Details”; inside EasyQC, “‹” at the top of the window (or Alt+←) takes you back to where you were. [Chapter 10](10-worked-example.md) uses the same data and explains more.

## 2.1 How EasyQC works

![Prepare a list and constants, configure a module, rate in the QC window, get a table of results](images/logic.png)

The work has four steps, in the same order as the navigation on the left:

| Step | What you do | What you get | More |
|---|---|---|---|
| 1 Prepare | Create a project, set shared paths, import a list | A list with one row per item to check | [Chapter 3](03-projects-constants.md), [chapter 4](04-lists.md) |
| 2 Configure | Choose the items, define what to rate, write the command that opens the image | One or more QC modules | [Chapter 5](05-modules.md), [chapter 6](06-viewers.md) |
| 3 Rate | Look, rate, save, next | One file per rating | [Chapter 7](07-run-qc.md) |
| 4 Results | Find missing ratings, review, compare raters, export | A table with one row per item, or one row per rating | [Chapter 8](08-results.md) |

### One command opens every item

The parts of a command that differ between items are written as placeholders. Each item fills in its own values:

```text
command of the module   freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz

subjects_dir            a constant, the same for all items: /data/ISYB/SUBJECTS_DIR
sub                     a column of the list, different in each row: 001, 002, 003 …

opening 001_anat01      freeview -v /data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz
opening 002_anat01      freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz
```

Anything you can open with a command in a terminal can be used this way. EasyQC decides which item to open, records the rating and collects the results; the image is shown by your own viewer.

Details: [how to write placeholders](05-modules.md#placeholders), [ways to start a program](06-viewers.md#61-ways-to-start-a-program), [the commands of each program](06-viewers.md).

### Terms

Choose a term on the left for the details.

| Term | Meaning | Example |
|---|---|---|
| [Project](03-projects-constants.md#31-what-a-project-is) | Everything about one QC task; a folder on disk | `easyqc_ISYB` |
| [Item](04-lists.md#41-one-row-is-one-item) | One row of the list, the thing you check: a scan, a run, a reconstruction | the T1 image of subject 001 |
| [`easyqcid`](04-lists.md#41-one-row-is-one-item) | The identifier of an item, unique in the project; ratings are matched by it | `001_anat01` |
| [Master QC list](08-results.md#how-it-differs-from-the-master-qc-list) | The table of all items: one row per item, one column per variable | 10 rows, one image each |
| [Constant](03-projects-constants.md#34-constants) | A value shared by all items, such as a data folder | `subjects_dir` |
| [QC module](05-modules.md) | One check: which items, what to rate, which command opens them | `anatprep` |
| [Rater](05-modules.md#52-name-display-label-and-rater) | The identifier of the person who rates | `rater1` |
| [Result association](08-results.md#85-result-associations-use-data-from-another-row) | Brings ratings or paths from one row to a matching row, for example from the T1 image to the functional image of the same subject | `fsrecon` |
| [Rating record](09-mechanisms.md#96-what-is-in-a-rating-file) | The rating of one item by one rater in one module; a JSON file | — |

### Three rules about your data

1. **Ratings belong to an item through its `easyqcid`.** If you change an `easyqcid`, the old rating file stays on disk but no longer appears in the results ([section 4.5](04-lists.md#write-mode)).
2. **There is one rating per item, module and rater.** Saving again replaces it; the earlier values stay in the [rating history](07-run-qc.md#rating-history-when-you-looked-and-what-you-changed).
3. **The project folder holds all QC data.** Copy the whole folder to [back it up or move it](03-projects-constants.md#36-back-up-move-and-share). Images are not in it; the list and the constants hold their paths.

## 2.2 Prepare the data and the programs

The ISYB example data has five subjects (`001`–`005`), each with a T1 image and a resting-state functional image, already processed. Download `EasyQC-ISYB.zip` (about 870 MB) from the [download page](https://github.com/chongjing-luo/easyqc-isyb/releases/latest) and unpack it to get the folder `ISYB`. Below, it is in `/data/ISYB`, and five of its folders are used:

| Folder | Content | Used to check |
|---|---|---|
| `BIDS` | raw images | head motion |
| `SUBJECTS_DIR` | results of FreeSurfer | skull stripping, surface reconstruction |
| `HCP_DIR` | surfaces and functional images in standard space | registration of the functional to the structural image |
| `SFC` | seed-based functional connectivity maps | functional connectivity |
| `surfmodels` | standard surfaces | functional connectivity |

Three programs show the images: [MRIcroGL](06-viewers.md#63-mricrogl), [Freeview](06-viewers.md#62-freeview) (FreeSurfer) and [wb_view](06-viewers.md#65-connectome-workbench-wb_view) (Connectome Workbench). You can follow along without them; you will not see the images, but you can still rate.

Details: [install EasyQC](11-install.md#112-install-easyqc), [install the viewers](11-install.md#111-programs-for-viewing-images), [what is in the example data](10-worked-example.md#101-what-is-in-the-example-data), [download and check it with commands](10-worked-example.md#download), [its source and citation](10-worked-example.md#source-and-citation).

> To look at the finished result first, choose “Import project” on the page “Project management”, select the folder for your system in the data, such as `easyqc_ISYB_linux`, and choose “Open project”. Its modules are ready, so you can choose “Start QC” at once. [Section 10.10](10-worked-example.md#1010-compare-with-the-finished-project-isyb) says what is in it.

## 2.3 Create the project and import the list

### Step 1: create a project

On the page “Project management” choose “New project”, enter the name `demo` and choose where to put it. EasyQC creates the folder `easyqc_demo` there.

Details: [create, open and import projects](03-projects-constants.md#32-create-open-and-import), [what is in the project folder](03-projects-constants.md#31-what-a-project-is), [clone a project](03-projects-constants.md#33-clone-a-project).

### Step 2: set the constants

Constants are paths that all items share. Add them one by one on the page “Constants”:

| Constant name | Value |
|---|---|
| `data_dir` | `/data/ISYB` (where you unpacked the data) |
| `bids_dir` | `${data_dir}/BIDS` |
| `subjects_dir` | `${data_dir}/SUBJECTS_DIR` |
| `hcp_dir` | `${data_dir}/HCP_DIR` |
| `sfc_dir` | `${data_dir}/SFC` |
| `TEMPLATE_SCENE` | `${hcp_dir}/001/MNINonLinear/Results/rest/template.scene` |
| `surfmodalL` | `${data_dir}/surfmodels/S1200.L.inflated_MSMAll.32k_fs_LR.surf.gii` |
| `surfmodalR` | `${data_dir}/surfmodels/S1200.R.inflated_MSMAll.32k_fs_LR.surf.gii` |
| `mricrogl_dir` | the full path of MRIcroGL, for example `/opt/MRIcroGL/MRIcroGL` |

Details: [constants](03-projects-constants.md#34-constants), [constants inside constants](03-projects-constants.md#constants-inside-constants), [templates for other projects](03-projects-constants.md#constant-templates).

### Step 3: import the list

1. On the page “QC list import” choose the source “Code”, then “Templates › Built-in › ReadFromBIDS”. It reads all images in `bids_dir`.
2. Choose “Read and preview”. The preview has 10 rows, a structural and a functional image per person:

   | easyqcid | sub | mod | path2file | filename |
   |---|---|---|---|---|
   | 001_anat01 | 001 | anat | sub-001/anat | sub-001_T1w.nii.gz |
   | 001_rest01 | 001 | func | sub-001/func | sub-001_task-rest_bold.nii.gz |

3. Close the preview, choose “Write to Master QC list” and confirm. The page “Master QC list” now has these 10 rows:

![The Master QC list](images/quickstart-list.png)

Details: [four import sources](04-lists.md#42-import-sources), [build the list with code](04-lists.md#43-build-the-list-with-code), [preview and tidy up](04-lists.md#44-preview-and-tidy-up), [write to the Master QC list](04-lists.md#45-write-to-the-master-qc-list).

## 2.4 Head motion, skull stripping and surface reconstruction

### Step 4: create the module anatprep

1. On the page “QC modules” choose “New module”, fill in the following and choose “Save module” (Ctrl+S; in a narrow window the button is behind “»” at the bottom right):

   | Setting | What to enter |
   |---|---|
   | Name, Display label | `anatprep` |
   | Rater | your identifier, for example `rater1` |
   | Rating items | `headmotion`, `skullstrip`, `fsrecon`, all with the options `0-3` |
   | Tags | `needreview` |

2. Choose “Set filter”, set `mod` equals `anat` and choose “Apply”. The module now checks only the 5 structural images.

Details: [name and rater](05-modules.md#52-name-display-label-and-rater), [how to write rating items](05-modules.md#rating-items), [tags and notes](05-modules.md#tags-and-notes), [filter the items](05-modules.md#53-which-items-to-check), [the order, which can be random](05-modules.md#in-which-order).

### Step 5: write the commands that open the images

This module opens two programs together, each with its own command group.

**Command group 1: MRIcroGL opens the raw T1 image.** Choose “Debug”, then “Temporary script” as the execution mode and Python as the language, enter `${mricrogl_dir}` under “Run with” and write into the field:

```python
import gl
gl.loadimage("${bids_dir}/${path2file}/${filename}")
```

**Command group 2: Freeview adds the brain mask and the surfaces.** Choose “Add command group”, then “Debug”, and use “Shell” as the execution mode:

```bash
freeview -layout 4 -viewport axial -viewsize 900 800 -zoom 1.5 -hide-3d-slices \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
     ${subjects_dir}/${sub}/mri/mask.nii.gz:colormap=heat:heatscale=0.1,0.5,1:opacity=0.3 \
  -f ${subjects_dir}/${sub}/surf/lh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/rh.white:edgecolor=red \
     ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/lh.aparc.annot \
     ${subjects_dir}/${sub}/surf/rh.pial:edgecolor=overlay:annot=${subjects_dir}/${sub}/label/rh.aparc.annot
```

After writing each one, first choose “Run”. When the image opens, choose “Apply and save module”. The finished module looks like this:

![The finished module anatprep](images/quickstart-module.png)

Details: [how to write a command](05-modules.md#55-how-to-write-a-command), [four ways to run](05-modules.md#56-four-ways-to-run), [the debug window](05-modules.md#58-the-debug-window), [two programs for one item](06-viewers.md#64-two-programs-for-one-item), [commands for MRIcroGL](06-viewers.md#63-mricrogl), [commands for Freeview](06-viewers.md#62-freeview).

If something goes wrong:

| What you see | Read |
|---|---|
| The program is not found, although it opens in the terminal | [How programs are found](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment) |
| The image does not open | [What to check first](06-viewers.md#611-when-something-does-not-open) |
| The image is too white or too dark | [How to set the grayscale range](06-viewers.md#a-tip-the-image-is-too-white-or-too-dark) |
| You use Windows | [Writing commands on Windows](05-modules.md#writing-commands-on-windows) |

### Step 6: rate

Choose “Start QC” in the row `anatprep`. The QC window and both programs open together:

![The QC window, MRIcroGL and Freeview](images/view-both.png)

| Rating item | Where to look | What to look for |
|---|---|---|
| `headmotion` | MRIcroGL | whether tissue borders are clear; ringing or blurring |
| `skullstrip` | the transparent mask in Freeview | missing brain tissue, or tissue outside the brain that remains |
| `fsrecon` | the outlines in Freeview | whether the white surface (red line) follows the border of gray and white matter, and the pial surface the outer border of the brain |

Choose a score for each: 0 complete failure, 1 severe flaw, 2 slight flaw, 3 no visible flaw ([the full criteria](05-modules.md#rating-criteria)). Add tags or a note where needed, then choose “Save and next” (Ctrl+Enter). After five items, close the QC window.

Details: [the QC window and its shortcuts](07-run-qc.md#72-the-qc-window), [how ratings are saved](07-run-qc.md#73-how-ratings-are-saved), [go back and review](07-run-qc.md#75-review-from-the-tables-back-to-the-images), [several raters](07-run-qc.md#77-several-raters).

## 2.5 Registration of the functional to the structural image

### Step 7: create the module coregistrationHCP and rate

Create another module with the name `coregistrationHCP`, one rating item `coregistrationHCP` with the options `0-3`, and the same rater and tag. Save it and set the filter `mod` equals `func`. The command, in “Shell” mode:

```bash
SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/rest/hcp_qc.scene"
sed "s/001/${sub}/g" "${TEMPLATE_SCENE}" > "$SCENE" &&
  wb_view -scene-load-hd "$SCENE" 1
```

`template.scene` is a view that was arranged for subject `001`. The command replaces that number with the current subject, so every item opens with the same view.

![White and pial surfaces on the functional image](../images/view-wbview-3.png)

The green line is the white surface, the blue line the pial surface. Check whether the outlines match the functional image, and whether it is shifted as a whole or displaced in places. After five items, close the window.

Details: [how to make the scene template](06-viewers.md#step-3-arrange-it-once-use-it-for-every-item), [check the registration in Freeview](06-viewers.md#checking-the-registration-of-the-functional-image-to-the-structural-image).

## 2.6 Seed-based functional connectivity

### Step 8: create the module checkSFC and rate

Select `coregistrationHCP`, change the name and the display label to `checkSFC` and the rating item to `quality`, and choose “Save as new module”. The filter is copied; only replace the command with:

```bash
wb_view -no-recent-files-dialog ${surfmodalL} ${surfmodalR} ${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii
```

At first the cortex is gray. Check On in the first row of the Overlay ToolBox below to show the connectivity map. The file has four maps for four seeds; switch between them under Map in the same row.

![A functional connectivity map on the cortex](../images/view-wbview-4.png)

Look for continuous large-scale networks, and for scattered patches or widespread positive correlation. After five items, close the window.

Details: [save and reuse modules](05-modules.md#510-save-and-reuse), [a command that shows the map without checking On](06-viewers.md#step-4-maps-on-a-standard-surface).

## 2.7 Collect and export the results

### Step 9: bring the ratings of the structural image to the functional image

Whether a functional image passes also depends on the structural image of the same subject, whose ratings are in another row. On the page “QC results” choose “Result associations”, then “Add rule”:

| Setting | What to enter |
|---|---|
| Association name | `anat` |
| Source filter | `mod` equals `anat` |
| Target filter | `mod` equals `func` |
| Join columns | `sub = sub` |
| Columns to show on target rows | `anatprep.rater1.score1`, `score2`, `score3`, with the new names `headmotion`, `skullstrip`, `fsrecon` in this order |

![Result associations](images/association.png)

When you see “5 of 5 target rows match the source group”, choose “Apply”.

Details: [what result associations can do](08-results.md#85-result-associations-use-data-from-another-row), [what each setting means](08-results.md#setting-it-up), [several scans per subject](08-results.md#one-to-one-one-to-many-many-to-one), [switch off and delete](08-results.md#switch-off-and-delete).

### Step 10: mark the functional images that pass

An image passes if none of its five ratings is below 2. Choose “New column”, then “Python”, paste this code, choose “Run” and then “Add to results table”:

```python
cols = ["headmotion", "skullstrip", "fsrecon",
        "coregistrationHCP.rater1.score1", "checkSFC.rater1.score1"]
scores = df[cols].apply(pd.to_numeric, errors="coerce")
done = (df["mod"] == "func") & scores.notna().all(axis=1)
df["passQC"] = (scores >= 2).all(axis=1).where(done)
```

The table gets a column `passQC`: `True` for images that pass, `False` for those that do not, and empty as long as one of the five ratings is missing. `rater1` in the code must be the rater you entered. The new column is at the right end of the table:

![The results with passQC](images/quickstart-results.png)

This column stays in the results table, also after a restart. If ratings change later, a line above the table says so; choose “Run again” to update it. Once the result is final, you can [write it to the master list](08-results.md#where-a-new-column-goes).

Details: [find missing ratings and other common tasks](08-results.md#83-common-tasks), [ways to make a new column](04-lists.md#47-new-columns), [formulas and functions](13-formula.md), [compare raters](08-results.md#84-compare-raters).

### Step 11: export

Choose “Filter”, set `mod` equals `func`, and choose “Export…” (Ctrl+E) to save a CSV file. It contains the rows and columns you see.

Details: [export, and read the file in Excel, R or Python](08-results.md#86-export), [filter, sort and choose columns](04-lists.md#46-filter-sort-and-choose-columns), [wide view and long view](08-results.md#82-wide-view-and-long-view).

That is one complete round. With your own data the steps are the same; what changes are the constants, the list, the paths in the commands and the rating criteria; see [use your own data](10-worked-example.md#1011-use-your-own-data).

## 2.8 What next

| You want to | Read |
|---|---|
| Know the reason for each step above | [Chapter 10, worked example](10-worked-example.md) |
| Use your own data | [Section 10.11](10-worked-example.md#1011-use-your-own-data) |
| Make a list from data that is not in BIDS format | [Section 4.2](04-lists.md#42-import-sources), [section 4.3](04-lists.md#43-build-the-list-with-code) |
| Add metrics such as head motion to the list and filter by them | [Section 10.4](10-worked-example.md#add-the-head-motion-metric) |
| Use other viewers, or fix the window, colors and opacity | [Chapter 6, viewers and cases](06-viewers.md) |
| Look at the web reports of fMRIPrep, QSIPrep and MRIQC | [Section 6.9](06-viewers.md#web-pages-the-reports-of-fmriprep-qsiprep-and-mriqc) |
| Define your own rating criteria | [Section 5.4](05-modules.md#rating-criteria) |
| Rate with several people and check their agreement | [Section 7.7](07-run-qc.md#77-several-raters), [section 10.9](10-worked-example.md#109-several-raters-and-their-agreement) |
| Record the version of your viewers | [Section 5.9](05-modules.md#59-record-software-versions) |
| Look up what was done before and where the list came from | [Section 9.4](09-mechanisms.md#94-the-work-journal-what-was-done-and-how) |
| Solve a problem | [Chapter 12, FAQ](12-faq.md) |
