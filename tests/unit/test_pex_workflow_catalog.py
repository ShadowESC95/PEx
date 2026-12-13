from pex.workflow.flow import PROFILES, WORKFLOW_STAGES, page_groups, stage_by_key


def test_workflow_has_eight_ordered_stages():
    assert [stage.key for stage in WORKFLOW_STAGES] == [
        "define", "model", "physics", "mesh", "solve", "verify", "explore", "deliver"
    ]


def test_gui_page_groups_cover_original_pages_once():
    groups = page_groups()
    flattened = [page for group in groups for page in group]
    assert len(groups) == 8
    assert sorted(flattened) == list(range(11))
    assert len(flattened) == len(set(flattened))


def test_profiles_and_stage_lookup():
    assert PROFILES == ("Basic", "Advanced", "Expert")
    assert stage_by_key("physics").title == "Physics"


def test_terminal_stage_listing_uses_shared_catalogue():
    from typer.testing import CliRunner
    from pex.workflow.guided_cli import app

    result = CliRunner().invoke(app, ["stages"])
    assert result.exit_code == 0
    for stage in WORKFLOW_STAGES:
        assert stage.title in result.stdout
