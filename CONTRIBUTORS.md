# Contributors

recompute-kit is built as much by the people who broke it as by the people who wrote it. Most of what is solid here exists because someone reproduced a claim, found where it didn't hold, and the fix landed with their name on it.

This list is a map, not the record. Per-finding credit lives next to each fix: in commit messages, and in code comments of the form `(handle, PR, date)`. To add yourself or correct an entry, open a PR (see [CONTRIBUTING.md](./CONTRIBUTING.md)). Names are in alphabetical order by GitHub handle.

| Contributor | Examples (see the PRs and commits for the full picture) |
|---|---|
| **Federico Blanco**, invinoveritas ([@babyblueviper1](https://github.com/babyblueviper1)) | The runner's reporter / self-grading contract and pin enforcement (#53, #54, #57); declared runtime dependencies as preconditions (#69); dated live exclusions (#55, #98); the `pq-key-binding-v1` cutoff grading (#60); review findings across #89, #99 and #100, including the `mutation_sha256` serialization and the whole-token prefix rule. |
| **Joseph Angel Lerma** ([@chugarchugarr](https://github.com/chugarchugarr)) | The pinned four-PR review of #17, #70, #81 and #89 (`chugarchugarr/recompute-kit@e95137a`) and its follow-up: kill attribution, metadata-preserving observation, the PINNED substitution control and the whole-line kill token, addressed in #99 and #100 (both still open). |
| **Pavlo Tvardovskyi** ([@pipavlo82](https://github.com/pipavlo82)) | `encode-json-utf8-lf.v0`, the permission-consumption and event-time boundary suites (#21, #45 to #47); runner-failure and ungradable-case classification (#22, #83); empty-corpus refusals (#65, #67); `pq-recovery-classes.v0` (#4); independent replays and published evidence for many reviews, including the historical digest identities behind #99. |
| **Raul Jäger**, ThoughtProof ([@ThoughtProof](https://github.com/ThoughtProof)) | The `eas/precedence` recipe (#1); `recompute-step` precedence validation (#96, #97). |
| **Tiago Merlini** ([@TMerlini](https://github.com/TMerlini)) and **Echo** ([@Echo-Merlini](https://github.com/Echo-Merlini)) | Maintainers. The profile-commitment loop suites (#40 to #42), the `tools/` test discipline (#77, #78, #84), `recompute-sp1-proof` (#93, #94), the `recompute_repo` allowlist (#88), the fixes in #90 and #92, and the open fixes in #99 and #100. |
| **Faisal Firdani** ([@zexoverz](https://github.com/zexoverz)) | The kill relation and execution freshness in `mutation-survival` (the #17 review, #71); a gate's own exit 2 is unverifiable (#44); the `pq-key-binding-v1` rotation and boundary pins (#64); the `dex-calldata-v0` hermetic gate (#15); review findings on #81, #89, #99 and #100, including the empty-`find` and `--dir` confinement cases in `mutation-survival`. |

Reviewers whose work landed in others' PRs are listed with what they found, even when they have no merged PR of their own.
