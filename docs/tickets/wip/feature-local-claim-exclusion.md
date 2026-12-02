# Refuse a claim on an item another live workspace owns

Under feature-local visibility, the default, nothing stops two workspaces from
claiming the same item. `claim` asks the driver to move the item in the new
workspace's own tree, which forks from `default@-` and still shows the item
unclaimed. Two differently named workspaces can therefore both claim it. Each
does its work, the first integrates, and the second is refused only at its own
`integrate` (exit 2, `item destination already exists`). Reproduced on
2026-12-01 with `kata claim contended --name alpha` followed by
`kata claim contended --name beta`.

Shared visibility refuses the second claim (`already in WIP`) because the first
claim is on the default line. `test_parallel_claims_have_one_clean_winner`
passes under feature-local visibility only because both claims default to the
same workspace name.

The board has the same blind spot. Run from `default`, `kata kanban ready` and
`kata kanban board` read the default tree, so they list a feature-locally
claimed item as unclaimed. Only `kata kanban wip` shows the claim.

Acceptance criteria:

- `claim` refuses with exit 2, naming the owning workspace, when a requested
  item is already owned by another live workspace. This holds for a new
  workspace, for `--into`, and for a claim made inside a feature workspace, and
  the refusal comes before Kata creates a workspace or changes a file.
- Ownership comes from each live workspace's visible state through the driver's
  `owned` transition, so external item drivers are covered and Kata still keeps
  no claim ledger.
- `claim --or-start` treats such an item as unavailable, as it does under
  shared visibility.
- In a Kata repository, `kata kanban ready` and `kata kanban blocked` omit an
  item a live workspace owns, so they agree with `claim` about what is
  claimable. On a bare board selected with `--root` they behave as they do
  today.
- Decide whether `kata kanban board` shows live feature-local claims or stays a
  plain listing of the current tree, and say which in `skills/kanban/SKILL.md`.
- Tests cover two differently named workspaces contending for one item under
  feature-local visibility, sequentially and in parallel, leaving one owner and
  no partial state for the loser.
