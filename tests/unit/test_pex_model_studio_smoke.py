import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from pex.gui.model_studio import ModelStudioDialog


def test_model_studio_constructs_and_saves(tmp_path):
    app = QApplication.instance() or QApplication([])
    dialog = ModelStudioDialog(tmp_path)
    assert dialog.windowTitle().startswith("PEx")
    assert dialog.tree.topLevelItemCount() >= 5
    dialog.save()
    assert (tmp_path / "engineering-model.json").is_file()
    dialog.close()
