"""CAD and meshing workbench dialog for the shared PEx project model."""
from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QSpinBox,
    QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

from pex.model.cad import CADError, find_gmsh, import_cad_asset, list_cad_assets
from pex.model.mesh_pipeline import (
    MeshPipelineError, RefinementBox, build_mesh, load_mesh_profile,
    save_mesh_profile,
)
from pex.model.service import ModelStore


class CadMeshWorkbenchDialog(QDialog):
    """Single-workspace CAD import, local refinement, mesh build and checks."""

    def __init__(self, project_root: Path, parent=None):
        super().__init__(parent)
        self.root = Path(project_root).expanduser().resolve()
        self.store = ModelStore(self.root)
        self.model = self.store.load()
        self.setWindowTitle("PEx - CAD & Meshing Workbench")
        self.resize(1240, 780)
        self._build_ui()
        self._refresh_assets()
        self._load_profile()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        title = QLabel("CAD import & meshing")
        title.setStyleSheet("font-size: 20px; font-weight: 700")
        sub = QLabel(
            "Import CAD, register assemblies, prepare local mesh sizing, generate a 3D mesh and inspect consistency. "
            "Topology mapping and solver-quality acceptance remain explicit review gates."
        )
        sub.setWordWrap(True)
        outer.addWidget(title)
        outer.addWidget(sub)
        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget(); lv = QVBoxLayout(left)
        lv.addWidget(QLabel("CAD assets"))
        self.assets = QListWidget(); self.assets.currentItemChanged.connect(self._asset_changed)
        lv.addWidget(self.assets, 1)
        row = QHBoxLayout()
        self.import_button = QPushButton("Import STEP / IGES / BREP…")
        self.import_button.clicked.connect(self._import_cad)
        row.addWidget(self.import_button)
        self.open_cad_button = QPushButton("Open in Gmsh")
        self.open_cad_button.clicked.connect(self._open_cad)
        row.addWidget(self.open_cad_button)
        lv.addLayout(row)
        self.asset_detail = QLabel("No CAD asset selected.")
        self.asset_detail.setWordWrap(True)
        lv.addWidget(self.asset_detail)
        split.addWidget(left)

        right = QWidget(); rv = QVBoxLayout(right)
        rv.addWidget(QLabel("3D mesh profile"))
        form = QFormLayout()
        self.source = QComboBox(); self.source.addItems(["Parametric model", "Imported CAD"])
        form.addRow("Geometry source", self.source)
        self.global_size = QDoubleSpinBox(); self.global_size.setRange(1e-5, 1e5); self.global_size.setDecimals(5); self.global_size.setSuffix(" m")
        self.minimum_size = QDoubleSpinBox(); self.minimum_size.setRange(1e-6, 1e5); self.minimum_size.setDecimals(5); self.minimum_size.setSuffix(" m")
        self.curvature = QSpinBox(); self.curvature.setRange(4, 200)
        self.layers = QSpinBox(); self.layers.setRange(0, 100)
        self.first_layer = QDoubleSpinBox(); self.first_layer.setRange(0, 10); self.first_layer.setDecimals(6); self.first_layer.setSuffix(" m")
        self.layer_growth = QDoubleSpinBox(); self.layer_growth.setRange(1.0, 5.0); self.layer_growth.setDecimals(3)
        form.addRow("Global target size", self.global_size)
        form.addRow("Minimum size", self.minimum_size)
        form.addRow("Elements per 2π curvature", self.curvature)
        form.addRow("Requested wall layers", self.layers)
        form.addRow("First layer height", self.first_layer)
        form.addRow("Layer growth ratio", self.layer_growth)
        rv.addLayout(form)
        self.boundary_note = QLabel(
            "3D note: requested wall layers are stored as design intent. The current Gmsh 3D tetra workflow does not generate prism boundary layers."
        )
        self.boundary_note.setWordWrap(True)
        self.boundary_note.setStyleSheet("color:#e2b66f; padding:8px; border:1px solid #6b542d")
        rv.addWidget(self.boundary_note)

        rv.addWidget(QLabel("Local refinement box (metres)"))
        ref = QFormLayout()
        self.ref_name = QLineEdit("Local refinement")
        self.ref_bounds = {}
        for axis in ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"):
            spin = QDoubleSpinBox(); spin.setRange(-1e6, 1e6); spin.setDecimals(4); spin.setSingleStep(0.1)
            self.ref_bounds[axis] = spin
        self.ref_size = QDoubleSpinBox(); self.ref_size.setRange(1e-5, 1e5); self.ref_size.setDecimals(5); self.ref_size.setSuffix(" m")
        ref.addRow("Name", self.ref_name)
        for axis, label in (("xmin", "X min"), ("ymin", "Y min"), ("zmin", "Z min"), ("xmax", "X max"), ("ymax", "Y max"), ("zmax", "Z max")):
            ref.addRow(label, self.ref_bounds[axis])
        ref.addRow("Target size", self.ref_size)
        rv.addLayout(ref)
        self.ref_button = QPushButton("Add refinement box to profile")
        self.ref_button.clicked.connect(self._add_refinement)
        rv.addWidget(self.ref_button)

        actions = QHBoxLayout()
        self.save_profile_button = QPushButton("Save mesh profile")
        self.save_profile_button.clicked.connect(self._save_profile)
        self.build_button = QPushButton("Build 3D mesh")
        self.build_button.clicked.connect(self._build_mesh)
        self.inspect_button = QPushButton("Inspect existing mesh")
        self.inspect_button.clicked.connect(self._inspect_mesh)
        for button in (self.save_profile_button, self.build_button, self.inspect_button):
            actions.addWidget(button)
        rv.addLayout(actions)
        rv.addStretch(1)
        split.addWidget(right)
        split.setSizes([360, 820])
        outer.addWidget(split, 1)
        self.log = QTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(150)
        outer.addWidget(self.log)
        footer = QLabel(f"Project: {self.root}")
        footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(footer)

    def _log(self, text: str) -> None:
        self.log.append(text)

    def _refresh_assets(self) -> None:
        self.assets.clear()
        try:
            for item in list_cad_assets(self.root):
                row = f"{item['name']}  |  {item['assembly']}  |  {item['source_format'].upper()}"
                from PySide6.QtWidgets import QListWidgetItem
                entry = QListWidgetItem(row)
                entry.setData(Qt.ItemDataRole.UserRole, item["id"])
                self.assets.addItem(entry)
        except Exception as exc:
            self._log(f"CAD manifest warning: {exc}")

    def _selected_asset_id(self) -> str | None:
        item = self.assets.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _asset_changed(self, current, previous=None) -> None:
        asset_id = self._selected_asset_id()
        if not asset_id:
            self.asset_detail.setText("No CAD asset selected.")
            return
        item = next((x for x in list_cad_assets(self.root) if x["id"] == asset_id), None)
        if item:
            self.asset_detail.setText(
                f"ID: {item['id']}\nBREP: {item['brep_project_path']}\n"
                f"Scale: {item['scale_to_m']:g} to metres\nSHA-256: {item['source_sha256'][:16]}…\n"
                "Topology review required before physical boundary mapping."
            )

    def _import_cad(self) -> None:
        file_name, _ = QFileDialog.getOpenFileName(
            self, "Import CAD", str(self.root),
            "CAD files (*.step *.stp *.iges *.igs *.brep);;All files (*)",
        )
        if not file_name:
            return
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "CAD asset name", "Asset name:", text=Path(file_name).stem)
        if not ok or not name.strip():
            return
        assembly, ok = QInputDialog.getText(self, "Assembly", "Assembly group:", text="Main assembly")
        if not ok:
            return
        from PySide6.QtWidgets import QDoubleSpinBox, QDialog, QDialogButtonBox, QFormLayout
        dialog = QDialog(self); dialog.setWindowTitle("Source CAD units")
        layout = QFormLayout(dialog)
        scale = QDoubleSpinBox(); scale.setRange(1e-9, 1e9); scale.setDecimals(9); scale.setValue(1.0)
        layout.addRow("Scale factor to metres (mm = 0.001)", scale)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); layout.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            result = import_cad_asset(self.root, Path(file_name), name=name.strip(), assembly=assembly, scale_to_m=scale.value())
            self._log(f"Imported {result['name']} -> {result['brep_project_path']}")
            self._refresh_assets()
        except Exception as exc:
            QMessageBox.critical(self, "CAD import failed", str(exc))

    def _open_cad(self) -> None:
        asset_id = self._selected_asset_id()
        if not asset_id:
            QMessageBox.information(self, "Select CAD asset", "Choose an imported CAD asset first.")
            return
        try:
            item = next(x for x in list_cad_assets(self.root) if x["id"] == asset_id)
            gmsh = find_gmsh()
            subprocess.Popen([gmsh, str(self.root / item["brep_project_path"])])
        except Exception as exc:
            QMessageBox.critical(self, "Cannot open Gmsh", str(exc))

    def _load_profile(self) -> None:
        try:
            profile = load_mesh_profile(self.root, self.model)
            self.global_size.setValue(profile.global_size_m)
            self.minimum_size.setValue(profile.minimum_size_m)
            self.curvature.setValue(profile.curvature_elements_per_circle)
            self.layers.setValue(profile.requested_boundary_layers)
            self.first_layer.setValue(profile.first_layer_height_m or 0.0)
            self.layer_growth.setValue(profile.layer_growth_rate)
            self._log(f"Loaded {len(profile.refinements)} explicit local refinement boxes.")
        except Exception as exc:
            QMessageBox.warning(self, "Mesh profile", str(exc))

    def _current_profile(self):
        profile = load_mesh_profile(self.root, self.model)
        profile.global_size_m = self.global_size.value()
        profile.minimum_size_m = self.minimum_size.value()
        profile.curvature_elements_per_circle = self.curvature.value()
        profile.requested_boundary_layers = self.layers.value()
        profile.first_layer_height_m = self.first_layer.value() or None
        profile.layer_growth_rate = self.layer_growth.value()
        return profile

    def _save_profile(self) -> None:
        try:
            path = save_mesh_profile(self.root, self._current_profile())
            self._log(f"Saved mesh profile: {path}")
        except Exception as exc:
            QMessageBox.warning(self, "Invalid mesh profile", str(exc))

    def _add_refinement(self) -> None:
        try:
            profile = self._current_profile()
            bounds = {key: spin.value() for key, spin in self.ref_bounds.items()}
            box = RefinementBox(
                name=self.ref_name.text().strip() or "Local refinement",
                xmin_m=bounds["xmin"], ymin_m=bounds["ymin"], zmin_m=bounds["zmin"],
                xmax_m=bounds["xmax"], ymax_m=bounds["ymax"], zmax_m=bounds["zmax"],
                target_size_m=self.ref_size.value(),
            )
            profile.refinements.append(box)
            save_mesh_profile(self.root, profile)
            self._log(f"Added local refinement box: {box.name}")
        except Exception as exc:
            QMessageBox.warning(self, "Invalid refinement box", str(exc))

    def _build_mesh(self) -> None:
        try:
            self.model = self.store.load()
            profile = self._current_profile()
            save_mesh_profile(self.root, profile)
            source = "cad" if self.source.currentIndex() == 1 else "parametric"
            asset = self._selected_asset_id() if source == "cad" else None
            report = build_mesh(self.root, self.model, profile, source=source, cad_asset=asset)
            self._log(
                f"Mesh generated: {report['mesh_file']} | nodes={report['node_count']} "
                f"elements={report['element_count']} | Gmsh check={'PASS' if report['consistency_check_passed'] else 'FAIL'}"
            )
            if report["boundary_layer_status"] != "not_requested":
                self._log("WARNING: requested 3D boundary layers were recorded but not generated by this Gmsh workflow.")
            QMessageBox.information(self, "Mesh generation complete", "Gmsh consistency check completed. Solver-specific quality and physical group mapping remain outstanding.")
        except Exception as exc:
            QMessageBox.critical(self, "Mesh generation failed", str(exc))

    def _inspect_mesh(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select mesh", str(self.root / "mesh"), "Gmsh mesh (*.msh);;All files (*)")
        if not path:
            return
        try:
            from pex.model.mesh_pipeline import run_mesh_check
            report = run_mesh_check(Path(path))
            self._log(f"Mesh check: {'PASS' if report['consistency_check_passed'] else 'FAIL'} | nodes={report['node_count']} | elements={report['element_count']}")
        except Exception as exc:
            QMessageBox.critical(self, "Mesh inspection failed", str(exc))
