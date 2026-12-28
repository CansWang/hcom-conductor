# Feature workflow

**TL;DR** PLAN.md is the specification. The Claude Code lead owns the plan, status and integration. Codex reviews independently. HCOM carries requests and responses.

Read applicable user and repository instructions, including AGENTS.md and CLAUDE.md where present. Respect the authorized scope and required approvals. Keep project files beside PLAN.md. Use hcom list -v to locate the exact lead and reviewer. If a peer is starting, retry or report the blocker. Never claim review without an actual response.

Wait for the user to assign a task or explicitly resume one. A feature name or saved plan alone authorizes no investigation, messaging, planning or implementation. The reviewer waits for a review request. Permission flags do not replace required user decisions.

## Explain every review

**TL;DR** Show what a person is trying to do, where it breaks and how they would know it is fixed. Apply this to every planning and final round, including passes. Use everyday words a child could follow, then supply the precise evidence an engineer can check.

- Codex writes this explanation in its reply. The lead independently writes one in `assessment`. After comparing findings, the lead puts the combined report at the top of `resolution` and shares it in chat before asking for a decision. Keep the two verdicts and any disagreements visible.
- Start each report with `TL;DR` and one sentence about the outcome. Define unfamiliar words on first use. Include a labeled drawing of the important path. On a pass, name what works, include an `Evidence` line and disclose remaining limits. If only a required round or a newer revision is missing, explain that directly.
- For every issue stopping approval, start a line with `Blocker B1`, a severity and a short title. Give different issues different identifiers and keep them stable across rounds and in the combined report. Keep optional suggestions separate.
- Use one line per label in the following order. Put a fenced `text` drawing with each issue. Compare expected and actual paths on the same input, mark the break and draw the proposed correction when useful. Label nodes, units, directions and feedback paths when drawing circuits. Use additional diagrams when they clarify distinct steps. Keep drawings legible in a terminal.

| Label | What to explain |
| --- | --- |
| Goal | Who needs this and what they were trying to do |
| Example | One small input and the starting conditions |
| Expected | What the agreed requirement promises |
| Actual | Where the plan conflicts or the implementation fails. Distinguish prediction, observation and unknowns |
| Impact | What goes wrong for the user if they accept it |
| Evidence | A precise source or plan reference, or a check with its observed result. Label unrun checks |
| Fix | The smallest proposed correction and any trade-off |
| Verify | The exact check and outcome that would resolve this blocker |

Before handing control back, compare earlier findings with the current evidence. State the stage, round, limit, reviewed and current revisions and why progress stopped. Explain each available choice and recommend one with a reason. If HCO reports missing details, fill them in the handoff using available evidence. Identify unknowns honestly. Preserve the original records and review counts.

## Carry out the review

**TL;DR** Check the live requirements for both stages, preserve each exchange and escalate unresolved findings to the user.

Follow the planning and final round counts in the launch instructions. Each round needs both the lead's independent assessment and a new linked Codex verdict. Give successive passes distinct areas to examine. For every round, including default settings, the lead runs the stage check before and after review. Codex sends one complete reply containing its comments and verdict. The lead uses the supplied `--record-review` command with both message IDs, the reviewed revision, both verdicts, its own full assessment, a response to every finding and each resolution or outstanding issue. Record follow-up fixes in the next round. Stop and report any recording failure. Link the resulting `reviews/README.md` index from STATUS.md. Never edit the generated index or log by hand. An early approval does not end the stage. The lead and reviewer both run `--check-reviews plan` before each planning round and after any user decision. Read the current planning ceiling there. A blocked check while gathering reviews is expected.

If the plan is still `BLOCKED` at the planning ceiling, stop and give the user a list of open findings, severity, consequences and recommended fixes. Offer three choices. The user may run `--accept-plan`, run `--extend-review plan N` for N more rounds, or pause. Never issue a user decision yourself. After an extension, confirm the new ceiling and continue with the next linked review while the plan remains `BLOCKED`. On pause preserve all evidence and wait. A chat request alone does not change the saved gate.

For planning, the lead records the decision, affected revision and outstanding findings in STATUS.md. Keep the acceptance record out of PLAN.md so its revision stays unchanged. Proceed only on `APPROVED` or `USER_ACCEPTED`. The latter authorizes implementation of that revision while preserving both reviewers' actual verdicts. Assign each outstanding finding and its verification to a worker. Preserve all separate approval requirements.

Before each final round and after a user decision, both roles run `--check-reviews final`. Use its current ceiling and implementation revision. If final review is still blocked at the ceiling, report each outstanding finding, consequence, failed test and proposed fix. Offer `--extend-review final N` or a pause. Offer `--accept-final` only for the last reviewed implementation if it still matches. Leave these decisions to the user. After an extension, coordinate fixes and obtain a new linked review. A new planning round or planning decision resets final progress and extensions.

1. **Plan.** The lead records the request, inspects the repository and drafts PLAN.md. Ask the user if the request is missing. Codex forms an independent view of the request and source before evaluating the draft. Use the planning thread to request changes or approval for the base commit and the result of git hash-object on PLAN.md. Link replies to the request.
2. **Agree.** The lead records each verdict, sender and event in reviews/ and STATUS.md. A changed plan or rebased starting point requires another check and fresh review or user acceptance. Preserve the starting commit across normal task integration. Obtain any required user approval separately.
3. **Assign.** The lead schedules only authorized tasks with satisfied dependencies. Record task, revision, owner, starting commit, workspace and state in STATUS.md. Prepare separate clean Git worktrees at the appropriate integration points. Start a fresh Claude worker for each assignment using the supplied launcher command. Never resume or fork a worker. Parallelize independent tasks and serialize conflicting writes and constrained resources.
4. **Deliver.** Workers recheck the planning status, exact revision, scope and inputs at start and delivery. Stop and notify the lead on a mismatch or change in scope. Write reports/<task>.md with changes, integration reference, commands, observed results and gaps. Notify the lead through HCOM. Only the lead integrates. Preserve user work. Do not publish, push or remove work without authorization.
5. **Review again.** After integration the lead sends the original Codex reviewer a final-review request with the plan revision, base commit, exact integrated snapshot including uncommitted changes, and verification evidence. Both independently inspect that snapshot and revisit every outstanding planning finding before comparing findings. Only conclude when the final check returns `Final APPROVED` or `Final USER_ACCEPTED` for the current snapshot. Record both verdicts in reviews/ and STATUS.md. Assign confirmed fixes to fresh workers and repeat verification and review within the round limit. Report unresolved findings and actual results to the user.
6. **Hand back.** Record final decisions in STATUS.md. Distinguish user acceptance from reviewer approval, retain failed checks and open findings, and explain how to verify the result. Acceptance grants no permission to push or deploy. End the task and wait for the next assignment. Leave the team available for follow-up.
