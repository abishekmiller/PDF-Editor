"""Start PDF Studio.

    pdfstudio [files...]              open the editor
    pdfstudio cli <command> ...       command line tools (run `pdfstudio cli --help`)
"""
from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "cli":
        from .cli import main as cli_main
        return cli_main(argv[1:])
    return gui(argv)


def gui(files: list[str]) -> int:
    import os

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from . import __version__
    from .ui import common
    from .ui.main_window import MainWindow, open_path

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("PDF Studio")
    app.setOrganizationName(common.ORG)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    icon_path = os.path.join(os.path.dirname(__file__), "assets", "icon.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    common.apply_tool_paths()
    win = MainWindow()
    win.show()
    for f in files:
        if os.path.exists(f):
            open_path(os.path.abspath(f), win)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
