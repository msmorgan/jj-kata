from __future__ import annotations

from pathlib import Path

import pytest
from test_workflow import add_ticket, init_repo, jj, workflow

from jj_kata.divergence import DivergenceStop
from jj_kata.errors import KataError
from jj_kata.lifecycle import Lifecycle


def revision(repo: Path, revset: str, template: str = "commit_id") -> str:
    return jj(
        repo, "log", "--no-graph", "-r", revset, "-T", template, "--ignore-working-copy"
    ).stdout.strip()


def resurrect(repo: Path) -> tuple[str, str]:
    old = revision(repo, "default@-")
    change = revision(repo, "default@-", "change_id")
    jj(repo, "describe", "-r", "default@-", "-m", "rewritten base")
    workspace = repo / ".workspaces/resurrector"
    jj(workspace, "workspace", "update-stale")
    jj(workspace, "new", old)
    operation = jj(repo, "op", "log", "--no-graph", "-n", "1", "-T", "id").stdout
    return change, operation


@pytest.mark.parametrize("command", ["refresh", "integrate", "claim", "drop", "start"])
def test_foreign_divergence_stops_before_mutation(tmp_path: Path, command: str) -> None:
    repo = init_repo(tmp_path)
    workflow(repo, "start", "resurrector")
    workflow(repo, "start", "target")
    change, operation = resurrect(repo)
    before = revision(repo, "default@")
    result = workflow(repo, command, "target", check=False)
    assert result.returncode == 69
    assert change[:8] in result.stderr
    assert operation[:12] in result.stderr
    assert "resurrector" in result.stderr
    assert "jj --no-pager new" in result.stderr
    assert "harmony" in result.stderr
    assert revision(repo, "default@") == before


@pytest.mark.parametrize("conflicting_parent", [False, True])
def test_update_stale_repairs_only_the_proven_dirty_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    conflicting_parent: bool,
) -> None:
    repo = init_repo(tmp_path)
    workflow(repo, "start", "owner")
    owner = repo / ".workspaces/owner"
    (owner / "work.txt").write_text("banked\n")
    jj(owner, "describe", "-m", "in progress")
    (repo / "new.txt").write_text("new parent\n")
    if conflicting_parent:
        (repo / "work.txt").write_text("upstream work\n")
    jj(repo, "commit", "-m", "advance")
    lifecycle = Lifecycle(cwd=repo)
    lifecycle.bank_workspaces()
    run = lifecycle.jj.run
    injected = False

    def edit_during_rewrite(*args: str, **kwargs: object):
        nonlocal injected
        if args[0] == "rebase" and not injected:
            injected = True
            (owner / "work.txt").write_text("banked\nlate edit\n")
        return run(*args, **kwargs)

    monkeypatch.setattr(lifecycle.jj, "run", edit_during_rewrite)
    if conflicting_parent:
        with pytest.raises(KataError, match="repaired edits in owner conflict"):
            lifecycle._rewrite("rebase", "-r", "owner@", "-d", "default@-", cwd=repo)
        assert "late edit" in (owner / "work.txt").read_text()
        assert not revision(repo, "divergent()")
        assert revision(repo, "owner@ & conflicts()")
        return
    lifecycle._rewrite("rebase", "-r", "owner@", "-d", "default@-", cwd=repo)
    assert injected
    assert (owner / "work.txt").read_text() == "banked\nlate edit\n"
    assert (owner / "new.txt").read_text() == "new parent\n"
    assert not revision(repo, "divergent()")
    assert "repaired update-stale fork of owner@" in capsys.readouterr().err
    jj(owner, "st")


def test_unrecognized_fork_reports_owner_without_abandoning(tmp_path: Path) -> None:
    repo = init_repo(tmp_path)
    workflow(repo, "start", "owner")
    owner = repo / ".workspaces/owner"
    (owner / "work.txt").write_text("banked\n")
    jj(owner, "describe", "-m", "in progress")
    bank = revision(repo, "owner@")
    (owner / "work.txt").write_text("late edit\n")
    jj(repo, "rebase", "-r", "owner@", "-d", "root()")
    rebased = revision(repo, "owner@")
    lifecycle = Lifecycle(cwd=repo)
    with pytest.raises(DivergenceStop, match="owned by owner"):
        lifecycle._update_rewritten_workspace("owner", bank, rebased, "not-katas-op")
    assert (
        len(
            jj(
                repo,
                "log",
                "--no-graph",
                "-r",
                "divergent()",
                "-T",
                'commit_id ++ "\\n"',
            ).stdout.splitlines()
        )
        == 2
    )
    copies = Lifecycle(cwd=repo).divergence.copies()
    assert any(
        jj(repo, "file", "show", "-r", copy["commit_id"], "work.txt").stdout
        == "late edit\n"
        for versions in copies.values()
        for copy in versions
    )


def test_immutable_copies_warn_and_allow_clean_work(tmp_path: Path) -> None:
    repo = init_repo(tmp_path)
    workflow(repo, "start", "resurrector")
    change, _ = resurrect(repo)
    versions = Lifecycle(cwd=repo).divergence.copies()[change]
    for index, version in enumerate(versions):
        jj(repo, "tag", "set", f"published-{index}", "-r", version["commit_id"])
    result = workflow(repo, "start", "allowed")
    assert "immutable divergence" in result.stderr
    assert change[:8] in result.stderr
    assert (repo / ".workspaces/allowed").is_dir()


def test_refresh_updates_only_rewritten_workspaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = init_repo(tmp_path)
    workflow(repo, "start", "target")
    workflow(repo, "start", "unrelated")
    (repo / "advance.txt").write_text("advance\n")
    jj(repo, "commit", "-m", "advance")
    lifecycle = Lifecycle(cwd=repo)
    run = lifecycle.jj.run
    updates = []

    def record(*args: str, **kwargs: object):
        if args[:2] == ("workspace", "update-stale"):
            updates.append(kwargs["cwd"])
        return run(*args, **kwargs)

    monkeypatch.setattr(lifecycle.jj, "run", record)
    lifecycle.refresh("target")
    assert updates == [repo / ".workspaces/target"]
    updates.clear()
    lifecycle.refresh("target")
    assert not updates


def test_integrate_leaves_other_feature_local_workspaces_unrewritten(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path)
    (repo / "jjkata.toml").write_text(
        '[items]\ndriver = "kanban"\nvisibility = "feature"\n'
    )
    for slug in ("target", "bystander"):
        add_ticket(repo, slug)
    for slug in ("target", "bystander"):
        workflow(repo, "claim", slug)
        workspace = repo / ".workspaces" / slug
        (workspace / f"{slug}.txt").write_text(f"{slug}\n")
        jj(workspace, "commit", "-m", f"feat: {slug}")
    bystander = repo / ".workspaces/bystander"
    (bystander / "open.txt").write_text("edit in flight\n")
    # Snapshot the open edit now, so that banking it is not what moves the ID.
    jj(bystander, "st")
    before = revision(repo, "bystander@")
    (repo / "advance.txt").write_text("advance\n")
    jj(repo, "commit", "-m", "advance")

    workflow(repo, "refresh", "target")
    assert revision(repo, "bystander@") == before
    workflow(repo, "integrate", "target")

    assert (repo / "docs/tickets/done/target.md").is_file()
    assert revision(repo, "bystander@") == before
    assert (bystander / "open.txt").read_text() == "edit in flight\n"


def test_concurrent_resurrection_stops_after_rewrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = init_repo(tmp_path)
    workflow(repo, "start", "resurrector")
    workflow(repo, "start", "target")
    old = revision(repo, "default@-")
    jj(repo, "describe", "-r", "default@-", "-m", "rewritten base")
    for name in ("resurrector", "target"):
        jj(repo / ".workspaces" / name, "workspace", "update-stale")
    (repo / "advance.txt").write_text("advance\n")
    jj(repo, "commit", "-m", "advance")
    lifecycle = Lifecycle(cwd=repo)
    run = lifecycle.jj.run
    rewrites = []

    def resurrect_after_rebase(*args: str, **kwargs: object):
        result = run(*args, **kwargs)
        if args[0] == "rebase":
            rewrites.append(args)
            jj(repo / ".workspaces/resurrector", "new", old)
        return result

    monkeypatch.setattr(lifecycle.jj, "run", resurrect_after_rebase)
    with pytest.raises(DivergenceStop, match="resurrector"):
        lifecycle.refresh("target")
    assert len(rewrites) == 1
