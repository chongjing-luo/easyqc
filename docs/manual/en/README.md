# EasyQC user manual

<p>English | <a href="../zh-CN/README.md">简体中文</a></p>

You can also read this inside EasyQC: choose “Documentation” at the bottom left, or press F1. There you can search everything.

## I. Get to know EasyQC

- [1 Introduction](../../../README.md): what EasyQC does, what you can view, how to get it, what the example data contains. This is the README of the repository
- [2 Quick start](02-quickstart.md): how it works, then the example data step by step: create a project, import the list, three modules, mark the images that pass, export

## II. Every part explained

In the order of the work: prepare (3, 4), configure (5, 6), rate (7), results (8).

- [3 Projects and constants](03-projects-constants.md): create, import and clone projects; how to set paths; moving to another computer and sharing
- [4 QC lists and tables](04-lists.md): four import sources; tidying and writing the list; filtering, sorting, new columns
- [5 QC modules](05-modules.md): which items, what to rate, how to write commands; when a program is not found; debugging; software versions
- [6 Viewers and cases](06-viewers.md): every program from its shortest command, step by step, with real pictures: Freeview, MRIcroGL, wb_view, FSLeyes, ITK-SNAP; white matter (mrview, Surf Ice, DSI Studio); folders, pictures and web pages; conda and Docker; plots from your own code
- [7 Rating](07-run-qc.md): the QC window, how ratings are saved, rating history, read only and review, several raters
- [8 Results](08-results.md): find missing ratings, compare raters, export; [result associations](08-results.md#85-result-associations-use-data-from-another-row) bring the ratings of a structural image to the functional image
- [9 Other mechanisms](09-mechanisms.md): windows, settings, function library, work journal, data files and safety

## III. Worked example

- [10 From the example data to an inclusion list](10-worked-example.md): the whole process with the ISYB example data: three modules, five rating items, one rule

## IV. Help

- [11 Installation](11-install.md): installers for three systems, source code; differences between the systems; upgrade and uninstall
- [12 FAQ](12-faq.md): find the reason and the solution by what you see
- [13 Formulas and functions](13-formula.md): how to write formulas, and all 41 functions
- [14 Quick reference](14-reference.md): command line, shortcuts, English and Chinese names, rules for names

## About this manual

It describes the versions after EasyQC 1.4.0. In 1.4.0 itself some windows look different.

One example is used throughout: five subjects (`001`–`005`) of the ISYB dataset with one T1 image and one resting-state image each, already processed with FreeSurfer, CCS and the HCP pipelines. The finished project is called `easyqc_ISYB`. The data and the project will be published separately. The names of modules and columns and the criteria from 0 to 3 come from this project. Paths are written as `/data/ISYB/…`; put in your own. The pictures of the viewers were made by opening this data; the ratings in the pictures are simulated.

If something in this manual is unclear, tell us in the [GitHub Issues](https://github.com/chongjing-luo/easyqc/issues).
