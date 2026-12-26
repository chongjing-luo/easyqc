# 5 QC modules

A module is one check. It settles three things:

| What it settles | Where you set it | The module `anatprep` of ISYB |
|---|---|---|
| Which items are checked | QC list (filter) | `moddir` starts with `anat`: 5 structural images out of 10 rows |
| Which judgements are recorded | Rating items and tags | head motion, skull stripping and surface reconstruction, 0–3 each; two tags |
| What opens the item | The command of the external image viewer | MRIcroGL opens the raw T1 image, Freeview adds the brain mask and the surfaces of both hemispheres |

A project can have any number of modules, and they do not affect each other. One module can rate several things. As a rule, make one module per way of looking: when you need another program, another view or other items, create another module.

This chapter describes every part of a module. [Chapter 6](06-viewers.md) shows step by step how to write the commands of each viewer.

![The page QC modules](images/module.png)

## 5.1 The list of modules

All modules are on the left, each with its label, name and rater, and with “Start QC” at the right.

| Button | What it does |
|---|---|
| New module (Ctrl+Shift+N) | Starts from nothing |
| Import module (Ctrl+Shift+I) | Adds a module from a JSON file: one that somebody exported, or one from the folder `modules/` of another project |
| Add from template | Copies a module template of this computer ([section 5.10](#510-save-and-reuse)) |
| Delete module, Export module (Ctrl+E), Move up, Move down | Act on the selected module. Deleting a module does not delete its rating files |
| Drag a row | Changes the order; a blue line shows where the module will land, and the order is saved when you let go |

## 5.2 Name, display label and rater

| Field | Notes |
|---|---|
| Name | The internal name, used in the rating folders and in the column names of the results. 1–32 English letters, digits or underscores, unique. **It cannot be changed once there are ratings** |
| Display label | The name you see in the window. It can be in any language and changed at any time |
| Rater | Who is rating, under the same rules as the name. The ratings of every rater are kept apart. Without a rater you can look but not rate |

## 5.3 Which items to check

Without a filter, a module checks every item of the list. Choose “Set filter” to add conditions, written as in the filter of a table ([section 4.6](04-lists.md#46-filter-sort-and-choose-columns)).

| You want to check | Condition |
|---|---|
| structural images only | `mod` equals `anat` |
| functional images only | `mod` equals `func` |
| items with much head motion | `fd_mean` is greater than `0.5` (import the metrics of MRIQC into the list first) |
| the items assigned to you | `rater` contains `rater1` ([section 7.7](07-run-qc.md#77-several-raters)) |
| functional images whose structural image was rated and passed | ratings brought over by a result association, for example `fsrecon` is one of `2`, `3` ([section 8.5](08-results.md#85-result-associations-use-data-from-another-row)) |

- The filter is applied to **the list as it is at that moment**, every time you start QC. New items of the list are included.
- “View list” shows which items the module checks, in the order in which you will see them.
- If a column used by the filter was deleted or renamed, starting QC gives an error. Correct the filter.
- The filter and the order below are saved by themselves and take effect at once. Save or discard other changes in the editor before you set them.

### In which order

Choose “Set order” and one of three:

| Order | Effect | Good for |
|---|---|---|
| As in the list | The order of the Master QC list (default) | most work |
| Random | Shuffles the items | avoiding effects of order, for example when items of one site or group follow each other and you get used to them |
| Sort by columns | Sorts by one or more columns or by a formula, as in a table ([section 4.6](04-lists.md#46-filter-sort-and-choose-columns)) | looking at strong motion first, or site by site |

- **A random order stays the same** when you close the window, change the computer or change the rater. You can stop and go on, and several raters see the same order. “Shuffle again” gives another one.
- If items are added to the list later, they are inserted at random places; the others keep their order.
- Every random order has a number. It is not shown, but it is in the work journal and in every rating file, so you can find it for your paper.
- When you sort by columns, the order is worked out again at every start of QC from the values in the list; empty values come last. If a column used for sorting was deleted, starting QC gives an error; choose another column.
- A random order changes only the sequence. It does not hide anything: the queue in the QC window still shows `easyqcid`.
- You can change the order halfway. Existing ratings are not affected. The next start continues at the item where you stopped, which may now be in the middle; go back to rate those before it.

## 5.4 What to rate

### Rating items

Each rating item is a row of buttons in the QC window, of which you choose one. In the column “Options” you write:

| You write | Buttons | Type |
|---|---|---|
| `0-3` | 0 1 2 3 | Number |
| `5` | 1 2 3 4 5 | Number |
| `Poor,Fair,Good` | Poor, Fair, Good | Category |
| `Pass,Fail` | Pass, Fail | Category |

EasyQC works out the “Type” from the options and shows it at the right. If all options are numbers, the item is a **number** and can be compared and averaged. Otherwise it is a **category**, and you can only ask whether it is one of the options. The type matters when you create a column from ratings ([section 4.7](04-lists.md#47-new-columns)).

Every row begins with “Not rated”, which clears the score. The items are stored in their order as `score1`, `score2` and so on, so **do not change the order of rating items once you have rated some**; add new ones at the end. An item can have up to 1000 options. Mistakes such as `5-1`, repeated or empty options are reported with their row when you save.

If a module has only one rating item, you can rate with the number keys.

### Tags and notes

Tags are checkboxes, and an item can have several. They suit questions of the kind “is this present?”: `Needs review`, `Motion`, `Ghosting`. Rating items, options and tags are written to the rating files and the results. New modules start with English ones, and English is advisable for your own as well. The note is free text for the reason and the place of a problem, such as “part of the left temporal lobe is missing, coronal slices 45–60”. Every module has the note field; there is nothing to set.

### Rating criteria

EasyQC does not prescribe criteria, but the reliability of your results depends on them. The five rating items of ISYB share one scale from 0 to 3, and each score is described for each item:

| Rating item | 0 complete failure | 1 severe flaw | 2 slight flaw | 3 no visible flaw |
|---|---|---|---|---|
| Head motion `headmotion` | tissue borders cannot be recognized | clear ringing or blurring, some borders unclear | slight ringing, borders clear | no ringing or blurring |
| Skull stripping `skullstrip` | most of the brain is missing, or the skull is mostly still there | cortex clearly missing, or remaining tissue affects the pial surface | a little tissue outside the brain remains, cortex not affected | the mask follows the border of the brain |
| Surface reconstruction `fsrecon` | surfaces missing or far from the tissue borders over large areas | clear deviations in several places | small deviations in a few places | the surfaces follow the tissue borders |
| Registration `coregistrationHCP` | completely displaced | clearly shifted, or badly displaced in places | slightly shifted in places | matches the borders of the functional image |
| Connectivity map `quality` | no network visible | the network is barely visible; scattered patches or widespread positive correlation | the network is recognizable but broken in places | the network is clear and continuous |

A shared scale lets you use one cut-off for all items: 2 or higher passes ([section 10.8](10-worked-example.md#108-get-the-inclusion-list)). This is only an example. Your criteria depend on the purpose of the study and on the sample.

To set your own criteria, we suggest that you:

1. write down what each score looks like, if possible with one or two typical pictures per score, and keep this with the module;
2. use few options; if you cannot tell a 6 from a 7, merge them;
3. let the raters rate the same small batch first, for example 20 items, compare the results, discuss the differences and then correct the criteria;
4. leave the criteria alone once you have started. If they have to change, make a new module instead of continuing;
5. use scores to sort and filter, and write the reasons into tags and notes.

You can keep the criteria anywhere. In the work journal they travel with the project ([section 9.4](09-mechanisms.md#94-the-work-journal-what-was-done-and-how)).

## 5.5 How to write a command

Choose “Debug” in a command group and write the command in the debug window.

### Placeholders

`${name}`, `{name}` and `$name` mean the same. For every item they are replaced by:

- the value of that column in the list for this item;
- the value of a column brought over by “Result associations”;
- the value of a constant, after the constants have been worked out ([section 3.4](03-projects-constants.md#34-constants));
- the folder of this project, for `project_dir`.

```text
freeview -v ${subjects_dir}/${sub}/mri/orig/001.mgz
```

Names that are none of these stay as they are, such as `$HOME` in a shell. Column names with dots, spaces or hyphens cannot be placeholders. If a letter follows directly, use the form with braces: `${sub}_T1`. In MATLAB and R scripts only `${name}` counts outside quotes ([section 5.6](#56-four-ways-to-run)).

### Quotes and spaces

**If a path may contain spaces, put double quotes around the whole path:**

```text
freeview -v "${subjects_dir}/${sub}/mri/orig/001.mgz"
```

Without them, `/data/my study/…` would be split into two arguments.

### Values of the list are only data

Lists often come from other people or from file names, and their values may contain special characters. In Shell mode, characters such as `;`, `|`, `&`, `$`, quotes and brackets in a value are escaped automatically. `T1 (1).nii.gz` and `it's.nii.gz` open normally, and commands hidden in a value are not executed. Quotes and backslashes in Python scripts are treated the same way. Spaces and wildcards keep their meaning, so a cell can hold several options or a pattern such as `run-*.nii.gz`; use double quotes to keep a value in one piece.

Constants are set by the person who writes the command and are inserted as they are. They can hold several options or a whole piece of code that sets up the environment ([section 5.7](#57-how-programs-are-found-and-how-they-get-their-environment)).

### Empty values

If a column used by the command is empty for an item, the command does not run, and the QC window names the empty column. You can still rate the item.

## 5.6 Four ways to run

| Execution mode | What you write | Good for |
|---|---|---|
| **Shell** (default on Linux and macOS); on Windows it is called **Batch (cmd)** | The whole text goes to the shell of the system, as if you typed it in a terminal | most cases. You can use `&&`, pipes and `$(…)`, or create a file first and then open it |
| **Direct** (default on Windows) | One command: a program and its arguments | opening one program whose arguments contain characters such as `$`, `*` or `&` that no shell should interpret |
| **Temporary script** | Choose “Temporary script” and a language, enter the program that runs it, and write only Python, MATLAB or R code | programs controlled by scripts, such as MRIcroGL; your own plots |
| **Several command groups** | “Add command group” | opening several programs for one item |

**Shell** uses `/bin/sh` on Linux and macOS. On Windows it is “Batch (cmd)”, described [below](#writing-commands-on-windows). Break long commands into lines with `\` so that they are easier to read:

```bash
freeview --layout 4 --viewsize 900 800 \
  -v ${subjects_dir}/${sub}/mri/orig/001.mgz:grayscale=0,3500 \
  -f ${subjects_dir}/${sub}/surf/lh.pial:edgecolor=red
```

**Commands that depend on each other must be in the same Shell group**, joined by `&&`; the next one runs only if the previous one succeeded:

```bash
create a file && open it
```

**Direct** splits the text at spaces into a program and its arguments, keeps quoted parts together, and starts the program. `|`, `>` and `&&` have no special meaning here, and EasyQC reminds you of this when you save the module.

```text
wb_view "${hcp_dir}/${sub}/MNINonLinear/T1w.nii.gz"
```

**Temporary script**: the code is written to a temporary file, the program runs it, and the file is deleted when the program ends. To open an image with MRIcroGL, choose Python as the language, enter `${mricrogl_dir}` under “Run with”, and write:

```python
import gl
gl.loadimage("${subjects_dir}/${sub}/mri/orig/001.mgz")
```

| Language | Program | What really runs | When it ends |
|---|---|---|---|
| Python | `${mricrogl_dir}`, `python3` and so on | `program temporary_file.py` | The program decides. For plots with matplotlib, end with `plt.show()` |
| MATLAB | `matlab` or its full path | `matlab -nodesktop -r "…"`, which runs the temporary file | When all figure windows are closed |
| R | `Rscript` or its full path | `Rscript temporary_file.R` | When all graphics windows are closed |

- **Placeholders are safest inside quotes**: `"{sub}"`, `'{sub}'`. Quotes and backslashes in the value are then written by the rules of the language.
- MATLAB and R use `{}` and `$` themselves, so **outside quotes only `${name}` counts**: `c{k}` and `df$age` are not touched. Outside quotes, a number is inserted as a number, and anything else, including identifiers such as `001`, gets quotes. Comments are left alone.
- If the script fails, the program ends at once, and “Run output” shows the reason.
- MATLAB takes some ten seconds or longer to start, and it starts again for every item. With many items another program is faster. Without MATLAB you can enter `octave`, which runs most of the same code.
- Open MATLAB and R windows are closed by EasyQC when you go to the next item, like those of other programs.

**The modes do not disturb each other.** Every command group has its own, and the groups of one module can differ. A temporary script always starts the program directly, without a shell, so `;`, `&`, `|` and `$` in the code are never interpreted by a shell. When you switch in the debug window, the command and the script are both kept, and a script never runs as a shell command.

> Before, such a script began with the line `SCRIPT program` in the command field. Old modules need no change: they open as “Temporary script”, and pasted text of the old form is split automatically. Version 1.4.1 can run temporary scripts in Python but does not know those in MATLAB and R.

**Several command groups** all start in their order and do not wait for each other. Each has its own execution mode. In the module `anatprep` of ISYB, the first group uses MRIcroGL and the second one Freeview ([section 6.4](06-viewers.md#64-two-programs-for-one-item)).

A module may have no command group at all, if nothing has to be opened and you only want to record ratings.

Commands run with your permissions, and EasyQC does not limit what they do. After importing a module of someone else, read its commands in the debug window before you run them.

### Writing commands on Windows

EasyQC does one thing: it replaces `${name}` with the value and makes sure that the value arrives unchanged. It does not change any other text. So **follow the rules of the place where you write**, as you normally do on Windows:

| Where you write | Whose rules |
|---|---|
| Direct (default on Windows) | One command: a program and its arguments, with double quotes around anything that has spaces |
| Batch (cmd), called “Shell” on the other systems | A batch file (`.bat`) run by `cmd.exe`; several lines are fine |
| Temporary script | The language you chose: Python, MATLAB or R |

**`/` or `\` in paths?** Windows accepts both when it opens a file, so `D:/data/anat` works in every language, as on Linux and macOS. Whether you can write `\` depends on how the language reads `\` inside quotes:

| | `D:/data/anat` | `D:\data\anat` |
|---|---|---|
| Python, including scripts for MRIcroGL | works | put `r` before the quotes: `r"D:\data\anat"` |
| R | works | write `r"(D:\data\anat)"` (R 4.0 or later) |
| MATLAB | works | works |
| Direct | works, except for a few programs | works |
| Batch (cmd) | works for viewers, but not for built-in commands such as `dir` and `copy`, which read `/` as an option | works |

If you write `"D:\data\anat"` in Python or R without the `r`, you get a different path. Inside ordinary quotes `\` begins a special character: `\a` is a bell, `\f`, `\n`, `\r` and `\t` are a form feed, a new line, a return and a tab. The program then cannot find the file. This is a rule of the language and is the same in every editor.

To open an image with MRIcroGL, both of these are right. The value of `${data_dir}` can stay `D:\ISYB`:

```python
gl.loadimage(r"${data_dir}\sub-${sub}\anat\T1.nii.gz")
gl.loadimage("${data_dir}/sub-${sub}/anat/T1.nii.gz")
```

For a module that is used on several systems, write paths with `/` and choose “Direct” or “Temporary script”; these two are written the same way on all three systems.

Batch (cmd) is written like a `.bat` file:

```bat
set "OMP_NUM_THREADS=4"
"${wb_view}" -no-recent-files-dialog ^
  "${surf_left}" "${surf_right}"
```

- To continue a long command on the next line, end the line with `^`. In Direct mode use `\`, as on the other systems.
- Use double quotes only; single quotes do nothing. Paths of programs often contain spaces and need quotes too: `"${mricrogl_dir}" "${t1}"`. The field “Run with” of a temporary script does not need them.
- Write variables as `%USERPROFILE%`, a plain percent sign as `%%`, and loops as `for %%i`. You do not have to care about `%` in values of the list.
- Use `explorer "${bids_dir}\${relative_parent}"` to open a folder or a web page.
- The program that runs Python is called `python`, not `python3`.

On Windows, MRIcroGL does not pass the errors of a script to EasyQC, so “Run output” stays empty. If the image does not appear, look at the script panel of MRIcroGL, which says which file it could not open.

## 5.7 How programs are found and how they get their environment

“It works in the terminal but fails in EasyQC” is almost always explained in this section.

### A program needs two things

| It needs | Which comes from | Without it |
|---|---|---|
| to be found | the full path in the command, or a folder in `PATH` | `No such file or directory: 'freeview'`, exit code 127 |
| to find its own libraries, settings and data | some programs look where they are installed, others need environment variables | it ends right after starting and reports a missing file |

This is what the programs need:

| Program | Is the full path enough? | What else |
|---|---|---|
| MRIcroGL, wb_view, wb_command, ITK-SNAP, mrview, Surf Ice, DSI Studio | yes | mrview needs `HOME` on Windows ([common problems](12-faq.md)) |
| FSLeyes, Python programs in a conda environment | yes | — |
| **Freeview** | **no** | `FREESURFER_HOME`, and `$FREESURFER_HOME/bin` in `PATH`. In version 6.0 `freeview` is a script that looks for `freeview.bin` in the same folder |
| The processing tools of FreeSurfer (`mri_convert` and others) | no | `FREESURFER_HOME`, and then `SetUpFreeSurfer.sh` |
| The command-line tools of FSL (`bet`, `slicer` and others) | no | `FSLDIR`, and then `$FSLDIR/etc/fslconf/fsl.sh` |

### EasyQC reads the settings of your terminal

Programs work in a terminal because the terminal runs files such as `~/.bashrc` when it opens. Lines like `export PATH=…`, `export FREESURFER_HOME=…` and `module load …` prepare both things there. A program started from a desktop icon normally gets none of this.

Therefore **EasyQC runs your shell once in the background when it starts, reads the variables it sets, and passes them to every external program it starts later**. A program name that works in your terminal usually works in a command, too.

![The environment page](images/environment.png)

- Your shell decides which file it reads: `~/.bashrc`, `~/.profile` and `~/.bash_profile` for bash, `~/.zshrc` and `~/.zprofile` for zsh; tcsh and fish are supported as well. EasyQC reads both a terminal window and a login. If the two differ, the first one counts on Linux and the second one on macOS. On Windows it reads the environment variables of the system and the user.
- If you start EasyQC from a terminal, the values of that terminal count, for example after you ran `module load` for another version. Only missing ones are added.
- Only external programs use these variables. EasyQC itself is not affected.
- After you change `~/.bashrc`, choose “Read again” under “Settings › Environment”. You do not have to restart.

It cannot read variables without `export`, aliases, shell functions, and variables that you set only in one terminal window.

### Adding more: an environment file and your own code

If you do not want to change `~/.bashrc`, or if only EasyQC should use another version, add it under “Settings › Environment”:

| Order | From | What you enter |
|---|---|---|
| 1 | Automatic | on by default |
| 2 | Environment file | the path of a script that already exists, for example `/opt/lab/env.sh` of your lab |
| 3 | Code | your own `export`, `source` or `module load` lines |

They run in this order, and later ones replace earlier ones. On Linux and macOS you write the code as in `~/.bashrc`:

```bash
export FREESURFER_HOME=/opt/freesurfer
export PATH="$FREESURFER_HOME/bin:$PATH"
module load fsl
```

On Windows you write it as in a batch file, with `call` before another batch file:

```bat
set "PATH=D:\MRIcroGL;%PATH%"
call D:\miniconda3\condabin\conda.bat activate fsleyes
```

Nothing runs or is saved until you choose “Apply”, which then shows at once which variables changed. If the code fails, takes longer than 30 seconds or calls `exit`, it does not take effect, and the previous settings stay. Variables need `export` in front (`set` on Windows). The code is stored on this computer as plain text, so **do not put passwords into it**.

“Show variables…” lists every variable that external programs get, with its value and origin, and has a search. Values of variables whose names look like passwords or keys (`…TOKEN`, `…PASSWORD` and so on) are shown as dots, so that a screenshot does not give them away.

### Which of the four ways to use

| Way | Example | On another computer | When to use it |
|---|---|---|---|
| 1. Write the full path of the program | `${mricrogl_dir}` with the value `/opt/MRIcroGL/MRIcroGL` | change the constant | the program needs no other variables. **The clearest way, recommended** |
| 2. Set up the environment in the command, then run the program | see below | change the constant | Freeview and FSL tools; modules for other people; commands that must be reproducible |
| 3. Write it into `~/.bashrc` | `export PATH=…` | set it up again | your own computer, for convenience |
| 4. Write it under “Settings › Environment” | the same | set it up again | you do not want to touch `~/.bashrc`, or EasyQC should use another version |

Way 2 in Shell mode, with Freeview as the example. The `export` only affects this command:

```bash
export FREESURFER_HOME=/opt/freesurfer && export PATH="$FREESURFER_HOME/bin:$PATH" && freeview -v "${subjects_dir}/${sub}/mri/orig/001.mgz"
```

If several modules need it, store the first part in a constant `fs_env`:

```text
export FREESURFER_HOME=/opt/freesurfer && export PATH="/opt/freesurfer/bin:$PATH"
```

The command becomes `${fs_env} && freeview -v …`, and on another computer you change only this constant.

The processing tools of FSL and FreeSurfer need the setup scripts that come with them:

```bash
export FSLDIR=/usr/local/fsl && . "$FSLDIR/etc/fslconf/fsl.sh" && export PATH="$FSLDIR/share/fsl/bin:$PATH" && slicer "${t1}" -a "/tmp/${easyqcid}.png"

bash -c 'export FREESURFER_HOME=/opt/freesurfer; source "$FREESURFER_HOME/SetUpFreeSurfer.sh"; mri_convert "${t1}" "/tmp/${easyqcid}.mgz"'
```

`/bin/sh` on Ubuntu and Debian does not know `source`. Write `.` instead, or put everything into `bash -c '…'` as in the second line.

**If a variable is set in several places**, this is the order, from strongest to weakest: `export` in the command, the code under “Settings › Environment”, the environment file, the settings read from the terminal (or the values of the terminal from which you started EasyQC).

### Two common misunderstandings

- Shell mode does **not** read `~/.bashrc` again. It gets the variables described above. Aliases and shell functions, including `module` on clusters, are not available in a command. To load another version on a cluster, write `bash -lc 'module load freesurfer && freeview …'`.
- If you run EasyQC from source, its own `.venv` is the first folder in `PATH`. `python` in a command is then the Python of EasyQC. To use another one, write its full path.

[Section 6.10](06-viewers.md#610-conda-environments-and-docker) covers programs in conda environments and Docker containers.

## 5.8 The debug window

Here you write the command, see it with the values filled in and try it. The window can stay beside the main window, and it is also the place to look when something fails during QC.

![The debug window](images/debug.png)

| Area | What it is for |
|---|---|
| Entry | Choose an item to try, from the list of this module or from the whole Master QC list. If you opened the window from the QC window, it follows the item shown there. It stops following when you choose another item here; check “Follow the QC entry” to resume |
| Variables | The columns, associated columns and constants of this item. **Those used by the command come first, in bold.** Empty values are shown as “(blank)” |
| Command | One tab per command group, and below it the execution mode: Shell, Direct or Temporary script (on Windows, Batch (cmd) instead of Shell). The tab “All” is read-only and lists every command that will run during QC |
| Expanded command | Follows what you type: the command with its values. In Direct mode it lists the arguments one by one, so you can see whether a path was split at a space. It also points out names that were not replaced and programs that depend on the environment of this computer |
| Run output | “Run” really runs the command and shows what the program printed, its errors and its exit code |
| Environment… | The variables the program really gets, to find out why something works in the terminal but not here |

If you opened the window from the module page, “Apply and save module” writes the command back and saves the module. If you opened it from the QC window or by a right-click in the list, the button is “Save to module”; it saves only the commands, and an open QC window uses them for the next image.

What expands and runs here gives the same result during QC. Programs opened here are closed together with the window.

## 5.9 Record software versions

The same image can look different in another version of a program or on another operating system. Below each command group, “Software versions (optional)” records the programs of that group with their version and operating system, for example `Freeview 6.0.0 on Ubuntu 22.04.4 LTS`.

The first time, choose “Add, correct or remove…”. Enter the operating system by hand, or choose “Detect” to fill in the one of this computer, or leave it empty. All three fields offer what was used before. EasyQC remembers every version it has seen: those entered here, and those in the modules of projects you opened, for example modules from other people. From then on you can check them in any command group of any project.

If something is wrong, double-click it in the list of this window, correct it and choose “Save changes”. Correcting or removing an entry only affects this list. Commands, modules and ratings keep what they have; to change it there, check another version in the command group.

- The versions are saved and exported with the module. Whoever imports it sees which version you used and on which system.
- **Every rating file contains the command that really ran, the chosen software versions and the version of EasyQC**, so you can look them up after an upgrade ([section 9.6](09-mechanisms.md#96-what-is-in-a-rating-file)).
- You enter the versions yourself; EasyQC does not check them. This is where to find them:

| Program | Command |
|---|---|
| FreeSurfer, Freeview | `cat $FREESURFER_HOME/build-stamp.txt` |
| Connectome Workbench | `wb_command -version` |
| FSLeyes | `fsleyes --version` |
| FSL | `cat $FSLDIR/etc/fslversion` |
| mrview (MRtrix3) | `mrview -version` |
| DSI Studio | `dsi_studio --version` |
| MRIcroGL, Surf Ice | “Help › About” in the program, or `print(gl.version())` in a script |
| ITK-SNAP | “Help › About” in the program |

For someone else, or for yourself in half a year, to see the same picture:

- use full paths that contain the version, or a container image with a fixed tag (`nipreps/mriqc:24.0.2`, not `latest`);
- write every display setting that affects your judgement into the command, such as contrast, color, opacity and layout, and do not rely on what the program remembers;
- if the command uses other files, such as a scene, give them away together with the module;
- do not change versions in the middle of a QC task. If you have to, the work journal records the old and the new version; add a comment to that entry and give the reason.

## 5.10 Save and reuse

| Button | What it does |
|---|---|
| Save module (Ctrl+S) | Saves everything in the editor. If something is wrong, it says what, and your input stays |
| Save as new module | Creates a new module from what is in the editor; the original does not change. The fastest way to a check that is almost the same |
| Discard changes | Returns to the last saved state |
| Save as template | Puts the module into “Settings › QC module templates”; every project on this computer can then use “Add from template” |

If something is not saved, EasyQC asks before you go to another module, create a new one, start QC or close the program: save, don’t save or keep editing. If you choose “Save” and saving fails, you stay on the module and see the reason. Before you change projects, save or discard the changes.

To give a module to someone, choose “Export module”. The JSON file contains the filter, rating items, tags, commands and software versions, **but no constants**. After importing it, the other person creates the constants used by the commands, checks that the list has the columns used by the commands and the filter, and tries one item in the debug window.

## 5.11 Close the previous item

With “Close viewers managed by EasyQC before relaunching” checked, the programs of the previous item are closed before the next one opens, so that only the current item is on the screen. Clear the box to compare several items side by side.

EasyQC can only close programs that it **started directly**. Commands such as `open`, `xdg-open` and `open -a MRIcroGL` hand the file to another program and end; close those windows yourself. On macOS you avoid this by writing the program inside the `.app`:

```text
/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL "${t1}"
```

A program may be saving its settings when you go on. EasyQC first asks it to end and forces it only if it does not respond.
