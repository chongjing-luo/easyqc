# 7 Rating

## 7.1 Start

| From | How | Opens |
|---|---|---|
| QC modules | “Start QC” in the row of a module | the first item of the queue the first time, later the item where you stopped |
| Master QC list, QC results | Right-click a row, “Open QC page” or “Open QC page and execute command” | that item |
| Command line | `easyqc project module rater easyqcid` ([section 11.4](11-install.md#114-start)) | the item you name |

At the start, EasyQC builds the queue from the current list with the filter and order of the module ([section 5.3](05-modules.md#53-which-items-to-check)) and opens the images of the current item. If you do not want images to open by themselves, clear “Open the current item's viewer when QC starts” under “Settings › QC window”; they then open when you double-click an item in the queue.

If the module has no rater, you are asked first: enter one, which is saved in the module so that you are not asked again, or choose “Open read-only”.

## 7.2 The QC window

![The QC window](images/qc.png)

| Part | Content |
|---|---|
| Queue | All items this module checks. An empty “Rating” means not rated. The column “Tags” has one mark per tag: `✓` is checked, `·` is not; rest the pointer on it to see which is which |
| Buttons at the right | Read only, Previous, Next, Save, Save and next |
| Rating area | A row of buttons per rating item, where “Not rated” clears the score; tags and notes below |
| Status line at the bottom | At the left the state of the command: running, finished or failed. At the right three buttons: “Journal” writes a journal entry about this item, “Rating history” shows when it was rated and changed, “Debug” opens the debug window |

**Double-click an item in the queue** to go there and open its images. Double-click the current item to open its images again. A single click only selects a row.

| Keys | What they do |
|---|---|
| Ctrl+Enter | Save and go to the next item |
| Ctrl+S | Save only |
| Alt+→, Alt+← | Next, previous item |
| Number keys | Rate directly if there is only one rating item. If the options are single digits, press that digit; otherwise 1, 2, 3 … stand for the first, second, third option. They do nothing while you type a note |
| Ctrl+J | Write a journal entry about this item |
| Ctrl+Shift+D | Open the debug window |

After “Next” you can rate at once, without waiting for the program to open. If a program fails while starting, the window shows it immediately.

## 7.3 How ratings are saved

- When you go to another item, unsaved changes are **saved automatically**. If saving fails, the window stays at the item and your changes are kept. When you close the window with unsaved changes, you are asked whether to save them, not to save them, or to keep editing.
- **An item that nobody rated cannot be saved.** With no score, no tag and no note, “Save” tells you that the item is not rated yet. To skip it, click “Next”. A module that has tags but no rating items is different: no tag means “no problem”, and you can save it as it is.
- **There is one rating per item, module and rater.** Saving again replaces it. What it was before and when it changed is in the rating history of the file, described below.
- Every save writes all of this into the rating file: scores, tags, notes, the time, the settings of the module at that moment, the command that really ran, the software versions and the version of EasyQC. Months later you can still find out with which command and version you looked at the image.

### Rating history: when you looked and what you changed

Every rating file contains its own history. It is recorded automatically; there is nothing to set:

- **The time of every visit**, from entering to leaving. Going to another item, closing the window and checking “Read only” all count as leaving.
- **What every save changed**: which rating item, tag or note, from what to what. When a score or tag changes, the command, the software versions and the version of EasyQC behind the earlier judgement are kept as well.

You can open it in three places:

- “Rating history” at the bottom of the QC window, for the current item. Leave the window open, and it follows you to other items and updates after every save.
- Right-click a row of the queue, “Rating history”, for that item.
- Right-click a row in the Master QC list or the QC results, “Rating history”, and choose the module and rater.

![Rating history](images/history.png)

The latest entry is at the top. The text looks like code and does not change with the language of the interface. What did not happen is left empty.

| Entry | Meaning |
|---|---|
| `fsrecon = 2` | was not rated, now 2 |
| `fsrecon: 2 → 3` | changed from 2 to 3 |
| `fsrecon: 3 → null` | cleared, no longer rated |
| `+ needreview`, `- needreview` | tag checked, tag cleared |
| `notes = "…"`, `notes: "…" → "…"` | note written, note changed |

`enter`, `leave` and `duration` are the times of entering and leaving and the stay in minutes:seconds. `save` is the time of saving.

| Case | What the history holds |
|---|---|
| You only looked and saved nothing | The times of entering and leaving; the last two columns are empty |
| The item has never been rated | There is no rating file, so nothing is recorded yet; **looking at an item never creates a rating**. If you rate it later in the same window, the earlier visits are added |
| You changed something and closed without saving | Only the times; discarded changes are not recorded |
| Read-only window, “Execute command only” | Nothing, and no file is written |
| EasyQC or the computer crashed after a save | Everything saved is there; `leave` is empty |
| It crashed while you were looking, without a save | This visit is missing, earlier ones are there |
| Rated with version 1.4.0 or earlier | Recording starts at the next visit. At the first change, the original scores and the time they were saved are recorded |

`duration` is the time from entering to leaving and includes everything you did in between. [Section 9.6](09-mechanisms.md#96-what-is-in-a-rating-file) shows how to compute rating times from the history.

### Rating in several windows at once

You can open several modules, or one module in several windows, for example to rate from the beginning in one and from the middle in the other.

If the same rater rates the same item in two places, EasyQC never overwrites anything silently. When you save and the file was changed elsewhere, both ratings are shown. Choose “Keep the saved one” or “Use this window's”, or go back and continue. After a save in one window, the queues of the others update. Every window records its own visits and changes. A window that only looked at the item does not count as a change.

## 7.4 Read only

- Check “Read only” at the top to look without changing anything, for a demonstration or when someone else looks at the ratings.
- The window is also read-only when the module has no rater, when you opened an earlier record, or when the path of the rating file is too long (more than 240 characters); a line at the top gives the reason and how to end it.
- After the options, the text or the number of the rating items or tags has changed, old ratings open read-only, and scores that are no longer among the options appear as gray buttons. To change such a record, open it as it was, from “Existing QC records”.

## 7.5 Review: from the tables back to the images

Right-click a row in the Master QC list, the QC results or the queue:

| Menu | Which settings it uses | When to use it |
|---|---|---|
| Open QC page | The module as it is now | To add a missing rating, or to rate again by the current criteria |
| Open QC page and execute command | The same, and opens the images | The same |
| Existing QC records | The module **as it was when the rating was saved**, with its rating items and command | To see why an item was rated this way. It opens read-only; clear “Read only” to change it |
| Execute command only | The command of the module as it is now | To look without rating, or to compare several items |
| Rating history | — | To see when the item was rated and what was changed ([section 7.3](#73-how-ratings-are-saved)) |
| Debug commands | — | To find a problem with the command |
| Write journal entry… | — | To note something and link it to this item |

“Existing QC records” works even if the module was changed or deleted since then. It uses the present location of the files; if the files were moved, the images do not open.

“Execute command only” does not close what was opened before, so that you can compare items. When you are done, choose “Running N” in the debug window to end them together. If you prefer to keep only the latest one open, check that option under “Settings › QC window”.

These menus also show the items and ratings behind the columns of a result association ([section 8.5](08-results.md#85-result-associations-use-data-from-another-row)). From the row of a functional image you can open the ratings of the structural image of the same subject directly.

## 7.6 When a command fails

**You can rate even if the image does not open**, and scores you already chose stay. The status line at the bottom turns red and shows the exit code. Click it, or choose “Debug”, to open the debug window:

1. Read the errors and the exit code of the program under “Run output”.
2. Check the paths under “Expanded command”. The most common reasons, in this order, are a wrong path in a constant, a wrong path in the list for this item, and missing quotes around a path with spaces.
3. Correct the command and choose “Run”. When it works, choose “Save to module”. The QC window can stay open; it uses the new command for the next image.

| Exit code | Usually means |
|---|---|
| 0 | Ended normally |
| 127 | Program not found ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)) |
| 126 | Found, but not allowed to run |
| others | An error of the program itself; see “Run output” |

- “Run output” contains the output of all programs opened by this window. You can copy it or open the log file. Logs are kept on this computer for 14 days.
- “Running N” lists the programs that are still open and lets you end those you check.
- If an item lacks a value the command needs, the command does not run, and a message names the empty column. Add the value to the list, or rate the item anyway and explain it in the note.

If a rating cannot be saved, for example because the disk is full or a shared drive is disconnected, the window stays at the item and gives the reason. Your changes are kept; solve the problem and save again.

## 7.7 Several raters

Ratings of different raters for the same item and module are kept apart. Each rater has their own columns in the results.

### Three arrangements

| Arrangement | How | Good for |
|---|---|---|
| One module per rater | “Save as new module”, for example `anatprep_r1` and `anatprep_r2`, each with its own rater | sharing one project folder |
| One copy of the project per rater | Everyone copies the project folder and changes the rater in the modules. Afterwards copy each `RatingFiles/<module>/<rater>/` back | working on separate computers |
| Rater on the command line | `easyqc ISYB anatprep rater2 001_anat01`; the rater on the command line comes first | a shortcut for each person |

### Dividing the work

“New column › Rater assignment” divides the items at random and evenly among several people. The result is a column of the list:

| Field | Example | Notes |
|---|---|---|
| Raters | `rater1, rater2, rater3` | Written as in the modules. No identifier may contain another one (`r1` and `r10`), because a filter for `r1` would also find `r10` |
| Raters per row | `2` | How many different people rate each item |
| Random seed | `2026` | With a seed, the same list gives the same assignment every time |
| Stratum column | `mod` | Optional. Balances the assignment within each group, for example structural and functional images each evenly |

The values look like `rater1; rater3`. Set the filter of each person's module to `rater` contains `rater1`, and the queue holds only their items.

If items are added later, filter for an empty `rater`, open the rater assignment again, and check “Overwrite existing column” and the option that computes only the filtered rows. Existing assignments stay, and new items go first to those who have fewer.

### The same criteria for everyone

First rate the same small batch together, compare it on the results page ([section 8.4](08-results.md#84-compare-raters)), discuss the differences and write the criteria down. Then divide the rest. Do not look at each other's results while rating, unless that is part of the plan.
