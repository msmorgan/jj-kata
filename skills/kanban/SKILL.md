---
name: kanban
description: Inspect an optional file-backed Kanban board in a jj-kata repository. Use when work is tracked as files in status folders and the user asks to inspect the board, find ready or blocked work, topologically order unfinished work, trace dependencies, validate the graph, or configure the bundled folder Kanban integration.
---

# Kanban

Use the grouped `kata kanban` command. Resolve the plugin-root launcher from
this loaded skill; for `/PLUGIN/skills/kanban/SKILL.md`, run
`/PLUGIN/scripts/kata` from inside the target repository.

```bash
/PLUGIN/scripts/kata kanban board
/PLUGIN/scripts/kata kanban ready
/PLUGIN/scripts/kata kanban blocked
/PLUGIN/scripts/kata kanban wip
/PLUGIN/scripts/kata kanban order
/PLUGIN/scripts/kata kanban graph ITEM
/PLUGIN/scripts/kata kanban needs ITEM
/PLUGIN/scripts/kata kanban check
```

Commands are read-only:

- `board` lists items grouped by column, as the current workspace's files
  place them. It is a plain listing: an item claimed feature-locally in another
  workspace still shows in its origin column. Use `wip` for live claims.
- `ready` lists claimable items whose dependencies are done.
- `blocked` lists claimable items with missing or unfinished dependencies.
- `wip` lists claimed work across all live workspaces and identifies its owning
  workspace. Shared claims come from their visible claim moves. In
  feature-local visibility, tickets in WIP or done at a workspace tip are shown
  when they are not in either state at `default@`. Claims stay on the default
  line, so a declared line, the `LINE+NAME` workspaces on it, and a shard
  `PARENT+NAME` are never listed: a shard's ticket shows under its parent.
- `order` lists every unfinished item in topological order, breaking ties by
  configured column priority and item ID. It validates the whole graph first,
  including completed-only dependencies, and refuses an invalid graph.
- `graph ITEM` prints recursive upstream needs and direct downstream items.
- `needs ITEM` prints direct dependency IDs.
- `check` reports duplicates, dangling needs, and dependency cycles; it exits 1
  when problems exist.

An item is claimable only while no live workspace owns it. `ready` and
`blocked` derive ownership as `claim` does and omit an item `claim` would
refuse.

The bundled defaults are `docs/tickets`, `wip`, `done`, and `*.md`. Only WIP
and done have special roles; every other immediate folder is claimable.
Kanban is shipped but never implicitly enabled. Configure it as the lifecycle's
item driver only when wanted, plus names and file patterns in `kata.toml`
(`jjkata.toml` remains supported):

```toml
[items]
driver = "kanban"

[kanban]
root = "tasks"
wip = "doing"
done = "finished"
patterns = ["*.task"]
columns = ["urgent", "backlog", "doing", "finished"] # optional order
```

Configured columns establish display priority; they do not hide additional
column folders discovered in the repository.

The default Markdown dependency reader recognizes optional
`needs: [item, ...]` frontmatter. To derive dependencies from another ticket
representation, set `[kanban] needs_command = "scripts/ticket-needs"`. Kata
passes it one absolute ticket path at a time; it must print direct dependency
IDs one per line. All bundled graph commands use this adapter. Plain `board`
does not query dependencies.

Set `[kanban] command = "scripts/todo"` to delegate the entire inspection layer
instead. That command need not be the dependency adapter or lifecycle item
driver.

Keep inspection read-only. Use Kata's lifecycle skill for `claim`, `integrate`,
or `drop --return-items`. Treat every WIP ticket as read-only unless the current
workspace owns its claim; apply Kata's
[item-ownership invariant](../kata/SKILL.md#invariants).
