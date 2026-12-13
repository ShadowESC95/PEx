import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QMessageBox


def test_main_window_uses_eight_shared_workflow_stages():
    app = QApplication.instance() or QApplication([])
    from pex.gui.main_window import MainWindow

    window = MainWindow()
    try:
        assert window.nav.count() == 8
        assert window.stack.count() == 8
        assert window.review_stage_table.columnCount() == 6
        assert window.validation_table.columnCount() == 5
        assert window.open_review_report_btn.isEnabled() is False
        assert [window.nav.item(i).data(256) for i in range(8)] == [
            "Define", "Model", "Physics", "Mesh", "Solve", "Verify", "Explore", "Deliver"
        ]
    finally:
        window.close()
        app.processEvents()


def test_gui_review_uses_shared_stage_engine_and_marks_review_stale_after_edits(tmp_path, monkeypatch):
    from pex.gui.main_window import MainWindow
    from pex.gui.workspace import ProjectWorkspace

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    # Closing a project normally opens a modal Save/Discard/Cancel prompt.
    # Offscreen pytest has no human to answer it, so make this test deterministic.
    monkeypatch.setattr(window, "_confirm_close_choice", lambda: QMessageBox.StandardButton.Discard)
    try:
        workspace = ProjectWorkspace.create(tmp_path / "gui-review-project", "GUI review project")
        window._set_workspace(workspace)
        window.validate_workflow()
        assert window.last_review is not None
        assert window._review_is_current is True
        assert window.review_stage_table.rowCount() == 8
        assert window.validation_table.rowCount() > 0
        assert window.open_review_report_btn.isEnabled() is True

        window._invalidate_review()
        assert window.last_review is None
        assert window.open_review_report_btn.isEnabled() is False
        assert "changed since the last review" in window.review_summary_label.text()
    finally:
        window.close()
        app.processEvents()
