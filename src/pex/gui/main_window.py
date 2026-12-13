from __future__ import annotations
from PySide6.QtWidgets import QProgressBar

import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QProcess, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QInputDialog,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from .workspace import ProjectWorkspace, WorkspaceError
from pex.core.project_manager import detect_project, load_recent_projects, register_recent_project
from pex.projects.datacentre_v6 import DataCentreImportError, import_data_centre_v6
from pex.projects.review import review_project
from .model_studio import ModelStudioDialog
from .datacentre_workbench import DataCentreWorkflowDialog
from pex.workflow.flow import WORKFLOW_STAGES

NAV_ITEMS = [(stage.title, stage.icon, stage.description) for stage in WORKFLOW_STAGES]

QSS = """
QMainWindow, QWidget { background: #0c111b; color: #e5eaf2; font-family: 'Inter','Segoe UI',sans-serif; font-size: 13px; }
QFrame#TopBar { background: #111827; border-bottom: 1px solid #263244; }
QFrame#Sidebar { background: #101725; border-right: 1px solid #263244; }
QFrame#Inspector { background: #101725; border-left: 1px solid #263244; }
QLabel#Brand { color: #f4f7fb; font-size: 20px; font-weight: 800; letter-spacing: 1px; }
QLabel#BrandAccent { color: #59c3e6; font-size: 10px; font-weight: 700; letter-spacing: 2px; }
QLabel#PageTitle { font-size: 25px; font-weight: 750; color: #f6f8fb; }
QLabel#PageSubtitle { color: #9aa8bb; font-size: 13px; }
QLabel#Muted { color: #8d9bb0; }
QLabel#SectionTitle { font-size: 15px; font-weight: 700; color: #eaf0f8; padding-top: 6px; }
QLabel#Metric { font-size: 23px; font-weight: 800; color: #f6f8fb; }
QLabel#MetricLabel { color: #91a1b7; font-size: 11px; }
QFrame#Card, QGroupBox { background: #131d2b; border: 1px solid #28374b; border-radius: 10px; margin-top: 9px; }
QGroupBox { padding: 14px; font-weight: 650; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #a9bad0; }
QLineEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #0b1421; border: 1px solid #304157; border-radius: 6px; padding: 7px 9px; color: #e6edf6; selection-background-color: #176f91; min-height: 20px; }
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #50b9dc; }
QComboBox::drop-down { border: 0; width: 22px; }
QPushButton { background: #1c2a3d; border: 1px solid #344961; border-radius: 7px; color: #e9f1fb; padding: 8px 13px; font-weight: 600; }
QPushButton:hover { background: #263c55; border-color: #4a7898; }
QPushButton:pressed { background: #142235; }
QPushButton#Primary { background: #087da4; border-color: #1598c0; color: white; }
QPushButton#Primary:hover { background: #0b91bd; }
QPushButton#Quiet { background: transparent; border-color: #334258; }
QPushButton:disabled { color: #657185; background: #141d2a; border-color: #273448; }
QListWidget { background: transparent; border: 0; outline: 0; padding: 8px; }
QListWidget::item { padding: 12px 10px; border-radius: 7px; color: #aab8ca; margin: 2px 0; }
QListWidget::item:selected { background: #17364b; color: #f3fbff; border: 1px solid #225a76; }
QListWidget::item:hover { background: #1a2a3d; }
QTableWidget { background: #0c1522; alternate-background-color: #111e2d; gridline-color: #26374c; border: 1px solid #2a3b50; border-radius: 7px; selection-background-color: #174e6b; }
QHeaderView::section { background: #172436; color: #a9bad0; padding: 7px; border: 0; border-right: 1px solid #293a4f; font-weight: 650; }
QScrollArea { border: 0; background: transparent; }
QTextEdit#Console { background: #070d15; color: #b6d6c6; font-family: 'Cascadia Code','Consolas',monospace; }
QProgressBar { background: #1a2636; border: 0; border-radius: 5px; height: 8px; text-align: center; }
QProgressBar::chunk { background: #25a7cd; border-radius: 5px; }
QCheckBox { spacing: 8px; color: #dce5ef; }
QCheckBox::indicator { width: 16px; height: 16px; }
QStatusBar { background: #101725; color: #8ea0b5; border-top: 1px solid #263244; }
"""


def card(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(); frame.setObjectName("Card")
    layout = QVBoxLayout(frame); layout.setContentsMargins(16, 14, 16, 15); layout.setSpacing(9)
    heading = QLabel(title); heading.setObjectName("SectionTitle"); layout.addWidget(heading)
    if subtitle:
        sub = QLabel(subtitle); sub.setObjectName("Muted"); sub.setWordWrap(True); layout.addWidget(sub)
    return frame, layout


def configure_table(table: QTableWidget, headers: list[str]) -> None:
    table.setColumnCount(len(headers)); table.setHorizontalHeaderLabels(headers)
    table.setAlternatingRowColors(True); table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.AnyKeyPressed)
    table.verticalHeader().setVisible(False); table.horizontalHeader().setStretchLastSection(True)
    table.setMinimumHeight(170)


def item_text(table: QTableWidget, row: int, col: int, default: str = "") -> str:
    item = table.item(row, col)
    return item.text().strip() if item else default


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PEx — Physics/Engineering Computer-Aided")
        self.resize(1500, 960); self.setMinimumSize(1120, 720)
        self.workspace: ProjectWorkspace | None = None
        self.current_page = 0
        self.profile = "Basic"
        self.controls: dict[str, Any] = {}
        self.tables: dict[str, QTableWidget] = {}
        self.expert_groups: list[QWidget] = []
        self.cli_process: QProcess | None = None
        self.last_review: dict[str, Any] | None = None
        self._review_is_current = False
        self._build_shell(); self._build_pages(); self._build_menus(); self._apply_styles()
        self._set_workspace(None)
        self.navigate(0)

    def _apply_styles(self) -> None:
        self.setStyleSheet(QSS)

    def _build_shell(self) -> None:
        root = QWidget(); outer = QVBoxLayout(root); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        top = QFrame(); top.setObjectName("TopBar"); top.setFixedHeight(72)
        tl = QHBoxLayout(top); tl.setContentsMargins(20, 8, 20, 8)
        brand_col = QVBoxLayout(); brand = QLabel("PEx"); brand.setObjectName("Brand"); brand_col.addWidget(brand)
        tagline = QLabel("PHYSICS / ENGINEERING COMPUTER-AIDED"); tagline.setObjectName("BrandAccent"); brand_col.addWidget(tagline)
        tl.addLayout(brand_col); tl.addSpacing(28)
        self.project_label = QLabel("No project open"); self.project_label.setStyleSheet("font-size:14px;font-weight:650;color:#dce7f3")
        tl.addWidget(self.project_label); tl.addStretch(1)
        tl.addWidget(QLabel("WORKFLOW LEVEL")); self.profile_combo = QComboBox(); self.profile_combo.addItems(["Basic", "Advanced", "Expert"]); self.profile_combo.setCurrentText("Basic"); self.profile_combo.currentTextChanged.connect(self._profile_changed); tl.addWidget(self.profile_combo)
        self.open_folder_btn = QPushButton("Open folder"); self.open_folder_btn.clicked.connect(self.open_project_folder); self.open_folder_btn.setEnabled(False); tl.addWidget(self.open_folder_btn)
        self.save_btn = QPushButton("Save project"); self.save_btn.clicked.connect(self.save_workspace); tl.addWidget(self.save_btn)
        self.validate_btn = QPushButton("Run design review"); self.validate_btn.setObjectName("Primary"); self.validate_btn.clicked.connect(self.validate_workflow); tl.addWidget(self.validate_btn)
        outer.addWidget(top)

        body = QFrame(); bl = QHBoxLayout(body); bl.setContentsMargins(0, 0, 0, 0); bl.setSpacing(0)
        side = QFrame(); side.setObjectName("Sidebar"); side.setFixedWidth(238); sl = QVBoxLayout(side); sl.setContentsMargins(12, 16, 12, 12)
        self.nav = QListWidget(); self.nav.setSpacing(1)
        # Wrap the stage descriptions inside the fixed-width sidebar instead of clipping
        # them behind a horizontal scrollbar; the tooltip carries the full text.
        self.nav.setWordWrap(True); self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for title, icon, desc in NAV_ITEMS:
            entry = QListWidgetItem(f"{icon}    {title}\n{desc}"); entry.setData(Qt.ItemDataRole.UserRole, title); entry.setToolTip(f"{title}: {desc}"); self.nav.addItem(entry)
        self.nav.currentRowChanged.connect(self.navigate); sl.addWidget(self.nav, 1)
        self.progress_heading = QLabel("PROJECT COMPLETENESS")
        sl.addWidget(self.progress_heading)
        self.progress = QProgressBar(); self.progress.setRange(0, 100); sl.addWidget(self.progress)
        self.progress_label = QLabel("No project loaded"); self.progress_label.setObjectName("Muted"); sl.addWidget(self.progress_label)
        bl.addWidget(side)

        self.stack = QStackedWidget(); self.stack.setMinimumWidth(600); bl.addWidget(self.stack, 1)
        inspector = QFrame(); inspector.setObjectName("Inspector"); inspector.setFixedWidth(250); il = QVBoxLayout(inspector); il.setContentsMargins(14, 18, 14, 14)
        status_heading = QLabel("WORKSPACE STATUS"); status_heading.setObjectName("SectionTitle"); il.addWidget(status_heading)
        self.workspace_status = QLabel("Create or open a project to begin."); self.workspace_status.setWordWrap(True); self.workspace_status.setObjectName("Muted"); il.addWidget(self.workspace_status)
        il.addSpacing(12); next_heading = QLabel("NEXT ACTION"); next_heading.setObjectName("SectionTitle"); il.addWidget(next_heading)
        self.next_action = QLabel("Start with a project brief, then describe geometry and boundary conditions."); self.next_action.setWordWrap(True); il.addWidget(self.next_action)
        il.addStretch(1)
        self.backend_status = QLabel("Solver execution: adapter mapping required"); self.backend_status.setWordWrap(True); self.backend_status.setStyleSheet("color:#d5a45b;font-size:11px;padding:8px;background:#282315;border-radius:6px;"); il.addWidget(self.backend_status)
        bl.addWidget(inspector)
        outer.addWidget(body, 1); self.setCentralWidget(root)
        self.statusBar().showMessage("Ready — create a project or open an existing PEx desktop workspace")

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("File")
        for label, slot, shortcut in [
            ("New project…", self.new_project, "Ctrl+N"),
            ("Open workspace…", self.open_project, "Ctrl+O"),
            ("Open recent project…", self.open_recent_project, None),
            ("Detect / import engineering project…", self.import_engineering_project, None),
            ("Save", self.save_workspace, "Ctrl+S"),
            ("Open project folder", self.open_project_folder, None),
            ("Export solver-neutral specification", self.export_spec, "Ctrl+E"),
            ("Exit", self.close, "Ctrl+Q"),
        ]:
            action = QAction(label, self); action.triggered.connect(slot)
            if shortcut: action.setShortcut(QKeySequence(shortcut))
            file_menu.addAction(action)
        examples_menu = self.menuBar().addMenu("Examples")
        example_action = QAction("Data Centre ventilation reference template…", self)
        example_action.triggered.connect(self.open_datacentre_workflow)
        examples_menu.addAction(example_action)
        model_menu = self.menuBar().addMenu("Model")
        studio_action = QAction("Engineering Model Studio…", self)
        studio_action.triggered.connect(self.open_model_studio)
        model_menu.addAction(studio_action)
        help_menu = self.menuBar().addMenu("Help")
        about = QAction("About PEx Desktop", self); about.triggered.connect(self.show_about); help_menu.addAction(about)

    def _scroll_page(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget(); v = QVBoxLayout(page); v.setContentsMargins(28, 24, 28, 28); v.setSpacing(15)
        h = QLabel(title); h.setObjectName("PageTitle"); v.addWidget(h)
        s = QLabel(subtitle); s.setObjectName("PageSubtitle"); s.setWordWrap(True); v.addWidget(s)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(page)
        shell = QWidget(); shell_l = QVBoxLayout(shell); shell_l.setContentsMargins(0, 0, 0, 0); shell_l.addWidget(scroll)
        return shell, v

    def _line(self, layout: QFormLayout, key: str, label: str, value: str = "", placeholder: str = "") -> QLineEdit:
        w = QLineEdit(value); w.setPlaceholderText(placeholder); layout.addRow(label, w); self.controls[key] = w; return w

    def _text(self, layout: QFormLayout, key: str, label: str, value: str = "", height: int = 72) -> QTextEdit:
        w = QTextEdit(); w.setPlainText(value); w.setFixedHeight(height); layout.addRow(label, w); self.controls[key] = w; return w

    def _combo(self, layout: QFormLayout, key: str, label: str, items: list[str], value: str | None = None) -> QComboBox:
        w = QComboBox(); w.addItems(items)
        if value and value in items: w.setCurrentText(value)
        layout.addRow(label, w); self.controls[key] = w; return w

    def _double(self, layout: QFormLayout, key: str, label: str, value: float, maximum: float = 1e9, step: float = 0.1) -> QDoubleSpinBox:
        w = QDoubleSpinBox(); w.setDecimals(6); w.setRange(0, maximum); w.setSingleStep(step); w.setValue(float(value)); w.setKeyboardTracking(False); layout.addRow(label, w); self.controls[key] = w; return w

    def _integer(self, layout: QFormLayout, key: str, label: str, value: int, maximum: int = 100000) -> QSpinBox:
        w = QSpinBox(); w.setRange(0, maximum); w.setValue(int(value)); layout.addRow(label, w); self.controls[key] = w; return w

    def _add_page(self, title: str, subtitle: str) -> QVBoxLayout:
        widget, layout = self._scroll_page(title, subtitle); self.stack.addWidget(widget); return layout

    def _build_pages(self) -> None:
        self._build_overview(); self._build_brief(); self._build_geometry(); self._build_regions(); self._build_mesh(); self._build_physics(); self._build_solver(); self._build_verification(); self._build_results(); self._build_reports(); self._build_toolchain()
        self._profile_changed(self.profile_combo.currentText())
        self._group_workflow_pages()

    def _group_workflow_pages(self) -> None:
        """Combine the detailed legacy pages into the shared eight-stage flow."""
        page_count = self.stack.count()
        if page_count == len(WORKFLOW_STAGES):
            return
        expected = max(index for stage in WORKFLOW_STAGES for index in stage.gui_page_indices) + 1
        if page_count != expected:
            raise RuntimeError(
                f"PEx workflow expected {expected} source pages, found {page_count}."
            )

        original_shells = [self.stack.widget(i) for i in range(page_count)]
        contents = []
        for shell in original_shells:
            scroll = shell.findChild(QScrollArea)
            if scroll is None or scroll.widget() is None:
                raise RuntimeError("A PEx workflow page does not contain its expected scroll area.")
            content = scroll.takeWidget()
            self.stack.removeWidget(shell)
            shell.deleteLater()
            contents.append(content)

        for stage in WORKFLOW_STAGES:
            wrapper = QWidget()
            wrapper_layout = QVBoxLayout(wrapper)
            wrapper_layout.setContentsMargins(0, 0, 0, 0)
            wrapper_layout.setSpacing(0)

            header = QFrame()
            header.setObjectName("StageHeader")
            header_layout = QVBoxLayout(header)
            header_layout.setContentsMargins(26, 18, 26, 14)
            title = QLabel(stage.title)
            title.setObjectName("PageTitle")
            subtitle = QLabel(stage.description)
            subtitle.setObjectName("PageSubtitle")
            subtitle.setWordWrap(True)
            purpose = QLabel(stage.purpose)
            purpose.setObjectName("Muted")
            purpose.setWordWrap(True)
            header_layout.addWidget(title)
            header_layout.addWidget(subtitle)
            header_layout.addWidget(purpose)
            wrapper_layout.addWidget(header)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            content_host = QWidget()
            content_layout = QVBoxLayout(content_host)
            content_layout.setContentsMargins(8, 0, 8, 20)
            content_layout.setSpacing(12)
            for page_index in stage.gui_page_indices:
                content_layout.addWidget(contents[page_index])
            content_layout.addStretch(1)
            scroll.setWidget(content_host)
            wrapper_layout.addWidget(scroll, 1)
            self.stack.addWidget(wrapper)

    def _build_overview(self) -> None:
        v = self._add_page("Engineering workspace", "A guided engineering workflow from problem definition to evidence-backed results. Start simple, then reveal expert controls as the model develops.")
        intro, il = card("Start with the engineering question", "PEx keeps the problem brief, model definition, numerical setup and engineering evidence together in one project workspace.")
        buttons = QHBoxLayout()
        for label, fn in [
            ("New project", self.new_project),
            ("Open project", self.open_project),
            ("Open recent…", self.open_recent_project),
            ("Detect / import engineering project…", self.import_engineering_project),
        ]:
            b = QPushButton(label); b.clicked.connect(fn); buttons.addWidget(b)
        il.addLayout(buttons); v.addWidget(intro)
        datacentre, dcl = card(
            "Example library · Data Centre ventilation",
            "An optional reference template showing how PEx project definition, CFD adapter checks, mesh audit, solver orchestration, engineering verification and reporting fit together. It is one example only; other disciplines use the same PEx stages and can add their own review extensions.",
        )
        dc_button = QPushButton("Explore Data Centre example")
        dc_button.setObjectName("Primary")
        dc_button.clicked.connect(self.open_datacentre_workflow)
        dcl.addWidget(dc_button)
        v.addWidget(datacentre)
        grid = QGridLayout(); self.metric_labels = {}
        for i, (key, title, value) in enumerate([("stages", "Workflow stages", "8"), ("errors", "Blocking issues", "—"), ("equipment", "Equipment items", "0"), ("regions", "Physical regions", "1")]):
            frame, fl = card(title); number = QLabel(value); number.setObjectName("Metric"); fl.addWidget(number); self.metric_labels[key] = number; grid.addWidget(frame, i // 2, i % 2)
        v.addLayout(grid)
        quick, ql = card("Recommended workflow", "Start with a named project, add only the discipline areas required, then progress through shared design and evidence stages.")
        for n, text in enumerate(["Brief & requirements — define the engineering question, objectives, operating envelope and acceptance criteria.", "CAD / BIM & design — import or create geometry, topology, components and shared design data.", "Discipline models — organise CFD, thermal, mechanical, electrical or other physics under the same project.", "Mesh & solve — select appropriate discretisation, physics, material laws, solver adapters and numerical controls.", "Verify & validate — assess numerical quality, conservation or balance, sensitivities and experimental / benchmark agreement.", "Explore & deliver — review results, visualisation, traceability and reports."], 1):
            lbl = QLabel(f"{n:02d}   {text}"); lbl.setWordWrap(True); ql.addWidget(lbl)
        v.addWidget(quick)
        note, nl = card("Current integration boundary", "The GUI project specification is persisted and validated locally. This initial desktop layer does not yet convert every GUI field into solver input. Solver launch remains gated until an adapter validates the mapping.")
        v.addWidget(note)

    def _build_brief(self) -> None:
        v = self._add_page("Brief & data", "Define what is being engineered, why the analysis is needed, what data is available and what constitutes an acceptable answer.")
        box, f = card("Project identity"); form = QFormLayout(); f.addLayout(form)
        self._line(form, "project.name", "Project name", "Untitled engineering project")
        self._line(form, "project.owner", "Owner / organisation")
        self._combo(form, "project.discipline", "Discipline", ["General engineering", "CAD / BIM", "Thermal / fluids", "Mechanical / structural", "Electromagnetics", "Chemical / process", "Acoustics", "Multiphysics", "Other"])
        self._line(form, "project.application", "Application", "Engineering design and analysis")
        self._combo(form, "project.study_type", "Analysis type", ["Not selected", "General design review", "Steady-state CFD", "Transient CFD", "Conjugate heat transfer", "Thermal analysis", "Structural mechanics", "Electromagnetics", "Coupled multiphysics", "Parametric study", "Other"])
        self._combo(form, "project.units", "Unit system", ["SI", "Imperial", "Custom"])
        v.addWidget(box)
        box, f = card("Engineering brief", "A strong brief prevents a technically correct simulation from answering the wrong question."); form = QFormLayout(); f.addLayout(form)
        self._text(form, "brief.problem_statement", "Problem statement", height=90)
        self._text(form, "brief.objectives", "Objectives / questions", height=75)
        self._text(form, "brief.deliverables", "Required deliverables", height=60)
        self._text(form, "brief.acceptance_criteria", "Acceptance criteria", height=65)
        self._text(form, "brief.operating_conditions", "Operating conditions", height=65)
        self._text(form, "brief.assumptions", "Assumptions / exclusions", height=65)
        v.addWidget(box)
        box, f = card("Input data register", "Record the source files used to build the model. Geometry and result attachments are managed in their respective workflow stages.")
        self.data_register = QTableWidget(); configure_table(self.data_register, ["Dataset", "Role", "Source / path", "Status"]); f.addWidget(self.data_register)
        row = QHBoxLayout(); add = QPushButton("Add data source"); add.clicked.connect(lambda: self._add_data_source()); remove = QPushButton("Remove selected"); remove.clicked.connect(lambda: self._remove_table_rows(self.data_register)); row.addWidget(add); row.addWidget(remove); row.addStretch(1); f.addLayout(row); v.addWidget(box)

    def _build_geometry(self) -> None:
        v = self._add_page("Geometry & components", "Create or import CAD / BIM geometry, organise physical regions and identify the components, interfaces and design features relevant to this project.")
        box, f = card("Geometry source"); form = QFormLayout(); f.addLayout(form)
        self._combo(form, "geometry.source_type", "Definition method", ["Not selected", "Parametric envelope", "CAD import", "BIM / IFC import", "Existing solver case", "Mesh import"])
        pathrow = QHBoxLayout(); self.controls["geometry.source_path"] = QLineEdit(); self.controls["geometry.source_path"].setPlaceholderText("Optional CAD / case / mesh file or folder"); browse = QPushButton("Browse…"); browse.clicked.connect(self._browse_geometry); pathrow.addWidget(self.controls["geometry.source_path"], 1); pathrow.addWidget(browse); form.addRow("Source path", pathrow)
        dims = QGridLayout()
        self._make_spin("geometry.length_m", "Length (m)", 10.0, dims, 0, 0)
        self._make_spin("geometry.width_m", "Width (m)", 8.0, dims, 0, 1)
        self._make_spin("geometry.height_m", "Height (m)", 3.0, dims, 1, 0)
        f.addLayout(dims); v.addWidget(box)
        box, f = card("Components and equipment register", "Record components, equipment, actuators, sources and relevant dimensions. Discipline-specific attributes are represented by model extensions where needed.")
        self.equipment_table = QTableWidget(); configure_table(self.equipment_table, ["Name", "Equipment type", "Qty", "L m", "W m", "H m", "Power W", "Airflow m³/s", "Pressure rise Pa", "Speed rpm", "X m", "Y m", "Z m"]); self.equipment_table.setMinimumHeight(260); f.addWidget(self.equipment_table)
        row = QHBoxLayout(); add = QPushButton("Add equipment"); add.clicked.connect(self._add_equipment); remove = QPushButton("Remove selected"); remove.clicked.connect(lambda: self._remove_table_rows(self.equipment_table)); row.addWidget(add); row.addWidget(remove); row.addStretch(1); f.addLayout(row); v.addWidget(box)
        model_studio_row = QHBoxLayout()
        model_studio_button = QPushButton("Open Engineering Model Studio")
        model_studio_button.setObjectName("Primary")
        model_studio_button.setToolTip("Edit parametric geometry, equipment, physical regions, boundaries and model controls in the shared engineering model.")
        model_studio_button.clicked.connect(self.open_model_studio)
        model_studio_row.addWidget(model_studio_button)
        model_studio_row.addStretch(1)
        v.addLayout(model_studio_row)
        self._hint(v, "Engineering note", "Keep physical geometry, flow regions and boundary patches conceptually separate. A fan is equipment; the air volume around it is a fluid region; the fan interface is a modelled source or boundary condition.")

    def _build_regions(self) -> None:
        v = self._add_page("Regions & boundaries", "Partition the model into physical domains, then define the interfaces and boundary conditions that close each governing equation.")
        box, f = card("Physical regions", "A region is a volume or domain assigned a material and a physical role.")
        self.region_table = QTableWidget(); configure_table(self.region_table, ["Region name", "Region type", "Material", "Description"]); self.region_table.setMinimumHeight(185); f.addWidget(self.region_table)
        row = QHBoxLayout(); a = QPushButton("Add region"); a.clicked.connect(self._add_region); r = QPushButton("Remove selected"); r.clicked.connect(lambda: self._remove_table_rows(self.region_table)); row.addWidget(a); row.addWidget(r); row.addStretch(1); f.addLayout(row); v.addWidget(box)
        box, f = card("Boundary-condition register", "Boundary types include inlet, outlet, wall, symmetry, periodic, interface, opening and fan / porous jump. Values are stored as explicit engineering inputs.")
        self.boundary_table = QTableWidget(); configure_table(self.boundary_table, ["Name", "Region", "Type", "Condition", "Value", "Units"]); self.boundary_table.setMinimumHeight(235); f.addWidget(self.boundary_table)
        row = QHBoxLayout(); a = QPushButton("Add boundary"); a.clicked.connect(self._add_boundary); r = QPushButton("Remove selected"); r.clicked.connect(lambda: self._remove_table_rows(self.boundary_table)); row.addWidget(a); row.addWidget(r); row.addStretch(1); f.addLayout(row); v.addWidget(box)
        self._hint(v, "Boundary condition discipline", "Specify the physical quantity and reference frame: e.g. velocity inlet (m/s), mass-flow inlet (kg/s), pressure outlet (Pa), wall temperature (K) or heat flux (W/m²). Avoid ambiguous labels such as 'inlet = 0.5'.")

    def _make_spin(self, key: str, label: str, default: float, layout: QGridLayout, row: int, col: int) -> None:
        wrap = QWidget(); h = QHBoxLayout(wrap); h.setContentsMargins(0, 0, 0, 0); spin = QDoubleSpinBox(); spin.setDecimals(4); spin.setRange(0, 1e7); spin.setValue(default); spin.setSingleStep(0.1); h.addWidget(spin); layout.addWidget(QLabel(label), row, col * 2); layout.addWidget(wrap, row, col * 2 + 1); self.controls[key] = spin

    def _build_mesh(self) -> None:
        v = self._add_page("Mesh", "Configure the discretisation strategy for the selected physics and numerical method. Mesh generation, quality checks and solver-specific conversion are separate readiness gates.")
        box, f = card("Global mesh controls"); form = QFormLayout(); f.addLayout(form)
        self._combo(form, "mesh.engine", "Meshing engine", ["Not selected", "Gmsh", "SALOME", "OpenFOAM snappyHexMesh", "cfMesh", "Solver-native", "Imported mesh"])
        self._double(form, "mesh.global_size_m", "Global target size (m)", 0.25, 100000, 0.01)
        self._double(form, "mesh.minimum_size_m", "Minimum size (m)", 0.025, 100000, 0.005)
        self._double(form, "mesh.growth_rate", "Growth rate", 1.2, 10, 0.05)
        self._integer(form, "mesh.boundary_layers", "Boundary layers", 3, 100)
        self._double(form, "mesh.first_layer_height_m", "First layer height (m)", 0.003, 1000, 0.001)
        self._combo(form, "mesh.quality_target", "Mesh objective", ["Fast", "Balanced", "High quality", "Boundary-layer resolved"])
        self.controls["mesh.curvature_refinement"] = QCheckBox("Refine on curvature and small features"); form.addRow("Geometry refinement", self.controls["mesh.curvature_refinement"])
        v.addWidget(box)
        box, f = card("Mesh strategy checklist")
        self.mesh_checkboxes = []
        for text in ["Refine geometric details and narrow features relevant to the objective", "Resolve material, region and interface transitions", "Refine near loads, sources and boundary-condition application zones", "Check mesh quality metrics appropriate to the discretisation", "Perform mesh sensitivity or grid-independence checks"]:
            cb = QCheckBox(text); cb.setChecked(True); f.addWidget(cb); self.mesh_checkboxes.append(cb)
        v.addWidget(box)
        self._hint(v, "Mesh quality is application-specific", "A small global cell size does not guarantee a good mesh. Boundary-layer resolution, non-orthogonality, skewness, aspect ratio and grid independence must be assessed against the chosen physics and discretisation.")

    def _build_physics(self) -> None:
        v = self._add_page("Physics", "Select the governing phenomena, constitutive models and coupling assumptions. PEx should guide users from application presets to explicit equation and model configuration.")
        box, f = card("Physics domains", "Select only the physics needed to answer the engineering question. Coupled effects should be enabled deliberately and documented.")
        self.physics_checks = {}
        for name, desc in [
            ("Fluid flow", "Mass and momentum conservation; incompressible or compressible flow."),
            ("Heat transfer", "Energy conservation, conduction, convection and thermal coupling."),
            ("Structural mechanics", "Stress, strain, displacement and material response."),
            ("Electromagnetics", "Electric and magnetic fields and electromagnetic sources."),
            ("Species transport", "Scalar transport, mixing, concentration and reaction."),
            ("Porous media", "Darcy / Forchheimer resistance or porous continuum models."),
            ("Radiation", "Surface-to-surface or participating-medium radiation."),
            ("Acoustics", "Acoustic wave propagation and source / receiver modelling."),
            ("Free-surface / multiphase", "VOF, Eulerian or Lagrangian multiphase phenomena."),
        ]:
            cb = QCheckBox(f"{name} — {desc}"); f.addWidget(cb); self.physics_checks[name] = cb
        v.addWidget(box)
        box, f = card("Constitutive and closure models", "Model selections are currently solver-neutral descriptors; exact model availability depends on the selected adapter.")
        form = QFormLayout(); f.addLayout(form)
        self._combo(form, "physics.turbulence_model", "Turbulence", ["Not selected", "Laminar", "k-epsilon", "RNG k-epsilon", "k-omega SST", "Spalart-Allmaras", "LES", "DES", "User defined"])
        self._combo(form, "physics.buoyancy_model", "Buoyancy", ["Off", "Boussinesq", "Ideal gas", "Variable density"])
        self._combo(form, "physics.radiation_model", "Radiation", ["Off", "P1", "Discrete ordinates", "Surface-to-surface"])
        self._combo(form, "physics.porous_media_model", "Porous media", ["None", "Darcy", "Darcy-Forchheimer", "Brinkman", "User defined"])
        self._double(form, "physics.gravity_m_s2", "Gravity magnitude (m/s²)", 9.81, 100, 0.01)
        self._double(form, "physics.reference_temperature_K", "Reference temperature (K)", 293.15, 100000, 0.1)
        v.addWidget(box)
        self._hint(v, "Advanced equation controls", "The long-term target is an equation-aware model editor: conservation laws, material constitutive relations, source terms, coupling operators, initial conditions, units and nondimensional groups. This first GUI captures model intent, not arbitrary PDE definitions.")

    def _build_solver(self) -> None:
        v = self._add_page("Solver", "Choose a solver family and define numerical controls. Adapter capability checks must run before any solver input is generated or execution is allowed.")
        box, f = card("Solver selection"); form = QFormLayout(); f.addLayout(form)
        self._combo(form, "solver.engine", "Solver engine", ["Not selected", "OpenFOAM", "Elmer FEM", "Code_Saturne", "COMSOL (external) ", "Other / plugin"])
        self._combo(form, "solver.solver", "Formulation", ["Not selected", "foamRun / fluid", "Steady incompressible RANS", "Transient incompressible", "Conjugate heat transfer", "Elmer steady / transient", "Code_Saturne CFD", "Plugin-defined"])
        self._combo(form, "solver.run_mode", "Run mode", ["Not selected", "Steady-state", "Transient", "Eigenvalue / modal", "Frequency domain", "Parametric study"])
        self._double(form, "solver.start_time_s", "Start time (s)", 0.0, 1e9, 0.01)
        self._double(form, "solver.end_time_s", "End time (s)", 100.0, 1e12, 1.0)
        expert, ef = card("Numerical controls", "These are requested values, not yet mapped to every backend."); exform = QFormLayout(); ef.addLayout(exform)
        self._double(exform, "solver.time_step_s", "Time step (s)", 0.01, 1e9, 0.001)
        self._double(exform, "solver.write_interval_s", "Write interval (s)", 1.0, 1e9, 0.1)
        self._integer(exform, "solver.maximum_iterations", "Maximum iterations", 1000, 100000000)
        self._double(exform, "solver.absolute_tolerance", "Absolute tolerance", 1e-8, 1, 1e-9)
        self._double(exform, "solver.relative_tolerance", "Relative tolerance", 1e-4, 1, 1e-5)
        parallel = QHBoxLayout(); self.controls["solver.parallel"] = QCheckBox("Enable parallel execution"); parallel.addWidget(self.controls["solver.parallel"]); self._integer(exform, "solver.cores", "CPU cores", 4, 1024); exform.addRow(parallel)
        self.expert_groups.append(expert); f.addWidget(expert); v.addWidget(box)
        box, f = card("Execution readiness", "A solver run is intentionally not launched from this page yet. The adapter handoff needs to map the project specification to an input deck and validate unsupported or incomplete physics.")
        self.run_gate_label = QLabel("LOCKED — solver adapter mapping required"); self.run_gate_label.setStyleSheet("color:#e5b45f;font-weight:800;padding:10px;background:#282315;border-radius:6px;"); f.addWidget(self.run_gate_label)
        v.addWidget(box)

    def _build_verification(self) -> None:
        v = self._add_page("Verification", "Define checks before solving. Verification asks whether the numerical model is implemented and solved correctly; validation asks whether it represents the real system adequately.")
        box, f = card("Pre-run and post-run checks")
        checklist = ["Geometry integrity and region connectivity", "Boundary-condition completeness and dimensional consistency", "Mesh quality and topology", "Mesh sensitivity / grid independence", "Solver residuals and convergence behaviour", "Global mass conservation", "Energy conservation / heat balance", "Physical plausibility and range checks", "Sensitivity to key assumptions and inputs", "Comparison against measurements or trusted benchmark"]
        self.verification_checks = []
        saved = set()
        for text in checklist:
            cb = QCheckBox(text); cb.setChecked(text in {"Geometry integrity and region connectivity", "Boundary-condition completeness and dimensional consistency", "Mesh quality and topology", "Numerical convergence or solver stability", "Global conservation / balance checks where applicable"}); f.addWidget(cb); self.verification_checks.append(cb)
        v.addWidget(box)
        box, f = card("Acceptance thresholds"); form = QFormLayout(); f.addLayout(form)
        self._double(form, "verification.mass_balance_tolerance_percent", "Mass balance tolerance (%)", 1.0, 100, 0.1)
        self._double(form, "verification.energy_balance_tolerance_percent", "Energy balance tolerance (%)", 2.0, 100, 0.1)
        v.addWidget(box)
        review_box, review_layout = card(
            "Automated stage review",
            "One shared review engine checks the project at each PEx stage. Core checks cover project records, model references, physics selection, mesh controls, solver compatibility, storage and result evidence. Optional discipline plug-ins add specialist checks without changing the general workflow."
        )
        self.review_summary_label = QLabel("No design review has been run for this project yet.")
        self.review_summary_label.setWordWrap(True)
        self.review_summary_label.setObjectName("Muted")
        review_layout.addWidget(self.review_summary_label)
        self.review_stage_table = QTableWidget()
        configure_table(self.review_stage_table, ["Stage", "Status", "Pass", "Warnings", "Blocked", "Not run"])
        self.review_stage_table.setMinimumHeight(220)
        self.review_stage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        review_layout.addWidget(self.review_stage_table)
        self.validation_table = QTableWidget()
        configure_table(self.validation_table, ["Stage", "Status", "Check", "Evidence / finding", "Recommended action"])
        self.validation_table.setMinimumHeight(260)
        self.validation_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        review_layout.addWidget(self.validation_table)
        actions = QHBoxLayout()
        validate = QPushButton("Run full design review")
        validate.setObjectName("Primary")
        validate.clicked.connect(self.validate_workflow)
        actions.addWidget(validate)
        self.open_review_report_btn = QPushButton("Open review report")
        self.open_review_report_btn.clicked.connect(self.open_latest_review_report)
        self.open_review_report_btn.setEnabled(False)
        actions.addWidget(self.open_review_report_btn)
        actions.addStretch(1)
        review_layout.addLayout(actions)
        v.addWidget(review_box)

    def _build_results(self) -> None:
        v = self._add_page("Results", "Attach simulation outputs and open them in the appropriate specialist viewer. PEx will grow a native results environment with field visualisation, time histories and derived engineering quantities.")
        box, f = card("Result and evidence register", "Supported attachments in this first desktop release are indexed locally. CSV files can be previewed; VTK / OpenFOAM / EnSight artefacts can be opened in external tools where available.")
        self.results_table = QTableWidget(); configure_table(self.results_table, ["File", "Type", "Size", "Path"]); self.results_table.setMinimumHeight(240); f.addWidget(self.results_table)
        row = QHBoxLayout(); add = QPushButton("Attach result files…"); add.clicked.connect(self._add_result_files); remove = QPushButton("Remove selected"); remove.clicked.connect(lambda: self._remove_table_rows(self.results_table)); open_btn = QPushButton("Open selected"); open_btn.clicked.connect(self._open_selected_result); row.addWidget(add); row.addWidget(remove); row.addWidget(open_btn); row.addStretch(1); f.addLayout(row); v.addWidget(box)
        box, f = card("Data preview", "Select a CSV result to preview tabular data, or open field data in ParaView for interactive visualisation.")
        self.result_preview = QTextEdit(); self.result_preview.setReadOnly(True); self.result_preview.setMinimumHeight(180); f.addWidget(self.result_preview)
        preview = QPushButton("Preview selected CSV"); preview.clicked.connect(self._preview_selected_csv); f.addWidget(preview); v.addWidget(box)
        self._hint(v, "Visualisation roadmap", "Native 3D views, field contours, vector glyphs, streamlines, clipping planes, animation, XY plots and derived engineering dashboards are planned as separate visualisation services rather than embedding a monolithic viewer into the project editor.")

    def _build_reports(self) -> None:
        v = self._add_page("Reports", "Generate a reproducible project-definition report and solver-neutral project specification. Completed analysis reports will later combine solver provenance, verification evidence and engineering results.")
        box, f = card("Engineering report outputs")
        for label, fn in [("Generate project-definition report (Markdown)", self.generate_report), ("Export solver-neutral project specification (JSON)", self.export_spec)]:
            b = QPushButton(label); b.clicked.connect(fn); f.addWidget(b)
        self.report_output = QTextEdit(); self.report_output.setReadOnly(True); self.report_output.setMinimumHeight(230); self.report_output.setPlaceholderText("Generated report paths and validation summary will appear here."); f.addWidget(self.report_output)
        v.addWidget(box)
        self._hint(v, "Open-source reproducibility", "A future full report should include model revision, geometry and mesh provenance, solver version, hardware, software environment, input hashes, convergence history, verification checks, derived results, figures and clearly declared limitations.")

    def _build_toolchain(self) -> None:
        v = self._add_page("Toolchain", "Inspect the PEx runtime and installed engineering tools. Solver presence is not the same as adapter integration or verified capability.")
        box, f = card("PEx command-line backend")
        self.cli_path_label = QLabel("Searching for project-local PEx CLI…"); self.cli_path_label.setWordWrap(True); f.addWidget(self.cli_path_label)
        program, _cwd = self._find_cli()
        self.cli_path_label.setText(f"CLI found: {program}" if program else "PEx CLI not found — expected .venv/bin/pex or 'pex' on PATH.")
        row = QHBoxLayout()
        for label, args in [("PEx status", ["status"]), ("System information", ["system-info"]), ("Toolchain probe", ["probe"])]:
            b = QPushButton(label); b.clicked.connect(lambda checked=False, a=args: self._run_cli(a)); row.addWidget(b)
        f.addLayout(row); v.addWidget(box)
        box, f = card("Diagnostic output", "Read-only CLI diagnostics are run without a shell. Solver execution is not exposed as an unrestricted command in this initial GUI.")
        self.cli_output = QTextEdit(); self.cli_output.setObjectName("Console"); self.cli_output.setReadOnly(True); self.cli_output.setMinimumHeight(280); f.addWidget(self.cli_output); v.addWidget(box)
        self._hint(v, "Adapter capability registry", "The next backend milestone is a machine-readable registry describing supported physics, mesh formats, boundary conditions, material models, coupling interfaces, parallel modes and result formats for each solver adapter.")

    def _hint(self, layout: QVBoxLayout, title: str, text: str) -> None:
        frame, fl = card(title); lbl = QLabel(text); lbl.setWordWrap(True); lbl.setObjectName("Muted"); fl.addWidget(lbl); layout.addWidget(frame)

    def _value(self, dotted: str, default: Any = None) -> Any:
        obj: Any = self.workspace.document if self.workspace else {}
        for part in dotted.split("."):
            if not isinstance(obj, dict) or part not in obj: return default
            obj = obj[part]
        return obj

    def _assign(self, dotted: str, value: Any) -> None:
        if not self.workspace: return
        parts = dotted.split("."); obj = self.workspace.document
        for part in parts[:-1]: obj = obj.setdefault(part, {})
        obj[parts[-1]] = value

    def _set_control(self, key: str, value: Any) -> None:
        widget = self.controls.get(key)
        if widget is None: return
        if isinstance(widget, QLineEdit): widget.setText(str(value or ""))
        elif isinstance(widget, QTextEdit): widget.setPlainText(str(value or ""))
        elif isinstance(widget, QComboBox):
            index = widget.findText(str(value))
            if index >= 0: widget.setCurrentIndex(index)
        elif isinstance(widget, (QDoubleSpinBox, QSpinBox)): widget.setValue(value if isinstance(value, (int, float)) else 0)
        elif isinstance(widget, QCheckBox): widget.setChecked(bool(value))

    def _populate_table(self, table: QTableWidget, rows: list[dict[str, Any]], keys: list[str]) -> None:
        table.setRowCount(0)
        for record in rows:
            row = table.rowCount(); table.insertRow(row)
            for col, key in enumerate(keys):
                value = record.get(key, "")
                table.setItem(row, col, QTableWidgetItem(str(value)))

    def _populate_from_workspace(self) -> None:
        if not self.workspace: return
        d = self.workspace.document
        for key, widget in self.controls.items():
            self._set_control(key, self._value(key))
        mesh_checks = set(d.get("mesh", {}).get("strategy_checks", []))
        for cb in self.mesh_checkboxes: cb.setChecked(cb.text() in mesh_checks)
        for name, cb in self.physics_checks.items(): cb.setChecked(name in d.get("physics", {}).get("models", []))
        criteria = set(d.get("verification", {}).get("required_checks", []))
        for cb in self.verification_checks: cb.setChecked(cb.text() in criteria)
        g = d.get("geometry", {})
        self._populate_table(self.equipment_table, g.get("equipment", []), ["name", "equipment_type", "quantity", "length_m", "width_m", "height_m", "power_w", "airflow_m3_s", "pressure_rise_pa", "rotational_speed_rpm", "x_m", "y_m", "z_m"])
        self._populate_table(self.region_table, d.get("regions", []), ["name", "region_type", "material", "description"])
        self._populate_table(self.boundary_table, d.get("boundaries", []), ["name", "region", "boundary_type", "condition", "value", "units"])
        self._populate_table(self.results_table, d.get("results", {}).get("files", []), ["name", "type", "size", "path"])
        self._populate_table(self.data_register, d.get("brief", {}).get("data_sources", []), ["name", "role", "path", "status"])
        self._refresh_summary()

    def _read_table(self, table: QTableWidget, keys: list[str]) -> list[dict[str, str]]:
        rows = []
        for r in range(table.rowCount()):
            record = {key: item_text(table, r, c) for c, key in enumerate(keys)}
            if any(record.values()): rows.append(record)
        return rows

    @staticmethod
    def _to_float(value: str, default: float = 0.0) -> float:
        try: return float(value)
        except (TypeError, ValueError): return default

    @staticmethod
    def _to_int(value: str, default: int = 1) -> int:
        try: return int(float(value))
        except (TypeError, ValueError): return default

    def _sync_to_document(self) -> None:
        if not self.workspace: return
        for key, widget in self.controls.items():
            if isinstance(widget, QLineEdit): value = widget.text().strip()
            elif isinstance(widget, QTextEdit): value = widget.toPlainText().strip()
            elif isinstance(widget, QComboBox): value = widget.currentText()
            elif isinstance(widget, (QDoubleSpinBox, QSpinBox)): value = widget.value()
            elif isinstance(widget, QCheckBox): value = widget.isChecked()
            else: continue
            self._assign(key, value)
        self._assign("mesh.strategy_checks", [cb.text() for cb in self.mesh_checkboxes if cb.isChecked()])
        self._assign("physics.models", [name for name, cb in self.physics_checks.items() if cb.isChecked()])
        self._assign("verification.required_checks", [cb.text() for cb in self.verification_checks if cb.isChecked()])
        equipment = self._read_table(self.equipment_table, ["name", "equipment_type", "quantity", "length_m", "width_m", "height_m", "power_w", "airflow_m3_s", "pressure_rise_pa", "rotational_speed_rpm", "x_m", "y_m", "z_m"])
        for x in equipment:
            x["quantity"] = self._to_int(x["quantity"])
            for key in ("length_m", "width_m", "height_m", "power_w", "airflow_m3_s", "pressure_rise_pa", "rotational_speed_rpm", "x_m", "y_m", "z_m"):
                x[key] = self._to_float(x[key])
        self._assign("geometry.equipment", equipment)
        self._assign("regions", self._read_table(self.region_table, ["name", "region_type", "material", "description"]))
        boundaries = self._read_table(self.boundary_table, ["name", "region", "boundary_type", "condition", "value", "units"])
        for x in boundaries: x["value"] = self._to_float(x["value"], x["value"])
        self._assign("boundaries", boundaries)
        self._assign("results.files", self._read_table(self.results_table, ["name", "type", "size", "path"]))
        self._assign("brief.data_sources", self._read_table(self.data_register, ["name", "role", "path", "status"]))
        self._invalidate_review()

    def _set_workspace(self, workspace: ProjectWorkspace | None) -> None:
        self.workspace = workspace
        if workspace:
            self.last_review = None
            self._review_is_current = False
            self.open_review_report_btn.setEnabled(False)
            self.review_stage_table.setRowCount(0)
            self.validation_table.setRowCount(0)
            self.review_summary_label.setText("No current design review. Run a review to check all eight workflow stages.")
            project_name = workspace.document.get("project", {}).get("name", workspace.root.name)
            self.project_label.setText(project_name)
            self.workspace_status.setText(str(workspace.root))
            self.open_folder_btn.setEnabled(True)
            self._populate_from_workspace()
            try:
                register_recent_project(workspace.root, project_name)
            except OSError as exc:
                self.statusBar().showMessage(f"Workspace opened; could not update recent-project list: {exc}", 8000)
            else:
                self.statusBar().showMessage(f"Workspace opened: {workspace.file}")
            saved_review = workspace.root / "reports" / "design-review" / "latest.json"
            if saved_review.is_file():
                try:
                    saved_result = json.loads(saved_review.read_text(encoding="utf-8"))
                    if saved_result.get("project_root") == str(workspace.root):
                        self._render_review_result(saved_result, current=False)
                except (OSError, json.JSONDecodeError, KeyError, TypeError):
                    pass
        else:
            self.last_review = None
            self._review_is_current = False
            self.project_label.setText("No project open")
            self.workspace_status.setText("Create or open a project to begin.")
            self.open_folder_btn.setEnabled(False)
            self.progress_heading.setText("PROJECT COMPLETENESS")
            self.progress.setValue(0); self.progress_label.setText("No project loaded")
            self.review_summary_label.setText("No project loaded.")
            self.review_stage_table.setRowCount(0); self.validation_table.setRowCount(0)
            self.open_review_report_btn.setEnabled(False)
            for metric in self.metric_labels.values(): metric.setText("—")

    def new_project(self) -> None:
        if not self._confirm_project_switch(): return
        parent = QFileDialog.getExistingDirectory(self, "Choose parent folder for new PEx project", str(Path.home()))
        if not parent: return
        name, ok = QInputDialog.getText(self, "New PEx project", "Project name:", text="New engineering project")
        if not ok or not name.strip(): return
        template_labels = [
            "General engineering",
            "CAD / geometry / BIM",
            "CFD / fluids",
            "Thermal analysis",
            "Mechanical / structural",
            "Electrical",
            "Electromagnetics",
            "Process engineering",
            "Acoustics",
            "Multiphysics",
        ]
        template_keys = ["general", "cad", "cfd", "thermal", "mechanical", "electrical", "electromagnetics", "process", "acoustics", "multiphysics"]
        selected_label, ok = QInputDialog.getItem(
            self, "Choose project template", "Initial discipline folders:", template_labels, 0, False
        )
        if not ok:
            return
        template = template_keys[template_labels.index(selected_label)]
        root = Path(parent) / name.strip().replace("/", "-")
        try: workspace = ProjectWorkspace.create(root, name.strip(), template=template)
        except (OSError, WorkspaceError) as exc:
            QMessageBox.critical(self, "Cannot create project", str(exc)); return
        self._set_workspace(workspace); self.navigate(0)

    def open_project_folder(self) -> None:
        """Open the active project root in the platform file manager."""
        if not self.workspace:
            QMessageBox.information(self, "No project open", "Create or open a project first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.workspace.root)))

    def open_project(self) -> None:
        if not self._confirm_project_switch(): return
        root = QFileDialog.getExistingDirectory(self, "Open PEx workspace or engineering project folder", str(Path.home()))
        if not root: return
        try:
            detection = detect_project(root)
            if detection.project_type != "pex_workspace":
                QMessageBox.information(
                    self, "Project detected",
                    f"PEx detected: {detection.project_type}\n\n{detection.suggested_action}\n\nUse File → Detect / import engineering project to register this source.",
                )
                return
            workspace = ProjectWorkspace.open(Path(root))
        except (WorkspaceError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot open workspace", str(exc)); return
        self._set_workspace(workspace); self.navigate(0)

    def open_datacentre_workflow(self) -> None:
        """Open the Data Centre workflow for an imported PEx engineering project."""
        selected_root: Path | None = None
        if self.workspace and (self.workspace.root / "import" / "import-manifest.json").is_file():
            selected_root = self.workspace.root
        else:
            app_root = Path(__file__).resolve().parents[3]
            default_root = app_root / "projects"
            default_root.mkdir(parents=True, exist_ok=True)
            chosen = QFileDialog.getExistingDirectory(
                self,
                "Select an imported PEx Data Centre project",
                str(default_root),
            )
            if not chosen:
                return
            selected_root = Path(chosen).expanduser().resolve()

        manifest = selected_root / "import" / "import-manifest.json"
        if not manifest.is_file():
            try:
                detection = detect_project(selected_root)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Project detection failed", str(exc))
                return
            if detection.project_type == "data_centre_engineering_project":
                destination_parent = Path(__file__).resolve().parents[3] / "projects"
                destination_parent.mkdir(parents=True, exist_ok=True)
                parent = QFileDialog.getExistingDirectory(
                    self,
                    "Choose parent folder for the imported PEx Data Centre project",
                    str(destination_parent),
                )
                if not parent:
                    return
                folder_name, ok = QInputDialog.getText(
                    self,
                    "Import Data Centre v6",
                    "New PEx project folder name:",
                    text="data-centre-v6",
                )
                if not ok or not folder_name.strip():
                    return
                destination = Path(parent) / folder_name.strip().replace("/", "-")
                try:
                    selected_root = import_data_centre_v6(selected_root, destination)
                    workspace = ProjectWorkspace.open(selected_root)
                    self._set_workspace(workspace)
                except (DataCentreImportError, WorkspaceError, OSError, ValueError) as exc:
                    QMessageBox.critical(self, "Data Centre import failed", str(exc))
                    return
            else:
                QMessageBox.information(
                    self,
                    "Data Centre project required",
                    "Select an imported PEx Data Centre project containing import/import-manifest.json. "
                    "Use Detect / import engineering project to register other project types.",
                )
                return

        try:
            dialog = DataCentreWorkflowDialog(selected_root, self)
            dialog.exec()
        except Exception as exc:
            QMessageBox.critical(self, "Cannot open Data Centre workflow", str(exc))

    def open_recent_project(self) -> None:
        if not self._confirm_project_switch(): return
        entries = load_recent_projects()
        if not entries:
            QMessageBox.information(self, "Recent projects", "No recent PEx projects are registered yet.")
            return
        labels = [f"{item['name']} — {item['path']}" for item in entries]
        selected, ok = QInputDialog.getItem(self, "Open recent PEx project", "Project:", labels, 0, False)
        if not ok or not selected: return
        index = labels.index(selected)
        try:
            workspace = ProjectWorkspace.open(Path(entries[index]["path"]))
        except (WorkspaceError, OSError) as exc:
            QMessageBox.warning(self, "Cannot open recent project", str(exc)); return
        self._set_workspace(workspace); self.navigate(0)

    def import_engineering_project(self) -> None:
        if not self._confirm_project_switch(): return
        source = QFileDialog.getExistingDirectory(self, "Select an existing engineering project or source folder", str(Path.home()))
        if not source: return
        try:
            detection = detect_project(source)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Project detection failed", str(exc)); return

        if detection.project_type == "pex_workspace":
            try:
                workspace = ProjectWorkspace.open(Path(detection.detected_root))
            except (WorkspaceError, OSError) as exc:
                QMessageBox.warning(self, "Cannot open PEx workspace", str(exc)); return
            self._set_workspace(workspace); self.navigate(0); return

        if detection.project_type == "data_centre_engineering_project":
            app_root = Path(__file__).resolve().parents[3]
            default_parent = app_root / "projects"
            default_parent.mkdir(parents=True, exist_ok=True)
            parent = QFileDialog.getExistingDirectory(self, "Choose parent folder for the imported PEx project", str(default_parent))
            if not parent: return
            folder_name, ok = QInputDialog.getText(self, "Import Data Centre v6", "New PEx project folder name:", text="data-centre-v6")
            if not ok or not folder_name.strip(): return
            destination = Path(parent) / folder_name.strip().replace("/", "-")
            try:
                imported_root = import_data_centre_v6(Path(detection.detected_root), destination)
                workspace = ProjectWorkspace.open(imported_root)
            except (DataCentreImportError, WorkspaceError, OSError, ValueError) as exc:
                QMessageBox.critical(self, "Data Centre import failed", str(exc)); return
            self._set_workspace(workspace); self.navigate(0)
            QMessageBox.information(
                self, "Data Centre imported",
                "PEx created an engineering project from the v6 geometry manifest and OpenFOAM case.\n\n"
                "The source case remains read-only. Derived rack boxes, regions and topology assignments are available in Engineering Model Studio.\n\n"
                "Porous coefficients and solver handoff still require engineering review.",
            )
            return

        if detection.project_type == "openfoam_case" and self.workspace:
            self.controls["geometry.source_path"].setText(detection.detected_root)
            self.controls["geometry.source_type"].setCurrentText("Existing solver case")
            self.save_workspace(); self.navigate(1)
            QMessageBox.information(self, "OpenFOAM case detected", "The case folder has been attached as a source reference. The original case has not been modified.")
            return

        details = "\n".join(f"• {signal}" for signal in detection.signals)
        QMessageBox.information(
            self, "Engineering source detected",
            f"Detected type: {detection.project_type} ({detection.confidence} confidence)\n\n{details}\n\n{detection.suggested_action}\n\n"
            "A dedicated importer for this source type is not yet connected. No files were changed.",
        )

    def _confirm_project_switch(self) -> bool:
        if not self.workspace: return True
        choice = QMessageBox.question(
            self, "Current project",
            "Save the current PEx project before switching?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if choice == QMessageBox.StandardButton.Cancel: return False
        if choice == QMessageBox.StandardButton.Save:
            return self.save_workspace()
        return True

    def import_case_folder(self) -> None:
        if not self.workspace:
            QMessageBox.information(self, "Open a project first", "Create or open a PEx workspace before attaching an existing case."); return
        path = QFileDialog.getExistingDirectory(self, "Select an existing solver case folder", str(Path.home()))
        if not path: return
        self.controls["geometry.source_path"].setText(path)
        self.controls["geometry.source_type"].setCurrentText("Existing solver case")
        self.save_workspace(); self.navigate(1)

    def _browse_geometry(self) -> None:
        file, _ = QFileDialog.getOpenFileName(self, "Select geometry, mesh or case descriptor", str(Path.home()), "Geometry / mesh (*.step *.stp *.iges *.igs *.brep *.msh *.unv *.cgns *.foam *.json *.yaml *.yml);;All files (*)")
        if file: self.controls["geometry.source_path"].setText(file)

    def save_workspace(self) -> bool:
        if not self.workspace:
            QMessageBox.information(self, "No project", "Create or open a PEx project first."); return False
        try:
            self._sync_to_document(); path = self.workspace.save()
        except (WorkspaceError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save failed", str(exc)); return False
        self.project_label.setText(self.workspace.document["project"].get("name", self.workspace.root.name))
        self.statusBar().showMessage(f"Saved {path}", 5000); self._refresh_summary(); return True

    def _invalidate_review(self) -> None:
        """Mark the persisted review as stale after model controls are synchronised."""
        self._review_is_current = False
        self.last_review = None
        self.progress_heading.setText("PROJECT COMPLETENESS")
        self.open_review_report_btn.setEnabled(False)
        if self.workspace:
            self.review_summary_label.setText(
                "Project data has changed since the last review. Save and run the design review again."
            )

    def _render_review_result(self, result: dict[str, Any], *, current: bool) -> None:
        self.last_review = result
        self._review_is_current = current
        self.review_stage_table.setRowCount(0)
        self.validation_table.setRowCount(0)
        for stage in result.get("stages", []):
            stage_checks = stage.get("checks", [])
            counts = {key: sum(item.get("status") == key for item in stage_checks) for key in ("pass", "warning", "blocked", "not_run")}
            row = self.review_stage_table.rowCount()
            self.review_stage_table.insertRow(row)
            values = [
                stage.get("title", stage.get("id", "")),
                stage.get("status", "not_run").upper().replace("_", " "),
                *(str(counts[key]) for key in ("pass", "warning", "blocked", "not_run")),
            ]
            for col, value in enumerate(values):
                self.review_stage_table.setItem(row, col, QTableWidgetItem(str(value)))
            for finding in stage_checks:
                finding_row = self.validation_table.rowCount()
                self.validation_table.insertRow(finding_row)
                detail = str(finding.get("message", ""))
                evidence = finding.get("evidence")
                if evidence not in (None, {}, []):
                    detail += f"\nEvidence: {json.dumps(evidence, ensure_ascii=False, default=str)[:1200]}"
                values = [
                    stage.get("title", ""),
                    finding.get("status", "not_run").upper().replace("_", " "),
                    finding.get("title", finding.get("code", "")),
                    detail,
                    finding.get("action", ""),
                ]
                for col, value in enumerate(values):
                    self.validation_table.setItem(finding_row, col, QTableWidgetItem(str(value)))
        summary = result.get("summary", {})
        blocked = int(summary.get("blocked", 0))
        warnings = int(summary.get("warnings", 0))
        passed = int(summary.get("passed", 0))
        not_run = int(summary.get("not_run", 0))
        total = max(1, passed + warnings + blocked + not_run)
        self.progress_heading.setText("LATEST DESIGN REVIEW")
        self.progress.setValue(int(passed / total * 100))
        self.progress_label.setText(f"{passed} passed · {warnings} warnings · {blocked} blocked · {not_run} not run")
        self.metric_labels["errors"].setText(str(blocked))
        self.open_review_report_btn.setEnabled(bool(result.get("report_path") or result.get("markdown_path")))
        first_blocker = next((item for item in result.get("blocking_findings", []) if item.get("action")), None)
        if first_blocker is None:
            first_blocker = next((item for item in result.get("warnings", []) if item.get("action")), None)
        if first_blocker:
            self.next_action.setText(str(first_blocker.get("action")))
        else:
            self.next_action.setText("Review the evidence, complete any not-run verification steps and approve the engineering assumptions.")
        freshness = "Current" if current else "Saved review (may be stale)"
        self.review_summary_label.setText(
            f"{freshness} · {str(result.get('overall_status', 'unknown')).upper()} · "
            f"{passed} passed · {warnings} warnings · {blocked} blocked · {not_run} not run. "
            f"Solver handoff: {'ready' if result.get('ready_for_solver_handoff') else 'not verified'}."
        )

    def validate_workflow(self) -> None:
        if not self.workspace:
            QMessageBox.information(self, "No project", "Create or open a PEx project first.")
            return
        try:
            self._sync_to_document()
            self.workspace.save()
            result = review_project(self.workspace.root, write_report=True)
        except Exception as exc:
            QMessageBox.critical(self, "Design review failed", f"PEx could not complete the project review:\n\n{exc}")
            return
        self._render_review_result(result, current=True)
        self.statusBar().showMessage(
            f"Design review: {result.get('overall_status', 'unknown').upper()} · evidence report saved",
            10000,
        )
        self.navigate(5)

    def open_latest_review_report(self) -> None:
        path = (self.last_review or {}).get("markdown_path") or (self.last_review or {}).get("report_path")
        if not path or not Path(path).is_file():
            QMessageBox.information(self, "Review report", "Run a design review first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))

    def _refresh_summary(self, findings=None) -> None:
        if not self.workspace: return
        findings = findings or self.workspace.validate(); d = self.workspace.document
        errors = sum(x.severity == "error" for x in findings); warnings = sum(x.severity == "warning" for x in findings)
        self.metric_labels["stages"].setText("8"); self.metric_labels["errors"].setText(str(errors)); self.metric_labels["equipment"].setText(str(len(d["geometry"].get("equipment", [])))); self.metric_labels["regions"].setText(str(len(d.get("regions", []))))
        total = 10; complete = 0
        if d["project"].get("name"): complete += 1
        if d["brief"].get("problem_statement"): complete += 1
        if d["geometry"].get("source_path") or d["geometry"].get("equipment"): complete += 1
        if d.get("regions"): complete += 1
        if d.get("boundaries"): complete += 1
        if d.get("mesh", {}).get("global_size_m", 0) > 0: complete += 1
        if d.get("physics", {}).get("models"): complete += 1
        if str(d.get("solver", {}).get("engine", "")).strip().lower() not in {"", "not selected"}: complete += 1
        if d.get("verification", {}).get("required_checks"): complete += 1
        if d.get("results", {}).get("files"): complete += 1
        if self.last_review is None:
            self.progress_heading.setText("PROJECT COMPLETENESS")
            self.progress.setValue(int(complete / total * 100))
            self.progress_label.setText(f"{complete}/{total} definition elements · {errors} errors · {warnings} warnings")
            self.next_action.setText(findings[0].action if findings else "Review the next workflow stage.")

    def navigate(self, index: int) -> None:
        if index < 0 or index >= self.stack.count(): return
        self.current_page = index; self.stack.setCurrentIndex(index)
        if self.nav.currentRow() != index: self.nav.blockSignals(True); self.nav.setCurrentRow(index); self.nav.blockSignals(False)
        if self.workspace: self._refresh_summary()

    def _profile_changed(self, profile: str) -> None:
        self.profile = profile
        for widget in self.expert_groups: widget.setVisible(profile in ("Advanced", "Expert"))
        self.statusBar().showMessage(f"Workflow guidance: {profile}", 3000)

    def _record_dialog(self, title: str, fields: list[tuple[str, str, Any, list[str] | None]]) -> dict[str, Any] | None:
        dialog = QDialog(self); dialog.setWindowTitle(title); form = QFormLayout(dialog); widgets = {}
        for key, label, default, options in fields:
            if options:
                w = QComboBox(); w.addItems(options); w.setCurrentText(str(default) if default in options else options[0])
            else:
                w = QLineEdit(str(default))
            form.addRow(label, w); widgets[key] = w
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel); buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted: return None
        return {key: (w.currentText() if isinstance(w, QComboBox) else w.text().strip()) for key, w in widgets.items()}

    def _add_equipment(self) -> None:
        data = self._record_dialog("Add equipment", [
            ("name", "Name", "Supply fan 1", None),
            ("equipment_type", "Type", "Fan", ["Fan", "Air handling unit", "Server rack", "Diffuser", "Return grille", "Duct", "Heat exchanger", "Heat source", "Pump", "Valve", "Porous equipment", "Other"]),
            ("quantity", "Quantity", "1", None),
            ("length_m", "Component length (m)", "0", None), ("width_m", "Component width (m)", "0", None), ("height_m", "Component height (m)", "0", None),
            ("power_w", "Power / heat (W)", "0", None), ("airflow_m3_s", "Airflow (m³/s)", "0", None),
            ("pressure_rise_pa", "Fan pressure rise (Pa)", "0", None), ("rotational_speed_rpm", "Rotational speed (rpm)", "0", None),
            ("x_m", "X position (m)", "0", None), ("y_m", "Y position (m)", "0", None), ("z_m", "Z position (m)", "0", None),
        ])
        if data:
            row = self.equipment_table.rowCount(); self.equipment_table.insertRow(row)
            vals = [data[k] for k in ("name", "equipment_type", "quantity", "length_m", "width_m", "height_m", "power_w", "airflow_m3_s", "pressure_rise_pa", "rotational_speed_rpm", "x_m", "y_m", "z_m")]
            for c, value in enumerate(vals): self.equipment_table.setItem(row, c, QTableWidgetItem(value))

    def _add_region(self) -> None:
        data = self._record_dialog("Add physical region", [("name", "Name", "New region", None), ("region_type", "Type", "Fluid", ["Fluid", "Solid", "Porous", "Conjugate interface", "Other"]), ("material", "Material", "Air", None), ("description", "Description", "", None)])
        if data:
            row = self.region_table.rowCount(); self.region_table.insertRow(row)
            for c, key in enumerate(("name", "region_type", "material", "description")): self.region_table.setItem(row, c, QTableWidgetItem(data[key]))

    def _add_boundary(self) -> None:
        region_names = [item_text(self.region_table, r, 0) for r in range(self.region_table.rowCount()) if item_text(self.region_table, r, 0)] or ["Room air"]
        data = self._record_dialog("Add boundary condition", [
            ("name", "Name", "Supply inlet", None), ("region", "Adjacent region", region_names[0], region_names),
            ("boundary_type", "Boundary type", "Inlet", ["Inlet", "Outlet", "Wall", "Symmetry", "Periodic", "Interface", "Opening", "Fan", "Porous jump", "Other"]),
            ("condition", "Physical condition", "Velocity", ["Velocity", "Mass flow", "Static pressure", "Total pressure", "Temperature", "Heat flux", "Adiabatic", "No-slip", "Slip", "Coupled interface", "User defined"]),
            ("value", "Value", "0.5", None), ("units", "Units", "m/s", ["m/s", "kg/s", "Pa", "K", "W/m²", "dimensionless", "N/A"]),
        ])
        if data:
            row = self.boundary_table.rowCount(); self.boundary_table.insertRow(row)
            for c, key in enumerate(("name", "region", "boundary_type", "condition", "value", "units")): self.boundary_table.setItem(row, c, QTableWidgetItem(data[key]))

    @staticmethod
    def _remove_table_rows(table: QTableWidget) -> None:
        for index in sorted({x.row() for x in table.selectionModel().selectedRows()}, reverse=True): table.removeRow(index)

    def _add_data_source(self) -> None:
        file, _ = QFileDialog.getOpenFileName(self, "Add input data source", str(Path.home()), "All files (*)")
        if not file: return
        role, ok = QInputDialog.getItem(self, "Data role", "Select role:", ["Geometry", "Measurements", "Operating data", "Material properties", "Fan curve", "Reference document", "Other"], 0, False)
        if not ok: return
        row = self.data_register.rowCount(); self.data_register.insertRow(row)
        for col, value in enumerate([Path(file).name, role, file, "Attached"]): self.data_register.setItem(row, col, QTableWidgetItem(value))

    def _add_result_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Attach result files", str(Path.home()), "Simulation outputs (*.csv *.json *.vtk *.vtu *.foam *.case *.pvd *.vtp *.xdmf *.h5 *.dat *.log);;All files (*)")
        for file in files:
            p = Path(file); row = self.results_table.rowCount(); self.results_table.insertRow(row)
            kind = p.suffix.lower().lstrip(".") or "file"
            size = p.stat().st_size if p.is_file() else 0
            for col, value in enumerate([p.name, kind.upper(), f"{size / 1024:.1f} KiB", str(p)]): self.results_table.setItem(row, col, QTableWidgetItem(value))

    def _selected_path(self, table: QTableWidget, path_col: int) -> Path | None:
        rows = table.selectionModel().selectedRows()
        if not rows: return None
        value = item_text(table, rows[0].row(), path_col)
        return Path(value) if value else None

    def _open_selected_result(self) -> None:
        path = self._selected_path(self.results_table, 3)
        if not path or not path.exists(): QMessageBox.warning(self, "Missing file", "Select an attached file that exists on disk."); return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def _preview_selected_csv(self) -> None:
        path = self._selected_path(self.results_table, 3)
        if not path or not path.is_file(): QMessageBox.information(self, "Select a result", "Select an attached CSV file first."); return
        if path.suffix.lower() != ".csv": QMessageBox.information(self, "CSV required", "The preview currently supports CSV. Open field datasets in ParaView or another specialist viewer."); return
        try:
            with path.open(newline="", encoding="utf-8-sig") as handle:
                rows = list(csv.reader(handle))[:41]
        except (OSError, UnicodeError, csv.Error) as exc:
            QMessageBox.warning(self, "Cannot preview CSV", str(exc)); return
        self.result_preview.setPlainText("\n".join("\t".join(row) for row in rows))

    def generate_report(self) -> None:
        if not self.workspace: return
        self._sync_to_document(); self.workspace.save(); path = self.workspace.write_report()
        self.report_output.setPlainText(f"Report generated:\n{path}\n\nThe report describes the current project definition and includes validation findings. It is not a solver result report.")

    def export_spec(self) -> None:
        if not self.workspace:
            QMessageBox.information(self, "No project", "Create or open a project first."); return
        self._sync_to_document(); self.workspace.save(); path = self.workspace.export_specification()
        self.report_output.setPlainText(f"Solver-neutral project specification exported:\n{path}\n\nThis specification is not itself a solver input deck. Adapter mapping and verification are still required.")
        self.statusBar().showMessage(f"Exported {path}", 5000)

    def _find_cli(self) -> tuple[str | None, Path | None]:
        repo_root = Path(__file__).resolve().parents[3]
        candidates = [
            repo_root / ".venv" / "bin" / "pex",
            repo_root / ".venv" / "Scripts" / "pex.exe",
            repo_root / ".venv" / "bin" / "pie",  # temporary compatibility alias
            repo_root / ".venv" / "Scripts" / "pie.exe",
        ]
        for candidate in candidates:
            if candidate.is_file(): return str(candidate), repo_root
        found = shutil.which("pex") or shutil.which("pie")
        return (found, Path.cwd()) if found else (None, None)

    def _run_cli(self, args: list[str]) -> None:
        program, cwd = self._find_cli()
        if not program:
            self.cli_output.append("PEx CLI was not found. Expected project-local .venv/bin/pex or a 'pex' executable on PATH.")
            return
        if self.cli_process and self.cli_process.state() != QProcess.ProcessState.NotRunning:
            self.cli_output.append("A diagnostic command is already running."); return
        self.cli_process = QProcess(self); self.cli_process.setWorkingDirectory(str(cwd or Path.cwd()))
        self.cli_process.readyReadStandardOutput.connect(lambda: self.cli_output.append(bytes(self.cli_process.readAllStandardOutput()).decode(errors="replace").rstrip()))
        self.cli_process.readyReadStandardError.connect(lambda: self.cli_output.append(bytes(self.cli_process.readAllStandardError()).decode(errors="replace").rstrip()))
        self.cli_process.finished.connect(lambda code, status: self.cli_output.append(f"\n[process exited: code={code}, status={status}]") )
        self.cli_output.append(f"\n$ {program} {' '.join(args)}\n")
        self.cli_process.start(program, args)

    def _confirm_close_choice(self):
        """Return the user's save/discard/cancel decision when closing a project.

        Kept separate from closeEvent so GUI tests and alternate front ends can
        supply a deterministic decision without opening a blocking modal dialog.
        """
        return QMessageBox.question(
            self, "Save project before exit?",
            "Save the current PEx project before closing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

    def closeEvent(self, event) -> None:
        if self.workspace:
            choice = self._confirm_close_choice()
            if choice == QMessageBox.StandardButton.Cancel:
                event.ignore(); return
            if choice == QMessageBox.StandardButton.Save and not self.save_workspace():
                event.ignore(); return
        event.accept()

    def open_model_studio(self) -> None:
        """Open the shared parametric engineering model for the active project."""
        if not self.workspace:
            QMessageBox.information(self, "No project open", "Create or open a PEx project before opening Engineering Model Studio.")
            return
        try:
            self._sync_to_document()
            self.workspace.save()
            dialog = ModelStudioDialog(self.workspace.root, self.workspace.document, self)
            dialog.exec()
            self.statusBar().showMessage("Engineering Model Studio closed. Save the project workspace separately if its brief or legacy registers changed.", 8000)
        except Exception as exc:
            QMessageBox.critical(self, "Model Studio error", str(exc))

    def show_about(self) -> None:
        QMessageBox.about(self, "About PEx Desktop", "<h2>PEx — Physics/Engineering Computer-Aided</h2><p>Cross-platform engineering simulation workspace.</p><p>This initial desktop release provides structured project definition, workflow guidance, validation, local persistence and report export. Solver-specific generation and execution are enabled only through verified adapters.</p><p>Open-source development build.</p>")
