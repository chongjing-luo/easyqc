# 2 Quick start

This page has three parts: how EasyQC works; one round of viewing, rating and exporting with the finished example project; and a minimal project built from nothing, so that you see what each step does.

## 2.1 How EasyQC works

![Prepare a list and constants, configure a module, rate in the QC window, get a table of results](images/logic-en.png)

The work has four steps, in the same order as the navigation on the left:

| Step | What you do | What you get |
|---|---|---|
| 1 Prepare | Create a project, set shared paths, import a list | A list with one row per item to check |
| 2 Configure | Choose the items, define what to rate, write the command that opens the image | One or more QC modules |
| 3 Rate | Look, rate, save, next | One file per rating |
| 4 Results | Find missing ratings, review, compare raters, export | A table with one row per item, or one row per rating |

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

### Terms

| Term | Meaning | Example |
|---|---|---|
| Project | Everything about one QC task; a folder on disk | `easyqc_ISYB` |
| Item | One row of the list, the thing you check: a scan, a run, a reconstruction | the T1 image of subject 001 |
| `easyqcid` | The identifier of an item, unique in the project; ratings are matched by it | `001_anat01` |
| Master QC list | The table of all items, one column per variable | 10 rows, 14 columns |
| Constant | A value shared by all items, such as a data folder | `subjects_dir` |
| QC module | One check: which items, what to rate, which command opens them | `anatprep` |
| Rater | The identifier of the person who rates | `rater1` |
| Result association | Brings ratings or paths from one row to a matching row, for example from the T1 image to the functional image of the same scan. Set it up with “Result associations” on the pages of the master list and the results | `fsrecon` |

### Three rules about your data

1. **Ratings belong to an item through its `easyqcid`.** If you change an `easyqcid`, the old rating file stays on disk but no longer appears in the results.
2. **There is one rating per item, module and rater.** Saving again replaces it; the earlier values stay in the rating history.
3. **The project folder holds all QC data.** Copy the whole folder to back it up or move it. Images are not in it; the list and the constants hold their paths.

## 2.2 One round with the example project

### Before you start

1. The example data and the finished project will be published separately, together in one folder; unpack it anywhere. Below it is `/data/ISYB`. The name of the project folder starts with `easyqc_ISYB`; it is called `easyqc_ISYB` here.
2. Install MRIcroGL and check that `freeview` runs in a terminal. Without FreeSurfer, go to section 2.3, which opens files with a program of your system.

### Open the project

1. Start EasyQC. On the page “Project management” choose “Import project” and select the folder `easyqc_ISYB`.
2. Choose “Open project”. The right side shows an overview: 10 items, 4 modules, and how many items each module has rated.

![The project page](images/project-en.png)

### Check the paths

Open “Constants”. All paths in the commands come from here. The data paths start from the folder of the project (`{project_dir}`), so they work wherever you unpacked it; “Actual value” should show where the data is on your computer. If MRIcroGL is installed elsewhere, change `mricrogl_dir`: double-click the row, correct the value and save it.

### Start a module and rate

1. Open “QC modules” and choose “Start QC” in the row `anatprep`. This module checks head motion, skull stripping and surface reconstruction; its list has the 5 structural images.
2. The QC window opens together with the first item, `001_anat01`: MRIcroGL shows the raw T1 image, and Freeview shows the brain mask and the white and pial surfaces on the T1 image.
3. Choose a score for each of the three rating items: `headmotion`, `skullstrip` and `fsrecon`. All use 0 to 3, from complete failure to no visible flaw. Add tags or a note where needed.
4. Choose “Save and next” (Ctrl+Enter). The rating is saved, both programs close and open `002_anat01`.

![The QC window and the two viewers](images/view-both-en.png)

Rate two or three items and close the window. Next time, the module continues at the item where you stopped.

### Look at the results

1. Open “QC results” and choose “Refresh results” (F5). Each item is a row. Rating columns are named `module.rater.field`; `anatprep.rater1.score3` is the third rating item, `fsrecon`.
2. To find what is missing, choose “Filter”, select the column `anatprep.rater1.score1` and “Is empty”, and apply it.
3. Choose “Export…” (Ctrl+E) to save a CSV file. It contains what you see: the filtered rows, in the current order, with the visible columns.

![The results page](images/results-en.png)

That is one complete round. The ratings are in the folder `RatingFiles/` of the project, one file each.

## 2.3 A minimal project from nothing

This module opens the T1 images of a BIDS folder one by one and rates their quality. Your own data works the same way as long as it is a set of files or folders.

```text
/data/ISYB/BIDS/
├── sub-001/anat/sub-001_T1w.nii.gz
├── sub-002/anat/sub-002_T1w.nii.gz
└── …
```

1. **Project.** On “Project management” choose “New project”, name it `demo` and choose where to put it.
2. **Constant.** On “Constants” add `bids_dir` with the value `/data/ISYB/BIDS`.
3. **List.** On “QC list import” choose the source “Folder” and the folder `/data/ISYB/BIDS`. Under “Folder reading” choose “Pattern matching”, then target type “File”, match method “Ends with”, match pattern `_T1w.nii.gz` and search scope “All levels”. Enter `easyqcid` as the single-column field name. Choose “Read and preview”; the preview has 5 rows:

   | easyqcid | relative_parent |
   |---|---|
   | sub-001_T1w.nii.gz | sub-001/anat |
   | sub-002_T1w.nii.gz | sub-002/anat |

   Close the preview, choose “Write to Master QC list” and confirm.
4. **Module.** On “QC modules” choose “New module”. Name it `T1` and enter your identifier as rater, for example `rater1`; without a rater, ratings cannot be saved. Keep the default rating item `Quality` with `Poor`, `Fair` and `Good`. Choose “Debug” in the row of command group 1 and enter:

   ```text
   freeview -v "{bids_dir}/{relative_parent}/{easyqcid}"
   ```

   `{name}` and `${name}` mean the same. “Expanded command” shows the command with the values of an item. Choose “Run”; when the image opens, the command is right. Then choose “Apply and save module”.

   Without a viewer, practise with a program of your system: `xdg-open "{bids_dir}/{relative_parent}"` on Linux, `open "{bids_dir}/{relative_parent}"` on macOS, `explorer "{bids_dir}\{relative_parent}"` on Windows.
5. **Rate.** Choose “Start QC” in the row `T1`. With a single rating item you can rate by keyboard: 1, 2 and 3 stand for the three options, and Ctrl+Enter saves and goes on.

## 2.4 What next

| You want to | Read (in Chinese for now) |
|---|---|
| Follow the whole process on the example data, up to the list of usable scans | [Chapter 10](10-worked-example.md) |
| Split subject and run from file names, or build the list with your own script | [Chapter 4](04-lists.md) |
| Check only some items, or rate several things in one module | [Chapter 5](05-modules.md) |
| Use a program that works in the terminal but is “not found” by EasyQC | [Chapter 5](05-modules.md), section 5.7 |
| Fix the window size, opacity and colors of a viewer | [Chapter 6](06-viewers.md) |
| Rate with several people | [Chapter 7](07-run-qc.md), section 7.7 |
