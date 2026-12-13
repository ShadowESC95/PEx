"""Shared guided preparation wizard for the PEx desktop application."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QFormLayout,
    QGroupBox,
    QVBoxLayout,
    QWizard,
    QWizardPage,
    QWidget,
)

from pex.model.service import ModelStore
from pex.workflow.preparation import (
    apply_guided_boundary_setup,
    inspect_project,
    run_geometry_parse,
    set_guidance_profile,
    update_mesh_profile,
    write_preparation_report,
)
from pex.model.mesh_pipeline import load_mesh_profile


STYLE = """
QWizard, QWizardPage, QWidget { background:#0c111b; color:#e5eaf2; font-family:'Inter','Segoe UI',sans-serif; font-size:13px; }
QLabel { color:#e5eaf2; }
QLabel#Hint { color:#91a2b7; }
QGroupBox { border:1px solid #304157; border-radius:7px; margin-top:10px; padding:9px; font-weight:650; }
QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 4px; }
QLineEdit, QComboBox, QDoubleSpinBox, QListWidget { background:#101a28; border:1px solid #304157; border-radius:5px; padding:6px; color:#e8eef6; }
QPushButton { background:#1b2b40; border:1px solid #38506a; border-radius:6px; padding:7px 11px; color:#e8eef6; }
QPushButton#Primary { background:#087da4; border-color:#1598c0; color:white; }
"""


def _enum(value) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _spin(minimum: float, maximum: float, value: float, decimals: int = 4, step: float = 0.1) -> QDoubleSpinBox:
    widget = QDoubleSpinBox()
    widget.setRange(minimum, maximum)
    widget.setDecimals(decimals)
    widget.setSingleStep(step)
    widget.setValue(value)
    return widget


class OverviewPage(QWizardPage):
    def __init__(self, wizard: "PreparationWizardDialog"):
        super().__init__(wizard)
        self.wizard = wizard
        self.setTitle("Project readiness")
        self.setSubTitle("PEx checks your project and recommends the next engineering actions. You remain in control of every change.")
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        workbench_box = QGroupBox("Continue in a specialist workbench")
        workbench_layout = QVBoxLayout(workbench_box)
        self.geometry_button = wizard._button("Open 3D Geometry Workbench")
        self.cad_button = wizard._button("Open CAD & Meshing Workbench")
        self.physics_button = wizard._button("Open Physics & Solver Workbench")
        self.geometry_button.clicked.connect(lambda: wizard.open_linked_workbench("open_3d_geometry"))
        self.cad_button.clicked.connect(lambda: wizard.open_linked_workbench("open_cad_mesh_workbench"))
        self.physics_button.clicked.connect(lambda: wizard.open_linked_workbench("open_physics_solver_workbench"))
        for button in (self.geometry_button, self.cad_button, self.physics_button):
            workbench_layout.addWidget(button)
        layout.addWidget(workbench_box)

        profile_box = QGroupBox("Guidance level")
        form = QFormLayout(profile_box)
        self.profile = QComboBox()
        self.profile.addItems(["Basic", "Advanced", "Expert"])
        self.profile.setCurrentText(wizard.initial_profile.title())
        form.addRow("Work mode", self.profile)
        self.profile_hint = QLabel("Guided choices, physical explanations and recommended defaults.")
        self.profile_hint.setObjectName("Hint")
        self.profile_hint.setWordWrap(True)
        form.addRow("What changes", self.profile_hint)
        self.profile.currentTextChanged.connect(self._profile_changed)
        layout.addWidget(profile_box)

        self.parse_button = wizard._button("Check exported Gmsh geometry (read-only)")
        self.parse_button.clicked.connect(self._run_parse)
        self.parse_result = QLabel("No Gmsh parse check has been run in this wizard.")
        self.parse_result.setWordWrap(True)
        self.parse_result.setObjectName("Hint")
        layout.addWidget(self.parse_button)
        layout.addWidget(self.parse_result)
        layout.addStretch(1)
        self._profile_changed(self.profile.currentText())
        parent = wizard.parent()
        self.geometry_button.setEnabled(callable(getattr(parent, "open_3d_geometry", None)))
        self.cad_button.setEnabled(callable(getattr(parent, "open_cad_mesh_workbench", None)))
        self.physics_button.setEnabled(callable(getattr(parent, "open_physics_solver_workbench", None)))

    def initializePage(self):
        report = inspect_project(self.wizard.root)
        lines = [f"Project: {report['project_name']}", "", "Current workflow:"]
        for stage in report["stages"]:
            lines.append(f"• {stage['title']}: {stage['status'].replace('_', ' ')} — {stage['detail']}")
            if stage.get("guidance"):
                lines.append(f"   {stage['guidance']}")
        lines.extend(["", "This assistant will connect your selected inlet, outlet and optional wall surfaces to the fluid region. It can update the mesh profile, but it will not create a mesh, solver dictionary or solver run."])
        self.summary.setText("\n".join(lines))
        self.parse_button.setEnabled(bool(report.get("geometry_script")))
        if not report.get("geometry_script"):
            self.parse_result.setText("No exported .geo script found yet. Export geometry from the Geometry Workbench first.")

    def _profile_changed(self, value: str):
        hints = {
            "Basic": "Guided choices, physical explanations and recommended defaults.",
            "Advanced": "Adds explicit mesh profile review, thermal boundary options and more detailed engineering inputs.",
            "Expert": "Exposes the same physical records with fewer assumptions; solver-specific mapping remains separately gated.",
        }
        self.profile_hint.setText(hints.get(value, ""))
        self.wizard.profile_combo_changed(value.lower())

    def _run_parse(self):
        try:
            report = run_geometry_parse(self.wizard.root)
        except Exception as exc:
            QMessageBox.warning(self, "Gmsh geometry check", str(exc))
            return
        if report["passed"]:
            self.parse_result.setText(f"PASS — Gmsh parsed {Path(report['script']).name}. This is a syntax/preflight check only, not topology or mesh validation.")
        else:
            self.parse_result.setText(f"FAIL — Gmsh returned {report['return_code']}. See reports/geometry-parse-report.json for log details.")

    def validatePage(self):
        self.wizard.profile = self.profile.currentText().lower()
        return True


class BoundaryPage(QWizardPage):
    def __init__(self, wizard: "PreparationWizardDialog"):
        super().__init__(wizard)
        self.wizard = wizard
        self.setTitle("Physical regions and boundaries")
        self.setSubTitle("Bind real engineering boundary conditions to named surface selections. These records are shared by the terminal and desktop.")
        layout = QVBoxLayout(self)
        form_box = QGroupBox("Fluid-flow boundary setup")
        form = QFormLayout(form_box)

        self.region = QComboBox()
        self.inlet = QComboBox()
        self.outlet = QComboBox()
        self.speed = _spin(0.000001, 100000.0, 0.5, 5, 0.05)
        self.direction = QComboBox(); self.direction.addItems(["+X", "-X", "+Y", "-Y", "+Z", "-Z"]); self.direction.setCurrentText("+Y")
        self.pressure = _spin(-1e9, 1e9, 0.0, 4, 10.0)
        form.addRow("Fluid region", self.region)
        form.addRow("Supply inlet surface", self.inlet)
        form.addRow("Inlet velocity magnitude (m/s)", self.speed)
        form.addRow("Velocity direction", self.direction)
        form.addRow("Exhaust outlet surface", self.outlet)
        form.addRow("Outlet reference/gauge pressure (Pa)", self.pressure)
        layout.addWidget(form_box)

        wall_box = QGroupBox("Optional wall boundaries")
        wall_layout = QVBoxLayout(wall_box)
        self.walls = QListWidget()
        self.walls.setMaximumHeight(130)
        wall_layout.addWidget(QLabel("Select wall surfaces to create no-slip boundary records:"))
        wall_layout.addWidget(self.walls)
        self.thermal_enabled = QCheckBox("Also define a fixed-temperature thermal wall (only when physically justified)")
        wall_layout.addWidget(self.thermal_enabled)
        thermal_form = QFormLayout()
        self.thermal_selection = QComboBox()
        self.thermal_temperature = _spin(1.0, 5000.0, 293.15, 3, 1.0)
        thermal_form.addRow("Thermal wall surface", self.thermal_selection)
        thermal_form.addRow("Wall temperature (K)", self.thermal_temperature)
        self.thermal_form = thermal_form
        wall_layout.addLayout(thermal_form)
        layout.addWidget(wall_box)

        self.note = QLabel("Boundary values are engineering inputs, not solver dictionaries. Confirm direction, pressure reference, wall assumptions and physical region ownership before solver handoff.")
        self.note.setObjectName("Hint")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self._populate()
        self.thermal_enabled.toggled.connect(self._thermal_toggled)
        self._thermal_toggled(False)

    def _populate(self):
        regions = [r for r in self.wizard.model.regions if _enum(r.role) == "fluid"]
        selections = [s for s in getattr(self.wizard.model, "named_selections", []) if s.entity_dimension == "surface"]
        for item in regions:
            self.region.addItem(item.name, item.id)
        for item in selections:
            self.inlet.addItem(item.name, item.id)
            self.outlet.addItem(item.name, item.id)
            self.thermal_selection.addItem(item.name, item.id)
            row = QListWidgetItem(item.name)
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            preferred = any(token in item.name.casefold() for token in ("wall", "floor", "ceiling"))
            row.setCheckState(Qt.CheckState.Checked if preferred else Qt.CheckState.Unchecked)
            self.walls.addItem(row)
        self._set_default(self.inlet, "inlet")
        self._set_default(self.outlet, "outlet")
        self._set_default(self.thermal_selection, "ceiling")
        self._refresh_ready()

    @staticmethod
    def _set_default(combo: QComboBox, token: str):
        for i in range(combo.count()):
            if token in combo.itemText(i).casefold():
                combo.setCurrentIndex(i)
                return

    def _thermal_toggled(self, checked: bool):
        self.thermal_selection.setEnabled(checked)
        self.thermal_temperature.setEnabled(checked)

    def _refresh_ready(self):
        ready = self.region.count() > 0 and self.inlet.count() > 0 and self.outlet.count() > 0
        if not ready:
            self.note.setText("A fluid region and at least two surface named selections are required. Create them in Model Studio before using this wizard.")

    def validatePage(self):
        if not self.region.count() or not self.inlet.count() or not self.outlet.count():
            QMessageBox.warning(self, "Incomplete boundary setup", "Create a fluid region and distinct inlet/outlet named surface selections first.")
            return False
        if self.inlet.currentData() == self.outlet.currentData():
            QMessageBox.warning(self, "Invalid boundary setup", "Inlet and outlet must use different named surface selections.")
            return False
        self.wizard.boundary_values = {
            "region": self.region.currentData(),
            "inlet": self.inlet.currentData(),
            "outlet": self.outlet.currentData(),
            "speed": self.speed.value(),
            "direction": self.direction.currentText(),
            "pressure": self.pressure.value(),
            "walls": [self.walls.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.walls.count()) if self.walls.item(i).checkState() == Qt.CheckState.Checked],
            "thermal_wall": self.thermal_selection.currentData() if self.thermal_enabled.isChecked() else None,
            "wall_temperature": self.thermal_temperature.value(),
        }
        return True


class MeshPage(QWizardPage):
    def __init__(self, wizard: "PreparationWizardDialog"):
        super().__init__(wizard)
        self.wizard = wizard
        self.setTitle("Mesh strategy")
        self.setSubTitle("Review the global mesh profile. PEx records the requested wall-layer design separately from evidence that layers were actually generated.")
        layout = QVBoxLayout(self)
        form_box = QGroupBox("Global mesh profile")
        form = QFormLayout(form_box)
        model_profile = load_mesh_profile(wizard.root, wizard.model)
        self.global_size = _spin(1e-6, 1e6, model_profile.global_size_m, 6, 0.05)
        self.minimum_size = _spin(1e-6, 1e6, model_profile.minimum_size_m, 6, 0.005)
        self.layers = _spin(0, 100, model_profile.requested_boundary_layers, 0, 1)
        self.first_height = _spin(1e-9, 1000, model_profile.first_layer_height_m or 0.003, 6, 0.001)
        self.growth = _spin(1.0, 5.0, model_profile.layer_growth_rate, 3, 0.05)
        self.yplus = _spin(0, 1e6, model_profile.target_y_plus or 0.0, 2, 1.0)
        self.mesh_form = form
        self.save_profile = QCheckBox("Save these values to mesh/mesh-profile.json"); self.save_profile.setChecked(True)
        form.addRow("Global target size (m)", self.global_size)
        form.addRow("Minimum target size (m)", self.minimum_size)
        form.addRow("Requested wall layers (count)", self.layers)
        form.addRow("First layer height (m)", self.first_height)
        form.addRow("Layer growth rate", self.growth)
        form.addRow("Target y+ (0 = not specified)", self.yplus)
        form.addRow("", self.save_profile)
        layout.addWidget(form_box)
        warning = QLabel("Important: this Gmsh tetrahedral workflow does not generate 3D prism/inflation layers. The layer count, first height, growth and y+ are design intent until a suitable 3D layer-capable mesher has generated and verified those layers.")
        warning.setWordWrap(True)
        warning.setObjectName("Hint")
        layout.addWidget(warning)
        layout.addStretch(1)

    def validatePage(self):
        if self.minimum_size.value() > self.global_size.value():
            QMessageBox.warning(self, "Invalid mesh sizes", "Minimum target size must not exceed the global target size.")
            return False
        self.wizard.mesh_values = {
            "save": self.save_profile.isChecked(),
            "global": self.global_size.value(),
            "minimum": self.minimum_size.value(),
            "layers": int(self.layers.value()),
            "first_height": self.first_height.value() if self.wizard.profile in {"advanced", "expert"} else None,
            "growth": self.growth.value() if self.wizard.profile in {"advanced", "expert"} else None,
            "yplus": (self.yplus.value() or None) if self.wizard.profile == "expert" else None,
        }
        return True


class ReviewPage(QWizardPage):
    def __init__(self, wizard: "PreparationWizardDialog"):
        super().__init__(wizard)
        self.wizard = wizard
        self.setTitle("Review and apply")
        self.setSubTitle("PEx will save the engineering boundary records and optional mesh profile. No CAD Boolean, mesh generation or solver run is started.")
        layout = QVBoxLayout(self)
        self.summary = QLabel("Review the previous steps.")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        layout.addStretch(1)

    def initializePage(self):
        b = self.wizard.boundary_values
        m = self.wizard.mesh_values
        if not b:
            self.summary.setText("No boundary configuration is available. Go back and complete the physical boundary step.")
            return
        lines = [
            f"Guidance profile: {self.wizard.profile.title()}",
            f"Fluid region: {self.wizard._name_for('region', b['region'])}",
            f"Supply: {self.wizard._name_for('selection', b['inlet'])} — {b['speed']:g} m/s in {b['direction']}",
            f"Exhaust: {self.wizard._name_for('selection', b['outlet'])} — {b['pressure']:g} Pa",
            "Walls: " + (", ".join(self.wizard._name_for('selection', x) for x in b['walls']) if b['walls'] else "none"),
            f"Thermal wall: {self.wizard._name_for('selection', b['thermal_wall'])} at {b['wall_temperature']:g} K" if b["thermal_wall"] else "Thermal wall: not configured",
            "",
            f"Mesh profile: {'will be saved' if m.get('save') else 'will remain unchanged'}",
            f"Global/minimum size: {m.get('global', 0):g} / {m.get('minimum', 0):g} m",
            f"Wall layers requested: {m.get('layers', 0)} (intent only in this Gmsh 3D tetra workflow)",
            "",
            "PEx will not generate solver input. Canonical adapter mapping and geometry/mesh validation remain separate gates.",
        ]
        self.summary.setText("\n".join(lines))


class PreparationWizardDialog(QWizard):
    """Four-step, beginner-to-expert preparation assistant for one PEx project."""

    def __init__(self, project_root: Path, parent=None):
        super().__init__(parent)
        self.root = Path(project_root).expanduser().resolve()
        self.store = ModelStore(self.root)
        self.model = self.store.load()
        self.initial_profile = "basic"
        physics_path = self.root / "physics/physics-config.json"
        if physics_path.is_file():
            try:
                import json
                self.initial_profile = json.loads(physics_path.read_text(encoding="utf-8")).get("profile", "basic")
            except Exception:
                pass
        self.profile = self.initial_profile
        self.boundary_values: dict = {}
        self.mesh_values: dict = {}
        self.setWindowTitle("PEx — Guided Engineering Preparation")
        self.resize(820, 650)
        self.setMinimumSize(720, 560)
        self.setStyleSheet(STYLE)
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        self.setButtonText(QWizard.WizardButton.FinishButton, "Apply project setup")
        self.setButtonText(QWizard.WizardButton.CancelButton, "Close without changes")
        self.overview_page = OverviewPage(self)
        self.boundary_page = BoundaryPage(self)
        self.mesh_page = MeshPage(self)
        self.review_page = ReviewPage(self)
        self.addPage(self.overview_page)
        self.addPage(self.boundary_page)
        self.addPage(self.mesh_page)
        self.addPage(self.review_page)
        self.profile_combo_changed(self.profile)
        self.setOption(QWizard.WizardOption.NoBackButtonOnStartPage, True)

    def open_linked_workbench(self, method_name: str):
        """Open a specialist workbench from the Model Studio parent, then refresh the readiness view."""
        parent = self.parent()
        action = getattr(parent, method_name, None) if parent is not None else None
        if not callable(action):
            QMessageBox.information(self, "Workbench unavailable", "Open this project through Engineering Model Studio to access its specialist workbenches.")
            return
        self.hide()
        try:
            action()
            self.model = ModelStore(self.root).load()
            report = inspect_project(self.root)
            lines = [f"Project: {report['project_name']}", "", "Current workflow:"]
            for stage in report["stages"]:
                lines.append(f"• {stage['title']}: {stage['status'].replace('_', ' ')} — {stage['detail']}")
                if stage.get("guidance"):
                    lines.append(f"   {stage['guidance']}")
            lines.extend(["", "This assistant will connect your selected inlet, outlet and optional wall surfaces to the fluid region. It can update the mesh profile, but it will not create a mesh, solver dictionary or solver run."])
            self.overview_page.summary.setText("\n".join(lines))
        except Exception as exc:
            QMessageBox.critical(self, "PEx workbench", str(exc))
        finally:
            self.show()
            self.raise_()
            self.activateWindow()

    def _button(self, label: str):
        from PySide6.QtWidgets import QPushButton
        return QPushButton(label)

    def profile_combo_changed(self, profile: str):
        self.profile = profile
        advanced = profile in {"advanced", "expert"}
        expert = profile == "expert"
        boundary_page = getattr(self, "boundary_page", None)
        if boundary_page is not None:
            boundary_page.thermal_enabled.setVisible(advanced)
            for widget in (boundary_page.thermal_selection, boundary_page.thermal_temperature):
                label = boundary_page.thermal_form.labelForField(widget)
                if label is not None:
                    label.setVisible(advanced)
                widget.setVisible(advanced)
        mesh_page = getattr(self, "mesh_page", None)
        if mesh_page is not None:
            for widget in (mesh_page.first_height, mesh_page.growth):
                label = mesh_page.mesh_form.labelForField(widget)
                if label is not None:
                    label.setVisible(advanced)
                widget.setVisible(advanced)
            label = mesh_page.mesh_form.labelForField(mesh_page.yplus)
            if label is not None:
                label.setVisible(expert)
            mesh_page.yplus.setVisible(expert)

    def _name_for(self, kind: str, reference: str) -> str:
        if kind == "region":
            items = self.model.regions
        else:
            items = getattr(self.model, "named_selections", [])
        return next((x.name for x in items if x.id == reference), reference)

    def accept(self):
        if not self.boundary_values:
            QMessageBox.warning(self, "No boundary setup", "Complete the boundary setup before applying the wizard.")
            return
        try:
            result = apply_guided_boundary_setup(
                self.root,
                fluid_region=self.boundary_values["region"],
                inlet_selection=self.boundary_values["inlet"],
                outlet_selection=self.boundary_values["outlet"],
                inlet_speed_m_s=self.boundary_values["speed"],
                direction=self.boundary_values["direction"],
                outlet_pressure_pa=self.boundary_values["pressure"],
                wall_selections=self.boundary_values["walls"],
                thermal_wall_selection=self.boundary_values["thermal_wall"],
                wall_temperature_K=self.boundary_values["wall_temperature"],
            )
            set_guidance_profile(self.root, self.profile)
            if self.mesh_values.get("save"):
                update_mesh_profile(
                    self.root,
                    global_size_m=self.mesh_values["global"],
                    minimum_size_m=self.mesh_values["minimum"],
                    layers=self.mesh_values["layers"],
                    first_layer_height_m=self.mesh_values["first_height"],
                    layer_growth_rate=self.mesh_values["growth"],
                    target_y_plus=self.mesh_values["yplus"],
                )
            report = inspect_project(self.root)
            report_path = write_preparation_report(self.root, report)
        except Exception as exc:
            QMessageBox.critical(self, "PEx preparation failed", str(exc))
            return

        QMessageBox.information(
            self,
            "PEx project setup saved",
            "Boundary conditions and selected mesh settings have been saved.\n\n"
            f"Created/updated boundary records: {', '.join(result['boundary_actions'])}\n"
            f"Readiness report: {report_path}\n\n"
            "No CAD Boolean, mesh, solver input or solver run was generated. Review the project readiness report before continuing.",
        )
        super().accept()
