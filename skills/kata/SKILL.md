---
name: kata
description: "Use in a Kata-configured Jujutsu repository before beginning feature, fix, documentation, or other deliverable work; when starting, claiming, refreshing, integrating, archiving, returning, or retiring a named feature workspace; or when configuring Kata or implementing or debugging an item driver. Kata applies only when kata.toml or jjkata.toml exists in the default workspace; extra jj workspaces, a .workspaces directory, or a branch-per-feature layout do not make a repository Kata's."
---

# jj-kata

Kata governs a repository only when `kata.toml` or `jjkata.toml` sits in its
`default` workspace. It owns the named-workspace lifecycle
`start` -> `refresh` -> `integrate` -> `drop`; `claim` starts or extends work
through a configured item driver. Use jj-sensei for all general jj operations,
workspace boundaries, history shaping outside this lifecycle, and conflict or
stale-workspace repair.

Kata requires jj-sensei's workspace-aware `immutable_heads()` guard. If Kata
reports that the guard is missing, use jj-sensei's boundaries skill to install
or audit it, then retry with the guard active.

## Invariants

**`default` is for coordination only.** Make every deliverable change inside a
named workspace: the one you were assigned, otherwise one you start or claim
from `default`. This applies when only one agent is active too: the feature
workspace is the unit of coordination and recovery.

Inside a feature workspace, change only that feature and keep its ancestry on
its **target** and on no other live workspace. The target is the line the
workspace forks from, refreshes onto, and integrates into, and the workspace's
name records it: `TARGET+NAME` targets the workspace `TARGET`, a declared line
or a parent feature, and a name with no `+` targets `default`. Bring
deliberately closed work back through Kata's refresh and integration
lifecycle.

**A workspace has one writer at a time.** Sessions in one workspace share its
working copy, so every jj command any of them runs snapshots the others'
half-written files into the same change. Give each parallel writer its own
workspace; research and verification may run read-only alongside the writer.
Parallel writers on one feature each take a **shard**: a workspace that
targets the feature's own workspace, its **parent**, and folds into it.

**Treat WIP tickets owned by another workspace as read-only.** Ownership covers
notes, dependencies, renames, deletions, and status moves. A bare `start` does
not acquire inherited WIP tickets. Record follow-up work in an owned ticket or
ask the coordinator to arrange a handoff.

The bundled Kanban driver checks every unintegrated change before refresh or
integration. If it reports an unowned WIP edit, remove that edit from the
offending change in your feature workspace; a later revert does not repair the
earlier change. Leave the owning workspace and claim untouched.

**Use change IDs or freshly evaluated revsets across lifecycle commands.**
A refresh or integration anywhere in the repository can hide saved commit IDs.
For a baseline at your stack's base, evaluate
`jj --no-pager new 'heads(::@ & ::default@)'` when needed, naming the target
in place of `default` in a `TARGET+NAME` workspace, or use its change ID; never
reuse a saved commit hash.

## Launcher

Resolve the plugin-root launcher from this loaded `SKILL.md`. For
`/PLUGIN/skills/kata/SKILL.md`, every invocation below means
`/PLUGIN/scripts/kata`; run it from the workspace it should act on. Never
substitute a repository script or a `kata` found on `PATH`.

Preserve the command's exit status and output without piping it. Exit 0 is the
completion criterion. For any other exit, stop and read
[lifecycle recovery and exceptional operations](references/lifecycle-details.md)
before proceeding.

## Lifecycle

The lifecycle belongs to the **coordinator**: the session, or the user, that
starts or claims a workspace. A coordinator either works in the workspace
itself, running every step below, or assigns it to a **worker**: a session
started inside the existing workspace or given its path. A worker's scope is
that one workspace and step 2; steps 3-5 stay with the coordinator unless the
worker is asked to run them.

### 1. Start or claim from `default`

As a worker, skip `start` and `claim`: the assigned workspace is your only
one, wherever your session started. Run every command from the assigned path
and give every file operation a path under it. Where the host resets the
working directory between calls, name the path in every call: one omitted path
silently edits the workspace your session started in.

As a coordinator, choose `start` for ad-hoc work or when no `[items].driver` is
configured. Choose `claim` for repository-defined work:

```bash
/PLUGIN/scripts/kata start NAME
/PLUGIN/scripts/kata start NAME --onto LINE
/PLUGIN/scripts/kata start NAME --onto PARENT
/PLUGIN/scripts/kata claim ITEM
/PLUGIN/scripts/kata claim ITEM... --name NAME
/PLUGIN/scripts/kata claim HOST_NAME --or-start
```

On success, a newly created workspace path is printed to stdout. Use that exact
path as the working directory for every subsequent tool call. This step is
complete only when commands are running from the named feature workspace, not
from `default`.

Pass `--onto LINE` when the work belongs on a line the repository declares
other than `default`, such as a published site or a release line. Kata names
the workspace `LINE+NAME`; give that full name wherever a later command takes
NAME. Claims stay on the default line, so `claim` takes no `--onto` and a
`LINE+NAME` workspace owns no items. The line's own workspace belongs to the
user, and Kata refuses to refresh, integrate, archive, or drop it.
[Configuration](references/configuration.md#lines) covers declaring a line.

To assign the workspace to a worker instead, stay in `default` and brief the
worker with three things: the workspace path, the instruction to load `kata`,
and that `refresh`, `integrate`, and `drop` stay with you. Brief every worker
on every host, because session orientation may not reach a session you spawn.
Once loaded, this skill gives the worker every other Kata rule, so the brief
repeats none of them.

Pass `--onto PARENT` to divide one live feature, claimed or not, among
parallel writers. Close the parent's work first: Kata forks each shard
`PARENT+NAME` from `PARENT@-` and refuses while `PARENT@` holds or describes
anything. Start one shard per writer and assign each to a worker. A shard
owns no items, so its parent's ticket is read-only to it.

A parent is **frozen** while it has shards. Kata refuses to refresh,
integrate, archive, or drop it, and jj holds the changes its shards are built
on immutable inside it, so its writer adds new changes and amends none of
those. Run steps 3-5 for every shard, then for the parent: dropping the last
shard unfreezes it, and its integration completes the items it claimed.

To attach more items to an existing workspace, run one of these and remain in
the owning feature workspace afterward:

```bash
# From default
/PLUGIN/scripts/kata claim ITEM... --into NAME

# From the owning feature workspace
/PLUGIN/scripts/kata claim ITEM...
```

Item IDs are opaque. A single `claim ITEM` uses the item ID as the workspace
name; use `--name NAME` when it is not a legal or useful name, or when several
items start together.

### 2. Work and close the feature

Do the requested work in the feature workspace and verify it under the
repository's verification policy.

Keep Kata's claim change (described `kata: claim ...` unless configured
otherwise) exactly as Kata wrote it and separate from your own changes: Kata
reads ownership from it. A claim leaves one in the workspace's stack or at its
fork point; a bare `start`, or a driver that tracks claims outside the
repository, leaves none.

Shape your own changes by the repository's and the user's commit instructions
(for example `AGENTS.md` or `CLAUDE.md`) on every point they address. Where
they are silent:

- Proactively commit each atomic unit as its own change once it is green: one
  change for a single concept or lockstep migration, or a series along
  independently testable seams (a lower layer before its callers, a
  preparatory refactoring before the change that needs it, each independent
  mechanism on its own).
- When unsure where to cut, cut finer if the workspace has a claim change and
  coarser if it has none: integration brackets the series between the claim
  change and the `kata: complete ...` change Kata adds, so a fine series still
  reads as one effort.
- Squash each correction, review fixes included, into the unintegrated change
  it corrects. In a frozen parent, correct a change that shards are built on
  with a new change.

This step is complete, and the feature closed, only when every unintegrated
change of yours satisfies the rules that apply to it and the working-copy `@`
is empty and undescribed, the one state integration accepts. Fold remaining
open work into the stack under those rules with `jj --no-pager commit -m "..."`
or a squash.

As a worker, your part ends here: report to the coordinator what you closed and
which checks passed.

### 3. Refresh before review or integration

Run refresh unconditionally immediately before final review or integration; an
already-current no-op is successful and removes the need to infer whether the
target moved:

```bash
# From the feature workspace
/PLUGIN/scripts/kata refresh

# Or from default
/PLUGIN/scripts/kata refresh NAME
```

After a changed refresh, preserve prior results for behavior untouched by the
changes incorporated from the target. Rerun only the checks whose behavior
those changes could affect under the repository's verification policy. This
step is complete when refresh exits 0 without conflicts.

### 4. Integrate the closed feature

```bash
# From the feature workspace
/PLUGIN/scripts/kata integrate

# Or from default
/PLUGIN/scripts/kata integrate NAME
```

Integration folds the deliberately closed feature changes into the target and
parks the feature workspace on the integrated tip. This step is complete when
integration exits 0.

### 5. Retire the integrated workspace from `default`

Return subsequent tool calls to the default workspace, then run:

```bash
/PLUGIN/scripts/kata drop NAME
```

The lifecycle is complete when drop exits 0 and reports that the named
workspace was retired.

## Conditional reference

- For bulk refresh, `archive`, forced or item-returning drop, concurrency
  recovery, conflicts, and nonzero exits, read
  [lifecycle recovery and exceptional operations](references/lifecycle-details.md).
- When configuring Kata, declared lines, visibility, provisioning, or host
  hooks, read [configuration](references/configuration.md).
- When implementing or debugging a repository item driver, read
  [the item-driver protocol](references/item-driver.md).
