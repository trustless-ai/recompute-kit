# Contributing

See the org-wide [Contributing Guide](https://github.com/trustless-ai/.github/blob/main/CONTRIBUTING.md) — it applies to every repo in `trustless-ai`, including this one: the membrane rule (every repo ships a `recompute`/`verify` step, documented near the top of its README), the repo-category split, and the reference-impl conventions.

The rest of this file is how review and credit work in this repo. None of it is new. It writes down what reviews here have done since the start.

## Send changes as a pull request

Send every change, including a correction to someone else's open PR, as a pull request. When you're fixing an open PR, target its branch (a PR from your fork is fine). The author can then review and merge your commit, and it lands under your name.

A compare link or a branch on your fork is useful as evidence, but someone else then has to rebuild the change by hand to land it. Your authorship is lost along the way, and the rebuilt version can drift from what you reviewed.

## Reproduce before you approve

- **Start from a fresh clone at the exact head you're reviewing,** and name that head in your review. An approval of `abc1234` says nothing about the commit after it.
- **Read the diff before you run it.**
- **Say what you ran and what you didn't.** "check.py 14/14, self-check 15/15, full CI not run" is a review. "LGTM" is not.
- **A check counts only if it can fail.** For a new control, show the red: a mutant it kills, or the old code failing the new vector.
- **Scope your approval.** "APPROVE_SCOPED for X at `abc1234`" is a complete review. Anything outside that scope is still open.

## Merging

- Nothing merges to `main` while a reviewer who reproduced the change has an open objection on it.
- "Production HOLD" means no merge, whatever CI says, until the reviewer who placed it lifts it.
- Stacked PRs merge bottom-up, and a base that has fallen behind `main` gets a merge commit, not a force push. Rewriting a branch that others have reviewed throws away the heads their approvals name.

## Credit

- **Credit goes in the commit, next to the fix.** Name the finding and its finder in the commit message, e.g. `(Finding and candidate rule: Name, @handle, PR #99 follow-up.)`. Put the same reference in a code comment where the guard lives, e.g. `(handle, #99 review, 2026-12-04)`. The person who removes the guard later then sees why it is there.
- **Credit the finding, not only the patch.** A review that finds a bug and leaves the fix to someone else is still credited for the finding.
- **Don't relabel history.** Evidence already published (artifacts, digests, review reports) stays as it was. A change that alters what earlier evidence means says so, and states how to read the earlier evidence.
- [CONTRIBUTORS.md](./CONTRIBUTORS.md) lists who has contributed and how. Anyone can add themselves or correct an entry by PR.
