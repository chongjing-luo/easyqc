<img src="packaging/icons/easyqc-128.png" alt="EasyQC" width="96" align="right">

# EasyQC

[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/chongjing-luo/easyqc)](https://github.com/chongjing-luo/easyqc/releases)

<p>English | <a href="README.zh-CN.md">简体中文</a></p>

EasyQC is a desktop workbench for the manual visual quality control of MRI data. It opens your images one item at a time from a list, records your ratings and collects them in one table.

You keep looking at images in the software you know: Freeview, MRIcroGL, wb_view, FSLeyes, ITK-SNAP, mrview, or a web report in the browser. EasyQC takes care of the rest: which item comes next, which command opens it, what you rated, when you changed it, and what is still missing.

![On the left the QC window of EasyQC, on the right MRIcroGL and Freeview, opened by it](docs/manual/en/images/view-both.png)

## What it is for

Visual QC is often held together by a script, a spreadsheet and a folder of screenshots. Paths are edited for every item, ratings are copied by hand, and months later nobody can say with which settings an image was viewed. EasyQC joins these steps:

- **One command opens every item.** You write [placeholders](docs/manual/en/05-modules.md#placeholders), and each item fills in its own paths. The window, contrast and colors are the same every time.
- **One [module](docs/manual/en/05-modules.md) per check.** Structural images, coregistration and functional connectivity each have their own [list](docs/manual/en/05-modules.md#53-which-items-to-check), [rating items](docs/manual/en/05-modules.md#54-what-to-rate) and [viewer command](docs/manual/en/05-modules.md#55-how-to-write-a-command).
- **Ratings keep their origin.** Each rating is [a file](docs/manual/en/09-mechanisms.md#96-what-is-in-a-rating-file) that also holds the command that ran, the [software version](docs/manual/en/05-modules.md#59-record-software-versions), the time and [every later change](docs/manual/en/07-run-qc.md#rating-history-when-you-looked-and-what-you-changed). A [journal](docs/manual/en/09-mechanisms.md#94-the-work-journal-what-was-done-and-how) records how the list was made.
- **Checks build on each other.** The ratings of a structural image can be brought to the row of the functional image of the same subject, for a joint decision or to skip subjects whose reconstruction failed. EasyQC calls this a [result association](docs/manual/en/08-results.md#85-result-associations-use-data-from-another-row).
- **[Several raters](docs/manual/en/07-run-qc.md#77-several-raters).** Their ratings are stored apart and shown [side by side](docs/manual/en/08-results.md#84-compare-raters).
- **Your data stays with you.** [A project is a folder](docs/manual/en/03-projects-constants.md#31-what-a-project-is): lists are CSV files and ratings are JSON files. There is no database, no network access and no upload.

EasyQC does not judge images by itself and does not display them itself. Metrics from tools such as MRIQC can be [imported as columns](docs/manual/en/10-worked-example.md#add-the-head-motion-metric), to [pick out the items](docs/manual/en/05-modules.md#53-which-items-to-check) that need a closer look.

## How it works

![Prepare a list and constants, configure a module, rate in the QC window, get a table of results](docs/manual/en/images/logic.png)

| Step | What you do | Details |
|---|---|---|
| 1 Prepare | Import a **list** with one row per item to check; store shared paths as **constants** | [Create a project](docs/manual/en/03-projects-constants.md#32-create-open-and-import), [constants](docs/manual/en/03-projects-constants.md#34-constants), [import a list](docs/manual/en/04-lists.md#42-import-sources), [build a list with code](docs/manual/en/04-lists.md#43-build-the-list-with-code) |
| 2 Configure | Create one **module** per check: which items, what to rate, which command opens them | [Which items](docs/manual/en/05-modules.md#53-which-items-to-check), [what to rate](docs/manual/en/05-modules.md#54-what-to-rate), [how to write a command](docs/manual/en/05-modules.md#55-how-to-write-a-command), [the commands of each program](docs/manual/en/06-viewers.md) |
| 3 Rate | Look, rate, next | [The QC window](docs/manual/en/07-run-qc.md#72-the-qc-window), [how ratings are saved](docs/manual/en/07-run-qc.md#73-how-ratings-are-saved), [review](docs/manual/en/07-run-qc.md#75-review-from-the-tables-back-to-the-images) |
| 4 Results | Find missing ratings, compare raters, apply your rule, export | [Find missing ratings](docs/manual/en/08-results.md#83-common-tasks), [compare raters](docs/manual/en/08-results.md#84-compare-raters), [get the inclusion list](docs/manual/en/10-worked-example.md#108-get-the-inclusion-list), [export](docs/manual/en/08-results.md#86-export) |

The command in step 2 is the key. Suppose a module has the command `freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz`. For the item `002_anat01`, EasyQC replaces `${subjects_dir}` by a constant and `${sub}` by the value in that row of the list, and runs `freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz`. You rate the image and choose “Save and next”; EasyQC [closes it](docs/manual/en/05-modules.md#511-close-the-previous-item) and opens the next one. The [quick start](docs/manual/en/02-quickstart.md) takes the example data through these four steps.

## What you can view

[Anything you can open with a command in a terminal](docs/manual/en/06-viewers.md#61-ways-to-start-a-program). For the programs below, the manual starts from the shortest command and adds a few options at a time, with a picture of every step:

| To look at | Program |
|---|---|
| Raw images, masks on top | [MRIcroGL](docs/manual/en/06-viewers.md#63-mricrogl), [FSLeyes](docs/manual/en/06-viewers.md#66-fsleyes) |
| FreeSurfer surfaces and parcellations | [Freeview](docs/manual/en/06-viewers.md#62-freeview) |
| HCP-style surface data, the same layout for every item | [wb_view](docs/manual/en/06-viewers.md#65-connectome-workbench-wb_view) |
| Segmentations, with editing | [ITK-SNAP](docs/manual/en/06-viewers.md#67-itk-snap) |
| White-matter bundles | [mrview, Surf Ice, DSI Studio](docs/manual/en/06-viewers.md#68-white-matter-mrview-surf-ice-dsi-studio) |
| Reports of fMRIPrep, QSIPrep and MRIQC, check images, result folders | [The browser and programs of your system](docs/manual/en/06-viewers.md#69-folders-pictures-and-web-pages) |
| Your own plots | [Python, MATLAB and R code](docs/manual/en/06-viewers.md#612-plots-from-your-own-code) |

## Install

Download EasyQC from [Releases](https://github.com/chongjing-luo/easyqc/releases), as an archive that you only unpack or as an installer. You do not need Python.

| System | Unpack and run | Installer |
|---|---|---|
| Ubuntu 22.04 (x86_64) | `EasyQC-<version>-linux-x86_64-ubuntu-22.04.zip` | `EasyQC-<version>-linux-x86_64.deb`: `sudo apt install ./EasyQC-<version>-linux-x86_64.deb` |
| Ubuntu 24.04 (x86_64) | `EasyQC-<version>-linux-x86_64-ubuntu-24.04.zip` | the same `.deb` |
| Windows 11 (x86_64) | `EasyQC-<version>-windows-x86_64.zip` | `EasyQC-<version>-windows-x86_64-setup.exe`: double-click |
| macOS 13 or later (Apple silicon) | `EasyQC-<version>-macos-arm64.zip` | `EasyQC-<version>-macos-arm64.dmg`: drag it to Applications |
| macOS 13 or later (Intel) | `EasyQC-<version>-macos-x86_64.zip` | — |

There is also a [Docker image](docs/manual/en/11-install.md#117-run-easyqc-in-docker) for Linux. It contains no image viewers, so use it for tables and ratings, or as a fixed environment that others can reproduce.

EasyQC is not code-signed, so Windows and macOS warn at the first start. [Installation](docs/manual/en/11-install.md#112-install-easyqc) says what to do. For upgrades, uninstalling and the differences between the systems, see sections [11.5](docs/manual/en/11-install.md#115-differences-between-the-three-systems) and [11.6](docs/manual/en/11-install.md#116-upgrade-data-folder-and-uninstall).

To [run from source](docs/manual/en/11-install.md#113-install-from-source) you need Python 3.10 or later:

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # only once; for Windows see the chapter on installation
./start.sh      # on Windows: python easyqc.py
```

Install your [image viewers](docs/manual/en/11-install.md#111-programs-for-viewing-images) separately; EasyQC does not include them. If a viewer opens in the terminal but EasyQC does not find it, see [how programs are found](docs/manual/en/05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment).

## Example data

The whole manual uses one example: T1 and resting-state images of five subjects from the ISYB dataset, with the [results](docs/manual/en/10-worked-example.md#101-what-is-in-the-example-data) of FreeSurfer, CCS and the HCP pipelines and a [finished project](docs/manual/en/10-worked-example.md#1010-compare-with-the-finished-project-isyb).

**Download:** [EasyQC-ISYB.zip](https://github.com/chongjing-luo/easyqc-isyb/releases/latest) (about 870 MB). Unpack it, choose “Import project” in EasyQC and select the folder `easyqc_ISYB_linux`; no path has to be changed. You need EasyQC 1.5.0 or later. The project has four modules:

| Module | What is checked | Viewed in |
|---|---|---|
| [`anatomy`](docs/manual/en/06-viewers.md#62-freeview) | Only opens the raw T1 image; good for a first try | Freeview |
| [`anatprep`](docs/manual/en/10-worked-example.md#105-check-the-structural-images-anatprep) | Head motion, skull stripping, surface reconstruction | MRIcroGL and Freeview |
| [`coregistrationHCP`](docs/manual/en/10-worked-example.md#106-check-the-functional-images-coregistrationhcp-and-checksfc) | Registration of the functional image to the surfaces | wb_view |
| [`checkSFC`](docs/manual/en/10-worked-example.md#106-check-the-functional-images-coregistrationhcp-and-checksfc) | Quality of the functional connectivity maps | wb_view |

The images come from the public dataset ISYB; when you use them, please cite [Gao et al. (2022)](https://doi.org/10.1038/s41597-022-01413-3). See [Download](docs/manual/en/10-worked-example.md#download) for the commands and how to check the file, and [Source and citation](docs/manual/en/10-worked-example.md#source-and-citation) for the terms.

## Where to start

| You want to | Read |
|---|---|
| Understand how it works and try one round | [Quick start](docs/manual/en/02-quickstart.md) |
| Go from the example data to an inclusion list | [Worked example](docs/manual/en/10-worked-example.md) |
| Use your own data | [Use your own data](docs/manual/en/10-worked-example.md#1011-use-your-own-data) |
| Define rating criteria | [Rating criteria](docs/manual/en/05-modules.md#rating-criteria) |
| Divide the work between raters | [Several raters](docs/manual/en/07-run-qc.md#77-several-raters) |
| Look up a feature or a viewer command | [User manual](docs/manual/en/README.md) |
| Look up shortcuts, the command line and names in both languages | [Quick reference](docs/manual/en/14-reference.md) |
| Solve a problem | [FAQ](docs/manual/en/12-faq.md) |

The same pages are in the application: choose “Documentation” at the bottom left, or press F1. The interface is available in English and Chinese.

## Feedback and contributing

- Problems and ideas: [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues). Please state the EasyQC version, your system, what you did and what you saw.
- Email: chongjing.luo@mail.bnu.edu.cn (State Key Laboratory of Cognitive Neuroscience and Learning, Beijing Normal University)
- Development: [contributing](.github/CONTRIBUTING.md), [source code](docs/development.md) and [packaging](packaging/README.md), in Chinese

## Citation

> Luo C. EasyQC: A configurable workstation for manual visual quality control of MRI data. https://github.com/chongjing-luo/easyqc (version 1.4.1, 2026).

“Cite this repository” on GitHub gives the same from [CITATION.cff](CITATION.cff). Once the accompanying paper is published, please cite the paper. If you use the example data, please also cite [the paper of the dataset](docs/manual/en/10-worked-example.md#source-and-citation).

## License

The source code of EasyQC is under the [MIT license](LICENSE). Third-party components in the installers, such as PySide6/Qt, keep their own licenses.
