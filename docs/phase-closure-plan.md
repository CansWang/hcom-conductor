# Phase closure and deferred proposals

**TL;DR** A finished phase stays finished. The lead records your answers in `PROPOSALS.md`. Select one proposal explicitly to prepare a new planning task with independent reviews. These controls apply to new HCO features and saved features that you explicitly adopt.

## What the engineer sees

**TL;DR** You can leave after the handoff. Answering questions is optional.

```text
  Final review for the current revision
       |                           |
       | blocked                   | approved or explicitly accepted
       v                           v
  Fix or escalate             CLOSING
  within current scope        Settle jobs, reports and messages
                                   |
                                   v
                              CLOSED · waiting for user
                                   |
             +---------------------+--------------------+
             |                     |                    |
       Ask about P1          Answer a question     Start P1 explicitly
       Read saved notes      Save answer in P1     Create linked feature
             |                     |                    |
             +---- stay CLOSED ----+               New planning review
```

**Example.** A table generator passes its agreed tests. The lead asks whether a future simulator template should cover both transistor types. You reply “Yes, include both.” The lead saves the answer and responds “Saved under P1. Phase 1 remains closed.” Asking about P1 retrieves its saved evidence. Both exchanges leave the old plan and review log intact.

```bash
hco demo --phase-status                      # Read status and pending obligations
hco demo --proposals                         # Read all proposals, including answers
hco demo --proposals P1                      # Inspect one proposal
hco demo --start-proposal P1 --as demo-p2    # Prepare a separate feature
hco demo-p2                                  # Launch it, then ask for planning
```

Use the start command in your own interactive terminal. Check the proposed scope, name and revision. Press Enter once or Ctrl+C to cancel. The command prepares files only. A repeated start for the same name returns the existing link. If interrupted, retry with the same name. P1's answers at selection time go into the new plan. Later answers stay on the parent. Review history, approvals and other proposals stay there too. The child uses managed coordination and normal launch settings, including any applicable checkout profile.

To consult several older features without selecting a proposal, use [`hco next -P first -P second`](../README.md#bring-in-history-from-earlier-features). The new lead gets a read-only briefing task. The snapshot includes older records even if a predecessor predates phase tracking.

## Completing a handoff

**TL;DR** Final clearance blocks new work immediately. The lead finishes recording evidence and runs `--close-phase` to move from CLOSING to CLOSED.

1. The [launcher](../hcom-project) checks both stages with `ReviewState.status` after recording a final round or a human acceptance. Early approval below the required count leaves the team ACTIVE. Final acceptance stays `USER_ACCEPTED` with the original findings.
2. The lead finishes any in-flight analysis, records all jobs and collects reports before workers exit. Reviewers finish their inbox deliveries. While CLOSING, a worker can send `kind=evidence` to the lead or attach a report with `include_report`. The lead can claim incoming results and linked verdicts. Queued assignments remain saved for reconciliation. See [managed inbox](../templates/PROTOCOL.md#managed-inbox).
3. The verified lead runs `--phase-status` and uses the **current version and full final revision** in the handoff. Record every required check. Each FAIL or MISSING entry needs a `disposition` citing the actual user decision. If unresolved, wait and ask. For an alert, supply `alert_disposition` explaining its resolution. Never classify a material failure as optional.
4. HCO checks for zero workers, unrecorded jobs, pending panel work, unread or held messages, unfinished deliveries, history gaps and changes to the reviewed snapshot. Resolve any issues and retry. The lead verifies CLOSED before announcing completion.
5. After restart or compaction, read the phase before following any old task list. During closure, checkpoint recovery does not suggest another assignment. After closure, answer from saved records and wait. `--stop` ends processes independently. Closing never pushes, deploys or stops the team.

The following are **illustrative inputs for the lead**, one JSON object on standard input per command. Replace all example values. The version advances with each change. Use a stable, unique source reference for each original event so a retry cannot duplicate an answer.

`hco demo --record-proposal` creates a deferred item.

```json
{"version":2,"source":"final-4-note-1","title":"Support a second simulator","owner":"lead","priority":"medium","question":"Which transistor types?","recommendation":"Cover both","tradeoffs":"Two fixtures to maintain","verify":"Compare both outputs against reference tables"}
```

`hco demo --record-proposal` with an existing identifier appends a reply. Ask for clarification if several questions could match. For a credible safety concern, add `"alert":true` and immediately tell the user. Alerts stay visible in the proposal index and phase summary.

```json
{"version":3,"id":"P1","source":"user-turn-52","answer":"Include both transistor types."}
```

`hco demo --close-phase` records the handoff using the revision printed by `--phase-status`.

```json
{"version":4,"revision":"FULL_FINAL_REVISION","summary":"Table generation verified","checks":[{"name":"Reference comparison","status":"PASS"}],"evidence":"reports/A.md","risks":"Other simulators untested","verify":"Run the reference comparison","settled":true}
```

## Recovery and saved features

**TL;DR** Preview saved work first. Adoption is an explicit operator action on a stopped feature. Reconnecting to an old team keeps its current behavior.

| Situation | Action |
| --- | --- |
| Existing team | Run `hco demo --phase-status`. Inspect the saved plan, status, follow-up drafts and any detached jobs. Resolve outstanding work and conflicting local instructions. Save progress and [stop cleanly](../README.md#stop-a-team). |
| Stopped feature without tracking | Run `hco demo --adopt-phase`. Confirm the displayed target. A currently cleared target enters CLOSING for an explicit handoff. Other work enters ACTIVE. Neither case assigns a new task. |
| Old messages discovered | Inspect `--inbox list`. Reconcile historical outcomes with evidence on a running managed team before retrying. A [legacy-to-managed migration](../README.md#managed-coordination) can import additional messages. A message from the previous team grants no new authority. |
| Pending handoff after restart | Use the same review requirements. Ask the lead to finish the handoff. If the original scope needs correction, run `hco demo --resume-phase "reason"` in your terminal. Review counts and prior evidence remain. A new final exchange or acceptance must clear the gate again. |
| Investigation with no review history, configured counts or panel | An operator can use `hco demo --end-unreviewed "reason"`. The result says UNREVIEWED and cannot satisfy the review checks. |
| Checkout changes after closure | `--phase-status` identifies historical evidence. Keep the original closed and select a linked proposal for further work. |
| Missing generated view | Reopen the feature to rebuild the view. Preserve custom text outside the handoff markers in `STATUS.md`. HCO refuses to overwrite unrelated `PROPOSALS.md` content. |

## Implementation and limits

**TL;DR** HCO controls its own commands. It relies on agents for truthful reports, unregistered shell jobs and actions outside HCO.

[Phase storage](../hco_phase.py) uses a private, versioned `.hcom-local/<feature>/phase.json`. It holds the closure snapshot, proposal history and promotion receipts. The readable views are `PROPOSALS.md` and a marked block in `STATUS.md`. The existing review log, decisions and plan retain their formats. The [scope-based review backlog](review-convergence-plan.md) remains a separate proposal.

The launcher takes locks in checkout, feature, context and inbox order when needed. It records the closing barrier before committing the clearing review or decision. If interrupted between writes the mismatch pauses closure. Verify the log before resuming a correction. Promotion reserves the name and publishes a complete child directory by rename. The [inbox](../hco_inbox.py), [panel](../hco_panel.py) and [context monitor](../hco_context.py) check phase state before dispatch, opening a review or suggesting resumed work.

Agents can still use a shell or direct HCOM messages. The operator prompt and lead identity checks are workflow controls within a trusted local account. HCO cannot authenticate a quoted user decision, discover every background process or prevent external edits. A managed inbox receipt proves storage only. Inspect and reconcile any held work.

[Phase tests](../tests/test_phase.py) use disposable repositories, private tmux sessions and simulated clients. Additional checks cover [launcher decisions](../tests/test_launcher.py), [inbox delivery](../tests/test_inbox.py), [panel review](../tests/test_panel.py) and [context recovery](../tests/test_context.py).
