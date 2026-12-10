from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

from .boundaries import boundaries_installed
from .config import declared_lines, load_config, section
from .divergence import DivergenceGuard, DivergenceStop
from .errors import KataError
from .items import ItemDriver, Transition, load_driver
from .jj import Jj, Result
from .target import SEPARATOR, TargetLine, is_name, is_segment, target_of

EXPECTED_STOP = 69
LOCK_TIMEOUT = 75
DEFAULT_MESSAGES = {
    "start": "kata: start {workspace}",
    "claim": "kata: claim {items}",
    "complete": "kata: complete {items}",
    "return": "items: return {items}",
}
MINIMUM_JJ = (0, 43, 0)


def note(message: str) -> None:
    print(f"kata: {message}", file=sys.stderr)


class Lifecycle:
    def __init__(self, cwd: Path | None = None, jj: Jj | None = None) -> None:
        self.jj = jj or Jj()
        self.invocation_cwd = (cwd or Path.cwd()).resolve()
        self.current_root = Path(
            self.jj.text("workspace", "root", cwd=self.invocation_cwd)
        ).resolve()
        self.default_root = Path(
            self.jj.text(
                "workspace", "root", "--name", "default", cwd=self.current_root
            )
        ).resolve()
        self._require_jj_version()
        self._require_workspace_boundaries()
        self.config: dict[str, Any] = load_config(self.default_root)
        self.lines = declared_lines(self.config)
        items = section(self.config, "items")
        self.claim_visibility = str(items.get("visibility", "feature"))
        if self.claim_visibility not in {"feature", "shared"}:
            raise KataError("[items].visibility must be 'feature' or 'shared'", 2)
        self.item_driver: ItemDriver | None = load_driver(
            self.config, self.default_root
        )
        self.messages = section(self.config, "messages")
        unknown_messages = set(self.messages) - set(DEFAULT_MESSAGES)
        if unknown_messages:
            raise KataError(
                "unknown [messages] key(s): " + ", ".join(sorted(unknown_messages)),
                2,
            )
        for action in DEFAULT_MESSAGES:
            self.message(action, "workspace", ("item",))
        self.unbankable: set[str] = set()
        self.banked_commits: dict[str, str] = {}
        self.checked_banks: set[str] = set()
        self.divergence = DivergenceGuard(self.jj, self.default_root)
        self._lock_file: IO[str] | None = None

    def _require_jj_version(self) -> None:
        output = self.jj.text("--version", cwd=self.default_root)
        match = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", output)
        if match is None:
            raise KataError(f"could not parse jj version from {output!r}", 2)
        installed = tuple(int(part) for part in match.groups())
        if installed < MINIMUM_JJ:
            required = ".".join(map(str, MINIMUM_JJ))
            raise KataError(f"kata requires jj {required} or newer (found {output})", 2)

    def message(self, action: str, workspace: str, items: tuple[str, ...] = ()) -> str:
        template = self.messages.get(action, DEFAULT_MESSAGES[action])
        if not isinstance(template, str) or not template.strip():
            raise KataError(f"[messages].{action} must be a non-empty string", 2)
        try:
            return template.format(workspace=workspace, items=", ".join(items))
        except (AttributeError, IndexError, KeyError, ValueError) as error:
            raise KataError(
                f"invalid [messages].{action} template: {error}; "
                "available fields are {workspace} and {items}",
                2,
            ) from error

    def _require_workspace_boundaries(self) -> None:
        aliases = self.jj.run(
            "config", "list", "--repo", cwd=self.default_root, check=False
        ).stdout
        if not boundaries_installed(aliases):
            raise KataError(
                "kata needs its teacher: install jj-sensei from "
                "msmorgan/marketplace, then use its boundaries skill to configure "
                "this repository",
                2,
            )

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Hold the repository lock that serializes Kata's graph rewrites.

        A command that provisions a workspace gives the lock up before this
        block ends, as soon as the workspace and any claim exist; see
        ``_provision``.
        """
        if os.name != "posix":
            raise KataError(
                "workspace lifecycle commands currently require a POSIX host; "
                "Kanban inspection remains portable",
                2,
            )
        import fcntl

        lock_path = self.default_root / ".jj" / "kata.lock"
        timeout = float(os.environ.get("JJ_KATA_LOCK_TIMEOUT", "600"))
        deadline = time.monotonic() + timeout
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as lock_file:
            while True:
                try:
                    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise KataError(
                            f"timed out waiting for {lock_path}", LOCK_TIMEOUT
                        ) from None
                    time.sleep(0.1)
            self._lock_file = lock_file
            try:
                yield
            finally:
                self._release_lock()

    def _release_lock(self) -> None:
        lock_file, self._lock_file = self._lock_file, None
        if lock_file is not None:
            import fcntl

            fcntl.flock(lock_file, fcntl.LOCK_UN)

    @property
    def on_default(self) -> bool:
        return self.current_root == self.default_root

    def validate_name(self, name: str) -> None:
        if not is_name(name):
            raise KataError(
                "workspace names use letters, digits, '.', '_', and '-', with '+' "
                "between a target and a name, and no part may be 'default' "
                f"(got {name!r})",
                2,
            )

    def validate_segment(self, name: str) -> None:
        # The NAME a workspace is created with. Its target is given beside it
        # and never inside it, so that a name cannot place a workspace on a
        # line that creation did not check.
        if not is_segment(name):
            reserved = (
                "; kata writes '+' itself, between a workspace's target and its name"
                if SEPARATOR in name
                else ""
            )
            raise KataError(
                "a new workspace's name uses letters, digits, '.', '_', and '-' "
                f"and may not be 'default' (got {name!r}){reserved}",
                2,
            )

    def feature_line(self, name: str) -> TargetLine:
        """Return the line that the feature workspace ``name`` targets.

        Every command resolves the workspace it acts on here, before it reads
        or rewrites anything, so that a name Kata cannot act on is refused in
        one place: a name it cannot address, the name of a declared line, and
        a name whose target is not a line Kata places work on.
        """
        self.validate_name(name)
        if name in self.lines:
            raise KataError(
                f"{name!r} is a declared line, not a feature workspace; kata "
                "never creates, claims into, refreshes, integrates, archives, or "
                "drops a line",
                2,
            )
        line = target_of(name)
        self.require_line(line, f"workspace {name!r} targets", orphan=name)
        return line

    def is_persistent(self, line: TargetLine) -> bool:
        """Whether the line outlives the work placed on it: ``default`` or a
        declared line.

        Any other target is a feature workspace, the parent of the shards
        that target it, and is retired once its own work is integrated.
        """
        return line.workspace == "default" or line.workspace in self.lines

    def lineage(self, name: str) -> list[TargetLine]:
        """Name the lines that the changes of the workspace ``name`` fold
        through: its target, that target's target, and so on up to the
        persistent line they end on."""
        lines = [target_of(name)]
        while not self.is_persistent(lines[-1]):
            lines.append(target_of(lines[-1].workspace))
        return lines

    def require_line(
        self, line: TargetLine, named_by: str, *, orphan: str | None = None
    ) -> None:
        """Refuse a target that Kata does not place work on.

        A target is ``default``, a declared line, or a live feature workspace.
        Each has to be a workspace when a command uses it, because every
        revset of the line is read from the workspace of that name. Declaring
        a line needs no workspace until then.

        ``named_by`` opens the refusal with what named the target: ``--onto``,
        or the name of the existing workspace ``orphan``. An orphan has
        outlived its target, and its refusal gives the two ways out.
        """
        target = line.workspace
        if target == "default":
            return
        live = target in self.workspace_names()
        if target in self.lines:
            if not live:
                raise KataError(
                    f"{named_by} the declared line {target!r}, but no workspace "
                    f"is named {target!r}; add one on that line with "
                    f"`jj workspace add --name {target} PATH -r REVISION`",
                    2,
                )
            return
        if not live or not is_name(target):
            way_out = (
                ""
                if orphan is None
                else f"; if the workspace {target!r} was forgotten, add it back "
                f"with `jj workspace add --name {target} PATH -r REVISION`, or "
                f"retire {orphan!r} with `jj workspace forget {orphan}`"
            )
            raise KataError(
                f"{named_by} {target!r}, which is not 'default', a line declared "
                f"under `lines` in kata.toml, or a live feature workspace{way_out}",
                2,
            )
        # A parent is a feature workspace like any other, so its own target
        # has to pass this same test, and so on up to a persistent line.
        try:
            self.feature_line(target)
        except KataError as error:
            raise KataError(
                f"{named_by} {target!r}, which kata cannot act on: {error}",
                error.code,
            ) from error

    def shards(self, name: str) -> list[str]:
        """Name the live workspaces built on the feature workspace ``name``:
        its shards, and theirs in turn.

        The name alone decides, as it does for a target. A workspace that jj
        added under such a name counts, and so does one whose own parent is
        gone, because its changes still sit on ``name``'s closed ones.
        """
        prefix = name + SEPARATOR
        return [other for other in self.workspace_names() if other.startswith(prefix)]

    def frozen(self, name: str) -> str | None:
        """Say that ``name`` is frozen and by which shards, or return None.

        A workspace is frozen while it has shards. They forked from its closed
        changes and fold back in below its ``@``, so rebasing those changes
        would rewrite every shard under its writer, and folding them into the
        target or retiring them would leave the shards built on a line that is
        no longer there to fold into.
        """
        shards = self.shards(name)
        if not shards:
            return None
        return f"{name} is frozen while it has shards ({', '.join(shards)})"

    def unfrozen_line(self, name: str) -> TargetLine:
        """Return the line that ``name`` targets, for a command that moves or
        retires ``name``'s closed changes and so cannot act on a frozen one."""
        line = self.feature_line(name)
        frozen = self.frozen(name)
        if frozen:
            raise KataError(
                f"{frozen}: refreshing, integrating, archiving, or dropping it "
                "would rewrite or strand them; integrate each shard with "
                "`kata integrate SHARD` and retire it with `kata drop SHARD`, or "
                "discard its work with `kata drop SHARD --force`, then retry",
                2,
            )
        return line

    def features(self) -> list[str]:
        """Name the live workspaces that are neither the coordinator nor a
        declared line."""
        return [
            name
            for name in self.workspace_names()
            if name != "default" and name not in self.lines
        ]

    def claimants(self) -> list[str]:
        """Name the live workspaces that can own items.

        Claims stay on the default line, so these are the features that target
        ``default``. jj also accepts workspace names Kata cannot address. Such
        a workspace was made outside Kata and cannot integrate through it, so
        it holds no claim Kata could complete.
        """
        return [
            name
            for name in self.features()
            if is_name(name) and target_of(name).takes_claims
        ]

    def bookmark_revset(self, name: str) -> str:
        self.validate_name(name)
        return f'bookmarks(exact:"{name}")'

    def workspace_names(self) -> list[str]:
        return self.jj.lines(
            "workspace",
            "list",
            "-T",
            'name ++ "\\n"',
            "--ignore-working-copy",
            cwd=self.default_root,
        )

    def workspace_root(self, name: str) -> Path:
        if name != "default":
            self.validate_name(name)
        result = self.jj.run(
            "workspace",
            "root",
            "--name",
            name,
            cwd=self.default_root,
            check=False,
        )
        if result.returncode:
            raise KataError(f"no live workspace named {name!r}", 2)
        return Path(result.stdout.strip()).resolve()

    def current_workspace_name(self) -> str:
        for name in self.workspace_names():
            if self.workspace_root(name) == self.current_root:
                return name
        raise KataError("could not identify the current workspace")

    def bookmark_exists(self, name: str) -> bool:
        return bool(
            self.jj.run(
                "log",
                "--no-graph",
                "-r",
                self.bookmark_revset(name),
                "-T",
                "change_id",
                "--ignore-working-copy",
                cwd=self.default_root,
                check=False,
            ).stdout.strip()
        )

    def _change_id(self, revset: str, cwd: Path | None = None) -> str:
        return self.jj.text(
            "log",
            "--no-graph",
            "-r",
            revset,
            "-T",
            "change_id",
            "--ignore-working-copy",
            cwd=cwd or self.default_root,
        )

    def _commit_id(self, revset: str, cwd: Path | None = None) -> str:
        return self.jj.text(
            "log",
            "--no-graph",
            "-r",
            revset,
            "-T",
            "commit_id",
            "--ignore-working-copy",
            cwd=cwd or self.default_root,
        )

    def _changes(self, revset: str, cwd: Path | None = None) -> list[str]:
        return self.jj.lines(
            "log",
            "--no-graph",
            "-r",
            revset,
            "-T",
            'change_id ++ "\\n"',
            "--ignore-working-copy",
            cwd=cwd or self.default_root,
        )

    def _is_empty(self, revset: str, cwd: Path | None = None) -> bool:
        return (
            self.jj.text(
                "log",
                "--no-graph",
                "-r",
                revset,
                "-T",
                "empty",
                "--ignore-working-copy",
                cwd=cwd or self.default_root,
            )
            == "true"
        )

    def _live(self, revset: str) -> bool:
        return bool(
            self.jj.run(
                "log",
                "--no-graph",
                "-r",
                revset,
                "-T",
                "change_id",
                "--ignore-working-copy",
                cwd=self.default_root,
                check=False,
            ).stdout.strip()
        )

    def require_default(self, command: str) -> None:
        if not self.on_default:
            raise KataError(f"{command!r} runs from the default workspace", 2)

    def require_self_or_default(self, name: str) -> None:
        if not self.on_default and self.current_workspace_name() != name:
            raise KataError(f"cannot act on {name!r} from another feature workspace", 2)

    def _line_root(self, line: TargetLine) -> Path:
        # The directory of the workspace that carries the line: the one place
        # jj snapshots the line's working copy, and where the line's conflicts
        # are resolved. Rewrites of the line are not issued from it; they are
        # issued from default_root whatever the line is.
        root = self.workspace_root(line.workspace)
        if not root.is_dir():
            raise KataError(
                f"the {line.workspace} line's workspace has no directory at {root}; "
                "restore it, or forget that workspace and add it again with "
                f"`jj workspace add --name {line.workspace} PATH -r REVISION`",
                2,
            )
        return root

    def require_linear(self, line: TargetLine) -> None:
        anchor = self.jj.run(
            "log",
            "--no-graph",
            "-r",
            line.linear_tip,
            "-T",
            "change_id",
            "--ignore-working-copy",
            cwd=self.default_root,
            check=False,
        ).stdout.strip()
        if not anchor:
            raise KataError(
                f"{line.working_copy} is a merge; the {line.workspace} line must be "
                "linear",
                2,
            )

    def require_forkable(self, line: TargetLine) -> None:
        # New workspaces fork from the line's tip so the change in flight in
        # its working copy never leaks into a feature. When that change is the
        # only one on the line, the tip is root(), and the fork would hand
        # back a workspace with an empty tree instead of the repository.
        if not self._live(f"{line.tip} & root()"):
            return
        description = self.jj.text(
            "log",
            "--no-graph",
            "-r",
            line.working_copy,
            "-T",
            "description",
            "--ignore-working-copy",
            cwd=self.default_root,
        ).strip()
        if description:
            raise KataError(
                f"{line.working_copy} ({self._change_id(line.working_copy)[:8]} "
                f"{description.splitlines()[0]!r}) is the only change on the "
                f"{line.workspace} line; kata forks feature workspaces from "
                f"{line.tip}, which here is the empty root commit; run 'jj new' in "
                f"the {line.workspace} workspace, then retry",
                2,
            )
        raise KataError(
            f"the {line.workspace} line has no committed change; kata forks "
            f"feature workspaces from {line.tip}, which here is the empty root "
            f"commit; commit the line's content in the {line.workspace} "
            "workspace, then retry",
            2,
        )

    def require_closed_parent(self, line: TargetLine) -> None:
        # A fork from a persistent line leaves the line's open work behind and
        # says so, because that work is someone else's. A shard is a part of
        # its parent's work and almost certainly depends on what the parent
        # has open, so it forks only once the parent has closed everything.
        if self.is_persistent(line):
            return
        parent = line.workspace
        summary = self._open_work_summary(line)
        if summary is not None:
            raise KataError(
                f"{line.working_copy} holds open work ({summary}), which a shard "
                f"forked from {line.tip} would lack; commit it in the {parent} "
                "workspace, leaving an empty change, then retry",
                2,
            )
        if self.jj.text(
            "log",
            "--no-graph",
            "-r",
            line.working_copy,
            "-T",
            "description",
            "--ignore-working-copy",
            cwd=self.default_root,
        ).strip():
            raise KataError(
                f"{line.working_copy} is described but empty, and a shard forks "
                f"only from a parent whose @ is empty and undescribed; finish or "
                f"clear it in the {parent} workspace, then retry",
                2,
            )

    def _open_work_summary(self, line: TargetLine) -> str | None:
        # Deliberately without --ignore-working-copy, and run in the line's own
        # workspace so that it is the line's working copy jj snapshots: an edit
        # not snapshotted there yet is exactly the content this reports on.
        if (
            self.jj.text(
                "log",
                "--no-graph",
                "-r",
                line.working_copy,
                "-T",
                "empty",
                cwd=self._line_root(line),
            )
            == "true"
        ):
            return None
        description = self.jj.text(
            "log",
            "--no-graph",
            "-r",
            line.working_copy,
            "-T",
            "description",
            "--ignore-working-copy",
            cwd=self.default_root,
        ).strip()
        if not description:
            return "uncommitted changes"
        summary = description.splitlines()[0]
        if len(summary) > 60:
            summary = summary[:57] + "..."
        return f"{self._change_id(line.working_copy)[:8]} {summary!r}"

    def note_excluded_work(
        self, name: str, line: TargetLine, base: str, *, shared: bool
    ) -> None:
        # A feature forks below the line's working copy by design, so work
        # parked there is silently absent from it. Say so at creation: the
        # alternative is discovering it as a missing file much later, or not
        # at all.
        summary = self._open_work_summary(line)
        if summary is None:
            return
        label = f"the {name} anchor" if shared else line.tip
        note(
            f"forked from {label} ({self._change_id(base)[:8]}); "
            f"{line.working_copy} ({summary}) is not in the new workspace"
        )

    def workspace_base(self) -> Path:
        configured = str(self.config.get("workspace_dir", ".workspaces"))
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = self.default_root / path
        return path.resolve()

    def bank_workspaces(self) -> None:
        self._divergence_guard()
        self.unbankable.clear()
        self.banked_commits.clear()
        self.checked_banks.clear()
        for name in self.workspace_names():
            try:
                root = self.workspace_root(name)
                snapshot = self.jj.run("util", "snapshot", cwd=root, check=False)
                self._divergence_guard()
                if snapshot.returncode:
                    self.unbankable.add(name)
                    continue
                self.banked_commits[name] = self._commit_id(f"{name}@", cwd=root)
            except DivergenceStop:
                raise
            except KataError:
                self.unbankable.add(name)
                continue
        if self.unbankable:
            note(
                "leaving stale workspace(s) untouched: "
                + ", ".join(sorted(self.unbankable))
            )

    def _require_unchanged_banks(self, *names: str) -> None:
        changed: list[str] = []
        failed: list[str] = []
        for name in names:
            if name in self.checked_banks:
                continue
            expected = self.banked_commits.get(name)
            if expected is None:
                continue
            try:
                root = self.workspace_root(name)
            except DivergenceStop:
                raise
            except KataError:
                failed.append(name)
                continue
            observed = self.jj.run(
                "log",
                "--no-graph",
                "-r",
                f"{name}@",
                "-T",
                "commit_id",
                cwd=root,
                check=False,
            )
            commit_id = observed.stdout.strip()
            if observed.returncode or not commit_id:
                failed.append(name)
                continue
            if commit_id != expected:
                changed.append(name)
                continue
            self.checked_banks.add(name)
        if failed or changed:
            details: list[str] = []
            if changed:
                if len(changed) == 1:
                    details.append(
                        f"workspace {changed[0]!r} changed after it was banked"
                    )
                else:
                    details.append(
                        "workspaces changed after they were banked: "
                        + ", ".join(changed)
                    )
            if failed:
                details.append(
                    "workspace(s) could not be rechecked: " + ", ".join(failed)
                )
            raise KataError(
                "; ".join(details) + "; rebase refused; retry the Kata command",
                EXPECTED_STOP,
            )

    def _require_unchanged_descendant_banks(self, *revisions: str) -> None:
        roots = " | ".join(f"({revision})" for revision in revisions)
        affected = set(self._changes(f"working_copies() & descendants({roots})"))
        names = [
            name
            for name in self.banked_commits
            if self._change_id(f"{name}@") in affected
        ]
        self._require_unchanged_banks(*names)

    def _divergence_guard(self) -> None:
        for warning in self.divergence.check():
            note(warning)

    def _workspace_commits(self) -> dict[str, str]:
        return dict(
            line.split()
            for line in self.jj.lines(
                "workspace",
                "list",
                "-T",
                'name ++ " " ++ target.commit_id() ++ "\\n"',
                "--ignore-working-copy",
                cwd=self.default_root,
            )
        )

    def _rewrite(self, *args: str, cwd: Path, **options: Any) -> Result:
        self._divergence_guard()
        before = self._workspace_commits()
        try:
            result = self.jj.run(*args, cwd=cwd, **options)
        except KataError:
            self._divergence_guard()
            raise
        operation = self.divergence.operation()
        after = self._workspace_commits()
        self._divergence_guard()
        for name in before.keys() & after.keys():
            if before[name] != after[name] and name not in self.unbankable:
                self._update_rewritten_workspace(
                    name, before[name], after[name], operation["id"]
                )
        self._divergence_guard()
        return result

    def _update_rewritten_workspace(
        self, name: str, bank: str, rebased: str, operation: str, *, attempts: int = 0
    ) -> None:
        root = self.workspace_root(name)
        result = self.jj.run("workspace", "update-stale", cwd=root, check=False)
        copies = self.divergence.copies()
        change = self._change_id(f"{name}@")
        versions = copies.get(change, [])
        if versions:
            # Only this exact pair is eligible. A different fork, any foreign
            # divergence, or edits on the rebase side require the owner's judgment.
            candidates = [v["commit_id"] for v in versions if v["commit_id"] != rebased]
            eligible = (
                attempts < 3
                and len(versions) == 2
                and len(candidates) == 1
                and all(not v["immutable"] for v in versions)
                and not any(
                    key != change and any(not v["immutable"] for v in values)
                    for key, values in copies.items()
                )
            )
            if eligible:
                snapshot = candidates[0]
                try:
                    old = self.divergence.evolution(rebased)
                    new = self.divergence.evolution(snapshot)
                except KataError as error:
                    raise DivergenceStop(
                        f"cannot verify the update-stale fork owned by {name}: {error}; "
                        "repair in that workspace with jj-sensei's harmony skill"
                    ) from error
                snapshot_op = new["entry"]["operation"]
                eligible = (
                    [p["commit_id"] for p in old["predecessors"]] == [bank]
                    and [p["commit_id"] for p in new["predecessors"]] == [bank]
                    and old["entry"]["operation"]["id"] == operation
                    and old["unchanged"]
                    and snapshot_op["is_snapshot"]
                    and snapshot_op.get("workspace_name") == name
                    and "workspace update-stale"
                    in snapshot_op["attributes"].get("args", "")
                    and self._commit_id(f"{name}@") in {snapshot, rebased}
                    and not self._changes(f"children({snapshot} | {rebased})")
                )
            if not eligible:
                raise DivergenceStop(
                    f"divergent working copy owned by {name}: {change[:8]}; "
                    "fork does not match Kata's update-stale repair; "
                    "repair in that workspace with jj-sensei's harmony skill"
                )
            # Keep the snapshot's edit, transplant it onto the new parents, then
            # remove only the proven content-free rebase successor. Ordinary
            # commit operations preserve the operation log and immutable guard.
            self.jj.run(
                "rebase",
                "-r",
                snapshot,
                "-d",
                f"parents({rebased})",
                cwd=self.default_root,
            )
            transplanted = self._commit_id(f"change_id({change}) ~ {rebased}")
            # Reconciliation may keep the workspace ref on the bank's rebase
            # instead of on the dirty snapshot. Preserve that ref by copying the
            # proven transplant into its successor before retiring the other copy.
            pointer = self._commit_id(f"{name}@")
            if pointer == rebased:
                self.jj.run(
                    "restore",
                    "--from",
                    transplanted,
                    "--into",
                    rebased,
                    cwd=self.default_root,
                )
                repair_op = self.divergence.operation()["id"]
                repaired = self._commit_id(f"{name}@")
                self.jj.run("abandon", transplanted, cwd=self.default_root)
                bank = rebased
            else:
                repair_op = self.divergence.operation()["id"]
                repaired = transplanted
                self.jj.run("abandon", rebased, cwd=self.default_root)
                bank = snapshot
            self._divergence_guard()
            self._update_rewritten_workspace(
                name, bank, repaired, repair_op, attempts=attempts + 1
            )
            if self._conflicts(f"{name}@", root):
                self._conflict_stop(
                    f"repaired edits in {name} conflict with the new parent", root
                )
            note(
                f"repaired update-stale fork of {name}@ "
                "(edits made during Kata's rewrite were kept)"
            )
        elif result.returncode:
            raise KataError(
                f"could not update rewritten workspace {name}: {result.stderr.strip()}; "
                "repair in that workspace with jj-sensei's harmony skill",
                EXPECTED_STOP,
            )
        self._divergence_guard()

    def snapshot_one(self, root: Path) -> None:
        self._divergence_guard()
        result = self.jj.run("st", cwd=root, check=False)
        self._divergence_guard()
        if result.returncode:
            raise KataError(
                f"could not snapshot workspace at {root}: {result.stderr.strip()}; "
                "repair there with jj-sensei's harmony skill",
                EXPECTED_STOP,
            )

    def _ignore_workspace_base(self, base: Path) -> None:
        try:
            base.relative_to(self.default_root)
        except ValueError:
            return
        ignore = base / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")

    def _cleanup_created(self, name: str, anchor_id: str, ws_dir: Path) -> None:
        self._divergence_guard()
        if name in self.workspace_names():
            self.jj.run("workspace", "forget", name, cwd=self.default_root, check=False)
        if (
            anchor_id
            and self.bookmark_exists(name)
            and self._change_id(self.bookmark_revset(name)) == anchor_id
        ):
            self.jj.run("bookmark", "forget", name, cwd=self.default_root, check=False)
        if anchor_id and self._live(anchor_id):
            self._rewrite("abandon", anchor_id, cwd=self.default_root, check=False)
        if ws_dir.exists():
            shutil.rmtree(ws_dir)

    def _provision_path(self) -> Path | None:
        setting = self.config.get("provision_hook")
        if setting is None:
            return None
        provision = Path(str(setting))
        if not provision.is_absolute():
            provision = self.default_root / provision
        if not provision.exists():
            raise KataError(
                f"provision hook does not exist: {provision}",
                2,
            )
        if not provision.is_file() or not os.access(provision, os.X_OK):
            raise KataError(f"provision hook is not executable: {provision}", 2)
        return provision

    def _provision_lock_path(self, name: str) -> Path:
        return self.default_root / ".jj" / "kata-provision" / f"{name}.lock"

    @contextmanager
    def _provisioning(self, ws_dir: Path) -> Iterator[None]:
        # Held for as long as Kata waits on this workspace's hook, and only ever
        # tried, never waited on: the repository lock is still held here, and a
        # drop that finds it taken refuses instead of queueing. _create puts
        # every workspace at workspace_base()/NAME, so the directory names it.
        import fcntl

        name = ws_dir.name
        lock_path = self._provision_lock_path(name)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as lock_file:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise KataError(
                    f"an earlier provision hook for {name} is still running; "
                    f"workspace remains at {ws_dir}",
                    EXPECTED_STOP,
                ) from None
            # Closing the file releases the lock.
            yield

    def _require_not_provisioning(self, name: str) -> None:
        # Only drop asks, because only drop removes a workspace's directory. To
        # every other command a workspace being provisioned is one more workspace
        # with an editor at work in it, which banking already allows for.
        try:
            lock_file = self._provision_lock_path(name).open("rb")
        except FileNotFoundError:
            return
        import fcntl

        with lock_file:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                raise KataError(
                    f"{name} is still being provisioned; retry the drop after its "
                    "provision hook exits",
                    2,
                ) from None

    def _provision(self, provision: Path | None, ws_dir: Path) -> None:
        if provision is None:
            return
        # The workspace and any claim exist, so Kata's graph rewrites are over
        # and a hook that runs for minutes must not make other commands queue.
        # The provisioning lock is taken before the repository lock is given up
        # so that no drop can reach the directory in between.
        with self._provisioning(ws_dir):
            self._release_lock()
            self._run_provision_hook(provision, ws_dir)

    def _run_provision_hook(self, provision: Path, ws_dir: Path) -> None:
        note(f"provisioning workspace {ws_dir}")
        try:
            result = subprocess.run([str(provision), str(ws_dir)], check=False)
        except OSError as error:
            raise KataError(
                f"could not run provision hook; workspace remains at {ws_dir}: {error}",
                EXPECTED_STOP,
            ) from error
        if result.returncode:
            raise KataError(
                f"provision hook failed; workspace remains at {ws_dir}", EXPECTED_STOP
            )
        note(f"provisioned workspace {ws_dir}")

    def _create(
        self, segment: str, *, onto: str = "default", shared_claim: bool = False
    ) -> tuple[Path, Path | None]:
        # Creation is the only place a target is given. The workspace's name
        # records it, and every later command reads it back from there.
        self.require_default("start")
        self.validate_segment(segment)
        self.require_line(TargetLine(onto), "--onto names")
        name = TargetLine(onto).name_for(segment)
        line = self.feature_line(name)
        # The report of the work this fork leaves behind snapshots the line's
        # working copy where it is checked out. Asking for that directory now
        # refuses a line without one before anything is created.
        self._line_root(line)
        self.require_linear(line)
        self.require_forkable(line)
        self.require_closed_parent(line)
        provision = self._provision_path()
        ws_dir = self.workspace_base() / name
        if ws_dir.exists():
            raise KataError(f"workspace directory already exists: {ws_dir}", 2)
        if name in self.workspace_names() or self.bookmark_exists(name):
            raise KataError(f"workspace or bookmark {name!r} already exists", 2)

        ws_dir.parent.mkdir(parents=True, exist_ok=True)
        self._ignore_workspace_base(self.workspace_base())
        anchor_id = ""
        try:
            if shared_claim:
                # A shared anchor is a change on the default line, and a claim
                # never targets another line, so this deprecated branch names
                # `default` itself instead of the target.
                self._rewrite(
                    "new",
                    "--no-edit",
                    "-A",
                    "default@- & fork_point(default@-)",
                    "-B",
                    "default@",
                    "-m",
                    self.message("start", name),
                    cwd=self.default_root,
                )
                anchor_id = self._change_id("default@-")
                self.jj.run(
                    "bookmark", "create", name, "-r", anchor_id, cwd=self.default_root
                )
                revision = self.bookmark_revset(name)
            else:
                revision = line.tip
            # The revision is always given. Left to jj, the fork point is the
            # current workspace's `@-` before jj 0.48 and, from 0.48 on,
            # `revsets.workspace-add`: by default the closest immutable
            # ancestor of `@`. Kata's is the target's tip on every version.
            self.jj.run(
                "workspace", "add", str(ws_dir), "-r", revision, cwd=self.default_root
            )
        except DivergenceStop:
            raise
        except KataError:
            self._cleanup_created(name, anchor_id, ws_dir)
            raise
        self.note_excluded_work(name, line, revision, shared=shared_claim)
        return ws_dir, provision

    def start(self, name: str, *, onto: str = "default") -> Path:
        self._divergence_guard()
        ws_dir, provision = self._create(name, onto=onto)
        self._provision(provision, ws_dir)
        return ws_dir

    def _driver(self) -> ItemDriver:
        if self.item_driver is None:
            raise KataError(
                "claim needs an item driver; configure [items].driver "
                '(for example, driver = "kanban")',
                2,
            )
        return self.item_driver

    @staticmethod
    def _filesets(paths: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(f"root-file:{json.dumps(path)}" for path in paths)

    def _shared_anchor_context(self, name: str) -> tuple[str, str] | None:
        if not self.bookmark_exists(name):
            return None
        revision = self.bookmark_revset(name)
        targets = self._changes(revision)
        if len(targets) != 1:
            raise KataError(
                f"bookmark {name!r} is divergent and cannot be a Kata anchor", 2
            )
        # A shared anchor sits where its workspace leaves the default line.
        # Shared visibility is deprecated and a claim never targets another
        # line, so this names `default` itself instead of the target.
        at_fork = self._changes(f"{revision} & fork_point(default@ | {name}@)")
        if at_fork != targets:
            return None
        return f"({revision})-", revision

    def _workspace_visibility(self, name: str, root: Path | None = None) -> str:
        # A shared anchor records a claim, and claims stay on the default
        # line. A bookmark that shares the name of a workspace on another line
        # is therefore never an anchor.
        if not target_of(name).takes_claims:
            return "feature"
        context = self._shared_anchor_context(name)
        if context is None:
            return "feature"
        if self.item_driver is None:
            raise KataError(
                f"{name!r} has shared-anchor topology but no item driver; "
                "migrate or remove the legacy/ambiguous bookmark before continuing",
                2,
            )
        base, revision = context
        ownership = self.item_driver.transition(
            "owned",
            root=root or self.workspace_root(name),
            workspace=name,
            base_revision=base,
            revision=revision,
            visibility="shared",
        )
        description = self.jj.text(
            "log",
            "--no-graph",
            "-r",
            revision,
            "-T",
            "description",
            "--ignore-working-copy",
            cwd=self.default_root,
        )
        if ownership.items and description == self.message(
            "claim", name, tuple(sorted(ownership.items))
        ):
            return "shared"
        raise KataError(
            f"bookmark {name!r} occupies Kata's shared-anchor position but lacks "
            "matching visible claim evidence; rename or remove it before continuing",
            2,
        )

    def workspace_visibility(self, name: str, root: Path | None = None) -> str:
        """Return the visibility actually encoded by a live workspace's claim."""
        return self._workspace_visibility(name, root)

    def _item_context(self, name: str, visibility: str) -> tuple[str, str]:
        if visibility == "shared":
            revision = self.bookmark_revset(name)
            return f"({revision})-", revision
        return target_of(name).base(name), f"{name}@"

    def _transition(
        self,
        action: str,
        name: str,
        *,
        root: Path,
        requested: tuple[str, ...] = (),
        visibility: str | None = None,
    ) -> Transition:
        selected_visibility = visibility or self._workspace_visibility(name, root)
        base, revision = self._item_context(name, selected_visibility)
        return self._driver().transition(
            action,
            root=root,
            workspace=name,
            requested=requested,
            base_revision=base,
            revision=revision,
            visibility=selected_visibility,
        )

    def ownership(self, name: str, ws_dir: Path | None = None) -> Transition:
        # Claims stay on the default line, so a workspace on another line owns
        # nothing and the driver is not asked about it. A board in its tree is
        # that line's own copy, and Kata reads no ticket state from it.
        if not target_of(name).takes_claims:
            return Transition((), ())
        return self._transition("owned", name, root=ws_dir or self.workspace_root(name))

    def owned_items(self, name: str, ws_dir: Path | None = None) -> tuple[str, ...]:
        return self.ownership(name, ws_dir).items

    def live_owners(self, *, excluding: str | None = None) -> dict[str, str]:
        """Map each item a live feature workspace owns to that workspace.

        A feature-local claim exists only on its own line, so the default tree
        cannot say who holds an item; each workspace's committed state can.
        The driver is asked from the default workspace, so a stale or deleted
        workspace directory cannot hide a claim.
        """
        owners: dict[str, str] = {}
        if self.item_driver is None:
            return owners
        for name in self.claimants():
            if name == excluding:
                continue
            for item in self.ownership(name, self.default_root).items:
                owners.setdefault(item, name)
        return owners

    def _claimed_elsewhere(
        self, items: tuple[str, ...], claimant: str
    ) -> dict[str, str]:
        owners = self.live_owners(excluding=claimant)
        return {item: owners[item] for item in items if item in owners}

    def _require_unclaimed(self, items: tuple[str, ...], claimant: str) -> None:
        claimed = self._claimed_elsewhere(items, claimant)
        if claimed:
            raise KataError(
                "; ".join(
                    f"item {item!r} is already claimed by workspace {owner!r}"
                    for item, owner in claimed.items()
                ),
                2,
            )

    def _validate_item_edits(
        self, name: str, items: tuple[str, ...] | None = None
    ) -> None:
        # The check protects the WIP tickets that other workspaces have
        # claimed. Claims stay on the default line, so it runs for every
        # workspace whose changes fold into that line: one that targets
        # `default`, and a shard below one, which folds in through its
        # parent. Nothing below a declared line can reach a claimed ticket:
        # there, ticket files are ordinary files.
        lineage = self.lineage(name)
        if self.item_driver is None or not lineage[-1].takes_claims:
            return
        # A ticket the parent claimed after a shard forked is in WIP at the
        # parent's `@` and nowhere in the shard's tree, as a shared claim is
        # at `default@` for a workspace that forked before it. The driver is
        # therefore given the working copy of every line on the way.
        self.item_driver.validate_edits(
            root=self.workspace_root(name),
            workspace=name,
            owned=self.owned_items(name) if items is None else items,
            base_revision=target_of(name).base(name),
            line_revisions=tuple(line.working_copy for line in lineage),
            paths=self._unintegrated_paths(name),
        )

    def _claim_change(
        self, name: str, ws_dir: Path, paths: tuple[str, ...]
    ) -> str | None:
        # The change a later claim is folded into, or None when the claim
        # must be a change of its own. A frozen workspace's shards are built
        # on its claim change, so folding into it would rewrite every one of
        # them.
        if not paths or self.shards(name):
            return None
        changes = self.jj.lines(
            "log",
            "--no-graph",
            "-r",
            f"{target_of(name).stack(name)} ~ empty()",
            "-T",
            'change_id ++ "\\n"',
            "--ignore-working-copy",
            "--",
            *self._filesets(paths),
            cwd=ws_dir,
        )
        return changes[0] if len(changes) == 1 else None

    def adopt(
        self, into: str, items: list[str], *, visibility: str | None = None
    ) -> None:
        self._divergence_guard()
        if not items:
            raise KataError("claim needs at least one item", 2)
        line = self.feature_line(into)
        if not line.takes_claims:
            # Everything below, and the return of a claim in `drop`, names
            # `default` on the premise that this refusal holds.
            raise KataError(
                f"claims stay on the default line, and {into!r} targets "
                f"{line.workspace!r}; claim the item into a workspace on the "
                "default line",
                2,
            )
        ws_dir = self.workspace_root(into)
        if len(set(items)) != len(items):
            raise KataError("an item may only be named once", 2)
        requested = tuple(items)

        if visibility is None:
            # A workspace that already existed is checked here, before its tree
            # or history changes. `claim` checks the one it creates before
            # creating it, and passes that workspace's visibility.
            self._require_unclaimed(requested, into)
        selected_visibility = visibility or self._workspace_visibility(into, ws_dir)
        if selected_visibility == "shared":
            # A shared claim is written in the default working copy and squashed
            # into its anchor on the default line. Shared visibility is
            # deprecated and a claim never targets another line, so this branch
            # uses the default workspace and its `@` instead of the target's.
            if self._shared_anchor_context(into) is None:
                raise KataError(f"no shared claim anchor named {into!r}", 2)
            self.bank_workspaces()
            existing = self._transition(
                "owned", into, root=ws_dir, visibility="shared"
            ).items
            transition = self._transition(
                "claim",
                into,
                root=self.default_root,
                requested=requested,
                visibility="shared",
            )
            try:
                if transition.paths:
                    self._rewrite(
                        "squash",
                        "--keep-emptied",
                        "--from",
                        "@",
                        "--into",
                        self.bookmark_revset(into),
                        "-m",
                        self.message(
                            "claim", into, tuple(sorted(set(existing + requested)))
                        ),
                        "--",
                        *self._filesets(transition.paths),
                        cwd=self.default_root,
                    )
                else:
                    self._rewrite(
                        "describe",
                        self.bookmark_revset(into),
                        "-m",
                        self.message(
                            "claim", into, tuple(sorted(set(existing + requested)))
                        ),
                        cwd=self.default_root,
                    )
            except DivergenceStop:
                raise
            except KataError:
                if transition.paths:
                    self._rewrite(
                        "restore",
                        "--",
                        *self._filesets(transition.paths),
                        cwd=self.default_root,
                        check=False,
                    )
                self._divergence_guard()
                raise
            self._divergence_guard()
            return

        existing_ownership = self.ownership(into, ws_dir)
        existing = existing_ownership.items
        claim_change = self._claim_change(into, ws_dir, existing_ownership.paths)
        transition = self._transition("claim", into, root=ws_dir, requested=requested)
        try:
            claimed = tuple(sorted(set(existing + requested)))
            description = self.message("claim", into, claimed)
            if not transition.paths:
                return
            if claim_change:
                self._rewrite(
                    "squash",
                    "--keep-emptied",
                    "--from",
                    "@",
                    "--into",
                    claim_change,
                    "-m",
                    description,
                    "--",
                    *self._filesets(transition.paths),
                    cwd=ws_dir,
                )
            else:
                self._commit_below(ws_dir, "@", description, transition.paths)
        except DivergenceStop:
            raise
        except KataError:
            if transition.paths:
                self._rewrite(
                    "restore",
                    "--",
                    *self._filesets(transition.paths),
                    cwd=ws_dir,
                    check=False,
                )
            raise

    def claim(
        self,
        items: list[str],
        *,
        into: str | None = None,
        or_start: bool = False,
        workspace_name: str | None = None,
        onto: str | None = None,
    ) -> Path | None:
        self._divergence_guard()
        if onto is not None:
            # `start` takes a target and `claim` never does, whatever the
            # target is: a release line carries its own copy of the board, so
            # a claim made there would fork ticket state.
            raise KataError(
                "claim takes no --onto: claims stay on the default line; "
                "`kata start NAME --onto LINE` starts a workspace on another "
                "line, and that workspace claims nothing",
                2,
            )
        if into:
            if or_start or workspace_name:
                raise KataError("--into does not combine with --or-start or --name", 2)
            self.require_default("claim --into")
            self.adopt(into, items)
            note(f"claimed {', '.join(items)} into {into}")
            return None

        if not self.on_default:
            if or_start:
                raise KataError("--or-start only runs from default", 2)
            name = self.current_workspace_name()
            self.adopt(name, items)
            note(f"claimed {', '.join(items)} into {name}")
            return None

        if workspace_name is None and len(items) != 1:
            raise KataError(
                "claim needs --name when starting a workspace for multiple items", 2
            )
        name = workspace_name or items[0]
        requested = tuple(items)
        # The new workspace forks from default@-, where a feature-local claim
        # held elsewhere is invisible, so the driver would move the item again.
        # A live workspace already called `name` is left to _create's refusal.
        if or_start:
            if self.item_driver is None:
                return self.start(name)
            probe = self.item_driver.transition(
                "probe",
                root=self.default_root,
                workspace=name,
                requested=requested,
                visibility=self.claim_visibility,
            )
            if probe.items != requested or self._claimed_elsewhere(requested, name):
                return self.start(name)
        else:
            self._require_unclaimed(requested, name)

        ws_dir, provision = self._create(
            name, shared_claim=self.claim_visibility == "shared"
        )
        anchor_id = (
            self._change_id(self.bookmark_revset(name))
            if self.bookmark_exists(name)
            else ""
        )
        try:
            self.adopt(name, items, visibility=self.claim_visibility)
        except DivergenceStop:
            raise
        except KataError:
            self._cleanup_created(name, anchor_id, ws_dir)
            raise
        if self.claim_visibility == "shared":
            self._note_shared_deprecation()
        self._provision(provision, ws_dir)
        return ws_dir

    def _note_shared_deprecation(self) -> None:
        # Said only by a claim that has just created a shared workspace: that is
        # where the setting takes effect, and the remedy is the setting. A claim
        # into an existing workspace follows that workspace's own visibility,
        # whatever the configuration says now.
        replacement = 'set [items] visibility = "feature" for feature-local visibility'
        # `kanban wip` derives ownership through the bundled driver and refuses
        # under any other, so only a Kanban repository is pointed at it.
        if section(self.config, "items").get("driver") == "kanban":
            replacement += " and list live claims with kata kanban wip"
        note(
            "shared claim visibility is deprecated: refreshing or integrating a "
            "shared workspace rewrites every other workspace above its anchor; "
            + replacement
        )

    def archive(self) -> None:
        self._divergence_guard()
        if self.on_default:
            raise KataError("'archive' runs from a feature workspace", 2)
        name = self.current_workspace_name()
        self.unfrozen_line(name)
        ws_dir = self.current_root
        self._require_empty_tip(name, ws_dir, command="archive")
        visibility = self._workspace_visibility(name, ws_dir)

        archive_name = f"archive-{name}"
        if self.bookmark_exists(archive_name):
            raise KataError(f"bookmark {archive_name!r} already exists", 2)

        archive_tip = f"{name}@-"
        archive_tip_id = self._change_id(archive_tip, cwd=ws_dir)
        base = (
            self.bookmark_revset(name)
            if visibility == "shared"
            else target_of(name).base(name)
        )
        stack = f"{base}..{archive_tip}"
        if not self._changes(f"({stack}) ~ empty()", cwd=ws_dir):
            raise KataError(f"{name} has no work to archive", 2)

        if visibility == "shared":
            roots = self._changes(f"roots({stack})", cwd=ws_dir)
            heads = self._changes(f"heads({stack})", cwd=ws_dir)
            if (
                len(roots) != 1
                or heads != [archive_tip_id]
                or not self._parents_match(roots, base, ws_dir)
            ):
                raise KataError(
                    f"{name}'s work is not one claim-rooted stack and cannot be "
                    "archived",
                    2,
                )

        self.bank_workspaces()
        if name in self.unbankable:
            raise KataError(
                f"{name!r} could not be snapshotted and was left untouched", 2
            )
        self._require_unchanged_banks(name)

        duplicate_id = ""
        created_bookmark = False
        before = set(self._changes("heads(all())"))
        try:
            self.jj.run(
                "bookmark",
                "create",
                archive_name,
                "-r",
                archive_tip_id,
                cwd=ws_dir,
            )
            created_bookmark = True
            if visibility == "shared":
                self._rewrite("duplicate", "-r", base, cwd=ws_dir)
                created = set(self._changes("heads(all())")) - before
                if len(created) != 1:
                    raise KataError(
                        "could not identify the duplicated claim; inspect the "
                        "workspace before retrying",
                        EXPECTED_STOP,
                    )
                duplicate_id = created.pop()
                self._rewrite(
                    "rebase",
                    "-r",
                    f"{base}..{self.bookmark_revset(archive_name)}",
                    "-d",
                    duplicate_id,
                    cwd=ws_dir,
                )
            else:
                self._rewrite("new", "-r", base, cwd=ws_dir)
        except DivergenceStop:
            raise
        except KataError:
            if created_bookmark and self.bookmark_exists(archive_name):
                self.jj.run("bookmark", "forget", archive_name, cwd=ws_dir, check=False)
            if duplicate_id and self._live(duplicate_id):
                self._rewrite("abandon", duplicate_id, cwd=ws_dir, check=False)
            self._divergence_guard()
            raise

        self._divergence_guard()
        if (
            not self._parents_match([f"{name}@"], base, ws_dir)
            or not self._is_empty(f"{name}@", cwd=ws_dir)
            or self._change_id(self.bookmark_revset(archive_name)) != archive_tip_id
        ):
            raise KataError(
                f"archived work as {archive_name}, but the resulting topology needs "
                "inspection",
                EXPECTED_STOP,
            )
        suffix = " above its claim" if visibility == "shared" else " at its base"
        note(f"archived {name}'s work as {archive_name}; {name}@ is ready{suffix}")

    def _conflicts(self, revset: str, cwd: Path) -> bool:
        return bool(
            self.jj.run(
                "log",
                "--no-graph",
                "-r",
                f"({revset}) & conflicts()",
                "-T",
                "change_id",
                "--ignore-working-copy",
                cwd=cwd,
                check=False,
            ).stdout.strip()
        )

    def _conflict_stop(self, what: str, ws_dir: Path) -> None:
        raise KataError(
            f"{what}; resolve it in {ws_dir} with jj-sensei's harmony skill, then retry",
            EXPECTED_STOP,
        )

    def _parents_match(self, revisions: list[str], parent: str, cwd: Path) -> bool:
        expected = set(self._changes(parent, cwd=cwd))
        return bool(expected) and all(
            set(self._changes(f"parents({revision})", cwd=cwd)) == expected
            for revision in revisions
        )

    def _refresh_detach(self, name: str) -> bool:
        line = target_of(name)
        self.require_linear(line)
        ws_dir = self.workspace_root(name)
        revset = line.stack(name)
        if not self._changes(revset, cwd=ws_dir):
            return False
        roots = self._changes(f"roots({revset})", cwd=ws_dir)
        if self._parents_match(roots, line.tip, ws_dir):
            return False
        self._require_unchanged_descendant_banks(revset)
        self._rewrite("rebase", "-r", revset, "-d", line.tip, cwd=ws_dir)
        conflicted = self._conflicts(revset, ws_dir)
        if conflicted:
            self._conflict_stop(
                f"{name} now conflicts with the {line.workspace} tip", ws_dir
            )
        return True

    def _refresh_reorder(self, name: str) -> bool:
        self.require_linear(target_of(name))
        # Reordering moves a shared anchor along the default line. Shared
        # visibility is deprecated and a claim never targets another line, so
        # the rest of this names `default` itself instead of the target.
        ws_dir = self.workspace_root(name)
        if not self.bookmark_exists(name):
            raise KataError(f"{name!r} has no shared claim anchor", 2)
        roots = self._changes(f"roots(default@..{name}@)")
        if len(roots) != 1:
            raise KataError(
                f"{name}'s stack has {len(roots)} roots; it cannot be reordered", 2
            )
        root = roots[0]
        anchor = self.bookmark_revset(name)
        anchor_is_current = self._parents_match(["default@"], anchor, self.default_root)
        stack_is_current = self._parents_match([root], anchor, self.default_root)
        if anchor_is_current and stack_is_current:
            return False
        self._require_unchanged_descendant_banks(anchor, "default@")
        self._rewrite(
            "rebase",
            "-r",
            anchor,
            "-B",
            "default@",
            cwd=self.default_root,
        )
        stack = f"{root}:: & ::{name}@"
        self._rewrite("rebase", "-r", stack, "-d", anchor, cwd=self.default_root)
        if self._conflicts(stack, self.default_root):
            self._conflict_stop(f"{name} now conflicts with default", ws_dir)
        return True

    @staticmethod
    def _report_refresh(name: str, changed: bool) -> None:
        if changed:
            note(f"refreshed {name}")
        else:
            note(f"refresh of {name} was a no-op")

    def _refresh_workspace(self, name: str) -> bool:
        if self._workspace_visibility(name) == "shared":
            changed = self._refresh_reorder(name)
        else:
            changed = self._refresh_detach(name)
        # A rewrite stops on the conflicts it causes. A feature that is already
        # current can still carry one from an earlier rewrite, even under a
        # clean tip, and must not report a successful refresh.
        ws_dir = self.workspace_root(name)
        if self._conflicts(target_of(name).stack(name), ws_dir):
            self._conflict_stop(f"{name} has unresolved conflicts", ws_dir)
        return changed

    def _refreshable(self) -> list[str]:
        """Name the features that ``refresh --all`` acts on.

        A workspace Kata cannot address is left to banking, which reports it
        beside the stale ones. One whose name Kata can read but whose target
        it cannot use is reported here and left alone: refreshing it would
        rebase it onto a line it does not belong to. So is one frozen by its
        shards, which are refreshed onto it where it stands.
        """
        features: list[str] = []
        for name in self.features():
            if not is_name(name):
                continue
            try:
                self.feature_line(name)
            except KataError as error:
                if error.code != 2:
                    raise
                note(f"leaving {name} untouched: {error}")
                continue
            frozen = self.frozen(name)
            if frozen:
                note(f"leaving {name} untouched: {frozen}")
                continue
            features.append(name)
        return features

    def refresh(self, name: str | None = None, *, all_workspaces: bool = False) -> None:
        self._divergence_guard()
        if all_workspaces:
            self.require_default("refresh --all")
            if name:
                raise KataError("refresh --all takes no workspace name", 2)
            features = self._refreshable()
            self.bank_workspaces()
            features = [item for item in features if item not in self.unbankable]
            changed = 0
            try:
                for feature in features:
                    self._validate_item_edits(feature)
                for feature in features:
                    changed += self._refresh_workspace(feature)
            except DivergenceStop:
                raise
            except KataError:
                self._divergence_guard()
                raise
            self._divergence_guard()
            note(
                f"refreshed {changed} workspace(s); "
                f"{len(features) - changed} already current"
            )
            return

        if self.on_default:
            if not name:
                raise KataError(
                    "refresh needs a workspace name on default, or --all", 2
                )
            self.unfrozen_line(name)
            self.bank_workspaces()
            try:
                if name in self.unbankable:
                    raise KataError(
                        f"{name!r} could not be snapshotted and was left untouched", 2
                    )
                self._validate_item_edits(name)
                changed = self._refresh_workspace(name)
            except DivergenceStop:
                raise
            except KataError:
                self._divergence_guard()
                raise
            self._divergence_guard()
            self._report_refresh(name, changed)
            return

        current = self.current_workspace_name()
        if name and name != current:
            raise KataError("a feature workspace may only refresh itself", 2)
        self.unfrozen_line(current)
        self.bank_workspaces()
        try:
            if current in self.unbankable:
                raise KataError(
                    f"{current!r} could not be snapshotted and was left untouched", 2
                )
            self._validate_item_edits(current)
            changed = self._refresh_workspace(current)
        except DivergenceStop:
            raise
        except KataError:
            self._divergence_guard()
            raise
        self._divergence_guard()
        self._report_refresh(current, changed)

    def _require_empty_tip(self, name: str, ws_dir: Path, *, command: str) -> None:
        self.snapshot_one(ws_dir)
        if not self._is_empty(f"{name}@", cwd=ws_dir):
            raise KataError(
                f"{name}@ still holds work; commit it and leave an empty change",
                EXPECTED_STOP,
            )
        description = self.jj.text(
            "log",
            "--no-graph",
            "-r",
            f"{name}@",
            "-T",
            "description",
            "--ignore-working-copy",
            cwd=ws_dir,
        )
        if description:
            raise KataError(
                f"{name}@ is described but empty; finish or clear it before {command}",
                EXPECTED_STOP,
            )

    def _require_closed(self, name: str, ws_dir: Path) -> None:
        self._require_empty_tip(name, ws_dir, command="integrate")

    def _require_unconflicted(self, name: str, ws_dir: Path) -> None:
        # Folding checks only the target line's resulting working copy, and
        # only after the rewrite. A conflict already on either line has to stop
        # integration first: one resolved later in the feature would otherwise
        # land its conflicted change on the target line and report success.
        line = target_of(name)
        line_root = self._line_root(line)
        self.snapshot_one(line_root)
        if self._conflicts(f"{line.working_copy} | {line.tip}", self.default_root):
            self._conflict_stop(
                f"the {line.workspace} line has unresolved conflicts", line_root
            )
        if self._conflicts(line.stack(name), ws_dir):
            self._conflict_stop(f"{name} has unresolved conflicts", ws_dir)

    def _complete_feature_items(
        self,
        name: str,
        ws_dir: Path,
        items: tuple[str, ...],
        *,
        visibility: str,
    ) -> None:
        if not items:
            return
        transition = self._transition(
            "complete",
            name,
            root=ws_dir,
            requested=items,
            visibility=visibility,
        )
        if not transition.paths:
            return
        try:
            self._rewrite(
                "commit",
                "-m",
                self.message("complete", name, items),
                "--",
                *self._filesets(transition.paths),
                cwd=ws_dir,
            )
        except DivergenceStop:
            raise
        except KataError:
            self._rewrite(
                "restore",
                "--from",
                f"{name}@",
                "--",
                *self._filesets(transition.paths),
                cwd=ws_dir,
                check=False,
            )
            raise

    def _place_feature(self, name: str, ws_dir: Path) -> None:
        # Both rebases move changes that belong to other workspaces, so both
        # are issued from default_root, the coordinator's directory. Where the
        # changes go is the target line's business.
        line = target_of(name)
        wc_id = self._change_id(f"{name}@", cwd=ws_dir)
        selection = line.closed_stack(name)
        if self._changes(selection):
            self._require_unchanged_descendant_banks(selection, line.working_copy)
            self._rewrite(
                "rebase",
                "-r",
                selection,
                "-A",
                line.linear_tip,
                "-B",
                line.working_copy,
                cwd=self.default_root,
            )
            if self._conflicts(line.working_copy, self.default_root):
                self._conflict_stop(
                    f"folding {name} into {line.workspace} conflicts with the "
                    f"{line.workspace} line",
                    self._line_root(line),
                )
        if self._live(wc_id):
            self._rewrite("rebase", "-r", wc_id, "-d", line.tip, cwd=self.default_root)

    def _place_shared(self, name: str, ws_dir: Path) -> tuple[str, bool, str]:
        # Folding a shared claim moves its anchor, a change on the default
        # line. Shared visibility is deprecated and a claim never targets
        # another line, so this names `default` itself instead of the target.
        claim_id = self._change_id(self.bookmark_revset(name))
        claim_empty = self._is_empty(self.bookmark_revset(name))
        wc_id = self._change_id(f"{name}@", cwd=ws_dir)
        self._refresh_detach(name)
        fork_parent = self.jj.run(
            "log",
            "--no-graph",
            "-r",
            f"fork_point(default@..{name}@)-",
            "-T",
            "change_id",
            "--ignore-working-copy",
            cwd=self.default_root,
            check=False,
        ).stdout.strip()
        if fork_parent and fork_parent != claim_id:
            self._require_unchanged_descendant_banks(fork_parent)
            self._rewrite(
                "rebase",
                "-r",
                self.bookmark_revset(name),
                "-A",
                f"fork_point(default@..{name}@)-",
                cwd=self.default_root,
            )
            if self._conflicts(f"{self.bookmark_revset(name)}::", self.default_root):
                self._conflict_stop(
                    f"re-joining {name}'s claim conflicts with default", ws_dir
                )
        selection = f"{self.bookmark_revset(name)} | default@..{name}@-"
        self._require_unchanged_descendant_banks(selection, "default@")
        self._rewrite(
            "rebase",
            "-r",
            selection,
            "-A",
            "default@- & fork_point(default@-)",
            "-B",
            "default@",
            cwd=self.default_root,
        )
        if self._conflicts("default@", self.default_root):
            self._conflict_stop(
                f"folding {name} into default conflicts", self.default_root
            )
        return claim_id, claim_empty, wc_id

    def integrate(self, name: str | None = None) -> None:
        self._divergence_guard()
        if name is None and self.on_default:
            raise KataError("integrate needs a workspace name on default", 2)
        feature = name or self.current_workspace_name()
        line = self.unfrozen_line(feature)
        self.require_self_or_default(feature)
        ws_dir = self.workspace_root(feature)
        self.require_linear(line)
        self._require_closed(feature, ws_dir)
        self._require_unconflicted(feature, ws_dir)
        behind = self._changes(line.missing_from(feature))
        if behind:
            raise KataError(
                f"{feature} is behind {line.workspace}; run kata refresh inside it "
                "first",
                2,
            )
        items = self.owned_items(feature, ws_dir) if self.item_driver else ()
        self._validate_item_edits(feature, items)
        # A bookmark named after the workspace is positive evidence of a claim
        # anchor. Deriving no items from one means Kata could not read the claim
        # — usually its marker commit has drifted below the fork point — and the
        # integrate would otherwise report success having moved nothing on the
        # board. A workspace with no such bookmark is indistinguishable from a
        # bare start that owns nothing by design, so it stays quiet. So does a
        # workspace on a line that takes no claims, where such a bookmark is
        # no anchor.
        unread_claim = (
            bool(self.item_driver)
            and line.takes_claims
            and not items
            and self.bookmark_exists(feature)
        )
        visibility = self._workspace_visibility(feature, ws_dir)
        try:
            self._complete_feature_items(feature, ws_dir, items, visibility=visibility)

            if visibility == "feature":
                self.bank_workspaces()
                self._refresh_detach(feature)
                self._place_feature(feature, ws_dir)
            else:
                self.bank_workspaces()
                claim_id, claim_empty, wc_id = self._place_shared(feature, ws_dir)
                self.jj.run("bookmark", "forget", feature, cwd=self.default_root)
                if claim_empty and self._live(claim_id):
                    self._rewrite("abandon", claim_id, cwd=self.default_root)
                if self._live(wc_id):
                    # As in _place_shared, the line is `default` itself: this
                    # `@-` is its tip only because the command runs in the
                    # default workspace.
                    self._rewrite(
                        "rebase", "-r", wc_id, "-d", "@-", cwd=self.default_root
                    )
        except DivergenceStop:
            raise
        except KataError:
            self._divergence_guard()
            raise
        self._divergence_guard()
        if unread_claim:
            note(
                f"{feature} has a claim anchor Kata could not read, so no item "
                "transition ran and the board is unchanged; check the item's "
                "column by hand"
            )
        note(f"integrated {feature}; retire it with kata drop {feature}")

    def _unintegrated_changes(self, name: str) -> list[str]:
        return self._changes(f"({target_of(name).stack(name)}) ~ empty()")

    def _unintegrated_paths(self, name: str) -> set[str]:
        paths: set[str] = set()
        for change in self._unintegrated_changes(name):
            paths.update(
                self.jj.lines(
                    "diff",
                    "-r",
                    change,
                    "-T",
                    'if(status == "renamed", source.path() ++ "\\n") '
                    '++ target.path() ++ "\\n"',
                    "--ignore-working-copy",
                    cwd=self.default_root,
                )
            )
        return paths

    def _drop_one(
        self,
        name: str,
        ws_dir: Path,
        *,
        expected_wc: str,
        visibility: str,
        changed_state: bool = False,
    ) -> None:
        self.bank_workspaces()
        self.snapshot_one(ws_dir)
        observed_wc = self._commit_id(f"{name}@", cwd=ws_dir)
        if observed_wc != expected_wc:
            code = EXPECTED_STOP if changed_state else 2
            raise KataError(
                f"{name} changed after drop preflight; its workspace was preserved",
                code,
            )
        claim_id = (
            self._change_id(self.bookmark_revset(name))
            if visibility == "shared" and self.bookmark_exists(name)
            else ""
        )
        stack = self._changes(target_of(name).stack(name))
        self.jj.run("workspace", "forget", name, cwd=self.default_root)
        if claim_id:
            self.jj.run("bookmark", "forget", name, cwd=self.default_root)
        live = [
            change for change in [claim_id, *stack] if change and self._live(change)
        ]
        if live:
            self._rewrite("abandon", *dict.fromkeys(live), cwd=self.default_root)
        if ws_dir.exists():
            try:
                shutil.rmtree(ws_dir)
            except OSError as error:
                raise KataError(
                    f"workspace history was retired but {ws_dir} could not be removed: "
                    f"{error}",
                    EXPECTED_STOP,
                ) from error
        self._provision_lock_path(name).unlink(missing_ok=True)
        self._divergence_guard()

    def _commit_below(
        self, root: Path, revision: str, description: str, paths: tuple[str, ...]
    ) -> str:
        # jj commit would describe the working-copy change itself, handing its
        # change ID and description to Kata's commit and relocating the author's
        # own work to a fresh, undescribed change. Insert Kata's commit below it
        # instead so the change the author is editing survives untouched.
        # --keep-emptied covers the same invariant for an empty working copy,
        # which jj would otherwise abandon and replace with a new change ID.
        self._rewrite("new", "--no-edit", "-B", revision, "-m", description, cwd=root)
        created = self._change_id(f"({revision})-", cwd=root)
        try:
            self._rewrite(
                "squash",
                "--keep-emptied",
                "--from",
                revision,
                "--into",
                created,
                "-m",
                description,
                "--",
                *self._filesets(paths),
                cwd=root,
            )
        except DivergenceStop:
            raise
        except KataError:
            if self._live(created):
                self._rewrite("abandon", created, cwd=root, check=False)
            raise
        return created

    def _retire_claim(self, name: str) -> None:
        # A shared claim's move out of the origin column lives on the default
        # line, and drop abandons it. The return has to be a diff against the
        # tree that survives that abandon; retiring the anchor afterwards
        # instead rebases the return over the very move it re-does, colliding
        # add against add on the coordinator's line.
        claim_id = self._change_id(self.bookmark_revset(name))
        self.bank_workspaces()
        self.jj.run("bookmark", "forget", name, cwd=self.default_root)
        if self._live(claim_id):
            self._rewrite("abandon", claim_id, cwd=self.default_root)
        self._divergence_guard()

    def _require_no_new_conflicts(self, name: str, before: set[str]) -> None:
        introduced = [
            change for change in self._changes("conflicts()") if change not in before
        ]
        if not introduced:
            return
        raise KataError(
            f"dropped {name}, but it left conflicts in {', '.join(introduced)}; "
            f"resolve them in {self.default_root} with jj-sensei's harmony skill",
            EXPECTED_STOP,
        )

    @staticmethod
    def _capture_paths(root: Path, paths: tuple[str, ...]) -> dict[str, bytes | None]:
        captured: dict[str, bytes | None] = {}
        try:
            for relative in paths:
                path = root / relative
                captured[relative] = path.read_bytes() if path.is_file() else None
        except OSError as error:
            raise KataError(
                f"could not capture item paths in {root}: {error}", 2
            ) from error
        return captured

    @staticmethod
    def _restore_captured(root: Path, captured: dict[str, bytes | None]) -> None:
        for relative, content in captured.items():
            path = root / relative
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)

    def _default_paths_changed(self, revision: str, paths: tuple[str, ...]) -> bool:
        # This and _apply_paths serve only the return of claimed items. A claim
        # is never made against a line other than default, so a return compares
        # with `default@` and lands in the default working copy by name instead
        # of through the workspace's target.
        if not paths:
            return False
        return bool(
            self.jj.lines(
                "diff",
                "--name-only",
                "--from",
                revision,
                "--to",
                "default@",
                "--ignore-working-copy",
                "--",
                *self._filesets(paths),
                cwd=self.default_root,
            )
        )

    def _apply_paths(
        self, name: str, items: tuple[str, ...], captured: dict[str, bytes | None]
    ) -> bool:
        if not captured:
            return False
        self._restore_captured(self.default_root, captured)
        paths = tuple(captured)
        changed = self.jj.lines(
            "diff",
            "--name-only",
            "--",
            *self._filesets(paths),
            cwd=self.default_root,
        )
        if not changed:
            return False
        self._commit_below(
            self.default_root, "default@", self.message("return", name, items), paths
        )
        return True

    def drop(
        self,
        name: str | None,
        *,
        force: bool = False,
        return_items: bool = False,
    ) -> None:
        self._divergence_guard()
        self.require_default("drop")
        if not name:
            raise KataError("drop needs a workspace name", 2)
        self.unfrozen_line(name)
        ws_dir = self.workspace_root(name)
        self._require_not_provisioning(name)
        self.snapshot_one(ws_dir)
        visibility = self._workspace_visibility(name, ws_dir)
        pretransition_wc = self._commit_id(f"{name}@", cwd=ws_dir)
        conflicted_before = set(self._changes("conflicts()"))

        captured: dict[str, bytes | None] | None = None
        returned_items: tuple[str, ...] = ()
        ownership: Transition | None = None
        if return_items:
            # A return compares with `default` and lands there by name, not
            # through the workspace's target; see _default_paths_changed.
            if self.item_driver is None:
                raise KataError("this workspace has no configured item driver", 2)
            ownership = self.ownership(name, ws_dir)
            returned_items = ownership.items
            if not returned_items:
                raise KataError(f"{name!r} owns no work items", 2)
            if self._conflicts(target_of(name).stack(name), ws_dir):
                self._conflict_stop(
                    f"{name} has unresolved conflicts and cannot return items",
                    ws_dir,
                )
            base, revision = self._item_context(name, visibility)
            expected_default = self._commit_id(
                revision if visibility == "shared" else base
            )
            if self._default_paths_changed(expected_default, ownership.paths):
                raise KataError(
                    "default changed one or more owned item paths after this claim; "
                    "return refused without overwriting coordinator work",
                    2,
                )

        unintegrated = self._unintegrated_changes(name)
        if unintegrated and not force:
            at_risk = not return_items or bool(
                self._unintegrated_paths(name)
                - set(ownership.paths if ownership else ())
            )
            if at_risk:
                raise KataError(
                    f"{name} has un-integrated work; integrate it or use --force", 2
                )

        if return_items:
            transition = self._transition(
                "return",
                name,
                root=ws_dir,
                requested=returned_items,
                visibility=visibility,
            )
            if self._default_paths_changed(expected_default, transition.paths):
                if transition.paths:
                    self._rewrite(
                        "restore",
                        "--from",
                        pretransition_wc,
                        "--",
                        *self._filesets(transition.paths),
                        cwd=ws_dir,
                        check=False,
                    )
                raise KataError(
                    "default changed an item path during return; the workspace was "
                    "restored and preserved",
                    2,
                )
            captured = self._capture_paths(ws_dir, transition.paths)
            self.snapshot_one(ws_dir)
            if visibility == "shared" and self.bookmark_exists(name):
                self._retire_claim(name)
                self.snapshot_one(ws_dir)
            expected_wc = self._commit_id(f"{name}@", cwd=ws_dir)
            default_before = self._capture_paths(self.default_root, transition.paths)
            try:
                committed = self._apply_paths(name, returned_items, captured)
            except DivergenceStop:
                raise
            except (KataError, OSError) as error:
                self._restore_captured(self.default_root, default_before)
                if transition.paths:
                    self._rewrite(
                        "restore",
                        "--from",
                        pretransition_wc,
                        "--",
                        *self._filesets(transition.paths),
                        cwd=ws_dir,
                        check=False,
                    )
                if isinstance(error, KataError):
                    raise
                raise KataError(
                    f"could not apply returned item paths: {error}", 2
                ) from error
            self._drop_one(
                name,
                ws_dir,
                expected_wc=expected_wc,
                visibility=visibility,
                changed_state=committed,
            )
            self._require_no_new_conflicts(name, conflicted_before)
            if committed:
                note(f"dropped {name} and returned its item edits")
            else:
                note(f"dropped {name}; its items required no repository edit")
            return

        self._drop_one(
            name,
            ws_dir,
            expected_wc=pretransition_wc,
            visibility=visibility,
        )
        self._require_no_new_conflicts(name, conflicted_before)
        note(f"dropped {name}")
