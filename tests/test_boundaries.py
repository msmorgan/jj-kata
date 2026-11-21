from __future__ import annotations

from pathlib import Path

import pytest
from test_orientation import (
    CURRENT_BOUNDARIES,
    LEGACY_BOUNDARIES,
    PREVIOUS_BOUNDARIES,
    install_boundaries,
)
from test_workflow import jj, workflow

from jj_kata.boundaries import boundaries_installed


def init_bare_repo(tmp_path: Path, name: str = "repo") -> Path:
    repo = tmp_path / name
    repo.mkdir(parents=True)
    jj(repo, "git", "init", "--colocate")
    (repo / ".gitignore").write_text("*.tmp\n")
    (repo / "base.txt").write_text("base\n")
    jj(repo, "commit", "-m", "base")
    return repo


@pytest.mark.parametrize(
    "aliases",
    [CURRENT_BOUNDARIES, PREVIOUS_BOUNDARIES, LEGACY_BOUNDARIES],
    ids=["current", "previous", "legacy"],
)
def test_lifecycle_accepts_every_sensei_boundary_generation(
    tmp_path: Path, aliases: list[tuple[str, str]]
) -> None:
    repo = init_bare_repo(tmp_path)
    install_boundaries(repo, aliases)

    started = workflow(repo, "start", "feature-a")
    workspace = Path(started.stdout.strip())
    (workspace / "feature.txt").write_text("done\n")
    jj(workspace, "commit", "-m", "feat: feature-a")

    workflow(workspace, "refresh")
    workflow(workspace, "integrate")
    workflow(repo, "drop", "feature-a")

    assert (repo / "feature.txt").read_text() == "done\n"
    assert not workspace.exists()


def test_upgraded_boundaries_remain_accepted_with_prior_helper_aliases(
    tmp_path: Path,
) -> None:
    """Upgrading via jj-sensei overwrites immutable_heads() and adds
    protected_working_copies() without pruning older helper aliases."""
    repo = init_bare_repo(tmp_path)
    install_boundaries(repo, PREVIOUS_BOUNDARIES)
    install_boundaries(repo, CURRENT_BOUNDARIES)

    config = jj(repo, "config", "list", "--repo").stdout
    assert boundaries_installed(config)
    workflow(repo, "start", "upgraded")


def test_partial_or_altered_protected_working_copies_is_rejected(
    tmp_path: Path,
) -> None:
    repo = init_bare_repo(tmp_path)
    install_boundaries(
        repo,
        [
            ('revset-aliases."protected_working_copies()"', "none()"),
            (
                'revset-aliases."immutable_heads()"',
                "builtin_immutable_heads() | protected_working_copies()",
            ),
        ],
    )

    config = jj(repo, "config", "list", "--repo").stdout
    assert not boundaries_installed(config)

    result = workflow(repo, "start", "unsafe", check=False)
    assert result.returncode == 2
    assert "needs its teacher" in result.stderr
