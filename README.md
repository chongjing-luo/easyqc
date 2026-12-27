<img src="packaging/icons/easyqc-128.png" alt="EasyQC" width="96" align="right">

# EasyQC

[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/chongjing-luo/easyqc)](https://github.com/chongjing-luo/easyqc/releases)

<p>English | <a href="README.zh-CN.md">简体中文</a></p>

EasyQC is a local workbench for manual visual quality control (QC) of magnetic resonance imaging (MRI) data on Linux, Windows, and macOS. For each QC task, users specify which items to inspect, how to rate them, and how to view them. EasyQC opens the items one by one, saves the ratings, and summarizes them in a results table.

Images are displayed by external programs such as Freeview, MRIcroGL, Connectome Workbench, FSLeyes, ITK-SNAP, and mrview; existing inspection images and HTML reports can also be opened directly. EasyQC does not assess image quality automatically. Metrics computed by tools such as MRIQC can be [imported as fields of the list](docs/manual/en/04-lists.md#example-add-the-head-motion-metric) and used to select items.

![The QC window (left) with MRIcroGL (center) and Freeview (right), opened by EasyQC](docs/manual/en/images/view-both.png)

## Key features

- **Configurable tasks.** Each task is defined by a [module](docs/manual/en/05-modules.md) with its own [selection criteria](docs/manual/en/05-modules.md#53-which-items-to-check), [rating fields](docs/manual/en/05-modules.md#54-what-to-rate), and [launch commands](docs/manual/en/05-modules.md#55-how-to-write-a-command). EasyQC can therefore be used for raw images and processing outputs of different modalities.
- **Specialized viewers.** EasyQC can call any program that opens files with a command in a terminal. Display settings such as layout, intensity range, and color are part of the launch command, so every item is displayed in the same way.
- **Traceable ratings.** Each rating record contains the ratings, a snapshot of the module configuration, the commands executed, and the [software versions](docs/manual/en/05-modules.md#59-record-software-versions) recorded by the user. The [rating history](docs/manual/en/07-run-qc.md#rating-history-when-you-looked-and-what-you-changed) documents every change, and the [work journal](docs/manual/en/09-mechanisms.md#94-the-work-journal-what-was-done-and-how) documents operations on lists, modules, and results.
- **Combined assessment across items.** [Result association](docs/manual/en/08-results.md#85-result-associations-use-data-from-another-row) carries the ratings of a structural image over to the functional image of the same participant, for an overall assessment or to exclude participants whose reconstruction failed.
- **Multiple raters.** The ratings of each rater are [saved separately](docs/manual/en/07-run-qc.md#77-several-raters) and shown [side by side](docs/manual/en/08-results.md#84-compare-raters) in the results table.
- **Local data.** Each [project](docs/manual/en/03-projects-constants.md#31-what-a-project-is) is a folder with lists in CSV files and ratings in JSON files. No database is needed, and no data are uploaded.

## How it works

### Four stages

![The list and the constants are used to configure modules; the QC window opens the items one by one and saves the ratings; ratings and list are merged into a results table](docs/manual/en/images/logic.png)

The QC workflow has four stages, and the navigation bar on the left of the interface follows the same order:

| Stage | Operations | Output | Details |
|---|---|---|---|
| 1 Project and data preparation | Create a project, set the project constants, import the QC items | Master QC list | [Chapter 3](docs/manual/en/03-projects-constants.md), [chapter 4](docs/manual/en/04-lists.md) |
| 2 QC task module configuration | Define selection criteria, rating fields, and launch commands | One or more modules | [Chapter 5](docs/manual/en/05-modules.md), [chapter 6](docs/manual/en/06-viewers.md) |
| 3 QC execution | Inspect and rate the items one by one | One file per rating record | [Chapter 7](docs/manual/en/07-run-qc.md) |
| 4 Results processing | Summarize, compare, re-inspect, and export | Results table | [Chapter 8](docs/manual/en/08-results.md) |

### Launch commands and placeholders

EasyQC opens images with launch commands. The parts of a command that vary between items are written as placeholders. When an item is opened, EasyQC replaces the placeholders with the project constants and the item's field values and runs the resulting command:

```text
Launch command      freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz

subjects_dir        project constant, the same for all items: /data/ISYB/SUBJECTS_DIR
sub                 field of the list, different for each item: 001, 002, 003, …

Item 001_anat01     freeview -v /data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz
Item 002_anat01     freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz
```

A module can have several launch commands, which open several programs simultaneously. When the rater saves the ratings and moves to the next item, EasyQC [closes the previous programs](docs/manual/en/05-modules.md#511-close-the-previous-item) and opens the new item. For the syntax, see [placeholders](docs/manual/en/05-modules.md#placeholders) and [ways to start a program](docs/manual/en/06-viewers.md#61-ways-to-start-a-program).

### Basic concepts

| Concept | Meaning | Example |
|---|---|---|
| [Project](docs/manual/en/03-projects-constants.md#31-what-a-project-is) | The list, constants, modules, and ratings of one QC study, stored in one folder | `easyqc_ISYB_linux` |
| [QC item](docs/manual/en/04-lists.md#41-one-row-is-one-item) | The unit of inspection: a participant, a scan, an image, or a processing output | The T1-weighted image of participant 001 |
| [`easyqcid`](docs/manual/en/04-lists.md#41-one-row-is-one-item) | The identifier of an item, unique within the project | `001_anat01` |
| [Master QC list](docs/manual/en/08-results.md#how-it-differs-from-the-master-qc-list) | The table of all items, with one item per row and one field per column | 10 rows, one image each |
| [Project constant](docs/manual/en/03-projects-constants.md#34-constants) | A path or parameter shared across the project | `subjects_dir` |
| [Module](docs/manual/en/05-modules.md) | The configuration of one QC task: which items to inspect, how to rate them, and how to view them | `anatprep` |
| [Rater](docs/manual/en/05-modules.md#52-name-display-label-and-rater) | The person who rates the items | `rater1` |
| [Rating record](docs/manual/en/09-mechanisms.md#96-what-is-in-a-rating-file) | The ratings of one item by one rater in one module | One JSON file |
| [Results table](docs/manual/en/08-results.md) | Rating records merged with the list, in a long and a wide format | Exported as CSV |

### Data rules

1. **Ratings are linked to items by `easyqcid`.** If the `easyqcid` of an item is changed, its rating files are kept but no longer appear in the results ([section 4.5](docs/manual/en/04-lists.md#write-mode)).
2. **Each combination of module, rater, and item uniquely identifies a rating record.** Saving again updates the record, and the rating history keeps the previous values.
3. **The project folder contains all QC data.** To [back up or move](docs/manual/en/03-projects-constants.md#36-back-up-move-and-share) a project, copy the entire folder. Images are not included; the list and the constants store only their paths.

## Supported viewers

For the programs below, the manual starts from the shortest command and adds options step by step, with a screenshot of each step:

| Inspection target | Program |
|---|---|
| Raw images, mask overlays | [MRIcroGL](docs/manual/en/06-viewers.md#63-mricrogl), [FSLeyes](docs/manual/en/06-viewers.md#66-fsleyes) |
| FreeSurfer surfaces and parcellations | [Freeview](docs/manual/en/06-viewers.md#62-freeview) |
| HCP-style surface data, with the same scene for every item | [Connectome Workbench (wb_view)](docs/manual/en/06-viewers.md#65-connectome-workbench-wb_view) |
| Segmentations and their correction | [ITK-SNAP](docs/manual/en/06-viewers.md#67-itk-snap) |
| White-matter bundles | [mrview, Surf Ice, DSI Studio](docs/manual/en/06-viewers.md#68-white-matter-mrview-surf-ice-dsi-studio) |
| HTML reports of fMRIPrep, QSIPrep, and MRIQC; inspection images; result folders | [Web browser and system programs](docs/manual/en/06-viewers.md#69-folders-pictures-and-web-pages) |
| Plots drawn by the user | [Python, MATLAB, or R code](docs/manual/en/06-viewers.md#612-plots-from-your-own-code) |

## Installation

Installers and portable archives are available from [Releases](https://github.com/chongjing-luo/easyqc/releases). Neither requires a separate Python installation.

| System | Unpack and run | Installer |
|---|---|---|
| Ubuntu 22.04 (x86_64) | `EasyQC-<version>-linux-x86_64-ubuntu-22.04.zip` | `EasyQC-<version>-linux-x86_64.deb`: `sudo apt install ./EasyQC-<version>-linux-x86_64.deb` |
| Ubuntu 24.04 (x86_64) | `EasyQC-<version>-linux-x86_64-ubuntu-24.04.zip` | the same `.deb` |
| Windows 11 (x86_64) | `EasyQC-<version>-windows-x86_64.zip` | `EasyQC-<version>-windows-x86_64-setup.exe`: double-click |
| macOS 13 or later (Apple silicon) | `EasyQC-<version>-macos-arm64.zip` | `EasyQC-<version>-macos-arm64.dmg`: drag it to Applications |
| macOS 13 or later (Intel) | `EasyQC-<version>-macos-x86_64.zip` | — |

EasyQC is not code-signed, so Windows and macOS display a security warning when it is first opened; [Installation](docs/manual/en/10-install.md#102-install-easyqc) describes how to proceed. For the differences between the systems, upgrades, and uninstallation, see sections [10.5](docs/manual/en/10-install.md#105-differences-between-the-three-systems) and [10.6](docs/manual/en/10-install.md#106-upgrade-data-folder-and-uninstall).

[Running from source](docs/manual/en/10-install.md#103-install-from-source) requires Python 3.10 or later:

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # only once; for Windows see the chapter on installation
./start.sh      # on Windows: python easyqc.py
```

The [image viewers](docs/manual/en/10-install.md#101-programs-for-viewing-images) must be installed separately; EasyQC does not include them. If a viewer runs in the terminal but EasyQC does not find it, see [how programs are found](docs/manual/en/05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment).

## Example data

The manual uses one example throughout: T1-weighted and resting-state functional images of five participants in the ISYB dataset, with the outputs of FreeSurfer, CCS, and the HCP pipelines. `EasyQC-ISYB.zip` (about 870 MB) is available from the [download page of the data](https://github.com/chongjing-luo/easyqc-isyb/releases/latest). It includes a configured project for each operating system (`easyqc_ISYB_linux`, `easyqc_ISYB_mac`, and `easyqc_ISYB_windows`), which can be used after it is imported.

[Chapter 2](docs/manual/en/02-isyb-example.md) uses these data to describe, step by step, how three QC tasks are configured, rated, and summarized. [Section 2.2](docs/manual/en/02-isyb-example.md#22-data-and-software) describes the content of the data, how to download them, and the terms of use.

The images come from the public ISYB dataset; when using them, please cite [Gao et al. (2022)](https://doi.org/10.1038/s41597-022-01413-3).

## Documentation

| Topic | Location |
|---|---|
| Complete example with three QC tasks | [Application example](docs/manual/en/02-isyb-example.md) |
| Adapting the example to other data | [Section 2.9](docs/manual/en/02-isyb-example.md#29-application-to-other-data) |
| Defining rating criteria | [Rating criteria](docs/manual/en/05-modules.md#rating-criteria) |
| Dividing the work among raters | [Several raters](docs/manual/en/07-run-qc.md#77-several-raters) |
| All features and the commands of each viewer | [User manual](docs/manual/en/README.md) |
| Shortcuts, command line, and names in both languages | [Quick reference](docs/manual/en/13-reference.md) |
| Troubleshooting | [FAQ](docs/manual/en/11-faq.md) |

The same pages are built into the software: choose “Documentation” at the bottom left, or press F1. The interface is available in English and Chinese.

## Feedback and contributing

- Problems and suggestions: [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues). Please state the EasyQC version, the operating system, the steps taken, and what was observed.
- Email: chongjing.luo@mail.bnu.edu.cn (State Key Laboratory of Cognitive Neuroscience and Learning, Beijing Normal University)
- Development: [contributing](.github/CONTRIBUTING.md), [source code](docs/development.md), and [packaging](packaging/README.md), in Chinese

## Citation

> Luo C. EasyQC: A configurable workstation for manual visual quality control of MRI data. https://github.com/chongjing-luo/easyqc (version 1.5.0, 2026).

The same citation is available from “Cite this repository” on GitHub, which reads [CITATION.cff](CITATION.cff). Once the accompanying paper is published, please cite the paper. If you use the example data, please also cite [the paper describing the dataset](docs/manual/en/02-isyb-example.md#source-and-citation).

## License

The source code of EasyQC is released under the [MIT license](LICENSE). Third-party components in the installers, such as PySide6/Qt, retain their own licenses.
