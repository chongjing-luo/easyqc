#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EasyQC 主启动程序
负责组装唯一的 PySide6/Qt GUI，不包含具体的界面和数据处理逻辑。
支持命令行参数直接打开 Qt QC 页面。
"""

import argparse
import sys
from pathlib import Path

EASYQC_VERSION = "1.5.0"

# ``--version`` prints one exact line, which the installer and image checks
# compare, and must not initialize logging or any GUI module.  Keep this
# direct-script fast path before those imports.
if __name__ == "__main__" and sys.argv[1:] == ["--version"]:
    print(EASYQC_VERSION)
    raise SystemExit(0)

# 添加项目根目录到Python路径
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from core.application_paths import (
    bring_state_from_source_folder,
    resolve_application_state_root,
)

# The project list, templates and settings: ``userdata`` in a source checkout,
# the per-user data directory for an installed EasyQC (core/application_paths.py).
is_frozen = bool(getattr(sys, "frozen", False))
application_state_root = resolve_application_state_root(
    version=EASYQC_VERSION,
    frozen=is_frozen,
    source_root=project_root,
)
registry_path = application_state_root / "projects.json"

# 导入日志系统
from utils.logger import clear_old_logs, log_error, log_exception, log_info

# Text printed by the command line, in the interface language: the language
# picked in the main window, otherwise the system language.
CLI_TEXT = {
    "zh_CN": {
        "description": "EasyQC - 医学影像质量控制工具",
        "epilog": """
使用示例:
  python3 easyqc.py                                    # 启动GUI界面
  python3 easyqc.py project module rater easyqcid      # 直接打开Qt QC页面

参数说明:
  project   - 项目名称
  module    - 模块名称
  rater     - 评分者名称
  easyqcid  - 质控条目ID
""",
        "version_help": "显示 EasyQC 版本并退出",
        "args_help": "可选参数：project module rater easyqcid",
        "script_help": "启动后运行这个 Python 文件，运行完就退出（用于测试）",
        "version_extra_args": "--version 不能带其它参数",
        "wrong_count": "错误：参数数量不正确",
        "usage_qc": "用法：python3 easyqc.py [project module rater easyqcid]",
        "usage_gui": "或者：python3 easyqc.py  # 启动GUI界面",
        "import_error": "错误：无法导入必要的模块 - {error}",
        "import_hint": "请确保所有依赖模块都已正确安装",
        "optimized_python": "错误：EasyQC 不能以 python -O 运行",
        "startup_error": "启动应用程序时发生错误：{error}",
        "startup_error_title": "EasyQC 启动失败",
    },
    "en": {
        "description": "EasyQC - quality control of medical images",
        "epilog": """
Examples:
  python3 easyqc.py                                    # start the GUI
  python3 easyqc.py project module rater easyqcid      # open the QC window directly

Arguments:
  project   - project name
  module    - QC module name
  rater     - rater name
  easyqcid  - QC item ID
""",
        "version_help": "show the EasyQC version and exit",
        "args_help": "optional: project module rater easyqcid",
        "script_help": "run this Python file once EasyQC is open, then quit (for tests)",
        "version_extra_args": "--version takes no other arguments",
        "wrong_count": "Error: wrong number of arguments",
        "usage_qc": "Usage: python3 easyqc.py [project module rater easyqcid]",
        "usage_gui": "   or: python3 easyqc.py  # start the GUI",
        "import_error": "Error: a required module could not be imported - {error}",
        "import_hint": "Make sure all dependencies are installed",
        "optimized_python": "Error: EasyQC cannot run under python -O",
        "startup_error": "Error while starting EasyQC: {error}",
        "startup_error_title": "EasyQC failed to start",
    },
}


def cli_language():
    """The interface language, decided without loading the interface."""

    try:
        from utils.ui_language import startup_language

        return startup_language()
    except Exception:
        return "en"


def cli_text(key, language=None, **values):
    table = CLI_TEXT.get(language or cli_language(), CLI_TEXT["en"])
    return table[key].format(**values) if values else table[key]


def localized_error(error, language):
    """An error raised by EasyQC (written in Chinese), in the CLI language."""

    text = str(error)
    if language != "en":
        return text
    try:
        from PySide6.QtCore import QSettings

        from gui_qt.i18n import LanguageController

        # language= is explicit, so the controller neither reads nor writes
        # the user's settings; translate_source needs no QApplication.
        return LanguageController(
            settings=QSettings(), language="en"
        ).translate_source(text)
    except Exception:
        return text


def show_startup_error_dialog(title, message):
    """把启动错误弹成模态对话框，用户关闭之后才返回。

    没有 Qt 应用时先建一个：命令行质控页的加载错误发生在界面模块建
    QApplication 之前。建不起来（没有图形环境等）时抛异常，由调用方退回到打印。
    """

    import os

    # Linux 上没有显示服务时 Qt 直接中止进程而不是抛异常，所以先判断。
    platform = os.environ.get("QT_QPA_PLATFORM", "").split(":", 1)[0]
    on_display_server = platform in ("", "xcb") or platform.startswith("wayland")
    if (
        sys.platform.startswith("linux")
        and on_display_server
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    ):
        raise RuntimeError("no display server: DISPLAY and WAYLAND_DISPLAY are unset")

    from gui_qt.application import get_or_create_qapplication
    from PySide6.QtWidgets import QMessageBox

    get_or_create_qapplication()
    QMessageBox.critical(None, title, message)


def parse_arguments(argv=None, language=None):
    """
    解析命令行参数
    """
    language = language or cli_language()
    parser = argparse.ArgumentParser(
        description=cli_text("description", language),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=cli_text("epilog", language),
    )

    parser.add_argument(
        '--version',
        action='store_true',
        help=cli_text("version_help", language),
    )

    parser.add_argument(
        '--script',
        metavar='FILE',
        help=cli_text("script_help", language),
    )

    parser.add_argument(
        'args',
        nargs='*',
        help=cli_text("args_help", language),
    )

    args = parser.parse_args(argv)
    if args.version and args.args:
        # argparse prints the usage itself and exits with status 2.
        parser.error(cli_text("version_extra_args", language))
    return args

def main(argv=None):
    """
    主启动函数
    负责初始化和启动EasyQC应用程序
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments == ["--version"]:
        # No settings, no GUI: the installer and image checks rely on this.
        print(EASYQC_VERSION)
        return 0
    if not __debug__:
        # python -O (or PYTHONOPTIMIZE) strips every assert in the project:
        # refuse before any GUI module loads.
        print(cli_text("optimized_python", cli_language()), file=sys.stderr)
        return 2
    language = cli_language()
    qc_page_requested = False
    try:
        # 解析命令行参数
        args = parse_arguments(argv, language)

        if getattr(args, 'version', False):
            print(EASYQC_VERSION)
            return 0

        from gui_qt.application import launch_qt, launch_qt_qc

        clear_old_logs()
        if not is_frozen:
            brought = bring_state_from_source_folder(project_root, application_state_root)
            if brought:
                log_info(
                    f"Copied from beside easyqc.py to {application_state_root}: "
                    + ", ".join(brought)
                )
        launch_argv = sys.argv if argv is None else [sys.argv[0], *argv]

        if args.script:
            script = Path(args.script).resolve(strict=True)
            log_info(f"Starting EasyQC with the script {script}")
            return launch_qt(
                sys.argv[:1],
                registry_path=registry_path,
                script=(script, args.args),
            )
        if len(args.args) == 4:
            project, module, rater, easyqcid = args.args
            qc_page_requested = True
            log_info(
                "Opening the QC window: "
                f"project={project}, module={module}, rater={rater}, easyqcid={easyqcid}"
            )
            return launch_qt_qc(
                launch_argv,
                project=project,
                module=module,
                rater=rater,
                easyqcid=easyqcid,
                registry_path=registry_path,
            )
        elif len(args.args) > 0:
            print(cli_text("wrong_count", language))
            print(cli_text("usage_qc", language))
            print(cli_text("usage_gui", language))
            return 2

        log_info("Starting EasyQC")
        return launch_qt(
            launch_argv,
            registry_path=registry_path,
        )
        
    except ImportError as e:
        log_error(f"A required module could not be imported: {e}")
        print(cli_text("import_error", language, error=e))
        print(cli_text("import_hint", language))
        return 1
    except Exception as e:
        log_exception(f"EasyQC did not start: {localized_error(e, 'en')}")
        message = cli_text("startup_error", language, error=localized_error(e, language))
        print(message)
        # 打包版没有控制台；命令行质控页（桌面快捷方式）出错时更是直接退出。
        # 这两种情况把已经打印的错误再弹出来给用户看。
        if qc_page_requested or getattr(sys, "frozen", False):
            try:
                show_startup_error_dialog(
                    cli_text("startup_error_title", language), message
                )
            except Exception as dialog_error:
                # 对话框建不起来（没有图形环境等）：退回到上面的打印，这一次失败写进日志。
                log_error(f"The start-up error could not be shown in a dialog: {dialog_error}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
