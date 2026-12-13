from pathlib import Path

from pex.adapters.openfoam.adapter import inspect_case


def make_case(root: Path):
    (root / "system").mkdir(parents=True)
    (root / "constant/polyMesh").mkdir(parents=True)
    (root / "0").mkdir()

    (root / "system/controlDict").write_text("""
FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object controlDict;
}

application simpleFoam;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 10;
deltaT 0.1;
writeControl timeStep;
writeInterval 100;
""")

    for filename in ["points", "faces", "owner", "neighbour", "boundary"]:
        (root / "constant/polyMesh" / filename).write_text("test")

    (root / "system/fvSchemes").write_text("test")
    (root / "system/fvSolution").write_text("test")
    (root / "0/U").write_text("test")
    (root / "0/p").write_text("test")

    return root


def test_openfoam_case_inspection(tmp_path):
    case = make_case(tmp_path / "case")

    result = inspect_case(case)

    assert result["application"] == "simpleFoam"
    assert result["start_time"] == "0"
    assert result["end_time"] == "10"
    assert result["mesh_complete"]
    assert result["fv_schemes_present"]
    assert result["fv_solution_present"]
    assert "U" in result["initial_fields"]
    assert "p" in result["initial_fields"]


def test_foundation_solver_module(tmp_path):
    case = make_case(tmp_path / "foundation14")

    control = case / "system/controlDict"
    text = control.read_text()

    text = text.replace(
        "application simpleFoam;",
        "solver incompressibleFluid;",
    )

    control.write_text(text)

    result = inspect_case(case)

    assert result["application"] == "foamRun"
    assert result["solver_module"] == "incompressibleFluid"
    assert result["mesh_complete"]


def test_foundation_multiregion(tmp_path):
    case = make_case(tmp_path / "multiregion")

    control = case / "system/controlDict"
    text = control.read_text()

    text = text.replace(
        "application simpleFoam;",
        """regionSolvers
{
    fluid fluid;
    solid solid;
}""",
    )

    control.write_text(text)

    result = inspect_case(case)

    assert result["application"] == "foamMultiRun"
    assert result["region_solvers_present"] is True
