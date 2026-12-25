# 3 Projects and constants

## 3.1 What a project is

A project holds everything about one QC task: the list, the constants, the modules, the ratings and the work journal. On disk it is a folder named `easyqc_<project name>`:

```text
easyqc_ISYB/
├── settings_ISYB.json                settings: constants, module order, result associations, columns added to the results, code templates of this project
├── modules/                          one JSON file per module
├── Table/
│   ├── easyqc_all.csv                the Master QC list
│   └── easyqc_all.csv.types.json     the types of its columns, so that 001 is still text next time
├── RatingFiles/<module>/<rater>/*.json   one file per rating
└── journal.json                      the work journal
```

One dataset usually needs one project. Structural images, functional images and the stages of a pipeline become separate modules in it, not separate projects.

On the page “Project management”, the registered projects are on the left. The right side describes the selected project: its name, location and status, and the numbers of items, modules, constants and ratings. The table below shows how far each module is; **double-click a row to go to the settings of that module**. “Rated / items” counts the ratings of the module's current rater. If the module has no rater, an item counts as rated once anyone has rated it.

![The project page](images/project.png)

## 3.2 Create, open and import

| Action | What it does |
|---|---|
| New project (Ctrl+N) | You enter a name and choose a parent folder; EasyQC creates `easyqc_<project name>` there and opens it. Names may contain English letters, digits, underscores, dots and hyphens. The new folder must be empty |
| Open project (Ctrl+L) | Double-click a project, or select it and choose “Open project” |
| Import project (Ctrl+I) | Registers a project that is already on disk, for example one from a colleague or from another computer. Select the folder `easyqc_<project name>` |
| Refresh (Ctrl+R) | Reads the current project from disk again, after another program or computer changed its files |
| Open folder | Opens the project folder in the file manager |
| Unregister (Ctrl+Shift+Delete) | Only removes the project from this list. Its files stay on disk and can be imported again. To delete a project for good, unregister it and then delete the folder yourself |

EasyQC opens the last project when it starts. When you open another project, editing windows that belong to the previous one close; you are asked first if something is not saved.

An import checks all project files. If something is wrong, EasyQC says what, and the project that is open stays as it is.

## 3.3 Clone a project

Use “Clone project…” (the button, or a right-click in the list) to start on new data with the same modules and constants, or to try a change on a copy. The original does not change.

| Option | Meaning | Default |
|---|---|---|
| Project name, Location | Name and parent folder of the new project | — |
| Project constants | The constants to take along. You can change their values here, for example to the paths of the new data | all |
| QC modules | The modules to take along, with or without their rater and their list filter | all, with both |
| Also copy the ratings of the selected modules | Copies the rating files as well | off |
| Master QC list | Do not copy, copy the columns only (0 rows), or copy everything | copy everything |
| Other tables, other project settings | Other tables in the project; settings such as result associations | settings on |
| Open the new project when done | — | on |

The lower part of the window keeps checking the plan. It reports, for example, that the path in a constant does not exist on this computer, that a filter uses a column the new list does not have, or that the disk is too full. You cannot clone while there are errors.

If a module filter or a result association uses columns that the new list does not have, for example because you did not copy the list, the new project still opens. Those rules rest, and a message names the missing columns. They work again once you import a list with these columns.

## 3.4 Constants

A constant is a value that all items share. Data folders and paths of programs are the most common ones. **Write `${constant_name}` in a command or in code, and EasyQC replaces it with the value when it runs.**

![The constants page](images/constants.png)

A path usually has two parts: what is the same for all items goes into a constant, what differs comes from a column of the list. This is how ISYB opens a T1 image:

```text
${subjects_dir}/${sub}/mri/orig/001.mgz
└─ constant ──┘ └column┘
```

For `001_anat01` this becomes `/data/ISYB/SUBJECTS_DIR/001/mri/orig/001.mgz`. For `002_anat01` only the subject folder changes to `002`. When the data moves, you change the constant and leave the modules alone.

The main constants of ISYB:

| Constant | Value | Used by |
|---|---|---|
| `data_dir` | `{project_dir}/..` | the data folders below |
| `bids_dir` | `{data_dir}/BIDS` | building the list from the raw data, opening raw images |
| `subjects_dir` | `{data_dir}/SUBJECTS_DIR` | masks and surfaces in Freeview |
| `hcp_dir` | `{data_dir}/HCP_DIR` | the two wb_view modules |
| `mricrogl_dir` | `/opt/MRIcroGL/MRIcroGL` | the full path of the program, which starts without any environment variable |
| `TEMPLATE_SCENE`, `TEMPLATE_SFC` | `{hcp_dir}/001/MNINonLinear/Results/rest/template.scene` and similar | the scene templates of wb_view ([section 6.5](06-viewers.md#65-connectome-workbench-wb_view)) |

### Constants inside constants

When several paths begin the same way, make that beginning a constant and build the others on it. In ISYB all data paths come from `data_dir`:

| What you write | Actual value |
|---|---|
| `data_dir` = `{project_dir}/..` | `/data/ISYB` |
| `subjects_dir` = `{data_dir}/SUBJECTS_DIR` | `/data/ISYB/SUBJECTS_DIR` |

`{project_dir}` is built into EasyQC and stands for **the folder of this project**, here `/data/ISYB/easyqc_ISYB`; `..` is the folder above it. If the data and the project are kept together and written this way, you can move the whole folder or give it to someone else without changing a path.

The replacement has two steps, always in this order:

1. EasyQC works out the actual value of every constant. It finds the order itself, over any number of levels; it does not matter which one stands first.
2. It then puts the constants and the columns of the list into the command.

Commands, the debug window, list code and the Python code for new columns therefore all use the actual values, and a rating file records the command that really ran. The page shows both: “Value” is what you wrote, “Actual value” is the result.

- `{data_dir}`, `${data_dir}` and `$data_dir` all work. Names that are not constants stay as they are, such as `$HOME`.
- Mistakes are marked in orange under “Actual value”: a constant that does not exist, a column of the list, or a constant that is empty. This is only a hint, and you can still save. System variables such as `$HOME` are not mistakes.
- Constants that run in a circle cannot be saved, for example when `a` uses `b` and `b` uses `a`. The page names them.
- A constant cannot use a column of the list, because that value differs between items. In the same way, `{…}` inside the list is never replaced; it is only data.
- When you rename a constant, the other constants that use it follow. **Change the name in the commands of your modules yourself.** Before you delete a constant that other constants use, EasyQC warns you.

### Add and change

Fill in “Constant name” and “Value” and choose “Add constant”. Double-click a row, or choose “Edit”, to change the name or the value. “Delete” asks first. The search box finds names and values.

To use a name or path elsewhere, click its cell and press Ctrl+C, or right-click and choose “Copy”. This works for “Actual value” too and gives you the complete path. Drag, or hold Ctrl, to select several cells.

To change the order, drag a row by the number at its left edge; it is saved when you let go. The order only affects this table and the menu “Insert constant”, not the values, because EasyQC works out the order of constants that use each other. You cannot drag while a search is active; clear the search box first.

- Names use English letters, digits and underscores and do not start with a digit.
- A constant cannot be called `project_dir`, and it cannot have the name of another constant or of a column. `${name}` in a command looks in both places, so equal names would be ambiguous.

After a change, images opened from then on use the new value. Ratings that are already saved keep the command that ran at the time.

### Constant templates

The paths of programs on your computer are often needed in every project. Choose “Save as template” in a row, or add them under “Settings › Constant templates”. In another project choose “Add from template” to copy one; you can change its name and value on the way. The copy and the template do not affect each other.

List code ([section 4.3](04-lists.md#43-build-the-list-with-code)) and the Python code for new columns ([section 4.8](04-lists.md#48-python-for-new-columns)) can use constants too, as `const["subjects_dir"]`.

## 3.5 Several people in one project

The project folder can be on a shared drive, and several people can have it open:

- Everyone uses their own rater name. The rating files are kept apart and do not affect each other. If two people save at the same moment, one save waits, usually for less than a second.
- Two people should not rate the same module under one rater name, because there is only one rating file per item. If it happens, EasyQC notices that the file was changed elsewhere and asks which version to keep ([section 7.3](07-run-qc.md#73-how-ratings-are-saved)).
- Press Ctrl+R to see new ratings of others and changes to the list.
- If two people change the list or the settings at the same time, the second one gets a message and nothing is changed. Read the project again and repeat the change.
- If the people have different accounts on the system, put the accounts into one group and give the group write access to the folder, for example with `chmod -R g+rw easyqc_<project name>`.

[Section 7.7](07-run-qc.md#77-several-raters) explains how to divide the ratings among several people.

## 3.6 Back up, move and share

**Back up**: copy the whole project folder.

**Move to another computer, or give the project to someone:**

1. Copy the project folder. Copy the images separately; they are not in the project.
2. On the new computer choose “Import project”.
3. Correct the paths on the page “Constants”. This is not needed if you copied the data together with the project and the paths start from `{project_dir}` ([section 3.4](#34-constants)).
4. Check that the programs used by the modules are installed there. In the debug window of a module you can select an item, look at “Expanded command” and choose “Run”.

To share only how you check something, you do not need the whole project: export the module ([section 5.10](05-modules.md#510-save-and-reuse)).
