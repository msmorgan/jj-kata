# Kata configuration

Read settings from canonical `kata.toml` or compatibility `jjkata.toml` in the
default workspace. Kata refuses when both exist. Relative paths resolve from
the default root, and legacy `jjworkflow.toml` is a migration refusal.

Use the plugin-root [example configuration](../../../kata.example.toml) as the
complete starting point. The settings that select Kata's optional branches are:

```toml
workspace_dir = ".workspaces"
provision_hook = "scripts/provision-workspace" # unset by default

[items]
driver = "kanban" # or "scripts/items"
visibility = "feature" # the default; "shared" is deprecated
```

`[messages]` may override Kata's `start`, `claim`, `complete`, and `return`
commit-description templates with `{workspace}` and `{items}` fields.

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
