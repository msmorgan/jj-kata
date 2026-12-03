"""The line a workspace forks from, refreshes onto, and integrates into.

``default`` has a second role that this module knows nothing about. It is the
coordinator: the workspace that holds Kata's configuration and lock, where
``start``, ``claim``, and ``drop`` run, and from whose directory Kata issues
its rewrites of other workspaces' changes. Code in that role names ``default``
itself. Code that places a workspace's changes asks here for the workspace's
target line, so that how a name records a target is decided in ``target_of``
alone. Which workspaces may be a target is the lifecycle's to check against
the repository, in ``Lifecycle.feature_line``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SEPARATOR = "+"
_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def is_segment(name: str) -> bool:
    """Whether ``name`` can be one segment of a workspace's name.

    A segment is the part a person chooses: the NAME a workspace is created
    with, or the name of a line. It cannot hold the separator, so a name
    divides into its target and its own segment in one way only.
    """
    return name != "default" and _SEGMENT.fullmatch(name) is not None


def is_name(name: str) -> bool:
    """Whether ``name`` can name a workspace Kata acts on: one or more
    segments joined by the separator.

    jj accepts names this refuses. A workspace with one was made outside Kata.
    """
    return all(is_segment(segment) for segment in name.split(SEPARATOR))


@dataclass(frozen=True)
class TargetLine:
    """A target line, named by the workspace that carries it.

    Everything here is a revset for jj to evaluate when the command that uses
    it runs. Nothing is resolved to a commit, because any rewrite can move
    what these name.
    """

    workspace: str

    @property
    def takes_claims(self) -> bool:
        """Whether a workspace on this line can own items.

        Claims stay on the default line. Another line carries its own copy of
        the board or none at all, so a claim made there would fork ticket
        state. A shard is a part of the work its parent claimed, and that
        claim stays the parent's.
        """
        return self.workspace == "default"

    def name_for(self, segment: str) -> str:
        """Name the workspace that is called ``segment`` and targets this line.

        ``target_of`` reads the line back out of the result.
        """
        if self.workspace == "default":
            return segment
        return f"{self.workspace}{SEPARATOR}{segment}"

    @property
    def working_copy(self) -> str:
        """The line's open change. Integration inserts directly below it."""
        return f"{self.workspace}@"

    @property
    def tip(self) -> str:
        """The line's newest closed change: where a new workspace forks and
        where a refresh rebases to."""
        return f"{self.workspace}@-"

    @property
    def linear_tip(self) -> str:
        """The tip, or nothing when the working copy is a merge.

        Integration inserts directly above it, and a merge leaves no single
        change to insert above.
        """
        return f"{self.tip} & fork_point({self.tip})"

    def stack(self, workspace: str) -> str:
        """Every change of ``workspace`` that the line lacks, the workspace's
        open change included."""
        return f"{self.working_copy}..{workspace}@"

    def closed_stack(self, workspace: str) -> str:
        """The stack without the workspace's open change: what integration
        inserts into the line."""
        return f"{self.working_copy}..{workspace}@-"

    def base(self, workspace: str) -> str:
        """The newest change ``workspace`` shares with the line: what the item
        driver measures the workspace's claims from."""
        return f"fork_point({self.working_copy} | {workspace}@)"

    def missing_from(self, workspace: str) -> str:
        """The line's closed, non-empty changes that ``workspace``'s closed
        changes are not built on."""
        return f"{workspace}@-..{self.tip} & ~empty()"


def target_of(workspace: str) -> TargetLine:
    """Return the target line of the workspace with this name.

    The name alone decides, so no command has to be told a target and nothing
    else has to record one. ``TARGET+NAME`` targets the workspace ``TARGET``,
    and a name with no separator targets ``default``.

    This reads the name and nothing else. Whether the workspace it names is one
    Kata places work on, and whether that workspace exists, are for the caller
    to settle against the repository.
    """
    target, separator, _ = workspace.rpartition(SEPARATOR)
    return TargetLine(target if separator else "default")
