from __future__ import annotations

from pathlib import Path

import pytest
from test_target_lines import (
    commit_file,
    commit_ids,
    description,
    init_repo,
    jj,
    kata,
    workspaces,
)


def named_for(repo: Path, parent: str, name: str) -> Path:
    """Add a workspace named ``parent+name`` at ``parent``'s tip with jj alone.

    The name is all that records a target, so this is built on ``parent``
    whoever made it.
    """
    workspace = repo / ".workspaces" / f"{parent}+{name}"
    jj(repo, "workspace", "add", str(workspace), "-r", f"{parent}@-")
    return workspace


def family(tmp_path: Path) -> Path:
    """A closed feature ``parent`` behind ``default``, with two workspaces
    built on it."""
    repo = init_repo(tmp_path)
    kata(repo, "start", "parent")
    commit_file(repo / ".workspaces/parent", "parent.txt", "feat: parent")
    commit_file(named_for(repo, "parent", "a"), "a.txt", "feat: a")
    commit_file(named_for(repo, "parent", "b"), "b.txt", "feat: b")
    commit_file(repo, "trunk.txt", "trunk: move")
    return repo


@pytest.mark.parametrize(
    "command",
    [
        ("refresh", "parent"),
        ("integrate", "parent"),
        ("drop", "parent"),
        ("drop", "parent", "--force"),
        ("drop", "parent", "--return-items"),
    ],
)
def test_default_refuses_to_move_a_workspace_that_others_are_built_on(
    tmp_path: Path, command: tuple[str, ...]
) -> None:
    repo = family(tmp_path)
    before = commit_ids(repo, "all()")

    result = kata(repo, *command, check=False)

    assert result.returncode == 2
    assert "parent is frozen" in result.stderr
    assert "parent+a, parent+b" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert workspaces(repo) == ["default", "parent", "parent+a", "parent+b"]
    assert (repo / ".workspaces/parent/parent.txt").is_file()


@pytest.mark.parametrize("command", ["refresh", "integrate", "archive"])
def test_a_workspace_that_others_are_built_on_refuses_to_move_itself(
    tmp_path: Path, command: str
) -> None:
    repo = family(tmp_path)
    before = commit_ids(repo, "all()")

    result = kata(repo / ".workspaces/parent", command, check=False)

    assert result.returncode == 2
    assert "parent is frozen" in result.stderr
    assert "parent+a, parent+b" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert not jj(repo, "bookmark", "list").stdout


def test_a_deeper_workspace_freezes_it_when_the_one_between_is_gone(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path)
    kata(repo, "start", "parent")
    commit_file(repo / ".workspaces/parent", "parent.txt", "feat: parent")
    workspace = repo / ".workspaces/parent+gone+deep"
    jj(repo, "workspace", "add", str(workspace), "-r", "parent@-")
    before = commit_ids(repo, "all()")

    result = kata(repo, "integrate", "parent", check=False)

    assert result.returncode == 2
    assert "parent+gone+deep" in result.stderr
    assert commit_ids(repo, "all()") == before


def test_refresh_all_leaves_a_workspace_that_others_are_built_on(
    tmp_path: Path,
) -> None:
    repo = family(tmp_path)
    kata(repo, "start", "bystander")
    commit_file(repo / ".workspaces/bystander", "feature.txt", "feat: bystander")
    commit_file(repo, "later.txt", "trunk: move again")
    built_on = commit_ids(repo, "::parent@ | ::parent+a@ | ::parent+b@")

    result = kata(repo, "refresh", "--all")

    assert "leaving parent untouched: parent is frozen" in result.stderr
    assert commit_ids(repo, "::parent@ | ::parent+a@ | ::parent+b@") == built_on
    assert commit_ids(repo, "bystander@--") == commit_ids(repo, "default@-")


def test_a_workspace_moves_again_once_nothing_is_built_on_it(tmp_path: Path) -> None:
    repo = family(tmp_path)
    jj(repo, "workspace", "forget", "parent+a", "parent+b")

    result = kata(repo, "refresh", "parent")

    assert "refreshed parent" in result.stderr
    assert commit_ids(repo, "parent@--") == commit_ids(repo, "default@-")


def ticket_repo(tmp_path: Path, *tickets: str) -> Path:
    repo = init_repo(tmp_path, '[items]\ndriver = "kanban"\n')
    planned = repo / "docs/tickets/planned"
    planned.mkdir(parents=True)
    for ticket in tickets:
        (planned / f"{ticket}.md").write_text(f"# {ticket}\n")
    jj(repo, "commit", "-m", "tickets: add " + ", ".join(tickets))
    return repo


@pytest.mark.parametrize("entry", ["into", "inside"])
def test_claim_adds_a_change_to_a_frozen_workspace_and_rewrites_none(
    tmp_path: Path, entry: str
) -> None:
    repo = ticket_repo(tmp_path, "tkt", "later")
    kata(repo, "claim", "tkt")
    parent = repo / ".workspaces/tkt"
    commit_file(parent, "own.txt", "feat: own")
    commit_file(named_for(repo, "tkt", "a"), "a.txt", "feat: a")
    (parent / "draft.txt").write_text("in flight\n")
    closed = commit_ids(repo, "::tkt@- | ::tkt+a@")

    if entry == "into":
        kata(repo, "claim", "later", "--into", "tkt")
    else:
        kata(parent, "claim", "later")

    assert commit_ids(repo, "::tkt@-- | ::tkt+a@") == closed
    assert description(repo, "tkt@-") == "kata: claim later, tkt"
    assert jj(parent, "diff", "--name-only").stdout.split() == ["draft.txt"]
    assert kata(repo, "kanban", "wip").stdout.splitlines() == [
        "later (wip) [tkt]",
        "tkt (wip) [tkt]",
    ]
