"""PEx parametric engineering model editor (schematic XY viewport, not CAD)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPen, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGraphicsScene,
    QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QSplitter, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget, QInputDialog,
)

from pex.model.schema import (
    BoundaryCondition, BoundaryKind, BoundaryPhysics, BoxGeometry, CylinderGeometry, NamedSelection,
    EngineeringModel, Equipment, EquipmentKind, Material, MaterialCategory,
    PhysicsModel, Point3D, Region, RegionRole,
)
from pex.model.service import ModelStore, ModelStoreError, validate_model, write_plan_preview
from .geometry_workbench import GeometryWorkbenchDialog
from .topology_workbench import TopologyWorkbenchDialog
from .preparation_wizard import PreparationWizardDialog
from .physics_solver_workbench import PhysicsSolverWorkbenchDialog
from .cad_mesh_workbench import CadMeshWorkbenchDialog


STYLE = """
QDialog, QWidget { background:#0c111b; color:#e5eaf2; font-family:'Inter','Segoe UI',sans-serif; font-size:13px; }
QFrame { border:0; }
QLabel#Title { font-size:21px; font-weight:750; color:#f5f8fc; }
QLabel#Subtle { color:#91a2b7; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox { background:#111c2a; border:1px solid #304157; border-radius:5px; padding:6px; color:#e8eef6; }
QPushButton { background:#1b2b40; border:1px solid #38506a; border-radius:6px; padding:7px 11px; color:#e8eef6; }
QPushButton#Primary { background:#087da4; border-color:#1598c0; color:white; }
QTreeWidget, QGraphicsView { background:#0a1320; border:1px solid #28394e; border-radius:7px; }
QTreeWidget::item { padding:5px; }
QTreeWidget::item:selected { background:#174c67; }
"""


class ModelStudioDialog(QDialog):
    """Edit canonical geometry/equipment/regions/boundaries and model settings."""

    def __init__(self, project_root: Path, workspace_document: dict[str, Any] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PEx — Engineering Model Studio")
        self.resize(1500, 900)
        self.setMinimumSize(1080, 680)
        self.setStyleSheet(STYLE)
        self.store = ModelStore.open_or_create(project_root, workspace_document)
        self.model = self.store.load()
        self.fields: dict[str, QWidget] = {}
        self.selection: tuple[str, str] | None = None
        self._build_ui()
        self._refresh_tree()
        self._render_plan()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        header = QVBoxLayout()
        title = QLabel("Engineering Model Studio")
        title.setObjectName("Title")
        subtitle = QLabel("Parametric physical model · geometry, equipment, domains, boundaries and simulation controls")
        subtitle.setObjectName("Subtle")
        header.addWidget(title); header.addWidget(subtitle)
        outer.addLayout(header)

        # Two rows: model edits, then the workbench launchers. A single row of 15
        # buttons was wider than the window, so Qt clipped every label.
        toolbar = QHBoxLayout()
        for label, slot in (
            ("Add box", self.add_box), ("Add cylinder", self.add_cylinder),
            ("Add equipment…", self.add_equipment_dialog),
            ("Add material", self.add_material),
            ("Add region", self.add_region), ("Add boundary", self.add_boundary),
        ):
            button = QPushButton(label); button.clicked.connect(slot); toolbar.addWidget(button)
        toolbar.addStretch(1)
        workbenches = QHBoxLayout()
        workbench_label = QLabel("Workbenches"); workbench_label.setObjectName("Subtle")
        workbenches.addWidget(workbench_label)
        for label, slot in (
            ("3D Geometry…", self.open_3d_geometry),
            ("Physical Domains && Topology…", self.open_topology_workbench),
            ("CAD && Meshing…", self.open_cad_mesh_workbench),
            ("Physics && Solver…", self.open_physics_solver_workbench),
            ("Guided Preparation…", self.open_guided_preparation),
        ):
            button = QPushButton(label); button.clicked.connect(slot); workbenches.addWidget(button)
        workbenches.addStretch(1)
        delete_button = QPushButton("Delete selected"); delete_button.clicked.connect(self.delete_selected); toolbar.addWidget(delete_button)
        validate_button = QPushButton("Validate model"); validate_button.clicked.connect(self.validate); toolbar.addWidget(validate_button)
        export_button = QPushButton("Export model"); export_button.clicked.connect(self.export_model); toolbar.addWidget(export_button)
        save_button = QPushButton("Save model"); save_button.setObjectName("Primary"); save_button.clicked.connect(self.save); toolbar.addWidget(save_button)
        outer.addLayout(toolbar)
        outer.addLayout(workbenches)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget(); self.tree.setHeaderLabel("Model tree"); self.tree.setMinimumWidth(210); self.tree.setMaximumWidth(310)
        self.tree.currentItemChanged.connect(self._selection_changed)
        split.addWidget(self.tree)

        center = QWidget(); center_layout = QVBoxLayout(center); center_layout.setContentsMargins(8, 0, 8, 0)
        preview_header = QHBoxLayout()
        preview_title = QLabel("Geometry plan view"); preview_title.setObjectName("Title"); preview_title.setStyleSheet("font-size:16px")
        preview_header.addWidget(preview_title); preview_header.addStretch(1)
        self.preview_note = QLabel("XY projection · schematic only · not CAD or a computational mesh")
        self.preview_note.setObjectName("Subtle"); preview_header.addWidget(self.preview_note)
        center_layout.addLayout(preview_header)
        self.scene = QGraphicsScene(self)
        self.view = QGraphicsView(self.scene); self.view.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing); self.view.setMinimumWidth(400)
        center_layout.addWidget(self.view, 1)
        self.preview_status = QLabel("Select an item in the model tree to edit its properties."); self.preview_status.setObjectName("Subtle")
        center_layout.addWidget(self.preview_status)
        split.addWidget(center)

        inspector_host = QWidget(); inspector_host.setMinimumWidth(290); inspector_host.setMaximumWidth(390)
        inspector_layout = QVBoxLayout(inspector_host); inspector_layout.setContentsMargins(6, 0, 0, 0)
        inspector_title = QLabel("Properties"); inspector_title.setObjectName("Title"); inspector_title.setStyleSheet("font-size:16px")
        inspector_layout.addWidget(inspector_title)
        self.selection_label = QLabel("No selection"); self.selection_label.setObjectName("Subtle"); self.selection_label.setWordWrap(True)
        inspector_layout.addWidget(self.selection_label)
        self.form_host = QWidget(); self.form = QFormLayout(self.form_host); self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.form_scroll = QScrollArea(); self.form_scroll.setWidgetResizable(True); self.form_scroll.setWidget(self.form_host)
        inspector_layout.addWidget(self.form_scroll, 1)
        apply_button = QPushButton("Apply property changes"); apply_button.clicked.connect(self.apply_properties); inspector_layout.addWidget(apply_button)
        split.addWidget(inspector_host)
        split.setSizes([245, 850, 330])
        outer.addWidget(split, 1)
        footer = QLabel(f"Project: {self.store.root}   |   Model file: {self.store.path.name}")
        footer.setObjectName("Subtle"); outer.addWidget(footer)

    def _refresh_tree(self) -> None:
        self.tree.clear()
        groups = [
            ("Geometry", "geometry", self.model.geometry),
            ("Equipment / HVAC", "equipment", self.model.equipment),
            ("Materials", "materials", self.model.materials),
            ("Physical regions", "regions", self.model.regions),
            ("Boundaries", "boundaries", self.model.boundaries),
            ("Named selections", "named_selections", self.model.named_selections),
        ]
        for label, kind, items in groups:
            parent = QTreeWidgetItem([f"{label} ({len(items)})"])
            parent.setData(0, Qt.ItemDataRole.UserRole, ("group", kind))
            self.tree.addTopLevelItem(parent)
            for item in items:
                child = QTreeWidgetItem([item.name])
                child.setData(0, Qt.ItemDataRole.UserRole, (kind, item.id))
                parent.addChild(child)
            parent.setExpanded(True)
        settings = QTreeWidgetItem(["Model settings"])
        self.tree.addTopLevelItem(settings); settings.setExpanded(True)
        for key, label in (("physics", "Physics configuration"), ("mesh", "Mesh controls"), ("solver", "Solver controls"), ("verification", "Verification criteria")):
            child = QTreeWidgetItem([label]); child.setData(0, Qt.ItemDataRole.UserRole, ("settings", key)); settings.addChild(child)

    def _render_plan(self) -> None:
        self.scene.clear()
        scale = 55.0
        extents = []
        for obj in self.model.geometry:
            if isinstance(obj, BoxGeometry):
                extents.append((obj.position.x_m, obj.position.y_m, obj.position.x_m + obj.length_m, obj.position.y_m + obj.width_m))
            elif isinstance(obj, CylinderGeometry):
                extents.append((obj.position.x_m - obj.radius_m, obj.position.y_m - obj.radius_m, obj.position.x_m + obj.radius_m, obj.position.y_m + obj.radius_m))
        if extents:
            xmin = min(x[0] for x in extents) - 1; ymin = min(x[1] for x in extents) - 1
            xmax = max(x[2] for x in extents) + 1; ymax = max(x[3] for x in extents) + 1
        else:
            xmin = ymin = -1; xmax = ymax = 10
        left, top = xmin * scale, -ymax * scale
        width, height = max(600, (xmax - xmin) * scale), max(420, (ymax - ymin) * scale)
        self.scene.setSceneRect(left, top, width, height)
        grid_pen = QPen(Qt.GlobalColor.darkGray); grid_pen.setWidthF(0.5)
        for x in range(int(xmin), int(xmax) + 1):
            self.scene.addLine(x * scale, top, x * scale, top + height, grid_pen)
        for y in range(int(ymin), int(ymax) + 1):
            self.scene.addLine(left, -y * scale, left + width, -y * scale, grid_pen)
        equipment_geometry = {item.geometry_id for item in self.model.equipment if item.geometry_id}
        for obj in self.model.geometry:
            if not obj.visible: continue
            selected = self.selection == ("geometry", obj.id)
            color = Qt.GlobalColor.cyan if selected else Qt.GlobalColor.yellow if obj.id in equipment_geometry else Qt.GlobalColor.green
            pen = QPen(color); pen.setWidthF(2.4 if selected else 1.5)
            # Translucent fill: the old 1-px Dense4Pattern aliased to solid colour at some zoom levels.
            fill = QColor(color); fill.setAlpha(70 if selected else 40); brush = QBrush(fill)
            if isinstance(obj, BoxGeometry):
                x = obj.position.x_m * scale; y = -(obj.position.y_m + obj.width_m) * scale
                item = self.scene.addRect(x, y, obj.length_m * scale, obj.width_m * scale, pen, brush)
                self.scene.addText(obj.name).setPos(x + 4, y + 4)
            else:
                cx = obj.position.x_m * scale; cy = -obj.position.y_m * scale; r = obj.radius_m * scale
                item = self.scene.addEllipse(cx-r, cy-r, 2*r, 2*r, pen, brush)
                self.scene.addText(obj.name).setPos(cx + r + 4, cy)
            item.setData(0, obj.id)
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _selection_changed(self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None) -> None:
        if current is None:
            self.selection = None; return
        value = current.data(0, Qt.ItemDataRole.UserRole)
        if not value:
            return
        self.selection = tuple(value)
        self._load_properties(*self.selection)
        self._render_plan()

    def _clear_form(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields.clear()

    def _add_text(self, key: str, label: str, value: str = "") -> None:
        widget = QLineEdit(str(value)); self.form.addRow(label, widget); self.fields[key] = widget

    def _add_combo(self, key: str, label: str, choices: list[str], value: str) -> None:
        widget = QComboBox(); widget.addItems(choices)
        if value in choices: widget.setCurrentText(value)
        self.form.addRow(label, widget); self.fields[key] = widget

    def _add_float(self, key: str, label: str, value: float | None, minimum: float = -1e9, maximum: float = 1e9) -> None:
        widget = QDoubleSpinBox(); widget.setDecimals(6); widget.setRange(minimum, maximum); widget.setValue(float(value or 0.0)); widget.setKeyboardTracking(False)
        self.form.addRow(label, widget); self.fields[key] = widget

    def _add_int(self, key: str, label: str, value: int, minimum: int = 0, maximum: int = 100000) -> None:
        widget = QSpinBox(); widget.setRange(minimum, maximum); widget.setValue(int(value)); self.form.addRow(label, widget); self.fields[key] = widget

    def _add_check(self, key: str, label: str, value: bool) -> None:
        widget = QCheckBox(); widget.setChecked(bool(value)); self.form.addRow(label, widget); self.fields[key] = widget

    @staticmethod
    def _plain(value: Any) -> Any:
        return value.value if hasattr(value, "value") else value

    def _load_properties(self, kind: str, item_id: str) -> None:
        self._clear_form()
        self.selection_label.setText(f"Selected: {kind} / {item_id}")
        if kind == "group":
            self.selection_label.setText("Select an item to edit its properties. Use the toolbar to add geometry, equipment, regions and boundaries.")
            return
        if kind == "geometry":
            obj = next(x for x in self.model.geometry if x.id == item_id)
            self._add_text("name", "Name", obj.name)
            self._add_float("position.x_m", "X position (m)", obj.position.x_m)
            self._add_float("position.y_m", "Y position (m)", obj.position.y_m)
            self._add_float("position.z_m", "Z position (m)", obj.position.z_m)
            self._add_float("rotation_deg.x_deg", "Rotation X (deg)", obj.rotation_deg.x_deg)
            self._add_float("rotation_deg.y_deg", "Rotation Y (deg)", obj.rotation_deg.y_deg)
            self._add_float("rotation_deg.z_deg", "Rotation Z (deg)", obj.rotation_deg.z_deg)
            if isinstance(obj, BoxGeometry):
                self._add_float("length_m", "Length (m)", obj.length_m, 1e-6)
                self._add_float("width_m", "Width (m)", obj.width_m, 1e-6)
                self._add_float("height_m", "Height (m)", obj.height_m, 1e-6)
            else:
                self._add_float("radius_m", "Radius (m)", obj.radius_m, 1e-6)
                self._add_float("height_m", "Height (m)", obj.height_m, 1e-6)
                self._add_combo("axis", "Cylinder axis", ["x", "y", "z"], obj.axis)
        elif kind == "equipment":
            obj = next(x for x in self.model.equipment if x.id == item_id)
            self._add_text("name", "Name", obj.name)
            self._add_combo("kind", "Equipment type", [x.value for x in EquipmentKind], self._plain(obj.kind))
            self._add_text("geometry_id", "Geometry ID", obj.geometry_id or "")
            self._add_int("quantity", "Quantity", obj.quantity, 1)
            for key, label in (("power_w", "Electrical power (W)"), ("thermal_power_w", "Thermal load (W)"), ("airflow_m3_s", "Airflow (m³/s)"), ("pressure_rise_pa", "Pressure rise (Pa)"), ("rotational_speed_rpm", "Speed (rpm)")):
                self._add_float(key, label, getattr(obj, key), 0)
            self._add_text("notes", "Notes", obj.notes)
        elif kind == "materials":
            obj = next(x for x in self.model.materials if x.id == item_id)
            self._add_text("name", "Material name", obj.name)
            self._add_combo("category", "Category", [x.value for x in MaterialCategory], self._plain(obj.category))
            for key, label in (("density_kg_m3", "Density (kg/m³)"), ("dynamic_viscosity_pa_s", "Dynamic viscosity (Pa·s)"), ("specific_heat_j_kg_k", "Specific heat (J/kg·K)"), ("thermal_conductivity_w_m_k", "Thermal conductivity (W/m·K)"), ("reference_temperature_K", "Reference temperature (K)")):
                self._add_float(key, label, getattr(obj, key), 0)
            self._add_text("source", "Property source", obj.source)
            self._add_text("notes", "Notes", obj.notes)
        elif kind == "regions":
            obj = next(x for x in self.model.regions if x.id == item_id)
            self._add_text("name", "Region name", obj.name)
            self._add_combo("role", "Physical role", [x.value for x in RegionRole], self._plain(obj.role))
            self._add_combo("material_id", "Material", ["", *[x.id for x in self.model.materials]], obj.material_id or "")
            self._add_text("geometry_ids", "Geometry IDs (comma-separated)", ",".join(obj.geometry_ids))
            self._add_combo("porous_model", "Porous model", ["none", "darcy", "darcy_forchheimer"], obj.porous_model)
            self._add_text("notes", "Notes", obj.notes)
        elif kind == "boundaries":
            obj = next(x for x in self.model.boundaries if x.id == item_id)
            self._add_text("name", "Boundary name", obj.name)
            self._add_combo("region_id", "Physical region", [x.id for x in self.model.regions], obj.region_id)
            self._add_text("geometry_ids", "Geometry IDs (comma-separated)", ",".join(obj.geometry_ids))
            self._add_text("named_selection_ids", "Named selection IDs (comma-separated)", ",".join(obj.named_selection_ids))
            self._add_combo("kind", "Boundary type", [x.value for x in BoundaryKind], self._plain(obj.kind))
            self._add_combo("physics", "Physics", [x.value for x in BoundaryPhysics], self._plain(obj.physics))
            self._add_text("condition", "Condition", obj.condition)
            self._add_text("quantity", "Quantity", obj.quantity)
            self._add_float("value", "Value", obj.value)
            self._add_text("units", "Units", obj.units)
            self._add_combo("profile", "Profile", ["uniform", "component", "tabulated", "field"], obj.profile)
        elif kind == "named_selections":
            obj = next(x for x in self.model.named_selections if x.id == item_id)
            self._add_text("name", "Selection name", obj.name)
            self._add_combo("entity_dimension", "Entity dimension", ["point", "curve", "surface", "volume"], obj.entity_dimension)
            self._add_text("geometry_ids", "Geometry IDs (comma-separated)", ",".join(obj.geometry_ids))
            self._add_text("subentities", "Semantic faces (comma-separated)", ",".join(obj.subentities))
            self._add_combo("selection_method", "Selection method", ["whole_geometry", "semantic_labels"], obj.selection_method)
            self._add_text("notes", "Notes", obj.notes)
        elif kind == "settings":
            self._load_settings(item_id)

    def _load_settings(self, setting: str) -> None:
        self.selection_label.setText(f"Model settings: {setting}")
        if setting == "physics":
            p = self.model.physics
            self._add_text("models", "Active physics (comma-separated IDs)", ",".join(self._plain(x) for x in p.models))
            self._add_combo("fluid_formulation", "Fluid formulation", ["incompressible", "compressible", "low_mach"], p.fluid_formulation)
            self._add_text("turbulence_model", "Turbulence closure", p.turbulence_model)
            self._add_check("energy_equation", "Solve energy equation", p.energy_equation)
            self._add_text("buoyancy_model", "Buoyancy model", p.buoyancy_model)
            self._add_text("radiation_model", "Radiation model", p.radiation_model)
            self._add_float("gravity.z_m", "Gravity Z (m/s²)", p.gravity_m_s2.z_m)
            self._add_text("expert_equation_notes", "Equation / closure notes", p.expert_equation_notes)
        elif setting == "mesh":
            m = self.model.mesh
            self._add_combo("engine", "Meshing engine", ["gmsh", "salome", "snappyhexmesh", "cfmesh", "imported", "solver_native"], m.engine)
            self._add_float("global_size_m", "Global size (m)", m.global_size_m, 1e-8)
            self._add_float("minimum_size_m", "Minimum size (m)", m.minimum_size_m, 1e-8)
            self._add_float("growth_rate", "Growth rate", m.growth_rate, 1.0, 5.0)
            self._add_int("boundary_layers", "Boundary layers", m.boundary_layers, 0, 100)
            self._add_float("first_layer_height_m", "First layer height (m)", m.first_layer_height_m, 1e-8)
            self._add_float("target_y_plus", "Target y+ (0 = unset)", m.target_y_plus or 0, 0)
        elif setting == "solver":
            s = self.model.solver
            self._add_text("adapter", "Solver adapter", s.adapter)
            self._add_text("formulation", "Solver formulation", s.formulation)
            self._add_combo("run_mode", "Run mode", ["steady", "transient"], s.run_mode)
            self._add_float("start_time_s", "Start time (s)", s.start_time_s)
            self._add_float("end_time_s", "End time (s)", s.end_time_s, 1e-9)
            self._add_float("time_step_s", "Time step (s; 0 = unset)", s.time_step_s or 0, 0)
            self._add_int("maximum_iterations", "Maximum iterations", s.maximum_iterations, 1)
            self._add_float("absolute_tolerance", "Absolute tolerance", s.absolute_tolerance, 1e-16)
            self._add_float("relative_tolerance", "Relative tolerance", s.relative_tolerance, 1e-16)
            self._add_check("parallel", "Parallel execution", s.parallel)
            self._add_int("cores", "CPU cores", s.cores, 1)
            self._add_text("decomposition", "Decomposition", s.decomposition)
        elif setting == "verification":
            v = self.model.verification
            self._add_float("mass_balance_tolerance_percent", "Mass balance tolerance (%)", v.mass_balance_tolerance_percent, 1e-6)
            self._add_float("energy_balance_tolerance_percent", "Energy balance tolerance (%)", v.energy_balance_tolerance_percent, 1e-6)
            self._add_check("mesh_independence_required", "Require mesh independence", v.mesh_independence_required)
            self._add_check("benchmark_required", "Require benchmark comparison", v.benchmark_required)
            self._add_check("measurement_comparison_required", "Require measurement comparison", v.measurement_comparison_required)
            self._add_text("acceptance_notes", "Acceptance notes", v.acceptance_notes)

    def _field_value(self, key: str) -> Any:
        widget = self.fields[key]
        if isinstance(widget, QLineEdit): return widget.text().strip()
        if isinstance(widget, QComboBox): return widget.currentText()
        if isinstance(widget, QDoubleSpinBox): return widget.value()
        if isinstance(widget, QSpinBox): return widget.value()
        if isinstance(widget, QCheckBox): return widget.isChecked()
        raise TypeError(f"Unsupported property editor widget for {key}")

    def apply_properties(self) -> bool:
        if not self.selection: return True
        kind, item_id = self.selection
        data = self.model.model_dump(mode="json")
        try:
            if kind in ("geometry", "equipment", "materials", "regions", "boundaries", "named_selections"):
                collection = data[kind]
                target = next(x for x in collection if x["id"] == item_id)
                for key in self.fields:
                    value = self._field_value(key)
                    if key.startswith(("position.", "rotation_deg.")):
                        group, field_name = key.split(".", 1)
                        target.setdefault(group, {})[field_name] = value
                    elif key in ("geometry_ids", "named_selection_ids", "subentities"):
                        target[key] = [x.strip() for x in str(value).split(",") if x.strip()]
                    elif kind == "materials" and key in ("density_kg_m3", "dynamic_viscosity_pa_s", "specific_heat_j_kg_k", "thermal_conductivity_w_m_k", "reference_temperature_K") and value == 0:
                        target[key] = None
                    else:
                        target[key] = value
            elif kind == "settings":
                target = data["physics" if item_id == "physics" else item_id]
                for key in self.fields:
                    value = self._field_value(key)
                    if item_id == "physics" and key == "models":
                        target[key] = [x.strip() for x in value.split(",") if x.strip()]
                    elif item_id == "physics" and key.startswith("gravity_m_s2."):
                        target.setdefault("gravity_m_s2", {})[key.split(".", 1)[1]] = value
                    elif item_id == "mesh" and key in ("target_y_plus", "first_layer_height_m") and value == 0:
                        target[key] = None
                    elif item_id == "solver" and key == "time_step_s" and value == 0:
                        target[key] = None
                    elif kind == "materials" and key in ("density_kg_m3", "dynamic_viscosity_pa_s", "specific_heat_j_kg_k", "thermal_conductivity_w_m_k", "reference_temperature_K") and value == 0:
                        target[key] = None
                    else:
                        target[key] = value
            self.model = EngineeringModel.model_validate(data)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid model properties", str(exc))
            return False
        self._refresh_tree(); self._render_plan(); self.preview_status.setText("Properties applied in memory. Save the model to persist changes.")
        return True

    def open_cad_mesh_workbench(self) -> None:
        """Open the CAD import and meshing workspace for this project."""
        try:
            self.store.save(self.model)
            dialog = CadMeshWorkbenchDialog(self.store.root, self)
            dialog.exec()
            self.model = self.store.load()
            self._refresh_tree()
            self._render_plan()
            self.preview_status.setText("CAD / meshing workbench closed; project model reloaded.")
        except Exception as exc:
            QMessageBox.critical(self, "CAD & Meshing Workbench", str(exc))

    def open_physics_solver_workbench(self) -> None:
        """Open physics, material-law, coupling and solver capability controls."""
        try:
            self.store.save(self.model)
            dialog = PhysicsSolverWorkbenchDialog(self.store.root, self)
            dialog.exec()
            self.model = self.store.load()
            self._refresh_tree()
            self._render_plan()
            self.preview_status.setText("Physics & solver workbench closed; engineering model reloaded.")
        except Exception as exc:
            QMessageBox.critical(self, "Physics & Solver Workbench", str(exc))

    def open_guided_preparation(self) -> None:
        """Launch the shared GUI/terminal project preparation assistant."""
        try:
            self.store.save(self.model)
            dialog = PreparationWizardDialog(self.store.root, self)
            dialog.exec()
            self.model = self.store.load()
            self._refresh_tree()
            self._render_plan()
            self.preview_status.setText("Guided preparation closed; engineering model reloaded.")
        except Exception as exc:
            QMessageBox.critical(self, "PEx Guided Preparation", str(exc))

    def open_topology_workbench(self) -> None:
        """Open the physical-domain ownership and conformal-topology workbench."""
        try:
            self.store.save(self.model)
            dialog = TopologyWorkbenchDialog(self.store.root, self)
            dialog.exec()
            self.model = self.store.load()
            self._refresh_tree()
            self._render_plan()
            self.preview_status.setText("Physical-domain topology workbench closed; engineering model reloaded.")
        except Exception as exc:
            QMessageBox.critical(self, "Physical Domains & Topology", str(exc))

    def open_3d_geometry(self) -> None:
        """Open the shared parametric 3D geometry workbench."""
        try:
            self.store.save(self.model)
            dialog = GeometryWorkbenchDialog(self.store.root, self)
            dialog.exec()
            self.model = self.store.load()
            self._refresh_tree()
            self._render_plan()
            self.preview_status.setText("3D geometry workbench closed; the shared engineering model has been reloaded.")
        except Exception as exc:
            QMessageBox.critical(self, "3D Geometry Workbench", str(exc))

    def add_box(self) -> None:
        name, ok = QInputDialog.getText(self, "Add box geometry", "Name:", text=f"Box {len(self.model.geometry) + 1}")
        if not ok or not name.strip(): return
        obj = BoxGeometry(name=name.strip(), length_m=1.0, width_m=1.0, height_m=1.0)
        self.model.geometry.append(obj); self._refresh_tree(); self._render_plan(); self._select("geometry", obj.id)

    def add_cylinder(self) -> None:
        name, ok = QInputDialog.getText(self, "Add cylinder geometry", "Name:", text=f"Cylinder {len(self.model.geometry) + 1}")
        if not ok or not name.strip(): return
        obj = CylinderGeometry(name=name.strip(), radius_m=0.25, height_m=1.0)
        self.model.geometry.append(obj); self._refresh_tree(); self._render_plan(); self._select("geometry", obj.id)

    def add_equipment_dialog(self) -> None:
        labels = [x.value for x in EquipmentKind]
        label, ok = QInputDialog.getItem(self, "Add equipment", "Equipment type:", labels, 0, False)
        if ok and label:
            self.add_equipment(EquipmentKind(label))

    def add_equipment(self, kind: EquipmentKind) -> None:
        label = kind.value.replace("_", " ").title()
        name, ok = QInputDialog.getText(self, f"Add {label}", "Name:", text=f"{label} {len(self.model.equipment) + 1}")
        if not ok or not name.strip(): return
        dims = (0.6, 1.2, 2.0) if kind == EquipmentKind.SERVER_RACK else (0.5, 0.5, 0.5)
        geometry = BoxGeometry(name=f"{name.strip()} geometry", length_m=dims[0], width_m=dims[1], height_m=dims[2], tags=["equipment", kind.value])
        self.model.geometry.append(geometry)
        item = Equipment(name=name.strip(), kind=kind, geometry_id=geometry.id)
        self.model.equipment.append(item)
        self._refresh_tree(); self._render_plan(); self._select("equipment", item.id)

    def add_material(self) -> None:
        name, ok = QInputDialog.getText(self, "Add material", "Material name:", text=f"Material {len(self.model.materials) + 1}")
        if not ok or not name.strip(): return
        labels = [x.value for x in MaterialCategory]
        category_text, accepted = QInputDialog.getItem(self, "Material category", "Category:", labels, 0, False)
        if not accepted: return
        material = Material(name=name.strip(), category=MaterialCategory(category_text))
        self.model.materials.append(material)
        self._refresh_tree(); self._select("materials", material.id)

    def add_region(self) -> None:
        name, ok = QInputDialog.getText(self, "Add physical region", "Name:", text=f"Region {len(self.model.regions) + 1}")
        if not ok or not name.strip(): return
        role_text, role_ok = QInputDialog.getItem(self, "Region role", "Physical role:", [x.value for x in RegionRole], 0, False)
        if not role_ok: return
        role = RegionRole(role_text)
        preferred = "air" if role == RegionRole.FLUID else ""
        material = next((x for x in self.model.materials if x.name.casefold() == preferred), None) if preferred else None
        if material is None:
            category = MaterialCategory.FLUID if role == RegionRole.FLUID else MaterialCategory.SOLID if role == RegionRole.SOLID else MaterialCategory.POROUS
            material = Material(name="Air" if role == RegionRole.FLUID else f"{name.strip()} material", category=category)
            self.model.materials.append(material)
        selected_geometry = self.selection[1] if self.selection and self.selection[0] == "geometry" else (self.model.geometry[0].id if self.model.geometry else None)
        obj = Region(name=name.strip(), role=role, material_id=material.id, geometry_ids=[selected_geometry] if selected_geometry else [], porous_model="darcy_forchheimer" if role == RegionRole.POROUS else "none")
        self.model.regions.append(obj); self._refresh_tree(); self._select("regions", obj.id)

    def add_boundary(self) -> None:
        if not self.model.regions:
            QMessageBox.information(self, "Create a region first", "A boundary condition must be assigned to a physical region.")
            return
        name, ok = QInputDialog.getText(self, "Add boundary", "Name:", text=f"Wall {len(self.model.boundaries) + 1}")
        if not ok or not name.strip(): return
        region = next((r for r in self.model.regions if self.selection == ("regions", r.id)), self.model.regions[0])
        selected_geometry = self.selection[1] if self.selection and self.selection[0] == "geometry" else None
        kind_text, kind_ok = QInputDialog.getItem(self, "Boundary type", "Type:", [x.value for x in BoundaryKind], 0, False)
        if not kind_ok: return
        boundary_kind = BoundaryKind(kind_text)
        if boundary_kind in (BoundaryKind.INLET, BoundaryKind.FAN):
            condition, accepted = QInputDialog.getText(self, "Boundary condition", "Condition:", text="uniform velocity")
            if not accepted: return
            value, accepted = QInputDialog.getDouble(self, "Boundary value", "Value:", 0.5, -1e9, 1e9, 6)
            if not accepted: return
            units = "m/s"; quantity = "velocity"
        elif boundary_kind == BoundaryKind.OUTLET:
            condition, accepted = QInputDialog.getText(self, "Boundary condition", "Condition:", text="static pressure")
            if not accepted: return
            value, accepted = QInputDialog.getDouble(self, "Boundary value", "Value:", 0.0, -1e9, 1e9, 6)
            if not accepted: return
            units = "Pa"; quantity = "pressure"
        else:
            condition = "no-slip" if boundary_kind == BoundaryKind.WALL else boundary_kind.value
            value = 0.0; units = "-"; quantity = ""
        item = BoundaryCondition(name=name.strip(), region_id=region.id, geometry_ids=[selected_geometry] if selected_geometry else [], kind=boundary_kind, physics=BoundaryPhysics.FLUID, condition=condition, quantity=quantity, value=value, units=units)
        self.model.boundaries.append(item); self._refresh_tree(); self._select("boundaries", item.id)

    def _select(self, kind: str, item_id: str) -> None:
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            for j in range(parent.childCount()):
                child = parent.child(j)
                if child.data(0, Qt.ItemDataRole.UserRole) == (kind, item_id):
                    self.tree.setCurrentItem(child); return

    def delete_selected(self) -> None:
        if not self.selection:
            return
        kind, item_id = self.selection
        if kind not in {"geometry", "equipment", "materials", "regions", "boundaries"}:
            QMessageBox.information(self, "Select a model entity", "Choose a geometry, equipment, material, region or boundary item first.")
            return
        dependencies: list[str] = []
        if kind == "geometry":
            dependencies.extend(f"equipment: {x.name}" for x in self.model.equipment if x.geometry_id == item_id)
            dependencies.extend(f"region: {x.name}" for x in self.model.regions if item_id in x.geometry_ids)
            dependencies.extend(f"boundary: {x.name}" for x in self.model.boundaries if item_id in x.geometry_ids)
            dependencies.extend(f"mesh control: {x.name}" for x in self.model.mesh.local_controls if x.target_geometry_id == item_id)
        elif kind == "materials":
            dependencies.extend(f"region: {x.name}" for x in self.model.regions if x.material_id == item_id)
        elif kind == "regions":
            dependencies.extend(f"boundary: {x.name}" for x in self.model.boundaries if x.region_id == item_id)
            dependencies.extend(f"mesh control: {x.name}" for x in self.model.mesh.local_controls if x.target_region_id == item_id)
        if dependencies:
            QMessageBox.warning(self, "Entity is referenced", "Reassign or remove dependent records before deleting this item:\n\n" + "\n".join(dependencies))
            return
        answer = QMessageBox.question(self, "Delete model entity", "Delete the selected item? This change is not saved until you click Save model.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        collection = getattr(self.model, kind)
        collection[:] = [item for item in collection if item.id != item_id]
        self.selection = None
        self._refresh_tree(); self._render_plan(); self._clear_form()
        self.selection_label.setText("No selection")

    def export_model(self) -> None:
        if not self.apply_properties():
            return
        from pex.model.service import export_solver_neutral
        try:
            output = self.store.root / "exports" / "engineering-model-spec.json"
            export_solver_neutral(self.model, output)
            self.preview_status.setText(f"Solver-neutral model export written to {output}.")
            QMessageBox.information(self, "Model export", f"Exported solver-neutral specification:\n{output}\n\nNo solver input was generated.")
        except Exception as exc:
            QMessageBox.critical(self, "Export failed", str(exc))

    def save(self) -> None:
        try:
            if not self.apply_properties():
                return
            self.store.save(self.model)
            preview = write_plan_preview(self.model, self.store.root / "visualisation" / "model-plan-preview.svg")
            self.preview_status.setText(f"Saved. Plan preview written to {preview.name}.")
        except (ModelStoreError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save failed", str(exc))

    def validate(self) -> None:
        if not self.apply_properties():
            return
        issues = validate_model(self.model)
        errors = sum(x.severity == "error" for x in issues)
        warnings = sum(x.severity == "warning" for x in issues)
        lines = [f"{x.severity.upper():7} [{x.location}] {x.message}\n  Action: {x.action}" for x in issues]
        summary = f"Model checks: {errors} errors, {warnings} warnings, {len(issues)} total findings."
        QMessageBox.information(self, "PEx model validation", summary + "\n\n" + "\n\n".join(lines[:16]))
        self.preview_status.setText(summary)
