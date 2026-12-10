# Kata configuration

Read settings from canonical `kata.toml` or compatibility `jjkata.toml` in the
default workspace. Kata refuses when both exist. Relative paths resolve from
the default root, and legacy `jjworkflow.toml` is a migration refusal.

Use the plugin-root [example configuration](../../../kata.example.toml) as the
complete starting point. The settings that select Kata's optional branches are:

```toml
workspace_dir = ".workspaces"
provision_hook = "scripts/provision-workspace" # unset by default
lines = ["site"] # unset by default

[items]
driver = "kanban" # or "scripts/items"
visibility = "feature" # the default; "shared" is deprecated
```

`[messages]` may override Kata's `start`, `claim`, `complete`, and `return`
commit-description templates with `{workspace}` and `{items}` fields.

## Lines

`lines` declares each persistent line other than `default`, such as a published
site or a release line, by the name of the workspace that carries it. Creating
that workspace, moving the line's bookmark, and pushing it stay with the user,
as moving `main` does. When the user asks for a line, add its workspace at the
revision they name and declare the same name:

```bash
jj --no-pager workspace add --name LINE PATH -r REVISION
```

Give `-r` on every `jj workspace add`: it alone puts the workspace on the
line. Without it jj forks from the workspace the command runs in: since jj
0.48 from the closest immutable ancestor of that workspace's `@`
(`heads(::@ & immutable())`, or `revsets.workspace-add` when the repository
sets it), and before 0.48 from its `@-`. From `default` the 0.48 choice is
usually trunk, or the empty root commit while nothing is immutable. jj 0.48
also fails a bare `workspace add` run in a workspace that has no working-copy
commit. `start` and `claim` pass the revision themselves and fork from
`TARGET@-` on every supported jj.

`/PLUGIN/scripts/kata start NAME --onto LINE`, run from `default`, then creates
the workspace `LINE+NAME` at `LINE@-`. Its name is its target from then on:
`refresh`, `integrate`, `archive`, and `drop` of `LINE+NAME` act against `LINE`
as they act against `default` for any other workspace, and `refresh --all`
refreshes each workspace against its own target. Besides `default` and a
declared line, `--onto` accepts a live feature workspace, which starts a
[shard](../SKILL.md#1-start-or-claim-from-default) of it. NAME holds no `+`.

A declared line is never a feature. `refresh --all` passes over it, and every
lifecycle command that names it, or runs inside it, exits 2.

Claims stay on the default line, because another line carries its own copy of
the board or none. `claim` exits 2 for `--onto`, for `--into` a `LINE+NAME`
workspace, and inside one. Such a workspace owns no items, and Kata asks the
item driver nothing about it: ticket files in its tree are ordinary files.

A `lines` entry is one name of letters, digits, `.`, `_`, and `-`. Any other
entry, or `default`, is a configuration error that exits 2. Declaring a line
needs no workspace, so a fresh clone carries the declaration unchanged. Using
one does: `start --onto LINE` and every command on a `LINE+NAME` workspace exit
2 until a workspace named `LINE` exists, at a revision that is the user's to
name.

## Item visibility and ownership state

`[items] visibility = "feature"` is the default and the mode for new work.
Claims live only on their feature line, with no Kata bookmark, until
integration. To see active claims and their owners from any workspace, run
`/PLUGIN/scripts/kata kanban wip`, which needs the bundled Kanban driver.

`[items] visibility = "shared"` is deprecated for its rewrite cost. It records
each new claim in a bookmarked anchor inside the default tree, and refreshing
or integrating a shared workspace moves that anchor to the default tip, which
rewrites every commit above the anchor's old position: other workspaces'
anchors, their stacks, and their working copies. A claim that starts a
workspace under this setting still works and reports the deprecation on
stderr.

The setting governs only a claim that starts a workspace; bare `start` never
creates an anchor. After a change to `"feature"`, each live shared workspace
stays shared, and `refresh`, `integrate`, `archive`, and `drop` keep working
on it.

Kata keeps no private claim ledger. A driver derives ownership from the base
and revision context supplied by Kata. Shared ownership requires all visible
evidence: the bookmark is the feature/default common fork, the driver derives
the owned items there, and the description matches the configured claim
message. Bookmark existence alone is not ownership evidence.

The bundled Kanban driver is optional and never inferred from a ticket-tree
layout. Use `start` when `[items].driver` is absent.

## Provisioning

Provisioning is disabled unless `provision_hook` names an executable. Kata runs
it with the created workspace path after creation, after any claim establishes
visible ownership. A failed hook leaves the workspace and claim intact for
inspection and repair; stderr markers bracket the hook's output.

The hook runs outside the repository Kata lock, so hooks for different
workspaces run concurrently. A hook must serialize its own writes to shared
state, such as files it creates in the default workspace: hold a lock of its
own around them, or build aside and rename into place.

While a hook runs, other lifecycle commands treat its workspace as live: they
snapshot it, and a refresh can rebase it. Only `drop` of that workspace is
refused, because it alone would remove the hook's directory; see
[drop refused during provisioning](lifecycle-details.md#drop-refused-during-provisioning).

## Hosts and requirements

Lifecycle commands require Python 3.11+, jj 0.43.0+, and a POSIX host. The
read-only Kanban subcommand remains portable.

Each supported host registers the read-only session-orientation hook. Worktree
bridges are repository opt-ins; their registration and current host support are
documented in the plugin-root [README](../../../README.md).
