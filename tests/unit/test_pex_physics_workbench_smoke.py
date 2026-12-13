import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication
from pex.gui.physics_solver_workbench import PhysicsSolverWorkbenchDialog


def test_physics_solver_workbench_constructs(tmp_path):
    from pex.model.schema import BoxGeometry, EngineeringModel, Material, MaterialCategory, Region, RegionRole
    from pex.model.service import ModelStore
    mat = Material(name="Air", category=MaterialCategory.FLUID, density_kg_m3=1.2, dynamic_viscosity_pa_s=1.8e-5, specific_heat_j_kg_k=1000, thermal_conductivity_w_m_k=0.025)
    geom = BoxGeometry(name="Room", length_m=2, width_m=2, height_m=2)
    region = Region(name="Air", role=RegionRole.FLUID, material_id=mat.id, geometry_ids=[geom.id])
    ModelStore(tmp_path).save(EngineeringModel(name="GUI test", geometry=[geom], materials=[mat], regions=[region]))
    app = QApplication.instance() or QApplication([])
    dialog = PhysicsSolverWorkbenchDialog(tmp_path)
    assert dialog.windowTitle()
    assert dialog.solver_combo.count() >= 3
    dialog.close()
