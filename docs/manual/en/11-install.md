# 11 Installation

EasyQC does not display images itself, so you need two things: EasyQC, and the programs in which you look at your images.

## 11.1 Programs for viewing images

Common ones are Freeview (part of FreeSurfer), MRIcroGL, wb_view (Connectome Workbench), FSLeyes (part of FSL) and ITK-SNAP; mrview (part of MRtrix3), Surf Ice and DSI Studio for white matter; and a browser for the web reports of fMRIPrep, QSIPrep and others. [Chapter 6](06-viewers.md) explains what each is good for and how to write its command. Install them by their own instructions; they do not come with EasyQC.

Then open an image in a terminal, for example:

```bash
freeview -v /data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz
```

What opens in the terminal usually opens in EasyQC too, because EasyQC runs the same command with the paths of the current item.

## 11.2 Install EasyQC

| Way | Good for | Do you need Python? |
|---|---|---|
| Installer (recommended) | daily use | no |
| Archive, unpack and run | computers without administrator rights, or a first try | no |
| Source code | reading or changing the code, or systems without a file below | 3.10 or later |
| Docker image | a fixed environment that others can reproduce; it contains no image viewers ([section 11.7](#117-run-easyqc-in-docker)) | no |

Download the installer or the archive from the [Releases page on GitHub](https://github.com/chongjing-luo/easyqc/releases). Below, replace `<version>` with the version you downloaded.

### Ubuntu 22.04 / 24.04 (x86_64)

Run this in the download folder. Do not leave out the `./` in front of the file name; without it, apt looks for a package of that name:

```bash
sudo apt install ./EasyQC-<version>-linux-x86_64.deb
```

Then open EasyQC from the applications menu, or type `easyqc` in a terminal.

### Windows 11 (x86_64)

Double-click `EasyQC-<version>-windows-x86_64-setup.exe`. It installs into your own user folder and needs no administrator rights. You can choose to create a shortcut on the desktop.

The installer has no paid code signature, so Windows may show “Windows protected your PC” the first time. Choose “More info” and then “Run anyway”.

### macOS 13 or later (Apple silicon)

Open `EasyQC-<version>-macos-arm64.dmg` and drag `EasyQC.app` to “Applications”.

The first time, macOS says that it cannot verify the developer. Open “System Settings › Privacy & Security” and choose “Open Anyway” beside EasyQC.

### Archive: unpack and run

Nothing is installed and no administrator rights are needed. Keep the whole folder `EasyQC` together; do not move single files out of it.

| System | File | After unpacking |
|---|---|---|
| Ubuntu 22.04 desktop | `EasyQC-<version>-linux-x86_64-ubuntu-22.04.zip` | Double-click `EasyQC` in the folder `EasyQC`, or run `./EasyQC` there |
| Ubuntu 24.04 desktop | `EasyQC-<version>-linux-x86_64-ubuntu-24.04.zip` | the same |
| Windows 11 | `EasyQC-<version>-windows-x86_64.zip` | Double-click `EasyQC.exe` |
| macOS 13 or later (Apple silicon) | `EasyQC-<version>-macos-arm64.zip` | Double-click `EasyQC.app`, or drag it to “Applications” first |
| macOS 13 or later (Intel) | `EasyQC-<version>-macos-x86_64.zip` | the same |

- If nothing happens on Ubuntu after a double-click, right-click `EasyQC` › Properties › Permissions and allow it to run as a program. It does not open on a server without a desktop.
- The message of the system at the first start is handled as for the installers.

### Check the download (optional)

`SHA256SUMS` on the Releases page lists the checksum of every file. Run `sha256sum --ignore-missing --check SHA256SUMS` in the download folder; `OK` beside your file means that it is complete. On macOS run `shasum -a 256 file` and compare the result with the line of that file in `SHA256SUMS`.

## 11.3 Install from source

Linux and macOS:

```bash
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
./setup.sh      # only once: creates .venv and installs what EasyQC needs
./start.sh      # starts EasyQC, every time
```

`./setup.sh -check` only checks the environment. `./setup.sh -force` deletes the old one and installs again. Ubuntu and Debian also need a system library: `sudo apt install libxcb-cursor0`.

Windows: install Python from python.org first and check “Add Python to PATH” during the installation. Then, in PowerShell:

```powershell
git clone https://github.com/chongjing-luo/easyqc.git
cd easyqc
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python easyqc.py
```

From then on, go to the folder `easyqc`, run `.venv\Scripts\activate` and then `python easyqc.py`.

## 11.4 Start

| System | From an icon | From a terminal |
|---|---|---|
| Archive | the program in the unpacked folder `EasyQC` | `./EasyQC` in this folder |
| Ubuntu installer | EasyQC in the applications menu | `easyqc` |
| Windows installer | Start menu or desktop shortcut | — |
| macOS installer | EasyQC in “Applications” | `/Applications/EasyQC.app/Contents/MacOS/EasyQC` |
| Source code | — | `./start.sh`, on Windows `python easyqc.py` |

Both ways can use the environment variables of your terminal, because EasyQC reads them in the background when it starts ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)). It then opens the project you used last.

The language follows the system: Chinese on Chinese systems, English on all others. You can switch at any time under “Settings › Language”. This only affects the interface and the documentation. What EasyQC writes into files, such as the work journal, the rating history, logs, default names and example code, is always in English, and what you enter is stored as you wrote it. There is only one light appearance, also when the system uses dark mode, so that colors look the same everywhere. The size of the text follows the system; if the system font is smaller than 13 pixels, 13 pixels are used.

### Open one item from the command line

```bash
easyqc ISYB anatprep rater1 001_anat01        # installer
./start.sh ISYB anatprep rater1 001_anat01    # source code
```

The four arguments are the project, the module, the rater and the item, and all four are needed. This suits a shortcut for each rater or your own scripts. `--version` shows the version and `--help` the help.

## 11.5 Differences between the three systems

Project folders can be exchanged between the three systems as they are. Commands and paths differ:

| | Linux | macOS | Windows |
|---|---|---|---|
| “Shell” uses | `/bin/sh` | `/bin/sh` | `cmd.exe`; the entry is called “Batch (cmd)” |
| Where the data is (value of the constant) | `/data/ISYB` | `/Volumes/data/ISYB`, `/Users/…` | `D:\ISYB` |
| Paths in commands and scripts | `/` | `/` | `/` and `\` both work; see [section 5.6](05-modules.md#writing-commands-on-windows) |
| Environment variables (Shell, Batch) | `$HOME` | `$HOME` | `%USERPROFILE%` |
| Open a file or folder with its default program | `xdg-open path` | `open path` | `explorer path` |
| Programs inside an `.app` | — | write the program itself: `/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL` | — |
| Find the full path of a program | `which freeview` | `which freeview` | `where MRIcroGL` |
| Where EasyQC reads environment variables | `~/.bashrc`, `~/.profile` and others, as your shell decides | `~/.zshrc`, `~/.zprofile` and others | the variables of the system and the user |
| Shortcuts | Ctrl | Cmd | Ctrl |
| Freeview | yes | yes | no official version; use WSL or Linux |

So if a module is used on several systems, **make constants of the paths of programs and of the data folder**. On another computer you change only the constants and leave the commands alone ([section 3.6](03-projects-constants.md#36-back-up-move-and-share)).

`open` also exists on some Linux systems, but not everywhere: on some distributions it is the same as `xdg-open`, on others it is missing. For a command that works everywhere, make it a constant too, for example `opener = xdg-open`, and write `{opener} {subjects_dir}/{sub}`.

## 11.6 Upgrade, data folder and uninstall

**Upgrade**: install the new version; you do not have to uninstall the old one. For an archive, unpack the new one and delete the old folder. For a source installation run `git pull` and `./setup.sh` in the folder `easyqc`.

**Projects** are where you put them, and neither upgrading nor uninstalling touches them. **What is registered on this computer**, such as the list of projects, constant templates, module templates and your own functions, is in the data folder of EasyQC:

| Installation | Data folder |
|---|---|
| Source code | `userdata/` in the folder `easyqc` |
| Ubuntu installer or archive | `~/.local/share/EasyQC/native-<version>/` |
| Windows installer or archive | usually `%LOCALAPPDATA%\EasyQC\native-<version>\` |
| macOS installer or archive | `~/Library/Application Support/EasyQC/native-<version>/` |

Source installation: before you delete the folder `easyqc` or download it again, copy `userdata/` out of it and put it into the new folder. Up to version 1.4.1 these files were directly in the folder `easyqc`. At the first start after an upgrade they are copied to `userdata/`; the originals stay, and you can delete them once everything works.

Installers and archives use a separate folder `native-<version>` for every version, so the list of projects and the templates look empty after an upgrade. Copy the files from the old folder to the new one, or use “Import project” again for your projects. To avoid this every time, set the environment variable `EASYQC_DATA_ROOT` to the absolute path of a fixed folder, without symbolic links or `..`; all versions then share it. Do the same if several accounts should share one list of projects and templates, and give their group write access to the folder.

**Uninstall**: on Ubuntu run `sudo apt remove easyqc`; on Windows use “Settings › Apps › Installed apps”; on macOS move `EasyQC.app` to the Trash; for an archive, delete the unpacked folder. Your project folders stay in every case.

> Installing, starting and uninstalling are checked for every version in automatic builds on Ubuntu 22.04, Windows Server 2022 and macOS 15. The data folders on Windows and macOS follow the rules of Qt and were not checked on real computers.

## 11.7 Run EasyQC in Docker

The image holds an installed EasyQC that is the same for everyone, which suits work that needs a reproducible environment. It has two limits:

- **It contains no image viewers** such as Freeview or FSLeyes, so the commands of your modules do not find them in the container. Use it to prepare lists, to record ratings only, and to look at and export results. To look at images, use the installer, the archive or the source code.
- The interface is shown on the X11 desktop of your computer, and only on Linux (x86_64).

```bash
xhost +si:localuser:"$(id -un)"        # lets programs of your user open windows
mkdir -p "$HOME/EasyQC-docker-data"    # create it first, or root will own it

docker run --rm --name easyqc \
  -e DISPLAY="$DISPLAY" \
  -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
  --ipc=host \
  --user="$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$HOME/EasyQC-docker-data:/easyqc-data" -e EASYQC_DATA_ROOT=/easyqc-data \
  -v /data/ISYB:/data/ISYB \
  ghcr.io/chongjing-luo/easyqc:<version>
```

Afterwards run `xhost -si:localuser:"$(id -un)"` to take the permission back.

- **Folders**: the container sees only the folders you mount with `-v`. `/easyqc-data` holds the list of projects and the templates. Mount your data and existing projects as well, with **the same path on both sides of the colon**, so that the paths in lists and constants stay valid. `/data/ISYB` above is an example; put in your own.
- **If the image cannot be downloaded**, build it in the folder of the source code and use `easyqc:<version>` in the last line:

```bash
python packaging/build.py --docker-image
```

This section is about EasyQC inside a container. Running MRIQC and other tools in containers from EasyQC is something else; see [section 6.10](06-viewers.md#610-conda-environments-and-docker).

> Opening the main window on X11 was checked. Not checked: Wayland, X11 over SSH, Chinese input methods and high-resolution screens.
