# 4 QC lists and tables

The list decides what is checked. This chapter follows the order of the work: decide what a row stands for, read the data, tidy it up and write it, then filter, add columns and export.

## 4.1 One row is one item

One row is one check. What a row stands for depends on what you look at:

| You look at | One row is | Example of `easyqcid` |
|---|---|---|
| the T1 image of every scan | one scan | `001_anat01` |
| every resting-state run | one run | `001_rest01` |
| the results of FreeSurfer | one reconstruction | `001_fs` |

The list of ISYB holds structural and functional images together, 10 rows in all. The column `mod` tells them apart, and each module filters the rows it needs:

| easyqcid | sub | mod | moddir | path2file | filename |
|---|---|---|---|---|---|
| 001_anat01 | 001 | anat | anat | sub-001/anat | sub-001_T1w.nii.gz |
| 001_rest01 | 001 | func | rest | sub-001/func | sub-001_task-rest_bold.nii.gz |
| 002_anat01 | 002 | anat | anat | sub-002/anat | sub-002_T1w.nii.gz |

Every row needs an `easyqcid`, and it must be unique; values that differ only in case count as the same. It may contain English letters, digits and `_ . -`, up to 128 characters. The other columns are up to you. Usually you need:

- the parts of paths, such as `sub`, `moddir` and `filename`;
- something to filter by, such as `mod`, the site, the batch, or head motion computed by MRIQC.

Column names appear in commands and formulas, so keep them short and in English. They cannot contain a dot, which is reserved for the columns of ratings, and cannot be the name of a constant.

![The Master QC list](images/list.png)

## 4.2 Import sources

The page “QC list import” works in three steps: choose a source and “Read and preview”; check and tidy the data in the preview; “Write to Master QC list”. **The first two steps do not touch the current list.** Only the third one writes.

![The import page](images/import.png)

### Folder

Reads the names in a folder, one row per name.

- **Immediate child folders**: one row per subfolder, for data with one folder per subject.
- **Pattern matching**: picks files or folders by name, also at deeper levels. To read all T1 images of a BIDS folder, choose the target type “File”, the match method “Ends with”, the match pattern `_T1w.nii.gz` and the search scope “All levels”.

| Option | Choices |
|---|---|
| Target type | Folder, File, Folders and files |
| Match method | Starts with, Ends with, Contains, Wildcard (`sub-*_ses-01`), Regular expression (`^sub-[0-9]+$`) |
| Search scope | Immediate children, Exact level (1–100), All levels |
| Parent path | When checked, a second column `relative_parent` holds the path from the chosen folder to the folder of the file |

The search skips symbolic links.

### File

Reads `.csv`, `.tsv`, `.xlsx` and `.xls` files, whose first row holds the column names. `.txt` and `.list` files have one value per line and give one column.

- Text files are read as UTF-8. If a file saved by Excel shows wrong characters, save it as “CSV UTF-8”.
- Identifiers that start with 0, such as `001`, are read as text and keep the zeros.
- A column of whole numbers with empty cells stays whole: `1` does not become `1.0`, and a path like `run-1` does not become `run-1.0`. (Up to version 1.4.1 it did. Import such a column again if it is already in your list.)

### Direct input

Paste identifiers separated by spaces, commas or line breaks. They become one column. This is handy for a quick look at a few items.

### Single-column field name

When only one column is read (direct input, a folder, a `.txt` file), enter its name here. Enter `easyqcid` if the values are the identifiers of the items.

## 4.3 Build the list with code

If the folders follow complicated rules, or if you want to split several columns out of the file names at once, “Code” is the easiest way. Choose Python or Shell, write the code and choose “Read and preview” (Ctrl+Enter).

**Python**: assign the table to `df`. `const` holds the constants of the project; `pd`, `np`, `re`, `os`, `glob` and `Path` are ready to use. For raw data in BIDS format use the built-in template below; for anything else a few lines are enough. This example reads the output folder of CCS:

```python
root = Path(const["ccs_dir"])          # folders such as /data/ISYB/CCS_DIR/001/anat/T1.nii.gz
rows = []
for nii in sorted(root.glob("*/*/*.nii.gz")):
    if nii.name not in ("T1.nii.gz", "rest.nii.gz"):
        continue
    sub, moddir = nii.parts[-3], nii.parts[-2]
    anat = moddir == "anat"
    rows.append({
        "easyqcid": f"{sub}_{moddir}01",
        "sub": sub,
        "mod": "anat" if anat else "func",
        "moddir": moddir,
        "fsrecon_dir": sub if anat else None,
        "relpath2ccs": str(nii.relative_to(root)),
    })
df = pd.DataFrame(rows)
print(len(df), "rows")
```

**Shell**: whatever the code prints is the list. If the first line contains commas or tabs, the output is read as a table; otherwise each line is one value. Write a constant as `{ccs_dir}`, or use the environment variable of the same name, `$ccs_dir`:

```bash
echo easyqcid,sub
ls {ccs_dir} | while read s; do echo "${s}_anat01,$s"; done
```

On Windows this language is called **Batch (cmd)**. You write it like a `.bat` file, with as many lines as you need: `{ccs_dir}` or `${ccs_dir}` for constants, `%ccs_dir%` for environment variables, `for %%i` for loops:

```bat
echo easyqcid,sub
for /f "delims=" %%i in ('dir /b /ad "{ccs_dir}"') do echo %%i_anat01,%%i
```

The output of the run appears below the code, both what it prints and its errors. If it fails, or if you choose “Stop”, the previous draft stays. Shell code is stopped after 5 minutes. Choose “Large window” for long code.

**The built-in template `ReadFromBIDS`**: for data in BIDS format you do not have to write code. On the page “Constants” add `BIDS_ROOT` (or `BIDS_DIR`, in upper or lower case) with the folder that contains `sub-*`. Then choose “Templates › Built-in › ReadFromBIDS” and read the preview. Every `.nii` and `.nii.gz` file becomes one row:

| Column | Content | `sub-001_task-rest_bold.nii.gz` |
|---|---|---|
| `easyqcid` | subject, session, type and a two-digit number | `001_rest01` |
| `sub`, `ses`, `task`, `run` and so on | one column per `key-value` pair in the file names; empty where a name does not have it | `sub` = `001`, `task` = `rest` |
| `suffix`, `ext` | the last part of the file name and its extension | `bold`, `nii.gz` |
| `mod` | the folder of the data type | `func` |
| `path2file`, `filename` | the folder relative to `BIDS_ROOT`, and the file name | `sub-001/func`, `sub-001_task-rest_bold.nii.gz` |

You can change the code in the editor and save the result as a template of your own; the built-in one stays as it is.

**Save as a template**: choose “Templates › Save as template…” and enter a name and a note, for example which constants it needs. Save it in “This project”, where it travels with the project folder, or in “All projects”, only on this computer. The menu “Templates” loads it again. In “Manage templates…” you can rename templates, change their notes and delete them.

The code runs on your computer with your permissions. Only run code that you wrote or have read. When the list is written, the complete code goes into the work journal, so you can look up later how the list was made.

## 4.4 Preview and tidy up

After reading, the window “Import draft” shows all rows. The buttons there only change the draft:

| Action | Purpose |
|---|---|
| Filter, Sort, Columns | change only what is shown ([section 4.6](#46-filter-sort-and-choose-columns)) |
| New column | computes a column from others with a formula or Python ([section 4.7](#47-new-columns)) |
| Rename column, Delete columns, Delete rows, Add blank row | tidy the draft |

Some common steps, for a folder import that gave `sub-001_T1w.nii.gz` and `sub-001/anat`:

| You want | Formula of the new column | Result |
|---|---|---|
| an identifier without the ending | `TEXTBEFORE([easyqcid], "_T1w")` | `sub-001` |
| the subject | `REGEXEXTRACT([easyqcid], "sub-(\d+)")` | `001` |
| the relative path | `[relative_parent] & "/" & [easyqcid]` | `sub-001/anat/sub-001_T1w.nii.gz` |

The page lists every step, and the steps go into the work journal when you write the list. After you close the window, “Preview and tidy up…” opens it again. “Clear import data” discards the draft.

## 4.5 Write to the Master QC list

### Write mode

| Mode | What it does | When to use it |
|---|---|---|
| Merge columns (default) | Writes new columns to existing items by a match column. Rows without a match can be added as new items | The first import; adding information such as age or head motion |
| Append rows | Adds rows to the end of the list | A new batch of data has arrived |
| Replace current list | Exchanges the whole list | The list has to be rebuilt |

None of them touches the rating files. If an item is no longer in the list, its ratings are not shown in the results; they return when the item is imported again.

### When values differ

| Mode | Choices |
|---|---|
| Merge columns | **Keep existing values**: existing columns do not change, only new columns and new items are added. **Update from imported values**: values in the import replace those in the list, but empty values do not |
| Append rows | **Remove duplicates**: rows whose identifier exists are skipped. **Replace with imported rows**: rows whose identifier exists get the values of the import, including empty ones |

“Show values that change…” lists what will be overwritten. Look at it before you write.

### Which columns belong together

The default is `easyqcid = easyqcid`. When you merge columns, you can match by other columns, and “Add match column” combines several, like `left_join(by = …)` in R. For example, to add a table of ages with one row per participant to the list of ISYB, match `sub = participant`; the structural and the functional image of subject 001 then get the same age.

- In the import table, a combination of match values may occur only once, because otherwise it would not be clear which row to write. Remove duplicates in the draft first.
- When you match by other columns, imported rows without a match are skipped and do not become new items.
- Matching ignores spaces at both ends and upper or lower case by default.
- Under “Columns written” you can choose only the columns you need.

Below the settings you see the result of the match at once: how many rows matched, how many are new and how many identifiers occur twice. Click one of these numbers to see only those rows.

### Example: add the head motion metric

Metrics such as mean head motion are computed by the pipeline. You can merge them into the list as columns, to filter and sort by them. In ISYB, `SFC/sfc_isyb.csv` has one row per functional image; the column `rest` holds the identifier of the item and `fd_mean` the mean head motion:

1. Choose the source “File”, select `/data/ISYB/SFC/sfc_isyb.csv`, choose “Read and preview”, have a look and close the preview.
2. Leave “Write mode” at “Merge columns” and set the match columns to `easyqcid = rest`.
3. Under “Columns written” choose “Select none” and then check only `fd_mean`.
4. The line below shows 5 matched and 0 new items, so all five functional images were found. Choose “Write to Master QC list”.

![Merging fd_mean by easyqcid = rest](images/example-merge.png)

The new column `fd_mean` has values for functional images (0.063–0.115) and is empty for structural ones.

### Checks before writing

Choose “Write to Master QC list” and confirm. Before writing, EasyQC checks identifiers, duplicate rows, names shared with constants and more. If one check fails, nothing is written and the page says why ([chapter 11](11-faq.md)).

## 4.6 Filter, sort and choose columns

The Master QC list, the import draft and the QC results use the same kind of table and work the same way. The beginning of [chapter 8](08-results.md#how-it-differs-from-the-master-qc-list) explains how the list and the results differ. These three functions **change only what is shown, not the data**.

**Filter** (Ctrl+Shift+F): a condition consists of a column, a comparison and a value.

| Comparison | Notes |
|---|---|
| Equals, Does not equal | Upper and lower case matter; “Does not equal” does not include empty values |
| Contains, Starts with, Ends with | Upper and lower case do not matter |
| Greater than, Less than, Range and others | For numbers and dates; “Range” includes both ends |
| Is one of, Is not one of | Several values, one per line |
| Is empty, Is not empty | No value needed |
| Filter by formula… | The last entry in the list of columns, for example `[fd_mean] > 0.5 AND [site] = "A"`; see [chapter 12](12-formula.md) |

Conditions stand in groups, joined by “Match all” or “Match any”. For “(A and B) or C” use two groups; the groups are joined by “Match all groups” or “Match any group”. The checkbox in front of a condition switches it off for a while.

With a filter, **columns that are empty in all remaining rows are hidden**, and they are not exported either. When you show only functional images, for example, `fsrecon_dir`, which only structural images have, disappears. The status bar says so, and you can switch this off under “Columns”.

**Sort** (Ctrl+Shift+S): you can set several rules; the second one decides where the first one gives equal values. The last entry, “Sort by formula…”, sorts by a computed value such as `ABS([fd_mean] - 0.3)`. Empty values come last. To sort by one column, click its header: once for ascending, twice for descending, a third time to stop. Hold Shift and click another header to add it to the existing order.

**Columns** (Ctrl+Shift+C): choose which columns are shown, drag them into another order, or pin them at the left. `easyqcid` is always the first column. The Master QC list does not show rating columns by default; tick them here to see them. Columns that are not shown can still be used to filter, sort and write formulas.

To bring several columns to the front, type part of their names into “Search columns”, for example `anatprep`, select them with Ctrl or Shift, choose “Move to front” and then “Apply”. To move a single column, drag its header in the table.

**These settings are kept.** The filter, the order, and the position, visibility, pinning and width of the columns in the Master QC list and the QC results are still there when you start EasyQC again, separately for every project. They are stored in your own account and not in the project, so people who share a project do not affect each other. “Reset” under “Filter”, “Sort” and “Columns” restores the default. If a column used by a filter no longer exists, that condition is dropped, and a line below the table says so.

Also useful: drag the line between two headers to change a width; select cells and press Ctrl+C to paste them into Excel; “Find” (Ctrl+F) jumps to an `easyqcid`.

## 4.7 New columns

A column added here is written to the Master QC list. On the page “QC results” you can also keep a new column in the results only ([section 8.3](08-results.md#where-a-new-column-goes)).

A new column is computed from existing ones (Ctrl+Shift+D). Enter its name at the top; the four tabs below are four ways to compute it:

![New column](images/newcol.png)

| Tab | Good for |
|---|---|
| Quick templates | common formulas from a form, see below |
| Advanced formula | 41 functions, written much as in Excel, see [chapter 12](12-formula.md). Example: `IF([mod] = "func", "registration", "surfaces")` |
| Python | what a formula cannot do, such as statistics per group ([section 4.8](#48-python-for-new-columns)) |
| Rater assignment | dividing the items at random and evenly among several people ([section 7.7](07-run-qc.md#77-several-raters)) |

Choose a quick template, fill it in and choose “Generate formula”. You can edit the formula afterwards:

| Template | Example | Result |
|---|---|---|
| Fixed value | text `batch1` | `batch1` in every row |
| Concatenate two columns | `sub`, separator text `_`, `moddir` | `001_anat` |
| Extract by delimiter | `easyqcid`, delimiter `_`, keep what follows | `anat01` |
| Conditional value | `registration` if `mod` = `func`, otherwise `surfaces` | `surfaces` |
| Conditional value, by rating | `include` if `anatprep.rater1.score3` >= `2`, otherwise `exclude` | `include` |
| Text cleanup and case | remove spaces at both ends, change to upper or lower case | `Site-A ` → `site-a` |
| Numeric calculation | `age_months` ÷ `12` | `30` → `2.5` |
| Random numbers | seed `2026` | between 0 and 1; filter for less than `0.1` to draw about 10% for a second look |

**Conditional value** compares according to the type of the source column, which is shown below it:

| Type | Compare value | Comparisons |
|---|---|---|
| Number, also for rating items whose options are numbers | a number, such as `2` | all |
| Category, such as a rating item with `Poor,Fair,Good` | one of the options, such as `Good` | `=`, `<>` |
| Yes or no, such as a tag | `TRUE` or `FALSE` | `=`, `<>` |
| Text | text; upper and lower case matter | all |

If both results are numbers, such as `1` and `0`, the new column is a number column. **Items without a rating count as “condition not met”**: in the example above they become `exclude`. Make sure that everything is rated before you create such a column.

![A column for inclusion, made from a rating](images/newcol-score.png)

Choose “Preview” first. It computes all rows without writing them and shows how many failed or are empty; “View all rows…” gives the reason for each row. Then choose “Create column”.

Note:

- **If a single row fails, nothing is written**, so that no column is left half done. Use `IFERROR(formula, replacement)` where errors are acceptable.
- The column stores the computed values, not the formula. If the source data changes, check “Overwrite existing column” and create it again.
- If the table is filtered, you can compute only the filtered rows. The others stay empty, or keep their value when you overwrite a column.
- Formulas can use ratings, for example `IF([anatprep.rater1.score3] = "0", "exclude", "include")`.

## 4.8 Python for new columns

`df` is a copy of the whole table. Change it, choose “Run” (Ctrl+Enter) to see what would change, then “Apply to master list”:

```python
# z-scores of head motion within each site
df["fd_z"] = df.groupby("site")["fd_mean"].transform(lambda x: (x - x.mean()) / x.std())
```

- You can add and change columns. You cannot add or delete rows, delete columns or change `easyqcid`; in an import draft these limits do not apply.
- Every run starts from the current table, so changes do not add up.
- “Insert constant” and “Insert column” put a name at the cursor; the columns include those of the QC results.
- Keep code that you use often with “Save as template…”, for this project or for all projects on this computer, as in [section 4.3](#43-build-the-list-with-code).
- Code that was applied goes into the work journal in full.

## 4.9 Change the list itself

| Action | Notes |
|---|---|
| Delete rows (Ctrl+Shift+Backspace) | Choose the rows with the same conditions as a filter, then confirm |
| Delete columns (Ctrl+Alt+Backspace) | Choose one or more columns. `easyqcid` cannot be deleted |
| Rename column | Changes only the name. Afterwards correct the commands and filters of modules that use the old one |

All of them ask first and are recorded in the work journal. Deleting rows or columns does not delete rating files.

## 4.10 Export and the right-click menu

**Export** (Ctrl+E) saves the table as you see it to a CSV file in UTF-8: the filtered rows, the current order, the visible columns. You can cancel the export of a large table.

**Right-click a row**:

| Menu | What it does |
|---|---|
| Copy | Copies the selected cells |
| Open QC page | Choose a module; its QC window opens at this item |
| Open QC page and execute command | Opens the image as well |
| Existing QC records | Opens an earlier rating of this item |
| Rating history | Shows when a rater rated this item and what was changed |
| Execute command only | Opens the image without rating |
| Debug commands | Opens the debug window of the module at this item |
| Write journal entry… | Writes a journal entry about this item |

[Section 7.5](07-run-qc.md#75-review-from-the-tables-back-to-the-images) has the details.

## 4.11 Size

EasyQC was tested with simulated tables of 100,000 rows and 300 columns; filters, sorting and new columns work normally. 16 GB of memory or more is advisable. Divide larger data into several projects by batch or modality.
