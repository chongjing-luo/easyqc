# 12 FAQ

Look for what you see, and find the reason and what to do.

## 12.1 Installation and start

| What you see | Reason | What to do |
|---|---|---|
| `sudo apt install EasyQC-….deb` says that it cannot find the package | apt looks for a package of that name in its sources | Put `./` in front of the file name: `sudo apt install ./EasyQC-….deb` |
| Windows says it “protected your PC”, or macOS cannot verify the developer | The installer has no code signature | [Section 11.2](11-install.md#112-install-easyqc) |
| Starting from source fails because a Qt platform library is missing | Ubuntu or Debian lacks `libxcb-cursor0` | `sudo apt install libxcb-cursor0` |
| After an upgrade the list of projects and the templates are empty | Installers use a separate data folder for every version | Copy the files from the old folder, or set `EASYQC_DATA_ROOT` ([section 11.6](11-install.md#116-upgrade-data-folder-and-uninstall)) |
| The interface is in another language | It follows the language of the system | “Settings › Language” |
| Module names are almost invisible, with text and background in the same color | A problem of version 1.4.1 and earlier when the system uses dark mode | Upgrade; until then set the system to light mode |

## 12.2 Importing a list

| What you see | Reason | What to do |
|---|---|---|
| “Invalid single-column field name” | The field is empty or has special characters | Enter `easyqcid` |
| easyqcid is missing, blank or duplicated | The draft has no such column, or it has empty or repeated values | Add or correct the column in the draft |
| Values of easyqcid differ only in letter case | Two identifiers are the same apart from upper and lower case | Change one of them |
| Fields of the list clash with constants | A column has the name of a constant | Rename the column or the constant |
| Column names cannot contain a dot | Dots are reserved for the columns of ratings | Rename the column |
| Repeated keys | You match by other columns, and the import has several rows with the same values | Remove duplicates in the draft |
| Fewer rows were imported than expected | Appending skipped identifiers that exist, or rows did not match | Read the numbers of the match before you write |
| The file is not UTF-8 encoded | It was saved in another encoding | Save it as “CSV UTF-8” in Excel |
| The identifier `001` became `1` | The file was opened and saved in Excel | Import the original data again; in Excel, set the column to text first |
| `run-1` in a command became `run-1.0` | Up to version 1.4.1 this happened to columns of whole numbers with empty cells | Upgrade and import the column again |

## 12.3 Opening images

| What you see | Reason | What to do |
|---|---|---|
| Program not found, exit code 127 | The program is not in `PATH` | Write its full path, or add to the environment ([section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment)) |
| It works in the terminal but not here | The terminal uses an alias, a variable without `export`, or a `module load` you ran by hand | Compare under “Settings › Environment”, “Show variables…”, and add what is missing under “Code” |
| It opens and disappears at once | The program itself failed, often because of a missing variable or a wrong path | “Run output” in the debug window |
| `source: not found` | Shell mode uses `/bin/sh` on Linux | Write `.` instead, or put everything into `bash -c '…'` |
| Files such as `/bin/fslhd`, beginning with `/bin/`, are not found | Variables such as `FSLDIR` are not set | Way 2 or 4 of [section 5.7](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment) |
| A message names an empty column | The value is missing in the list | Add it, or rate the item anyway |
| The path is cut at a space | Quotes are missing | `"${subjects_dir}/${sub}/…"` |
| `$HOME`, `\|` and `&&` do nothing | The command group is in Direct mode | Change it to Shell; on Windows to Batch (cmd), where variables are written `%name%` |
| The old window stays when you go on | The option to close viewers is off, or the program was started through `open -a` or `xdg-open` | [Section 5.11](05-modules.md#511-close-the-previous-item) |
| A folder or web page does not appear on Linux | The same user has another desktop open, such as the screen or VNC. File manager and browser run only once, and the window opens on the desktop where they were started | Look on that desktop, or close the file manager and the browser there before you start QC |
| The image is too white or too dark in Freeview | The display range `grayscale` does not fit | [Section 6.2](06-viewers.md#a-tip-the-image-is-too-white-or-too-dark) |
| A scene of wb_view opens without images | The new scene and the template are not at the same folder depth | [Section 6.5](06-viewers.md#65-connectome-workbench-wb_view) |
| Only the first subject is colored in wb_view, all others are gray | The colors were stored in the image file of that subject and not in the scene | Make the template again and check “Add modified palette color mapping to scene” when you save the scene ([section 6.5](06-viewers.md#65-connectome-workbench-wb_view)) |
| No bundle visible inside the cortex in Surf Ice | The quality is Poor, and transparency does not work | [Section 6.8](06-viewers.md#68-white-matter-mrview-surf-ice-dsi-studio) |
| A temporary script in Python ends without a figure | This Python has nothing to show figures with, or the code does not end with `plt.show()` | [Section 6.12](06-viewers.md#612-plots-from-your-own-code) |
| The container keeps running after the window is closed | `docker run` has no `--init` | Add it; remove leftovers with `docker rm -f container_name` |
| The startup files took longer than 10 seconds | `~/.bashrc` has a command that is very slow or waits for input | Move it to a place where it runs only when needed, then choose “Read again” |

### On Windows

| What you see | Reason | What to do |
|---|---|---|
| A temporary script cannot find a file that does exist | Inside ordinary quotes in Python and R, `\` begins a special character, so `\anat` is not a folder name | Write `r"D:\data\anat"` or `"D:/data/anat"` in Python and `"D:/data/anat"` in R ([section 5.6](05-modules.md#writing-commands-on-windows)) |
| MRIcroGL opens without the image of this item, and EasyQC reports no error | The script failed or could not open a file; MRIcroGL writes the reason only into its script panel | Look at that panel, and check the paths under “Expanded command” in the debug window |
| A shell command from Linux does not run | Windows runs it as a batch file, which does not know `\` at the end of a line, single quotes, `$HOME` or `export` | Rewrite it as a batch file; if it only opens one program, choose “Direct” instead |
| `C:\Program` is not found | The path of the program contains spaces and has no quotes | `"${mricrogl_dir}"` |
| A batch file opens a folder, but a failure is reported | `explorer` always returns 1, and the batch file passes it on | Choose “Direct” instead |
| wb_view needs seven or eight seconds to show its window | The style that comes with Workbench is slow (seen with 2.2.1) | Add `-style Fusion` to the command ([section 6.5](06-viewers.md#65-connectome-workbench-wb_view)) |
| mrview ends at once, and Run output says `HOME environment variable is not set` | Windows has no variable `HOME` | Under “Settings › Environment variables”, write `set "HOME=%USERPROFILE%"` as code; if mrview was installed with MSYS2, add the line `set "PATH=C:\msys64\ucrt64\bin;%PATH%"` with your own folder |
| `explorer` asks which program to use for a picture or web page | This kind of file has no default program yet | Double-click such a file in its folder, choose the program and always use it ([section 6.9](06-viewers.md#69-folders-pictures-and-web-pages)) |
| The window of FSLeyes in WSL is black | FSLeyes 1.20.2 does this with `-s ortho` | Leave out `-s ortho -lo horizontal -hc` ([section 6.6](06-viewers.md#66-fsleyes)) |
| Chinese or other non-English text in a temporary MATLAB script is garbled, or a path with such text is not found | R2019b and earlier read code in the encoding of the system | Use R2020a or newer, or a path in English letters |
| The window of Surf Ice is black | Some integrated graphics chips cannot draw it, mostly on computers with two graphics cards | Add `surfice.exe` under “Graphics settings” of Windows and choose “High performance” |

### On macOS

| What you see | What to do |
|---|---|
| Starting QC opens the images of the first item, and you do not want that | Clear the option under “Settings › QC window”; images then open when you double-click an item |
| Clicking an item in the queue does nothing | A single click only selects it; double-click to go there and open it |
| The rating buttons are gray | The module has no rater, or “Read only” is checked |
| More and more MRIcroGL windows as you go on | Write the program inside the `.app` instead of `open -a` |
| Freeview does not open and its icon keeps bouncing in the Dock | It crashed because the pointer was on the second screen when it started ([section 6.2](06-viewers.md#62-freeview)). Move the pointer to the main screen and double-click the item again. The icon that is left goes away after a while; if it does not, log out once |
| wb_view opens a scene and shows only a small window named Scenes | It is reading the scene. Wait 9 to 12 seconds; the small window closes by itself ([section 6.5](06-viewers.md#65-connectome-workbench-wb_view)) |
| mrview sometimes shows no window although it counts as running | It waits for an old lock that was left in the system; EasyQC has no part in it. Restart the computer |
| The number beside “Running” stays the same after you close a window | On macOS, closing a window does not end the program; click that number and end it there |
| `DYLD_LIBRARY_PATH` has no effect | The system removes it from what programs such as `/bin/sh` receive; set it in the script that starts the program |

## 12.4 Rating and saving

| What you see | Reason | What to do |
|---|---|---|
| You are asked for a rater at the start | The module has none | Enter one, or open it read-only |
| The window is read-only and does not save | “Read only” is checked, there is no rater, or you opened an earlier record | Follow the line at the top of the window |
| `Rating schema differs from the current module` | The options, the text or the number of the rating items or tags changed after the item was rated | Open it from “Existing QC records”, or change the options back |
| Old scores are gray buttons | The value is no longer among the options | Choose a present value and save, or add the old option again |
| “Not saved: this item was already saved in another window” | The same rater rated the item in two places | Compare both and choose one ([section 7.3](07-run-qc.md#73-how-ratings-are-saved)) |
| “Another EasyQC is writing ratings of this project” | It was not its turn within 3 seconds | Save again; if it happens often, check the speed of the network drive |
| You want an earlier score back | It was changed | Open “Rating history” of the item; it has the values before and after every change ([section 7.3](07-run-qc.md#73-how-ratings-are-saved)) |
| The times of opening and leaving are not in the rating file yet | The disk is full, you may not write there, or another program uses the file | No rating is lost. Solve the problem; the times are written when you leave the item or close the window |
| `leave` is empty in the rating history | You have not left the item since the save, or EasyQC ended unexpectedly | Nothing; all saved ratings are there |
| Some items are missing in the queue | The filter of the module leaves them out | “View list” on the module page |

## 12.5 Results

| What you see | Reason | What to do |
|---|---|---|
| A rating you just saved is not there | The page was not refreshed | F5 |
| Items are missing in the long view | It only has rated items | Switch to the wide view |
| The master list shows no rating columns | They are hidden by default | Tick them under “Columns”, or look at the page “QC results” |
| “These Python columns still have the values of their last run” | Ratings or the list changed; Python columns do not run by themselves | Choose “Run again” ([section 8.3](08-results.md#where-a-new-column-goes)) |
| “Something is wrong with these added columns” | A column they use is gone, the list has a column of the same name, or a row cannot be computed | Choose “Show…” to see the reason, then “Change…” or “Delete…” |
| `MIN` or `AVERAGE` “requires numeric values” | Ratings are stored as text | `VALUE([…])` |
| The exported CSV shows wrong characters in Excel | Excel does not open it as UTF-8 by default | “Data › From Text/CSV”, then UTF-8 |
| A column used by a result link is not in the results table | The list does not have it, often after cloning a project without its list | Import a list with these columns, or change the association; clear its check mark to do without it for now |
| Rows match several sources, and the association cannot be applied | One target row has several sources | Choose a discriminator column ([section 8.5](08-results.md#85-result-associations-use-data-from-another-row)) |
| You check functional images and need ratings or paths of the structural image | They are in another row | Set up a result association ([section 8.5](08-results.md#85-result-associations-use-data-from-another-row)) |
| The columns of a result association are empty | Nothing matched, the source is not rated yet, or the rater has changed | Read how many target rows match the source group, and choose the rating columns again |

## 12.6 Projects and sharing

| What you see | Reason | What to do |
|---|---|---|
| EasyQC says that the settings file, module files or the list file is missing | Files of the project were deleted or moved | Put a backup back and choose “Refresh project”; without one, see [When files were deleted or moved](09-mechanisms.md#when-files-were-deleted-or-moved) |
| A project cannot be imported | You chose the wrong folder, or `settings_*.json` is missing, damaged or there more than once | Choose the folder `easyqc_<project name>` itself; restore the file from a backup |
| Project settings must use schema_version 3 | The project was made by a very old version | Convert it as described in [migrating old projects](../../migration.md) (in Chinese); a backup is made first |
| “The project settings were changed before this save began” | Another EasyQC or another program changed the file | Press Ctrl+R to read it again, then repeat the change |
| Images do not open on another computer | The constants still hold the paths of the old one | Change the constants. If data and project move together, start the paths from `{project_dir}` and you never have to change them ([section 3.4](03-projects-constants.md#34-constants)) |
| Constants use each other in a circle, or `{…}` is left in a command | Constants refer to each other, or a name is misspelled | Look at “Actual value” on the page “Constants”; mistakes are orange ([section 3.4](03-projects-constants.md#34-constants)) |
| Another account cannot write to a shared project | The permissions of the folder | `chmod -R g+rw easyqc_<project name>` |

## 12.7 Reporting a problem

When you open an issue on GitHub, state the version of EasyQC (`--version`), your system, what you did and what you saw, and attach the log of that day ([section 9.9](09-mechanisms.md#99-logs-size-and-speed) says where it is). Before you send them, check logs and screenshots for paths and identifiers that must not become public.
