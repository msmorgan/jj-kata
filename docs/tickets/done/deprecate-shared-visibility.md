---
needs: [feature-local-claim-exclusion]
---

# Deprecate shared claim visibility

Shared visibility records each claim in a bookmarked anchor on the default
line. Refreshing or integrating a shared workspace moves its anchor to the
default tip, which rewrites every commit above the anchor's old position: other
workspaces' anchors, their stacks, and their working copies. Measured on
2026-12-01 with three claimed workspaces, one `kata refresh` rewrote the `@` of
all three under shared visibility and only its own under feature-local
visibility.

That rewrite rate is what turned ordinary agent habits into 84 divergent copies
in deckmaste.rs on 2026-10-23: saved commit hashes went stale within minutes,
and each refresh left most other workspaces stale. The divergence guard and the
`update-stale` repair (`ynqlxvtl`) now detect and repair the damage, but shared
visibility still causes the rewrites.

Two redesigns of the shared topology were considered and rejected on
2026-12-01. Leaving an anchor where it was claimed stops the rewrites but
separates the claim from its work, which loses the adjacent claim and complete
changes that bracket a ticket's series. Keeping claims off the default line is
feature-local visibility, which already exists: the claim travels with the
feature's stack, the bracketing changes stay adjacent, and `kata kanban wip`
lists live claims across workspaces. So shared visibility is deprecated, not
redesigned.

Feature-local visibility must first stop two workspaces from claiming the same
item, which is why this ticket needs `feature-local-claim-exclusion`.

Acceptance criteria:

- A new claim under `visibility = "shared"` still works and reports the
  deprecation on stderr, naming feature-local visibility and `kata kanban wip`
  as the replacement.
- Existing shared workspaces keep working through `refresh`, `integrate`,
  `archive`, and `drop`. Removing the shared topology is a later ticket.
- `README.md`, `skills/kata/references/configuration.md`, `CONTEXT.md`, and
  both example configurations present feature-local visibility as the mode for
  new work and shared visibility as deprecated, giving the rewrite cost as the
  reason.
- Where the documentation offers shared visibility as the way later work sees
  active claims, it points to `kata kanban wip` instead.
- This repository's own `kata.toml` moves to feature-local visibility once no
  shared claim is live.
- A test fixes the property that justifies the deprecation for `integrate`, as
  `test_refresh_updates_only_rewritten_workspaces` does for `refresh`:
  integrating one feature-local workspace leaves another's `@` commit ID
  unchanged.

Outside this repository: deckmaste.rs sets `visibility = "shared"` in its
`kata.toml` and should move to feature-local visibility after this lands.
