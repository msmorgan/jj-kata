# Kata Workspace Coordination

Kata coordinates feature work and ticket ownership across Jujutsu workspaces.

## Language

**Feature-local visibility**: A claim whose ticket transition exists only on
the owning feature line until integration; `kata kanban wip` lists such claims
across workspaces. It is the mode for new work, and its configuration value is
`feature`.
_Avoid_: Private visibility, non-shared mode

**Shared visibility**: A claim whose ticket transition is recorded in a
bookmarked anchor on the default line. It is deprecated, because refreshing or
integrating one shared workspace moves its anchor and rewrites every other
workspace above it; its configuration value is `shared`.
