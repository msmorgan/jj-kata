# Support non-default base and integration target lines

Kata's lifecycle commands (`start`, `claim`, `refresh`, `integrate`, `archive`,
and `drop`), item-driver context revsets, and skill guidance hardcode the
`default` workspace line (`default@` / `default@-`) as the sole base and
integration target. Repositories that maintain separate branches or lines (such
as `gh-pages` or release lines) cannot use Kata workspaces to fork from,
refresh against, and integrate back into an alternate target revision or
bookmark.

A target may be a persistent line, such as a bookmark, or the line of a live
feature workspace. `shard-workspaces` builds on the second case, so the design
here must not assume that a target is long-lived or has no working copy. The
shard-specific rules belong to that ticket.

Acceptance criteria:

- Define how a feature workspace selects and records or derives a non-default
  target line (via CLI flags and/or `kata.toml` configuration) while keeping the
  `default` coordinator line as the default when unspecified.
- Generalize `start`, `claim`, `refresh`, `integrate`, `archive`, and `drop` in
  `src/jj_kata/lifecycle.py` (and CLI arguments in `src/jj_kata/cli.py`) to
  operate against the target line rather than assuming `default@` / `default@-`.
- The way a target is selected and recorded also admits a live feature
  workspace's line, without implementing shard behavior.
- Define how item visibility and item-driver `base_revision` context behave
  when targeting a non-default line. Shared visibility is being deprecated
  (`deprecate-shared-visibility`), so a shared claim against a non-default
  target may be refused instead of generalized.
- Update `skills/kata/SKILL.md`, `skills/kata/references/`, and `README.md` to
  document non-default target lines.
- Add lifecycle and CLI test coverage for starting, refreshing, integrating, and
  dropping workspaces against a non-default target branch/bookmark.
