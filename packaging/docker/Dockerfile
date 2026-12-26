# EasyQC 应用镜像（X11 转发显示）
#
# 可选构建产物，不是日常桌面交付方式：原生安装包与源码 .venv 仍是主路径。
# 构建入口：python packaging/build.py --docker-image（即 packaging/build_docker_image.py）。
# 运行方式（含未验证项）：docs/manual/zh-CN/11-install.md 和 packaging/README.md
#
# 安全边界：仓库目录里有真实质控数据。构建上下文由 .dockerignore 白名单限制，
# 下面只 COPY 明确列出的路径，不要改成 `COPY . .`。

# ---- 阶段 1：应用目录 ----
# 工作树里的运行时文件带宿主机 POSIX ACL（授予 ubuntu、luochongjing 等用户），
# 且多为 0600。实测（Docker 28.1.1）BuildKit 会把 ACL 原样带进镜像，并盖掉
# COPY --chmod，非 root 的运行用户就读不到 easyqc.py。所以先落到暂存阶段，
# 去掉全部 xattr 并统一权限，再把干净的目录交给最终镜像。
FROM python:3.10-slim-bookworm AS application
WORKDIR /opt/easyqc
COPY requirements.txt easyqc.py ./
COPY LICENSE ./LICENSE
COPY core core
COPY gui_qt gui_qt
COPY models models
COPY utils utils
COPY README.md README.zh-CN.md ./
COPY docs/manual docs/manual
RUN python - /opt/easyqc <<'EASYQC_NORMALIZE'
import os
import sys

root = sys.argv[1]
for directory, subdirectories, files in os.walk(root):
    for name in subdirectories + files:
        path = os.path.join(directory, name)
        for attribute in os.listxattr(path):
            os.removexattr(path, attribute)
        os.chmod(path, 0o755 if os.path.isdir(path) else 0o644)
EASYQC_NORMALIZE

# ---- 阶段 2：运行时 ----
FROM python:3.10-slim-bookworm

LABEL org.opencontainers.image.title="EasyQC" \
      org.opencontainers.image.description="EasyQC - 医学影像质量控制工具（X11 转发显示的可选应用镜像）" \
      org.opencontainers.image.source="https://github.com/chongjing-luo/easyqc" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /opt/easyqc

# 依赖层只跟 requirements.txt 走，源码变化时不重新下载
COPY requirements.txt ./
RUN python -m pip install -r requirements.txt

# 第三方声明：依赖版本在镜像内解析（requirements.txt 没有钉死），所以按实际安装的
# 包逐个生成，不写死。每个包一个文件：名称、版本、License-Expression / License 字段
# 的值，以及元数据 License-File 列出的许可文件全文。这里只搬运包自带的文字，不替
# 任何人撰写许可文本；既没有许可字段也没有许可文件的包让构建失败（不猜、不补）。
RUN python - /opt/easyqc/THIRD_PARTY_NOTICES <<'EASYQC_NOTICES'
import importlib.metadata
from pathlib import Path
import re
import sys
import sysconfig

notices = Path(sys.argv[1])
site_packages = sys.argv[2] if len(sys.argv) > 2 else sysconfig.get_paths()["purelib"]


def notice_name(dist):
    # The rule docker/verify_image_contents.py uses to look the files up.
    name, version = dist.metadata["Name"], dist.version
    if not name or not version:
        raise SystemExit(f"installed package without Name or Version: {dist.metadata}")
    parts = [re.sub(r"[^A-Za-z0-9._+-]", "_", part) for part in (name, version)]
    return "-".join(parts) + ".txt"


def license_texts(dist):
    # Two wheel layouts are in use: the license files sit in the .dist-info
    # directory itself, or (PEP 639) under its licenses/ subdirectory with
    # License-File relative to that subdirectory.
    for relative in dist.metadata.get_all("License-File") or []:
        for candidate in (relative, f"licenses/{relative}"):
            text = dist.read_text(candidate)
            if text is not None:
                yield relative, text
                break
        else:
            raise SystemExit(
                f"{dist.metadata['Name']} {dist.version}: License-File {relative!r} "
                "is not in its .dist-info directory"
            )


notices.mkdir()
for dist in importlib.metadata.distributions(path=[site_packages]):
    metadata = dist.metadata
    target = notices / notice_name(dist)
    if target.exists():
        raise SystemExit(f"two installed packages map onto the notice {target.name}")
    fields = [
        f"{field}: {value}"
        for field in ("License-Expression", "License")
        for value in metadata.get_all(field) or []
        if value.strip()
    ]
    texts = list(license_texts(dist))
    if not fields and not texts:
        raise SystemExit(
            f"{metadata['Name']} {dist.version} has neither a license field nor a "
            "License-File; refusing to write a notice for it"
        )
    lines = [f"{metadata['Name']} {dist.version}", *fields, ""]
    for relative, text in texts:
        lines += [f"----- License-File: {relative} -----", text.rstrip("\n"), ""]
    if not texts:
        lines += [
            "No License-File is declared in its metadata, "
            "so no license text is included here.",
            "",
        ]
    target.write_text("\n".join(lines), encoding="utf-8")
print(f"PASS third-party notices: {len(list(notices.iterdir()))} package(s)")
EASYQC_NOTICES

# Qt xcb 平台插件需要的系统库与 CJK 字体。清单来自容器内实测（2026-12-17，
# python:3.10-slim-bookworm + PySide6-Essentials 6.11.1）：对 QtCore/QtGui/QtWidgets
# 绑定与 platforms/*.so 逐个 ldd，共缺 25 个 soname，下列每个包都至少直接提供其中
# 一个；再用 QT_DEBUG_PLUGINS=1 在 Xvfb 上实跑 xcb，确认没有插件加载失败。
# Wayland 平台插件仍缺 libwayland-cursor，X11 转发用不到，故不装。
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        libgl1 \
        libegl1 \
        libxkbcommon0 \
        libglib2.0-0 \
        libx11-6 \
        libdbus-1-3 \
        libfreetype6 \
        libfontconfig1 \
        libxcb1 \
        libxkbcommon-x11-0 \
        libxcb-xkb1 \
        libxcb-xfixes0 \
        libxcb-util1 \
        libxcb-sync1 \
        libxcb-shm0 \
        libxcb-shape0 \
        libxcb-render0 \
        libxcb-render-util0 \
        libxcb-randr0 \
        libxcb-keysyms1 \
        libxcb-image0 \
        libxcb-icccm4 \
        libxcb-cursor0 \
        fontconfig \
        fonts-noto-cjk \
    && fc-cache --force \
    && rm --recursive --force /var/lib/apt/lists/*

# 归一化后的应用目录：root 所有、所有人可读，运行用户对它只读
COPY --from=application /opt/easyqc /opt/easyqc

# 非 root 运行：安装状态（projects.json、模板、设置）写到可挂载的 /data，
# 而不是 easyqc.py 旁边的只读目录。
ENV PYTHONDONTWRITEBYTECODE=1 \
    EASYQC_DATA_ROOT=/data
RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin easyqc \
    && mkdir /data \
    && chown easyqc:easyqc /data
USER easyqc

ENTRYPOINT ["python", "/opt/easyqc/easyqc.py"]
CMD []
