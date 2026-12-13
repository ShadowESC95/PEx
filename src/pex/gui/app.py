"""Entry point for the optional PEx Qt desktop application."""
from __future__ import annotations
import sys

def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        print(
            "PEx Desktop requires the optional PySide6 dependency.\n"
            "Install it into the active PEx virtual environment with:\n"
            "  .venv/bin/python -m pip install 'PySide6>=6.10.1,<7'\n",
            file=sys.stderr,
        )
        return 2
    from .main_window import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName("PEx Desktop")
    app.setOrganizationName("Physics/Engineering Computer-Aided")
    window = MainWindow()
    window.show()
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())
