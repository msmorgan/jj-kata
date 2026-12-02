# Refuse a claim into a workspace for an item default has already moved

`claim ITEM --into NAME`, and `claim ITEM` run inside a feature workspace, ask
the driver to move the item in that workspace's own tree. A workspace that
forked before another feature claimed and completed the item still shows it
unclaimed, so the claim succeeds. `refresh` then exits 0 and leaves the item in
both WIP and done, and the mistake surfaces only at `integrate` (exit 2,
`item destination already exists`). Reproduced on 2026-12-02 against the code
that includes `feature-local-claim-exclusion`.

That ticket closed the case where another live workspace owns the item. Here no
live workspace owns it: the evidence is on the default line, ahead of the
claiming workspace's fork point.

Acceptance criteria:

- `claim ITEM --into NAME` and a claim made inside a feature workspace refuse
  with exit 2, changing nothing, when the default line has completed or
  otherwise moved the item since the workspace forked.
- The refusal says what to do next, such as refreshing the workspace so it sees
  the board as it now stands.
- External item drivers are covered, or the ticket records why they cannot be.
- Tests cover both entries with this sequence: one workspace forks, a second
  claims, integrates and is dropped, then the first claims the same item.
