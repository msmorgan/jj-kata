---
needs: [split-coordinator-and-target]
---

# Support target lines other than default

Kata's lifecycle commands (`start`, `claim`, `refresh`, `integrate`, `archive`,
and `drop`), item-driver context revsets, and skill guidance hardcode the
`default` workspace line (`default@` / `default@-`) as the sole base and
integration target. Repositories that maintain separate lines, such as
`gh-pages` or a release line, cannot use Kata workspaces to fork from, refresh
against, and integrate back into one of them.

## Design, decided 2026-12-03

A target is always a workspace. Every Kata workspace folds into exactly one
target workspace, and `default` stays the coordinator: configuration lives
there, `start`, `claim`, and `drop` run there, and every rewrite is issued from
there.

The workspace's name records its target: `TARGET+NAME`. A name with no `+`
targets `default`. Only creation takes a flag, `kata start NAME --onto TARGET`;
every later command derives the target from the name. The workspace's directory
carries the same name, as it does today.

The mechanics are the ones `default` already has, with the target T in its
place: fork from `T@-`, refresh onto `T@-`, and integrate by inserting the
closed stack between `T@-` and `T@`.

A persistent line is a workspace the user creates on that line with
`jj workspace add` and declares in `kata.toml`, for example `lines = ["site"]`.
Kata never refreshes, integrates, archives, or drops a declared line. Moving
the line's bookmark and pushing stay with the user, as moving `main` does.

Claims stay on the default line. A release line carries its own copy of the
board, so claiming there would fork ticket state.

Why the name, and why `+`:

- The graph alone cannot record a target: it cannot tell a shard's parent from
  a sibling shard that forked from the same commit.
- A bookmark would export to Git and to remotes and would need moving on every
  refresh. A marker commit would add history noise. A configuration entry would
  be hidden state. A flag on every command would be easy to get wrong.
- `+` cannot occur in a name segment, so `TARGET+NAME` parses one way. jj has
  accepted `+` inside revset symbols since 0.5.0, and `p+s1@` was checked
  unquoted on 0.47.1, alone and inside larger expressions.
- `/` was rejected. jj gives it a meaning inside symbols (change-ID offsets),
  and it would nest the directory inside the target's working copy.

## Acceptance criteria

- `lines` in `kata.toml` declares line workspaces. A declared name that is not
  a legal single-segment name, or is `default`, is a configuration error (exit
  2). The workspace itself is needed only when a command uses the line:
  workspaces are local, so a fresh clone declares lines it does not have yet.
  `start --onto LINE` and commands on a `LINE+NAME` workspace refuse with exit 2
  when no workspace is named LINE.
- `start NAME --onto LINE`, run from `default`, creates the workspace
  `LINE+NAME` at `LINE@-`, in the directory of the same name, and runs the
  provision hook. It reports work in `LINE@` that the new workspace does not
  include, as it does for `default@`.
- `--onto` accepts `default` or a declared line and refuses anything else with
  exit 2. `NAME` stays a single segment.
- No claim reaches a workspace on a declared line: `claim --onto`, `claim
  --into` such a workspace, and `claim` run inside one are all refused with
  exit 2. The claim and return paths keep naming `default` on that premise.
- `refresh`, `integrate`, `archive`, and `drop` act against the target derived
  from the workspace's name. Integrating into a line rewrites only the
  integrated workspace and the line's `@`, and Kata updates the line's stale
  working copy as it does for any workspace it rewrote.
- A declared line is never treated as a feature. `refresh --all` skips it, and
  `refresh`, `integrate`, `archive`, and `drop` refuse when they name it. Today
  `refresh --all` would rebase such a workspace onto `default`.
- `refresh --all` refreshes each workspace against its own target.
- Session orientation names the target: a session in `site+fix` is told to keep
  its ancestry on `site`'s line.
- `skills/kata/SKILL.md`, `skills/kata/references/configuration.md`,
  `README.md`, and both example configurations document `--onto` and `lines`.
- Tests start, refresh, integrate, and drop a workspace against a declared line
  whose history is unrelated to `default`'s, and show that a workspace targeting
  `default` is not rewritten by any of it. They cover each refusal above.
