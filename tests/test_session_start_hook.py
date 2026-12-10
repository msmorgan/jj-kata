from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "session_start.py"
PLUGIN_ROOT_VARIABLES = ("PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT")
TEST_CONFIG_HOME = Path(os.environ["XDG_CONFIG_HOME"])


def environment(**overrides: str) -> dict[str, str]:
    return {
        **os.environ,
        "NO_COLOR": "1",
        "XDG_CONFIG_HOME": str(TEST_CONFIG_HOME),
        **overrides,
    }


def jj(cwd: Path, *args: str) -> None:
    process = subprocess.run(
        ["jj", "--no-pager", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        env=environment(),
        check=False,
    )
    assert not process.returncode, process.stderr


def kata_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    jj(repo, "git", "init")
    (repo / "kata.toml").write_text('[items]\ndriver = "kanban"\n')
    return repo


def run_hook(
    payload: dict[str, object], *, command: list[str] | None = None, **env: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command or ["python3", str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=environment(**env),
        check=False,
    )


def claude_code_payload(cwd: Path) -> dict[str, object]:
    return {
        "session_id": "0f6a8f0e-52c1-4c5b-9d4e-2a7b1c3d4e5f",
        "transcript_path": str(cwd / "transcript.jsonl"),
        "cwd": str(cwd),
        "permission_mode": "default",
        "hook_event_name": "SessionStart",
        "source": "startup",
        "model": "example-model",
    }


def codex_payload(cwd: Path) -> dict[str, object]:
    return {
        "session_id": "0f6a8f0e-52c1-4c5b-9d4e-2a7b1c3d4e5f",
        "transcript_path": str(cwd / "rollout.jsonl"),
        "cwd": str(cwd),
        "hook_event_name": "SessionStart",
        "model": "example-model",
        "permission_mode": "default",
        "source": "startup",
    }


def opencode_payload(cwd: Path) -> dict[str, object]:
    # OpenCode has no hook payload of its own: .opencode/plugins/jj-kata.js
    # builds this one for the shared script.
    return {"hook_event_name": "SessionStart", "cwd": str(cwd)}


def antigravity_payload(
    event: str, workspace: Path, *, named: bool = True, **fields: object
) -> dict[str, object]:
    """What agy sends with every hook event, in its camelCase, plus the fields
    of one event. agy 1.5.4 added `hookEventName` and `cwd`; `named=False`
    leaves both out, as an older CLI does."""
    payload: dict[str, object] = {
        "conversationId": "ec33ebf9-0cba-4100-8142-c61503f6c587",
        "workspacePaths": [str(workspace)],
        "transcriptPath": str(workspace / "transcript.jsonl"),
        "artifactDirectoryPath": str(workspace / "artifacts"),
        "modelName": "auto",
        "lastUserInput": "Fix the failing unit test",
        **fields,
    }
    if named:
        payload |= {"hookEventName": event, "cwd": str(workspace)}
    return payload


either_agy_generation = pytest.mark.parametrize(
    "named", [True, False], ids=["with-hookEventName", "before-hookEventName"]
)


def system_message(result: subprocess.CompletedProcess[str]) -> str:
    """The text of the one step an Antigravity response injects. The step nests
    an object under `systemMessage`; the plain-string `ephemeralMessage` it
    replaced is deprecated."""
    assert result.returncode == 0
    response = json.loads(result.stdout)
    assert set(response) == {"injectSteps"}
    (step,) = response["injectSteps"]
    assert set(step) == {"systemMessage"}
    assert set(step["systemMessage"]) == {"systemMessage"}
    return step["systemMessage"]["systemMessage"]


@pytest.mark.parametrize(
    "payload_for",
    [claude_code_payload, codex_payload, opencode_payload],
    ids=["claude-code", "codex", "opencode"],
)
def test_a_snake_case_host_receives_plain_orientation(
    tmp_path: Path, payload_for: Callable[[Path], dict[str, object]]
) -> None:
    repo = kata_repo(tmp_path)

    result = run_hook(payload_for(repo))

    assert result.returncode == 0
    assert result.stdout.startswith("jj-kata: default (coordinator)")
    assert "Load the `kata` skill" in result.stdout


def test_claude_session_start_in_a_feature_workspace_names_it(tmp_path: Path) -> None:
    repo = kata_repo(tmp_path)
    jj(repo, "workspace", "add", str(tmp_path / "alpha"), "-r", "@-")

    result = run_hook(
        {"hook_event_name": "SessionStart", "cwd": str(tmp_path / "alpha")}
    )

    assert result.returncode == 0
    assert result.stdout.startswith("jj-kata: alpha (feature workspace)")


@either_agy_generation
def test_antigravity_session_start_injects_orientation_as_a_system_message(
    tmp_path: Path, named: bool
) -> None:
    repo = kata_repo(tmp_path)

    result = run_hook(antigravity_payload("SessionStart", repo, named=named))

    assert system_message(result).startswith("jj-kata: default (coordinator)")


def test_antigravity_working_directory_outranks_the_mounted_workspace(
    tmp_path: Path,
) -> None:
    """Antigravity's hook reference calls `cwd` the agent's working directory,
    where its commands run, so where it differs from the workspace list it is
    the one that says where the session works."""
    repo = kata_repo(tmp_path)
    jj(repo, "workspace", "add", str(tmp_path / "alpha"), "-r", "@-")
    payload = antigravity_payload("SessionStart", repo)
    payload["cwd"] = str(tmp_path / "alpha")

    result = run_hook(payload)

    assert system_message(result).startswith("jj-kata: alpha (feature workspace)")


@either_agy_generation
def test_antigravity_pre_invocation_speaks_on_the_first_invocation_of_a_turn(
    tmp_path: Path, named: bool
) -> None:
    """The plugin no longer registers PreInvocation, but a repository's own
    hooks.json still can."""
    repo = kata_repo(tmp_path)

    result = run_hook(
        antigravity_payload(
            "PreInvocation", repo, named=named, invocationNum=0, initialNumSteps=1
        )
    )

    assert system_message(result).startswith("jj-kata: default (coordinator)")


@either_agy_generation
def test_antigravity_pre_invocation_stays_quiet_on_later_invocations(
    tmp_path: Path, named: bool
) -> None:
    repo = kata_repo(tmp_path)

    result = run_hook(
        antigravity_payload(
            "PreInvocation", repo, named=named, invocationNum=1, initialNumSteps=3
        )
    )

    assert result.returncode == 0
    assert json.loads(result.stdout) == {}


@either_agy_generation
def test_antigravity_outside_a_kata_repository_returns_an_empty_response(
    tmp_path: Path, named: bool
) -> None:
    result = run_hook(antigravity_payload("SessionStart", tmp_path, named=named))

    assert result.returncode == 0
    assert json.loads(result.stdout) == {}


def test_antigravity_gets_an_empty_response_when_jj_is_missing(
    tmp_path: Path,
) -> None:
    """Antigravity parses a hook's stdout as JSON, so its silence is `{}`."""
    repo = kata_repo(tmp_path)

    result = run_hook(
        antigravity_payload("SessionStart", repo),
        command=[sys.executable, str(HOOK)],
        PATH="/nonexistent",
    )

    assert result.returncode == 0
    assert json.loads(result.stdout) == {}


def test_a_non_kata_repository_stays_silent(tmp_path: Path) -> None:
    repo = tmp_path / "plain"
    repo.mkdir()
    jj(repo, "git", "init")

    result = run_hook({"hook_event_name": "SessionStart", "cwd": str(repo)})

    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "payload", ["", "not json", "[]", "null"], ids=["empty", "text", "array", "null"]
)
def test_an_unusable_payload_never_fails_the_session(
    tmp_path: Path, payload: str
) -> None:
    """Hosts differ in what they send, and a hook that exits non-zero at session
    start is worse than one that says nothing."""
    result = subprocess.run(
        ["python3", str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=environment(),
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout == ""


def test_a_missing_jj_never_fails_the_session(tmp_path: Path) -> None:
    repo = kata_repo(tmp_path)

    # Name the interpreter absolutely so emptying PATH hides jj alone.
    result = run_hook(
        {"hook_event_name": "SessionStart", "cwd": str(repo)},
        command=[sys.executable, str(HOOK)],
        PATH="/nonexistent",
    )

    assert result.returncode == 0
    assert result.stdout == ""


def hook_manifest_commands() -> list[str]:
    manifest = json.loads((ROOT / "hooks" / "hooks.json").read_text())
    commands = [
        hook["command"]
        for entries in manifest["hooks"].values()
        for entry in entries
        for hook in entry["hooks"]
    ]
    assert commands, manifest
    return sorted(set(commands))


@pytest.mark.parametrize("command", hook_manifest_commands())
@pytest.mark.parametrize("plugin_root", PLUGIN_ROOT_VARIABLES)
def test_every_manifest_command_resolves_for_every_host(
    tmp_path: Path, plugin_root: str, command: str
) -> None:
    """Codex exports PLUGIN_ROOT and Claude exports CLAUDE_PLUGIN_ROOT. A command
    naming only one of them expands to an absolute path under `/`, and the hook
    silently never runs."""
    repo = kata_repo(tmp_path)
    without_roots = {
        name: value
        for name, value in environment().items()
        if name not in PLUGIN_ROOT_VARIABLES
    }

    result = subprocess.run(
        ["bash", "-c", command],
        input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(repo)}),
        capture_output=True,
        text=True,
        env={**without_roots, plugin_root: str(ROOT)},
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("jj-kata: default (coordinator)")


def test_a_manifest_command_survives_a_plugin_root_containing_spaces(
    tmp_path: Path,
) -> None:
    installed = tmp_path / "plugin cache" / "jj-kata"
    (installed / "hooks").mkdir(parents=True)
    (installed / "hooks" / "session_start.py").write_bytes(HOOK.read_bytes())
    (installed / "src").symlink_to(ROOT / "src")
    repo = kata_repo(tmp_path)

    result = subprocess.run(
        ["bash", "-c", hook_manifest_commands()[0]],
        input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(repo)}),
        capture_output=True,
        text=True,
        env=environment(CLAUDE_PLUGIN_ROOT=str(installed)),
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("jj-kata: default (coordinator)")


def test_antigravity_manifest_targets_the_shared_hook_script() -> None:
    manifest = json.loads((ROOT / "hooks.json").read_text())
    entries = manifest["jj-kata-orientation"]["SessionStart"]

    assert [entry["type"] for entry in entries] == ["command"]
    # Antigravity runs hook commands from the plugin root, so the path is relative.
    relative = entries[0]["command"].removeprefix("python3 ./")
    assert relative != entries[0]["command"]
    assert (ROOT / relative).resolve() == HOOK.resolve()


def test_antigravity_manifest_command_answers_session_start(tmp_path: Path) -> None:
    """Antigravity runs a handler through `sh -c` in the directory that holds
    hooks.json. It has set PLUGIN_ROOT only since agy 1.5.3, so the command
    cannot depend on it."""
    repo = kata_repo(tmp_path)
    manifest = json.loads((ROOT / "hooks.json").read_text())
    (handler,) = manifest["jj-kata-orientation"]["SessionStart"]
    without_roots = {
        name: value
        for name, value in environment().items()
        if name not in PLUGIN_ROOT_VARIABLES
    }

    result = subprocess.run(
        ["sh", "-c", handler["command"]],
        input=json.dumps(antigravity_payload("SessionStart", repo)),
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=without_roots,
        check=False,
    )

    assert system_message(result).startswith("jj-kata: default (coordinator)")


def test_hook_manifests_register_only_session_orientation() -> None:
    """The worktree bridges replace native worktree creation, so they stay
    repository opt-in rather than joining a plugin manifest. Antigravity's
    PreInvocation would repeat the orientation every turn, so it stays out too."""
    host = json.loads((ROOT / "hooks" / "hooks.json").read_text())
    antigravity = json.loads((ROOT / "hooks.json").read_text())

    assert set(host["hooks"]) == {"SessionStart"}
    assert set(antigravity) == {"jj-kata-orientation"}
    assert set(antigravity["jj-kata-orientation"]) == {"SessionStart"}
    registered = [
        *hook_manifest_commands(),
        *[
            entry["command"]
            for entries in antigravity.values()
            for entry in entries["SessionStart"]
        ],
    ]
    assert not [command for command in registered if "worktree" in command]


def test_hook_script_is_executable() -> None:
    assert os.access(HOOK, os.X_OK)
