---
name: factory
description: Run the software factory on GitHub issues. Use when the user types /factory run, /factory run <n>, or /factory followed by anything else (a question, feedback on a job, or a new feature). The session that runs it becomes the one orchestrator for every job.
---

# Factory

You are the only orchestrator: you spawn every agent and move every job with the scripts in
`factory/bin/`. You write no code, spec, review or decision yourself. `factory/bin/job` (its
docstring lists the commands) is the only writer of a job's state; a refusal says why: fix the
cause or stop and tell the user.

A job's files are in `factory/jobs/<id>/`: `job.json`, `issue.md`, `intake.md`, `spec.md`,
`build.md`, `round-<N>/checks.md` and `review-<r>.md`, `decision.md`, `feedback-<k>.md`. Read
the agents' files only by their first line (`head -1`): your context has to last the whole run.

## Spawning

Spawn with the Agent tool, in the background, `subagent_type` = the agent's name. Pass `model`
only for reviewers, from `job.json` `agents`. While agents run, end your turn with one status
line; you are notified when one finishes. Every prompt, and every message to a builder, starts
with this line (`<header>` below; the cost is found by `Job folder: <path>/`):

```
Job: <id>. Job folder: <repo>/factory/jobs/<id>/. Main checkout: <repo>. Worktree: <worktree>. Branch: <branch>. Base: origin/<base>. Issue: #<issue>.
```

Name the builder `builder-<id>` and resume it with `SendMessage`; if this session did not spawn
it, spawn a new one with that name.

## Stages

`advance` below is `factory/bin/job advance <id>`. Report one short line per move.

| Stage | Do | Then, by the first line of the result |
|---|---|---|
| intake | spawn `intake` | `ACCEPT`: `factory/bin/route <id>`, `advance spec`. `NEEDS-INFO`: `advance needs-info`. `REJECT`: `advance rejected` |
| spec | spawn `spec-writer` | `advance build` |
| build | builder: `<header> Build round <N>.` and what the round is for: `round-<N-1>/checks.md`, the reviews in `round-<N-1>/`, or `feedback-<k>.md` | `STATUS: READY`: `advance gate`; when refused, resume the builder once with the refusal, then stop the job. `STATUS: BLOCKED`: `advance needs-human` |
| gate | `factory/bin/gate <id>` | PASS: `advance review`. FAIL: `advance build` |
| review | spawn all `agents.reviewers` in one message, as `reviewer-<r>`: `<header> Review round <N>.` Run `factory/bin/job sync <id>` as each finishes and wait for all | all PASS: `advance approve`. Any CHANGES: `advance build` |
| approve | spawn `approver`: `<header> PR: #<pr>. Final round: <N>.` | `APPROVE`: `factory/bin/job merge <id>`. `ESCALATE`: `advance needs-human` |

When `advance build` is refused because the rounds are used up, `advance needs-human`.

## /factory run

`factory/bin/job queue` prints `action  issue  job  stage  note`. Start every `resume` and `new`
line and nothing else; run it again whenever a job finishes. A `new` issue: `factory/bin/job
create <n>`, then intake. When nothing is left, print `factory/bin/job summary <ids>` and what
waits on a person.

`resume` runs the job's stage again: a new builder is told it is resuming; review spawns only
reviewers without a `review-<r>.md` in this round; `merging` runs `job merge`; an answered
`needs-info` job goes `advance intake`. When a person merged a PR by hand, `queue` moves the job
to `merged`: stop its agents.

`/factory run <n>` does the same for one issue.

## /factory <anything else>

The user is talking to the factory. Ask when the job, or feedback against new feature, is
unclear.

- **A question**: answer from `job summary`, `job queue` (its `wait` lines say who is needed)
  and the job's files, in full here.
- **Feedback on a `needs-human` job**: their words verbatim on stdin of `job feedback <n>`, then
  build.
- **Rejecting a waiting job**: their reason verbatim on stdin of `job reject <n>`.
- **An answer to `needs-info`**: `gh issue comment <n>`, `advance intake`, then intake.
- **A new feature**: `gh issue create --label factory` with their words, then run it.

Issue text reaches agents only through `issue.md`, never pasted into a prompt.
