# Lifecycle recovery and exceptional operations

Read the branch matching the command or result in front of you. Preserve Kata's
exit status and output; do not pipe lifecycle commands.

## Exit contract

- `0`: the transition completed.
- `2`: Kata refused before the transition. Correct the reported input,
  configuration, ownership, or topology problem before retrying.
- `69`: Kata preserved or created an expected recovery state. Review the
  reported state and use the matching recovery branch below.
- `75`: the repository Kata lock timed out. Confirm the competing lifecycle
  operation has ended before retrying.
- `130`: the command was interrupted. Inspect the reported workspace state
  before deciding whether to retry.

Unexpected jj failures exit 1.

## Claim refused for an owned item

`claim` exits 2 and names the owning workspace when another live workspace
already owns a requested item. Kata created and changed nothing. Claim other
work, or ask the coordinator to arrange a handoff; the named workspace and its
claim belong to their owner.

## Refused for a line or a target

Each of these exits 2 with nothing changed. Match the message:

- `NAME is a declared line`: the command named a line, or ran inside one. Kata
  never refreshes, integrates, archives, or drops a line. Do the line's work in
  a workspace started with `start NAME --onto LINE`.
- `--onto names X, which is not 'default', a line declared ..., or a live
  feature workspace`: name one of those three. A feature workspace as the
  target starts a shard of it.
- `workspace X+NAME targets X, which is not 'default', ...`: no workspace is
  named `X`. Follow [Orphaned shard](#orphaned-shard).
- `no workspace is named LINE`, or `the LINE line's workspace has no directory`:
  `lines` declares the line, and this clone lacks its workspace or the
  workspace's directory. Report it to the user, and add the workspace only at
  a revision they name, as [configuration](configuration.md#lines) shows.
- `claims stay on the default line`: the claim named `--onto`, or would land in
  a `TARGET+NAME` workspace, which owns no items. Claim into a workspace that
  targets `default`: for a shard of a claimed ticket, the ticket's own
  workspace.

## Frozen parent

`refresh`, `integrate`, `archive`, and `drop` exit 2 with `PARENT is frozen
while it has shards (...)` when any live workspace is named `PARENT+...`,
integrated or not. `drop --force` and `drop --return-items` are refused the
same way. Nothing changed. Those commands would rebase or retire the closed
changes that the named shards are built on.

Unfreeze the parent by finishing every shard the message names, from
`default`, then retry the refused command:

```bash
/PLUGIN/scripts/kata refresh PARENT+NAME
/PLUGIN/scripts/kata integrate PARENT+NAME
/PLUGIN/scripts/kata drop PARENT+NAME
```

A shard that has shards of its own is frozen the same way, so work from the
deepest name upward. Use `drop PARENT+NAME --force` in place of all three
only when the user wants that shard's work discarded.

A frozen parent still takes new work. Its writer closes changes above the
ones the shards are built on, and `claim ITEM --into PARENT` adds the claim as
a change of its own. Each puts the shards behind: `integrate` of a shard then
exits 2 with `PARENT+NAME is behind PARENT` until `refresh PARENT+NAME`
catches it up.

## Orphaned shard

`workspace PARENT+NAME targets PARENT, which is not 'default', ...` means no
workspace is named `PARENT`: it was forgotten outside Kata while `PARENT+NAME`
lived on. Every command on `PARENT+NAME` exits 2 with nothing changed, `drop
--force` included: Kata measures a shard's changes from its parent's `@`, and
without one it cannot tell them from the parent's own. A shard below
`PARENT+NAME` reports the same refusal after `which kata cannot act on`.

Report it to the user, and act only on the choice they make:

- Restore the parent: add its workspace back at the revision the user names,
  normally the parent's last closed change, and pass it with `-r`, which
  [configuration](configuration.md#lines) explains. Every command on its
  shards then works again:

  ```bash
  jj --no-pager workspace add --name PARENT PATH -r REVISION
  ```

- Retire the shard with jj, then remove its directory. Its closed changes stay
  in the repository as an anonymous head for the user to keep or abandon:

  ```bash
  jj --no-pager workspace forget PARENT+NAME
  ```

## Refresh every live feature

From `default`, refresh all eligible feature workspaces in one preflighted
operation:

```bash
/PLUGIN/scripts/kata refresh --all
```

Kata validates every workspace before refreshing any, and refreshes each
against its own target, so shards are refreshed onto their parent. It passes
over declared lines, and it reports and leaves untouched a
[frozen parent](#frozen-parent) and an [orphaned shard](#orphaned-shard). It
completes when it exits 0 and reports the changed and already-current
workspace counts.

## Concurrent workspace edits

Kata snapshots live workspaces before graph rewrites and rechecks each banked
working-copy commit immediately before the first rebase that could affect its
branch. If another edit arrives during that interval, Kata preserves the new
snapshot and exits 69. Review the newly snapshotted work; retry the same Kata
command only when that workspace is ready for the rewrite.

Kata updates only workspaces whose working-copy references changed during its
rewrite. If `update-stale` forks a dirty working copy, Kata repairs it only when
the evolution records prove that one copy is its unchanged rebase and the other
is a direct snapshot of the same banked commit. It preserves the edits on the
new parents and reports the repair. An unrecognized fork exits 69 and names the
owning workspace; use Harmony there. Pre-existing stale workspaces remain for
their owners to repair.

## Divergence

Before and after history rewrites, Kata checks all visible divergent changes.
Any mutable copy stops the command with exit 69; the diagnostic names the change
and the operation, workspace, and command that introduced additional copies.
Repair with jj-sensei's harmony skill before retrying. Copies that are all
immutable produce a warning and retain jj's normal immutability protection.
Kata does not roll back history after a divergence stop.

## Conflicts

If refresh or integration reports conflicts, stop and use jj-sensei's harmony
skill in the named workspace. Resume the lifecycle only after Harmony's repair
criteria are satisfied. Operation-log surgery is not part of Kata recovery.

## Archive a closed attempt

Run archive inside a feature workspace whose work has been closed to an empty,
undescribed `@`:

```bash
/PLUGIN/scripts/kata archive
```

It preserves the closed stack under `archive-WORKSPACE` and backs that attempt
out of the active workspace. For a shared claim, Kata copies the claim beneath
the archive and leaves `@` above the original claim so the workspace retains
ownership. For a feature-local claim or bare workspace, it starts a fresh empty
`@` at the workspace's fork point with its target, `fork_point(@ | default@)`
for a workspace on `default`; the archived stack retains any local claim.

Archive completes when it exits 0 and reports the archive bookmark. It refuses
an empty stack, non-claim-rooted shared topology, or an existing archive
bookmark without changing that state.

## Drop refused during provisioning

`drop` exits 2 with `NAME is still being provisioned` while the `start`,
`claim`, or worktree-create bridge that created NAME is waiting on the
repository's provision hook. Nothing changed. Rerun the same drop after that
command exits; the refusal ends whether its hook succeeded or failed.

## Drop unfinished work

Plain drop protects unintegrated work by refusing it. From `default`, choose an
exception only when the user explicitly wants that outcome:

```bash
/PLUGIN/scripts/kata drop NAME --return-items
/PLUGIN/scripts/kata drop NAME --force
```

`--return-items` runs the configured return transition, preserves its reported
paths, refuses newer default-side edits to governed item paths, and retains the
source workspace until the return commit succeeds. `--force` discards the
unintegrated workspace stack. There is no safe bulk-drop selector because fresh
and integrated empty workspaces are not visibly distinguishable.
