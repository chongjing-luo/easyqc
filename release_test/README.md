# 发布测试

自动测试（`tests/`）在 GitHub 的机器上跑，那里没有看图软件，也没有真实的屏幕。发布前还要在真实的 Linux、Mac 和 Windows 电脑上，用打包好的程序走一遍文章的案例，打开说明书里的每条命令。这个文件夹就是做这件事的。

## 一圈怎样走

```text
   ① 改代码、说明书 ──→ ② Pull Request：四个平台自动测试 ──→ ③ 合并，运行 Native installers
        ↑                                                         │  同一个提交产出：
        │ 不通过：改完重来                                         │  安装包和测试包
        │                                                         ↓
   ⑥ 审计：通过才打标签 ←── ⑤ compare.py 把几台并排 ←── ④ 三台电脑各测一遍，交回一个压缩包
        │
        ├──→ ⑦ 正式发布；时间和版本写回说明书 6.13 节、“核对情况”和文章的补充材料
        └──→ ⑧ 命令或示例项目变了：示例数据 easyqc-isyb 也发新版本
```

| 步骤 | 做什么 | 通过的标准 |
|---|---|---|
| ② | `scripts/run_test_matrix.py`，GitHub 自动跑 | 四个平台都通过 |
| ③ | Actions → Native installers → Run workflow，发布到“最新构建” | 安装包和 `…-test-kit.zip` 都在 |
| ④ | 按 [kit/GUIDE.zh-CN.md](kit/GUIDE.zh-CN.md) 测，交回 `EasyQC-<版本>-results-<系统>.zip` | 每台都跑完，图都看过 |
| ⑤ | `python release_test/compare.py *.zip --output comparison.md` | 三台导出的结果表相同 |
| ⑥ | 逐条看没通过的，分清是谁的问题（见下） | EasyQC 自己的问题都改好 |
| ⑦ | 改版本号的提交已经测过，就在同一个提交上打标签 | — |
| ⑧ | `python release_test/build_projects.py --output-dir 文件夹`，放进数据集再发布 | 数据集的检查通过 |

**没通过的，分三类处理：**

| 是谁的问题 | 怎样看出来 | 怎么办 |
|---|---|---|
| EasyQC | 在终端里运行同一条命令是好的 | 回到 ①，补一个自动测试，再改 |
| 看图软件 | 在终端里也一样 | 写进说明书：那一节的提示，或[常见问题](../docs/manual/zh-CN/11-faq.md) |
| 测试包 | 图拍早了、拍偏了、等错了窗口 | 改 `kit/`，下一版生效；这一版由测试者写明 |

## 命令只写一次

说明书第 6 章的命令、示例项目里的模块、测试时运行的命令，是同一份：[kit/viewer_modules.json](kit/viewer_modules.json)。一条命令要么三个系统共用一段文字，要么分 `linux`、`mac`、`windows` 三段。

改一条命令：先改这个文件，再把同样的文字放进中英文两页的代码块。`tests/test_release_test` 逐字比较，漏了哪一处会说出来。所以说明书上写的，就是测过的。

文章案例的常量、命令和代码在 `kit/case/`，照文章写；说明书第 2 章显示同样的文字，测试也逐字比较。

## 文件夹

```text
release_test/
├── kit/                   测试包的内容，拿到各台电脑上
│   ├── run_test.py        入口：check、run、report、clean
│   ├── inside.py …        在 EasyQC 里运行的几个部分
│   ├── viewer_modules.json、module_files.py    说明书的命令
│   ├── case/              文章的案例：常量、命令、评分、参考结果
│   └── files/             导入用的小表格
├── project/               示例项目的名单、模块、关联和几条示例评分
├── build_kit.py           做出测试包，由 Native installers 调用
├── build_projects.py      做出三个系统的示例项目，给数据集 easyqc-isyb
└── compare.py             把几台电脑的结果并排
```

影像、纤维束、图片和网页不放在这个仓库，都在示例数据 [easyqc-isyb](https://github.com/chongjing-luo/easyqc-isyb) 里。测试包和它解压在一起用，要 1.1.0 或更新的版本。

## 测试的文件放在哪里

每个版本一个文件夹，互不覆盖。

**在测试的电脑上**，全部在示例数据 `ISYB` 里：`ISYB/easyqc_test_<版本>/results_<系统>/`。完整的树在[测试说明](kit/GUIDE.zh-CN.md)的第 2 节。测完运行 `run_test.py clean`，删掉测试时建的项目和场景。

**收回来以后**，每个版本留这几个文件就够了，解压出来的都可以删：

```text
releases/<版本>/
├── EasyQC-<版本>-results-linux.zip
├── EasyQC-<版本>-results-mac.zip
├── EasyQC-<版本>-results-windows.zip
├── comparison.md          compare.py 生成
└── audit.md               审计：哪些通过，没通过的是谁的问题、怎样处理
```

测试结果不放进这个仓库：里面有电脑的路径和屏幕截图。
