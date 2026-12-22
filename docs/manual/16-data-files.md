# 16 数据文件与数据安全

EasyQC 的全部项目数据是项目文件夹中的普通文件：CSV 和 JSON，可以用文本编辑器、Excel、R 或 Python 读取。EasyQC 在本机运行，不使用数据库，不联网。

## 16.1 项目文件夹

```text
easyqc_demo/
├── settings_demo.json            项目设置
├── modules/                      模块，每个模块一个 JSON 文件
├── Table/
│   ├── easyqc_all.csv            质控总名单
│   └── easyqc_all.csv.types.json 名单各列的类型
├── RatingFiles/                  评分
│   └── T1_QC/
│       └── rater1/
│           ├── T1_QC-rater1-sub-01_ses-01.json
│           └── T1_QC-rater1-sub-02_ses-01.json
└── journal.json                  工作日志
```

| 文件 | 内容 | 说明 |
|---|---|---|
| `settings_项目名.json` | 常量、模块列表、本项目的名单代码模板和新增列代码模板、结果关联规则 | 项目文件夹中只能有一个 |
| `modules/*.json` | 每个模块的完整配置 | 文件名是模块的内部编号；导出模块得到的也是这种格式 |
| `Table/easyqc_all.csv` | 质控总名单 | UTF-8，第一行是列名 |
| `Table/easyqc_all.csv.types.json` | 各列的类型和空值信息 | 与 CSV 一起保留，保证 `01` 这类文本编号重新打开后仍是文本 |
| `RatingFiles/模块名/质控员/*.json` | 每条评分一个文件 | 文件名为 `模块名-质控员-easyqcid.json` |
| `journal.json` | 工作日志 | [第 15 章](15-journal.md) |

图像数据不在项目文件夹中。名单和常量中记录的是图像的路径。

## 16.2 评分文件

一个评分文件保存一位质控员对一个条目在一个模块中的评分，以及保存时的模块配置。下面是一个例子，文件为 `RatingFiles/T1_QC/rater1/T1_QC-rater1-sub-01_ses-01.json`：

```json
{
    "name": "T1_QC",
    "label": "T1 结构像",
    "rater": "rater1",
    "easyqcid": "sub-01_ses-01",
    "watch_mode": false,
    "tags": {
        "1": {
            "label": "需要复核",
            "value": false
        }
    },
    "scores": {
        "1": {
            "label": "质量",
            "num": "差,一般,好",
            "num_": "差,一般,好",
            "value": "好"
        }
    },
    "code": "fsleyes {DATA_ROOT}/{easyqcid}/T1w.nii.gz",
    "interper": "direct",
    "control": true,
    "select_filter": null,
    "qc_filter": null,
    "showing": true,
    "code_exe": {
        "0": "fsleyes /data/study/sub-01_ses-01/T1w.nii.gz"
    },
    "viewer_record": {
        "time": "2026-12-17 16:03:52",
        "software": [
            {
                "name": "FSLeyes",
                "version": "1.13.0"
            }
        ]
    },
    "easyqc_version": "1.4.0",
    "time": "2026-12-17 16:04:15",
    "notes": "无明显问题",
    "button": {},
    "schema_version": 3
}
```

| 字段 | 内容 |
|---|---|
| `name`、`label`、`rater`、`easyqcid` | 模块名、显示标签、质控员、条目 |
| `scores` | 各评分项：显示名称（`label`）、输入的选项写法（`num`）、展开后的按钮（`num_`）和评分值（`value`）。`num` 为 `0-4` 时 `num_` 为 `0,1,2,3,4` |
| `tags` | 各标签的名称和是否勾选 |
| `notes`、`time` | 备注和保存时间。`time` 是本机的本地时间，不带时区；其他工具写入的带 `Z` 或时区偏移的时间读入时换算成本机本地时间 |
| `code`、`interper` | 保存时的命令模板和执行方式。`interper` 取 `direct`（直接执行）或 `shell`，缺少时按 `direct` |
| `code_exe` | 评这一条时实际运行的命令，按顺序从 0 编号。没有打开查看器时为 `null` |
| `viewer_record` | 当时怎样看的图：`time` 为打开查看器的时间；`software` 为所选的软件版本，由用户填写，没选时没有这一项；`failed` 列出启动后立即出错的命令编号和退出码，例如 `{"0": 127}`；`from_debugger` 为 `true` 表示命令是在调试窗口中运行的。没有打开查看器时没有这个字段 |
| `easyqc_version` | 评分时 EasyQC 的版本 |
| `control` | "重新启动前关闭由 EasyQC 管理的查看器"是否勾选 |
| `qc_filter` | 模块的"质控名单"筛选；`null` 表示未设置，检查全部条目 |
| `select_filter` | 旧版 EasyQC 的文字筛选写法，读入时转换成 `qc_filter`；新模块为 `null` |
| `watch_mode` | 只读查看模式；为 `true` 时质控窗口只能查看、不能保存 |
| `showing`、`button` | 内部使用的显示状态，保持原样即可 |
| `schema_version` | 文件格式版本，当前为 3 |

文件中保存了保存时的模块配置，因此模块修改或删除后，"已有质控记录"仍能按当时的配置打开。

`code_exe`、`viewer_record` 和 `easyqc_version` 说明这些评分是在什么条件下给出的。重新打开已评分的条目，评分项和标签都没有改、只改了备注时，这三项保持不变；改了评分项或标签，才换成这一次的。如果这一次没有打开查看器，`code_exe` 和 `viewer_record` 仍是上一次看图的记录。

1.4.0 及以前版本保存的评分文件可能没有 `viewer_record` 和 `easyqc_version`，照常读取。

同一条目、同一模块、同一质控员只有一个文件。重新保存即覆盖，不保留修改历史。需要保留历史时，定期备份项目文件夹，或用 Git 等版本管理工具管理项目文件夹。

## 16.3 写入的安全性

- **原子写入**：所有文件先写入临时文件，完整写好后再替换原文件。保存过程中断电或程序崩溃时，原文件保持完整，最多丢失最后一次保存。
- **写锁**：评分写入时使用项目级的写锁（`RatingFiles/.easyqc-rating-write.lock`），两个 EasyQC 同时保存时，后一个等待前一个写完；等待超过 3 秒才报错，文件保持完整，重试即可。
- **评分不互相覆盖**：保存评分前，检查这个评分文件是否在当前窗口读取之后被另一个窗口或另一个 EasyQC 保存过。被保存过时不直接覆盖，由用户选择保留哪一份（[第 11 章](11-run-qc.md) 11.3 节）。
- **版本检查**：修改名单和项目设置前，检查磁盘上的文件是否在 EasyQC 读取后被其他程序改过。被改过时，新增类操作自动重新读取后执行，修改和删除类操作报错，按 Ctrl+R 重新读取后再操作。
- **整体校验**：导入、写入名单、复制项目时先完整检查，任何一项不通过都不写入。
- **评分与名单分开**：删除名单的行或列、删除模块，都不删除评分文件。

## 16.4 备份与迁移

备份时复制整个项目文件夹，保持其中的结构不变。复制前关闭正在评分的质控窗口。

迁移到另一台电脑或另一个位置：

1. 复制项目文件夹；
2. 在新位置"导入项目"（[第 4 章](04-projects.md)）；
3. 修改常量中的路径；
4. 确认新电脑上装有模块命令用到的查看器。

本机的模板（常量模板、模块模板、自定义函数、名单代码模板、填过的软件版本）不在项目文件夹中，需要时另外复制（[第 14 章](14-settings.md)）。

## 16.5 在其他软件中读取数据

| 需要 | 方法 |
|---|---|
| 汇总的评分表 | "质控结果"导出 CSV（[第 13 章](13-results.md)） |
| 名单 | `Table/easyqc_all.csv`；用 Excel 打开时把编号列设为文本，避免 `01` 变成 `1` |
| 单条评分的全部信息 | 读取 `RatingFiles/` 中的 JSON 文件 |

在 EasyQC 之外修改 `easyqc_all.csv` 后，CSV 与类型记录可能不一致，EasyQC 打开时报错。外部修改名单的方法：把修改后的表另存为新文件，在"质控名单导入"中导入，选择合适的写入方式。

## 16.6 日志

EasyQC 的运行日志和查看器命令的输出日志保存在本机 EasyQC 数据目录的 `logs/` 中。运行日志保留 30 天，命令输出日志保留 14 天。质控窗口的调试窗口中可以直接打开命令输出日志（[第 11 章](11-run-qc.md)）。

## 16.7 规模

- 质控总名单通常不超过约 100,000 行；在 Ubuntu 上用 100,000 行 × 300 列的合成数据测试，筛选、排序和新增列都在预设时间内完成，建议内存 16 GB 以上（真实数据的列类型和内容不同，结果可能不同）；
- 更大的数据按批次或模态分成几个项目。
