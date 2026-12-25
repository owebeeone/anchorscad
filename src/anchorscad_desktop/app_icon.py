"""The viewer's icon in title bars, the task switcher and the taskbar."""
from pathlib import Path
import sys

APP_ID = "owebeeone.AnchorSCAD.Viewer"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def identify_app():
    """Give Windows a taskbar identity. Otherwise it groups the viewer with Python.

    Call this before the first window opens.
    """
    if sys.platform == "win32":
        from ctypes import windll

        windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def app_icon():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(Path(__file__).with_name("anchor-icon.svg")))
    icon = QIcon()
    for size in SIZES:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        with QPainter(pixmap) as painter:
            renderer.render(painter)
        icon.addPixmap(pixmap)
    return icon
