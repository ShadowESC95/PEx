"""Interactive lightweight 3D parametric geometry workbench for PEx.

The viewport renders analytic boxes and cylinders with an interactive camera.
It is a model-inspection/editor view, not a B-rep CAD kernel. Analytic CAD export
is delegated to Gmsh OpenCASCADE through the companion .geo exporter.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal, QPointF
from PySide6.QtGui import QColor, QBrush, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from pex.model.geometry import Facet3D, export_gmsh_geo, geometry_facets, model_bounds, run_gmsh_3d
from pex.model.schema import BoxGeometry, CylinderGeometry, EngineeringModel, NamedSelection, Point3D
from pex.model.service import ModelStore, validate_model


STYLE = """
QDialog, QWidget { background:#0b1220; color:#e7edf5; font-family:'Inter','Segoe UI',sans-serif; font-size:13px; }
QLabel#Title { font-size:20px; font-weight:750; color:#f4f7fb; }
QLabel#Muted { color:#91a2b7; }
QTreeWidget { background:#101a2a; border:1px solid #293a50; border-radius:7px; }
QTreeWidget::item { padding:5px; }
QTreeWidget::item:selected { background:#164c68; }
QLineEdit, QComboBox, QDoubleSpinBox { background:#121e2e; border:1px solid #344a63; border-radius:5px; padding:5px; color:#e8eef6; }
QPushButton { background:#1b2b40; border:1px solid #38506a; border-radius:6px; padding:7px 10px; color:#e8eef6; }
QPushButton#Primary { background:#087da4; border-color:#1598c0; color:white; }
"""


class GeometryViewport(QWidget):
    facePicked = Signal(str, str)

    def __init__(self, model: EngineeringModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.setMinimumSize(520, 440)
        self.setMouseTracking(True)
        self.yaw_deg = -38.0
        self.pitch_deg = 28.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.selected: tuple[str, str] | None = None
        self._screen_facets: list[tuple[Facet3D, QPolygonF, float]] = []
        self._press_pos = None
        self._last_pos = None
        self._dragged = False

    def set_model(self, model: EngineeringModel) -> None:
        self.model = model
        self.update()

    def fit_view(self) -> None:
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.update()

    def _camera(self, point: tuple[float, float, float], center: tuple[float, float, float]):
        x, y, z = (point[i] - center[i] for i in range(3))
        yaw = math.radians(self.yaw_deg)
        pitch = math.radians(self.pitch_deg)
        xr = x * math.cos(yaw) - y * math.sin(yaw)
        yr = x * math.sin(yaw) + y * math.cos(yaw)
        screen_y = yr * math.cos(pitch) - z * math.sin(pitch)
        depth = yr * math.sin(pitch) + z * math.cos(pitch)
        return xr, screen_y, depth

    def _project(self, point, center, scale):
        x, y, depth = self._camera(point, center)
        px = self.width() * 0.5 + self.pan_x + x * scale
        py = self.height() * 0.52 + self.pan_y - y * scale
        return QPointF(px, py), depth

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#07101c"))
        painter.setPen(QPen(QColor("#203249"), 1))
        painter.setFont(QFont("Inter", 9))
        painter.drawText(18, 24, "3D PARAMETRIC GEOMETRY  ·  SI METRES")

        lo, hi = model_bounds(self.model)
        center = tuple((lo[i] + hi[i]) * 0.5 for i in range(3))
        span = [max(hi[i] - lo[i], 0.5) for i in range(3)]
        # Project the model bounds to calculate a stable fit scale.
        corners = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        projected = [self._camera(p, center)[:2] for p in corners]
        sx = max(max(p[0] for p in projected) - min(p[0] for p in projected), 0.5)
        sy = max(max(p[1] for p in projected) - min(p[1] for p in projected), 0.5)
        fit_scale = min((self.width() - 150) / sx, (self.height() - 145) / sy)
        scale = max(1e-4, fit_scale * self.zoom)

        self._draw_grid(painter, lo, hi, center, scale)
        self._screen_facets = []
        facets: list[tuple[Facet3D, QPolygonF, float]] = []
        for obj in self.model.geometry:
            if not obj.visible:
                continue
            for facet in geometry_facets(obj):
                coords = [self._project(v, center, scale) for v in facet.vertices]
                poly = QPolygonF([item[0] for item in coords])
                depth = sum(item[1] for item in coords) / len(coords)
                facets.append((facet, poly, depth))
        # Far surfaces are painted first. Selection is rendered on top.
        facets.sort(key=lambda item: item[2])
        for facet, polygon, depth in facets:
            if self.selected == (facet.geometry_id, facet.subentity):
                fill = QColor("#e9a23b")
                edge = QColor("#ffe2a8")
                width = 2.8
            else:
                light = abs(facet.normal[0] * -0.35 + facet.normal[1] * -0.45 + facet.normal[2] * 0.82)
                value = int(65 + 80 * light)
                fill = QColor(25 + value // 4, 80 + value // 3, 112 + value // 3, 210)
                edge = QColor("#65b9d8")
                width = 1.0
            painter.setBrush(QBrush(fill))
            painter.setPen(QPen(edge, width))
            painter.drawPolygon(polygon)
            self._screen_facets.append((facet, polygon, depth))

        self._draw_triad(painter)
        if not self.model.geometry:
            painter.setPen(QColor("#9aabc0"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No geometry yet\nAdd a box or cylinder to begin")
        painter.setPen(QColor("#7f92a8"))
        painter.drawText(18, self.height() - 16, "Drag: orbit   ·   Wheel: zoom   ·   Click a face: select   ·   Right-drag: pan")
        painter.end()

    def _draw_grid(self, painter, lo, hi, center, scale):
        span = max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
        step = 1.0 if span < 30 else 5.0 if span < 150 else 10.0
        xmin = math.floor((lo[0] - 2 * step) / step) * step
        xmax = math.ceil((hi[0] + 2 * step) / step) * step
        ymin = math.floor((lo[1] - 2 * step) / step) * step
        ymax = math.ceil((hi[1] + 2 * step) / step) * step
        z = min(0.0, lo[2])
        painter.setPen(QPen(QColor("#17283b"), 1, Qt.PenStyle.DotLine))
        for x in self._range(xmin, xmax, step):
            p1, _ = self._project((x, ymin, z), center, scale)
            p2, _ = self._project((x, ymax, z), center, scale)
            painter.drawLine(p1, p2)
        for y in self._range(ymin, ymax, step):
            p1, _ = self._project((xmin, y, z), center, scale)
            p2, _ = self._project((xmax, y, z), center, scale)
            painter.drawLine(p1, p2)
        p0, _ = self._project((0, 0, z), center, scale)
        px, _ = self._project((max(step, 1.0), 0, z), center, scale)
        py, _ = self._project((0, max(step, 1.0), z), center, scale)
        painter.setPen(QPen(QColor("#ba6565"), 2)); painter.drawLine(p0, px)
        painter.setPen(QPen(QColor("#6aa880"), 2)); painter.drawLine(p0, py)

    @staticmethod
    def _range(start: float, stop: float, step: float):
        count = min(500, int(round((stop - start) / step)) + 1)
        return [start + i * step for i in range(max(0, count))]

    def _draw_triad(self, painter):
        ox, oy = self.width() - 68, self.height() - 62
        painter.setPen(QPen(QColor("#e06b6b"), 2)); painter.drawLine(ox, oy, ox + 24, oy + 2); painter.drawText(ox + 27, oy + 5, "X")
        painter.setPen(QPen(QColor("#75be8d"), 2)); painter.drawLine(ox, oy, ox - 17, oy - 16); painter.drawText(ox - 30, oy - 20, "Y")
        painter.setPen(QPen(QColor("#73b5e0"), 2)); painter.drawLine(ox, oy, ox, oy - 27); painter.drawText(ox + 5, oy - 29, "Z")

    def mousePressEvent(self, event):  # noqa: N802
        self._press_pos = event.position().toPoint()
        self._last_pos = self._press_pos
        self._dragged = False
        event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._last_pos is None:
            return
        current = event.position().toPoint()
        delta = current - self._last_pos
        if event.buttons() & Qt.MouseButton.RightButton:
            self.pan_x += delta.x(); self.pan_y += delta.y(); self._dragged = True
            self.update()
        elif event.buttons() & Qt.MouseButton.LeftButton and self._press_pos is not None:
            if (current - self._press_pos).manhattanLength() > 5:
                self._dragged = True
                self.yaw_deg += delta.x() * 0.65
                self.pitch_deg = max(-85.0, min(85.0, self.pitch_deg + delta.y() * 0.5))
                self.update()
        self._last_pos = current

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and not self._dragged:
            point = QPointF(event.position())
            hits = [(facet, depth) for facet, polygon, depth in self._screen_facets if polygon.containsPoint(point, Qt.FillRule.OddEvenFill)]
            if hits:
                facet, _ = max(hits, key=lambda x: x[1])
                self.selected = (facet.geometry_id, facet.subentity)
                self.facePicked.emit(facet.geometry_id, facet.subentity)
                self.update()
        self._press_pos = None; self._last_pos = None
        event.accept()

    def wheelEvent(self, event):  # noqa: N802
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom = max(0.1, min(12.0, self.zoom * factor))
        self.update(); event.accept()


class GeometryWorkbenchDialog(QDialog):
    """3D parametric geometry editor for one PEx engineering model."""

    def __init__(self, project_root: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PEx — 3D Geometry Workbench")
        self.resize(1500, 900)
        self.setMinimumSize(1120, 680)
        self.setStyleSheet(STYLE)
        self.store = ModelStore(project_root)
        self.model = self.store.load()
        self.selected_geometry_id: str | None = None
        self.selected_face: tuple[str, str] | None = None
        self.fields: dict[str, QWidget] = {}
        self._build_ui()
        self._refresh_tree()
        self.viewport.set_model(self.model)

    def _build_ui(self):
        outer = QVBoxLayout(self)
        title = QLabel("3D Geometry Workbench"); title.setObjectName("Title")
        subtitle = QLabel("Parametric solids · semantic face selection · Gmsh OpenCASCADE geometry handoff")
        subtitle.setObjectName("Muted")
        outer.addWidget(title); outer.addWidget(subtitle)
        toolbar = QHBoxLayout()
        for label, slot in (("Add box", self.add_box), ("Add cylinder", self.add_cylinder), ("Name picked face…", self.create_named_selection), ("Delete geometry", self.delete_geometry), ("Fit view", self.fit_view)):
            btn = QPushButton(label); btn.clicked.connect(slot); toolbar.addWidget(btn)
        toolbar.addStretch(1)
        export_btn = QPushButton("Export Gmsh .geo"); export_btn.clicked.connect(self.export_geo); toolbar.addWidget(export_btn)
        save_btn = QPushButton("Save model"); save_btn.setObjectName("Primary"); save_btn.clicked.connect(self.save); toolbar.addWidget(save_btn)
        outer.addLayout(toolbar)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget(); self.tree.setHeaderLabel("Geometry / selections"); self.tree.setMinimumWidth(210); self.tree.setMaximumWidth(310)
        self.tree.currentItemChanged.connect(self._tree_changed)
        split.addWidget(self.tree)
        center = QWidget(); center_layout = QVBoxLayout(center); center_layout.setContentsMargins(8, 0, 8, 0)
        self.viewport = GeometryViewport(self.model); self.viewport.facePicked.connect(self._face_picked)
        center_layout.addWidget(self.viewport, 1)
        self.status = QLabel("Select a solid in the tree or click a face in the viewport."); self.status.setObjectName("Muted")
        center_layout.addWidget(self.status)
        split.addWidget(center)

        inspector = QWidget(); inspector.setMinimumWidth(260); inspector.setMaximumWidth(340)
        inspector_layout = QVBoxLayout(inspector)
        inspector_title = QLabel("Selection properties"); inspector_title.setObjectName("Title"); inspector_layout.addWidget(inspector_title)
        self.selection_label = QLabel("No geometry selected"); self.selection_label.setWordWrap(True); self.selection_label.setObjectName("Muted"); inspector_layout.addWidget(self.selection_label)
        self.form = QFormLayout(); inspector_layout.addLayout(self.form)
        apply_btn = QPushButton("Apply geometry changes"); apply_btn.clicked.connect(self.apply_geometry_properties); inspector_layout.addWidget(apply_btn)
        inspector_layout.addStretch(1)
        note = QLabel("This is a parametric 3D inspection/editing viewport, not a full B-rep CAD kernel. Use Gmsh or an external CAD application for advanced Boolean operations and imported CAD.")
        note.setWordWrap(True); note.setObjectName("Muted"); inspector_layout.addWidget(note)
        split.addWidget(inspector); split.setSizes([245, 900, 315])
        outer.addWidget(split, 1)
        self.gmsh_status = QLabel("Gmsh export creates analytic OpenCASCADE geometry and named physical groups. Mesh validation is a separate step.")
        self.gmsh_status.setObjectName("Muted"); outer.addWidget(self.gmsh_status)

    def _refresh_tree(self):
        self.tree.clear()
        geo_group = QTreeWidgetItem([f"Parametric solids ({len(self.model.geometry)})"])
        geo_group.setData(0, Qt.ItemDataRole.UserRole, ("group", "geometry")); self.tree.addTopLevelItem(geo_group)
        for obj in self.model.geometry:
            shape = "Box" if isinstance(obj, BoxGeometry) else "Cylinder"
            child = QTreeWidgetItem([f"{obj.name}  ·  {shape}"])
            child.setData(0, Qt.ItemDataRole.UserRole, ("geometry", obj.id)); geo_group.addChild(child)
        geo_group.setExpanded(True)
        sel_group = QTreeWidgetItem([f"Named surface selections ({len(self.model.named_selections)})"])
        sel_group.setData(0, Qt.ItemDataRole.UserRole, ("group", "selections")); self.tree.addTopLevelItem(sel_group)
        for selection in self.model.named_selections:
            child = QTreeWidgetItem([selection.name])
            child.setData(0, Qt.ItemDataRole.UserRole, ("selection", selection.id)); sel_group.addChild(child)
        sel_group.setExpanded(True)

    def _tree_changed(self, current, previous):
        if current is None:
            return
        data = current.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        kind, item_id = data
        if kind == "geometry":
            self.selected_geometry_id = item_id
            self.selected_face = None
            self.viewport.selected = None
            self._load_geometry_properties(item_id)
        elif kind == "selection":
            selection = next((x for x in self.model.named_selections if x.id == item_id), None)
            if selection:
                self.selected_geometry_id = selection.geometry_ids[0]
                self.selected_face = (selection.geometry_ids[0], selection.subentities[0] if selection.subentities else "")
                self.viewport.selected = self.selected_face if self.selected_face[1] else None
                self._clear_form()
                self.selection_label.setText(f"Named selection: {selection.name}\nDimension: {selection.entity_dimension}\nSubentities: {', '.join(selection.subentities)}")
        else:
            return
        self.viewport.update()

    def _face_picked(self, geometry_id: str, subentity: str):
        self.selected_geometry_id = geometry_id
        self.selected_face = (geometry_id, subentity)
        obj = next((x for x in self.model.geometry if x.id == geometry_id), None)
        self.selection_label.setText(f"Picked face\nGeometry: {obj.name if obj else geometry_id}\nSemantic face: {subentity}")
        self.status.setText("Face selected. Use ‘Name picked face’ to create a stable selection for a boundary condition.")
        self._clear_form()
        self._refresh_tree()

    def _clear_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields.clear()

    def _add_text(self, key: str, label: str, value: str):
        field = QLineEdit(value); self.form.addRow(label, field); self.fields[key] = field

    def _add_float(self, key: str, label: str, value: float):
        field = QDoubleSpinBox(); field.setDecimals(5); field.setRange(-1e7, 1e7); field.setValue(float(value)); field.setKeyboardTracking(False)
        self.form.addRow(label, field); self.fields[key] = field

    def _load_geometry_properties(self, geometry_id: str):
        self._clear_form()
        obj = next(x for x in self.model.geometry if x.id == geometry_id)
        self.selection_label.setText(f"{obj.name}\nID: {obj.id}\nType: {obj.shape}")
        self._add_text("name", "Name", obj.name)
        self._add_float("position.x_m", "Origin X (m)", obj.position.x_m)
        self._add_float("position.y_m", "Origin Y (m)", obj.position.y_m)
        self._add_float("position.z_m", "Origin Z (m)", obj.position.z_m)
        self._add_float("rotation_deg.x_deg", "Rotation X (deg)", obj.rotation_deg.x_deg)
        self._add_float("rotation_deg.y_deg", "Rotation Y (deg)", obj.rotation_deg.y_deg)
        self._add_float("rotation_deg.z_deg", "Rotation Z (deg)", obj.rotation_deg.z_deg)
        if isinstance(obj, BoxGeometry):
            self._add_float("length_m", "Length (m)", obj.length_m)
            self._add_float("width_m", "Width (m)", obj.width_m)
            self._add_float("height_m", "Height (m)", obj.height_m)
        else:
            self._add_float("radius_m", "Radius (m)", obj.radius_m)
            self._add_float("height_m", "Height (m)", obj.height_m)
            axis = QComboBox(); axis.addItems(["x", "y", "z"]); axis.setCurrentText(obj.axis)
            self.form.addRow("Cylinder axis", axis); self.fields["axis"] = axis

    def apply_geometry_properties(self):
        if not self.selected_geometry_id:
            return
        payload = self.model.model_dump(mode="json")
        item = next(x for x in payload["geometry"] if x["id"] == self.selected_geometry_id)
        for key, widget in self.fields.items():
            value = widget.text().strip() if isinstance(widget, QLineEdit) else widget.currentText() if isinstance(widget, QComboBox) else widget.value()
            if "." in key:
                group, field = key.split(".", 1); item.setdefault(group, {})[field] = value
            else:
                item[key] = value
        from pex.model.schema import EngineeringModel
        try:
            self.model = EngineeringModel.model_validate(payload)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid geometry", str(exc)); return
        self.viewport.set_model(self.model); self._refresh_tree(); self._load_geometry_properties(self.selected_geometry_id)
        self.status.setText("Geometry updated in memory. Save the model to persist.")

    def _dimension_dialog(self, title: str, defaults: dict[str, float | str]):
        dialog = QDialog(self); dialog.setWindowTitle(title); form = QFormLayout(dialog); widgets: dict[str, QWidget] = {}
        for key, default in defaults.items():
            if isinstance(default, str):
                widget = QLineEdit(default)
            else:
                widget = QDoubleSpinBox(); widget.setDecimals(5); widget.setRange(1e-5 if key in ("length_m", "width_m", "height_m", "radius_m") else -1e6, 1e6); widget.setValue(default)
            form.addRow(key.replace("_m", " (m)").replace("_", " ").title(), widget); widgets[key] = widget
        buttons = QHBoxLayout(); ok = QPushButton("Create"); cancel = QPushButton("Cancel"); ok.clicked.connect(dialog.accept); cancel.clicked.connect(dialog.reject); buttons.addWidget(ok); buttons.addWidget(cancel); form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return {key: (widget.text().strip() if isinstance(widget, QLineEdit) else widget.value()) for key, widget in widgets.items()}

    def add_box(self):
        number = sum(isinstance(x, BoxGeometry) for x in self.model.geometry) + 1
        values = self._dimension_dialog("Create parametric box", {"name": f"Box {number}", "length_m": 1.0, "width_m": 1.0, "height_m": 1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0})
        if not values or not values["name"]: return
        obj = BoxGeometry(name=values["name"], length_m=values["length_m"], width_m=values["width_m"], height_m=values["height_m"], position=Point3D(x_m=values["x_m"], y_m=values["y_m"], z_m=values["z_m"]))
        self.model.geometry.append(obj); self._changed(obj.id)

    def add_cylinder(self):
        number = sum(isinstance(x, CylinderGeometry) for x in self.model.geometry) + 1
        values = self._dimension_dialog("Create parametric cylinder", {"name": f"Cylinder {number}", "radius_m": 0.25, "height_m": 1.0, "x_m": 0.0, "y_m": 0.0, "z_m": 0.0})
        if not values or not values["name"]: return
        obj = CylinderGeometry(name=values["name"], radius_m=values["radius_m"], height_m=values["height_m"], position=Point3D(x_m=values["x_m"], y_m=values["y_m"], z_m=values["z_m"]))
        self.model.geometry.append(obj); self._changed(obj.id)

    def _changed(self, geometry_id: str):
        self.selected_geometry_id = geometry_id
        self.viewport.set_model(self.model); self._refresh_tree(); self._load_geometry_properties(geometry_id)
        self.status.setText("Geometry added. Save the model to persist.")

    def create_named_selection(self):
        if not self.selected_face:
            QMessageBox.information(self, "No face selected", "Click a face in the 3D viewport before creating a named selection.")
            return
        geometry_id, subentity = self.selected_face
        obj = next((x for x in self.model.geometry if x.id == geometry_id), None)
        if obj is None: return
        name, ok = QInputDialog.getText(self, "Name selected face", "Stable boundary name:", text=f"{obj.name}_{subentity}")
        if not ok or not name.strip(): return
        if any(x.name.casefold() == name.strip().casefold() for x in self.model.named_selections):
            QMessageBox.warning(self, "Duplicate name", "A named selection with that name already exists."); return
        selection = NamedSelection(name=name.strip(), entity_dimension="surface", geometry_ids=[geometry_id], subentities=[subentity], selection_method="semantic_labels", notes="Created by selecting a face in the PEx 3D geometry workbench.")
        self.model.named_selections.append(selection)
        self._refresh_tree(); self.status.setText(f"Created named selection: {selection.name}. It can now be referenced by a boundary condition.")

    def delete_geometry(self):
        if not self.selected_geometry_id: return
        obj = next((x for x in self.model.geometry if x.id == self.selected_geometry_id), None)
        if obj is None: return
        answer = QMessageBox.question(self, "Delete geometry", f"Delete '{obj.name}' and remove references from equipment, regions, boundaries and named selections?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes: return
        gid = obj.id
        self.model.geometry = [x for x in self.model.geometry if x.id != gid]
        for equipment in self.model.equipment:
            if equipment.geometry_id == gid: equipment.geometry_id = None
        for region in self.model.regions:
            region.geometry_ids = [x for x in region.geometry_ids if x != gid]
        for boundary in self.model.boundaries:
            boundary.geometry_ids = [x for x in boundary.geometry_ids if x != gid]
        self.model.named_selections = [x for x in self.model.named_selections if gid not in x.geometry_ids]
        for boundary in self.model.boundaries:
            valid = {x.id for x in self.model.named_selections}
            boundary.named_selection_ids = [x for x in boundary.named_selection_ids if x in valid]
        self.selected_geometry_id = None; self.selected_face = None; self._clear_form(); self.selection_label.setText("No geometry selected")
        self.viewport.set_model(self.model); self._refresh_tree(); self.status.setText("Geometry and dependent references removed in memory. Save to persist.")

    def fit_view(self):
        self.viewport.fit_view()

    def export_geo(self):
        try:
            self.store.save(self.model)
            output = export_gmsh_geo(self.model, self.store.root / "geometry" / "model.geo")
            self.gmsh_status.setText(f"Gmsh geometry script exported: {output}")
            QMessageBox.information(self, "Gmsh geometry exported", f"Created:\n{output}\n\nReview the .geo file and topology before generating a mesh.")
        except Exception as exc:
            QMessageBox.critical(self, "Geometry export failed", str(exc))

    def save(self):
        try:
            self.store.save(self.model)
            findings = validate_model(self.model)
            errors = sum(x.severity == "error" for x in findings)
            warnings = sum(x.severity == "warning" for x in findings)
            self.status.setText(f"Saved engineering-model.json · {errors} errors · {warnings} warnings")
        except Exception as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
