import pytest

from pex.adapters.openfoam.parametric import (
    ParametricStudyError,
    load_velocity_study,
    parse_uniform_vector,
)


def test_load_supply_velocity_study():
    from pathlib import Path

    study_file = (
        Path(__file__).resolve().parents[2]
        / "examples"
        / "studies"
        / "data_centre_supply_velocity.yaml"
    )

    study = load_velocity_study(study_file)

    assert study["id"] == "dc_supply_velocity_v1"
    assert study["parameter"] == "supply_velocity_m_s"
    assert study["end_time"] == 8.2

    values = {
        item["id"]: item["value_m_s"]
        for item in study["variants"]
    }

    assert values == {
        "baseline": 0.5,
        "low_velocity": 0.4,
        "high_velocity": 0.6,
    }


def test_parse_foam_uniform_vector():
    output = "value uniform ( 0 0.5 0 );"

    vector = parse_uniform_vector(output)

    assert vector == (0.0, 0.5, 0.0)


def test_reject_invalid_study_parameter(tmp_path):
    study_file = tmp_path / "invalid.yaml"

    study_file.write_text(
        """
study:
  id: invalid_study
  parameter: temperature
  end_time: 8.2
  variants:
    - id: baseline
      value_m_s: 0.5
    - id: high
      value_m_s: 0.6
"""
    )

    with pytest.raises(ParametricStudyError):
        load_velocity_study(study_file)


def test_reject_duplicate_variant_ids(tmp_path):
    study_file = tmp_path / "duplicate.yaml"

    study_file.write_text(
        """
study:
  id: duplicate_study
  parameter: supply_velocity_m_s
  end_time: 8.2
  variants:
    - id: baseline
      value_m_s: 0.5
    - id: baseline
      value_m_s: 0.6
"""
    )

    with pytest.raises(ParametricStudyError):
        load_velocity_study(study_file)


def _instrumentable_system(tmp_path):
    system = tmp_path / "system"
    system.mkdir()

    (system / "controlDict").write_text(
        "FoamFile\n{\n format ascii;\n class dictionary;\n}\n"
        "application foamRun;\nendTime 8.2;\n"
    )

    rack_blocks = []
    for index in range(1, 7):
        rack_blocks.append(
            f"""
rack{index}Metrics
{{
    type volFieldValue;
    fields (U T p p_rgh "mag(U)" "mag(Uz)");
}}
"""
        )

    (system / "functions.allRackMetrics").write_text(
        "FoamFile\n{\n format ascii;\n class dictionary;\n}\n"
        + "\n".join(rack_blocks)
    )

    (system / "functions.thermalBoundary").write_text(
        "FoamFile\n{\n format ascii;\n class dictionary;\n}\n"
        "supplyThermalFlux\n{\n type surfaceFieldValue;\n}\n"
    )

    foam_header = (
        "FoamFile\n{\n format ascii;\n class dictionary;\n}\n"
    )

    aggregate_blocks = []
    directional_blocks = []

    for rack in range(1, 7):
        aggregate_blocks.append(
            f"""
rack{rack}BoundaryFlux
{{
    type surfaceFieldValue;
    faceZone rack{rack}CVBoundary;
    operation orientedSum;
    fields (phi);
}}
"""
        )

        for face in ("xMin", "xMax", "yMin", "yMax", "zMin", "zMax"):
            directional_blocks.append(
                f"""
rack{rack}_{face}Flux
{{
    type surfaceFieldValue;
    faceZone rack{rack}_{face}CV;
    operation orientedSum;
    fields (phi);
}}
"""
            )

    (system / "functions.rackPhiCV").write_text(
        foam_header + "\n".join(aggregate_blocks)
    )
    (system / "functions.rackPhiDirectional").write_text(
        foam_header + "\n".join(directional_blocks)
    )

    return system


def test_activate_engineering_measurements(tmp_path):
    from pex.adapters.openfoam.parametric import (
        activate_engineering_measurements,
    )

    system = _instrumentable_system(tmp_path)
    enabled = activate_engineering_measurements(system)

    assert enabled == [
        "functions.pexRackMetrics",
        "functions.pexThermalBoundary",
        "functions.pexRackPhiCV",
        "functions.pexRackPhiDirectional",
    ]

    rack_text = (system / "functions.pexRackMetrics").read_text()
    assert rack_text.count("fields (U T p p_rgh);") == 6

    thermal_text = (
        system / "functions.pexThermalBoundary"
    ).read_text()
    assert "supplyThermalFlux" in thermal_text
    assert not thermal_text.startswith("FoamFile")

    control_text = (system / "controlDict").read_text()
    assert '#include "functions.pexRackMetrics"' in control_text
    assert '#include "functions.pexThermalBoundary"' in control_text
    assert '#include "functions.pexRackPhiCV"' in control_text
    assert '#include "functions.pexRackPhiDirectional"' in control_text

    assert (
        system / "functions.pexRackPhiCV"
    ).read_text().count("type surfaceFieldValue;") == 6

    assert (
        system / "functions.pexRackPhiDirectional"
    ).read_text().count("type surfaceFieldValue;") == 36


def test_activation_reuses_dictionaries_from_a_previously_instrumented_case(tmp_path):
    from pex.adapters.openfoam.parametric import (
        activate_engineering_measurements,
    )

    system = _instrumentable_system(tmp_path)
    activate_engineering_measurements(system)
    # Recreate a case instrumented by an earlier release (former file names).
    control = system / "controlDict"
    control_text = control.read_text()
    for path in sorted(system.glob("functions.pex*")):
        former = "functions.pie" + path.name.removeprefix("functions.pex")
        path.rename(system / former)
        control_text = control_text.replace(f'"{path.name}"', f'"{former}"')
    control.write_text(control_text)

    enabled = activate_engineering_measurements(system)

    assert enabled == [
        "functions.pieRackMetrics",
        "functions.pieThermalBoundary",
        "functions.pieRackPhiCV",
        "functions.pieRackPhiDirectional",
    ]
    assert not list(system.glob("functions.pex*"))
    assert control.read_text() == control_text
