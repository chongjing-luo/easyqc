# EasyQC user manual

<p>English | <a href="../zh-CN/README.md">简体中文</a></p>

You can also read this inside EasyQC: choose “Documentation” at the bottom left, or press F1. There you can search everything.

## I. Get to know EasyQC

- [1 Introduction](../../../README.md): what EasyQC does, what you can view, how to get it, what the example data contains. This is the README of the repository
- [2 Quick start](02-quickstart.md): how it works, then the example data step by step: create a project, import the list, three modules, mark the images that pass, export

## II. Every part explained

In the order of the work: prepare (3, 4), configure (5, 6), rate (7), results (8).

- [3 Projects and constants](03-projects-constants.md): [create, import](03-projects-constants.md#32-create-open-and-import) and [clone](03-projects-constants.md#33-clone-a-project) projects; [how to set paths](03-projects-constants.md#34-constants); [moving to another computer](03-projects-constants.md#36-back-up-move-and-share) and [sharing](03-projects-constants.md#35-several-people-in-one-project)
- [4 QC lists and tables](04-lists.md): [four import sources](04-lists.md#42-import-sources), [lists from code](04-lists.md#43-build-the-list-with-code); [tidying](04-lists.md#44-preview-and-tidy-up) and [writing](04-lists.md#45-write-to-the-master-qc-list) the list; [filtering, sorting](04-lists.md#46-filter-sort-and-choose-columns), [new columns](04-lists.md#47-new-columns)
- [5 QC modules](05-modules.md): [which items](05-modules.md#53-which-items-to-check), [what to rate](05-modules.md#54-what-to-rate), [how to write commands](05-modules.md#55-how-to-write-a-command); [when a program is not found](05-modules.md#57-how-programs-are-found-and-how-they-get-their-environment); [debugging](05-modules.md#58-the-debug-window); [software versions](05-modules.md#59-record-software-versions)
- [6 Viewers and cases](06-viewers.md): every program from its shortest command, step by step, with real pictures: [Freeview](06-viewers.md#62-freeview), [MRIcroGL](06-viewers.md#63-mricrogl), [wb_view](06-viewers.md#65-connectome-workbench-wb_view), [FSLeyes](06-viewers.md#66-fsleyes), [ITK-SNAP](06-viewers.md#67-itk-snap); [white matter](06-viewers.md#68-white-matter-mrview-surf-ice-dsi-studio) (mrview, Surf Ice, DSI Studio); [folders, pictures and web pages](06-viewers.md#69-folders-pictures-and-web-pages); [conda and Docker](06-viewers.md#610-conda-environments-and-docker); [plots from your own code](06-viewers.md#612-plots-from-your-own-code)
- [7 Rating](07-run-qc.md): [the QC window](07-run-qc.md#72-the-qc-window), [how ratings are saved](07-run-qc.md#73-how-ratings-are-saved), [rating history](07-run-qc.md#rating-history-when-you-looked-and-what-you-changed), [read only](07-run-qc.md#74-read-only) and [review](07-run-qc.md#75-review-from-the-tables-back-to-the-images), [several raters](07-run-qc.md#77-several-raters)
- [8 Results](08-results.md): [find missing ratings](08-results.md#83-common-tasks), [compare raters](08-results.md#84-compare-raters), [export](08-results.md#86-export); [result associations](08-results.md#85-result-associations-use-data-from-another-row) bring the ratings of a structural image to the functional image
- [9 Other mechanisms](09-mechanisms.md): [windows](09-mechanisms.md#91-interface-and-windows), [settings](09-mechanisms.md#92-settings-for-all-projects-on-this-computer), [function library](09-mechanisms.md#93-function-library-your-own-functions-in-formulas), [work journal](09-mechanisms.md#94-the-work-journal-what-was-done-and-how), [data files](09-mechanisms.md#95-project-files) and [safety](09-mechanisms.md#97-how-files-are-written-safely)

## III. Worked example

- [10 From the example data to an inclusion list](10-worked-example.md): the whole process with the ISYB example data: three modules, five rating items, one rule; [download the example data](10-worked-example.md#download)

## IV. Help

- [11 Installation](11-install.md): [installers and archives](11-install.md#112-install-easyqc) for three systems, [source code](11-install.md#113-install-from-source); [differences between the systems](11-install.md#115-differences-between-the-three-systems); [upgrade and uninstall](11-install.md#116-upgrade-data-folder-and-uninstall); [Docker](11-install.md#117-run-easyqc-in-docker)
- [12 FAQ](12-faq.md): find the reason and the solution by what you see, such as [images that do not open](12-faq.md#123-opening-images) or [problems with saving](12-faq.md#124-rating-and-saving)
- [13 Formulas and functions](13-formula.md): [how to write formulas](13-formula.md#131-how-to-write-a-formula), [all 41 functions](13-formula.md#134-functions), [common examples](13-formula.md#135-common-formulas)
- [14 Quick reference](14-reference.md): [command line](14-reference.md#141-command-line), [shortcuts](14-reference.md#142-shortcuts), [English and Chinese names](14-reference.md#143-english-and-chinese-names), [rules for names](14-reference.md#144-rules-for-names)

## About this manual

It describes the versions after EasyQC 1.4.1. In 1.4.1 itself some windows look different.

One example is used throughout: five subjects (`001`–`005`) of the ISYB dataset with one T1 image and one resting-state image each, already processed with FreeSurfer, CCS and the HCP pipelines. The finished project is called `easyqc_ISYB_linux`. You can [download the data and the project](https://github.com/chongjing-luo/easyqc-isyb/releases/latest); [section 10.1](10-worked-example.md#download) says how. The names of modules and columns and the criteria from 0 to 3 come from this project. Paths are written as `/data/ISYB/…`; put in your own. The pictures of the viewers were made by opening this data; the ratings in the pictures are simulated.

If something in this manual is unclear, tell us in the [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues).
