import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from pex.gui.geometry_workbench import GeometryWorkbenchDialog
from pex.model.service import ModelStore, default_model


def test_geometry_workbench_constructs_and_saves(tmp_path):
    app = QApplication.instance() or QApplication([])
    ModelStore(tmp_path).save(default_model("3D workbench smoke"))
    dialog = GeometryWorkbenchDialog(tmp_path)
    assert dialog.windowTitle().startswith("PEx")
    assert dialog.viewport is not None
    assert dialog.tree.topLevelItemCount() == 2
    dialog.save()
    dialog.close()
