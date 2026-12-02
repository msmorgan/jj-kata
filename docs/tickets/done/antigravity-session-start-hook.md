# Move Antigravity orientation to SessionStart

The plugin-root `hooks.json` registers session orientation on Antigravity's
`PreInvocation`, which runs before every model invocation. `session_start()` in
`src/jj_kata/hooks.py` is therefore spawned on every turn, speaks only when
`invocationNum` is 0, and emits the orientation as
`{"injectSteps": [{"ephemeralMessage": ...}]}`.

A session on 2026-11-13 reported that Antigravity's hook specification now has
a top-level `SessionStart` event and deprecates `ephemeralMessage` in favor of
`{"systemMessage": {"systemMessage": text}}`. That report had not been checked
against the specification when this ticket was filed. The same session observed
`PreInvocation` firing for a swarm coordinator but not for the workers it
spawned, so those workers received no orientation.

Acceptance criteria:

- Check both reported changes against Antigravity's current hook reference and
  link that reference from `README.md`. Where the report is wrong, record what
  the reference says in this ticket and drop the matching criterion below.
- Orientation registers on `SessionStart` and no longer runs on later
  invocations.
- Orientation is emitted as `systemMessage`.
- `session_start()` still answers a `PreInvocation` payload correctly if any
  supported Antigravity version predates `SessionStart`.
- Establish by running a swarm whether `SessionStart` reaches swarm workers and
  subagents where `PreInvocation` did not, and record the answer in the hosts
  section of `README.md`. `feature-worker-scope-and-closure` relies on that
  answer for its rule about briefing workers.
- `tests/test_session_start_hook.py` covers the payload each host receives.

## Outcome (2026-12-01)

Checked and run against `agy` 1.5.21. Of the six criteria, five are met and
the fifth, on swarm workers and subagents, is partly met. In the order above:

- Reference check: met. Both reported changes are true, so no criterion was
  dropped. The public reference at https://antigravity.google/docs/hooks and
  the copy embedded in the 1.5.21 binary list `SessionStart` ("Fires once when
  a new conversation session starts, before the first model invocation"), give
  its output as `{"injectSteps": [{"systemMessage": {"systemMessage": text}}]}`,
  and mark `ephemeralMessage` deprecated in favor of `systemMessage`. The
  session-orientation section of `README.md` links the reference.
- `SessionStart` registration: met. The plugin-root `hooks.json` registers the
  hook on `SessionStart` alone, and `agy plugin validate` accepts that without
  a warning. The old registration was worse than this ticket assumed:
  `invocationNum` restarts at 0 on every turn, so the hook repeated the
  orientation at the start of each turn, not once per conversation.
- `systemMessage`: met, for both events the hook answers.
- `PreInvocation` payload: met as worded. `session_start()` answers one with
  the orientation when `invocationNum` is 0 and with `{}` otherwise. That does
  not orient a CLI older than `SessionStart` through the plugin: the manifest
  registers that event alone, and such a CLI is expected to ignore the key, as
  the 1.5.21 validator reports for an event it does not know. Registering both
  events was declined, because the hook would then have to de-duplicate a
  conversation's first turn. Neither the reference nor `agy changelog` says
  which release introduced `SessionStart` or `systemMessage`, and Kata
  documents no minimum Antigravity version, so whether a supported version
  predates either is not known.
- Swarm workers and subagents: partly met. Three headless runs, two swarms
  with workers on `inherit` and one ordinary subagent, had jj-kata 0.13.4
  installed, which still registered `PreInvocation`. Its hook reached the main
  conversation and the ordinary subagent and did not run in swarm worker
  conversations. Hooks from the repository's own `.agents/hooks.json` ran in
  all three, `SessionStart` once in each. The hosts section of `README.md`
  records the runs. Plugin-level `SessionStart` was not observed, because that
  needs a release carrying this change installed in Antigravity. The answer for
  it is an inference from the plugin's `PreInvocation` hook: expected in the
  main conversation and ordinary subagents, not in swarm workers. The ticket
  `antigravity-plugin-session-start-check` covers the direct check.
- Tests: met. `tests/test_session_start_hook.py` builds the payloads of Claude
  Code, Codex, and the OpenCode shim, and Antigravity's `SessionStart` and
  `PreInvocation` payloads with and without the fields agy 1.5.4 added.

The rule in `feature-worker-scope-and-closure` that a coordinator briefs every
worker does not wait on the direct check. A swarm worker on `inherit` reports
the coordinator's directory as its `cwd` and `workspacePaths`, so an
orientation that reached it would describe `default`. A workspace-level hook,
which would reach swarm workers, was considered and declined on 2026-12-01:
orienting and protecting them stays with the coordinator's brief.
