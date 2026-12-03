# Separate the coordinator role from the target line in the lifecycle

`src/jj_kata/lifecycle.py` refers to `default` about 127 times, and the name
plays two roles there. As the coordinator, `default` is where Kata reads its
configuration, where `start`, `claim`, and `drop` must run, and where every
rewrite is issued, because it is the only workspace in which jj-sensei's guard
leaves other workspaces' commits mutable. As the target line, `default` is what
a feature forks from, refreshes onto, and integrates into. The two coincide
today, so the code does not tell them apart.

`non-default-target-line` and `shard-workspaces` need the target to vary while
the coordinator stays `default`. This ticket makes that split without changing
behavior, so that the later tickets change only what a target can be.

Acceptance criteria:

- A workspace's target is derived in one place from the workspace's name. For
  every name it still resolves to `default`.
- Every lifecycle path that forks, refreshes, places, measures, or abandons a
  feature's stack reads the target from that one place: the fork point, the tip
  a refresh rebases onto, the pair of revisions an integrate inserts between,
  the "behind" check, and the unintegrated-change queries.
- The item-driver context (`base_revision` and `revision`) is expressed against
  the target.
- The coordinator role stays explicit. Configuration lookup, `require_default`,
  and the directory that rewrites are issued from still name `default`
  directly.
- Behavior does not change. The existing suite passes with no test's
  expectations altered.
