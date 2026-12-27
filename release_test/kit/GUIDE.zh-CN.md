# EasyQC 发布测试：给测试者的说明

您在一台 Linux、Mac 或 Windows 电脑上测试**发布包里的 EasyQC**。测试者可以是 AI，也可以是人。三个系统测同样的内容，结果用来决定这个版本能不能发布，也用来写论文的补充材料和说明书。所以只写看到的，没测到的就写没测到。

| 部分 | 测什么 |
|---|---|
| start | EasyQC 连续打开 5 次，各用几秒 |
| case | 文章的案例：新建项目 → 名单 → 3 个模块 → 评 15 条 → 关联 → `passQC` → 导出，与参考结果逐格比较 |
| functions | 文章提到的其他功能，29 项 |
| viewers | 说明书第 6 章的每条命令：打开、换下一条、关闭，记时间、截图、有没有程序留下 |

[COVERAGE.zh-CN.md](COVERAGE.zh-CN.md) 列出文章里的每个功能由哪一步测。

## 1. 规则

1. 用发布包，不用源码。版本要和测试包的一致，`check` 会核对。
2. 不要打开、改动电脑主人自己的 EasyQC 项目，不要关掉他正在运行的程序。测试用单独的数据文件夹。
3. 许可协议、系统权限、需要密码的安装，请电脑主人自己点。
4. 自动部分会占用屏幕。**先问主人现在能不能跑**；运行时不动鼠标键盘，关掉会弹窗的程序，桌面上不留私人内容。
5. 不改测试脚本来让它通过。脚本本身有错时，写下错在哪里、怎么改的，并保留原来的结果。

## 2. 文件放在哪里

所有东西都在一个 `ISYB` 文件夹里，位置固定：

```text
ISYB/                                    路径里不要有空格和中文；Windows 建议 C:\ISYB
├── BIDS/ SUBJECTS_DIR/ HCP_DIR/ …       ┐
├── viewer_examples/                     │ 示例数据 EasyQC-ISYB.zip，1.1.0 或更新
├── easyqc_ISYB_<系统>/                  │
├── easyqc_viewers_<系统>/               ┘
├── easyqc_test_<版本>/                  测试包（EasyQC-<版本>-test-kit.zip）
│   ├── programs_<系统>.json             看图软件的位置和版本，check 生成，可以手改
│   ├── results_<系统>/                  结果
│   └── EasyQC-<版本>-results-<系统>.zip  交回的就是这一个文件
└── easyqc_demo_auto/                    测试时建的项目，clean 会删掉
```

不同版本的测试包各有自己的文件夹，互不影响。

## 3. 准备

1. 下载 [示例数据](https://github.com/chongjing-luo/easyqc-isyb/releases/latest)，解压得到 `ISYB`。已有 `ISYB` 的，复制一份来测；里面没有 `viewer_examples` 的是旧版本，要重新下载。
2. 在 EasyQC 的 [Releases](https://github.com/chongjing-luo/easyqc/releases) 里，下载同一个版本的安装包和 `…-test-kit.zip`，后一个解压进 `ISYB`。
3. 安装 EasyQC。记下安装和第一次打开时系统给的警告。
4. 装好看图软件（说明书 [6.1 节](https://github.com/chongjing-luo/easyqc/blob/main/docs/manual/zh-CN/06-viewers.md)），缺的可以跳过。**每个先手动打开一次**，处理掉首次启动的提问：ITK-SNAP 选不检查更新；双击一个 `.png` 和一个 `.html`，选好默认程序。
5. Python 3.9 或更新，不用装别的包。

各系统另外要做的：

- **Linux**：`sudo apt install wmctrl`。在能直接打开 `freeview` 和 `wb_view` 的终端里运行。您还开着别的桌面（本机屏幕、VNC）时，先关掉那边的文件管理器和浏览器，否则文件夹和网页会开到那边。
- **macOS**：“系统设置 › 隐私与安全性”里，给终端打开“屏幕录制”和“辅助功能”，然后重开终端。电脑不要锁屏。
- **Windows**：Freeview 和 FSLeyes 装在 WSL 里。用普通的命令提示符或 PowerShell 运行，不要用管理员身份，也不要用 Git Bash。

## 4. 运行

在 `ISYB/easyqc_test_<版本>` 里（Windows 上 `python3` 写成 `python`）：

```bash
python3 run_test.py check
```

核对它列出的版本、数据和看图软件；位置不对的、空着的版本号，在 `programs_<系统>.json` 里改好。MATLAB 和 DSI Studio 默认不测，要测就把位置填进去。然后：

```bash
python3 run_test.py run
```

四个部分依次运行，20–40 分钟。EasyQC 不在平常的位置时，在最后加 `--app 路径`。只重做一部分：

```bash
python3 run_test.py run --parts viewers --only V_itksnap_1_image,V_mrview_1_image
```

`functions` 要用到 `case` 建的项目，所以先有 `case`。

**有步骤失败时**：看 `results_<系统>/results.json` 里这一步的 `error` 和 `trace`、名字带 `failure` 的图，和 `logs_<部分>/`。先单独重做一次，再在终端里直接运行同一条命令，分清是看图软件、测试脚本还是 EasyQC 的问题。

## 5. 看图

`results_<系统>/judgement.csv` 每行是一张图，`should_show` 写着应该看到什么。**逐张打开看**，在 `result (pass/fail)` 填 `pass` 或 `fail`，不对的写 `remark`：

- 是不是这一条的图像，换条目后有没有变；
- 叠加的东西在不在：掩膜、皮层轮廓、脑区颜色、纤维、功能连接图；
- 有没有黑屏、空窗口、报错的小窗口，图像有没有铺满它的位置。

`checkSFC` 刚打开时皮层是灰的，下方列出功能连接图，就算对。名字以 `_plain` 结尾的模块不带 `-style Fusion`，只用来比较打开时间。

## 6. 脚本做不到的

能操作屏幕时，或请主人动手，做一遍下面几件，结果写进报告：双击图标打开 EasyQC；用“浏览…”选文件、用“导出…”存文件；在质控窗口里用数字键打分、Ctrl+Enter（Mac 为 ⌘+回车）保存并下一个；在模块列表里拖动一行；把主窗口拉窄、最大化、还原。Mac 有两块屏幕时，鼠标放在第二块屏幕上，用 Freeview 连续换几条。

## 7. 交回

在 `results_<系统>/report.md` 的 “Remarks of the tester” 里写明：每个失败的原因、没测的内容和原因、对电脑做过的改动。然后：

```bash
python3 run_test.py report
```

交回它生成的 `EasyQC-<版本>-results-<系统>.zip`。最后可以清理，结果会留着：

```bash
python3 run_test.py clean
```

## 8. 已知的情况

- 文件夹、图片和网页由系统打开，EasyQC 关不掉，报告里写 “handed over to the system”，不算失败。测完手动关掉。
- 时间从点击算起，到窗口出现、到画面连续 3 秒不再变化（不含这 3 秒）；Freeview 载入皮层面时中间会停顿，等 8 秒。看图软件第一次打开比之后慢，两次分开记。wb_view 的场景等到它报告读完为止。
- 案例里的分数是给定的，只为测试软件，不代表图像质量。
