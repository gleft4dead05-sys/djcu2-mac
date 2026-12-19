"""PyInstaller GUI entry point for DJCU2-Mac.app (Apple Silicon arm64)."""

from __future__ import annotations

import multiprocessing
import os
import sys


def main() -> int:
    multiprocessing.freeze_support()

    if "--smoke-test" in sys.argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

        from PySide6.QtCore import Qt
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication

        from djcu2.gui.main_window import MainWindow, _resolve_app_icon_path
        from djcu2.gui.theme import apply_theme

        app = QApplication.instance()
        if app is None:
            app = QApplication([sys.argv[0]])
        apply_theme(app)
        icon_path = _resolve_app_icon_path()
        if icon_path is not None:
            app.setWindowIcon(QIcon(str(icon_path)))

        win = MainWindow(auto_detect=False)
        win.show_report_dialog_on_complete = False
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        try:
            win.load_demo_library()
            track_count = win.track_table.rowCount()
            tab_count = win.mode_tabs.count()
            assert track_count == 12, f"Expected 12 demo tracks, got {track_count}"
            assert tab_count == 5, f"Expected 5 top-level tabs, got {tab_count}"
            win.show()
            app.processEvents()
        finally:
            win.close()
            app.processEvents()
        print(
            f"DJCU2-Mac GUI smoke test OK ({track_count} demo tracks, {tab_count} tabs)"
        )
        return 0

    from djcu2.gui.main_window import launch_gui

    return int(launch_gui() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
