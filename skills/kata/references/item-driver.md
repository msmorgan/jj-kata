# Item-driver protocol

Configure a driver in the default workspace's `kata.toml` (or compatibility
`jjkata.toml`):

```toml
[items]
driver = "scripts/items"
```

A string is split like a command line. An array preserves arguments exactly.
Relative executable paths containing `/` resolve from the default workspace.

## Lifecycle invocation

Kata runs:

```text
DRIVER ACTION [REQUESTED_ITEM ...]
```

The current directory is the workspace whose tree the action may inspect or
change. stdin is one JSON object:

```json
{
  "version": 1,
  "action": "owned",
  "workspace": "feature-name",
  "requested": [],
  "context": {
    "base_revision": "fork_point(default@ | feature-name@)",
    "revision": "feature-name@",
    "visibility": "feature"
  }
}
```

`base_revision` and `revision` are jj revsets meaningful in the current
repository. They may be null for `probe` and `claim`.

Kata runs a driver only for workspaces that target `default`. Claims stay on
the default line, so a `TARGET+NAME` workspace, on a declared line or a shard
of a parent feature, owns no items: no action runs for it, and `default@` is
the only line a context names.

Exit zero and print one JSON object:

```json
{
  "items": ["opaque-item-id"],
  "paths": ["queue/item.task", "doing/item.task"]
}
```

`items` contains opaque IDs. For mutating actions, `paths` contains every
repository-relative path changed, including both sides of a move. For `owned`,
it contains every path governed by those items in either contextual tree; Kata
uses that set to refuse `--return-items` before mutation when unrelated work is
present. Paths must remain inside the workspace. Kata treats them as literal jj
filesets. An empty list means no repository-tree mutation; Kata never emits a
bare fileset separator or consumes unrelated open work. This supports adapters
whose authoritative state is external, provided `owned` can reconstruct the
answer from the supplied context and that external source.

Write diagnostics to stderr and use a nonzero exit status on failure. A
nonzero driver result must be atomic and leave both repository and external
state unchanged; Kata presents it as exit 2.

## Actions

- `probe`: report the subset of requested items that are uniquely claimable;
  do not mutate. WorktreeCreate uses this to choose claim versus ad-hoc start.
- `claim`: move requested markers into the active state and report their IDs
  and changed paths.
- `owned`: derive the feature's owned IDs and governed paths from
  `base_revision`, `revision`, and any repository-authoritative external item
  source; do not mutate or depend on private Kata process state. Before a
  claim, Kata asks this once for every live workspace and refuses an item
  another workspace owns; the bundled `kanban ready` and `blocked` ask the same
  way and omit such an item. Those calls name the workspace asked about in
  `workspace` and run in the default workspace's directory, so answer only from
  the context revsets and the external source.
- `complete`: move requested owned markers into the completed state and report
  changed paths.
- `return`: restore requested markers to the state derived from
  `base_revision`, preserving workspace edits, and report changed paths.

Visible state is the source of truth. A driver must give the same `owned`
answer for an equivalent reconstructed jj tree and external item source,
regardless of whether Kata created the changes.
