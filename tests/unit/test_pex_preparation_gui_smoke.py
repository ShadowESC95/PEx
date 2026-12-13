import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication
from pex.model.service import ModelStore
from pex.model.schema import NamedSelection
from pex.gui.preparation_wizard import PreparationWizardDialog


def test_preparation_wizard_constructs(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = ModelStore.open_or_create(tmp_path)
    model = store.load()
    gid = model.geometry[0].id
    model.named_selections.extend([
        NamedSelection(name="Inlet", geometry_ids=[gid], subentities=["y_min"]),
        NamedSelection(name="Outlet", geometry_ids=[gid], subentities=["y_max"]),
    ])
    store.save(model)
    wizard = PreparationWizardDialog(tmp_path)
    assert wizard.page(0) is not None
    assert wizard.page(1) is not None
    assert wizard.page(2) is not None
    assert wizard.page(3) is not None
    wizard.close()
