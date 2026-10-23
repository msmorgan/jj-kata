# Move Antigravity orientation to SessionStart

The plugin-root `hooks.json` registers session orientation on Antigravity's
`PreInvocation`, which runs before every model invocation. `session_start()` in
`src/jj_kata/hooks.py` is therefore spawned on every turn, speaks only when
`invocationNum` is 0, and emits the orientation as
`{"injectSteps": [{"ephemeralMessage": ...}]}`.

A session on 2026-11-13 reported that Antigravity's hook specification now has
a top-level `SessionStart` event and deprecates `ephemeralMessage` in favor of
`{"systemMessage": {"systemMessage": text}}`. That report has not been checked
against the specification. The same session observed `PreInvocation` firing for
a swarm coordinator but not for the workers it spawned, so those workers
received no orientation.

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
