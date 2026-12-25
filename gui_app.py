"""GUI entry point for GT7_AutoDaytona."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from core.paths import get_app_dir
from ui.brand import STYLE, load_amg_fonts
from ui.dashboard import Dashboard


def launch_gui(config_path: Path | None = None) -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("GT7_AutoDaytona")
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "assets" / "yuvius_petronas_icon_512.png")))
    family = load_amg_fonts()
    app.setFont(QFont(family, 10))
    app.setStyleSheet(STYLE)

    cfg_path = config_path if config_path is not None else (get_app_dir() / "config.json")
    window = Dashboard(cfg_path)
    smoke = "--smoke" in sys.argv
    if smoke:
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    if smoke:
        app.processEvents()
        window.grab().save(str(get_app_dir() / "preview.png"))
        window.close()
        return 0
    if "--start" in sys.argv:
        QTimer.singleShot(400, lambda: window.cta_btn.click() if not window.grind_thread else None)
    return app.exec()


if __name__ == "__main__":
    sys.exit(launch_gui())
