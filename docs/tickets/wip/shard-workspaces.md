---
needs: [non-default-target-line]
---

# Let shard workspaces split one feature across parallel writers

A claimed ticket cannot currently be divided among parallel writers. Writers
sharing one workspace share one jj working copy, so every jj command snapshots
the others' half-written files, and they contend for one build directory.
Separate `kata start` workspaces fork from `default@-`, sit outside the
ticket's claim, and integrate into `default` instead of into the ticket.

A shard is a workspace whose target is a live feature workspace, its parent. It
uses the target mechanics of `non-default-target-line` unchanged:

```bash
kata claim TICKET                  # workspace TICKET
kata start part-a --onto TICKET    # workspace TICKET+part-a
kata integrate TICKET+part-a       # folds into TICKET, below TICKET@
kata drop TICKET+part-a            # TICKET is frozen until its shards are gone
kata integrate TICKET              # folds the whole ticket into default
```

The default line then reads: the claim, the ticket's own changes, each shard's
changes, the completion. Wanted on 2026-12-01 so that Kata uses jj's cheap
parallel lines within a ticket as well as across tickets. The prompt was
Antigravity's swarm mode, which divides one task among several authors.

## Checked on jj 0.47.1 under jj-sensei's boundaries, 2026-12-01 and 2026-12-03

- Integrating a shard rewrites that shard and the parent's `@` and nothing
  else. A sibling shard keeps its commit IDs. The parent's working copy goes
  stale and `jj workspace update-stale` recovers it.
- Refreshing a parent while shards are live rewrites every shard.
- With shards forked from the parent's `@-`, the parent's `@` stays mutable
  inside the parent, and the parent's closed changes become immutable there.
  Inside a shard, its own stack is mutable and the parent's and siblings'
  commits are not. A shard forked from the parent's `@` would instead make the
  parent's own `@` immutable.

## Decided 2026-12-03

- A parent is frozen while it has shards. Letting a parent refresh rewrite
  every shard under its writers is the failure of 2026-10-23 at family scale.
  The parent's writer can still add changes in `@`.
- A shard claims nothing. Its parent's `integrate` completes the parent's
  items.
- Sharding needs the parent's `@` closed. For `default`, Kata forks below
  coordinator work and says so; a shard almost certainly depends on its
  parent's open work, so Kata refuses instead.
- There is no depth limit. A shard can be a parent, under the same rules.

## Acceptance criteria

- `start NAME --onto PARENT` accepts a live feature workspace as the target and
  creates `PARENT+NAME` at `PARENT@-`. It refuses with exit 2 unless PARENT's
  `@` is empty and undescribed.
- `refresh` rebases a shard onto its parent's line, and `integrate` folds its
  closed changes into the parent directly below the parent's `@`. A sibling
  shard's commit IDs are the same before and after.
- While any `PARENT+*` workspace exists, `refresh`, `integrate`, `archive`, and
  `drop` of PARENT refuse with exit 2 and name the children, `drop --force`
  included. `refresh --all` skips such a parent and says so. `claim --into
  PARENT` still works: it adds a change and rewrites none.
- A shard owns no items. `claim` refuses inside a shard and with `--into` a
  shard. The parent's claim is not attributed to the shard by `claim`'s
  ownership survey or by `kata kanban wip`.
- A shard that edits its parent's WIP ticket is refused at `refresh` and
  `integrate`, as any edit to an unowned WIP ticket is. The check runs for a
  shard whose chain of targets ends at `default`. It stays off for one that
  ends at a declared line, where ticket files are ordinary files.
- Session orientation in a shard names the parent as the line to stay on.
- `skills/kata/SKILL.md` and `README.md` say that parallel writers within one
  ticket use shards, extending the one-writer rule, and that a parent with
  shards cannot amend its closed changes. `lifecycle-details.md` covers the
  frozen-parent refusal.
- Tests cover two shards integrating into one parent and the parent then
  integrating into `default`, with the default line in the order above; the
  frozen-parent refusals; and one shard of a shard completing the same round
  trip.
