# Use `jj workspace remove`

`jj workspace remove` was introduced in jj 0.46 (and can remove stale
workspaces since 0.47). It was a candidate for the two places in
`src/jj_kata/lifecycle.py` where Kata forgets a workspace and deletes its
directory itself: `_cleanup_created` and the end of `_drop_one`.

Decided 2026-12-01: not adopted. Neither place can give up its
forget-then-`rmtree` code, so the command would be a second path beside it,
and the minimum jj would rise from 0.43.0 to 0.46.0 with nothing removed.

The evidence comes from jj 0.47.1, run in throwaway colocated repositories that
carry jj-sensei's `immutable_heads()` guard, with every `remove` issued from
`default`.

## What the command does

- It works from another workspace's directory. Unsnapshotted edits in the
  named workspace go into a new commit described
  ``SNAPSHOT OF REMOVED WORKSPACE `NAME` ``, a child of that workspace's
  working-copy commit. The new commit stays behind as a visible head. jj then
  forgets the workspace, removes its Git worktree, and deletes the directory,
  ignored files such as `.venv/` and `target/` included.
- A workspace with no pending edits gets no snapshot commit. Its working-copy
  commit is abandoned when empty and undescribed and kept otherwise, as
  `jj workspace forget` treats it.
- `--ignore-working-copy` is rejected (`This command must be able to update
  the working copy`), so the snapshot cannot be turned off.
- When the directory cannot be deleted, jj prints `Warning: Failed to remove
  workspace directory` and exits 0. The workspace is already forgotten and the
  directory is left partly deleted. A second `remove` answers `No such
  workspace` and deletes nothing.

## Why it does not fit `drop`

- It refuses a workspace holding a file jj will not snapshot: an untracked
  file over `snapshot.max-new-file-size`, or one excluded by
  `snapshot.auto-track`. The error is `Cannot remove workspace 'NAME' with
  unsnapshotted changes`, exit 1, and no flag overrides it. `kata drop` retires
  such a workspace today, because `jj st` inside it only warns: a workspace
  with a 2 MB untracked file dropped with exit 0.
- An edit that lands after the drop preflight becomes a snapshot commit above
  the stack `drop` then abandons. The abandon rebases it onto the stack's
  parent, where it stays as a visible head. When it touches a file of
  abandoned, unintegrated work it comes out conflicted (`New conflicts
  appeared in 1 commits`), and `drop` would report that it left conflicts.
  The preflight recheck stays necessary either way: it stops with the
  workspace intact, where `remove` deletes the directory.
- The stop for history that was retired while the directory could not be
  removed would need a directory check after the command, since jj exits 0.

## Why it does not fit `_cleanup_created`

- A failed `jj workspace add` can leave a directory that is not a registered
  workspace. Git refusing the worktree does this in a colocated repository.
  `remove` answers `No such workspace`, exits 0, and leaves the directory,
  which would block the next `start` of that name. Kata's `rmtree` clears it
  today.
- A registered workspace whose directory is missing makes `remove` fail with
  `Cannot access workspace 'NAME' directory` (exit 1) and a hint to use
  `jj workspace forget`. One whose `.jj` is damaged fails with an internal
  error (exit 255). Both stay registered.

## Also observed

On a stale workspace with unsnapshotted edits, `remove` builds the snapshot
commit on the hidden pre-rewrite working-copy commit, which leaves the
rewritten stack divergent. `drop` stops on a stale workspace before reaching
that step.
