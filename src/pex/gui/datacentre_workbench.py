"""Guided Data Centre workbench backed by PEx's shared CLI workflow.

The GUI is deliberately a thin orchestration surface: stage checks and solver
execution remain in the shared project services used by the CLI.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)


STAGES = [
    ("project", "Project & source integrity", "Import registration, source hashes and read-only provenance."),
    ("resources", "Storage & compute resources", "Disk headroom and isolated working-copy capacity."),
    ("geometry", "Geometry, zones & boundaries", "Six rack zones, named supply/return patches and geometry evidence."),
    ("physics", "Physics & thermophysical model", "Rack heat, porous resistance, coordinate frame, gravity and initial fields."),
    ("mesh", "Mesh quality & topology", "Existing polyMesh integrity, cell zones, boundary patches and checkMesh."),
    ("solver", "Solver & numerical readiness", "Native dictionaries, field mapping, solver executable and preflight."),
    ("execution", "Execution & monitoring", "Managed run state, time advancement, exit status and solver log."),
    ("results", "Results & engineering verification", "Completion evidence, six rack metrics and conservation indicators."),
    ("delivery", "Visualisation & reporting", "ParaView outputs and reproducible engineering report."),
]


class DataCentreWorkflowDialog(QDialog):
    """Project review, staged execution and evidence inspection."""

    def __init__(self, project_root: str | Path, parent=None):
        super().__init__(parent)
        self.project_root = Path(project_root).expanduser().resolve()
        self.app_root = Path(__file__).resolve().parents[3]
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(self.app_root))
        self.process.readyReadStandardOutput.connect(self._read_stdout)
        self.process.readyReadStandardError.connect(self._read_stderr)
        self.process.finished.connect(self._finished)
        self._active_mode: str | None = None
        self._started_epoch = 0.0
        self._active_run_dir: Path | None = None
        self._solver_log_offset = 0
        self._last_status_fingerprint: str | None = None
        self.monitor_timer = QTimer(self)
        self.monitor_timer.setInterval(900)
        self.monitor_timer.timeout.connect(self._poll_run)

        self.setWindowTitle("PEx Example | Data Centre ventilation workflow")
        self.resize(1040, 800)
        root = QVBoxLayout(self)
        root.setSpacing(12)

        header = QVBoxLayout()
        title = QLabel("Example project · Data Centre v6 ventilation")
        title.setStyleSheet("font-size:23px;font-weight:750;padding:2px")
        subtitle = QLabel("This reference template demonstrates how PEx connects project review, CFD readiness, isolated solver execution, engineering verification and reporting. The PEx stages and review framework are discipline-neutral; only these detailed checks are Data Centre / OpenFOAM specific. The registered source case remains read-only.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color:#94a3b8")
        path = QLabel(f"Project: {self.project_root}")
        path.setWordWrap(True)
        path.setStyleSheet("color:#64748b;font-size:11px")
        header.addWidget(title)
        header.addWidget(subtitle)
        header.addWidget(path)
        root.addLayout(header)

        self.project_valid = (self.project_root / "import" / "import-manifest.json").is_file()
        self.status_label = QLabel(
            "Ready for design review." if self.project_valid
            else "This folder is not an imported Data Centre project. Import the source case through Project Manager first."
        )
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("padding:9px;border-radius:6px;background:#172333;color:#dbeafe")
        root.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("No review completed")
        root.addWidget(self.progress)

        stage_box = QGroupBox("Stage gates")
        stage_layout = QVBoxLayout(stage_box)
        self.stage_table = QTableWidget(len(STAGES), 3)
        self.stage_table.setHorizontalHeaderLabels(["Engineering stage", "Status", "What PEx checks"])
        self.stage_table.verticalHeader().setVisible(False)
        self.stage_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.stage_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.stage_table.setAlternatingRowColors(True)
        self.stage_table.horizontalHeader().setStretchLastSection(True)
        self.stage_table.setColumnWidth(0, 250)
        self.stage_table.setColumnWidth(1, 115)
        self.stage_table.setMinimumHeight(300)
        for row, (_, name, description) in enumerate(STAGES):
            self.stage_table.setItem(row, 0, QTableWidgetItem(name))
            self.stage_table.setItem(row, 1, QTableWidgetItem("NOT REVIEWED"))
            self.stage_table.setItem(row, 2, QTableWidgetItem(description))
        stage_layout.addWidget(self.stage_table)
        root.addWidget(stage_box, 1)

        actions = QHBoxLayout()
        self.review_button = QPushButton("Review project")
        self.review_button.clicked.connect(self._start_review)
        self.run_button = QPushButton("Run verified workflow")
        self.run_button.setObjectName("Primary")
        self.run_button.setToolTip("Runs project checks, preparation, checkMesh, solver preflight, OpenFOAM, results and report. Solver execution starts only after all blocking gates pass.")
        self.run_button.clicked.connect(self._start_pipeline)
        self.report_button = QPushButton("Open latest report")
        self.report_button.clicked.connect(self.open_latest_report)
        self.view_button = QPushButton("Open ParaView")
        self.view_button.clicked.connect(self.open_latest_visualisation)
        self.cancel_button = QPushButton("Stop solver")
        self.cancel_button.clicked.connect(self.request_solver_stop)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        for button in (self.review_button, self.run_button, self.report_button, self.view_button, self.cancel_button, self.close_button):
            actions.addWidget(button)
        root.addLayout(actions)

        self.advanced = QGroupBox("Advanced run options")
        self.advanced.setCheckable(True)
        self.advanced.setChecked(False)
        self.advanced.toggled.connect(self._toggle_advanced)
        advanced_form = QFormLayout(self.advanced)
        self.end_time = QDoubleSpinBox()
        self.end_time.setRange(0.001, 1_000_000.0)
        self.end_time.setDecimals(3)
        self.end_time.setSingleStep(1.0)
        self.end_time.setValue(8.0)
        self.end_time.setSuffix(" s")
        advanced_form.addRow("Target end time", self.end_time)
        self.reserve = QDoubleSpinBox()
        self.reserve.setRange(0.0, 100_000.0)
        self.reserve.setDecimals(1)
        self.reserve.setValue(4.0)
        self.reserve.setSuffix(" GiB free reserve")
        advanced_form.addRow("Disk reserve", self.reserve)
        self.render_visualisation = QCheckBox("Render standard field views after successful execution")
        self.render_visualisation.setChecked(True)
        advanced_form.addRow("Visualisation", self.render_visualisation)
        self.open_visualisation = QCheckBox("Open ParaView automatically after rendering")
        advanced_form.addRow("Launch viewer", self.open_visualisation)
        self.override_gravity = QCheckBox("Override gravity in the isolated run copy")
        advanced_form.addRow("Gravity override", self.override_gravity)
        self.gravity_vector = QLineEdit("0 -9.81 0")
        self.gravity_vector.setEnabled(False)
        self.override_gravity.toggled.connect(self.gravity_vector.setEnabled)
        advanced_form.addRow("OpenFOAM gravity vector", self.gravity_vector)
        self.allow_baseline = QCheckBox("Permit a diagnostic baseline only if rack physics models are unavailable")
        self.allow_baseline.setChecked(False)
        advanced_form.addRow("Diagnostic override", self.allow_baseline)
        self.advanced.setVisible(False)
        root.addWidget(self.advanced)
        self.advanced_toggle = QPushButton("Show advanced options")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self._set_advanced_from_button)
        self.advanced_toggle.toggled.connect(lambda checked: self.advanced_toggle.setText("Hide advanced options" if checked else "Show advanced options"))
        root.addWidget(self.advanced_toggle)

        log_box = QGroupBox("Workflow log")
        log_layout = QVBoxLayout(log_box)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(110)
        self.log.setPlaceholderText("Stage results, readiness findings and solver progress appear here.")
        log_layout.addWidget(self.log)
        root.addWidget(log_box)

        self.review_button.setEnabled(self.project_valid)
        self.run_button.setEnabled(self.project_valid)
        self._set_all_stages("NOT REVIEWED")

    def _toggle_advanced(self, checked: bool) -> None:
        self.advanced.setVisible(checked)
        self.advanced_toggle.blockSignals(True)
        self.advanced_toggle.setChecked(checked)
        self.advanced_toggle.blockSignals(False)
        self.advanced_toggle.setText("Hide advanced options" if checked else "Show advanced options")

    def _set_advanced_from_button(self, checked: bool) -> None:
        self.advanced.blockSignals(True)
        self.advanced.setChecked(checked)
        self.advanced.blockSignals(False)
        self.advanced.setVisible(checked)

    def _set_all_stages(self, status: str) -> None:
        for row in range(self.stage_table.rowCount()):
            self.stage_table.item(row, 1).setText(status)

    def _append(self, text: str) -> None:
        if text:
            self.log.moveCursor(self.log.textCursor().MoveOperation.End)
            self.log.insertPlainText(text)
            self.log.ensureCursorVisible()

    def _read_stdout(self) -> None:
        self._append(bytes(self.process.readAllStandardOutput()).decode(errors="replace"))

    def _read_stderr(self) -> None:
        self._append(bytes(self.process.readAllStandardError()).decode(errors="replace"))

    def _start_review(self) -> None:
        args = ["-m", "pex.cli.main", "datacentre", "review", str(self.project_root), "--reserve-gib", str(self.reserve.value())]
        if self.allow_baseline.isChecked():
            args.append("--allow-unmodelled-rack-physics")
        self._start_process("review", args, "Reviewing project inputs and engineering assumptions…")

    def _start_pipeline(self) -> None:
        args = [
            "-m", "pex.cli.main", "datacentre", "pipeline", str(self.project_root),
            "--end-time", str(self.end_time.value()), "--reserve-gib", str(self.reserve.value()),
        ]
        args.append("--render-visualisation" if self.render_visualisation.isChecked() else "--no-render-visualisation")
        if self.override_gravity.isChecked():
            args.extend(["--gravity-vector", self.gravity_vector.text().strip()])
        if self.allow_baseline.isChecked():
            args.append("--allow-unmodelled-rack-physics")
        if self.open_visualisation.isChecked():
            args.append("--open-visualisation")
        self._start_process("pipeline", args, "Running staged design checks; the solver remains gated until readiness passes…")

    def _start_process(self, mode: str, args: list[str], message: str) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self._active_mode = mode
        self._started_epoch = time.time()
        self._active_run_dir = None
        self._solver_log_offset = 0
        self._last_status_fingerprint = None
        self.progress.setValue(0)
        self.progress.setFormat("Reviewing project" if mode == "review" else "Preparing verified workflow")
        self.status_label.setText(message)
        self.log.clear()
        self._append(f"PEx command: {sys.executable} {' '.join(args)}\n\n")
        self.review_button.setEnabled(False)
        self.run_button.setEnabled(False)
        self.monitor_timer.start()
        self.process.start(sys.executable, args)
        if not self.process.waitForStarted(5000):
            self.monitor_timer.stop()
            self.review_button.setEnabled(self.project_valid)
            self.run_button.setEnabled(self.project_valid)
            QMessageBox.critical(self, "Cannot start PEx workflow", self.process.errorString())

    def _finished(self, exit_code: int, exit_status) -> None:
        self._read_stdout()
        self._read_stderr()
        self.monitor_timer.stop()
        self.review_button.setEnabled(self.project_valid)
        self.run_button.setEnabled(self.project_valid)
        self._load_design_review()
        if exit_code == 0:
            self.status_label.setText("Workflow completed. Review the stage evidence and engineering report before accepting design conclusions.")
        elif exit_code == 2:
            self.status_label.setText("Workflow stopped at a readiness gate. Resolve the blocking findings shown in the stage review.")
        else:
            self.status_label.setText(f"PEx process ended with exit code {exit_code}. Inspect the log and run status for the failure detail.")

    def _review_path(self) -> Path:
        return self.project_root / "reports" / "design-review" / "latest.json"

    def _load_design_review(self) -> None:
        path = self._review_path()
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        by_id = {stage.get("id"): stage for stage in data.get("stages", [])}
        passed = warnings = blocked = not_run = 0
        for row, (stage_id, _, _) in enumerate(STAGES):
            stage = by_id.get(stage_id, {})
            state = str(stage.get("status", "not_run")).replace("_", " ").upper()
            self.stage_table.item(row, 1).setText(state)
            messages = [check.get("message", "") for check in stage.get("checks", [])]
            self.stage_table.item(row, 2).setToolTip("\n".join(messages))
            passed += sum(check.get("status") == "pass" for check in stage.get("checks", []))
            warnings += sum(check.get("status") == "warning" for check in stage.get("checks", []))
            blocked += sum(check.get("status") == "blocked" for check in stage.get("checks", []))
            not_run += sum(check.get("status") == "not_run" for check in stage.get("checks", []))
        denominator = max(1, passed + warnings + blocked + not_run)
        self.progress.setValue(int((passed + warnings) / denominator * 100))
        self.progress.setFormat(f"{data.get('overall_status', 'unknown').upper()} · {passed} passed · {warnings} warnings · {blocked} blocked · {not_run} not run")
        self._append(f"\nDesign review: {data.get('overall_status', 'unknown')}\n")
        for item in data.get("blocking_findings", []):
            self._append(f"BLOCKER — {item.get('title')}: {item.get('message')}\n")
        for item in data.get("warnings", []):
            self._append(f"REVIEW — {item.get('title')}: {item.get('message')}\n")

    def _poll_run(self) -> None:
        if self._active_mode != "pipeline":
            return
        if self._active_run_dir is None:
            root = self.project_root / "runs" / "openfoam"
            if root.is_dir():
                candidates = [p for p in root.iterdir() if p.is_dir() and (p / "run.json").is_file() and p.stat().st_mtime >= self._started_epoch - 2]
                if candidates:
                    self._active_run_dir = max(candidates, key=lambda p: p.stat().st_mtime)
        run = self._active_run_dir
        if run is None:
            return
        status_path = run / "status.json"
        if status_path.is_file():
            try:
                status = json.loads(status_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                status = {}
            fingerprint = json.dumps(status, sort_keys=True)
            if fingerprint != self._last_status_fingerprint:
                self._last_status_fingerprint = fingerprint
                progress = status.get("progress_percent")
                if isinstance(progress, (int, float)):
                    self.progress.setValue(max(0, min(100, int(progress))))
                state = str(status.get("state", ""))
                detail = status.get("message") or state
                if detail:
                    self.status_label.setText(str(detail))
                self._update_live_stage(state)
        log_path = run / "logs" / "foamRun.log"
        if log_path.is_file():
            try:
                with log_path.open("rb") as handle:
                    handle.seek(self._solver_log_offset)
                    chunk = handle.read()
                    self._solver_log_offset = handle.tell()
                if chunk:
                    self._append(chunk.decode("utf-8", errors="replace"))
                    matches = re.findall(rb"(?m)^\s*Time\s*=\s*([-+0-9.eE]+)", chunk)
                    if matches:
                        self.progress.setFormat(f"OpenFOAM time {matches[-1].decode(errors='replace')} s · solver running")
            except OSError:
                pass

    def _update_live_stage(self, state: str) -> None:
        mapping = {
            "prepared": ("mesh", "IN PROGRESS"),
            "mesh_audited": ("solver", "READY"),
            "solver_ready": ("execution", "READY"),
            "running": ("execution", "RUNNING"),
            "completed": ("results", "IN PROGRESS"),
            "blocked_mesh": ("mesh", "BLOCKED"),
            "blocked_solver_preflight": ("solver", "BLOCKED"),
            "failed": ("execution", "FAILED"),
            "cancelled": ("execution", "CANCELLED"),
        }
        if state not in mapping:
            return
        stage_id, label = mapping[state]
        for row, (candidate, _, _) in enumerate(STAGES):
            if candidate == stage_id:
                self.stage_table.item(row, 1).setText(label)
                break

    def _latest_run(self) -> Path | None:
        if self._active_run_dir and (self._active_run_dir / "run.json").is_file():
            return self._active_run_dir
        root = self.project_root / "runs" / "openfoam"
        candidates = [p for p in root.iterdir() if p.is_dir() and (p / "run.json").is_file()] if root.is_dir() else []
        return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None

    def open_latest_report(self) -> None:
        reports = self.project_root / "reports" / "datacentre"
        candidates = list(reports.glob("*/index.html")) if reports.is_dir() else []
        if candidates:
            target = max(candidates, key=lambda p: p.stat().st_mtime)
        else:
            target = self._review_path()
        if not target.is_file():
            QMessageBox.information(self, "No report yet", "Run Review project or the verified workflow first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def open_latest_visualisation(self) -> None:
        run = self._latest_run()
        if run is None:
            QMessageBox.information(self, "No run yet", "Prepare a PEx-managed run first.")
            return
        try:
            from pex.projects.datacentre_workflow import launch_visualisation
            result = launch_visualisation(run)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot open ParaView", str(exc))
            return
        if result.get("launched"):
            self._append(f"\nParaView launched (PID {result.get('pid')}).\n")
        else:
            QMessageBox.information(self, "ParaView unavailable", result.get("message", "ParaView could not be opened."))

    def request_solver_stop(self) -> None:
        run = self._latest_run()
        if run is None:
            QMessageBox.information(self, "No active run", "No PEx-managed run was found.")
            return
        try:
            manifest = json.loads((run / "run.json").read_text(encoding="utf-8"))
            if manifest.get("state") != "running":
                QMessageBox.information(self, "No active run", f"Latest run state: {manifest.get('state')}.")
                return
            from pex.projects.datacentre_workflow import cancel_run
            result = cancel_run(run)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot stop solver", str(exc))
            return
        self._append(f"\nGraceful stop requested for run {result['run_id']} (PID {result['pid']}).\n")
        self.status_label.setText("Graceful solver interruption requested. PEx will retain logs and partial results.")
