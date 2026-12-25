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

- **One command opens every item.** You write placeholders, and each item fills in its own paths. The window, contrast and colors are the same every time.
- **One module per check.** Structural images, coregistration and functional connectivity each have their own list, rating items and viewer command.
- **Ratings keep their origin.** Each rating is a file that also holds the command that ran, the software version, the time and every later change. A journal records how the list was made.
- **Checks build on each other.** The ratings of a structural image can be brought to the row of the functional image of the same subject, for a joint decision or to skip subjects whose reconstruction failed. EasyQC calls this a [result association](docs/manual/en/08-results.md#85-result-associations-use-data-from-another-row).
- **Several raters.** Their ratings are stored apart and shown side by side.
- **Your data stays with you.** Lists are CSV files and ratings are JSON files. There is no database, no network access and no upload.

EasyQC does not judge images by itself and does not display them itself. Metrics from tools such as MRIQC can be imported as columns, to pick out the items that need a closer look.

## How it works

![Prepare a list and constants, configure a module, rate in the QC window, get a table of results](docs/manual/en/images/logic.png)

| Step | What you do | Chapter |
|---|---|---|
| 1 Prepare | Import a **list** with one row per item to check; store shared paths as **constants** | [Projects and constants](docs/manual/en/03-projects-constants.md), [QC lists](docs/manual/en/04-lists.md) |
| 2 Configure | Create one **module** per check: which items, what to rate, which command opens them | [QC modules](docs/manual/en/05-modules.md), [Viewers and cases](docs/manual/en/06-viewers.md) |
| 3 Rate | Look, rate, next | [Rating](docs/manual/en/07-run-qc.md) |
| 4 Results | Find missing ratings, compare raters, apply your rule, export | [Results](docs/manual/en/08-results.md) |

The command in step 2 is the key. Suppose a module has the command `freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz`. For the item `002_anat01`, EasyQC replaces `${subjects_dir}` by a constant and `${sub}` by the value in that row of the list, and runs `freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz`. You rate the image and choose “Save and next”; EasyQC closes it and opens the next one.

## What you can view

Anything you can open with a command in a terminal. For the programs below, the manual starts from the shortest command and adds a few options at a time, with a picture of every step:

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

Download an installer from [Releases](https://github.com/chongjing-luo/easyqc/releases). You do not need Python.

| System | File | Installation |
|---|---|---|
| Ubuntu 22.04, 24.04 (x86_64) | `EasyQC-<version>-linux-x86_64.deb` | `sudo apt install ./EasyQC-<version>-linux-x86_64.deb` |
| Windows 11 (x86_64) | `EasyQC-<version>-windows-x86_64-setup.exe` | Double-click |
| macOS 13 or later (Apple silicon) | `EasyQC-<version>-macos-arm64.dmg` | Drag it to Applications |

The installers are not code-signed, so Windows and macOS warn at the first start. [Installation](docs/manual/en/11-install.md) says what to do.

To run from source you need Python 3.10 or later:

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # only once; for Windows see the chapter on installation
./start.sh      # on Windows: python easyqc.py
```

Install your image viewers separately; EasyQC does not include them.

## Example data

The whole manual uses one example: T1 and resting-state images of five subjects from the ISYB dataset, with the results of FreeSurfer, CCS and the HCP pipelines. The finished project `easyqc_ISYB` comes in the same folder as the data; unpack it, import it, and it runs. It has four modules:

| Module | What is checked | Viewed in |
|---|---|---|
| `anatomy` | Only opens the raw T1 image; good for a first try | Freeview |
| `anatprep` | Head motion, skull stripping, surface reconstruction | MRIcroGL and Freeview |
| `coregistrationHCP` | Registration of the functional image to the surfaces | wb_view |
| `checkSFC` | Quality of the functional connectivity maps | wb_view |

The data will be published separately; the address will be given here.

## Where to start

| You want to | Read |
|---|---|
| Understand how it works and try one round | [Quick start](docs/manual/en/02-quickstart.md) |
| Go from the example data to an inclusion list | [Worked example](docs/manual/en/10-worked-example.md) |
| Look up a feature or a viewer command | [User manual](docs/manual/en/README.md) |
| Solve a problem | [FAQ](docs/manual/en/12-faq.md) |

The same pages are in the application: choose “Documentation” at the bottom left, or press F1. The interface is available in English and Chinese.

## Feedback and contributing

- Problems and ideas: [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues). Please state the EasyQC version, your system, what you did and what you saw.
- Email: chongjing.luo@mail.bnu.edu.cn (State Key Laboratory of Cognitive Neuroscience and Learning, Beijing Normal University)
- Development: [contributing](.github/CONTRIBUTING.md), [source code](docs/development.md) and [packaging](packaging/README.md), in Chinese

## Citation

> Luo C. EasyQC: A configurable workstation for manual visual quality control of MRI data. https://github.com/chongjing-luo/easyqc (version 1.4.0, 2026).

“Cite this repository” on GitHub gives the same from [CITATION.cff](CITATION.cff). Once the accompanying paper is published, please cite the paper.

## License

The source code of EasyQC is under the [MIT license](LICENSE). Third-party components in the installers, such as PySide6/Qt, keep their own licenses.
