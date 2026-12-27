# 8 Results

The page “QC results” joins the current list and all rating files into one table. The table is **made again at every refresh** and is not stored, so it always agrees with the rating files. Ratings are changed in the QC window; here you filter, add columns, compare and export.

![QC results](images/results.png)

### How it differs from the Master QC list

**The master list is data you maintain, stored in a file. The results are computed and have no file of their own.** By default the page of the master list shows only the columns of the list and those brought over by result associations. The results add the ratings of every module and the columns that you make there.

| | Master QC list | QC results |
|---|---|---|
| Answers | which items to check | how the check went |
| Data | `Table/easyqc_all.csv` | combined from the list and the ratings in `RatingFiles/` |
| Changes when | you import, add or rename columns, delete rows or columns | a rating is saved, or you refresh |
| You can change | the list itself | columns you added; not the rows and columns of the list, and ratings only in the QC window |
| One row is | an item | wide view: an item; long view: a rating record |
| Used to | prepare and tidy the data | find missing ratings, compare raters, export for statistics |

Three points are easy to mix up:

1. **Rating columns are not in the file of the list.** You can tick them under “Columns” on the page of the master list, but they are only added for display. “Rename column” and “Delete columns” work only on the list's own columns.
2. **A column added in the results stays in the results by default** and follows the ratings. You write it to the master list once it is final. See [section 8.3](#where-a-new-column-goes).
3. **Commands and filters of modules cannot use rating columns directly**, only columns of the list and columns brought over by result associations. Columns that exist only in the results cannot be used either. To choose functional images by the ratings of the structural image, first set up a result association ([section 8.5](#85-result-associations-use-data-from-another-row)).

If you delete a row of the list, its ratings disappear from both pages, but the rating files stay. They return when you add the item again.

## 8.1 Refresh

Choose “Refresh results” (F5). If a QC window has unsaved changes, you are reminded to save them first.

## 8.2 Wide view and long view

Choose “Switch to long view” or “Switch to wide view” (Ctrl+Shift+L). Each view remembers its own filter, order and columns, also after you close EasyQC ([section 4.6](04-lists.md#46-filter-sort-and-choose-columns)).

| | Wide view (default) | Long view |
|---|---|---|
| One row is | an item | a rating record |
| Items without a rating | are there, with empty rating columns | are not there |
| Names of rating columns | `module.rater.field`, for example `anatprep.rater1.score3` | `module_name`, `rater`, `score1`, `score2` and so on |
| Good for | seeing the progress, finding missing ratings, comparing raters | statistics in R or Python |

| Field | Content |
|---|---|
| `score1`, `score2` and so on | the rating items, numbered by their order in the module |
| `tag1`, `tag2` and so on | the tags, `True` or `False` |
| `notes`, `time` | the note and the time of saving |

Scores are stored as **text** (`"3"`). In formulas turn them into numbers with `VALUE([…])`; the templates “Conditional value” and “Numeric calculation” do this for you.

## 8.3 Common tasks

Filtering, sorting, choosing columns, new columns and export work as in the Master QC list ([section 4.6](04-lists.md#46-filter-sort-and-choose-columns)).

| You want to know | Do this |
|---|---|
| what is not rated yet | wide view, filter for an empty `anatprep.rater1.score1` |
| what needs a second look | filter `anatprep.rater1.tag1` equals `True` |
| where the reconstruction failed | filter `anatprep.rater1.score3` is one of `0`, `1` |
| how much each rater has done | the progress table on the project page, or filter the long view by `module_name` and `rater` and read the number of rows |
| which data to use in the end | “New column › Conditional value”, or the formula `IF(VALUE([anatprep.rater1.score3]) >= 2, "include", "exclude")`. For a decision from several items see [section 8.5](#what-to-do-with-them) |

### Where a new column goes

When you choose “New column” on this page, you can choose where to keep it, whether you use a formula, a quick template or Python:

![New column, kept in the results table](images/newcol-results.png)

| | Results table only (default) | Write to master list |
|---|---|---|
| What is kept | the formula or the code | the values of this moment |
| After ratings change | a formula is computed again by itself; Python has to be run again | nothing changes; to update it, check “Overwrite existing column” and create it again |
| Can commands and filters of modules use it? | no | yes |
| Good for | differences, means, a decision you want to follow | the final inclusion list |

Both are recorded in the work journal, and both are still there after a restart.

**A Python column never runs by itself.** After the table has changed, a line above it names the columns that still have the values of their last run; choose “Run again” to update them. Code can be slow or fail, and opening a project from someone else should not run the code in it.

For example, the difference between two raters:

```python
df["diff"] = df["anatprep_r1.rater1.score3"].astype(float) - df["anatprep_r2.rater2.score3"].astype(float)
```

**Manage added columns**: click the small arrow to the right of “New column” and choose “Manage added columns…”. The window shows the formula or code of each column and its state. There you can change it, run it again, delete it, or write its present values to the master list. It then becomes one of the list's own columns.

- With “Compute only the filtered rows”, EasyQC keeps **the condition**, not the rows: if other rows meet it later, the column follows.
- A column can use the columns added before it. A column that a formula uses can be deleted only after you change that formula.
- A column cannot be created while a row fails. If a row fails later, its cell stays empty and a line above the table says so.

Right-click a row to return to the images, open the rating as it was, or see its rating history ([section 7.5](07-run-qc.md#75-review-from-the-tables-back-to-the-images)).

## 8.4 Compare raters

In the wide view the ratings of all raters stand side by side. If the options are numbers, compute with new columns:

| You want | Formula |
|---|---|
| the lowest score | `MIN(VALUE([m.rater1.score1]), VALUE([m.rater2.score1]))` |
| the median | `MEDIAN(VALUE([m.rater1.score1]), VALUE([m.rater2.score1]), VALUE([m.rater3.score1]))` |
| the largest difference | `MAX(…) - MIN(…)` |
| how many have rated | `COUNT([m.rater1.score1], [m.rater2.score1], [m.rater3.score1])` |

These functions skip raters without a score. Sort by the difference and discuss items where it is 2 or more. For measures of agreement such as kappa and ICC, export the long view and use your statistics program.

## 8.5 Result associations: use data from another row

A row of the list is one item, so the T1 image and the functional image of one subject are **two rows**. But when you check the functional image, you often need something from the row of the structural image:

- to decide whether a functional image can be used, you also look at the ratings of the structural image;
- you only want to check functional images of subjects whose reconstruction passed;
- the command for the functional image needs a path that only the structural image has, such as the folder of the reconstruction.

This is what a result association does. You state **from which rows (the source) which columns go to which rows (the target), and what matches them**. The columns then appear in the target rows.

### An example

The module `anatprep` of ISYB rates three things in structural images: head motion, skull stripping and surface reconstruction. These ratings are only in the rows of the structural images:

| easyqcid | sub | mod | anatprep.rater1.score1 | …score2 | …score3 |
|---|---|---|---|---|---|
| `001_anat01` | 001 | anat | 3 | 3 | 3 |
| `001_rest01` | 001 | func | (blank) | (blank) | (blank) |
| `003_anat01` | 003 | anat | 3 | 2 | 1 |
| `003_rest01` | 003 | func | (blank) | (blank) | (blank) |

Add an association that brings these three columns from the structural rows to the functional rows with the same `sub`. The functional rows get three more columns:

| easyqcid | sub | mod | **headmotion** | **skullstrip** | **fsrecon** |
|---|---|---|---|---|---|
| `001_rest01` | 001 | func | 3 | 3 | 3 |
| `003_rest01` | 003 | func | 3 | 2 | 1 |

These columns are read-only. When the structural image is rated again, they follow. Neither the list file nor the rating files change.

### What to do with them

**In formulas, for a joint decision.** Use them like any other column when you create a new one. The following formula decides only for functional images and leaves structural rows empty. A missing rating counts as 0:

```text
IF([mod] <> "func", BLANK(), IF(VALUE(COALESCE([fsrecon], "0")) >= 2, "include", "exclude"))
```

For a decision from five ratings, wait until all of them are there, and include the image if the lowest is at least 2:

```text
IF([mod] <> "func", BLANK(),
  IF(COUNT([headmotion], [skullstrip], [fsrecon], [coregistrationHCP.rater1.score1], [checkSFC.rater1.score1]) < 5, "unrated",
    IF(MIN(VALUE([headmotion]), VALUE([skullstrip]), VALUE([fsrecon]), VALUE([coregistrationHCP.rater1.score1]), VALUE([checkSFC.rater1.score1])) >= 2, "include", "exclude")))
```

Do not leave out the line with `COUNT`: `MIN` skips empty values, so an item with missing ratings would pass. You can add other conditions, such as a mean head motion of at most 0.2: write `AND [fd_mean] <= 0.2` after `>= 2`. The same decision written in Python is in [section 2.7](02-isyb-example.md#mark-the-functional-images-that-pass-qc).

**In the filter of a module.** For example `mod` equals `func` and `fsrecon` is one of `2`, `3`: functional images of subjects whose reconstruction failed, or is not rated yet, do not enter the queue. Ratings are text, so use “Is one of” and not “Greater than or equal”.

**In the command of a module.** Columns of the list can be brought over as well and then work as placeholders like the row's own columns. If, for example, the folder of the reconstruction, `fsrecon_dir`, is only in the structural rows, include it in the association with the new name `anat_fsrecon_dir`. The command for functional images can then say:

```bash
freeview -v "${subjects_dir}/${anat_fsrecon_dir}/mri/orig/001.mgz" \
  "${ccs_dir}/${sub}/${moddir}/reg/mean_func2norm.nii.gz:opacity=0.6"
```

You can also view, filter and export these columns in the Master QC list and the QC results.

### Setting it up

Choose “Result associations” in the toolbar of the Master QC list or the QC results, then “Add rule”. Both pages open the same settings.

![Result associations](images/association.png)

| Order | Setting | In ISYB | Meaning |
|---|---|---|---|
| 1 | Association name | `anat` | for your own use |
| 2 | Source filter | `mod` equals `anat` | take data from the structural rows |
| 3 | Target filter | `mod` equals `func` | bring it to the functional rows |
| 4 | Join columns | `sub = sub` | a column of the source at the left, a column of the target at the right; equal values match |
| 5 | Columns to show on target rows | `anatprep.rater1.score1`, `score2`, `score3` | check them and give each a new name: `headmotion`, `skullstrip`, `fsrecon` |

Then read the line below the join columns. **It should say “5 of 5 target rows match the source group”.** If the numbers are wrong, check both filters and the join columns. When they are right, choose “Apply”.

- The two columns can have different names, for example `subject` at the left and `sub` at the right.
- If one column is not enough, choose “Add join column”. With several visits per person, for example, use the pairs `sub = sub` and `ses = ses`; otherwise a row would match another visit.
- “Ignore surrounding spaces” and “Ignore case” are checked by default.

### One-to-one, one-to-many, many-to-one

One source can serve many targets, but by default a target can have only one source. EasyQC counts which case you have and says so at the end of the line:

| Case | Example | What to do |
|---|---|---|
| One-to-one | one T1 image, one functional image | apply it |
| One-to-many | one T1 image, two functional runs; both rows get the same T1 ratings | apply it |
| Many-to-one | the other way round: the ratings of two runs go to one T1 row | choose a **discriminator column** |

In the many-to-one case the line says that rows match several sources, and you cannot apply the association, so that EasyQC never silently picks one of them. “Discriminator column” then appears with the columns that tell the sources apart; click one to use it. With `run` and the new column name `rest_score` you get:

| easyqcid | rest_score_01 | rest_score_02 |
|---|---|---|
| `s1_anat01` | 4 | 2 |

Each run has its own column, whose suffix is the value of the discriminator column. You can change the suffix:

| Suffix | Result | Notes |
|---|---|---|
| `_{value}` | `rest_score_01` | The default. Values of several columns are joined with `_`; `ses` and `run` give `_02_01` |
| `_r{value:run}` | `rest_score_r01` | The value of one column only |
| `_{index}` | `rest_score_1` | The position after sorting. It can change when new values appear, so `{value}` is safer |

### Switch off and delete

In the list at the left, only associations with a check mark are applied. **To do without one for a while, clear its check mark instead of deleting it.** Its settings stay, but its columns are not brought over. Check it again and choose “Apply” to bring them back.

- If a filter or command of a module uses these columns, starting QC names the missing column. It works again once the association is on.
- If a filter of the master list or the results uses them, that condition is dropped with a message; set it again after you switch the association on.
- You can prepare several associations and use them in turn. Their new columns may have the same names as long as only one of them is on.
- The columns of the list used by an association that is off can be deleted. To switch it on again, bring those columns back first.
- “Delete rule” removes all of its settings. The work journal keeps them, so you can set it up again from there.
- If several people share a project, update EasyQC for everyone first: version 1.4.1 does not know associations that are off and cannot open such a project.

### Rules

- In target rows without a match the new columns are empty, and so are rating columns as long as the source is not rated. If a command uses an empty column, the image of that item does not open, and a message names the column.
- New column names cannot be those of columns in the list, and two associations cannot use the same one. Avoid dots and spaces in names that you want to use in commands.
- Associations do not chain: a column that was brought over cannot be the source of another association.
- The names of rating columns contain the module and the rater, for example `anatprep.rater1.score1`. If the rater changes, choose the columns again here.
- If a source rating changes while a QC window is open, the value is updated but the queue is not. Start QC again to filter by the new ratings.
- If a column used by an association is deleted from the list, only this association stops working, with a message that names the column. The project still opens.

[Section 2.7](02-isyb-example.md#associate-the-structural-image-ratings) does this from the beginning.

## 8.6 Export

“Export…” (Ctrl+E) saves the table as you see it to a CSV file: the filtered rows, the current order, the visible columns. Switch to the right view and set the filter and columns first. A date in the file name helps, for example `ISYB_qc_20261223.csv`; the ending `.csv` is added when you leave it out.

Do not open the file in Excel with a double click: `001` would become `1`, and characters may be wrong. Import it with “Data › From Text/CSV”, choose UTF-8, and set the identifier columns to text. In R and Python, read identifier columns as text as well. In R:

```r
qc <- read.csv("ISYB_qc_20261223.csv", colClasses = c(easyqcid = "character", sub = "character"))
```

In Python:

```python
qc = pd.read_csv("ISYB_qc_20261223.csv", dtype={"easyqcid": str, "sub": str})
```

The export is a snapshot. The original data is always the list and the rating files in the project folder.
