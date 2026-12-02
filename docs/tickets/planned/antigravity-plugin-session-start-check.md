---
needs: [antigravity-session-start-hook]
---

# Confirm plugin-level SessionStart delivery under Antigravity

`antigravity-session-start-hook` moves jj-kata's Antigravity orientation from
`PreInvocation` to `SessionStart`. Three headless runs on 2026-12-01, with
`agy` 1.5.21, established which spawned conversations hooks reach, but only for
workspace-level hooks and for the `PreInvocation` hooks of plugins that were
already installed:

| Conversation             | Plugin `PreInvocation` | Workspace `SessionStart` | Workspace `PreInvocation` |
| :----------------------- | :--------------------- | :----------------------- | :------------------------ |
| Main / swarm coordinator | yes, again every turn  | yes, once                | yes                       |
| Ordinary subagent        | yes                    | yes, once                | yes                       |
| Swarm worker (`inherit`) | no                     | yes, once                | yes                       |

Plugin-level `SessionStart` was not observed. That needs the migrated plugin
installed in Antigravity, and the session that ran the tests could not install
plugins. By analogy with plugin `PreInvocation`, the expectation is that it
reaches the main conversation and ordinary subagents once each and does not
reach swarm workers.

This ticket is for a person to run under Antigravity.

Acceptance criteria:

- Install the jj-kata release that contains `antigravity-session-start-hook`
  into Antigravity, and confirm the version with `agy plugin list`.
- In a Kata repository, hold a conversation of at least two turns. Its
  transcript carries the orientation once, as a system message injected by a
  `SessionStart` hook, and not again on the second turn.
- Invoke one ordinary subagent and establish from its transcript whether it
  received the orientation.
- Run a swarm with two workers on `workspace: "inherit"` and establish from each
  worker's transcript whether it received the orientation.
- Record the three answers in the hosts section of `README.md`, with the `agy`
  version and the date, replacing the statement that plugin-level
  `SessionStart` delivery was not observed.

How the 2026-12-01 runs were made:

- A swarm runs headlessly from the repository with
  `agy -p '/swarm ...' --model MODEL --output-format json --print-timeout 600s`.
  The JSON result carries the coordinator's `conversation_id`.
- The roster is
  `~/.gemini/antigravity-cli/brain/<coordinator>/.system_generated/swarm/members.json`.
  It maps each member's role to its conversation.
- Each transcript is
  `~/.gemini/antigravity-cli/brain/<conversation>/.system_generated/logs/transcript.jsonl`.
  Hook output appears in `SYSTEM_MESSAGE` records that begin "The following
  system message was injected by a SessionStart hook".
- Asking a worker whether it sees the orientation is a useful prompt but weak
  evidence: the brief itself contains the words. Read the transcript.
