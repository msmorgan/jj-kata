from __future__ import annotations

import os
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
