from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from .errors import KataError
from .jj import Jj


class DivergenceStop(KataError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 69)


class DivergenceGuard:
    """Inspect visible copies and attribute introductions without rewriting history."""

    def __init__(self, jj: Jj, root: Path) -> None:
        self.jj = jj
        self.root = root
        self.warned: set[str] = set()

    def copies(
        self, *, operation: str | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        options = ("--at-op", operation) if operation else ()
        rows = self.jj.lines(
            "log",
            "--no-graph",
            "-r",
            "divergent()",
            "-T",
            'json(self) ++ " " ++ immutable ++ "\\n"',
            "--ignore-working-copy",
            *options,
            cwd=self.root,
        )
        copies: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            commit, immutable = row.rsplit(" ", 1)
            record = json.loads(commit)
            record["immutable"] = immutable == "true"
            copies[record["change_id"]].append(record)
        return dict(copies)

    def operation(self) -> dict[str, Any]:
        return json.loads(
            self.jj.text(
                "op",
                "log",
                "--no-graph",
                "-n",
                "1",
                "-T",
                "json(self)",
                "--ignore-working-copy",
                cwd=self.root,
            )
        )

    def origin(self, change: str) -> str:
        operations = self.jj.lines(
            "op",
            "log",
            "--no-graph",
            "-T",
            'json(self) ++ "\\n"',
            "--ignore-working-copy",
            cwd=self.root,
        )
        cache: dict[str, int] = {}

        def count(operation: str) -> int:
            if operation not in cache:
                cache[operation] = len(self.copies(operation=operation).get(change, []))
            return cache[operation]

        for row in operations:
            operation = json.loads(row)
            amount = count(operation["id"])
            parents = operation["parents"]
            if amount > 1 and all(count(parent) < amount for parent in parents):
                args = operation["attributes"].get("args", operation["description"])
                workspace = operation.get("workspace_name") or "unknown workspace"
                return f"op {operation['id'][:12]} in {workspace}: {args}"
        return "an operation no longer available in the operation log"

    def check(self) -> list[str]:
        copies = self.copies()
        mutable = {
            change: versions
            for change, versions in copies.items()
            if any(not version["immutable"] for version in versions)
        }
        if mutable:
            details = []
            for change, versions in mutable.items():
                try:
                    origin = self.origin(change)
                except KataError:
                    origin = "unavailable operation history"
                details.append(
                    f"{change[:8]} ×{len(versions)} (introduced by {origin})"
                )
            raise DivergenceStop(
                "divergence present: "
                + "; ".join(details)
                + "; repair with jj-sensei's harmony skill before Kata rewrites anything"
            )
        warnings = [
            f"immutable divergence: {change[:8]} ×{len(versions)}; left untouched"
            for change, versions in copies.items()
            if change not in self.warned
        ]
        self.warned.update(copies)
        return warnings

    def evolution(self, commit: str) -> dict[str, Any]:
        return json.loads(
            self.jj.text(
                "evolog",
                "--no-graph",
                "-r",
                commit,
                "-n",
                "1",
                "-T",
                '"{\\"entry\\":" ++ json(self) ++ ",\\"predecessors\\":" ++ '
                'json(predecessors) ++ ",\\"unchanged\\":" ++ '
                '(self.inter_diff().files().len() == 0) ++ "}"',
                "--ignore-working-copy",
                cwd=self.root,
            )
        )
