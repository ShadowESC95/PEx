#!/usr/bin/env python3
"""Install the PEx Desktop package into an existing PEx source checkout.

Usage: python install_gui.py /path/to/PEx
"""
from __future__ import annotations
import argparse
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_root", type=Path, help="PEx repository root")
    parser.add_argument("--no-deps", action="store_true", help="Copy source only; do not install PySide6")
    args = parser.parse_args()

    repo = args.project_root.expanduser().resolve()
    if not (repo / "src" / "mosaic_mp").is_dir():
        parser.error(f"Not a PEx src-layout repository: {repo}")
    source = Path(__file__).resolve().parent / "src" / "mosaic_mp" / "gui"
    if not source.is_dir():
        parser.error(f"GUI source folder is missing from this upgrade bundle: {source}")

    destination = repo / "src" / "mosaic_mp" / "gui"
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    if destination.exists():
        backup = destination.with_name(f"gui.backup.{stamp}")
        shutil.copytree(destination, backup)
        print(f"Existing GUI package backed up to: {backup}")
    shutil.copytree(source, destination, dirs_exist_ok=True)
    print(f"Installed PEx Desktop source to: {destination}")

    bundled_tests = Path(__file__).resolve().parent / "tests" / "unit" / "test_pex_gui_workspace.py"
    test_dir = repo / "tests" / "unit"
    if bundled_tests.is_file() and test_dir.is_dir():
        target_test = test_dir / bundled_tests.name
        if target_test.exists():
            shutil.copy2(target_test, target_test.with_name(target_test.name + f".backup.{stamp}"))
        shutil.copy2(bundled_tests, target_test)
        print(f"Installed workspace tests to: {target_test}")

    bundled_docs = Path(__file__).resolve().parent / "docs" / "PRODUCT_ARCHITECTURE.md"
    docs_dir = repo / "docs"
    if bundled_docs.is_file():
        docs_dir.mkdir(exist_ok=True)
        target_doc = docs_dir / bundled_docs.name
        if target_doc.exists():
            shutil.copy2(target_doc, target_doc.with_name(target_doc.name + f".backup.{stamp}"))
        shutil.copy2(bundled_docs, target_doc)
        print(f"Installed product architecture roadmap to: {target_doc}")
    bundled_readme = Path(__file__).resolve().parent / "README_DESKTOP_GUI.md"
    if bundled_readme.is_file():
        target_readme = repo / bundled_readme.name
        if target_readme.exists():
            shutil.copy2(target_readme, target_readme.with_name(target_readme.name + f".backup.{stamp}"))
        shutil.copy2(bundled_readme, target_readme)

    venv_python = repo / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not venv_python.is_file():
        print(f"WARNING: project virtualenv Python not found: {venv_python}")
        print("Re-register the editable PEx package and install PySide6 manually in its environment.")
        print("  python -m pip install --no-deps -e .")
        print("  python -m pip install 'PySide6>=6.10.1,<7'")
        return 0

    editable = subprocess.run(
        [str(venv_python), "-m", "pip", "install", "--no-deps", "-e", str(repo)],
        check=False,
    )
    if editable.returncode:
        print("Could not refresh the editable PEx package registration.")
        return editable.returncode

    if not args.no_deps:
        command = [str(venv_python), "-m", "pip", "install", "PySide6>=6.10.1,<7"]
        print("Installing optional desktop dependency:", " ".join(command))
        result = subprocess.run(command, check=False)
        if result.returncode:
            print("PySide6 installation did not complete. Source was copied successfully.")
            return result.returncode
    print("\nLaunch PEx Desktop from the repository root:")
    if sys.platform == "win32":
        print(r"  .venv\Scripts\python.exe -m mosaic_mp.gui.app")
    else:
        print("  .venv/bin/python -m mosaic_mp.gui.app")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
