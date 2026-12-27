# 2 Application example: the ISYB dataset

This chapter uses T1-weighted and resting-state functional images of five participants in the ISYB dataset to show, step by step, how to complete three QC tasks with EasyQC: head motion, skull stripping, and cortical surface reconstruction in structural images; functional-to-structural registration; and seed-based functional connectivity. The sections follow the order of the actual work: prepare the data and software, create a project and import the items, configure three modules and rate the items, and finally collate and export the results.

Quotation marks indicate interface text. Monospaced type indicates values to enter, field names, and commands. The steps are written for Linux; [section 2.8](#28-running-the-example-on-macos-and-windows) describes the differences on macOS and Windows.

## 2.1 Design of the example

The three tasks correspond to successive stages of data processing (Table 2.1). Registration of the functional images and their projection onto the cortex depend on the processed structural images, so the structural images are inspected first. Head motion, skull stripping, and cortical surface reconstruction concern the same structural images and are therefore combined in one module with three rating fields.

**Table 2.1. The three QC tasks**

| Module | Inspection | Items | Rating fields | External programs |
|---|---|---|---|---|
| `anatprep` | Head motion, skull stripping, cortical surface reconstruction | 5 structural images | `headmotion`, `skullstrip`, `fsrecon` | MRIcroGL, Freeview |
| `coregistrationHCP` | Functional-to-structural registration | 5 functional images | `coregistrationHCP` | Connectome Workbench |
| `checkSFC` | Seed-based functional connectivity | 5 functional images | `quality` | Connectome Workbench |

All five rating fields use scores from 0 to 3, with the criteria listed in Table 2.2. A functional image passes QC if its own two scores and the three scores of the same participant's structural image are all at least 2. Both the rating criteria and the condition for passing should be set before rating begins.

**Table 2.2. Rating criteria**

| Rating field | 0: complete failure | 1: severe defects | 2: moderate defects | 3: no or negligible defects |
|---|---|---|---|---|
| Head motion (`headmotion`) | Most tissue boundaries cannot be identified | Marked ringing or blurring; some tissue boundaries are unclear | Visible ringing; a few boundaries are slightly blurred | No ringing or blurring, or only slight ringing; tissue boundaries are clear |
| Skull stripping (`skullstrip`) | Most of the brain is missing or most of the skull remains, or severe head motion prevents rating | The mask cuts deeper than 3 mm, reaching the white matter; or remaining non-brain tissue affects the pial surface | The mask cuts about 2 mm into the brain; or a small amount of non-brain tissue remains without affecting the cortex | The mask matches the brain boundary, or the cut is less than 1 mm |
| Cortical surface reconstruction (`fsrecon`) | Failed reconstruction: gyri are missing over most of a lobe or the whole brain; deviation of more than 1 cm | Severe loss in one region, or many gyral defects across the brain; deviation of 3 mm to 1 cm | Many defects in a few regions, many gyral breaks across the brain, or a large protrusion; deviation of about 3 mm | No errors, or only a few gyral breaks, a small protrusion, or a local parcellation error; deviation of up to 2 mm |
| Functional-to-structural registration (`coregistrationHCP`) | The contours and the functional image are globally misaligned | Deviation of more than 3 mm | Deviation of 2–3 mm; it may exceed 3 mm locally but not overall | No deviation, or a deviation of about 1 mm |
| Seed-based functional connectivity (`quality`) | No network structure is visible; fragmented patches cover the cortex | A network is barely visible, with marked scattered patches or widespread positive correlations | The network is recognizable but interrupted in places | The network is clear and coherent, with contiguous positive and negative regions |

Items with a score of 0 are unusable. Items with a score of 1 should be corrected and rated again. Items with a score of 2 should be used with caution. If an item has several problems, the lowest score applies. The criteria are based on our laboratory's practice and are specific to the healthy adults in this example; other samples or research aims require their own criteria ([section 5.4](05-modules.md#rating-criteria)).

## 2.2 Data and software

### Example data

The example data comprise five participants (`001`–`005`), each with one T1-weighted scan and one resting-state functional scan. Facial features were removed from the T1-weighted images, and the participants were renumbered. The images were preprocessed with the Connectome Computation System (CCS), and cortex-wide functional connectivity was computed from four seeds. In each hemisphere, one seed lies in the dorsal anterior cingulate cortex of the action-mode network and one in the precuneus of the default mode network. Table 2.3 lists the folders.

**Table 2.3. Folders of the example data**

| Folder | Content | Use in this chapter |
|---|---|---|
| `BIDS` | Raw images organized according to the Brain Imaging Data Structure (BIDS) | Master QC list; head motion |
| `SUBJECTS_DIR` | FreeSurfer reconstructions | Skull stripping and cortical surface reconstruction |
| `CCS_DIR` | Intermediate outputs of CCS | Not used directly |
| `HCP_DIR` | Cortical surfaces and functional images in MNI152 space, and the template scene file | Functional-to-structural registration |
| `SFC` | Seed-based functional connectivity maps | Seed-based functional connectivity |
| `surfmodels` | Inflated standard cortical surfaces | Seed-based functional connectivity |
| `easyqc_ISYB_linux`, `easyqc_ISYB_mac`, `easyqc_ISYB_windows` | Configured EasyQC projects for the three operating systems | For comparison |
| `scripts` | Image processing code | Not used directly |

The remaining folders (`easyqc_viewers_…` and `viewer_examples`) belong to [chapter 6](06-viewers.md); their projects contain one module for each command in that chapter.

### Download

Download `EasyQC-ISYB.zip` (about 870 MB, about 1 GB when unpacked) from the [download page](https://github.com/chongjing-luo/easyqc-isyb/releases/latest) and unpack it to obtain the folder `ISYB`. The file can also be downloaded and verified in a terminal; if the download is interrupted, running the command again resumes it:

```bash
cd /data
curl -L -C - -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip
curl -L -O https://github.com/chongjing-luo/easyqc-isyb/releases/latest/download/EasyQC-ISYB.zip.sha256
sha256sum --check EasyQC-ISYB.zip.sha256    # OK means that the file is complete; on macOS use shasum -a 256 -c
unzip EasyQC-ISYB.zip                       # creates /data/ISYB
```

This chapter assumes that the data are in `/data/ISYB`. The example data have their own version numbers, independent of those of EasyQC. This manual refers to version 1.1.0 or later; version 1.0.0 contains only the project for Linux. Publications that use the data should state the version.

### Software

In addition to EasyQC (version 1.5.0 or later; [installation](10-install.md#102-install-easyqc)), this chapter uses three external programs:

- MRIcroGL, to display the raw T1-weighted images ([section 6.3](06-viewers.md#63-mricrogl));
- Freeview, installed with FreeSurfer, to overlay the brain mask and the cortical surfaces ([section 6.2](06-viewers.md#62-freeview));
- `wb_view` from Connectome Workbench, to display the registration and the functional connectivity maps ([section 6.5](06-viewers.md#65-connectome-workbench-wb_view)).

Before starting, check in a terminal that `freeview` and `wb_view` can open an image. If a program is not installed, its images cannot be displayed, but the other steps can still be completed.

### Configured projects

The data include projects configured as described in this chapter. On the “Project management” page, choose “Import project”, select the folder for the operating system in use (for example, `easyqc_ISYB_linux`), and choose “Open project”. The modules can then be started directly, or their settings compared with the steps below. Because the projects are stored with the data, the data paths need no changes; usually, only `mricrogl_dir` must be set to the local path of MRIcroGL.

The configured projects contain one more module, `anatomy`, which opens only the T1-weighted image and serves to explain module configuration ([chapter 5](05-modules.md)). In the Linux project, some items already have example ratings by `rater1`; before rating, change “Rater” in each module to your own identifier.

### Source and citation

| Content | Source | Conditions of use |
|---|---|---|
| Images and processing results | Five participants of the [ISYB dataset](https://doi.org/10.11922/sciencedb.00740) | Follow the ISYB terms of use and cite the paper below |
| `surfmodels` | S1200 group-average cortical surfaces of the Human Connectome Project (HCP) | Follow the HCP open access data use terms and acknowledge the HCP in publications |
| `viewer_examples/tracts` | Streamlines from the [HCP1065 atlas](https://doi.org/10.1038/s41467-022-32595-4), converted to another format | CC BY-SA 4.0: name the source and share under the same license |
| `scripts` | Partly from [CCS](https://github.com/zuoxinian/CCS), modified | GPL version 2 |

> Gao, P., Dong, H.-M., Liu, S.-M., et al. (2022). A Chinese multi-modal neuroimaging data release for increasing diversity of human brain mapping. *Scientific Data*, 9, 286. https://doi.org/10.1038/s41597-022-01413-3

Users must not attempt to identify the participants. The full terms are in [DATA_TERMS.md](https://github.com/chongjing-luo/easyqc-isyb/blob/main/DATA_TERMS.md), which is included in the data.

## 2.3 Project creation and data preparation

### Create a project

On the “Project management” page, choose “New project”, enter the name `demo`, and select `/data/ISYB` as the location. EasyQC creates the project folder `easyqc_demo` there, which will contain the master QC list, project constants, module configurations, and rating records.

### Set the project constants

Project constants are paths and parameters shared across the project. On the “Constants” page, add the constants in Table 2.4 one by one.

**Table 2.4. Project constants**

| Name | Value | Content |
|---|---|---|
| `data_dir` | `{project_dir}/..` | Root folder of the example data |
| `bids_dir` | `${data_dir}/BIDS` | Raw images |
| `ccs_dir` | `${data_dir}/CCS_DIR` | Intermediate outputs of CCS |
| `subjects_dir` | `${data_dir}/SUBJECTS_DIR` | FreeSurfer reconstructions |
| `hcp_dir` | `${data_dir}/HCP_DIR` | Cortical surfaces and functional images in MNI152 space |
| `sfc_dir` | `${data_dir}/SFC` | Seed-based functional connectivity maps |
| `TEMPLATE_SCENE` | `${data_dir}/HCP_DIR/001/MNINonLinear/Results/rest/template.scene` | Template scene file of Connectome Workbench |
| `surfmodalL` | `${data_dir}/surfmodels/S1200.L.inflated_MSMAll.32k_fs_LR.surf.gii` | Left inflated standard surface |
| `surfmodalR` | `${data_dir}/surfmodels/S1200.R.inflated_MSMAll.32k_fs_LR.surf.gii` | Right inflated standard surface |
| `mricrogl_dir` | `/opt/MRIcroGL/MRIcroGL` | Full path of the MRIcroGL program on the local computer |

EasyQC provides `project_dir`, the path to the project folder. In this example, the project lies in the data folder, so its parent directory is the root directory of the data. All other data paths start with `data_dir`; if the data are moved, only this constant needs to be changed. The “Actual value” column then shows the expanded paths (Figure 2.1), which should match the location of the data.

![The Constants page](images/isyb-constants.png)

**Figure 2.1. Project constants.** The “Value” column shows what the user entered, which can refer to other constants. The “Actual value” column shows the expanded paths.

### Import the QC items

In this example, the master QC list is generated from the BIDS directory, with one structural-image item and one functional-image item per participant.

1. On the “QC list import” page, select the source “Code” and choose “Template › Built-in › ReadFromBIDS” to load a built-in Python code template. The code reads the directory given by the constant `bids_dir`.
2. Choose “Read and preview”. The preview contains 10 items. Their fields include the item identifier `easyqcid`, the participant identifier `sub`, the modality `mod`, the task name `task`, and the image location (`path2file` and `filename`).
3. The processed structural and functional images are stored in folders named `anat` and `rest`, respectively, and later commands need these names. In the preview window, choose “New column”, enter the name `moddir`, select “Advanced formula”, enter the formula below, and choose “Create column”. Structural-image items receive `anat`, and functional-image items receive `rest`.

   ```text
   IF([mod] = "func", [task], "anat")
   ```

4. Close the preview window, choose “Write to Master QC list”, and confirm. The “Master QC list” page then shows the 10 items (Figure 2.2).

![The master QC list with 10 items](images/isyb-list.png)

**Figure 2.2. Master QC list.** Each row is a QC item, and each column is a field.

See also: [constants](03-projects-constants.md#34-constants), [build the list with code](04-lists.md#43-build-the-list-with-code), [write to the Master QC list](04-lists.md#45-write-to-the-master-qc-list), [new columns](04-lists.md#47-new-columns).

## 2.4 Head motion, skull stripping, and cortical surface reconstruction

### Module settings

1. On the “QC modules” page, choose “New module”, enter the name, display label, rater, rating fields, and tags listed in Table 2.5, and choose “Save module”.
2. Choose “Set filter”, enter the selection criterion, and choose “Apply”. The “QC list” panel then shows that 5 items are selected.

**Table 2.5. Settings of the module `anatprep`**

| Setting | Content |
|---|---|
| Name, Display label | `anatprep` |
| Rater | Identifier of the rater, here `rater1` |
| Rating fields (“Rating items” in the interface) | `headmotion`, `skullstrip`, `fsrecon`, all with the options `0,1,2,3` |
| Tags | `needreview` (re-inspection needed), `prepfailed` (preprocessing failed) |
| Selection criterion | `moddir` starts with `anat` |

### Launch commands

This module has two launch commands, which open two programs simultaneously. MRIcroGL displays the raw T1-weighted image for assessing head motion. Freeview overlays the brain mask and the white-matter and pial surfaces of both hemispheres on the denoised T1-weighted image for assessing skull stripping and cortical surface reconstruction. When a command runs, its placeholders are replaced with the project constants and the current item's field values; the forms `${name}`, `{name}`, and `$name` are equivalent.

1. In the “External image viewer” panel, choose “Debug” for command group 1 to open the debug window. Select “Temporary script” as the execution mode and Python as the language, enter `{mricrogl_dir}` in “Run with”, and enter command 1:

   ```python
   import gl
   gl.windowposition(0,0,1400,1000)
   gl.loadimage("{bids_dir}/${path2file}/${filename}")
   ```

2. The lower part of the window shows the command with the current item's values, which can be used to check the image path. Choose “Run”. When MRIcroGL has opened the item's image, choose “Apply and save module”.
3. Choose “Add command group”, then “Debug” for command group 2. Select “Shell” as the execution mode, enter command 2 (Figure 2.3), and again apply and save it after a test run (Figure 2.4):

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

Command 2 also specifies the display settings. The options `--layout`, `-viewport`, and `-zoom` set the window layout and the view. The option `grayscale=0,3500` fixes the intensity range so that brightness is comparable across items; its values should be chosen for the data at hand. The option `opacity=0.3` makes the mask semi-transparent, and `edgecolor` sets the color of the surface contours. The version of the external program can be recorded under “Software versions (optional)”; it is saved with the module and the rating records.

![Command 2 in the debug window](images/isyb-debug.png)

**Figure 2.3. Debug window.** From top to bottom: the items with their field values and the project constants, the launch command, the software versions, and the command with the values of item `001_anat01`.

![The configured module anatprep](images/isyb-module.png)

**Figure 2.4. The configured module `anatprep`.** Left: the list of modules. Right, from top to bottom: name and rater, the filter of the QC list, rating fields, tags, and the two launch commands.

### Rating

Choose “Start QC” in the `anatprep` row. EasyQC opens the QC window and displays the first item in MRIcroGL and Freeview (Figure 2.5). The rater browses the slices in all orientations and rates the image according to Table 2.2:

- **Head motion** (MRIcroGL): whether the tissue boundaries are sharp, and whether there is ringing or blurring caused by head motion.
- **Skull stripping** (Freeview, semi-transparent mask): whether the mask follows the brain boundary, retains all brain tissue, and excludes non-brain tissue.
- **Cortical surface reconstruction** (Freeview, contours): whether the white-matter and pial surfaces follow the inner and outer boundaries of the gray matter, respectively, and whether the gyri and sulci are smooth and continuous, without abnormal protrusions.

For items that need re-inspection, select the tag `needreview` and describe the location of the abnormality or the reason for the rating in the notes. When the rater chooses “Save and next”, EasyQC saves the rating record, closes both programs, and opens the next item. The rater can also return to the previous item or double-click any item in the queue. Close the QC window after rating the five items.

![The QC window, MRIcroGL, and Freeview](images/view-both.png)

**Figure 2.5. QC window and external programs of the module `anatprep`.** Left: the QC window, from top to bottom with the QC queue, rating fields, tags, and notes. Center: MRIcroGL displays the raw T1-weighted image. Right: Freeview overlays the brain mask (semi-transparent red), white-matter surfaces (red contours), and pial surfaces on the denoised T1-weighted image. The figure shows a newer version of Freeview, which colors the pial contours by cortical region and displays the area outside the mask in semi-transparent blue; in Freeview 6.0, the pial contours are yellow and the area outside the mask is not colored. The ratings are for demonstration and do not reflect image quality.

See also: [how to write rating items](05-modules.md#rating-items), [which items to check](05-modules.md#53-which-items-to-check), [four ways to run](05-modules.md#56-four-ways-to-run), [the debug window](05-modules.md#58-the-debug-window), [when an image does not open](06-viewers.md#611-when-something-does-not-open), [the QC window and its shortcuts](07-run-qc.md#72-the-qc-window), [several raters](07-run-qc.md#77-several-raters).

## 2.5 Functional-to-structural registration

### Module settings

Create the module `coregistrationHCP` with the settings in Table 2.6, save it, and set the selection criterion.

**Table 2.6. Settings of the module `coregistrationHCP`**

| Setting | Content |
|---|---|
| Name, Display label | `coregistrationHCP` |
| Rater | `rater1` |
| Rating field | `coregistrationHCP`, with the options `0,1,2,3` |
| Tags | `needreview`, `prepfailed` |
| Selection criterion | `mod` equals `func` |

### Launch command

This module uses a Connectome Workbench scene file to display every item in the same view. A scene file records which files are open and how they are displayed. The file `template.scene` in the example data was made with the data of participant `001`: the white-matter and pial surfaces of both hemispheres were overlaid on the functional image, and the view was adjusted and saved. For each item, the launch command replaces the participant identifier and the folder name in the template with the item's field values, saves the result as a new scene file, `hcp_qc.scene`, and opens it with `wb_view`.

Select “Shell” as the execution mode, enter the following command, and apply and save it after a test run:

```bash
TEMP_SCENE="${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"; sed "s/001/${sub}/g; s/rest/${moddir}/g" "${TEMPLATE_SCENE}" > "$TEMP_SCENE" &&
  wb_view -scene-load-hd "$TEMP_SCENE" 1
```

The new scene file is written to the folder of the functional image, which must therefore be writable. Scene files refer to images by relative location, so the new file must be at the same directory level as the template.

### Rating

Start the module `coregistrationHCP`. The rater browses slices in the three orthogonal planes, checks whether the surface contours match the functional image, looks for global offsets and local misalignments (Figure 2.6), and rates the item according to Table 2.2.

![White-matter and pial surfaces on the functional image](../images/view-wbview-3.png)

**Figure 2.6. Functional-to-structural registration.** Connectome Workbench overlays the white-matter surfaces (green contours) and pial surfaces (blue contours) on the functional image in MNI152 template space.

See also: [make a template scene file](06-viewers.md#step-3-arrange-it-once-use-it-for-every-item), [check the registration in Freeview](06-viewers.md#checking-the-registration-of-the-functional-image-to-the-structural-image).

## 2.6 Seed-based functional connectivity

### Module settings

The module `checkSFC` inspects the same items as `coregistrationHCP` and can be derived from it. Select `coregistrationHCP`, change the name and the display label to `checkSFC` and the rating field to `quality`, keep only the tag `needreview`, and choose “Save as new module”. The selection criterion is copied as well.

**Table 2.7. Settings of the module `checkSFC`**

| Setting | Content |
|---|---|
| Name, Display label | `checkSFC` |
| Rater | `rater1` |
| Rating field | `quality`, with the options `0,1,2,3` |
| Tag | `needreview` |
| Selection criterion | `mod` equals `func` |

### Launch command

Connectome Workbench opens two inflated standard cortical surfaces and the functional connectivity file of the current item. The surfaces are the same for all items and are given by project constants; the location of the connectivity file is determined by `easyqcid`. Select “Shell” as the execution mode and replace the existing command with:

```bash
wb_view -no-recent-files-dialog $surfmodalL $surfmodalR $sfc_dir/$easyqcid/wholemaps.dscalar.nii
```

### Rating

Start the module `checkSFC`. The cortical surfaces are gray when the program opens; select On in the first row of the Overlay ToolBox in the lower part of the window to display the functional connectivity map. The file contains four maps, one for each seed in the action-mode and default mode networks of the left and right hemispheres; the Map list in the same row switches between them. The rater examines each map for coherent large-scale networks, checks for scattered patches or widespread positive correlations (Figure 2.7), and gives one overall score.

![A functional connectivity map on the cortical surfaces](../images/view-wbview-4.png)

**Figure 2.7. Seed-based functional connectivity.** Connectome Workbench displays a functional connectivity map of one participant on the inflated standard cortical surfaces. The seed lies in the left hemisphere within the action-mode network.

See also: [maps on a standard surface](06-viewers.md#step-4-maps-on-a-standard-surface), [save and reuse modules](05-modules.md#510-save-and-reuse).

## 2.7 Results organization and export

After the items have been rated in all three modules, the “QC results” page lists all items in the wide format, with one item per row and the ratings of each module in separate columns.

### Associate the structural-image ratings

Whether a functional image passes QC also depends on the structural image of the same participant, whose ratings belong to another item. Result association matches the items by participant identifier and carries the three structural-image ratings over to the functional-image item as new fields. On the “QC results” page, choose “Result associations”, then “Add rule”, and enter the settings in Table 2.8 (Figure 2.8). When the window shows “5 of 5 target rows match the source group”, choose “Apply”.

**Table 2.8. Settings of the result association**

| Setting | Content |
|---|---|
| Association name | `anat` |
| Source filter | `mod` equals `anat` |
| Target filter | `mod` equals `func` |
| Join columns | `sub` = `sub` |
| Columns to show on target rows | `anatprep.rater1.score1` as `headmotion`, `anatprep.rater1.score2` as `skullstrip`, `anatprep.rater1.score3` as `fsrecon` |

![The result association window](images/association.png)

**Figure 2.8. Result association.** The three structural-image ratings are carried over to the functional-image items with the same participant identifier (`sub`).

### Mark the functional images that pass QC

Choose “New column”, select “Python”, enter the following code, choose “Run”, and then “Add to results table”:

```python
cols = ["headmotion", "skullstrip", "fsrecon",
        "coregistrationHCP.rater1.score1", "checkSFC.rater1.score1"]
scores = df[cols].apply(pd.to_numeric, errors="coerce")
done = (df["mod"] == "func") & scores.notna().all(axis=1)
df["passQC"] = (scores >= 2).all(axis=1).where(done)
```

The new field `passQC` indicates whether a functional-image item passes QC. It is `True` if all five scores are at least 2, `False` if any score is below 2, and empty while a score is missing (Figure 2.9). In the code, `rater1` must match the rater entered in the modules. If ratings change later, a message above the table states that the column is out of date; choose “Run again” to update it.

![Wide-format results with passQC](images/isyb-results.png)

**Figure 2.9. Results table in the wide format.** The table is filtered to functional-image items, and the displayed columns have been selected. `headmotion`, `skullstrip`, and `fsrecon` come from the structural-image items, and `passQC` is computed from the five scores. The ratings are for demonstration and do not reflect image quality.

### Export

Choose “Export…” to save the results table as a CSV file for subsequent analysis. The file contains the rows and columns currently displayed; clear the filter first to export the entire table.

The work journal automatically records the origin of the list, the changes to the modules, and the code that computes `passQC`, and can be consulted when writing the methods section of a paper.

See also: [result associations](08-results.md#85-result-associations-use-data-from-another-row), [a formula in place of code](08-results.md#what-to-do-with-them), [compare raters](08-results.md#84-compare-raters), [export](08-results.md#86-export), [the work journal](09-mechanisms.md#94-the-work-journal-what-was-done-and-how).

## 2.8 Running the example on macOS and Windows

The project settings, rating criteria, and results processing are the same on the three operating systems; only the program locations and some launch commands differ.

**macOS.** The launch commands are the same as on Linux. The constant `mricrogl_dir` must point to the program inside the application, for example `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL`.

**Windows.** FreeSurfer provides no installer for Windows, so Freeview runs in the Windows Subsystem for Linux (WSL; [installation](06-viewers.md#preparing-wsl-on-windows)). Two constants are needed in addition to those in Table 2.4: `wb_view`, the full path to the Connectome Workbench program, for example `C:/workbench/bin_windows64/wb_view.exe`; and `wsl_data_dir`, the path to the example data in WSL, for example `/mnt/c/ISYB` for `C:/ISYB`. Command 1 of `anatprep` is unchanged. The other three commands are as follows.

Command 2 of `anatprep`, with the execution mode “Direct”:

```text
wsl.exe -- bash -lic "freeview --layout 4 --viewsize 900 800 -viewport axial -v ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/orig/001.mgz:opacity=1:grayscale=0,3500 ${wsl_data_dir}/SUBJECTS_DIR/${sub}/mri/mask.nii.gz:colormap=jet:opacity=0.3 -zoom 1.5 -f ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.pial:edgecolor=overlay:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/lh.white:edgecolor=red:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/lh.aparc.annot ${wsl_data_dir}/SUBJECTS_DIR/${sub}/surf/rh.white:edgecolor=red:annot=${wsl_data_dir}/SUBJECTS_DIR/${sub}/label/rh.aparc.annot --hide-3d-slices"
```

The command of `coregistrationHCP`, with the execution mode “Batch (cmd)”, uses PowerShell instead of `sed` to create the scene file:

```bat
set "SCENE=${hcp_dir}/${sub}/MNINonLinear/Results/${moddir}/hcp_qc.scene"
powershell -NoProfile -Command "[IO.File]::WriteAllText('%SCENE%', ([IO.File]::ReadAllText('${TEMPLATE_SCENE}') -creplace '001','${sub}' -creplace 'rest','${moddir}'))" && ^
"${wb_view}" -style Fusion -scene-load-hd "%SCENE%" 1
```

The command of `checkSFC`, with the execution mode “Direct”:

```text
"${wb_view}" -style Fusion -no-recent-files-dialog "${surfmodalL}" "${surfmodalR}" "${sfc_dir}/${easyqcid}/wholemaps.dscalar.nii"
```

## 2.9 Application to other data

The workflow is the same for other data; Table 2.9 lists what needs to be changed. Modules can be exported as JSON files and imported into other projects, so they do not have to be set up again.

**Table 2.9. What to change for other data**

| Content | Change |
|---|---|
| Project constants | Enter the actual paths to the data directories and programs |
| Master QC list | The template ReadFromBIDS works for other BIDS data; for other structures, import the items from a folder or table, or generate them with code ([section 4.2](04-lists.md#42-import-sources)) |
| Launch commands | Change the file paths and display settings; run the command for one item in a terminal first, then replace the parts that vary between items with placeholders ([section 5.5](05-modules.md#55-how-to-write-a-command)) |
| Template scene file | Make it again with one of the participants ([section 6.5](06-viewers.md#step-3-arrange-it-once-use-it-for-every-item)) |
| Rating criteria | Set them for the sample and the research aims, and finalize them after a trial with a few items ([section 5.4](05-modules.md#rating-criteria)) |
| Condition for passing | Change the field names and the cut-off score in the code |
