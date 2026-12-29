# Scope-based review and convergence

**TL;DR — Proposed, pending implementation.** Judge each planning and final review against the agreed first successful run and the existing behavior that must remain safe. Fix material failures now. Keep other improvements in a visible, owned backlog. The number of rounds never turns a failure into a pass.

A **gate** is the decision that allows implementation or completion. A **follow-up** is a real issue whose resolution can wait beyond this gate. HCO currently records APPROVED or CHANGES from each side and separately tracks human acceptance. This proposal adds a visible qualification to approval while preserving those records.

## Define success before the first request

**TL;DR** Give the lead and every reviewer the same short checklist. Keep it stable while the solution changes.

The lead records numbered acceptance criteria in the planned update to [PLAN.template.md](../templates/PLAN.template.md). Include the user goal, supported inputs, observable outputs and tolerances, required checks, preserved interfaces, safety constraints, explicit exclusions and the boundary between a first run and release. Link each requirement to its source. Ask the user only about unresolved choices that materially affect acceptance.

Freeze the agreed checklist separately from the changing plan revision. The first review request includes the checklist and its content fingerprint. Bind each later request, assessment, report and decision to the same scope and the actual reviewed revision. A design correction can change the revision without changing the scope. A material change to the agreed target requires the user's decision. Record the difference, start a fresh planning cycle and invalidate dependent approvals using the existing revision rules. Never narrow scope to clear a blocker. Preserve old evidence, round usage and extensions in history. A scope change must never silently grant more rounds.

## Classify findings by consequence

**TL;DR** Ask whether the issue breaks a promised result or an existing guarantee. Keep severity separate from the timing of the fix.

```text
                 Finding on this revision
                            |
       Wrong result, unsafe action, data loss, or
       broken existing guarantee caused by the change?
              yes -> BLOCK now      no
                                     |
                        Breaks an agreed criterion?
                         yes -> BLOCK now    no
                                              |
                          Additional compatibility or polish
                                              |
                                  Record owned follow-up
```

| Class | Blocks this stage when | Otherwise |
| --- | --- | --- |
| Safety or correctness | The proposed path can silently produce wrong output, damage data or violate a safety constraint | Document disproved risks with evidence |
| Required function | A required input, output or test fails, or the plan cannot deliver it | Record optional capabilities separately |
| Compatibility | A supported existing workflow regresses or a promised interface changes | Defer new integrations, unpromised formats and pre-existing unrelated defects |
| Improvement | A measurable constraint such as an agreed runtime budget fails | Defer refactors, convenience features and optimization ideas |

**Missing evidence.** If a required check has no result, show exactly what remains unverified and who can run it. Keep the gate pending. A missing mandatory check can never pass as a deferred suggestion. A speculative concern alone needs a targeted investigation before becoming a new blocker. Prioritize safety when the risk is credible. In planning, a concrete failure path, contradiction or counterexample is evidence even before executable code exists.

**Illustrative example.** The first run must generate valid SystemVerilog from a supported lookup table and preserve existing files. A successful exit with wrong logic still blocks. An exporter that overwrites another design blocks even if this input succeeds. A request for a new, previously unsupported table format goes to the backlog. If the change broke a format that already worked and was supported, it blocks. A first-run approval does not authorize a release.

## Run focused rounds

**TL;DR** Discover broadly, then verify changes and close issues. Keep the existing minimum and ceiling rules.

1. **Discovery, round one.** Independently inspect the same target and propose checks. Give each concern a stable identifier, an acceptance criterion or protected behavior, an example, evidence, impact, a proposed fix and a verification step. Merge duplicates with links to their original observations. Identify the full known blocker list now.
2. **Correction, round two.** Start with that list. Compare the changed paths with the prior revision, reproduce reported failures, verify fixes and check for introduced regressions. Do not reopen unchanged, resolved findings without new evidence.
3. **Closure, round three and extensions.** Report a disposition for every prior blocker. Require a concrete failure path, violated criterion and new evidence for every newly blocking issue. State why it surfaced late. An actual regression or unsafe result can still block at any round. Record unrelated suggestions without enlarging this run.

These are priorities, never three mandatory rounds. An early clean result can pass when the configured minimum is satisfied. If the ceiling comes earlier, include closure checks in the last available round. If the minimum exceeds three, use later rounds for distinct targeted checks. A user extension adds room to resolve issues without restarting discovery. Apply this schedule separately to planning and final review.

## Keep one accountable decision

**TL;DR** Both a single reviewer and the [Gemini-led panel](review-panel-plan.md) use the same rules. No chair or lead can defer somebody else's blocker unilaterally.

- The lead and reviewer independently identify findings. A panel keeps blind drafts, assigns parallel checks, preserves dissent and returns one confirmed critique. Include every finding's proposed disposition in the exact text all seats confirm. A dissenting blocker or CHANGES vote still prevents approval. Disputes about scope go to the user with the smallest example and the decision needed.
- A finding can be open, fixed and verified, disproved with evidence, or deferred with rationale and owner. Link duplicate IDs to a surviving finding. Every previously open ID needs a disposition. Absence from a later message never closes it. Reopen a deferred item when new evidence ties it to the agreed goal or shows a regression.
- Keep the existing per-party votes and programmatic gate values. Derive **APPROVED WITH FOLLOW-UPS** for human readers only when the current stage is APPROVED and unresolved, nonblocking follow-ups remain. Show the count and backlog path. Keep the existing machine-readable approval line and exit code. An unresolved blocker, required check, stale revision or unmet round minimum prevents this label.
- **USER_ACCEPTED** stays distinct. Keep accepted risks separate from ordinary follow-ups, with failed checks and the original verdicts visible. At the ceiling offer the existing accept, extend and pause choices. Never turn a CHANGES vote into approval through classification. Revisit outstanding planning findings in final review and preserve all separate authorization requirements.

## Durable record and operator view

**TL;DR** The saved review exchange is the source of truth. Generate a readable backlog from it so a restart or compaction cannot lose the work.

Planned versioned fields on each new review record include the scope fingerprint, stage, revision and structured findings. Each finding carries a feature-wide stable ID, source roles, linked criterion or invariant, class, severity, status, reason, impact, evidence, fix, verification, owner, priority and revisit trigger. Preserve exact original comments, dissent, test failures and request/reply references. The lead owns unassigned follow-ups until another owner accepts them. Deferral never starts a worker automatically.

Generate `.hcom-local/<feature>/reviews/BACKLOG.md` alongside the review index. Include open items from both stages, their first and latest evidence links, and a separate list of user-accepted risks. Rebuild using `--reviews` without changing the plan, review count or reviewed revision. Keep dispositions in the history after closure. Superseding a final round invalidates its approval without deleting its findings. Flag items needing reassessment on a changed scope.

Planned example of the human summary for a successful initial run:

```text
Final APPROVED WITH FOLLOW-UPS     Round 2 of 3     Revision abc123
Required checks 4/4 passed       Open blockers 0   Follow-ups 1
Fixed B1   Existing output survived a retry. See the file-preservation test.
Later F2   Add another input format. Owner lead. Priority low.
           Revisit before adding the next importer. See reviews/BACKLOG.md.
```

A blocked summary leads with the failing example, expected and actual paths, consequence, recommended solution and exact next check. Preserve the existing illustrated reporting standard. Formatting omissions remain advisory. Missing decision evidence or conflicting votes keep the gate closed.

## Planned delivery and checks

**TL;DR** Introduce the data contract first, validate it in disposable teams, then enable it for fresh workflows. Existing sessions retain their starting protocol.

| Planned change | Planned implementation and validation |
| --- | --- |
| Scope and prompts | Update [PLAN.template.md](../templates/PLAN.template.md), [PROTOCOL.md](../templates/PROTOCOL.md) and [launcher](../hcom-project) `review_prompt` and `REPORT_RULES`. Test criterion stability across revisions, authorized changes, exclusions, first-run versus release and short or extended round schedules. |
| Recording and gates | Extend `exchange`, `archive_reviews`, `ReviewState`, `approved`, `check_reviews` and worker admission. Validate the linked reviewer response against recorded dispositions before saving. Test omitted blockers, invented closure, missing evidence, stale approvals, current review limits, extensions, acceptance and planning resets in [launcher tests](../tests/test_launcher.py). |
| Panel | Update [hco_panel.py](../hco_panel.py) instructions, results, proposals, rendering, verification and delivery. Version new reports so historical confirmations still verify against the original renderer. Test a minority blocker, conflicting classifications, missing ownership, altered recommendations, deduplication and a single linked reply in [panel tests](../tests/test_panel.py). |
| Reporting and recovery | Update `show_review`, `round_page`, `--reviews`, `-l`, [README](../README.md) and [local guide](../templates/README.md). Test deterministic backlog rebuild after deletion, compaction and restart, no duplicate follow-ups, unchanged historical votes and identical success exit codes. |

Keep previous log entries readable without inventing findings. Pin a workflow version at fresh startup. Never switch a running team or unfinished panel silently. Preserve local custom templates. Do not change inbox delivery, permission modes, default counts, sizing or application data contracts. Discuss shared edits before implementation.

**Planned rehearsal.** Use the same disposable fixture with single Codex and the three-seat panel. Seed an incorrect output, a real regression, a harmless compatibility request and a late safety failure. Compare with the current workflow on identical revisions. Measure rounds to a valid decision, false approvals, lost follow-ups, repeated findings, interventions, elapsed time and token use. Require zero false approvals and zero lost findings in the fixtures. Passing in fewer rounds is useful only when those conditions hold. Run focused cases first, then `python3 -B -m unittest discover -s tests -v` in isolated scratch storage. No live project changes are needed.
