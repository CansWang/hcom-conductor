# HCO design critique and open weaknesses

**TL;DR** Keep the Claude lead, independent Codex reviewer and fresh workers. Before relying on unattended runs, make HCO verify who approved what, where workers start and whether a team can resume safely. Five findings were reproduced. All remain open as of the December 28, 2026 review.

HCO (HCOM Conductor) launches and coordinates agents. HCOM carries their messages. A worktree is a separate Git checkout for one worker. Compaction summarizes an agent's conversation to free space. A checkpoint records what the agent should know when it resumes.

This is a design review. The proposed changes and checks below are future work. The [current workflow](../templates/PROTOCOL.md) remains in force.

See the [LUT2SV team retrospective](lut2sv-retrospective.md) for a live example of reviewer replacement, intentional waits and recovery after approval.

## Findings at a glance

**TL;DR** Address incorrect approvals first. P0 means a correctness risk, P1 means a recovery risk and P2 means a further improvement.

| ID | Priority | Reproduced behavior | Consequence |
| --- | --- | --- | --- |
| [W1](#w1-worker-dispatch-before-review) | P0 | A default team started a worker while planning was blocked. | Implementation can begin too early. |
| [W2](#w2-incorrect-reviewer-verdict) | P0 | A recorded approval contradicted the reviewer's reply. | A rejected revision can pass. |
| [W3](#w3-unrelated-worker-history) | P0 | A clean worktree with unrelated history passed dispatch checks. | A worker can build against the wrong code. |
| [W4](#w4-missing-reviewer) | P1 | Reopening a team with no reviewer silently reattached. | A review can wait indefinitely. |
| [W5](#w5-stale-recovery-reply) | P1 | An old recovery reply cleared a newer recovery. | An agent can miss work it needs to reconcile. |

## W1 Worker dispatch before review

**TL;DR** The first worker on a default feature has the weakest protection.

```text
Expected   Plan BLOCKED -> refuse dispatch
Observed   Plan BLOCKED -> no settings or history -> worker started
```

1. On a fresh feature, `--check-reviews plan` reported `Plan BLOCKED`.
2. The [worker launch path](https://github.com/CansWang/hcom-conductor/blob/dc381e156d47dc80aba8d0607935da1c3743e1ea/hcom-project#L1099-L1104) runs that check only when review counts were configured or review records or decisions exist.
3. A direct `--worker` request succeeded. The test observed one worker in use. This demonstrates launcher behavior, independent of whether a lead would choose to request the worker.

**Proposed fix and check** — Run the planning check on every dispatch. Test a fresh default feature and an explicitly configured one. Both should refuse an unreviewed or changed plan and permit an eligible worker after `APPROVED` or `USER_ACCEPTED`. Preserve separate user approvals.

## W2 Incorrect reviewer verdict

**TL;DR** A transcription error by the lead can turn a rejection into an approval. This is the highest-priority finding.

```text
Codex reply     CHANGES  -----------------> saved as evidence
Lead's record   APPROVED -> gate reads it -> Plan APPROVED  [conflict missed]
Desired         compare both records ----> stop and explain the conflict
```

1. A simulated reviewer reply said `CHANGES. Required error handling missing.`
2. The lead's submitted record reported both verdicts as `APPROVED`. [exchange()](https://github.com/CansWang/hcom-conductor/blob/dc381e156d47dc80aba8d0607935da1c3743e1ea/hcom-project#L633-L656) copied the two message texts. It did not verify the sender, reply linkage or agreement with the submitted verdict.
3. [approved()](../hcom-project#L319) used the submitted fields and the planning check passed. Both review stages share this logic.

**Proposed fix and check** — Have each reviewer submit a structured verdict independently. Match the expected sender, feature, stage, revision and original request. Preserve the plain-language explanation, diagrams and original messages. Test mismatched verdicts, wrong senders, unrelated replies and stale revisions at both stages. Explain invalid evidence without spending a valid review round.

## W3 Unrelated worker history

**TL;DR** A clean checkout of the same repository can still contain a completely different project history.

```text
Reviewed history   A --- B --- C  <- approved starting commit
                               \
                                D  <- normal integration can advance
Other history      X --- Y         <- worker launched here, no shared ancestor
```

1. The experiment approved a plan, then prepared a clean worker branch with no shared ancestor with the reviewed branch.
2. [ReviewState.status()](../hcom-project#L401) checks commit ancestry for user acceptance. Ordinary joint approval returns earlier based on the plan revision and verdicts.
3. The worker launched even though its starting code had no connection to the reviewed history.

**Proposed fix and check** — Record the reviewed starting commit for both approval paths. Check the lead checkout and worker worktree against it. Allow normal descendants, reject unrelated histories and require a fresh decision when the reviewed base is lost. Cover legacy records with no saved base explicitly.

## W4 Missing reviewer

**TL;DR** A live tmux session proves that the terminal session exists. It says little about who can still answer a review request.

```text
Before   dashboard + lead + reviewer + worker
After    dashboard + lead + [missing] + worker -> reattach succeeded
Desired  identify missing role -> preserve work -> restore independent review
```

1. The experiment closed the simulated reviewer window and reopened the feature.
2. The [launcher](https://github.com/CansWang/hcom-conductor/blob/dc381e156d47dc80aba8d0607935da1c3743e1ea/hcom-project#L1002-L1009) recognized an active session. The window listing omitted the reviewer and gave no explicit warning about the missing role.
3. The lead could keep waiting for a reply that cannot arrive.

**Proposed fix and check** — Report healthy, degraded or stopped team status. Distinguish a missing reviewer from a busy reviewer, a rejection and a pending user decision. Test all four cases. Preserve running workers and evidence. A replacement reviewer should inspect the current revision independently before issuing a verdict.

## W5 Stale recovery reply

**TL;DR** An agent can acknowledge the wrong compaction when two recoveries overlap. This finding concerns the uncommitted context monitor reviewed alongside the launcher.

```text
Time ->  Compaction A -> Compaction B -> delayed reply for A
Expected                                  B remains pending
Observed                                  recovery cleared
```

1. The simulated monitor observed two separate compaction events for the same agent.
2. In `hco_context.py`, `observe()` assigned a recovery identifier. The `recovered` path in `agent_action()` checked only that recovery was pending.
3. An acknowledgment prepared for A cleared B. No compaction command was issued.

**Proposed fix and check** — Expose the current recovery identifier to the agent and require it on acknowledgment. Bind it to the agent session and compaction event. Replay A then B, reject the delayed A reply, accept B once and reject duplicates. Recheck readiness expiry and new activity before any future automated action.

## Design direction

**TL;DR** Give HCO a durable record of what is authorized, what finished and what can happen next. Keep engineering judgment with the agents and risk acceptance with the user.

Proposed workflow, simplified. Both review stages retain independent round limits, explicit acceptance, temporary extensions and pause.

```text
Assignment -> Plan review -> Required permissions -> Workers
                                                        |
Completion <- Final review <- Integration and tests <---+

At either review
  Approved                 -> advance to the next step
  Changes, rounds remain   -> fix and review again
  Blocked at the limit     -> user decides
                               |-- accept eligible revision -> advance
                               |-- extend -> more rounds at this stage
                               +-- pause -> preserve work and wait
```

1. **P1 — Persist workflow and task state.** Record assignments, owners, dependencies, approved revisions, pending work and evidence across restarts. Reconcile them with live agents before retrying an interrupted task. Keep `PLAN.md` authoritative for scope and make progress legible in `STATUS.md`. Never infer approval from a summary.
2. **P1 — Preserve decision boundaries.** Keep `USER_ACCEPTED` distinct from joint approval, retain failed tests and open findings, and require separate permission for publication. Agents share a trusted local account. A typed confirmation cannot authenticate the human behind it. Review formatting checks remain advisory. A complete template cannot establish technical accuracy.
3. **P2 — Improve context monitoring.** Keep the lightweight monitor and adjustable feature threshold. Evaluate preparation at 65% for leads, 70% for reviewers and 80% for workers. These are untested proposals. The current setting applies to the whole feature. Measure missed checkpoints, duplicate requests and recovery errors first.
4. **P2 — Improve scheduling and visibility.** Worker slots count sessions. They do not measure memory, tool threads or competing workloads. Consider resource-aware scheduling and one dashboard showing team health, queued work, review counts, blockers and the next permitted action.
5. **Maintenance — Separate responsibilities.** Gradually extract review handling, team lifecycle, worker scheduling and workflow state from the launcher. Keep the context monitor independent. Preserve existing command behavior and saved evidence during migration.

## Context safety and evidence

**TL;DR** A quiet terminal can hide a running test. Keep compaction cooperative until the client can check for new input and start compaction in one protected operation.

```text
High usage -> prepare once -> test running -> defer
                                  |
                               test exits -> analyze -> record evidence
                                                            |
New work or input -> expire readiness <--- save checkpoint and finish turn
```

Jobs are agent-reported. A monitor cannot independently discover every detached process or prove analysis is complete. In the reviewed implementation, `auto` stays in assistance mode with HCOM 0.7.32. Native compaction may still occur mid-task. Avoid unattended terminal input.

The review covered Git revision `dc381e156d47dc80aba8d0607935da1c3743e1ea` plus local context changes. The reviewed launcher and monitor had these SHA-256 file fingerprints.

```text
aa9cc86806306ecf263cb09cfc5393e01f14026c462b7ea93ca1d5f159f089d0  hcom-project
60d64dfcd8de1d7cdade7f1b3c003b955b50994323cfbcc858e75ada75f498e9  hco_context.py
```

All 66 tests in that working tree passed with `python3 -B -m unittest discover -s tests -v`. Separate experiments reproduced W1–W5 using disposable repositories, private tmux sessions, simulated agents and controlled monitor events. They did not exercise live model behavior. The proposed regression checks above remain planned.
