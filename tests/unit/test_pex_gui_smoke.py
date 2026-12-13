import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def test_pex_main_window_constructs(qapp):
    from pex.gui.main_window import MainWindow

    window = MainWindow()

    assert window is not None
    assert window.centralWidget() is not None
    assert window.windowTitle()

    window.close()
