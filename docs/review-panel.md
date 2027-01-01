# How HCO review panels work

**TL;DR** Launch `hco demo --panel` to start a Claude Code implementation lead and three independent reviewers. Gemini Neon chairs the panel. Codex and another Claude Code session review alongside it. They review the plan before work starts and the integrated result before the lead reports completion. Each round gives the lead one joint critique.

HCO is HCOM Conductor, the team launcher. HCOM carries messages. A **chair** organizes the review and sends the result. A **seat** is one reviewer session. A **revision** identifies the exact plan or implementation under review.

[Setup and prerequisites](../README.md#gemini-through-antigravity) · [Launch profiles](../README.md#launch-profiles) · [Agent protocol](../templates/PROTOCOL.md#review-panel)

## Where the panel fits

**TL;DR** The lead owns the work. The panel checks it twice, with implementation between the two stages. A stage may need several rounds.

![Plan review clears the way for workers. The lead integrates their work, then sends the result to the same panel for final review.](review-pipeline.svg)

1. **Planning.** The lead captures your requirements in `PLAN.md`. Reviewers look for ambiguous requirements, risks, missing checks and infeasible steps. The lead makes its own assessment before reading theirs.
2. **Implementation.** After the plan clears review and the necessary approvals are in place, the lead assigns independent tasks to fresh workers. Workers return evidence to the lead. The lead integrates the work and tests the combined result.
3. **Final review.** The lead sends the panel the exact integrated revision, base commit and test evidence. Reviewers revisit outstanding planning issues and inspect the combined changes. The lead checks the same revision independently. Only after the final gate clears can the lead report completion. Publishing and deployment remain separate decisions.

## Who joins and when

**TL;DR** The launcher creates every reviewer at startup. The chair divides investigations among those seats. Reviewers never use worker slots.

| Default role | Session or window | Responsibility |
| --- | --- | --- |
| Implementation lead | Claude Code · `lead` | Own the plan, coordinate workers, integrate changes, answer findings and record the round |
| Review chair | Gemini Neon via Antigravity (`agy`) · `review` | Inspect independently, allocate checks, run its own checks, consolidate findings and send the linked summary |
| Reviewer | Codex · `review-codex` | Identify risks independently, investigate assigned issues and check the critique |
| Reviewer | Claude Code · `review-claude` | Work in a separate conversation from the lead and check the proposed critique against its own findings |
| Implementation worker | Fresh Claude Code · `work-A`, for example | Perform an authorized task in a separate worktree and report to the lead |

The dashboard is a monitoring window. It has no vote. Separate conversations help preserve independent judgment. Processes running under the same operating-system account can still share access to files.

Use one of these alternatives on a fresh feature.

```bash
hco demo --panel                    # agy chairs, with Codex and Claude
hco demo --reviewers codex,agy      # Codex chairs, Gemini reviews
hco demo --reviewers codex,claude   # Codex chairs, no Gemini lookup
hco demo --reviewers agy            # Gemini alone
```

With no saved selection or flags, HCO starts a single Codex reviewer. A [TOML profile](../README.md#launch-profiles) can save reviewers, chair and model. The first seat in an explicit roster chairs. The chair always occupies `review`. A non-chair reviewer uses `review-<client>`. Reconnecting keeps the live roster. For an existing stopped legacy feature, explicitly select `--coordination managed --panel` on a fresh launch.

[Pin models by role](../README.md#pin-models-by-role) with `models.review_agy`, `models.review_codex` and `models.review_claude` in your launch profile. For example, moving Codex into the chair keeps its Codex model and effort. A replacement must use the original selection. Check the launch settings with `hco demo -l`. The implementation lead and workers have separate settings.

If the roster includes Gemini, HCO [checks the latest stable Antigravity CLI release and weekly quota](../README.md#gemini-through-antigravity). With less than 20% left, the default panel keeps three seats. The same rule applies in YOLO mode.

```text
review          Claude Opus 5.5 xhigh  (chair) ──┐
review-codex    Codex                           ├── one confirmed critique → lead
review-claude   Claude Opus 5.6 xhigh  (peer)  ──┘
```

The two Claude sessions have separate identities, drafts and votes. Use the exact window name with `--replace-reviewer` to replace only the missing seat. HCO rechecks that seat's original model and effort before replacement. For independent seats on the same provider use a [named seat card](../README.md#choose-providers-by-role) or repeat a provider in the command-line roster. For example, `--reviewers codex,codex,codex` creates `review`, `review-codex` and `review-codex2`. Each owns a separate draft and confirmation. Named seats allow a different quota substitute for each Gemini reviewer. The diagrams show the standard three-seat case.

## Inside one round

**TL;DR** The lead sends a single request through the managed inbox. Reviewers first think independently, then share tests and challenge conclusions. The chair sends one summary after all seats confirm the report.

```mermaid
sequenceDiagram
    participant L as Claude lead
    participant G as Gemini chair
    participant X as Codex
    participant C as Claude reviewer
    L->>G: One request with stage, revision, scope and evidence
    G->>G: Open the round through HCO
    Note over G,C: HCO notifies all seats and holds drafts until all submit
    par Independent first passes
        G->>G: Assess risks
    and
        X->>X: Assess risks
    and
        C->>C: Assess risks
    end
    Note over G,C: Chair allocates checks to all three, including itself
    X-->>G: Findings, evidence and vote
    C-->>G: Findings, evidence and vote
    G->>G: Add own results and draft joint critique
    Note over G,C: Challenge omissions, preserve dissent and confirm the same report
    G-->>L: One verdict and link to CRITIQUE.md
    L->>L: Answer findings, record once and check the stage
```

The arrows summarize responsibilities. HCO stores the drafts, assignments, results and confirmations in shared panel state. The two reviewers submit their findings through HCO. They do not send competing review replies to the lead.

- **First pass.** Each reviewer studies the same target before seeing peer drafts. The chair then assigns expensive tests once where possible and asks for independent reproduction of critical findings.
- **Critique.** The chair gives the joint recommendation first, including fixes, priorities and trade-offs. The report also records evidence, verification steps, dissent and individual votes. Each reviewer can challenge the draft once. The chair can respond once per challenge. Changing the report resets confirmations.
- **Confirmation.** Each seat confirms the exact report version accurately represents its view. A reviewer may confirm the report while still voting CHANGES. One CHANGES vote, an open blocker or an unanswered challenge keeps the panel verdict at CHANGES. A majority cannot erase it.
- **Handoff.** The chair delivers one linked summary. The lead compares the critique with its own assessment, answers each issue and records the exchange. HCO checks the panel record and derives the panel verdict. An unfinished attempt spends no round.

## What happens after a critique

**TL;DR** A panel vote is one input to the stage decision. The lead's assessment, required rounds, current revision and any explicit user decision also matter.

| Situation | Next action |
| --- | --- |
| Reviewer missing or report unconfirmed | Inspect panel status and recover the pending step. Do not count the attempt as a completed review. |
| Both sides approve but the minimum has not been met | Run the next required round with a distinct focus. |
| Both sides approve the current revision and the minimum is met | After planning, proceed with authorized tasks. After final review, report completion. |
| Either side requests changes and rounds remain | The lead addresses the findings and requests review of the revised target. |
| Still blocked at the ceiling | The user may extend the stage, explicitly accept eligible outstanding risks or pause. User acceptance preserves the original verdicts. |
| Target changes | Check the new revision. A new planning round resets final progress. |

**Example.** A worker adds an exporter. Codex finds that retrying an export overwrites an existing file. The chair asks the Claude reviewer to reproduce it and includes the result in the joint critique. Even if the other two reviewers approve, the panel returns CHANGES. The lead assigns a fix and submits the updated implementation with a file-preservation test. That next review checks the revised code.

## Find the evidence or recover a wait

**TL;DR** Inspect status first. A missed notification, a changed revision and an actual rejection need different responses.

```bash
hco demo -l                    # live roster, review progress and worker slots
hco demo --panel-action status # pending step, owners and waits
hco demo -v agy                # Gemini, if present
hco demo --codex               # Codex, if present
hco demo -v review-claude      # independent Claude in the default panel
hco demo --claude              # implementation lead
hco demo --check-reviews plan
hco demo --check-reviews final
hco demo --reviews             # rebuild the review index from saved evidence
```

Start at `.hcom-local/demo/reviews/README.md`. Each panel report lives at `reviews/panel/<stage>/<request-event>/CRITIQUE.md` under the feature folder. The stage is `plan` or `final`. The request event is the original HCOM message number.

For a lost reviewer, preview [operator-confirmed replacement](../README.md#replace-a-missing-reviewer) using the exact role in `-l`. A missing chair uses `review`, regardless of model. If a reviewer disappears after confirming a draft but before delivery, the new panel starts the same round from a fresh request. Every reviewer examines it independently. The previous critique and confirmations remain historical evidence. A sealed verdict requires reconciliation before replacement.

For a missed notice, use `hco demo --panel-action wake`. If the target or reviewer identity changed, inspect the evidence before using `hco demo --panel-action cancel`. Reconcile remaining inbox work and ask the lead for a fresh request. For a completed, blocked round, follow [planning recovery](../README.md#resolve-a-blocked-plan) or [final review recovery](../README.md#resolve-a-blocked-final-review).

[Panel design notes](review-panel-plan.md) · [Scope-based review proposal](review-convergence-plan.md) · [Back to README](../README.md)
