# jj-kata

Safe Jujutsu workspace coordination for parallel agents, with optional
file-backed Kanban.

`kata` coordinates parallel Jujutsu feature workspaces: create an isolated
workspace, refresh it against the shared `default` line, safely fold deliberately
closed work back into that line, and retire the workspace without endangering
its siblings. Repositories can optionally attach work-item transitions to that
practice through a driver.

[jj-sensei](https://github.com/msmorgan/jj-sensei) is the general Jujutsu
foundation. It teaches installed-version jj semantics and installs the
repository boundaries that keep live workspaces from rewriting one another.
Kata assumes those boundaries and owns only the
`start` → `refresh` → `integrate` → `drop` lifecycle plus the optional `claim`
adapter and `archive` side path.
Mutating lifecycle commands refuse repositories that do not have a
workspace-aware repository `immutable_heads()` definition; use jj-sensei's
boundaries skill to install or audit it first.

`default` is a coordinator, not a development workspace. Start or claim a
named workspace before making feature, fix, documentation, or other deliverable
changes, even during single-agent work. Work and close commits inside that
workspace; use `default` for creation, cross-workspace coordination,
integration, and retirement.

New workspaces fork from `default@-`, so a coordinator change still in flight
never reaches a feature. `start` and `claim` report on stderr what `default@`
was holding when they forked below it; the work is deliberately absent, and an
`@` left described on the default line is the usual way a feature ends up
without content it was expected to have. A repository whose only change is
`default@` has nothing to fork from at all, and both commands refuse rather
than hand back an empty tree: run `jj new` on the initial commit before the
first one.

Kata passes the fork point to `jj workspace add` itself, so it is the same on
every supported jj. That matters from jj 0.48 on, where `jj workspace add`
without `-r` forks from the closest immutable ancestor of `@`
(`heads(::@ & immutable())`, or `revsets.workspace-add` when it is set) and no
longer from `@-`. Run from `default`, that is usually trunk, or the empty root
commit in a repository where nothing is immutable yet. A workspace you add with
jj yourself, such as a [declared line](#target-lines), needs `-r REVISION` for
the same reason.

There is no cross-host plugin dependency mechanism, so install Kata's teacher
first. For Codex:

```bash
codex plugin marketplace add msmorgan/marketplace
codex plugin add jj-sensei@msmorgan
```

For Claude Code, use `claude plugin marketplace add msmorgan/marketplace` and
`claude plugin install jj-sensei@msmorgan`.

For Antigravity, install `jj-sensei` from `msmorgan/marketplace` through its
plugin UI before adding Kata.

Everything executable in this plugin is Python. The plugin launcher imports the
`src/jj_kata` package directly, while `pyproject.toml` also provides a normal
`kata` console entry point. The former `jj-kata` command remains an equivalent
compatibility alias.

## Lifecycle

Resolve the launcher from the installed plugin rather than from the target
repository or `PATH`:

```bash
/PLUGIN/scripts/kata start feature-name
cd .workspaces/feature-name
# Work, then close the feature: jj commit -m ... or a squash, over as many
# changes as the work divides into, until @ is empty and undescribed
/PLUGIN/scripts/kata refresh
/PLUGIN/scripts/kata integrate
cd ../..
/PLUGIN/scripts/kata drop feature-name
```

That is the whole lifecycle as one coordinator runs it. A coordinator can
instead assign the workspace to a worker: a session started inside the existing
workspace or given its path. A worker's scope is the commented step: it works
and closes the feature in that workspace and reports back, while `refresh`,
`integrate`, and `drop` stay with the coordinator unless the worker is asked to
run them. The [`kata` skill](skills/kata/SKILL.md) defines both roles and what
a coordinator's brief to a worker carries.

The core lifecycle has no ticket or Kanban requirement. To start through a
configured item driver instead:

```bash
/PLUGIN/scripts/kata claim ITEM
/PLUGIN/scripts/kata claim ITEM --name feature-name
/PLUGIN/scripts/kata claim HOST_NAME --or-start
/PLUGIN/scripts/kata refresh --all
```

Refresh preflights the feature topology before rebasing. A single-workspace
refresh reports either `refreshed NAME` or `refresh of NAME was a no-op`;
`--all` reports changed and already-current counts. Preserve prior results for
behavior untouched by changes incorporated from the workspace's target, which
is `default` unless [another line](#target-lines) was named at `start`; rerun
only checks whose behavior those changes could affect under the repository's
normal verification policy.

Before graph rewrites, Kata snapshots every live workspace. Immediately before
the first rebase that could rewrite a banked workspace's branch, it snapshots
that workspace again and compares the working-copy commit with the banked one.
If an edit arrived in between, Kata preserves the new snapshot and refuses the
rebase with exit 69 so the command can be retried. This closes most of the
snapshot-to-rebase race without treating ignored build output as source edits;
the final process-launch interval remains inherently non-atomic.

`ITEM` is opaque to Kata. When an item ID is not also a legal jj workspace
name, or several items should start together, pass `--name WORKSPACE`.
Additional items can be folded into a feature with `claim ITEM... --into NAME`
from `default` or `claim ITEM...` from inside the feature.
`--or-start` is the host-hook entry path: it claims a uniquely available item,
but starts an ordinary ad-hoc workspace when the item or optional board is
absent, or when another live workspace already owns the item. Ambiguous items
and broken drivers still fail loudly.

When an implementation should be backed out but kept for reference, close the
current work so the workspace has an empty, undescribed `@`, then run
`kata archive` inside it. Kata bookmarks the closed stack as
`archive-WORKSPACE`. For a shared claim, it duplicates the visible claim
beneath that archive and leaves the workspace's empty `@` directly on the
original claim, retaining active ownership without the archived implementation.
For feature-local claims and ad-hoc workspaces, it instead starts the workspace
at a fresh empty child of its fork point with its target, which is
`fork_point(@ | default@)` for a workspace on `default`; the local claim is
part of the archived stack and is intentionally backed out too. Archive refuses
an existing archive bookmark rather than choosing a new name.

Integration accepts only an empty, undescribed feature working copy. It folds
the feature's deliberately closed changes immediately before its target's `@`,
which is `default@` for a workspace on `default`, then parks the feature
workspace on the integrated tip. `drop` retires it. Plain
drop refuses unintegrated work; `--force` explicitly discards it, and
`--return-items` asks the item driver to return claimed markers while preserving
their edits. Return refuses if `default` changed any governed item path after
the claim, and it keeps the source workspace until the return is committed.
There is deliberately no bulk `drop --integrated`: a fresh empty workspace and
an integrated empty workspace have no unambiguous visible distinction.

## Target lines

Every workspace has one target: the line it forks from, refreshes onto, and
integrates into. The target is `default` unless the workspace is started on
another line the repository keeps, such as a published site or a release line,
or on another feature workspace as one of its [shards](#shards).

Such a line is a workspace that you create with jj and declare in `kata.toml`:

```bash
jj workspace add --name site ../myproj-site -r gh-pages
```

```toml
lines = ["site"]
```

The `-r` is what puts the workspace on the line. Without it jj forks from the
workspace the command runs in, at its closest immutable ancestor since jj 0.48
and at its `@-` before.

Start work on it from `default`:

```bash
/PLUGIN/scripts/kata start fix-typo --onto site
```

Kata creates the workspace `site+fix-typo` at `site@-`, in the directory of
the same name under the workspace base, runs the provision hook, and reports
what `site@` was holding, as it does for `default@`. `--onto` accepts
`default`, a declared line, or a live feature workspace to
[shard](#shards), and `NAME` itself never contains `+`.

The name records the target, so no later command takes a flag. `refresh`,
`integrate`, `archive`, and `drop` of `site+fix-typo` do against `site` what
they do against `default` for other workspaces: refresh rebases onto `site@-`,
and integration inserts the closed changes directly below `site@` and updates
the line's working copy. Integrating into a line rewrites only the integrated
workspace and the line's `@`. `refresh --all` refreshes each workspace against
its own target.

`default` stays the coordinator whatever the target. The configuration lives
there, `start` and `drop` run there, and `refresh` and `integrate` of a
workspace on `site` run there or inside that workspace.

A declared line is never a feature. Kata does not create, refresh, integrate,
archive, or drop it: a command that names it exits 2, and `refresh --all`
passes over it. Moving its bookmark and pushing it stay with you, as moving
`main` does. Declaring a line needs no workspace, because workspaces are local
and a fresh clone carries the declaration without them. Using one does:
`start --onto LINE` and every command on a `LINE+NAME` workspace exit 2 until
a workspace named `LINE` exists. A `lines` entry that is `default`, or is not a
single name of letters, digits, `.`, `_`, and `-`, is a configuration error.

Claims stay on the default line. A release line carries its own copy of the
board, so a claim there would fork ticket state. `claim` therefore refuses
`--onto`, `--into` a `LINE+NAME` workspace, and running inside one. A
workspace on a declared line owns no items, the item driver is never asked
about it, and ticket files in its tree are ordinary files to `refresh` and
`integrate`.

The name carries the target because nothing else records it as well. The graph
cannot tell a workspace's target from a sibling that forked from the same
commit, a bookmark would export to Git and need moving on every refresh, and a
flag on every command would be easy to get wrong. `+` cannot occur in a `NAME`,
so `TARGET+NAME` reads one way, and jj accepts it unquoted in revsets such as
`site+fix-typo@`.

## Shards

A workspace has one writer at a time, because its sessions share one working
copy. Parallel writers within one feature or claimed ticket therefore each take
a shard: a workspace whose target is the feature's own workspace, its parent.
A shard forks from the parent's closed tip and folds back into the parent, so
the ticket still reaches `default` as one piece:

```bash
/PLUGIN/scripts/kata claim TICKET                  # workspace TICKET
/PLUGIN/scripts/kata start part-a --onto TICKET    # workspace TICKET+part-a
/PLUGIN/scripts/kata integrate TICKET+part-a       # folds into TICKET, below TICKET@
/PLUGIN/scripts/kata drop TICKET+part-a            # TICKET is frozen until its shards are gone
/PLUGIN/scripts/kata integrate TICKET              # folds the whole ticket into default
```

The default line then reads: the claim, the ticket's own changes, each shard's
changes, the completion.

A shard uses the [target mechanics](#target-lines) unchanged, with the parent
as its target. `start NAME --onto PARENT` creates `PARENT+NAME` at `PARENT@-`,
`refresh` rebases it onto `PARENT@-`, and `integrate` inserts its closed
changes directly below `PARENT@` and updates the parent's working copy.
Integrating a shard rewrites that shard and the parent's `@` and nothing else:
a sibling shard keeps its commit IDs. A sibling is then behind the parent, and
its own `integrate` refuses until `refresh` catches it up.

The parent's `@` has to be empty and undescribed when a shard starts. For
`default` and a declared line, Kata forks below the open work and says so. A
shard almost certainly depends on what its parent has open, so Kata exits 2
until the parent closes it.

A parent is frozen while it has shards, integrated or not. `refresh`,
`integrate`, `archive`, and `drop` of the parent exit 2 and name the shards,
`drop --force` included, and `refresh --all` reports the parent and leaves it
where it stands. Rebasing the parent would rewrite every shard under its
writer. Dropping the last shard unfreezes it.

The parent's writer keeps working while shards are live. Inside the parent,
`@` stays writable and new changes close above the ones the shards are built
on. Those cannot be amended: jj-sensei's guard holds them immutable inside the
parent because other working copies sit on them. A correction to one is a new
change. A change the parent closes puts its shards behind until they refresh.

A shard claims nothing. `claim` refuses inside a shard and `--into` one, the
parent's `integrate` completes the parent's items, and `kata kanban wip` and
`claim`'s ownership check credit the ticket to the parent alone. `claim ITEM
--into PARENT` still works while the parent is frozen: it adds the claim as a
new change and rewrites none. The parent's ticket is read-only to a shard, as
any WIP ticket is to a workspace that does not own it, and the bundled Kanban
driver refuses the shard's `refresh` and `integrate` when it edits one. That
check reads WIP at the shard's base, at `default@`, and at the `@` of every
parent in between, so it also covers a ticket the parent claimed after the
shard forked. It applies to a shard whose targets lead to `default`. Below a
declared line it stays off, as it does for every workspace there.

There is no depth limit: `start NAME --onto PARENT+part-a` shards a shard,
under the same rules.

A shard is orphaned when its parent's workspace is forgotten with jj while the
shard lives on. Every command on it then exits 2, `drop --force` included,
because Kata measures a shard's changes from its parent's `@`. Add the parent
back with `jj workspace add --name PARENT PATH -r REVISION`, or retire the
shard with `jj workspace forget`.

## Visibility

Feature-local visibility is the default and the mode for new work:

```toml
[items]
visibility = "feature"
```

The claim transition lives only on that feature's line, and features have no
Kata bookmark. Other workspaces started later from `default` do not find its
WIP marker in their own tree until integration. To see active claims from any
workspace, run `kata kanban wip`: with the bundled Kanban driver it lists each
live claim and the workspace that owns it.

Shared visibility is deprecated:

```toml
[items]
visibility = "shared"
```

Under it, Kata records each new claim in a bookmarked anchor placed linearly
inside the default tree, so work started later carries the claim's WIP marker
in its own tree. The bookmark and anchor are publication mechanics, not a
private state database.

The anchors are the reason for the deprecation. Refreshing or integrating a
shared workspace moves its anchor to the default tip, which rewrites every
commit above the anchor's old position: other workspaces' anchors, their
stacks, and their working copies. Refreshing the earliest-claimed of three
shared workspaces rewrites the working-copy commit of all three. Each of those
rewrites lands in a workspace another agent may be editing and hides the commit
IDs saved there. Under feature-local visibility, refreshing or integrating a
workspace leaves every other feature workspace's commits as they were.

A claim that starts a workspace under `visibility = "shared"` still works, and
reports the deprecation on stderr. Workspaces claimed that way keep working
through `refresh`, `integrate`, `archive`, and `drop`. To leave shared
visibility, change the setting: each live shared workspace keeps its anchor and
stays shared until it is integrated or dropped, and only workspaces claimed
afterwards are feature-local.

A same-named bookmark is not sufficient evidence. Kata recognizes a shared
anchor only when it is the feature/default common fork, the configured driver
derives owned items from that context, and the anchor description matches the
configured claim template. A foreign bookmark is left alone; ambiguous
anchor-shaped state is refused.

Under either visibility an item has one owner at a time. Before `claim`
creates a workspace or changes a file, it asks the driver's `owned` transition
what each live workspace holds, and refuses with exit 2, naming the owner, when
another live workspace already owns a requested item. That is what stops a
second feature-local claim, which the default tree alone cannot reveal. A bare
`start` workspace and an integrated workspace awaiting `drop` own nothing and
block nothing.

A WIP ticket belongs to the workspace that claimed it. Other agents may read
it, but must keep edits, notes, and status changes within their own claimed
tickets. The bundled Kanban driver refuses `refresh` and `integrate`
with exit 2 when the feature changes unowned WIP tickets, listing the offending
paths before any rebase or completion transition. `refresh --all` validates
every workspace first. Validation includes each unintegrated change, so an edit
followed by a revert must be removed from the earlier changes before retrying.
This guard uses the configured board root, WIP column, and file patterns;
external item drivers retain their existing protocol without Kanban-specific
validation.

Visibility applies only when starting a workspace through `claim`. Bare
`start` always creates an ordinary bookmark-free feature workspace, and the
entire `start` → `refresh` → `integrate` → `drop` lifecycle works without an
`[items]` table or ticket system.

## Repository-defined work items

Work items are optional. With no `[items].driver`, a repository uses the core
workspace lifecycle and `claim` is unavailable; even a `docs/tickets` tree does
not implicitly select Kanban.

When configured, Kata does not know whether an item is a file, a GitHub issue
handle, or something stranger. A driver owns five transitions:

- `probe`: determine whether an item can be claimed by a host hook.
- `claim`: move requested markers into the repository's active state.
- `owned`: derive this feature's items from its base and current revisions.
- `complete`: move owned markers into the repository's completed state.
- `return`: return owned markers when dropping unfinished work.

The driver returns the repository-relative paths it changed; Kata commits or
folds exactly those paths. An empty path list is a real no-op and never broadens
into unrelated open work. A driver may represent items in an external system,
but ownership must remain derivable from the supplied graph context and that
authoritative system—Kata keeps no private claim ledger. If the visible state
is reconstructed as Kata would have made it, lifecycle commands work without
prior Kata process state.

Use the bundled folder Kanban driver:

```toml
[items]
driver = "kanban"
```

Or prescribe a repository executable:

```toml
[items]
driver = "scripts/items"
```

See [the item-driver protocol](skills/kata/references/item-driver.md) for its
JSON contract.

## Optional bundled Kanban

Kanban ships here as a useful ready-made ticket framework, not as part of the
Kata lifecycle. Opt into its claim transitions with
`[items] driver = "kanban"`; otherwise the lifecycle never imports or inspects
Kanban state.

The bundled framework defaults to `docs/tickets`, `wip`, `done`, and `*.md`,
but only the WIP and done roles are special. Every other immediate folder is an
ordinary claimable column. Names, root, and filename patterns are repository
configuration:

```toml
[kanban]
root = "tasks"
wip = "doing"
done = "finished"
patterns = ["*.task", "*.md"]
columns = ["urgent", "backlog", "doing", "finished"] # optional display order
```

`columns` orders familiar columns but is not an allowlist: newly added folder
columns are still discovered and shown.

Inspection is grouped under one subcommand:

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

`wip` is a repository-wide claim view. Shared claims are reported from the
ticket moves recorded in their visible claim anchors. Feature-local claims are
reported when a ticket is in WIP or done at the tip of a live workspace that
targets `default` but is not in either state at `default@`. A declared line,
the workspaces on it, and a [shard](#shards) own nothing and are never listed.
Each normal output line names the workspace that owns the view, for example
`ticket-a (wip) [ticket-a]`. The command reads snapshotted jj revisions without
snapshotting any working copy.

`ready` and `blocked` list only what can still be claimed. In a repository
with an item driver they ask what `claim` asks, the driver's `owned`
transition for every live workspace, and omit an item any of them owns. A
feature-local claim therefore leaves both lists even though the tree being
read still shows its item in the origin column. Like `wip`, they then need the
jj version and jj-sensei boundaries the lifecycle needs. Without an item
driver, outside a jj repository, or with `--root PATH`, they read the board as
plain files and omit nothing.

`board` stays a plain listing of the current tree: it groups items by the
folder they sit in and never consults other workspaces. Use `wip` to see live
claims and their owners.

Dependency extraction is pluggable. By default, the bundled Markdown reader
understands optional `needs: [item, ...]` frontmatter and otherwise ignores the
ticket body. A repository can instead configure
`[kanban] needs_command = "scripts/ticket-needs"`. Kata invokes it once per
ticket with the absolute file path; it prints direct dependency IDs one per
line. The ready, blocked, order, graph, needs, and check commands all consume
that same interface. `order` prints every unfinished item in dependency order,
using column priority and then item ID to break otherwise-equivalent choices;
it validates the entire graph—including done-only subgraphs—before omitting
completed items, and refuses cyclic, dangling, or duplicate graphs.

A repository can replace the entire inspection layer with
`[kanban] command = "scripts/todo"`; this is independent of both the dependency
adapter and lifecycle item driver.

## Configuration and hooks

Copy [`kata.example.toml`](kata.example.toml) to `kata.toml` in a repository's
default workspace. Relative paths resolve from that root. The 0.11.0 filename
`jjkata.toml` remains fully supported for compatibility; do not keep both files
in one repository, because Kata refuses that ambiguity. The clean break still
intentionally refuses a legacy
`jjworkflow.toml`; migrate the wanted settings, then remove the legacy file
before running lifecycle commands.

`lines` declares the persistent lines other than `default` that workspaces can
be started on; see [Target lines](#target-lines).

Kata-authored descriptions are templates with `{workspace}` and `{items}`
fields. Configure any or all of them under `[messages]`:

```toml
[messages]
start = "coordination: open {workspace}"
claim = "coordination: claim {items} for {workspace}"
complete = "coordination: complete {items}"
return = "coordination: return {items}"
```

### Provisioning

Provisioning is off unless `provision_hook` names an executable. `start`, a
`claim` that creates a workspace, and the worktree-create bridge then run it
with the new workspace path once the workspace and any claim exist. Kata
writes start and completion markers to stderr around the hook's own output and
prints the workspace path only when the hook succeeds.

The hook runs outside the repository Kata lock. The lock serializes Kata's
graph rewrites, and those are finished before provisioning starts, so a hook
that copies build caches for minutes does not hold up other lifecycle
commands. Hooks for different workspaces can therefore run concurrently, and
Kata does not coordinate them: a hook must serialize its own writes to shared
state, such as files it creates in the default workspace.

While a hook runs, `drop` of its workspace refuses with exit `2` rather than
remove the directory underneath it. `--force` and `--return-items` are refused
the same way, and the worktree-remove bridge keeps the workspace. Retry once
the `start` or `claim` waiting on the hook has exited. That command holds the
protection: if it is killed, a hook it leaves behind is no longer protected.
Every other lifecycle command proceeds while a hook runs. Only `drop` removes
a workspace directory, and to the rest a workspace being provisioned is one
more live workspace with edits arriving, which the snapshot checks described
under [Lifecycle](#lifecycle) already handle.

### Session orientation

Every host registers one hook, `hooks/session_start.py`, and it is the only hook
Kata's manifests carry. It reports where an agent has landed before that agent's
first turn:

```text
jj-kata: alpha (feature workspace) | items: kanban | live: default, alpha
```

The line is followed by an instruction to load the `kata` skill and the
invariant for that position. In `default`: coordinate here, and work only in a
workspace you were assigned or one you start or claim. In a feature workspace:
work and close only this feature, keep its ancestry on its target line, which
the guidance names, and refresh, integrate, or drop it only when asked. In a
declared line: leave its content alone unless instructed, and do the line's
work in a workspace started with `--onto`.

A repository without `kata.toml` or `jjkata.toml` in its default workspace is
not a Kata repository, and the hook stays completely silent; so does a config
file in a directory jj has never seen. Missing jj-sensei boundaries are called
out here rather than discovered through the first refused lifecycle command.

It also reports a workspace directory that is not ignored. Kata writes an ignore
file when it first creates that directory but will not replace one already
there, so a repository can end up committing workspace clutter to the
coordinator's line. Rather than reimplement gitignore precedence, the check
observes the outcome those rules produce — anything jj tracks under the base is
by definition not ignored — so a rule in a global excludes file satisfies it
exactly as well as one in the repository. A `workspace_dir` outside the
repository is satisfied by definition and is never checked. Live workspaces
themselves are safe regardless: jj does not descend into a nested workspace
root, so only stray files beside them can leak.

Orientation reads and never writes. It resolves the default workspace through
jj, so a workspace placed outside the repository tree still finds its
configuration, and every query passes `--ignore-working-copy` so the probe
records no operation and snapshots nothing. Any failure — no jj on `PATH`, an
unreadable payload — is silence, never a failed session.

Claude Code and Codex share [`hooks/hooks.json`](hooks/hooks.json) and receive
the orientation at `SessionStart`. Antigravity reads the plugin-root
[`hooks.json`](hooks.json), which registers the same script on Antigravity's
own `SessionStart` event. That event runs once when a conversation starts, and
the script answers it with one `systemMessage` step, as Antigravity's
[hook reference](https://antigravity.google/docs/hooks) specifies; the
`ephemeralMessage` step that earlier releases sent is deprecated there.

This was checked against that reference and with `agy plugin validate` under
`agy` 1.5.21. Neither the reference nor `agy changelog` says which release
introduced `SessionStart`, and Kata names no minimum Antigravity version. The
same validator reports an event key it does not know as ignored, not as an
error, so a CLI older than the event is expected to skip the registration and
deliver no orientation.

The script also answers a `PreInvocation` payload, the event Kata registered
through 0.13.4. `PreInvocation` runs before every model invocation, and under
`agy` 1.5.21 its `invocationNum` restarts at 0 on each turn, so there the script
speaks at the start of every turn and returns an empty response for the turn's
later invocations. That repetition is why no manifest registers it now.

Orientation describes the directory a session started in, and a session
spawned by another session may never receive it. A worker spawned from `default`
and assigned a workspace by path is oriented, if at all, as a coordinator, which
is why the coordinator guidance yields to an assigned workspace. What has been
observed of spawned sessions on each host:

- Claude Code: on 2026-12-01, under Claude Code 2.1.332, a subagent launched
  with the Agent tool started with no orientation in its context. The
  coordinator session that launched it had received its own at `SessionStart`.
- Antigravity: on 2026-12-01, under `agy` 1.5.21, an ordinary subagent received
  the orientation and swarm workers did not, because hooks from installed
  plugins do not run in a swarm worker's conversation. The runs behind that
  follow this list. They predate the move to `SessionStart`, so they show the
  plugin's `PreInvocation` hook; its `SessionStart` hook has not been observed.
- Codex and OpenCode: not verified.

The Antigravity result comes from three headless `agy -p` runs in a scratch
Kata repository: two swarms whose workers were left on `inherit`, and one
conversation that invoked a single ordinary subagent. jj-kata 0.13.4 and
jj-sensei were installed, each with a hook on `PreInvocation`. A probe in the
repository's own `.agents/hooks.json` logged every `SessionStart` and
`PreInvocation` it was run for, and each conversation's transcript was read for
the messages hooks had injected.

- Plugin hooks: the output of both plugins' hooks was in the transcript of the
  main conversation, which is the swarm coordinator's, and of the ordinary
  subagent, which is a conversation of its own. It was in no swarm worker's
  transcript. The main conversation received the orientation again at the start
  of each turn.
- Workspace-level hooks ran in all three kinds of conversation: `SessionStart`
  once in each, and `PreInvocation` as well.
- A swarm worker received a deprecated `ephemeralMessage` that the probe
  injected, so what a swarm worker lacks is the plugin hook, not that kind of
  message.
- A swarm worker on `inherit` reports the coordinator's directory as its `cwd`
  and `workspacePaths`, so an orientation that did reach it would describe
  `default`.

Plugin-level `SessionStart` was not observed directly in any of these
conversations. That takes a release carrying the registration, installed in
Antigravity; the ticket `antigravity-plugin-session-start-check` covers it. By
analogy with the plugin's `PreInvocation` hook, it is expected to reach the main
conversation and an ordinary subagent once each, and not to reach a swarm
worker.

The `kata` skill therefore has a coordinator brief every worker on every host
rather than rely on orientation reaching it.

### Worktree bridges

The Python `hooks/worktree_create.py` and `hooks/worktree_remove.py` bridges are
repository opt-in. The create hook replaces native Git-worktree creation, so
Kata intentionally does not register either bridge in a plugin manifest.

Claude Code supports the required events. Copy
[`hooks/claude-project-hooks.example.json`](hooks/claude-project-hooks.example.json)
to `.claude/settings.json` in the repository, replace
`/ABSOLUTE/PATH/TO/jj-kata` with the installed plugin or checkout root, then
review the project hook in Claude Code. The bridge accepts Claude's
`WorktreeCreate` and `WorktreeRemove` JSON. Generated names must match
`[A-Za-z0-9][A-Za-z0-9._-]*`; names containing `/` are refused. See Claude's
[hook reference](https://docs.anthropic.com/en/docs/claude-code/hooks).

Codex hooks currently have no WorktreeCreate or WorktreeRemove event, so there
is no equivalent safe repository-local registration; use the Kata skill or
commands directly rather than attaching these bridges to another event. See
the [official Codex hooks reference](https://learn.chatgpt.com/docs/hooks.md).
Antigravity has no such event either: the hook reference shipped in `agy` 1.5.21
lists `SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`,
`PostInvocation`, and `Stop`. Its plugin can use the skills and commands, but
not these bridges.

That matters for Antigravity's swarm mode, which can make workspaces of its
own. As of `agy` 1.5.21, the built-in swarm coordinator skill has a coordinator
add authors with `workspace:"share"`, which gives each its own working copy of
the repository, or `"branch"`, a fully isolated clone, and says that `kill`
deletes the workspace. With no hook event to bridge, such a workspace is made
outside Kata: it has no claim, no provision hook runs for it, and `kill` deletes
it without `kata drop`.

In a Kata repository, a swarm coordinator instead creates each author's
workspace with `kata start` or `kata claim` and assigns it to the worker by
path, leaving the worker on `inherit`, swarm's default, in which workers share
the coordinator's working copy. The worker then starts in `default` and reaches
its workspace only through that path, as step 1 of the `kata` skill describes.

## Requirements and exit contract

The Python package requires Python 3.11 or newer. Lifecycle commands support
POSIX hosts (Linux and macOS), require jj 0.43.0 or newer, and verify a known
jj-sensei boundary configuration before mutation. The read-only bundled Kanban
commands do not import the POSIX lock and remain portable to Windows.

- `0`: completed successfully.
- `2`: configuration/input refusal before Kata mutates lifecycle state.
- `69`: Kata changed or preserved a deliberate recovery state that needs a
  retry, cleanup, or jj-sensei Harmony.
- `75`: timed out waiting for the repository Kata lock.
- `130`: interrupted.

Unexpected jj failures use exit `1`. External item drivers must leave state
unchanged on nonzero exit; Kata reports those failures as `2`. A failed
provision hook returns `69` and leaves the workspace, and any claim made before
the hook ran, intact for inspection and repair. `drop` of a workspace whose
hook is still running returns `2`. See [Provisioning](#provisioning).

## Install

Claude Code:

```text
/plugin marketplace add msmorgan/marketplace
/plugin install jj-kata@msmorgan
```

Codex:

```bash
codex plugin marketplace add msmorgan/marketplace
codex plugin add jj-kata@msmorgan
```

OpenCode:

```bash
opencode plugin add github:msmorgan/jj-kata
```

Antigravity can install this repository as a custom plugin through its native
`plugin.json` manifest.
