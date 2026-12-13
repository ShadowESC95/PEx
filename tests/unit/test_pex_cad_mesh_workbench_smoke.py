from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication
from pex.model.service import ModelStore, default_model


def test_cad_mesh_workbench_constructs(tmp_path):
    app = QApplication.instance() or QApplication([])
    ModelStore(tmp_path).save(default_model("CAD mesh GUI smoke"))
    from pex.gui.cad_mesh_workbench import CadMeshWorkbenchDialog
    dialog = CadMeshWorkbenchDialog(tmp_path)
    assert dialog.windowTitle()
    assert dialog.assets is not None
    assert dialog.build_button is not None
    dialog.close()
