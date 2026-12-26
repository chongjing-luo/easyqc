# 参与开发

这个仓库的开发流程：**分支 → 提交 → Pull Request → 自动测试 → 合并 → 打标签发版**。
命令都在仓库根目录（`easyqc/`）执行。

## 1. 分支

- `main` 是默认分支，应当始终是可以发布的状态。**不直接往 `main` 上提交。**
- 每件事开一个分支，从最新的 `main` 出发：

  ```bash
  git switch main && git pull
  git switch -c feature/名字      # 新功能
  git switch -c fix/名字          # 修复
  ```

  其他前缀：`chore/`（构建、仓库杂务）、`docs/`（只改文档）。
- 一件事一个分支，做完就删。

## 2. 提交

- 提交前先看 `git status`，只加这次改动涉及的文件。同一台机器的工作树里可能同时有别人没提交的改动：

  ```bash
  git status
  git add 路径/文件.py
  git commit -m "feat(模块): 一句话说清做了什么"
  ```

- 提交标题的格式是 `类型(范围): 说明`。类型有 `feat`、`fix`、`test`、`docs`、`chore`、`refactor`、`build`、`ci`。
- 一个提交只做一件事；修复类的提交写清现象和原因。
- 跑过测试再提交（见下文“跑测试”）。
- 不提交运行数据和密钥：`projects.json`、`settings_*.json`、日志、`.env`。

## 3. Pull Request

  ```bash
  git push -u origin 分支名
  ```

推送后在 GitHub 上打开这个分支，新建 Pull Request（目标 `main`），按模板填写。

打开或更新 PR 会自动触发 **Qt platform verification**（`.github/workflows/qt-platform.yml`），在四个环境上跑产品的测试：

- Ubuntu 22.04 x86_64
- Ubuntu 24.04 x86_64
- Windows Server 2022 x64
- macOS 15 arm64

**四个都必须通过。**

安装包工作流（`.github/workflows/native-installers.yml`）不在 PR 上跑，它只在手动运行或推送 `v*` 标签时触发。打包的合同测试（`tests/test_packaging_tools`、`tests/test_scripts/test_native_installer_*.py`、`test_build_portable_archive.py`、`test_publish_release_assets.py`）也只在那时才跑，所以**改了打包、构建或工作流相关的东西，合并前在这个分支上手动运行一次安装包工作流**（Actions → Native installers → Run workflow，分支选当前分支，版本可以留空）。手动运行会发布到“最新构建”这个预发布 Release，想要一个能下载给别人试的版本也是这么做。

镜像工作流（`.github/workflows/docker-image.yml`）同样不在 PR 上跑，触发方式相同：推送 `v*` 标签或手动运行。

## 4. 合并

- 四个环境都通过、看过改动之后合并。用 **Create a merge commit**：它保留原有提交的哈希，台账和讨论里引用的提交号不会变。
- 合并后更新本地的 `main`，删掉本地分支（远端分支由仓库设置自动删除）：

  ```bash
  git switch main && git pull
  git branch -d 分支名
  ```

- 推送到 `main` 会再触发一次平台测试。

## 5. 发版

1. 确认 `main` 上最近一次平台测试是通过的。
2. 改版本号，两处必须一致：`easyqc.py` 的 `EASYQC_VERSION` 和 `utils/__init__.py` 的 `__version__`（`tests/test_utils/test_version_consistency.py` 守着这一点）。`tests/test_scripts/test_qt_entry.py` 里也写死了版本号，要一起改。按第 1–4 步把这个改动合进 `main`。
3. 在最新的 `main` 上打带说明的标签并推送：

   ```bash
   git tag -a v1.4.1 -m "EasyQC 1.4.1"
   git push origin v1.4.1
   ```

   标签里的版本号必须和源码里的一致，工作流会校验。
4. 推送标签会触发安装包工作流：每一行构建安装包和开箱即用的压缩包，各自安装或解压后启动验证；全部通过后，`publish` 任务把压缩包、安装包、`SHA256SUMS` 和清单挂到这个标签的 Release 上，并把下载说明写进 Release 的正文。
5. 同一次推送也触发镜像工作流：在 GitHub 上构建 Docker 镜像、验证，发布到 `ghcr.io/chongjing-luo/easyqc:<版本>` 和 `:latest`，再删掉本地副本、从仓库拉回来验证。
6. 到 Releases 页面补写更新说明。脚本写的下载说明在 `<!-- easyqc:assets:start -->` 和 `<!-- easyqc:assets:end -->` 之间，每次发布只替换这一段；写在它外面的内容会保留。

要记住的三件事：

- **标签推出去以后不要挪。** 要再发一次就升版本号。（`latest-build` 是例外：它是手动运行发布的“最新构建”，每次都会被移到新的提交。）
- **重跑旧的运行，用的是旧提交。** 代码改了就要重新触发。
- **手动运行安装包工作流会发布到“最新构建”。** 那是个预发布 Release，每次覆盖；正式版 Release 不受影响。手动运行镜像工作流发布的是 `<版本>-<提交号>` 和 `edge`，不覆盖已发布的 `<版本>` 和 `latest`。macOS 的运行器常排不上队，这时在运行页点 Re-run failed jobs 就行，其余平台不用重编。

## 跑测试

```bash
.venv/bin/python scripts/run_test_matrix.py            # 全部：非 GUI 和 GUI 两组
.venv/bin/python -m pytest tests/test_core/            # 只跑一部分
```

在多人共用的机器上，给测试一个隔离的环境，免得写进真实的配置和日志：

```bash
XDG_CONFIG_HOME=$(mktemp -d) XDG_STATE_HOME=$(mktemp -d) XDG_CACHE_HOME=$(mktemp -d) XDG_DATA_HOME=$(mktemp -d) \
EASYQC_LOG_DIR=$(mktemp -d) PYTHONDONTWRITEBYTECODE=1 \
.venv/bin/python scripts/run_test_matrix.py
```

## 看持续集成的结果

- 运行页面和各个作业页面底部的 **Annotations** 是公开的，不登录也能看；作业日志要登录。
- 安装包工作流和镜像工作流失败时，失败原因（哪些测试失败、日志的最后几十行）会写进注解。
