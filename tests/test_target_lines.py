from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KATA = ROOT / "scripts" / "kata"
TEST_CONFIG_HOME = Path(os.environ["XDG_CONFIG_HOME"])


def run(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    process = subprocess.run(
        [*args],
        cwd=cwd,
        text=True,
        capture_output=True,
        env={
            **os.environ,
            "NO_COLOR": "1",
            "JJ_KATA_LOCK_TIMEOUT": "5",
            "XDG_CONFIG_HOME": str(TEST_CONFIG_HOME),
        },
        check=False,
    )
    if check and process.returncode:
        raise AssertionError(
            f"command failed ({process.returncode}): {' '.join(args)}\n"
            f"stdout:\n{process.stdout}\nstderr:\n{process.stderr}"
        )
    return process


def jj(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run(cwd, "jj", "--no-pager", *args, check=check)


def kata(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run(cwd, str(KATA), *args, check=check)


def init_repo(tmp_path: Path, config: str = "") -> Path:
    repo = tmp_path / "myproj"
    repo.mkdir(parents=True)
    jj(repo, "git", "init", "--colocate")
    jj(
        repo,
        "config",
        "set",
        "--repo",
        'revset-aliases."all_if_any(rev)"',
        "descendants(ancestors(rev))",
    )
    jj(
        repo,
        "config",
        "set",
        "--repo",
        'revset-aliases."immutable_heads()"',
        "builtin_immutable_heads() | ((working_copies() ~ @) & "
        "all_if_any(default@ ~ @))",
    )
    (repo / ".gitignore").write_text("*.tmp\n")
    (repo / "base.txt").write_text("base\n")
    if config:
        (repo / "kata.toml").write_text(config)
    jj(repo, "commit", "-m", "base")
    return repo


def add_line(repo: Path, name: str = "site") -> Path:
    """Give ``repo`` a line that shares no history with default's.

    This is what a user does before declaring the line: Kata never creates one.
    """
    workspace = repo.parent / name
    jj(repo, "workspace", "add", "--name", name, str(workspace), "-r", "root()")
    (workspace / "index.html").write_text("<h1>site</h1>\n")
    jj(workspace, "commit", "-m", f"{name}: first page")
    return workspace


def commit_ids(repo: Path, revset: str) -> list[str]:
    return jj(
        repo, "log", "--no-graph", "-r", revset, "-T", 'commit_id ++ "\\n"'
    ).stdout.split()


def workspaces(repo: Path) -> list[str]:
    return jj(repo, "workspace", "list", "-T", 'name ++ "\\n"').stdout.split()


@pytest.mark.parametrize(
    "lines",
    ['"site"', "[1]", '["bad/name"]', '["site", ""]', '["default"]'],
)
def test_an_illegal_lines_declaration_is_a_configuration_error(
    tmp_path: Path, lines: str
) -> None:
    repo = init_repo(tmp_path, f"lines = {lines}\n")

    result = kata(repo, "start", "feature-a", check=False)

    assert result.returncode == 2
    assert "lines" in result.stderr
    assert "Traceback" not in result.stderr
    assert workspaces(repo) == ["default"]


def test_a_declared_line_needs_no_workspace_until_a_command_uses_it(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')

    kata(repo, "start", "feature-a")
    kata(repo, "refresh", "--all")

    assert workspaces(repo) == ["default", "feature-a"]


def test_refresh_all_skips_a_declared_line(tmp_path: Path) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')
    add_line(repo)
    kata(repo, "start", "feature-a")
    (repo / "trunk.txt").write_text("trunk moved\n")
    jj(repo, "commit", "-m", "trunk: move")
    line = commit_ids(repo, "::site@")

    result = kata(repo, "refresh", "--all")

    assert commit_ids(repo, "::site@") == line
    assert "refreshed 1 workspace(s); 0 already current" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        ("start", "site"),
        ("refresh", "site"),
        ("integrate", "site"),
        ("drop", "site"),
        ("drop", "site", "--force"),
    ],
)
def test_default_refuses_to_treat_a_declared_line_as_a_feature(
    tmp_path: Path, command: tuple[str, ...]
) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')
    workspace = add_line(repo)
    (workspace / "draft.html").write_text("in flight\n")
    jj(workspace, "commit", "-m", "site: draft")
    before = commit_ids(repo, "all()")

    result = kata(repo, *command, check=False)

    assert result.returncode == 2
    assert "'site' is a declared line" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert workspaces(repo) == ["default", "site"]
    assert (workspace / "draft.html").is_file()


@pytest.mark.parametrize("command", ["refresh", "integrate", "archive"])
def test_a_declared_line_refuses_to_treat_itself_as_a_feature(
    tmp_path: Path, command: str
) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')
    workspace = add_line(repo)
    before = commit_ids(repo, "all()")

    result = kata(workspace, command, check=False)

    assert result.returncode == 2
    assert "'site' is a declared line" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert not jj(repo, "bookmark", "list").stdout


def test_start_refuses_the_name_of_a_line_that_has_no_workspace_yet(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')

    result = kata(repo, "start", "site", check=False)

    assert result.returncode == 2
    assert "'site' is a declared line" in result.stderr
    assert workspaces(repo) == ["default"]
    assert not (repo / ".workspaces/site").exists()


def board_repo(tmp_path: Path) -> Path:
    repo = init_repo(tmp_path, 'lines = ["release"]\n\n[items]\ndriver = "kanban"\n')
    ticket = repo / "docs/tickets/planned/tkt.md"
    ticket.parent.mkdir(parents=True)
    ticket.write_text("# tkt\n")
    jj(repo, "commit", "-m", "tickets: add tkt")
    return repo


def release_line(repo: Path) -> Path:
    """Fork a declared line from default's history, as a release line is.

    Its tree therefore carries its own copy of the board.
    """
    workspace = repo.parent / "release"
    jj(repo, "workspace", "add", "--name", "release", str(workspace), "-r", "default@-")
    return workspace


def start_ticket_by_hand(workspace: Path) -> None:
    """Move the ticket into WIP in ``workspace`` without a claim."""
    wip = workspace / "docs/tickets/wip"
    wip.mkdir(parents=True)
    (workspace / "docs/tickets/planned/tkt.md").rename(wip / "tkt.md")
    jj(workspace, "commit", "-m", "tickets: start tkt on the release line")


def test_a_declared_line_owns_no_items(tmp_path: Path) -> None:
    repo = board_repo(tmp_path)
    start_ticket_by_hand(release_line(repo))

    listed = kata(repo, "kanban", "wip")
    ready = kata(repo, "kanban", "ready")
    kata(repo, "claim", "tkt")

    assert listed.stdout == ""
    assert ready.stdout.splitlines() == ["tkt (planned)"]
    assert (repo / ".workspaces/tkt/docs/tickets/wip/tkt.md").is_file()


@pytest.mark.parametrize("entry", ["into", "inside"])
def test_claim_refuses_to_claim_into_a_declared_line(
    tmp_path: Path, entry: str
) -> None:
    repo = board_repo(tmp_path)
    workspace = release_line(repo)
    before = commit_ids(repo, "all()")

    if entry == "into":
        result = kata(repo, "claim", "tkt", "--into", "release", check=False)
    else:
        result = kata(workspace, "claim", "tkt", check=False)

    assert result.returncode == 2
    assert "'release' is a declared line" in result.stderr
    assert commit_ids(repo, "all()") == before


def line_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')
    return repo, add_line(repo)


def on_line(repo: Path, line: str, name: str) -> Path:
    """Put a workspace named for ``line`` at the line's tip."""
    workspace = repo / ".workspaces" / f"{line}+{name}"
    workspace.parent.mkdir(exist_ok=True)
    jj(repo, "workspace", "add", str(workspace), "-r", f"{line}@-")
    return workspace


def commit_file(workspace: Path, name: str, message: str) -> None:
    (workspace / name).write_text(f"{name}\n")
    jj(workspace, "commit", "-m", message)


def subjects(repo: Path, revset: str) -> list[str]:
    template = 'description.first_line() ++ "\\n"'
    log = jj(repo, "log", "--no-graph", "-r", revset, "-T", template)
    return log.stdout.splitlines()


def description(repo: Path, revset: str) -> str:
    (subject,) = subjects(repo, revset)
    return subject


def test_start_onto_a_declared_line_forks_from_that_line(tmp_path: Path) -> None:
    repo, _ = line_repo(tmp_path)

    result = kata(repo, "start", "fix", "--onto", "site")

    workspace = repo / ".workspaces/site+fix"
    assert Path(result.stdout.strip()) == workspace
    assert workspaces(repo) == ["default", "site", "site+fix"]
    assert commit_ids(repo, "site+fix@-") == commit_ids(repo, "site@-")
    assert (workspace / "index.html").is_file()
    assert not (workspace / "base.txt").exists()
    assert "is not in the new workspace" not in result.stderr


def test_start_onto_default_is_a_plain_start(tmp_path: Path) -> None:
    repo, _ = line_repo(tmp_path)

    result = kata(repo, "start", "fix", "--onto", "default")

    assert Path(result.stdout.strip()) == repo / ".workspaces/fix"
    assert workspaces(repo) == ["default", "fix", "site"]
    assert commit_ids(repo, "fix@-") == commit_ids(repo, "default@-")


def test_start_forks_from_the_target_tip_whatever_jj_would_choose(
    tmp_path: Path,
) -> None:
    """Since jj 0.48, ``jj workspace add`` without ``-r`` forks from
    ``revsets.workspace-add``, by default the closest immutable ancestor of
    ``@``, where older versions forked from ``@-``. Kata names the revision."""
    repo, _ = line_repo(tmp_path)
    jj(repo, "config", "set", "--repo", "revsets.workspace-add", "root()")

    kata(repo, "start", "fix")
    kata(repo, "start", "fix", "--onto", "site")

    assert commit_ids(repo, "fix@-") == commit_ids(repo, "default@-")
    assert commit_ids(repo, "site+fix@-") == commit_ids(repo, "site@-")


def test_start_onto_a_line_runs_the_provision_hook(tmp_path: Path) -> None:
    repo = init_repo(
        tmp_path, 'lines = ["site"]\nprovision_hook = "scripts/provision-workspace"\n'
    )
    add_line(repo)
    marker = tmp_path / "provisioned.txt"
    hook = repo / "scripts/provision-workspace"
    hook.parent.mkdir()
    hook.write_text(f'#!/bin/sh\necho "$1" > {marker}\n')
    hook.chmod(0o755)

    kata(repo, "start", "fix", "--onto", "site")

    assert marker.read_text().strip() == str(repo / ".workspaces/site+fix")


def test_start_onto_a_line_reports_the_work_it_forked_below(tmp_path: Path) -> None:
    repo, site = line_repo(tmp_path)
    (site / "draft.html").write_text("in flight\n")

    result = kata(repo, "start", "fix", "--onto", "site")

    assert "forked from site@-" in result.stderr
    assert "site@ (uncommitted changes) is not in the new workspace" in result.stderr
    assert not (repo / ".workspaces/site+fix/draft.html").exists()


@pytest.mark.parametrize("onto", ["nowhere", "site+fix", "bad/name", ""])
def test_start_refuses_a_target_that_is_no_line(tmp_path: Path, onto: str) -> None:
    repo, _ = line_repo(tmp_path)
    before = workspaces(repo)

    result = kata(repo, "start", "fix", "--onto", onto, check=False)

    assert result.returncode == 2
    assert f"--onto names {onto!r}" in result.stderr
    assert "or a live feature workspace" in result.stderr
    assert workspaces(repo) == before


def test_start_refuses_a_line_that_has_no_workspace(tmp_path: Path) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')

    result = kata(repo, "start", "fix", "--onto", "site", check=False)

    assert result.returncode == 2
    assert "no workspace is named 'site'" in result.stderr
    assert workspaces(repo) == ["default"]
    assert not (repo / ".workspaces/site+fix").exists()


def test_start_refuses_a_line_workspace_without_a_directory(tmp_path: Path) -> None:
    repo, site = line_repo(tmp_path)
    shutil.rmtree(site)

    result = kata(repo, "start", "fix", "--onto", "site", check=False)

    assert result.returncode == 2
    assert f"the site line's workspace has no directory at {site}" in result.stderr
    assert "`jj workspace add --name site PATH -r REVISION`" in result.stderr
    assert workspaces(repo) == ["default", "site"]
    assert not (repo / ".workspaces/site+fix").exists()


def test_start_names_a_line_that_has_no_committed_change(tmp_path: Path) -> None:
    repo = init_repo(tmp_path, 'lines = ["site"]\n')
    jj(
        repo,
        "workspace",
        "add",
        "--name",
        "site",
        str(tmp_path / "site"),
        "-r",
        "root()",
    )

    result = kata(repo, "start", "fix", "--onto", "site", check=False)

    assert result.returncode == 2
    assert "the site line has no committed change" in result.stderr
    assert "in the site workspace" in result.stderr
    assert workspaces(repo) == ["default", "site"]


@pytest.mark.parametrize("onto", ["release", "default"])
def test_claim_refuses_onto(tmp_path: Path, onto: str) -> None:
    repo = board_repo(tmp_path)
    release_line(repo)

    result = kata(repo, "claim", "tkt", "--onto", onto, check=False)

    assert result.returncode == 2
    assert "claims stay on the default line" in result.stderr
    assert "usage:" not in result.stderr
    assert workspaces(repo) == ["default", "release"]
    assert (repo / "docs/tickets/planned/tkt.md").is_file()


def test_a_workspace_lives_its_whole_life_on_an_unrelated_line(tmp_path: Path) -> None:
    repo, site = line_repo(tmp_path)
    kata(repo, "start", "bystander")
    commit_file(repo / ".workspaces/bystander", "feature.txt", "feat: bystander")
    kata(repo, "start", "sibling", "--onto", "site")
    commit_file(repo / ".workspaces/site+sibling", "sibling.html", "site: sibling")
    others = "::default@ | ::bystander@ | ::site+sibling@"
    untouched = commit_ids(repo, others)

    kata(repo, "start", "fix", "--onto", "site")
    workspace = repo / ".workspaces/site+fix"
    commit_file(workspace, "fix.html", "site: fix")
    commit_file(site, "news.html", "site: news")
    behind = kata(repo, "integrate", "site+fix", check=False)
    kata(repo, "refresh", "site+fix")
    kata(repo, "integrate", "site+fix")
    kata(repo, "drop", "site+fix")

    assert behind.returncode == 2
    assert subjects(repo, "::site@- ~ root()") == [
        "site: fix",
        "site: news",
        "site: first page",
    ]
    assert (site / "fix.html").is_file()
    assert not jj(site, "diff", "--name-only").stdout
    assert workspaces(repo) == ["bystander", "default", "site", "site+sibling"]
    assert not workspace.exists()
    assert commit_ids(repo, others) == untouched


def test_start_takes_one_segment_as_the_name(tmp_path: Path) -> None:
    repo, _ = line_repo(tmp_path)

    result = kata(repo, "start", "site+fix", check=False)

    assert result.returncode == 2
    assert "kata writes '+' itself" in result.stderr
    assert workspaces(repo) == ["default", "site"]


def test_claim_takes_one_segment_as_the_name(tmp_path: Path) -> None:
    repo = board_repo(tmp_path)
    release_line(repo)

    result = kata(repo, "claim", "tkt", "--name", "release+fix", check=False)

    assert result.returncode == 2
    assert "kata writes '+' itself" in result.stderr
    assert workspaces(repo) == ["default", "release"]
    assert (repo / "docs/tickets/planned/tkt.md").is_file()


@pytest.mark.parametrize("where", ["default", "inside"])
def test_refresh_rebases_a_workspace_onto_its_own_line(
    tmp_path: Path, where: str
) -> None:
    repo, site = line_repo(tmp_path)
    workspace = on_line(repo, "site", "fix")
    commit_file(workspace, "fix.html", "site: fix")
    commit_file(site, "news.html", "site: news")

    if where == "default":
        result = kata(repo, "refresh", "site+fix")
    else:
        result = kata(workspace, "refresh")

    assert "refreshed site+fix" in result.stderr
    assert commit_ids(repo, "site+fix@--") == commit_ids(repo, "site@-")
    assert (workspace / "news.html").is_file()
    assert not (workspace / "base.txt").exists()


def test_refresh_all_refreshes_each_workspace_against_its_own_target(
    tmp_path: Path,
) -> None:
    repo, site = line_repo(tmp_path)
    kata(repo, "start", "feature-a")
    commit_file(repo / ".workspaces/feature-a", "feature.txt", "feat: a")
    commit_file(on_line(repo, "site", "fix"), "fix.html", "site: fix")
    commit_file(repo, "trunk.txt", "trunk: move")
    commit_file(site, "news.html", "site: news")
    lines = commit_ids(repo, "::default@- | ::site@-")

    result = kata(repo, "refresh", "--all")

    assert "refreshed 2 workspace(s); 0 already current" in result.stderr
    assert commit_ids(repo, "feature-a@--") == commit_ids(repo, "default@-")
    assert commit_ids(repo, "site+fix@--") == commit_ids(repo, "site@-")
    assert commit_ids(repo, "::default@- | ::site@-") == lines


def test_integrate_refuses_a_workspace_behind_its_line(tmp_path: Path) -> None:
    repo, site = line_repo(tmp_path)
    commit_file(on_line(repo, "site", "fix"), "fix.html", "site: fix")
    commit_file(site, "news.html", "site: news")
    before = commit_ids(repo, "all()")

    result = kata(repo, "integrate", "site+fix", check=False)

    assert result.returncode == 2
    assert "site+fix is behind site" in result.stderr
    assert commit_ids(repo, "all()") == before


@pytest.mark.parametrize("where", ["default", "inside"])
def test_integrate_folds_a_workspace_into_its_line(tmp_path: Path, where: str) -> None:
    repo, site = line_repo(tmp_path)
    workspace = on_line(repo, "site", "fix")
    commit_file(workspace, "fix.html", "site: fix")
    line = commit_ids(repo, "::site@-")
    default = commit_ids(repo, "::default@")

    if where == "default":
        kata(repo, "integrate", "site+fix")
    else:
        kata(workspace, "integrate")

    assert description(repo, "site@-") == "site: fix"
    assert commit_ids(repo, "::site@--") == line
    assert commit_ids(repo, "site+fix@-") == commit_ids(repo, "site@-")
    assert commit_ids(repo, "::default@") == default
    assert (site / "fix.html").is_file()
    assert not jj(site, "diff", "--name-only").stdout


def test_integrate_keeps_an_unsnapshotted_edit_in_the_line_workspace(
    tmp_path: Path,
) -> None:
    repo, site = line_repo(tmp_path)
    commit_file(on_line(repo, "site", "fix"), "fix.html", "site: fix")
    (site / "draft.html").write_text("in flight\n")

    kata(repo, "integrate", "site+fix")

    assert (site / "draft.html").read_text() == "in flight\n"
    assert (site / "fix.html").is_file()
    assert jj(site, "diff", "--name-only").stdout.split() == ["draft.html"]
    assert description(repo, "site@-") == "site: fix"


def test_integrate_names_a_merged_line(tmp_path: Path) -> None:
    repo, site = line_repo(tmp_path)
    commit_file(on_line(repo, "site", "fix"), "fix.html", "site: fix")
    jj(site, "describe", "-m", "side a")
    jj(site, "new", "@-", "-m", "side b")
    jj(site, "new", "@", 'description(substring:"side a")', "-m", "site: merge")

    result = kata(repo, "integrate", "site+fix", check=False)

    assert result.returncode == 2
    assert "site@ is a merge; the site line must be linear" in result.stderr


def test_integrate_refuses_a_line_workspace_without_a_directory(
    tmp_path: Path,
) -> None:
    repo, site = line_repo(tmp_path)
    commit_file(on_line(repo, "site", "fix"), "fix.html", "site: fix")
    shutil.rmtree(site)
    before = commit_ids(repo, "all()")

    result = kata(repo, "integrate", "site+fix", check=False)

    assert result.returncode == 2
    assert f"the site line's workspace has no directory at {site}" in result.stderr
    assert commit_ids(repo, "all()") == before


def test_archive_backs_a_workspace_out_to_its_line(tmp_path: Path) -> None:
    repo, _ = line_repo(tmp_path)
    workspace = on_line(repo, "site", "fix")
    commit_file(workspace, "fix.html", "site: fix")

    kata(workspace, "archive")

    assert description(repo, 'bookmarks(exact:"archive-site+fix")') == "site: fix"
    assert commit_ids(repo, "site+fix@-") == commit_ids(repo, "site@-")
    assert not (workspace / "fix.html").exists()


def test_drop_abandons_only_what_a_workspace_added_to_its_line(
    tmp_path: Path,
) -> None:
    repo, _ = line_repo(tmp_path)
    workspace = on_line(repo, "site", "fix")
    commit_file(workspace, "fix.html", "site: fix")
    line = commit_ids(repo, "::site@")

    refused = kata(repo, "drop", "site+fix", check=False)
    kata(repo, "drop", "site+fix", "--force")

    assert refused.returncode == 2
    assert "site+fix has un-integrated work" in refused.stderr
    assert commit_ids(repo, "::site@") == line
    assert not commit_ids(repo, 'description(substring:"site: fix")')
    assert workspaces(repo) == ["default", "site"]
    assert not workspace.exists()


def stray(repo: Path) -> Path:
    """Make a workspace whose name gives it a target that is no line.

    No workspace is named ``gone``, and ``lines`` does not declare it.
    """
    workspace = repo / ".workspaces/gone+part"
    workspace.parent.mkdir(exist_ok=True)
    jj(repo, "workspace", "add", str(workspace), "-r", "@-")
    commit_file(workspace, "part.txt", "feat: part")
    return workspace


@pytest.mark.parametrize(
    "command",
    [
        ("refresh", "gone+part"),
        ("integrate", "gone+part"),
        ("drop", "gone+part"),
        ("drop", "gone+part", "--force"),
        ("claim", "tkt", "--into", "gone+part"),
    ],
)
def test_default_refuses_a_workspace_whose_target_is_no_line(
    tmp_path: Path, command: tuple[str, ...]
) -> None:
    repo = board_repo(tmp_path)
    workspace = stray(repo)
    before = commit_ids(repo, "all()")

    result = kata(repo, *command, check=False)

    assert result.returncode == 2
    assert "'gone+part' targets 'gone'" in result.stderr
    assert "or a live feature workspace" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert (workspace / "part.txt").is_file()


@pytest.mark.parametrize(
    "command", [("refresh",), ("integrate",), ("archive",), ("claim", "tkt")]
)
def test_a_workspace_whose_target_is_no_line_refuses_its_own_commands(
    tmp_path: Path, command: tuple[str, ...]
) -> None:
    repo = board_repo(tmp_path)
    workspace = stray(repo)
    before = commit_ids(repo, "all()")

    result = kata(workspace, *command, check=False)

    assert result.returncode == 2
    assert "or a live feature workspace" in result.stderr
    assert commit_ids(repo, "all()") == before


def test_refresh_all_leaves_a_workspace_whose_target_is_no_line(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path)
    stray(repo)
    kata(repo, "start", "feature-a")
    commit_file(repo, "trunk.txt", "trunk: move")
    before = commit_ids(repo, "gone+part@")

    result = kata(repo, "refresh", "--all")

    assert "leaving gone+part untouched" in result.stderr
    assert "refreshed 1 workspace(s); 0 already current" in result.stderr
    assert commit_ids(repo, "gone+part@") == before


def test_claim_passes_over_a_workspace_whose_target_is_no_line(
    tmp_path: Path,
) -> None:
    repo = board_repo(tmp_path)
    stray(repo)

    kata(repo, "claim", "tkt")

    assert (repo / ".workspaces/tkt/docs/tickets/wip/tkt.md").is_file()
    assert kata(repo, "kanban", "wip").stdout.splitlines() == ["tkt (wip) [tkt]"]


@pytest.mark.parametrize(
    "command",
    [
        ("refresh", "site+fix"),
        ("integrate", "site+fix"),
        ("drop", "site+fix"),
        ("drop", "site+fix", "--force"),
    ],
)
def test_commands_refuse_a_workspace_whose_line_has_no_workspace(
    tmp_path: Path, command: tuple[str, ...]
) -> None:
    repo, _ = line_repo(tmp_path)
    workspace = on_line(repo, "site", "fix")
    commit_file(workspace, "fix.html", "site: fix")
    jj(repo, "workspace", "forget", "site")
    before = commit_ids(repo, "all()")

    result = kata(repo, *command, check=False)

    assert result.returncode == 2
    assert "no workspace is named 'site'" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert (workspace / "fix.html").is_file()


@pytest.mark.parametrize("command", ["refresh", "integrate", "archive"])
def test_a_workspace_refuses_its_own_commands_when_its_line_has_no_workspace(
    tmp_path: Path, command: str
) -> None:
    repo, _ = line_repo(tmp_path)
    workspace = on_line(repo, "site", "fix")
    commit_file(workspace, "fix.html", "site: fix")
    jj(repo, "workspace", "forget", "site")
    before = commit_ids(repo, "all()")

    result = kata(workspace, command, check=False)

    assert result.returncode == 2
    assert "no workspace is named 'site'" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert not jj(repo, "bookmark", "list").stdout


@pytest.mark.parametrize("entry", ["into", "inside"])
def test_claim_refuses_a_workspace_on_a_declared_line(
    tmp_path: Path, entry: str
) -> None:
    repo = board_repo(tmp_path)
    release_line(repo)
    workspace = on_line(repo, "release", "fix")
    before = commit_ids(repo, "all()")

    if entry == "into":
        result = kata(repo, "claim", "tkt", "--into", "release+fix", check=False)
    else:
        result = kata(workspace, "claim", "tkt", check=False)

    assert result.returncode == 2
    assert "claims stay on the default line" in result.stderr
    assert commit_ids(repo, "all()") == before
    assert (workspace / "docs/tickets/planned/tkt.md").is_file()


def test_a_workspace_on_a_declared_line_owns_no_items(tmp_path: Path) -> None:
    repo = board_repo(tmp_path)
    release_line(repo)
    workspace = on_line(repo, "release", "fix")
    start_ticket_by_hand(workspace)

    listed = kata(repo, "kanban", "wip")
    ready = kata(repo, "kanban", "ready")
    returned = kata(repo, "drop", "release+fix", "--return-items", check=False)
    kata(repo, "claim", "tkt")

    assert listed.stdout == ""
    assert ready.stdout.splitlines() == ["tkt (planned)"]
    assert returned.returncode == 2
    assert "'release+fix' owns no work items" in returned.stderr
    assert (workspace / "docs/tickets/wip/tkt.md").is_file()
    assert (repo / ".workspaces/tkt/docs/tickets/wip/tkt.md").is_file()


def test_ticket_files_on_a_declared_line_are_ordinary_files(tmp_path: Path) -> None:
    repo = board_repo(tmp_path)
    release = release_line(repo)
    workspace = on_line(repo, "release", "fix")
    start_ticket_by_hand(workspace)

    kata(repo, "refresh", "release+fix")
    kata(repo, "integrate", "release+fix")

    assert description(repo, "release@-") == "tickets: start tkt on the release line"
    assert (release / "docs/tickets/wip/tkt.md").is_file()
    assert not (release / "docs/tickets/done").exists()
