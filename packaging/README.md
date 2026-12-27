# 打包

三个系统的安装包和压缩包来自同一份源码，差别只在冻结和打包的容器。

| 目标 | 产物 | 工具 | 装到哪里 |
|---|---|---|---|
| Ubuntu 22.04、24.04（x86_64） | `EasyQC-<版本>-linux-x86_64.deb` | PyInstaller、`dpkg-deb` | `/opt/easyqc`，命令 `easyqc` |
| Windows 11（x86_64） | `EasyQC-<版本>-windows-x86_64-setup.exe` | PyInstaller、Inno Setup 6 | 当前用户的 `%LOCALAPPDATA%\Programs\EasyQC` |
| macOS 13 及以上（arm64） | `EasyQC-<版本>-macos-arm64.dmg` | PyInstaller、`hdiutil` | 用户拖到“应用程序” |

另有解压即用的压缩包 `EasyQC-<版本>-<目标>.zip`，五个：Ubuntu 22.04、Ubuntu 24.04、Windows 11、macOS arm64、macOS Intel。由 `build_portable_archive.py` 从冻结出来的文件夹直接打包，保留可执行位和符号链接，附一份 `HOW-TO-RUN.txt`；同样的文件夹每次打出同样的包。macOS Intel 只有压缩包，没有安装包；它的依赖锁和 arm64 的是同一份。

## 文件

```text
packaging/
├── build.py                    冻结成自带 Python 的文件夹
├── easyqc.spec                 PyInstaller 配置，由 build.py 调用
├── build_linux.sh              本机 Linux 的便捷入口
├── build_native_installer.py   把冻结结果包成 .deb、Setup.exe、.dmg
├── build_portable_archive.py   把冻结结果打成解压即用的压缩包
├── publish_release_assets.py   把安装包和压缩包挂到 GitHub Release，由工作流调用
├── portable/                   压缩包里的 HOW-TO-RUN.txt
├── make_app_icons.py           按 gui_qt/brand.py 导出图标到 icons/
├── packaging_tools/            产物清单、组件来源和许可证核对
├── icons/  licenses/  locks/   图标、第三方许可证、带哈希的依赖锁
└── component_policy.json       第三方组件的许可证规则
```

## 正式构建

由 GitHub Actions 的 **Native installers** 工作流在各自的系统上完成：手动运行，或推送 `v*` 标签。流程是：安装依赖锁 → 打包测试 → `build.py` 冻结 → `build_native_installer.py` 打包 → 打压缩包 → 测试包（只在 Ubuntu 22.04 那一行）→ 安装或解压后启动验证 → 发布：

- 推送 `vX.Y.Z` 标签：挂到这个版本的 Release。新的 Release 先是草稿，文件全部传完才公开。
- 手动运行：挂到固定的预发布 Release `latest-build`，每次覆盖。版本号可以留空，取 `easyqc.py` 里的。

脚本写进 Release 的文字在 `<!-- easyqc:assets:start -->` 和 `<!-- easyqc:assets:end -->` 之间，每次只换这一段，手写的说明保留。

每个平台的产物都带 `artifact-manifest.json` 和 `SHA256SUMS`。安装包没有代码签名，清单里 `signed` 为 `false`；哈希只说明下载完整，不代表签名。

同一次运行还产出 `EasyQC-<版本>-test-kit.zip`（给测试者），由 `release_test/build_kit.py` 生成。它和程序出自同一个提交，所以版本总是对得上。示例项目不在这里，随示例数据 [easyqc-isyb](https://github.com/chongjing-luo/easyqc-isyb) 发布。

工作流通过，说明能安装、能启动、能卸载。字体、高 DPI、窗口布局和真实的看图软件，要拿测试包在三个系统的真实电脑上测，见 [release_test/README.md](../release_test/README.md)。

## 在本机构建

PyInstaller 只能为当前系统打包。都在仓库根目录运行：

```bash
pip install -r requirements.txt pyinstaller
python packaging/build.py                                                      # macOS、Windows
python packaging/build.py --linux-cursor-deb /path/to/libxcb-cursor0_0.1.1-4ubuntu1_amd64.deb   # Linux
```

- `libxcb-cursor0` 的 deb 从 Ubuntu 官方源取得，`build.py` 核对大小和 SHA-256 后才使用，不会自己下载或安装。
- 产物默认在仓库旁边的 `dist/EasyQC-v<版本>-<系统>-<架构>/`，可用 `EASYQC_DIST_DIR` 改。同版本会替换旧产物；`--clean` 清空整个 `dist/`。Linux 实测 533.219 MiB，这是一次测量，非发布阈值。
- 构建后会真的启动一次，并核对运行前后产物没有变化。

### Linux 便捷入口

`packaging/build_linux.sh` 使用放在仓库旁边 `build/linux-x86_64/` 的环境。第一次先准备（需要 `uv` 和 CPython 3.10.17）：

```bash
env=../build/linux-x86_64
mkdir -p "$env/deps" "$env/mplconfig"
uv --cache-dir "$env/uv-cache" venv --python /path/to/python3.10 --no-python-downloads --relocatable "$env/venv"
uv --cache-dir "$env/uv-cache" pip sync --python "$env/venv/bin/python" --require-hashes \
  packaging/locks/python-3.10.17/linux-x86_64/build.txt
curl --fail --location --output "$env/deps/libxcb-cursor0_0.1.1-4ubuntu1_amd64.deb" \
  https://archive.ubuntu.com/ubuntu/pool/universe/x/xcb-util-cursor/libxcb-cursor0_0.1.1-4ubuntu1_amd64.deb
```

之后每次运行 `bash packaging/build_linux.sh`。

> 本机构建时注意用的是哪个 Python：`ssl` 模块会原样打进包里，它要的 OpenSSL 版本必须和打进去的库对得上。用 miniconda 的 Python、却打进系统的 OpenSSL 3.0，包里 `import ssl` 会失败；工作流用的 uv 托管的 Python 没有这个问题。
