"""Guided physical-domain and conformal-topology workbench."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from pex.model.service import ModelStore
from pex.model.topology import (
    TopologyError,
    build_topology_mesh,
    check_topology_geo,
    classify_geometry,
    export_topology_geo,
    initialize_topology_plan,
    load_topology_plan,
    validate_topology,
)


class TopologyWorkbenchDialog(QDialog):
    """Project-local editor for parent/child physical-domain assignments."""

    def __init__(self, project_root: Path, parent=None):
        super().__init__(parent)
        self.project_root = Path(project_root).expanduser().resolve()
        self.setWindowTitle("PEx — Physical Domains & Topology")
        self.resize(1060, 760)
        self.setMinimumSize(820, 600)
        self._build_ui()
        self._refresh()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        title = QLabel("Physical Domains & Conformal Topology")
        title.setStyleSheet("font-size:21px;font-weight:750;color:#f4f7fb")
        subtitle = QLabel(
            "Assign every body a physical role, review parent/child ownership, then build conformal OpenCASCADE fragments. "
            "Solver handoff remains separate."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color:#91a2b7")
        outer.addWidget(title)
        outer.addWidget(subtitle)

        self.state_label = QLabel("Topology plan not initialised")
        self.state_label.setStyleSheet("font-weight:650;color:#59c3e6")
        outer.addWidget(self.state_label)

        form_host = QWidget()
        form = QFormLayout(form_host)
        self.geometry_combo = QComboBox()
        self.role = QComboBox()
        self.role.addItem("Porous fluid subregion", "porous")
        self.role.addItem("Fan / actuator fluid zone", "actuator")
        self.role.addItem("Solid obstruction", "solid")
        self.role.addItem("Reference-only geometry (exclude from mesh)", "reference")
        self.role.currentIndexChanged.connect(self._sync_role_fields)
        self.region_name = QLineEdit()
        self.material = QComboBox()
        self.porous_model = QComboBox()
        self.porous_model.addItems(["none", "darcy", "darcy_forchheimer"])
        self.darcy = QLineEdit()
        self.darcy.setPlaceholderText("x,y,z in 1/m² (e.g. 1.54e8,1.54e8,1.54e7)")
        self.forchheimer = QLineEdit()
        self.forchheimer.setPlaceholderText("x,y,z in 1/m (use 0,0,0 only when justified)")
        self.airflow = self._spin(0.0, 1e6, 5)
        self.pressure = self._spin(0.0, 1e9, 3)
        self.heat = self._spin(0.0, 1e12, 1)
        form.addRow("Geometry body", self.geometry_combo)
        form.addRow("Physical representation", self.role)
        form.addRow("Physical region name", self.region_name)
        form.addRow("Material", self.material)
        form.addRow("Porous model", self.porous_model)
        form.addRow("Darcy resistance (x,y,z)", self.darcy)
        form.addRow("Forchheimer resistance (x,y,z)", self.forchheimer)
        form.addRow("Fan airflow (m³/s)", self.airflow)
        form.addRow("Fan pressure rise (Pa)", self.pressure)
        form.addRow("Equipment thermal power (W)", self.heat)
        outer.addWidget(form_host)

        row = QHBoxLayout()
        self.init_button = QPushButton("Initialise from room envelope")
        self.init_button.clicked.connect(self._initialise)
        row.addWidget(self.init_button)
        self.assign_button = QPushButton("Assign selected body")
        self.assign_button.setObjectName("Primary")
        self.assign_button.clicked.connect(self._assign)
        row.addWidget(self.assign_button)
        self.validate_button = QPushButton("Validate ownership")
        self.validate_button.clicked.connect(self._validate)
        row.addWidget(self.validate_button)
        outer.addLayout(row)

        actions = QHBoxLayout()
        self.export_button = QPushButton("Export topology recipe")
        self.export_button.clicked.connect(self._export)
        actions.addWidget(self.export_button)
        self.check_button = QPushButton("Check Gmsh geometry")
        self.check_button.clicked.connect(self._check)
        actions.addWidget(self.check_button)
        self.mesh_button = QPushButton("Build 3D mesh…")
        self.mesh_button.clicked.connect(self._mesh)
        actions.addWidget(self.mesh_button)
        outer.addLayout(actions)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        self.output.setStyleSheet("background:#0a1320;color:#dce7f3;border:1px solid #28394e")
        outer.addWidget(self.output, 1)
        note = QLabel(
            "Important: Boolean fragments create conformal regions, but do not validate the physics. "
            "Porous coefficients, fan duty, thermal conditions, boundary-layer generation and solver mappings need separate review."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#d8b46a")
        outer.addWidget(note)
        self._sync_role_fields()

    def _sync_role_fields(self) -> None:
        role = self.role.currentData()
        self.material.setEnabled(role != "reference")
        self.porous_model.setEnabled(role == "porous")
        self.darcy.setEnabled(role == "porous")
        self.forchheimer.setEnabled(role == "porous")
        self.airflow.setEnabled(role == "actuator")
        self.pressure.setEnabled(role == "actuator")
        self.heat.setEnabled(role == "porous")

    @staticmethod
    def _spin(minimum: float, maximum: float, decimals: int) -> QDoubleSpinBox:
        widget = QDoubleSpinBox()
        widget.setRange(minimum, maximum)
        widget.setDecimals(decimals)
        widget.setValue(0.0)
        widget.setKeyboardTracking(False)
        return widget

    def _log(self, text: str) -> None:
        self.output.append(text)

    @staticmethod
    def _is_envelope(item) -> bool:
        return any(
            str(tag).strip().lower() == "envelope"
            for tag in getattr(item, "tags", [])
        )

    def _refresh(self) -> None:
        try:
            model = ModelStore(self.project_root).load()
            self.geometry_combo.clear()

            envelopes = [
                item for item in model.geometry
                if self._is_envelope(item)
            ]
            envelope_ids = {item.id for item in envelopes}

            try:
                plan = load_topology_plan(self.project_root)
                container_id = plan.container_geometry_id
                assignments = {
                    x.geometry_id: x.role for x in plan.assignments
                }
                container = next(
                    (x for x in model.geometry if x.id == container_id),
                    None,
                )
                if container is None:
                    raise TopologyError(
                        "The topology container geometry no longer exists."
                    )

                self.state_label.setText(
                    f"Container: {container.name} · "
                    f"{len(plan.assignments)} child assignments"
                )

            except TopologyError:
                container_id = (
                    envelopes[0].id if len(envelopes) == 1 else None
                )
                assignments = {}

                if len(envelopes) == 1:
                    self.state_label.setText(
                        f"Envelope: {envelopes[0].name} · "
                        "topology plan not initialised"
                    )
                elif len(envelopes) > 1:
                    self.state_label.setText(
                        "Multiple computational envelopes detected. "
                        "Resolve ambiguity before topology initialisation."
                    )
                else:
                    self.state_label.setText(
                        "Topology plan not initialised"
                    )

            # Never expose computational envelopes as child bodies.
            excluded_ids = envelope_ids | (
                {container_id} if container_id else set()
            )

            for item in model.geometry:
                if item.id in excluded_ids:
                    continue

                label = item.name + (
                    f"  [{assignments[item.id]}]"
                    if item.id in assignments else "  [unassigned]"
                )
                self.geometry_combo.addItem(label, item.id)

            self.material.clear()
            for material in model.materials:
                self.material.addItem(material.name, material.name)

            if self.material.findText("Air") >= 0:
                self.material.setCurrentText("Air")

        except Exception as exc:
            self._log(f"Could not load engineering model: {exc}")

    def _initialise(self) -> None:
        try:
            model = ModelStore(self.project_root).load()

            envelopes = [
                item for item in model.geometry
                if self._is_envelope(item)
            ]

            if len(envelopes) > 1:
                raise TopologyError(
                    "Multiple computational envelopes are tagged. "
                    "Keep exactly one envelope before initialising topology."
                )

            if len(envelopes) == 1:
                container_geometry = envelopes[0]
                matching_regions = [
                    region for region in model.regions
                    if container_geometry.id in region.geometry_ids
                ]

                if len(matching_regions) != 1:
                    raise TopologyError(
                        "The computational envelope must belong to "
                        "exactly one physical region before initialisation."
                    )

                container_region = matching_regions[0]

            else:
                fluid_regions = [
                    region for region in model.regions
                    if str(region.role).strip().lower() == "fluid"
                ]

                if len(fluid_regions) != 1:
                    raise TopologyError(
                        "Could not uniquely identify the background fluid "
                        "region. Assign the computational envelope in "
                        "Model Studio first."
                    )

                container_region = fluid_regions[0]
                matching_geometry = [
                    geometry for geometry in model.geometry
                    if geometry.id in container_region.geometry_ids
                ]

                if len(matching_geometry) != 1:
                    raise TopologyError(
                        "The background fluid region must identify exactly "
                        "one enclosing geometry."
                    )

                container_geometry = matching_geometry[0]

            plan = initialize_topology_plan(
                self.project_root,
                container_geometry=container_geometry.id,
                container_region=container_region.id,
            )

            self._log(
                f"Initialised topology plan. "
                f"Container: {container_geometry.name}; "
                f"background region: {container_region.name}; "
                f"plan {plan.plan_id}"
            )
            self._refresh()

        except Exception as exc:
            QMessageBox.warning(
                self,
                "Topology initialisation",
                str(exc),
            )

    def _assign(self) -> None:
        geometry_id = self.geometry_combo.currentData()
        if not geometry_id:
            QMessageBox.information(self, "Select geometry", "Choose a child geometry body first.")
            return
        role = self.role.currentData()
        region_name = self.region_name.text().strip()
        material = str(self.material.currentData() or self.material.currentText())
        try:
            assignment = classify_geometry(
                self.project_root,
                geometry=str(geometry_id),
                role=role,
                region_name=region_name or None,
                material=material,
                porous_model=self.porous_model.currentText() if role == "porous" else "none",
                darcy_resistance_per_m2=self._parse_triplet(self.darcy.text()) if role == "porous" else None,
                forchheimer_resistance_per_m=self._parse_triplet(self.forchheimer.text()) if role == "porous" else None,
                airflow_m3_s=self.airflow.value(),
                pressure_rise_pa=self.pressure.value(),
                thermal_power_w=self.heat.value(),
            )
            self._log(f"Assigned geometry {geometry_id} as {role}; region={assignment.region_id}; equipment={assignment.equipment_id}")
            self._refresh()
        except Exception as exc:
            QMessageBox.warning(self, "Physical-domain assignment", str(exc))

    @staticmethod
    def _parse_triplet(value: str):
        if not value.strip():
            return None
        import math
        parts = tuple(float(x.strip()) for x in value.split(","))
        if len(parts) != 3 or not all(math.isfinite(x) for x in parts):
            raise ValueError("Enter exactly three finite comma-separated components (x,y,z).")
        return parts

    def _validate(self) -> None:
        try:
            findings, summary = validate_topology(self.project_root)
            self._log(f"\nTopology preflight: {summary['errors']} error(s), {summary['warnings']} warning(s). Geometry ready: {summary['geometry_ready']}.")
            for item in findings:
                self._log(f"{item.severity.upper()} [{item.code}] {item.message}\n  Next: {item.action}")
        except Exception as exc:
            QMessageBox.warning(self, "Topology validation", str(exc))

    def _export(self) -> None:
        try:
            path = export_topology_geo(self.project_root)
            self._log(f"\nGenerated topology recipe: {path}\nOpenCASCADE BooleanFragments are included; no mesh generated.")
        except Exception as exc:
            QMessageBox.warning(self, "Topology export", str(exc))

    def _check(self) -> None:
        try:
            export_topology_geo(self.project_root)
            report = check_topology_geo(self.project_root)
            self._log(f"\nGmsh parse check: {'PASS' if report['parse_passed'] else 'FAIL'}\n{report['log_tail'][-5000:]}")
        except Exception as exc:
            QMessageBox.warning(self, "Gmsh geometry check", str(exc))

    def _mesh(self) -> None:
        answer = QMessageBox.question(
            self,
            "Generate 3D mesh?",
            "This will generate a new project-local MSH4 mesh from the current topology recipe. It does not create solver inputs or run a solver. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            export_topology_geo(self.project_root)
            report = build_topology_mesh(self.project_root)
            self._log(f"\nMesh generated: {report['mesh_file']}\nNodes={report['mesh_counts'].get('node_count')} Elements={report['mesh_counts'].get('element_count')}\nGmsh check={report['mesh_check'].get('consistency_check_passed')}")
        except Exception as exc:
            QMessageBox.warning(self, "3D mesh generation", str(exc))
