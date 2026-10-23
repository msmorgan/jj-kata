---
needs: [non-default-target-line]
---

# Let shard workspaces split one feature across parallel writers

A claimed ticket cannot currently be divided among parallel writers. Writers
sharing one workspace share one jj working copy, so every jj command snapshots
the others' half-written files, and they contend for one build directory.
Separate `kata start` workspaces fork from `default@-`, sit outside the
ticket's claim, and integrate into `default` instead of into the ticket.

A shard is a workspace whose target line is a live feature workspace, its
parent, instead of `default`. It builds on `non-default-target-line`. Wanted on
2026-12-01 so that Kata uses jj's cheap parallel lines within a ticket as well
as across tickets. The prompt was Antigravity's swarm mode, which divides one
task among several authors.

jj-sensei's boundaries fix one part of the design. Outside `default`, its
`immutable_heads()` includes every other workspace's working copy, and
immutability extends to ancestors. A shard forked from the parent's `@`
therefore makes the parent's own `@` immutable inside the parent for as long as
the shard exists, and jj starts a new commit on top of it at the next snapshot.
A shard forked from the parent's `@-` has no such effect. Both cases were
checked on 2026-12-01. Kata's rewrites already run from `default`, where the
guard leaves other workspaces' working copies mutable, so folding a shard into
its parent is possible there.

Acceptance criteria:

- A shard forks from its parent's `@-`. Kata reports any work in the parent's
  `@` that the shard therefore does not see, as `claim` does for coordinator
  work it forks below.
- `refresh` rebases a shard onto its parent's line, and `integrate` folds its
  closed changes into the parent directly below the parent's `@`. Neither
  rewrites any workspace other than the shard and its parent.
- Define item ownership for a shard. The simplest rule is that a shard claims
  nothing and its parent's `integrate` alone completes the parent's items.
- Define what the parent's `integrate`, `archive`, and `drop` do while a shard
  still targets it. Refusing is the safe default.
- `skills/kata/SKILL.md` and `README.md` say that parallel writers within one
  ticket use shards, extending the one-writer rule that
  `feature-worker-scope-and-closure` adds.
- Tests cover two shards integrating into one parent, with the parent's `@`
  mutable from inside the parent throughout, followed by the parent integrating
  into `default`.
