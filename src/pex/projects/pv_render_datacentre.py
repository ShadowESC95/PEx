"""Standalone ParaView Python script for Data Centre run snapshots.

This file is copied into each run's visualisation directory and executed by
pvpython. It deliberately imports only ParaView's own Python modules.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from paraview.simple import *  # noqa: F403


def main() -> int:
    parser = argparse.ArgumentParser(description="Render PEx Data Centre v6 result views")
    parser.add_argument("--run-dir", required=True, type=Path)
    args = parser.parse_args()
    run_dir = args.run_dir.expanduser().resolve()
    output = run_dir / "visualisation"
    output.mkdir(parents=True, exist_ok=True)
    marker = run_dir / "PEx_DataCentre_v6.foam"
    if not marker.is_file():
        raise SystemExit(f"OpenFOAM marker not found: {marker}")

    _DisableFirstRenderCameraReset()  # noqa: F405
    reader = OpenFOAMReader(registrationName="DataCentre_v6", FileName=str(marker))  # noqa: F405
    reader.MeshRegions = ["internalMesh"]
    reader.CellArrays = ["T", "U", "p", "p_rgh"]
    reader.UpdatePipeline()

    view = GetActiveViewOrCreate("RenderView")  # noqa: F405
    view.ViewSize = [1600, 1000]
    view.Background = [0.08, 0.10, 0.14]
    view.OrientationAxesVisibility = 1
    view.CameraParallelProjection = 0
    base = Show(reader, view)  # noqa: F405
    base.Representation = "Surface"
    ResetCamera(view)  # noqa: F405
    Render(view)  # noqa: F405

    screenshots: list[str] = []

    def save_field(source, association: str, field: str, filename: str, title: str) -> None:
        display = Show(source, view)  # noqa: F405
        display.Representation = "Surface"
        ColorBy(display, (association, field))  # noqa: F405
        lut = GetColorTransferFunction(field)  # noqa: F405
        lut.RescaleTransferFunctionToDataRange(True, False)
        display.SetScalarBarVisibility(view, True)
        scalar_bar = GetScalarBar(lut, view)  # noqa: F405
        scalar_bar.Title = title
        scalar_bar.ComponentTitle = ""
        Render(view)  # noqa: F405
        target = output / filename
        SaveScreenshot(str(target), view, ImageResolution=[1600, 1000])  # noqa: F405
        screenshots.append(str(target))
        Hide(source, view)  # noqa: F405

    save_field(reader, "CELLS", "T", "temperature.png", "Temperature (K)")
    save_field(reader, "CELLS", "p_rgh", "p_rgh.png", "p_rgh (solver units)")

    velocity = Calculator(registrationName="VelocityMagnitude", Input=reader)  # noqa: F405
    velocity.AttributeType = "Cell Data"
    velocity.ResultArrayName = "VelocityMagnitude"
    velocity.Function = "mag(U)"
    velocity.UpdatePipeline()
    save_field(velocity, "CELLS", "VelocityMagnitude", "velocity_magnitude.png", "Velocity magnitude (m/s)")

    mid_height = Slice(registrationName="MidHeightTemperatureSlice", Input=reader)  # noqa: F405
    mid_height.SliceType = "Plane"
    mid_height.SliceType.Origin = [5.0, 1.5, 2.5]
    mid_height.SliceType.Normal = [0.0, 1.0, 0.0]
    mid_height.UpdatePipeline()
    save_field(mid_height, "CELLS", "T", "mid_height_temperature_slice.png", "Temperature (K)")

    Hide(velocity, view)  # noqa: F405
    Hide(mid_height, view)  # noqa: F405
    Show(reader, view)  # noqa: F405
    ColorBy(base, ("CELLS", "T"))  # noqa: F405
    GetColorTransferFunction("T").RescaleTransferFunctionToDataRange(True, False)  # noqa: F405
    Render(view)  # noqa: F405
    state_file = output / "datacentre_v6_results.pvsm"
    SaveState(str(state_file))  # noqa: F405

    manifest = {
        "run_dir": str(run_dir),
        "source": str(marker),
        "screenshots": screenshots,
        "state": str(state_file),
        "fields": ["T", "p_rgh", "VelocityMagnitude"],
        "slice": {"origin_m": [5.0, 1.5, 2.5], "normal": [0.0, 1.0, 0.0]},
        "coordinate_frame": "Source OpenFOAM frame: X=length, Y=vertical, Z=depth",
    }
    (output / "visualisation-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
