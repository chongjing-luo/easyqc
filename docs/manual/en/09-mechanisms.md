# 9 Other mechanisms

The previous chapters follow the order of the work. This one collects what accompanies all of it: windows, settings, logs, files and safety.

## 9.1 Interface and windows

**The navigation** can be folded into a strip of icons to make room for tables. The name of the project stands below “Project management”.

**The documentation** opens with “Documentation” at the bottom left of the navigation or with F1. It is the manual you are reading. It has its own window, which can stay beside the main window while you work. The contents are at the left: click a title to open it, click the small arrow in front of a title to unfold it. The button beside the search box unfolds or folds all chapters, and the button at the top left of the page hides the contents. The place you are reading is highlighted. The search box (Ctrl+F) searches everything; separate several words with spaces. “Report a problem or idea” at the bottom left opens the Issues page on GitHub.

**Move a page into its own window**: rest the pointer on an entry of the navigation, and a small button appears at its right end. It moves the page into a separate window, for example to keep the Master QC list on a second screen. Close that window, and the page returns to the main window. EasyQC remembers the size and position of the windows.

**Editing windows do not block the main window.** While windows such as New column, Filter or Debug are open, you can still use the main window, for example to look up a column name. Only confirmations and file dialogs have to be dealt with first.

**Tooltips**: rest the pointer on a field, a button or an option to see what it does, with examples. In a drop-down list, every entry has its own explanation.

**Appearance and text**: EasyQC has the same light appearance on all systems and does not follow the dark mode of the system. The size of the text follows the system font and is at least 13 pixels. Change the language under “Settings › Language”; it takes effect at once. What you enter yourself, such as rating items, tags and column names, is never translated.

## 9.2 Settings: for all projects on this computer

“Settings” is at the bottom left of the navigation.

| Tab | Content |
|---|---|
| Constant templates | Constants that every project needs, such as paths of programs. “Add from template” copies them into a project |
| QC module templates | Reusable modules, edited like the modules of a project. There are no items here, so you can check a command but not run it |
| Function library | The functions available in formulas, see [section 9.3](#93-function-library-your-own-functions-in-formulas) |
| List code, Column code | Code templates saved for “All projects”: view, rename, edit the note, delete |
| QC window | Whether images open by themselves at the start; whether “Execute command only” first closes what was opened before |
| Environment | The variables that external programs get, see [section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment) |
| Language | Chinese or English |

A template that was copied into a project and the original do not affect each other. All of this is stored in the data folder of EasyQC ([section 11.6](11-install.md#116-upgrade-data-folder-and-uninstall)), not in the project folder:

| Content | File |
|---|---|
| Registered projects | `projects.json` |
| Constant templates | `constant_templates.json` |
| Module templates | `modules/` |
| Your own functions and notes | `custom_functions.json` |
| List code, column code | `list_generators.json`, `column_code.json` |
| Software versions used before | `software_versions.json` |

Copy these files along when you move to another computer.

## 9.3 Function library: your own functions in formulas

Formulas have 41 built-in functions ([chapter 13](13-formula.md)). If you need more, choose “New function” under “Settings › Function library” and write one in Python. It then works in the formulas of all projects like a built-in one:

```python
def TONUMBER(text):
    """Turn "0.35mm" into 0.35"""
    m = re.search(r"-?\d+(\.\d+)?", text)
    if m is None:
        raise ValueError("no number")
    return float(m.group())
```

- The name begins with a capital letter and is the same as the one after `def`. `re`, `math`, `np` and `pd` are ready to use.
- **Per row** (default): the function is called once per row, and an error affects only that row. **Whole-column function**: it receives the whole column at once, for ranks within groups, z-scores and other results that depend on other rows.
- “Try” runs it on a few values before you save it. “New function” offers three examples to start from.
- You can add notes to built-in functions, for example “identifiers in our group look like 001_rest01” to `SPLITPART`. The formula editor shows them.
- The menu “More” exports and imports functions for other computers.

## 9.4 The work journal: what was done, and how

Choose “Work journal” at the bottom left of the navigation. When you write the methods of a paper, you can look up here where the list came from, who was filtered out, which formula made a column and when a module was changed.

![The work journal](images/journal.png)

**Automatic entries** are written after you create or clone a project, import a list, add or delete columns, delete rows, change constants or modules, assign raters, change result associations, or export. They hold the time, the recorder, the version of EasyQC and **enough detail to repeat the step**: the complete code, formulas, filter conditions, numbers of rows, and old and new values. If you change `-zoom 1.3` to `-zoom 1.5` in Freeview, for example, the entry has the complete command with the changed line marked in red and green, as in the picture.

Automatic entries are always in English, which suits the supplement of a paper. They cannot be changed or deleted, so that you can rely on them. Single ratings are not recorded here; they are in the rating history of their own files ([section 7.3](07-run-qc.md#73-how-ratings-are-saved)).

**Comments**: an automatic entry says what was done, and you add why. Select it and choose “Add comment”, for example “easier to see when magnified; rated items need no second look”. You can edit and delete comments; the entry itself stays as it is.

**Written entries**: choose “New entry”. The types are Note, Data issue, Meeting notes and Change; the last three come with an outline in English, and you can write in any language. Link an entry to items and modules; Ctrl+J in the QC window links the current item. Rating criteria and conclusions of discussions belong here.

**Find and export**: search by text, type or `easyqcid`. “Export” saves the entries that are listed as Markdown or JSON.

“Recorder” at the top is the name written into the entries. If it is empty, the login name of the system is used.

## 9.5 Project files

A project consists of ordinary CSV and JSON files that any program can read. There is no database and no network access.

| File | Content |
|---|---|
| `settings_<project name>.json` | constants, the order of the modules, code templates of this project, result associations, columns added to the results |
| `modules/*.json` | one file per module, ready for “Import module” in another project |
| `Table/easyqc_all.csv`, `.types.json` | the list and the types of its columns; **keep both together** |
| `Table/result_columns.csv`, `.types.json` | the values of Python columns in the results, from their last run; exists only if there are such columns, and running them again brings it back |
| `RatingFiles/<module>/<rater>/*.json` | ratings, one file each |
| `journal.json` | the work journal |

To change the list elsewhere, save a copy, edit it and bring it back through “QC list import”. A project whose `easyqc_all.csv` was changed directly still opens, but the work journal has no record of the change.

### When files were deleted or moved

A project still opens when some of its files are gone, and the page “Project management” says which file is missing. If you have a backup, put it back first and choose “Refresh project”.

| What is gone | What EasyQC does |
|---|---|
| `settings_<project name>.json` | The list, the modules and the ratings work as before. While EasyQC is open, the constants and other settings are still in memory and are written again the next time you save a setting; after it was closed, you have to set them again |
| Files in `modules`, or the whole folder | The settings file keeps a copy, and EasyQC asks whether to restore it. With “No” the module is taken off the project, and its settings go into the work journal |
| `Table` or the list file | The list is empty. Import it again, and the ratings with the same `easyqcid` match again |
| Files in `RatingFiles` | These items count as not rated. EasyQC has no other copy |
| `journal.json` | The journal starts again from now |
| Image files | The list and the ratings stay as they are. When you open the item, EasyQC says that the file was not found ([section 7.6](07-run-qc.md#76-when-a-command-fails)) |
| Both the settings file and `modules` | The project is not opened and nothing is written into the folder. Most often a disk is not connected |

When you delete files while EasyQC is open, choose “Refresh project” to read them again; until then you may still see what was read before. The same holds for a viewer that is already open: it goes on showing the image after the file was deleted, and only opening the item again shows that the file is gone.

## 9.6 What is in a rating file

The main content of `RatingFiles/anatprep/rater1/anatprep-rater1-001_anat01.json`:

```json
{
    "name": "anatprep",
    "rater": "rater1",
    "easyqcid": "001_anat01",
    "scores": {
        "1": {"label": "headmotion", "num": "0,1,2,3", "value": "3"},
        "3": {"label": "fsrecon",    "num": "0,1,2,3", "value": "3"}
    },
    "tags": {"1": {"label": "needreview", "value": true}},
    "notes": "Pial surface slightly too wide at the left temporal pole",
    "time": "2026-12-23 10:04:15",
    "code_exe": {"0": "SCRIPT /opt/MRIcroGL/MRIcroGL …", "1": "freeview -layout 4 -viewport axial …"},
    "viewer_record": {
        "time": "2026-12-23 10:03:52",
        "software": [{"name": "MRIcroGL", "version": "1.2.0"}, {"name": "Freeview", "version": "6.0.0"}]
    },
    "easyqc_version": "1.4.0",
    "schema_version": 3,
    "history": [
        {
            "id": "5f0c2a9e",
            "enter": "2026-12-23 10:03:52",
            "leave": "2026-12-23 10:05:10",
            "saves": [
                {
                    "time": "2026-12-23 10:04:15",
                    "changes": [
                        {"field": "scores.3", "label": "fsrecon", "from": "2", "to": "3"},
                        {"field": "notes", "from": "", "to": "Pial surface slightly too wide at the left temporal pole"}
                    ],
                    "before": {"time": "2026-12-20 09:12:40", "code_exe": {"0": "SCRIPT …", "1": "freeview …"}}
                }
            ]
        }
    ]
}
```

| Field | Content |
|---|---|
| `scores`, `tags`, `notes`, `time` | scores, tags, the note and the time of saving (local time) |
| `code`, `interper`, `qc_filter`, `control` and others | the settings of the module at that time. With them the rating can be opened as it was, even if the module was changed or deleted |
| `code_exe` | the commands that **really ran** for this rating. Empty if no image was opened |
| `viewer_record` | when the images were opened, and the chosen software versions and operating system; `failed` holds commands that failed at the start, with their exit code |
| `easyqc_version` | the version of EasyQC used for the rating |
| `history` | the rating history, one entry per visit, in the order of writing |

An entry of `history` contains:

| Field | Content |
|---|---|
| `enter`, `leave` | the times of entering and leaving. Without `leave`, EasyQC ended unexpectedly after the save, or the item is still open |
| `saves` | every save during this visit. Without it, you only looked |
| `saves` › `changes` | the rating items, tags or notes that changed; `from` is the old value, `to` the new one, and `null` means not rated |
| `saves` › `before` | the replaced version: when it was saved and, if a score or tag changed, its `code_exe`, `viewer_record` and `easyqc_version` |

If only the note changes, `code_exe`, `viewer_record` and `easyqc_version` stay the same, because they describe the conditions under which the scores were given. Files of earlier versions may have no `viewer_record`, `easyqc_version` or `history`; they are read as usual.

The history is not part of the results table and is not exported with it. To compute rating times, take them from the rating files with Python:

```python
import json
from pathlib import Path
import pandas as pd

rows = []
for path in Path("easyqc_ISYB/RatingFiles").glob("*/*/*.json"):
    rating = json.loads(path.read_text(encoding="utf-8"))
    for visit in rating.get("history", []):
        rows.append({
            "module": rating["name"], "rater": rating["rater"], "easyqcid": rating["easyqcid"],
            "enter": visit.get("enter"), "leave": visit.get("leave"),
            "saved": len(visit.get("saves", [])),
        })
visits = pd.DataFrame(rows)
visits["seconds"] = (pd.to_datetime(visits["leave"]) - pd.to_datetime(visits["enter"])).dt.total_seconds()
print(visits[visits["saved"] > 0].groupby(["module", "rater"])["seconds"].median())
```

When you give rating files to someone, the history goes with them, including earlier notes and the times of rating.

## 9.7 How files are written safely

- **Completely or not at all.** EasyQC writes a temporary file first and replaces the original only when it is complete. After a power failure or crash the original is intact, and at most the last save is lost.
- **Check first, then act.** When you import, write a list or clone a project, nothing changes if a single check fails.
- **Stop if someone else changed the file.** Before it writes a list or settings, EasyQC checks whether another program changed the file since it was read. If so, it asks you to read it again (Ctrl+R) and does not overwrite the other change. Steps that only add something read the file again by themselves and then go on.
- **Ratings have a write lock.** If two EasyQC windows save at the same time, one waits. After more than 3 seconds it reports an error; save again.
- **Ratings are never overwritten silently**, see [section 7.3](07-run-qc.md#73-how-ratings-are-saved). Right before the file is replaced it is checked once more, and if it is no longer what was read, EasyQC stops.
- **The rating history does not get in the way of rating.** If the times of a visit cannot be written, for example because the disk is full or the file is in use, you go on rating; a line at the bottom of the window gives the reason, and EasyQC tries again when you leave the item or close the window. If part of a history is damaged, the rating can still be read and changed, and the unreadable part is kept as it is.
- **Everyone should use the same version.** EasyQC 1.4.0 and earlier do not know the rating history. If one of them saves an item again, the history of that item is lost; the rating itself is not affected. They also cannot open a project with a result association that is switched off.
- **Deleting never includes ratings.** Deleting rows, columns or modules leaves the rating files alone.

## 9.8 Commands and code

EasyQC runs the commands of modules, list code, column code and your own functions with your permissions and does not limit what they can do. Therefore:

- **Look at modules, code templates and functions of other people before you use them.** The debug window shows the complete command.
- **Opening a project runs none of its code.** Python columns in the results run only when you choose “Run again”; “Manage added columns” shows their code.
- **A list from someone else cannot carry commands.** Its values are treated only as data when they are put into a command ([section 5.5](05-modules.md#55-how-to-write-a-command)).
- The code for the environment in the settings is stored as plain text, so do not write passwords into it. Values that look like passwords are hidden when you view the variables.
- EasyQC itself does not use the network and uploads nothing. Whether the programs in your commands do is up to them.

## 9.9 Logs, size and speed

EasyQC writes a log of its own (kept for 30 days) and logs of the output of external programs (kept for 14 days) into the log folder that the system gives to every user. Attach them when you report a problem:

| System | Place |
|---|---|
| Linux | `~/.local/state/EasyQC/log/` |
| Windows | usually `%LOCALAPPDATA%\EasyQC\Logs\` |
| macOS | `~/Library/Logs/EasyQC/` |

The environment variable `EASYQC_LOG_DIR` sets another place.

After a rating is saved, the results are updated in the background. Only rating files that changed are read again, so you can go on rating. In a test with simulated data on a cloud computer with two cores (10,000 items, 24,000 ratings), a project opened in about 7 seconds, and after saving a rating the interface paused for about half a second at most.
