"""Physics, material-law, coupling and solver-catalogue workbench.

This editor writes the same sidecars used by `pex physics` and `pex solver`.
It does not generate solver dictionaries or execute simulations.
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QFrame, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from pex.model.service import ModelStore
from pex.physics.catalog import (
    PHYSICS_CATALOG, choose_compatible_formulation, get_spec,
    required_roles_for_formulation,
)
from pex.physics.schema import MaterialPropertyLaw, PhysicsCoupling, PhysicsInstance, PhysicsProjectConfig, PhysicsSourceTerm, SolverSelection
from pex.physics.service import (
    PhysicsServiceError, initialise_config, load_config, load_solver_selection,
    save_config, save_solver_selection, validate_physics_project,
)
from pex.solver.registry import ADAPTERS, compatibility_summary, probe_adapter


STYLE = """
QDialog, QWidget { background:#0c111b; color:#e5eaf2; font-family:'Inter','Segoe UI',sans-serif; font-size:13px; }
QGroupBox { border:1px solid #304157; border-radius:7px; margin-top:10px; padding:9px; font-weight:650; }
QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 4px; }
QLineEdit, QComboBox, QPlainTextEdit, QListWidget { background:#101a28; border:1px solid #304157; border-radius:5px; padding:6px; color:#e8eef6; }
QPushButton { background:#1b2b40; border:1px solid #38506a; border-radius:6px; padding:7px 11px; color:#e8eef6; }
QPushButton#Primary { background:#087da4; border-color:#1598c0; color:white; }
QLabel#Title { font-size:21px; font-weight:750; color:#f5f8fc; }
QLabel#Subtle { color:#91a2b7; }
"""


class PhysicsSolverWorkbenchDialog(QDialog):
    """Edit physics instances and screen solver capabilities for one project."""

    def __init__(self, project_root: Path, parent=None):
        super().__init__(parent)
        self.root = Path(project_root).expanduser().resolve()
        self.setWindowTitle("PEx — Physics & Solver Workbench")
        self.resize(1380, 850)
        self.setMinimumSize(1080, 680)
        self.setStyleSheet(STYLE)
        self.model = ModelStore(self.root).load()
        try:
            self.config = load_config(self.root)
        except PhysicsServiceError:
            self.config = initialise_config(self.root)
        self.selection = load_solver_selection(self.root)
        self.current_model_key: str | None = None
        self.current_instance_id: str | None = None
        self._build_ui()
        self._refresh_instances()
        self._refresh_solver_summary()
        if self.catalog_list.count():
            self.catalog_list.setCurrentRow(0)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        header = QVBoxLayout()
        title = QLabel("Physics & Solver Workbench")
        title.setObjectName("Title")
        subtitle = QLabel("Governing equations · material laws · multiphysics relationships · solver capability screening")
        subtitle.setObjectName("Subtle")
        header.addWidget(title); header.addWidget(subtitle)
        outer.addLayout(header)

        top = QHBoxLayout()
        top.addWidget(QLabel("Guidance profile"))
        self.profile = QComboBox(); self.profile.addItems(["basic", "advanced", "expert"])
        self.profile.setCurrentText(self.config.profile)
        self.profile.currentTextChanged.connect(self._apply_profile_visibility)
        top.addWidget(self.profile)
        self.profile_hint = QLabel("Guided defaults with detailed controls available as needed.")
        self.profile_hint.setObjectName("Subtle")
        top.addWidget(self.profile_hint)
        top.addStretch(1)
        self.status_label = QLabel("Project physics configuration")
        self.status_label.setObjectName("Subtle")
        top.addWidget(self.status_label)
        outer.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget(); lv = QVBoxLayout(left)
        catalog_box = QGroupBox("Equation catalogue")
        cb = QVBoxLayout(catalog_box)
        self.catalog_list = QListWidget()
        for key, spec in PHYSICS_CATALOG.items():
            item = QListWidgetItem(f"{spec.title}\n{key}")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.catalog_list.addItem(item)
        self.catalog_list.currentItemChanged.connect(self._catalog_selected)
        cb.addWidget(self.catalog_list)
        lv.addWidget(catalog_box, 1)

        instances_box = QGroupBox("Configured instances")
        ib = QVBoxLayout(instances_box)
        self.instances_list = QListWidget()
        self.instances_list.currentItemChanged.connect(self._instance_selected)
        ib.addWidget(self.instances_list)
        row = QHBoxLayout()
        add = QPushButton("Add / update selected"); add.clicked.connect(self._apply_instance)
        remove = QPushButton("Remove"); remove.clicked.connect(self._remove_instance)
        row.addWidget(add); row.addWidget(remove)
        ib.addLayout(row)
        lv.addWidget(instances_box, 1)
        split.addWidget(left)

        middle = QWidget(); mv = QVBoxLayout(middle)
        spec_box = QGroupBox("Physics definition")
        sf = QFormLayout(spec_box)
        self.model_title = QLabel("Select a physics system")
        self.model_title.setWordWrap(True)
        sf.addRow("Selected system", self.model_title)
        self.model_summary = QLabel(""); self.model_summary.setWordWrap(True); self.model_summary.setObjectName("Subtle")
        sf.addRow("Description", self.model_summary)
        self.equations = QPlainTextEdit(); self.equations.setReadOnly(True); self.equations.setMinimumHeight(155)
        sf.addRow("Governing equations", self.equations)
        self.enabled = QCheckBox("Enable this physics instance")
        self.enabled.setChecked(True)
        sf.addRow("Activation", self.enabled)
        self.formulation = QComboBox()
        self.formulation.currentTextChanged.connect(self._refresh_current_spec_material_laws)
        sf.addRow("Formulation", self.formulation)
        self.region_ids = QLineEdit(); self.region_ids.setPlaceholderText("Comma-separated physical region IDs")
        sf.addRow("Region IDs", self.region_ids)
        self.assumptions = QPlainTextEdit(); self.assumptions.setPlaceholderText("One assumption per line; record model validity and simplifications.")
        self.assumptions.setMaximumHeight(105)
        sf.addRow("Assumptions", self.assumptions)
        mv.addWidget(spec_box)

        self.couplings_box = QGroupBox("Coupling graph — advanced / expert")
        cv = QVBoxLayout(self.couplings_box)
        cv.addWidget(QLabel("JSON list of coupling edges. The schema validates participants, fields, scheme and mapping options."))
        self.couplings_editor = QPlainTextEdit()
        self.couplings_editor.setMaximumHeight(155)
        cv.addWidget(self.couplings_editor)
        mv.addWidget(self.couplings_box)

        self.material_box = QGroupBox("Temperature-dependent material laws — advanced / expert")
        ml = QVBoxLayout(self.material_box)
        ml.addWidget(QLabel("JSON list of constant, linear, polynomial or tabulated material-property laws. Coefficients and units are stored; expressions are not executed."))
        self.material_laws_editor = QPlainTextEdit()
        self.material_laws_editor.setMaximumHeight(115)
        ml.addWidget(self.material_laws_editor)
        mv.addWidget(self.material_box)

        self.source_box = QGroupBox("Source terms and expert model parameters")
        sl = QVBoxLayout(self.source_box)
        sl.addWidget(QLabel("Solver-neutral JSON metadata only. Every source must later be mapped, dimension-checked and sign-convention reviewed by an adapter."))
        self.source_terms_editor = QPlainTextEdit()
        self.source_terms_editor.setMaximumHeight(100)
        sl.addWidget(self.source_terms_editor)
        mv.addWidget(self.source_box)
        mv.addStretch(1)
        # The stacked group boxes need more height than many screens offer; scroll
        # instead of letting the form rows collapse on top of each other.
        middle_scroll = QScrollArea(); middle_scroll.setWidgetResizable(True)
        middle_scroll.setFrameShape(QFrame.Shape.NoFrame); middle_scroll.setWidget(middle)
        split.addWidget(middle_scroll)

        right = QWidget(); rv = QVBoxLayout(right)
        solver_box = QGroupBox("Solver adapter selection")
        form = QFormLayout(solver_box)
        self.solver_combo = QComboBox()
        for key, profile in ADAPTERS.items():
            self.solver_combo.addItem(f"{profile.display_name} — {key}", key)
        index = self.solver_combo.findData(self.selection.adapter_id)
        if index >= 0:
            self.solver_combo.setCurrentIndex(index)
        self.solver_combo.currentIndexChanged.connect(self._refresh_solver_summary)
        form.addRow("Adapter", self.solver_combo)
        self.solver_summary = QPlainTextEdit(); self.solver_summary.setReadOnly(True); self.solver_summary.setMinimumHeight(235)
        rv.addWidget(solver_box)
        rv.addWidget(self.solver_summary, 1)
        probe_button = QPushButton("Probe local solver executables")
        probe_button.clicked.connect(self._probe_selected)
        rv.addWidget(probe_button)
        split.addWidget(right)
        split.setSizes([280, 620, 420])
        outer.addWidget(split, 1)

        bottom = QHBoxLayout()
        self.findings = QPlainTextEdit(); self.findings.setReadOnly(True); self.findings.setMaximumHeight(130)
        bottom.addWidget(self.findings, 1)
        action_col = QVBoxLayout()
        validate = QPushButton("Validate physics && solver"); validate.clicked.connect(self._validate)
        save = QPushButton("Save configuration"); save.setObjectName("Primary"); save.clicked.connect(self._save)
        for button in (validate, save):
            action_col.addWidget(button)
        bottom.addLayout(action_col)
        outer.addLayout(bottom)
        footer = QLabel(f"Project: {self.root}  |  Solver input generation is disabled until a canonical adapter mapping passes review.")
        footer.setObjectName("Subtle")
        outer.addWidget(footer)
        # Apply the saved guidance profile now: the signal is connected after the
        # initial setCurrentText, so basic mode previously showed every expert box.
        self._apply_profile_visibility(self.profile.currentText())

    def _apply_profile_visibility(self, profile: str) -> None:
        """Progressively reveal coupling/material/source controls by user level."""
        profile = (profile or "basic").lower()
        self.couplings_box.setVisible(profile in {"advanced", "expert"})
        self.material_box.setVisible(profile in {"advanced", "expert"})
        self.source_box.setVisible(profile == "expert")
        hints = {
            "basic": "Guided setup: choose a physics model, compatible regions and recommended formulation.",
            "advanced": "Advanced setup: expose material-property laws and multiphysics coupling controls.",
            "expert": "Expert setup: also expose explicit source-term metadata and solver-neutral model details.",
        }
        self.profile_hint.setText(hints.get(profile, hints["basic"]))

    def _refresh_instances(self) -> None:
        self.instances_list.blockSignals(True)
        self.instances_list.clear()
        for instance in self.config.instances:
            state = "ON" if instance.enabled else "OFF"
            item = QListWidgetItem(f"{state} · {instance.name} [{instance.model_key}]")
            item.setData(Qt.ItemDataRole.UserRole, instance.id)
            self.instances_list.addItem(item)
        self.instances_list.blockSignals(False)
        self.couplings_editor.setPlainText(json.dumps([x.model_dump(mode="json") for x in self.config.couplings], indent=2))
        self.material_laws_editor.setPlainText(json.dumps([x.model_dump(mode="json") for x in self.config.material_laws], indent=2))
        self.source_terms_editor.setPlainText(json.dumps([x.model_dump(mode="json") for x in self.config.source_terms], indent=2))

    def _catalog_selected(self, current, previous=None) -> None:
        if current is None:
            return
        self.current_model_key = current.data(Qt.ItemDataRole.UserRole)
        self.current_instance_id = None
        self._load_spec(self.current_model_key, None)

    def _instance_selected(self, current, previous=None) -> None:
        if current is None:
            return
        instance_id = current.data(Qt.ItemDataRole.UserRole)
        instance = next((x for x in self.config.instances if x.id == instance_id), None)
        if instance is None:
            return
        self.current_model_key = instance.model_key
        self.current_instance_id = instance.id
        row = next((i for i in range(self.catalog_list.count()) if self.catalog_list.item(i).data(Qt.ItemDataRole.UserRole) == instance.model_key), -1)
        if row >= 0:
            self.catalog_list.blockSignals(True); self.catalog_list.setCurrentRow(row); self.catalog_list.blockSignals(False)
        self._load_spec(instance.model_key, instance)

    def _load_spec(self, key: str, instance: PhysicsInstance | None) -> None:
        spec = get_spec(key)
        self.model_title.setText(f"{spec.title} ({spec.key})")
        self.equations.setPlainText(
            "\n".join(f"{name}\n{equation}" for name, equation in spec.equations)
            + "\n\nAssumptions:\n• " + "\n• ".join(spec.assumptions)
            + "\n\nBenchmark suggestions:\n• " + "\n• ".join(spec.benchmark_suggestions)
        )

        available_roles = {
            str(getattr(region.role, "value", region.role))
            for region in self.model.regions
        }
        guided_formulation = choose_compatible_formulation(key, available_roles)
        selected_formulation = (
            instance.formulation
            if instance and instance.formulation in spec.formulations
            else guided_formulation
        )
        self.formulation.blockSignals(True)
        self.formulation.clear()
        self.formulation.addItems(list(spec.formulations))
        self.formulation.setCurrentText(selected_formulation)
        self.formulation.blockSignals(False)
        self.enabled.setChecked(instance.enabled if instance else True)

        if instance:
            self.region_ids.setText(",".join(instance.region_ids))
            self.assumptions.setPlainText("\n".join(instance.assumptions))
        else:
            required_roles = set(required_roles_for_formulation(key, selected_formulation))
            compatible = [
                region.id for region in self.model.regions
                if str(getattr(region.role, "value", region.role)) in required_roles
            ]
            self.region_ids.setText(",".join(compatible))
            self.assumptions.setPlainText("\n".join(spec.assumptions[:1]))
        self._refresh_current_spec_material_laws()

    def _refresh_current_spec_material_laws(self, _formulation: str = "") -> None:
        if not self.current_model_key:
            return
        spec = get_spec(self.current_model_key)
        formulation = self.formulation.currentText()
        required_roles = required_roles_for_formulation(spec.key, formulation)
        if not self.current_instance_id:
            compatible_regions = [
                region.id for region in self.model.regions
                if str(getattr(region.role, "value", region.role)) in set(required_roles)
            ]
            self.region_ids.setText(",".join(compatible_regions))
        required_laws = (spec.required_material_laws_by_formulation or {}).get(
            formulation, ()
        )
        law_text = (
            ", ".join(required_laws)
            if required_laws else "No formulation-specific law declared"
        )
        self.model_summary.setText(
            spec.summary
            + "\nRequired region roles for this formulation: "
            + (", ".join(required_roles) or "none declared")
            + "\nRequired base material properties: "
            + (", ".join(spec.required_material_properties) or "none declared")
            + "\nRequired formulation material laws: " + law_text
        )

    def _apply_instance(self) -> None:
        if not self.current_model_key:
            QMessageBox.information(self, "Select physics", "Choose a physics system from the catalogue first.")
            return
        regions = [x.strip() for x in self.region_ids.text().split(",") if x.strip()]
        try:
            spec = get_spec(self.current_model_key)
            updated = PhysicsInstance(
                id=self.current_instance_id or str(uuid4()),
                model_key=self.current_model_key,
                name=spec.title,
                enabled=self.enabled.isChecked(),
                formulation=self.formulation.currentText(),
                region_ids=regions,
                assumptions=[x.strip() for x in self.assumptions.toPlainText().splitlines() if x.strip()],
            )
            if self.current_instance_id:
                self.config.instances = [updated if x.id == self.current_instance_id else x for x in self.config.instances]
            else:
                self.config.instances.append(updated)
                self.current_instance_id = updated.id
            self.config = PhysicsProjectConfig.model_validate(self.config.model_dump())
            self._refresh_instances()
            self.status_label.setText(f"Updated {updated.name}; save to persist.")
        except Exception as exc:
            QMessageBox.warning(self, "Invalid physics definition", str(exc))

    def _remove_instance(self) -> None:
        if not self.current_instance_id:
            QMessageBox.information(self, "Select instance", "Select a configured physics instance first.")
            return
        removed = self.current_instance_id
        self.config.instances = [x for x in self.config.instances if x.id != removed]
        self.config.couplings = [x for x in self.config.couplings if x.source_instance_id != removed and x.target_instance_id != removed]
        self.config.source_terms = [x for x in self.config.source_terms if x.physics_instance_id != removed]
        self.current_instance_id = None
        self._refresh_instances()
        self.status_label.setText("Instance and dependent coupling edges removed in memory; save to persist.")

    def _refresh_solver_summary(self, *_args) -> None:
        adapter_id = self.solver_combo.currentData()
        keys = sorted({x.model_key for x in self.config.instances if x.enabled})
        try:
            profile = ADAPTERS[adapter_id]
            compatibility = compatibility_summary(adapter_id, keys)
            text = [
                profile.display_name,
                f"Version family: {profile.version_family}",
                f"PEx integration: {profile.integration_status}",
                "Native capability candidates: " + (", ".join(compatibility["native_capability_candidates"]) or "none"),
                "Not declared natively: " + (", ".join(compatibility["not_declared_natively"]) or "none"),
                "PEx canonical mappings missing: " + (", ".join(compatibility["canonical_physics_not_mapped_by_pie"]) or "none"),
                "",
                "IMPORTANT LIMITS",
                *["• " + x for x in profile.important_limits],
                "",
                "This catalogue screening does not create solver input or certify compatibility.",
            ]
            self.solver_summary.setPlainText("\n".join(text))
        except Exception as exc:
            self.solver_summary.setPlainText(str(exc))

    def _probe_selected(self) -> None:
        adapter_id = self.solver_combo.currentData()
        result = probe_adapter(adapter_id)
        lines = [f"{result['display_name']} — executable probe"]
        for item in result["executables"]:
            lines.append(f"{'FOUND' if item['available'] else 'NOT FOUND'}: {item['command']} {item['path'] or ''}")
        lines.append("Probe scope: executable discovery only; no solver is launched.")
        self.findings.setPlainText("\n".join(lines))

    def _read_json_list(self, editor: QPlainTextEdit, label: str) -> list[dict[str, Any]]:
        try:
            raw = json.loads(editor.toPlainText() or "[]")
            if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
                raise ValueError(f"{label} editor must contain a JSON list of objects.")
            return raw
        except Exception as exc:
            raise ValueError(f"Invalid {label} JSON: {exc}") from exc

    def _save(self) -> bool:
        try:
            self.config.profile = self.profile.currentText()
            self.config.couplings = [PhysicsCoupling.model_validate(x) for x in self._read_json_list(self.couplings_editor, "coupling")]
            self.config.material_laws = [MaterialPropertyLaw.model_validate(x) for x in self._read_json_list(self.material_laws_editor, "material law")]
            self.config.source_terms = [PhysicsSourceTerm.model_validate(x) for x in self._read_json_list(self.source_terms_editor, "source-term")]
            self.config = PhysicsProjectConfig.model_validate(self.config.model_dump())
            self.selection.adapter_id = self.solver_combo.currentData()
            save_config(self.root, self.config)
            save_solver_selection(self.root, self.selection)
            self._refresh_instances()
            self._refresh_solver_summary()
            self.status_label.setText("Saved physics-config.json and adapter-selection.json.")
            return True
        except Exception as exc:
            QMessageBox.warning(self, "Save failed", str(exc))
            return False

    def _validate(self) -> None:
        try:
            if not self._save():
                return
            report = validate_physics_project(self.root, self.config)
            lines = [
                f"Status: {report['solver_handoff_status']}",
                f"Errors: {report['summary']['blocking_errors']} | Warnings: {report['summary']['warnings']} | Info: {report['summary']['information']}",
                f"Solver input generated: {report['solver_input_generated']}",
            ]
            for item in report["findings"]:
                lines.append(f"\n{item['severity'].upper()} [{item['code']}] {item['message']}\n  Action: {item['action']}")
            self.findings.setPlainText("\n".join(lines))
        except Exception as exc:
            QMessageBox.warning(self, "Validation failed", str(exc))
