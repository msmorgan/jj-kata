# Kata Workspace Coordination

Kata coordinates feature work and ticket ownership across Jujutsu workspaces.

## Language

**Coordinator**: The `default` workspace in the role it never shares: it holds
Kata's configuration and lock, `start`, `claim`, and `drop` run in it, and Kata
issues every rewrite of another workspace's changes from it. The session that
runs the lifecycle from there is called the coordinator too, as opposed to a
worker assigned one workspace.
_Avoid_: Main workspace, default line (when the role is meant)

**Target line**: The line a workspace forks from, refreshes onto, and
integrates into, named by the workspace that carries it. A workspace's name
records its target: `TARGET+NAME` targets the workspace `TARGET`, and a name
with no `+` targets `default`.
_Avoid_: Base branch, upstream, target (for the workspace a command acts on)

**Declared line**: A persistent line other than `default`, such as a published
site or a release line. The user creates its workspace at a revision they name
with `jj workspace add -r` and lists the workspace's name under `lines` in
`kata.toml`. Kata starts workspaces on it with `start --onto` and folds them
into it, and never refreshes, integrates, archives, or drops the line itself.
_Avoid_: Line workspace, branch, target workspace

**Shard**: A workspace whose target is a live feature workspace, its parent.
It forks from the parent's closed tip and folds in directly below the parent's
`@`, so that one feature or claimed ticket can have several writers at once.
It is named `PARENT+NAME`, claims nothing, and can itself be a parent.
_Avoid_: Sub-workspace, child workspace, subtask

**Parent**: A feature workspace that shards target. It is frozen while any
`PARENT+...` workspace is live: Kata refuses to refresh, integrate, archive,
or drop it, and its writer can add changes but cannot amend the ones its
shards are built on. It holds the claim for the work its shards divide.
_Avoid_: Base workspace, root workspace

**Feature-local visibility**: A claim whose ticket transition exists only on
the owning feature line until integration; `kata kanban wip` lists such claims
across workspaces. It is the mode for new work, and its configuration value is
`feature`.
_Avoid_: Private visibility, non-shared mode

**Shared visibility**: A claim whose ticket transition is recorded in a
bookmarked anchor on the default line. It is deprecated, because refreshing or
integrating one shared workspace moves its anchor and rewrites every other
workspace above it; its configuration value is `shared`.
