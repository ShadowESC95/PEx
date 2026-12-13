from pathlib import Path

from pex.model.mesh_pipeline import _parse_msh_counts


def test_msh4_counts_are_read_when_sections_exceed_old_buffer_limit(
    tmp_path: Path,
):
    mesh = tmp_path / "large-header-test.msh"

    payload = b"0 " * 1_100_000 + b"\n"

    mesh.write_bytes(
        b"$MeshFormat\n"
        b"4.1 0 8\n"
        b"$EndMeshFormat\n"
        b"$Nodes\n"
        b"1 43290 1 43290\n"
        + payload
        + b"$EndNodes\n"
        b"$Elements\n"
        b"3 256174 1 256174\n"
        b"$EndElements\n"
    )

    result = _parse_msh_counts(mesh)

    assert result["format_version"] == "4.1"
    assert result["file_type"] == "ASCII"
    assert result["node_count"] == 43290
    assert result["element_count"] == 256174
    assert result["count_status"] == "parsed"


def test_msh2_ascii_counts(tmp_path: Path):
    mesh = tmp_path / "small-msh2-test.msh"

    mesh.write_text(
        "$MeshFormat\n"
        "2.2 0 8\n"
        "$EndMeshFormat\n"
        "$Nodes\n"
        "100\n"
        "$EndNodes\n"
        "$Elements\n"
        "250\n"
        "$EndElements\n",
        encoding="ascii",
    )

    result = _parse_msh_counts(mesh)

    assert result["format_version"] == "2.2"
    assert result["node_count"] == 100
    assert result["element_count"] == 250
    assert result["count_status"] == "parsed"


def test_binary_mesh_is_identified_without_guessing_counts(tmp_path: Path):
    mesh = tmp_path / "binary-test.msh"

    mesh.write_bytes(
        b"$MeshFormat\n"
        b"4.1 1 8\n"
        b"$EndMeshFormat\n"
    )

    result = _parse_msh_counts(mesh)

    assert result["file_type"] == "binary"
    assert result["node_count"] is None
    assert result["element_count"] is None
    assert result["count_status"] == "binary_count_parsing_not_supported"
