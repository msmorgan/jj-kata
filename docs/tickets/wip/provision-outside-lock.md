# Run the provision hook outside the Kata lock

`kata start`, `kata claim`, and the `worktree_create` bridge hold
`.jj/kata.lock` for the whole command, including the repository's
`provision_hook`. A hook that copies build caches can run for minutes, so
parallel claims queue behind one another's provisioning and can time out
waiting for the lock (exit 75). The lock exists to serialize Kata's graph
rewrites, and those are finished before provisioning starts. A failed hook
already leaves the workspace and its claim in place.

Decided 2026-12-01: release the lock before provisioning, with no setting to
keep the old behavior.

Acceptance criteria:

- `start`, a workspace-creating `claim`, and the `worktree_create` bridge
  release the lock once the workspace and any claim exist, then run the hook.
- The failure contract is unchanged: a failed hook exits 69 and leaves the
  workspace and its claim intact.
- Define what a lifecycle command does when it names a workspace whose hook is
  still running, `drop` in particular, so that a hook never has its directory
  removed underneath it.
- A subprocess test runs two claims with a slow hook, under a lock timeout
  shorter than the hook, and shows their provisioning overlapping.
- `README.md` and `skills/kata/references/configuration.md` say that hooks for
  different workspaces can run concurrently, and that a hook must serialize its
  own writes to shared state such as files it creates in the default workspace.

Outside this repository: deckmaste.rs's `scripts/provision-workspace` generates
`default/v1/plugins/wizards` on first use. It needs its own lock around that
step before deckmaste.rs adopts a release containing this change.
