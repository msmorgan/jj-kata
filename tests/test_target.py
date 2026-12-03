from __future__ import annotations

import pytest

from jj_kata.target import TargetLine, is_name, is_segment, target_of


@pytest.mark.parametrize(
    ("name", "target"),
    [
        ("fix", "default"),
        ("site+fix", "site"),
        ("ticket+part-a+sub", "ticket+part-a"),
    ],
)
def test_a_workspace_name_records_its_target(name: str, target: str) -> None:
    assert target_of(name) == TargetLine(target)


@pytest.mark.parametrize("name", ["fix", "v1.2_x-y", "site+fix", "ticket+part-a+sub"])
def test_segments_joined_by_a_plus_name_a_workspace(name: str) -> None:
    assert is_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "default",
        "default+fix",
        "site+default",
        "+fix",
        "site+",
        "site++fix",
        "odd/name",
        "odd name",
        "-fix",
    ],
)
def test_a_name_with_an_illegal_segment_names_no_workspace(name: str) -> None:
    assert not is_name(name)


@pytest.mark.parametrize(
    ("target", "name"),
    [("default", "fix"), ("site", "site+fix"), ("ticket+part-a", "ticket+part-a+fix")],
)
def test_a_line_names_a_workspace_so_that_the_name_targets_it(
    target: str, name: str
) -> None:
    line = TargetLine(target)

    assert line.name_for("fix") == name
    assert target_of(name) == line


def test_a_segment_holds_no_separator() -> None:
    assert is_segment("fix")
    assert not is_segment("site+fix")
    assert not is_segment("default")
