import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest
pytest.importorskip("PySide6")

from pathlib import Path
from PySide6.QtWidgets import QApplication

from pex.model.schema import BoxGeometry
from pex.model.service import ModelStore, default_model


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_topology_workbench_constructs(qapp, tmp_path: Path):
    model = default_model("GUI topology test", (10, 8, 3))
    envelope_id = model.geometry[0].id
    rack = BoxGeometry(
        name="Rack",
        position={"x_m": 2, "y_m": 2, "z_m": 0},
        length_m=0.6,
        width_m=1.2,
        height_m=2,
    )
    model.geometry.append(rack)
    ModelStore(tmp_path).save(model)

    from pex.gui.topology_workbench import TopologyWorkbenchDialog
    dialog = TopologyWorkbenchDialog(tmp_path)

    assert dialog.windowTitle()
    assert dialog.geometry_combo.count() == 1
    assert dialog.geometry_combo.itemData(0) == rack.id
    assert dialog.geometry_combo.itemData(0) != envelope_id
    dialog.close()
