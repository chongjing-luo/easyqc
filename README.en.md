<img src="packaging/icons/easyqc-128.png" alt="EasyQC" width="96" align="right">

# EasyQC

[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/chongjing-luo/easyqc)](https://github.com/chongjing-luo/easyqc/releases)

[中文](README.md)

EasyQC is a desktop workbench for the manual visual quality control of MRI data. It opens your images one item at a time from a list, records your ratings and collects them in one table.

You keep looking at images in the software you know: Freeview, MRIcroGL, wb_view, FSLeyes, ITK-SNAP, or a web report in the browser. EasyQC takes care of the rest: which item comes next, which command opens it, what you rated, when you changed it, and what is still missing.

![The QC window: the queue on the left, the ratings on the right, the image in its own viewer](docs/manual/images/qc-en.png)

## What it is for

Visual QC is often held together by a script, a spreadsheet and a folder of screenshots. Paths are edited for every item, ratings are copied by hand, and months later nobody can say with which settings an image was viewed. EasyQC joins these steps:

- **One command opens every item.** You write placeholders, and each item fills in its own paths. The window, contrast and colors are the same every time.
- **One module per check.** Raw image quality, skull stripping, surface reconstruction and coregistration each have their own list, rating items and viewer command.
- **Ratings keep their origin.** Each rating is a file that also holds the command that ran, the software version, the time and every later change. A journal records how the list was made.
- **Checks build on each other.** The row of a functional image can use the ratings and paths of the structural image from the same scan: skip scans whose reconstruction failed, and let the coregistration command find the matching T1 image. EasyQC calls this a result association.
- **Several raters.** Their ratings are stored apart and shown side by side.
- **Your data stays with you.** Lists are CSV files and ratings are JSON files. There is no database, no network access and no upload.

EasyQC does not judge images by itself and does not display them itself. Metrics from tools such as MRIQC can be imported as columns, to pick out the items that need a closer look.

## How it works

![Prepare a list and constants, configure a module, rate in the QC window, get a table of results](docs/manual/images/logic-en.png)

Suppose a module has the command `freeview -v ${subjects_dir}/${subses}/mri/orig/001.mgz`. For the item `002_anat01`, EasyQC replaces `${subjects_dir}` by a constant and `${subses}` by the value in that row of the list, and runs `freeview -v /data/ISYB/SUBJECTS_DIR/002/mri/orig/001.mgz`. You rate the image and choose “Save and next”; EasyQC closes it and opens the next one.

## Install

Download an installer from [Releases](https://github.com/chongjing-luo/easyqc/releases). You do not need Python.

| System | File | Installation |
|---|---|---|
| Ubuntu 22.04, 24.04 (x86_64) | `EasyQC-<version>-linux-x86_64.deb` | `sudo apt install ./EasyQC-<version>-linux-x86_64.deb` |
| Windows 11 (x86_64) | `EasyQC-<version>-windows-x86_64-setup.exe` | Double-click |
| macOS 13 or later (Apple silicon) | `EasyQC-<version>-macos-arm64.dmg` | Drag it to Applications |

The installers are not code-signed, so Windows and macOS warn at the first start. On Windows choose “More info”, then “Run anyway”. On macOS open System Settings › Privacy & Security and choose “Open Anyway”.

To run from source you need Python 3.10 or later:

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # once; on Windows create a venv and run: pip install -r requirements.txt
./start.sh      # on Windows: python easyqc.py
```

Install your image viewers separately; EasyQC does not include them.

## Where to start

| You want to | Read |
|---|---|
| Understand how it works and try one round | [Quick start](docs/manual/02-quickstart.en.md) |
| Look up a feature or a viewer command | [Documentation](docs/manual/README.en.md) (the detailed chapters are in Chinese for now) |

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
