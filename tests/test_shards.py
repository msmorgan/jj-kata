from __future__ import annotations

from pathlib import Path

import pytest
from test_target_lines import (
    add_line,
    board_repo,
    commit_file,
    commit_ids,
    description,
    init_repo,
    jj,
    kata,
    release_line,
    start_ticket_by_hand,
    subjects,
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


def parent_repo(tmp_path: Path) -> tuple[Path, Path]:
    """A feature workspace ``parent`` with one closed change."""
    repo = init_repo(tmp_path)
    kata(repo, "start", "parent")
    parent = repo / ".workspaces/parent"
    commit_file(parent, "parent.txt", "feat: parent")
    return repo, parent


def shard(repo: Path, parent: str, name: str) -> Path:
    """Start the shard ``parent+name`` and close one change in it."""
    kata(repo, "start", name, "--onto", parent)
    workspace = repo / ".workspaces" / f"{parent}+{name}"
    commit_file(workspace, f"{name}.txt", f"feat: {name}")
    return workspace


def test_start_onto_a_feature_workspace_forks_a_shard_from_its_tip(
    tmp_path: Path,
) -> None:
    repo, _ = parent_repo(tmp_path)

    result = kata(repo, "start", "a", "--onto", "parent")

    workspace = repo / ".workspaces/parent+a"
    assert Path(result.stdout.strip()) == workspace
    assert workspaces(repo) == ["default", "parent", "parent+a"]
    assert commit_ids(repo, "parent+a@-") == commit_ids(repo, "parent@-")
    assert (workspace / "parent.txt").is_file()


@pytest.mark.parametrize("open_work", ["edit", "described-edit", "description"])
def test_start_refuses_to_shard_a_parent_with_open_work(
    tmp_path: Path, open_work: str
) -> None:
    repo, parent = parent_repo(tmp_path)
    if open_work != "description":
        (parent / "draft.txt").write_text("in flight\n")
    if open_work != "edit":
        jj(parent, "describe", "-m", "feat: half done")

    result = kata(repo, "start", "a", "--onto", "parent", check=False)

    assert result.returncode == 2
    assert "parent@" in result.stderr
    assert "in the parent workspace" in result.stderr
    assert workspaces(repo) == ["default", "parent"]
    assert not (repo / ".workspaces/parent+a").exists()
    assert description(repo, "parent@-") == "feat: parent"


def test_integrate_folds_a_shard_below_its_parents_open_change(
    tmp_path: Path,
) -> None:
    repo, parent = parent_repo(tmp_path)
    shard(repo, "parent", "a")
    sibling = shard(repo, "parent", "b")
    untouched = commit_ids(repo, "::parent@- | ::parent+b@ | ::default@")

    kata(repo, "integrate", "parent+a")

    assert subjects(repo, "default@-..parent@-") == ["feat: a", "feat: parent"]
    assert commit_ids(repo, "parent+a@-") == commit_ids(repo, "parent@-")
    assert commit_ids(repo, "::parent@-- | ::parent+b@ | ::default@") == untouched
    assert (parent / "a.txt").is_file()
    assert not (sibling / "a.txt").exists()
    assert not jj(parent, "diff", "--name-only").stdout


def test_a_shard_integrates_from_inside_itself(tmp_path: Path) -> None:
    repo, parent = parent_repo(tmp_path)
    workspace = shard(repo, "parent", "a")

    kata(workspace, "refresh")
    kata(workspace, "integrate")

    assert description(repo, "parent@-") == "feat: a"
    assert (parent / "a.txt").is_file()


def test_integrate_keeps_an_unsnapshotted_edit_in_the_parent(tmp_path: Path) -> None:
    repo, parent = parent_repo(tmp_path)
    shard(repo, "parent", "a")
    (parent / "draft.txt").write_text("in flight\n")

    kata(repo, "integrate", "parent+a")

    assert (parent / "draft.txt").read_text() == "in flight\n"
    assert (parent / "a.txt").is_file()
    assert jj(parent, "diff", "--name-only").stdout.split() == ["draft.txt"]
    assert description(repo, "parent@-") == "feat: a"


def test_the_parents_writer_keeps_working_while_shards_are_live(
    tmp_path: Path,
) -> None:
    repo, parent = parent_repo(tmp_path)
    workspace = shard(repo, "parent", "a")

    amended = jj(parent, "describe", "-r", "@-", "-m", "feat: reworded", check=False)
    commit_file(parent, "more.txt", "feat: more from the parent")
    behind = kata(repo, "integrate", "parent+a", check=False)
    kata(repo, "refresh", "parent+a")
    kata(repo, "integrate", "parent+a")
    commit_file(parent, "last.txt", "feat: last from the parent")

    assert amended.returncode
    assert "immutable" in amended.stderr
    assert behind.returncode == 2
    assert "parent+a is behind parent" in behind.stderr
    assert (workspace / "more.txt").is_file()
    assert subjects(repo, "default@-..parent@-") == [
        "feat: last from the parent",
        "feat: a",
        "feat: more from the parent",
        "feat: parent",
    ]


def test_refresh_rebases_a_shard_onto_its_parent_and_no_sibling(
    tmp_path: Path,
) -> None:
    repo, parent = parent_repo(tmp_path)
    workspace = shard(repo, "parent", "a")
    shard(repo, "parent", "b")
    commit_file(parent, "more.txt", "feat: more from the parent")
    commit_file(repo, "trunk.txt", "trunk: move")
    untouched = commit_ids(repo, "::parent@ | ::parent+b@")

    result = kata(repo, "refresh", "parent+a")

    assert "refreshed parent+a" in result.stderr
    assert commit_ids(repo, "parent+a@--") == commit_ids(repo, "parent@-")
    assert commit_ids(repo, "::parent@ | ::parent+b@") == untouched
    assert (workspace / "more.txt").is_file()
    assert not (workspace / "trunk.txt").exists()


def test_refresh_all_refreshes_shards_onto_a_parent_it_leaves_alone(
    tmp_path: Path,
) -> None:
    repo, parent = parent_repo(tmp_path)
    shard(repo, "parent", "a")
    shard(repo, "parent", "b")
    commit_file(parent, "more.txt", "feat: more from the parent")
    commit_file(repo, "trunk.txt", "trunk: move")
    line = commit_ids(repo, "::parent@")

    result = kata(repo, "refresh", "--all")

    assert "leaving parent untouched: parent is frozen" in result.stderr
    assert "refreshed 2 workspace(s); 0 already current" in result.stderr
    assert commit_ids(repo, "::parent@") == line
    assert commit_ids(repo, "parent+a@--") == commit_ids(repo, "parent@-")
    assert commit_ids(repo, "parent+b@--") == commit_ids(repo, "parent@-")


def test_an_integrated_shard_freezes_its_parent_until_it_is_dropped(
    tmp_path: Path,
) -> None:
    repo, _ = parent_repo(tmp_path)
    shard(repo, "parent", "a")
    kata(repo, "integrate", "parent+a")
    before = commit_ids(repo, "all()")

    frozen = kata(repo, "integrate", "parent", check=False)
    after = commit_ids(repo, "all()")
    kata(repo, "drop", "parent+a")
    kata(repo, "integrate", "parent")

    assert frozen.returncode == 2
    assert "parent is frozen while it has shards (parent+a)" in frozen.stderr
    assert after == before
    assert subjects(repo, "::default@- ~ root()") == [
        "feat: a",
        "feat: parent",
        "base",
    ]


def test_two_shards_fold_into_a_claimed_ticket_that_folds_into_default(
    tmp_path: Path,
) -> None:
    repo = ticket_repo(tmp_path, "tkt")
    kata(repo, "claim", "tkt")
    commit_file(repo / ".workspaces/tkt", "own.txt", "feat: the ticket's own change")
    shard(repo, "tkt", "a")
    shard(repo, "tkt", "b")
    commit_file(repo, "trunk.txt", "trunk: move")

    kata(repo, "integrate", "tkt+a")
    kata(repo, "drop", "tkt+a")
    behind = kata(repo, "integrate", "tkt+b", check=False)
    kata(repo, "refresh", "tkt+b")
    kata(repo, "integrate", "tkt+b")
    kata(repo, "drop", "tkt+b")
    kata(repo, "refresh", "tkt")
    kata(repo, "integrate", "tkt")
    kata(repo, "drop", "tkt")

    assert behind.returncode == 2
    assert "tkt+b is behind tkt" in behind.stderr
    assert subjects(repo, "::default@- ~ root()") == [
        "kata: complete tkt",
        "feat: b",
        "feat: a",
        "feat: the ticket's own change",
        "kata: claim tkt",
        "trunk: move",
        "tickets: add tkt",
        "base",
    ]
    assert workspaces(repo) == ["default"]
    assert (repo / "docs/tickets/done/tkt.md").is_file()
    assert sorted(path.name for path in (repo / ".workspaces").iterdir()) == [
        ".gitignore"
    ]


def test_a_shard_of_a_shard_completes_the_round_trip(tmp_path: Path) -> None:
    repo, _ = parent_repo(tmp_path)
    shard(repo, "parent", "a")
    result = kata(repo, "start", "x", "--onto", "parent+a")
    deep = repo / ".workspaces/parent+a+x"
    commit_file(deep, "x.txt", "feat: x")
    frozen = [
        kata(repo, "integrate", name, check=False) for name in ("parent+a", "parent")
    ]

    kata(repo, "refresh", "parent+a+x")
    kata(repo, "integrate", "parent+a+x")
    kata(repo, "drop", "parent+a+x")
    kata(repo, "integrate", "parent+a")
    kata(repo, "drop", "parent+a")
    kata(repo, "integrate", "parent")
    kata(repo, "drop", "parent")

    assert Path(result.stdout.strip()) == deep
    assert [refusal.returncode for refusal in frozen] == [2, 2]
    assert "parent+a is frozen while it has shards (parent+a+x)" in frozen[0].stderr
    assert "(parent+a, parent+a+x)" in frozen[1].stderr
    assert subjects(repo, "::default@- ~ root()") == [
        "feat: x",
        "feat: a",
        "feat: parent",
        "base",
    ]
    assert workspaces(repo) == ["default"]


def test_a_shard_of_a_workspace_on_a_declared_line_folds_into_that_workspace(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')
    add_line(repo)
    kata(repo, "start", "fix", "--onto", "site")
    commit_file(repo / ".workspaces/site+fix", "fix.html", "site: fix")
    default = commit_ids(repo, "::default@")

    kata(repo, "start", "part", "--onto", "site+fix")
    commit_file(repo / ".workspaces/site+fix+part", "part.html", "site: part")
    kata(repo, "integrate", "site+fix+part")
    kata(repo, "drop", "site+fix+part")
    kata(repo, "integrate", "site+fix")
    kata(repo, "drop", "site+fix")

    assert subjects(repo, "::site@- ~ root()") == [
        "site: part",
        "site: fix",
        "site: first page",
    ]
    assert commit_ids(repo, "::default@") == default
    assert workspaces(repo) == ["default", "site"]


def test_drop_abandons_only_what_a_shard_added_to_its_parent(tmp_path: Path) -> None:
    repo, _ = parent_repo(tmp_path)
    workspace = shard(repo, "parent", "a")
    shard(repo, "parent", "b")
    kept = commit_ids(repo, "::parent@ | ::parent+b@")

    refused = kata(repo, "drop", "parent+a", check=False)
    kata(repo, "drop", "parent+a", "--force")

    assert refused.returncode == 2
    assert "parent+a has un-integrated work" in refused.stderr
    assert commit_ids(repo, "::parent@ | ::parent+b@") == kept
    assert not commit_ids(repo, 'description(substring:"feat: a")')
    assert workspaces(repo) == ["default", "parent", "parent+b"]
    assert not workspace.exists()


def test_archive_backs_a_shard_out_to_its_parent(tmp_path: Path) -> None:
    repo, _ = parent_repo(tmp_path)
    workspace = shard(repo, "parent", "a")

    kata(workspace, "archive")

    assert description(repo, 'bookmarks(exact:"archive-parent+a")') == "feat: a"
    assert commit_ids(repo, "parent+a@-") == commit_ids(repo, "parent@-")
    assert not (workspace / "a.txt").exists()
    assert (workspace / "parent.txt").is_file()


@pytest.mark.parametrize(
    "command",
    [
        ("refresh", "parent+a"),
        ("integrate", "parent+a"),
        ("drop", "parent+a"),
        ("drop", "parent+a", "--force"),
    ],
)
def test_an_orphaned_shard_is_refused_until_its_parent_is_added_back(
    tmp_path: Path, command: tuple[str, ...]
) -> None:
    repo, parent = parent_repo(tmp_path)
    workspace = shard(repo, "parent", "a")
    tip = commit_ids(repo, "parent@-")[0]
    jj(repo, "workspace", "forget", "parent")
    before = commit_ids(repo, "all()")

    orphaned = kata(repo, *command, check=False)
    unchanged = commit_ids(repo, "all()") == before
    jj(repo, "workspace", "add", "--name", "parent", str(parent) + "-again", "-r", tip)
    kata(repo, "integrate", "parent+a")

    assert orphaned.returncode == 2
    assert "'parent+a' targets 'parent'" in orphaned.stderr
    assert "jj workspace add --name parent" in orphaned.stderr
    assert "jj workspace forget parent+a" in orphaned.stderr
    assert unchanged
    assert (workspace / "a.txt").is_file()
    assert subjects(repo, "default@-..parent@-") == ["feat: a", "feat: parent"]


def test_a_shard_below_an_orphan_is_refused_with_it(tmp_path: Path) -> None:
    repo, _ = parent_repo(tmp_path)
    shard(repo, "parent", "a")
    kata(repo, "start", "x", "--onto", "parent+a")
    jj(repo, "workspace", "forget", "parent")
    before = commit_ids(repo, "all()")

    result = kata(repo, "refresh", "parent+a+x", check=False)

    assert result.returncode == 2
    assert "'parent+a+x' targets 'parent+a', which kata cannot act on" in result.stderr
    assert "'parent+a' targets 'parent'" in result.stderr
    assert commit_ids(repo, "all()") == before


def note_on(workspace: Path, ticket: str) -> None:
    """Close a change in ``workspace`` that edits the ticket file ``ticket``."""
    (workspace / ticket).write_text("a note from this workspace\n")
    jj(workspace, "commit", "-m", "docs: note progress on a ticket")


@pytest.mark.parametrize("command", ["refresh", "integrate", "refresh-all"])
def test_a_shard_that_edits_its_parents_ticket_is_refused(
    tmp_path: Path, command: str
) -> None:
    repo = ticket_repo(tmp_path, "tkt")
    kata(repo, "claim", "tkt")
    kata(repo, "start", "a", "--onto", "tkt")
    workspace = repo / ".workspaces/tkt+a"
    ticket = "docs/tickets/wip/tkt.md"
    note_on(workspace, ticket)
    before = commit_ids(repo, "all()")

    if command == "refresh-all":
        result = kata(repo, "refresh", "--all", check=False)
    else:
        result = kata(workspace, command, check=False)

    assert result.returncode == 2
    assert "tkt+a changes unowned WIP item paths" in result.stderr
    assert ticket in result.stderr
    assert commit_ids(repo, "all()") == before


def test_a_shard_is_held_to_a_ticket_its_parent_claimed_after_the_fork(
    tmp_path: Path,
) -> None:
    repo = ticket_repo(tmp_path, "tkt", "later")
    kata(repo, "claim", "tkt")
    kata(repo, "start", "a", "--onto", "tkt")
    kata(repo, "claim", "later", "--into", "tkt")
    ticket = "docs/tickets/planned/later.md"
    note_on(repo / ".workspaces/tkt+a", ticket)
    before = commit_ids(repo, "all()")

    result = kata(repo, "refresh", "tkt+a", check=False)

    assert result.returncode == 2
    assert "tkt+a changes unowned WIP item paths" in result.stderr
    assert ticket in result.stderr
    assert commit_ids(repo, "all()") == before


def test_a_shard_of_a_shard_is_held_to_the_ticket_claimed_above_it(
    tmp_path: Path,
) -> None:
    repo = ticket_repo(tmp_path, "tkt")
    kata(repo, "claim", "tkt")
    kata(repo, "start", "a", "--onto", "tkt")
    kata(repo, "start", "x", "--onto", "tkt+a")
    ticket = "docs/tickets/wip/tkt.md"
    note_on(repo / ".workspaces/tkt+a+x", ticket)
    before = commit_ids(repo, "all()")

    result = kata(repo, "integrate", "tkt+a+x", check=False)

    assert result.returncode == 2
    assert "tkt+a+x changes unowned WIP item paths" in result.stderr
    assert ticket in result.stderr
    assert commit_ids(repo, "all()") == before


def test_ticket_files_are_ordinary_files_to_a_shard_below_a_declared_line(
    tmp_path: Path,
) -> None:
    repo = board_repo(tmp_path)
    release_line(repo)
    kata(repo, "start", "fix", "--onto", "release")
    start_ticket_by_hand(repo / ".workspaces/release+fix")
    kata(repo, "start", "part", "--onto", "release+fix")
    note_on(repo / ".workspaces/release+fix+part", "docs/tickets/wip/tkt.md")

    kata(repo, "refresh", "release+fix+part")
    kata(repo, "integrate", "release+fix+part")

    assert description(repo, "release+fix@-") == "docs: note progress on a ticket"


def test_a_shard_owns_no_items(tmp_path: Path) -> None:
    repo = ticket_repo(tmp_path, "tkt")
    kata(repo, "claim", "tkt")
    kata(repo, "start", "a", "--onto", "tkt")

    listed = kata(repo, "kanban", "wip")
    ready = kata(repo, "kanban", "ready")
    second = kata(repo, "claim", "tkt", "--name", "again", check=False)
    returned = kata(repo, "drop", "tkt+a", "--return-items", check=False)

    assert listed.stdout.splitlines() == ["tkt (wip) [tkt]"]
    assert ready.stdout == ""
    assert second.returncode == 2
    assert "item 'tkt' is already claimed by workspace 'tkt'" in second.stderr
    assert returned.returncode == 2
    assert "'tkt+a' owns no work items" in returned.stderr
    assert workspaces(repo) == ["default", "tkt", "tkt+a"]


@pytest.mark.parametrize("entry", ["into", "inside"])
def test_claim_refuses_a_shard(tmp_path: Path, entry: str) -> None:
    repo = ticket_repo(tmp_path, "tkt", "later")
    kata(repo, "claim", "tkt")
    kata(repo, "start", "a", "--onto", "tkt")
    workspace = repo / ".workspaces/tkt+a"
    before = commit_ids(repo, "all()")

    if entry == "into":
        result = kata(repo, "claim", "later", "--into", "tkt+a", check=False)
    else:
        result = kata(workspace, "claim", "later", check=False)

    assert result.returncode == 2
    assert "claims stay on the default line" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert (workspace / "docs/tickets/planned/later.md").is_file()


def test_a_parent_claims_again_and_completes_every_item_it_holds(
    tmp_path: Path,
) -> None:
    repo = ticket_repo(tmp_path, "tkt", "later")
    kata(repo, "claim", "tkt")
    workspace = shard(repo, "tkt", "a")
    kata(repo, "claim", "later", "--into", "tkt")

    behind = kata(repo, "integrate", "tkt+a", check=False)
    kata(repo, "refresh", "tkt+a")
    refreshed = (workspace / "docs/tickets/wip/later.md").is_file()
    kata(repo, "integrate", "tkt+a")
    kata(repo, "drop", "tkt+a")
    kata(repo, "integrate", "tkt")

    assert behind.returncode == 2
    assert "tkt+a is behind tkt" in behind.stderr
    assert refreshed
    assert subjects(repo, "::default@- ~ root()") == [
        "kata: complete later, tkt",
        "feat: a",
        "kata: claim later, tkt",
        "kata: claim tkt",
        "tickets: add tkt, later",
        "base",
    ]
    assert sorted(path.name for path in (repo / "docs/tickets/done").iterdir()) == [
        "later.md",
        "tkt.md",
    ]
