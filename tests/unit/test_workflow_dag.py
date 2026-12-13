import pytest

from pex.workflow.dag import topological_order


def test_workflow_order():
    result = topological_order(
        ["mesh", "solve", "post"],
        [("mesh", "solve"), ("solve", "post")]
    )

    assert result == ["mesh", "solve", "post"]


def test_workflow_cycle():
    with pytest.raises(ValueError):
        topological_order(
            ["a", "b"],
            [("a", "b"), ("b", "a")]
        )
