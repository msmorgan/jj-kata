# Decouple feature-workspace work from automatic integration and broaden closure guidance

Session orientation (`FEATURE_GUIDANCE` in `src/jj_kata/orientation.py`) and
`skills/kata/SKILL.md` currently instruct any agent inside a feature workspace
to close its work with `jj --no-pager commit -m ...` and immediately run
`refresh` and `integrate` (followed by `drop` from `default`). That breaks
workflows where a worker agent is started inside an existing workspace to
implement and close a change while leaving review, integration, and retirement
to the coordinator or user, and it overlooks closing `@` via `jj squash` (e.g.,
folding review fixes into `@-`) or `jj describe` + `jj new`.

A worker can also be handed an existing workspace without being started inside
it. In the 2026-11-13 Antigravity swarm run in deckmaste.rs, every worker
started in the coordinator's directory and reached its assigned
`.workspaces/NAME` only by naming that path in every command and file
operation. Such a worker receives `COORDINATOR_GUIDANCE`, which tells it to
start or claim a workspace, and one omitted path silently edits `default@`.
Every worker brief in that run had to forbid `claim`, `refresh`, `integrate`,
and `drop` by hand.

Protecting `default` stays a matter of guidance. A blocking `PreToolUse` hook
was considered and declined on 2026-12-01: coordinator edits to tickets,
configuration, and batons are legitimate in `default`, and maintaining the
exemptions would be a standing cost.

Acceptance criteria:

- Update `FEATURE_GUIDANCE` in `src/jj_kata/orientation.py` so an agent started
  inside a feature workspace is instructed to make and close its changes for
  that workspace without assuming it should integrate or drop the workspace
  unless asked.
- Update `skills/kata/SKILL.md` (and `README.md` where lifecycle closure is
  summarized) to distinguish full coordinator-driven lifecycle execution from
  scoped feature-workspace work, so feature workers do not unconditionally
  integrate and retire the workspace.
- Broaden the closure guidance in `src/jj_kata/orientation.py` and `README.md`
  (the `# Work, then close the change with jj commit -m ...` comment) to match
  step 2 of `skills/kata/SKILL.md` as revised by the commit-convention change
  (`xqytylop`): closing a feature means leaving `@` empty and undescribed, by
  `jj commit -m` or a squash, with no implication of a single commit.
- `FEATURE_GUIDANCE` points at step 2 for how to divide and close work and
  restates none of its rules: it is injected into every feature session, so a
  second copy there would compete with the skill and with host instructions.
- A worker started inside a feature workspace by a coordinator reaches step 2.
  Establish whether each supported host delivers session orientation to
  subagents; where one does not, the skill tells the coordinator to brief the
  worker to load `kata`. Known so far: on 2026-11-13 Antigravity's
  `PreInvocation` hook fired for a swarm coordinator but not for its workers
  (see `antigravity-session-start-hook`).
- `COORDINATOR_GUIDANCE` and step 1 of the skill allow for a session that
  starts in `default` but was assigned an existing workspace: it works only
  under that workspace's path and neither starts nor claims another.
- The skill says what a coordinator's brief to a worker carries: the workspace
  path, the instruction to load `kata`, and that `refresh`, `integrate`, and
  `drop` stay with the coordinator. A repository should not need its own
  prohibitions in every brief.
- The skill says a workspace has one writer at a time: parallel writers need
  separate workspaces, and research or verification may run read-only alongside
  the writer.
- The hosts section of `README.md` tells Antigravity swarm coordinators to
  create workspaces with Kata and hand them to workers by path. Swarm's own
  `share` and `branch` workspace modes were reported on 2026-11-13 to create
  host-managed workspaces that skip the claim and the provision hook, and that
  `swarm kill` deletes without retiring the jj workspace. Confirm that before
  documenting it.
- Tests cover which guidance a workspace kind receives, not its wording. Where
  the rewording breaks an existing phrase assertion in
  `tests/test_orientation.py` or `tests/test_plugin.py`, delete the assertion;
  do not re-pin it.

Outside this repository: deckmaste.rs's `AGENTS.md` tells agents to claim
before exploring or editing. Align its wording once this lands.
