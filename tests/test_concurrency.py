from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from jj_kata.errors import KataError
from jj_kata.lifecycle import Lifecycle

ROOT = Path(__file__).resolve().parent.parent
KATA = ROOT / "scripts" / "kata"
WORKTREE_CREATE = ROOT / "hooks" / "worktree_create.py"
WORKTREE_REMOVE = ROOT / "hooks" / "worktree_remove.py"
TEST_CONFIG_HOME = Path(os.environ["XDG_CONFIG_HOME"])


def environment(config_home: Path, **overrides: str) -> dict[str, str]:
    return {
        **os.environ,
        "NO_COLOR": "1",
        "JJ_KATA_LOCK_TIMEOUT": "5",
        "XDG_CONFIG_HOME": str(config_home),
        **overrides,
    }


def run(
    cwd: Path,
    *args: str | Path,
    check: bool = True,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    process = subprocess.run(
        [*map(str, args)],
        cwd=cwd,
        text=True,
        input=input_text,
        capture_output=True,
        env=env or environment(TEST_CONFIG_HOME),
        check=False,
    )
    if check and process.returncode:
        raise AssertionError(
            f"command failed ({process.returncode}): {' '.join(map(str, args))}\n"
            f"stdout:\n{process.stdout}\nstderr:\n{process.stderr}"
        )
    return process


def jj(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run(cwd, "jj", "--no-pager", *args, check=check)


def kata(
    cwd: Path,
    config_home: Path,
    *args: str,
    check: bool = True,
    **env_overrides: str,
) -> subprocess.CompletedProcess[str]:
    return run(
        cwd,
        KATA,
        *args,
        check=check,
        env=environment(config_home, **env_overrides),
    )


def init_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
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
    (repo / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    jj(repo, "commit", "-m", "base")
    return repo, TEST_CONFIG_HOME


def add_ticket(repo: Path, slug: str) -> None:
    (repo / "kata.toml").write_text('[items]\ndriver = "kanban"\n', encoding="utf-8")
    planned = repo / "docs/tickets/planned"
    planned.mkdir(parents=True)
    (planned / f"{slug}.md").write_text(f"# {slug}\n", encoding="utf-8")
    jj(repo, "commit", "-m", f"tickets: add {slug}")


def start_closed_feature(
    repo: Path, config_home: Path, name: str, content: str
) -> Path:
    kata(repo, config_home, "start", name)
    workspace = repo / ".workspaces" / name
    (workspace / f"{name}.txt").write_text(content, encoding="utf-8")
    jj(workspace, "commit", "-m", f"feat: {name}")
    return workspace


def workspace_names(repo: Path) -> set[str]:
    return set(
        jj(repo, "workspace", "list", "-T", 'name ++ "\\n"').stdout.strip().splitlines()
    )


def bookmarks(repo: Path) -> set[str]:
    return set(
        jj(repo, "bookmark", "list", "--all", "-T", 'name ++ "\\n"')
        .stdout.strip()
        .splitlines()
    )


def assert_no_divergence(repo: Path) -> None:
    divergent = jj(
        repo,
        "log",
        "--no-graph",
        "-r",
        "divergent()",
        "-T",
        'change_id.short() ++ "\\n"',
    ).stdout
    assert not divergent, f"reachable divergent changes:\n{divergent}"


def assert_no_stale_workspaces(repo: Path) -> None:
    for name in workspace_names(repo):
        root = Path(jj(repo, "workspace", "root", "--name", name).stdout.strip())
        status = jj(root, "st", check=False)
        assert status.returncode == 0, f"{name} is stale:\n{status.stderr}"


def parallel_kata(
    repo: Path,
    config_home: Path,
    commands: list[tuple[Path, tuple[str, ...]]],
    **env_overrides: str,
) -> list[subprocess.CompletedProcess[str]]:
    if os.name != "posix":
        pytest.skip("POSIX lifecycle lock")
    import fcntl

    lock_path = repo / ".jj/kata.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    processes: list[subprocess.Popen[str]] = []
    with lock_path.open("a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for cwd, args in commands:
            processes.append(
                subprocess.Popen(
                    [str(KATA), *args],
                    cwd=cwd,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=environment(config_home, **env_overrides),
                )
            )
        assert all(process.poll() is None for process in processes)
        fcntl.flock(held, fcntl.LOCK_UN)

    results: list[subprocess.CompletedProcess[str]] = []
    try:
        for process in processes:
            stdout, stderr = process.communicate(timeout=15)
            results.append(
                subprocess.CompletedProcess(
                    process.args, process.returncode, stdout, stderr
                )
            )
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.communicate()
    return results


def test_parallel_claims_have_one_clean_winner(tmp_path: Path) -> None:
    repo, config_home = init_repo(tmp_path)
    add_ticket(repo, "contended")

    results = parallel_kata(
        repo,
        config_home,
        [
            (repo, ("claim", "contended")),
            (repo, ("claim", "contended")),
        ],
    )

    assert sorted(result.returncode for result in results) == [0, 2]
    loser = next(result for result in results if result.returncode == 2)
    assert "workspace directory already exists" in loser.stderr
    assert "Traceback" not in loser.stderr
    assert workspace_names(repo) == {"default", "contended"}
    assert not bookmarks(repo)
    assert (repo / "docs/tickets/planned/contended.md").is_file()
    assert (repo / ".workspaces/contended/docs/tickets/wip/contended.md").is_file()
    assert_no_stale_workspaces(repo)
    assert_no_divergence(repo)


def test_parallel_claims_under_different_names_leave_one_owner(
    tmp_path: Path,
) -> None:
    repo, config_home = init_repo(tmp_path)
    add_ticket(repo, "contended")

    results = parallel_kata(
        repo,
        config_home,
        [
            (repo, ("claim", "contended", "--name", "alpha")),
            (repo, ("claim", "contended", "--name", "beta")),
        ],
    )

    assert sorted(result.returncode for result in results) == [0, 2]
    names = ("alpha", "beta") if results[0].returncode == 0 else ("beta", "alpha")
    winner, loser = names
    refusal = next(result for result in results if result.returncode == 2)
    assert winner in refusal.stderr
    assert "Traceback" not in refusal.stderr
    assert workspace_names(repo) == {"default", winner}
    assert not bookmarks(repo)
    assert not (repo / ".workspaces" / loser).exists()
    assert (repo / "docs/tickets/planned/contended.md").is_file()
    assert (repo / ".workspaces" / winner / "docs/tickets/wip/contended.md").is_file()
    assert_no_stale_workspaces(repo)
    assert_no_divergence(repo)


def test_cli_lock_waits_and_timeout_leaves_no_partial_state(tmp_path: Path) -> None:
    if os.name != "posix":
        pytest.skip("POSIX lifecycle lock")
    import fcntl

    waiting_repo, waiting_config = init_repo(tmp_path / "waiting")
    waiting_lock = waiting_repo / ".jj/kata.lock"
    waiting_lock.parent.mkdir(parents=True, exist_ok=True)
    with waiting_lock.open("a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        waiter = subprocess.Popen(
            [str(KATA), "start", "waiter"],
            cwd=waiting_repo,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment(waiting_config, JJ_KATA_LOCK_TIMEOUT="5"),
        )
        with pytest.raises(subprocess.TimeoutExpired):
            waiter.wait(timeout=0.1)
        assert workspace_names(waiting_repo) == {"default"}
        assert not (waiting_repo / ".workspaces/waiter").exists()
        fcntl.flock(held, fcntl.LOCK_UN)
    stdout, stderr = waiter.communicate(timeout=10)
    assert waiter.returncode == 0, f"stdout:\n{stdout}\nstderr:\n{stderr}"
    assert workspace_names(waiting_repo) == {"default", "waiter"}
    assert_no_stale_workspaces(waiting_repo)
    assert_no_divergence(waiting_repo)

    timeout_repo, timeout_config = init_repo(tmp_path / "timeout")
    timeout_lock = timeout_repo / ".jj/kata.lock"
    timeout_lock.parent.mkdir(parents=True, exist_ok=True)
    with timeout_lock.open("a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        timed_out = kata(
            timeout_repo,
            timeout_config,
            "start",
            "blocked",
            check=False,
            JJ_KATA_LOCK_TIMEOUT="0",
        )

    assert timed_out.returncode == 75
    assert "timed out waiting" in timed_out.stderr
    assert workspace_names(timeout_repo) == {"default"}
    assert not (timeout_repo / ".workspaces/blocked").exists()
    assert not bookmarks(timeout_repo)
    assert_no_stale_workspaces(timeout_repo)
    assert_no_divergence(timeout_repo)


def test_integrate_banks_dirty_siblings_before_rewriting_default(
    tmp_path: Path,
) -> None:
    repo, config_home = init_repo(tmp_path)
    kata(repo, config_home, "start", "sibling")
    sibling = repo / ".workspaces/sibling"
    precious = sibling / "precious.txt"
    precious.write_text("unsnapshotted sibling edit\n", encoding="utf-8")
    target = start_closed_feature(repo, config_home, "target", "target work\n")

    kata(target, config_home, "integrate")

    assert (repo / "target.txt").read_text(encoding="utf-8") == "target work\n"
    assert precious.read_text(encoding="utf-8") == "unsnapshotted sibling edit\n"
    assert_no_stale_workspaces(repo)
    assert_no_divergence(repo)


def test_integrate_refuses_when_target_changes_after_banking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, config_home = init_repo(tmp_path)
    target = start_closed_feature(repo, config_home, "target", "target work\n")
    lifecycle = Lifecycle(cwd=repo)
    bank_workspaces = lifecycle.bank_workspaces
    target_file = target / "target.txt"

    def edit_after_bank() -> None:
        bank_workspaces()
        target_file.write_text("rewritten after the snapshot\n", encoding="utf-8")

    monkeypatch.setattr(lifecycle, "bank_workspaces", edit_after_bank)

    with pytest.raises(KataError, match="changed after it was banked") as caught:
        lifecycle.integrate("target")

    assert caught.value.code == 69
    assert target_file.read_text(encoding="utf-8") == "rewritten after the snapshot\n"
    assert not (repo / "target.txt").exists()


def test_shared_refresh_rechecks_a_later_claim_before_rewriting_its_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, config_home = init_repo(tmp_path)
    add_ticket(repo, "target")
    (repo / "docs/tickets/planned/later.md").write_text("# later\n", encoding="utf-8")
    jj(repo, "commit", "-m", "tickets: add later")
    (repo / "kata.toml").write_text(
        '[items]\ndriver = "kanban"\nvisibility = "shared"\n', encoding="utf-8"
    )
    jj(repo, "commit", "-m", "kata: use shared claims")
    kata(repo, config_home, "claim", "target")
    target = repo / ".workspaces/target"
    (target / "target.txt").write_text("target work\n", encoding="utf-8")
    jj(target, "commit", "-m", "feat: target")
    kata(repo, config_home, "claim", "later")
    later = repo / ".workspaces/later"
    later_ticket = later / "docs/tickets/wip/later.md"
    lifecycle = Lifecycle(cwd=repo)
    bank_workspaces = lifecycle.bank_workspaces

    def edit_later_claim_after_bank() -> None:
        bank_workspaces()
        later_ticket.write_text("edited after the snapshot\n", encoding="utf-8")

    monkeypatch.setattr(lifecycle, "bank_workspaces", edit_later_claim_after_bank)

    with pytest.raises(KataError, match="workspace 'later' changed") as caught:
        lifecycle.refresh("target")

    assert caught.value.code == 69
    assert later_ticket.read_text(encoding="utf-8") == "edited after the snapshot\n"
    assert not (repo / "target.txt").exists()


def test_integrate_skips_a_preexisting_stale_dirty_sibling(
    tmp_path: Path,
) -> None:
    repo, config_home = init_repo(tmp_path)
    kata(repo, config_home, "start", "victim")
    victim = repo / ".workspaces/victim"
    target = start_closed_feature(repo, config_home, "target", "target work\n")
    (repo / "advance.txt").write_text("default advanced\n", encoding="utf-8")
    jj(repo, "commit", "-m", "default: advance")

    jj(repo, "rebase", "-r", "victim@", "-d", "@-")
    stale_before = jj(victim, "st", check=False)
    assert stale_before.returncode != 0
    assert "working copy is stale" in stale_before.stderr
    precious = victim / "precious.txt"
    precious.write_text("stale unsnapshotted edit\n", encoding="utf-8")

    refreshed = kata(target, config_home, "refresh")
    integrated = kata(target, config_home, "integrate")

    assert "leaving stale workspace(s) untouched: victim" in refreshed.stderr
    assert "leaving stale workspace(s) untouched: victim" in integrated.stderr
    assert precious.read_text(encoding="utf-8") == "stale unsnapshotted edit\n"
    stale_after = jj(victim, "st", check=False)
    assert stale_after.returncode != 0
    assert "working copy is stale" in stale_after.stderr
    assert (repo / "target.txt").is_file()
    assert_no_divergence(repo)


def test_parallel_refresh_integrate_and_drop_preserve_a_dirty_sibling(
    tmp_path: Path,
) -> None:
    repo, config_home = init_repo(tmp_path)
    kata(repo, config_home, "start", "dropping")
    kata(repo, config_home, "integrate", "dropping")
    refreshing = start_closed_feature(
        repo, config_home, "refreshing", "refreshing work\n"
    )
    (repo / "advance.txt").write_text("default advanced\n", encoding="utf-8")
    jj(repo, "commit", "-m", "default: advance")
    integrating = start_closed_feature(
        repo, config_home, "integrating", "integrating work\n"
    )
    kata(repo, config_home, "start", "dirty")
    dirty = repo / ".workspaces/dirty"
    precious = dirty / "precious.txt"
    precious.write_text("concurrent unsnapshotted edit\n", encoding="utf-8")

    results = parallel_kata(
        repo,
        config_home,
        [
            (refreshing, ("refresh",)),
            (integrating, ("integrate",)),
            (repo, ("drop", "dropping")),
        ],
    )

    assert [result.returncode for result in results] == [0, 0, 0]
    assert not (repo / ".workspaces/dropping").exists()
    assert "dropping" not in workspace_names(repo)
    assert (repo / "integrating.txt").is_file()
    assert not (repo / "refreshing.txt").exists()
    assert precious.read_text(encoding="utf-8") == "concurrent unsnapshotted edit\n"
    assert_no_stale_workspaces(repo)
    assert_no_divergence(repo)

    # Integration may have advanced default after the concurrent refresh. A final
    # refresh must still make the remaining feature immediately integrable.
    kata(refreshing, config_home, "refresh")
    kata(refreshing, config_home, "integrate")
    assert (repo / "refreshing.txt").is_file()
    assert precious.read_text(encoding="utf-8") == "concurrent unsnapshotted edit\n"
    assert_no_stale_workspaces(repo)
    assert_no_divergence(repo)


def provision_with(repo: Path, script: str, config: str = "") -> None:
    hook = repo / "scripts/provision-workspace"
    hook.parent.mkdir()
    hook.write_text(f"#!/bin/sh\n{script}", encoding="utf-8")
    hook.chmod(0o755)
    (repo / "kata.toml").write_text(
        f'provision_hook = "scripts/provision-workspace"\n{config}', encoding="utf-8"
    )
    jj(repo, "commit", "-m", "kata: configure provisioning")


def rendezvous_hook(meeting: Path, parties: int) -> str:
    # Each run checks in and then finishes only once every party has, so no run
    # can end before the others have started. A run that Kata kept waiting for
    # its turn would instead sit out its own ten seconds of patience and fail.
    return (
        f': > "{meeting}/$(basename "$1")"\n'
        "tries=0\n"
        f'until [ "$(ls "{meeting}" | wc -l)" -ge {parties} ]; do\n'
        "    tries=$((tries + 1))\n"
        '    [ "$tries" -le 100 ] || exit 1\n'
        "    sleep 0.1\n"
        "done\n"
    )


def gated_hook(gate: Path) -> str:
    # Records each run, then keeps running until the test opens the gate.
    return (
        f'echo "$1" >> "{gate}/runs"\n'
        "tries=0\n"
        f'until [ -e "{gate}/open" ]; do\n'
        "    tries=$((tries + 1))\n"
        '    [ "$tries" -le 300 ] || exit 1\n'
        "    sleep 0.1\n"
        "done\n"
    )


def create_behind_gate(
    entry: str, repo: Path, config_home: Path, gate: Path, name: str
) -> subprocess.Popen[str]:
    """Start creating a workspace and return once its provision hook is running."""
    options = {
        "cwd": repo,
        "text": True,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": environment(config_home),
    }
    if entry == "worktree_create":
        payload = gate / "payload.json"
        payload.write_text(json.dumps({"cwd": str(repo), "name": name}))
        with payload.open() as stdin:
            process = subprocess.Popen([str(WORKTREE_CREATE)], stdin=stdin, **options)
    else:
        process = subprocess.Popen([str(KATA), entry, name], **options)
    deadline = time.monotonic() + 10
    while not (gate / "runs").exists():
        if process.poll() is not None or time.monotonic() > deadline:
            process.kill()
            stdout, stderr = process.communicate()
            raise AssertionError(
                f"the provision hook never ran\nstdout:\n{stdout}\nstderr:\n{stderr}"
            )
        time.sleep(0.05)
    return process


def finish_behind_gate(
    process: subprocess.Popen[str], gate: Path
) -> subprocess.CompletedProcess[str]:
    (gate / "open").touch()
    try:
        stdout, stderr = process.communicate(timeout=15)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def test_parallel_claims_provision_at_the_same_time(tmp_path: Path) -> None:
    repo, config_home = init_repo(tmp_path)
    meeting = tmp_path / "meeting"
    meeting.mkdir()
    planned = repo / "docs/tickets/planned"
    planned.mkdir(parents=True)
    for slug in ("first", "second"):
        (planned / f"{slug}.md").write_text(f"# {slug}\n", encoding="utf-8")
    provision_with(repo, rendezvous_hook(meeting, 2), '[items]\ndriver = "kanban"\n')

    # The lock timeout is half the hook's patience: a claim queued behind the
    # other's provisioning times out long before that hook gives up.
    results = parallel_kata(
        repo,
        config_home,
        [(repo, ("claim", "first")), (repo, ("claim", "second"))],
        JJ_KATA_LOCK_TIMEOUT="5",
    )

    assert [result.returncode for result in results] == [0, 0], "\n".join(
        result.stderr for result in results
    )
    assert [Path(result.stdout.strip()) for result in results] == [
        repo / ".workspaces/first",
        repo / ".workspaces/second",
    ]
    for slug in ("first", "second"):
        assert (repo / f".workspaces/{slug}/docs/tickets/wip/{slug}.md").is_file()
    assert_no_stale_workspaces(repo)
    assert_no_divergence(repo)


@pytest.mark.parametrize("entry", ["start", "worktree_create"])
def test_drop_refuses_a_workspace_whose_provision_hook_is_running(
    tmp_path: Path, entry: str
) -> None:
    repo, config_home = init_repo(tmp_path)
    gate = tmp_path / "gate"
    gate.mkdir()
    provision_with(repo, gated_hook(gate))
    workspace = repo / ".workspaces/slow"
    payload = json.dumps({"cwd": str(repo), "name": "slow"})

    creating = create_behind_gate(entry, repo, config_home, gate, "slow")
    try:
        drops = [
            kata(repo, config_home, "drop", "slow", *flags, check=False)
            for flags in ((), ("--force",), ("--return-items",))
        ]
        bridged = run(repo, WORKTREE_REMOVE, input_text=payload)
        kept = workspace.is_dir() and "slow" in workspace_names(repo)
    finally:
        created = finish_behind_gate(creating, gate)

    for refused in drops:
        assert refused.returncode == 2, refused.stderr
        assert "slow is still being provisioned" in refused.stderr
    assert "worktree removal kept slow" in bridged.stderr
    assert kept
    assert created.returncode == 0, created.stderr
    assert Path(created.stdout.strip()) == workspace

    kata(repo, config_home, "drop", "slow")
    assert not workspace.exists()
    assert workspace_names(repo) == {"default"}


def test_a_workspace_is_never_provisioned_twice_at_once(tmp_path: Path) -> None:
    repo, config_home = init_repo(tmp_path)
    gate = tmp_path / "gate"
    gate.mkdir()
    provision_with(repo, gated_hook(gate))
    workspace = repo / ".workspaces/slow"

    creating = create_behind_gate("start", repo, config_home, gate, "slow")
    try:
        # Someone removes the workspace behind Kata's back and asks for it again
        # while the first hook is still writing to that path.
        jj(repo, "workspace", "forget", "slow")
        shutil.rmtree(workspace)
        again = kata(repo, config_home, "start", "slow", check=False)
        runs = (gate / "runs").read_text(encoding="utf-8").splitlines()
    finally:
        finish_behind_gate(creating, gate)

    assert again.returncode == 69, again.stderr
    assert f"workspace remains at {workspace}" in again.stderr
    assert not again.stdout
    assert runs == [str(workspace)]
    assert workspace.is_dir()
