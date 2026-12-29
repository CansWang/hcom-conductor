# Review panel and Antigravity implementation plan

**TL;DR** Add an opt-in panel for planning and final implementation reviews. Gemini Neon coordinates and tests alongside Codex and a fresh Claude Code reviewer. All three assess the same revision independently, share expensive testing, and return one verified critique to the implementation lead. Keep single-Codex teams working as they do today.

HCO (HCOM Conductor) runs the workflow. HCOM carries messages. `agy` is Google's Antigravity command-line client. YOLO is HCO's explicit team-wide option to skip tool permission prompts. This design records the intended behavior. See the [operator guide](../README.md#review-panels-and-saved-teams) and [agent protocol](../templates/PROTOCOL.md#review-panel) for the implemented commands. Live model evaluation is still planned.

## Operator experience

**TL;DR** Save the team once and launch with `hco demo`. Keep explicit flags for one-off changes. Keep the team's composition fixed during a run.

```bash
# Examples
hco demo                                     # use saved configuration or reconnect
hco demo --no-yolo                           # fresh start with ordinary tool permissions
hco demo --panel                             # Neon, Codex and independent Claude
hco demo --panel --yolo                      # fresh team, all clients skip approvals
hco demo --panel --agy-model gemini-4-neon-high
hco demo --reviewers agy                     # one Antigravity reviewer
hco demo --reviewers agy,codex               # two reviewers
hco demo --coordination managed --panel      # explicitly upgrade a stopped legacy feature
hco demo -l                                  # show reviewers, permissions and waits
hco demo -v agy                               # jump to Neon
hco demo -v review-claude                     # independent Claude, separate from --claude
```

- Make `--panel` shorthand for `--reviewers agy,codex,claude`. Reject conflicting selectors, duplicates and unknown clients. The first reviewer in a command-line roster coordinates. A saved roster can name its chair explicitly. No model substitution on failure. Default Neon to `gemini-4-neon-xhigh` for this pilot, configurable per launch. Keep the existing Claude and Codex model choices.
- New features without a selection use today's single Codex. Use the saved configuration below for repeat launches. One-off flags do not rewrite it. Verify model availability again on each fresh launch. Require managed coordination for the new configurations. Never migrate on list, reconnect or restart of the monitor.
- A running team keeps its roster, version and permissions. Refuse incompatible changes. Preserve old review history. A new roster applies prospectively, never relabels an old approval, and cannot replace a pending round without explicitly resolving it. Keep required round counts, user decisions and ceilings across restarts.
- List the model, role, status, pending action, dependency and last update for each reviewer. Keep `--claude` mapped to the implementation lead and `--codex` to the Codex reviewer. Keep `review` as the coordinator window. Reviewers do not consume implementation worker slots.

## Saved team configuration

**TL;DR** Edit a small TOML configuration file once. Run `hco demo` thereafter. Use the existing Git-ignored `.hcom-local/` directory. TOML is a plain-text format supported by Python 3.11 and later through `tomllib`.

For additional startup settings and named profiles, see [launch profiles](../README.md#launch-profiles). Explicit options win before or after `--config`.

Example file for one team, `.hcom-local/demo/team.toml`. Use `.hcom-local/team.toml` for defaults across teams in this checkout.

```toml
version = 1
yolo = true

[review]
reviewers = ["agy", "codex", "claude"]
chair = "agy"
agy_model = "gemini-4-neon-xhigh"
```

- Use explicit launch options first, then team settings, checkout defaults and built-in defaults. Treat the review table as a complete unit so a changed roster never inherits an absent chair. A team can set only `yolo = false` and inherit the checkout's review table. A command-line roster replaces the seats and chair. Keep the selected Gemini model if `agy` remains, unless `--agy-model` overrides it. Permit only a supported schema, known fields, valid client/model identifiers and actual booleans. Reject invalid files with a field-specific message before starting any agents.
- On every fresh launch with saved `yolo = true`, show the configuration source and ask twice. Enter or yes at both prompts enables YOLO. No at either prompt starts the team with normal permissions for this run. Unknown answers use normal permissions. Never remember consent. Explicit `--no-yolo` skips both prompts. Reattachment keeps the existing mode. An explicit `--yolo` on a normal default keeps the original opt-in behavior.
- Read only private, owner-controlled, Git-ignored regular files. Reject symlinks, tracked files and writable-by-others paths. Never interpret shell fragments or arbitrary extra client flags. Read and validate one snapshot under the launch lock, release for confirmation and recheck before starting. Report the active settings and source in `-l`. Editing the file affects the next fresh launch only. Listing, stopping and recovery must still work if a file later becomes invalid.
- A saved roster does not authorize work or silently upgrade a legacy feature. Resolve incompatible coordination on an explicit fresh start. Leave existing settings and review history untouched.

## One round from request to decision

**TL;DR** HCO assigns every seat. Neon coordinates the existing panel, runs its own tests and writes the consolidated critique. Only the coordinator returns a review reply to the lead.

```text
Claude implementation lead    one request, same stage and revision
                                    |
                            HCO opens round
                     +--------------+--------------+
                     v              v              v
                Neon chair        Codex        fresh Claude
                 own draft       own draft       own draft
                     +--------------+--------------+
                                    |
                      all drafts saved, then shared
                                    |
                  Neon proposes test owners and witnesses
                  HCO routes work to the existing seats
                                    |
                   compare results, challenge, reconcile
                                    |
                  CRITIQUE.md verified by all reviewers
                                    |
                    one linked summary to the lead
```

1. **Open.** Take one lead request with feature, stage, base, revision, scope, evidence and limits. Bind each seat to its actual session and verify the effective protocol and review ceiling. For planning, pin the base and plan content. For final, use the existing implementation fingerprint, including uncommitted inputs. Verify every reviewer sees identical inputs before testing and recheck before recording. A changed target supersedes unfinished work.
2. **Think independently.** Each reviewer submits its own risks, preliminary findings and proposed checks before seeing the others. Include Neon in this barrier. The implementation lead records its own assessment independently. HCO withholds drafts from ordinary panel delivery until all arrive. This limits influence between agents sharing one account and does not guarantee confidential isolation.
3. **Divide execution.** Neon combines proposals by risk, input and expected result. HCO records one primary owner per expensive check and a second investigator for high-risk claims. Different assumptions or test oracles merit separate checks. Give Neon substantive work. Use parallel scratch areas for independent probes, serialize shared resources and honor project budgets. No reviewer edits the project or starts additional reviewers.
4. **Challenge.** Allow one challenge and one response per disputed finding in the pilot. Have a second reviewer independently reproduce critical failures or document why reproduction was blocked. A missing reproduction cannot silently dismiss evidence. Leave outstanding objections visible when the discussion budget ends.
5. **Consolidate.** Neon supplies the narrative. HCO builds a single report with stable finding IDs, sources, severity, reproduction, evidence, failed tests, suggested fixes, dissent and remaining uncertainty. Each reviewer verifies the exact report version represents their position. Confirming accurate representation is independent of approving the code. Preserve minority findings even when two reviewers disagree.
6. **Return once.** Send a short verdict, blocker count, top risk and report reference linked to the original lead request. Keep detailed exchanges in the panel thread. The lead reads the critique, follows evidence links as needed and responds by finding ID. HCO validates and archives the exchange once. No individual review messages to the lead through the managed route.

**Example for LUT2SV.** During planning, each reviewer considers file ownership and recovery after interruption. Neon tests whether the proposed workflow is feasible. Codex explores interrupted writes and Claude checks the user's recovery path. In final review, run the costly integration suite once on the exact snapshot. If one reviewer demonstrates file loss, another independently checks that the original file survives at its expected location. Record both results. See the [team retrospective](lut2sv-retrospective.md).

## Required joint recommendation in every CRITIQUE.md

**TL;DR** Give the lead an actionable panel recommendation in every planning and implementation round, including approvals. Neon drafts it and every seat verifies the exact text before HCO sends it.

Place **Panel recommendation** immediately after the verdict and plain-language summary. Explain the preferred solution, why the panel recommends it, which finding IDs it addresses, what to do first, the main trade-off and how to verify success. Separate required fixes from optional improvements. Include a small before/after drawing for each blocker. For an approval with no improvements, explicitly recommend proceeding and state the evidence and any remaining limits.

If the panel agrees on the risk but disagrees on the remedy, give the shared objective, competing options, reasons and the smallest test or user decision that could settle it. Label dissent and attribute it. Never claim consensus from a majority. HCO requires a nonempty recommendation and each member's confirmation of accurate representation before publishing. Revisions invalidate confirmations. Missing content returns to the chair within the same round. Keep the section in the archived record, regenerated report and lead notification summary.

**Illustrative recommendation.** For a file-loss blocker, preserve user files before replacing generated output. First verify ownership of every file, then replace only verified outputs. This adds a check before publication. Verify by interrupting a replacement and confirming the user's files remain at their original paths with unchanged contents.

## Approval and recovery

**TL;DR** One complete panel exchange costs one review round. A missing reviewer is a coordination problem. A substantiated objection is a review finding.

| Condition | Planned HCO behavior |
| --- | --- |
| All required reviewers approve and confirm the report, no open blocker | Panel APPROVED. Preserve the separate implementation lead verdict, minimum rounds and revision checks. |
| Any final CHANGES verdict or unresolved blocker | Panel CHANGES with evidence and dissent. No majority vote. Keep the existing pause, extension and user acceptance paths at the applicable ceiling. |
| Missing submission, verdict, report confirmation or mismatched evidence | Show the missing step in panel status. No approval and no consumed round. Retry that step or supersede the attempt and issue a new request with a verified roster. |
| Waiting for checks | Store the responsible agent, outstanding job, revision, expected event and next update. The named owner uses `signal` to release matching waits once. External shell jobs still require their owner to record and signal evidence. |
| Restart, compaction or coordinator loss | Restore the saved round after compaction of the same session. If a session is lost, inspect the saved attempt, explicitly cancel it, reconcile pending messages and request a new review. No automatic transfer of reviewer votes. |
| Review rules conflict | Surface conflicting instructions before work. Preserve local policies and require resolution. A tool permission flag never settles a policy conflict. |

Keep planning acceptance distinct from reviewer approval. Preserve exact-revision final acceptance, separate stage extensions, existing confirmation behavior and the prohibition on automatic publication. Validate the planning gate on every panel worker launch, including an unconfigured feature with no prior rounds.

## Antigravity and permission parity

**TL;DR** Add the native skip flag only for explicit `--yolo` or a confirmed saved `yolo = true`. Avoid changing global configuration or trusting a workspace automatically.

| Client | Normal launch | Explicit YOLO launch |
| --- | --- | --- |
| Antigravity coordinator or reviewer | `agy --model <verified-id>` via HCOM | add `--dangerously-skip-permissions` |
| Claude lead, reviewer and workers | Existing client defaults | add `--dangerously-skip-permissions` |
| Codex reviewer | Keep current network configuration | add `--dangerously-bypass-approvals-and-sandbox` |

- Before Gemini model discovery, require a stable local CLI version of at least 1.5.31 and an exact match with [Google's latest stable CLI release](https://github.com/google-antigravity/antigravity-cli/releases/latest). Check online once per fresh Gemini launch, including YOLO, and refuse a failed or ambiguous lookup. Recheck the same local executable and version before session creation. Verify the selected model, client availability, flags and HCOM adapter. Skip these checks for teams without Antigravity and for reattachment. See the [operator guide](../README.md#gemini-through-antigravity).
- Launch through the existing tmux window helper with `hcom agy --run-here --tag review --model <id>` and per-window `HCOM_NOTES` for the Antigravity startup hook. Verify HCOM recognizes the tool as `antigravity`, passes the arguments, applies role guidance and starts idle. Treat these as integration checks still to run. Never inject an initial user task to test readiness.
- Extend the warning, red label and listing. Use the verified live session's `HCO_PERMISSION_MODE` for reconnects, replacement seats and worker launches. Never infer saved consent from a prior run or write command-line overrides back to the file. Keep `HCOM_AUTO_TRUST_WORKSPACE=0`. Reject unsupported flags before partially launching a team. Report login and trust prompts explicitly.
- Antigravity's skip flag auto-approves tool requests. It does not establish sandbox behavior. A read-only role prompt cannot protect the checkout in YOLO mode. Use external isolation for unattended work, with read-only source inputs, writable scratch and only the required coordination paths. See the [Antigravity CLI reference](https://antigravity.google/docs/cli/reference/).

## Implementation sequence

**TL;DR** Prove the client adapter and review record first. Enable the three-seat workflow only after restart, identity and permission tests pass. The implementation covers the following areas. Use the validation section for additional rollout checks.

| Phase | Planned files and call sites | Deliverable |
| --- | --- | --- |
| 1. Roster and launch | [hcom-project](../hcom-project) `main`, `team_mode`, `view_project`, `review_prompt`, new `hco_panel.py`, [install.sh](../install.sh) module checks | Parse and validate team TOML, confirm saved defaults and resolve launch overrides. Use one role registry for tool, model, tag, window, role instructions and permission arguments. Check prerequisites and prompt compatibility before launch. Retain old team discovery. |
| 2. Identity and lifecycle | [hco_context.py](../hco_context.py) `members`, `latest`, `measure`, launcher `stop_panes`, `stop_snapshot`, `stop_feature` | Match each seat to its own process, session and pane. For Antigravity, verify usage and compaction markers against actual client samples. Show unknown when unverifiable. Keep the configurable 65% assist threshold, individual checkpoints and no forced compaction. |
| 3. Durable routing | [hco_inbox.py](../hco_inbox.py) role validation, send, dispatch, imports, recovery and guidance, plus `hco_panel.py` | Persist addressed panel traffic before delivery. Allow lead ↔ chair review requests and linked summaries, plus private panel messages with explicit recipients. Direct HCOM traffic can bypass routing. Flag unexpected messages without converting them into verdicts. |
| 4. Review integrity | Launcher `exchange`, `ReviewState`, `approved`, `check_reviews`, `decide_review`, worker dispatch, `hco_panel.py` | Validate original sender, recipient, seat generation, stage, revision, reply linkage, report fingerprint and final verdict per seat. Derive the aggregate in code. Refuse an old-format submission for an active panel round. |
| 5. Reports and rollout | Launcher `report_gaps`, `show_review`, `round_page`, `archive_reviews`, [README](../README.md), [protocol](../templates/PROTOCOL.md), [project guide](../templates/README.md), [plan template](../templates/PLAN.template.md) | Render one plain-language illustrated critique, panel votes, active waits, follow-ups and the independent lead response. Preserve existing single-review pages and customized project templates. |

**Data contract.** Store the roster and active round state in private per-feature storage. Key each attempt by feature, stage, revision and original request event. Record the roster version, distinct session bindings, draft receipts, test owners, waits, evidence references, votes and report confirmations. Use transactional state transitions and stable message IDs. Publish `reviews/panel/<stage>/<request-id>/CRITIQUE.md` atomically and retain its fingerprint. If interrupted between publication and recording, reconcile against the existing receipt before retrying.

Add a versioned panel entry to `reviews/rounds.jsonl` with the original request, one linked reply, the independent lead assessment and verdict, panel verdict, individual evidence and the frozen report. Rebuild pages from that entry without a live bus. Preserve historical `lead`/`codex` entries and decision ordering. Never store an aggregate in the old Codex field. Guard against an older launcher writing a panel feature. No changes to circuit code, sizing, lookup tables or simulation data are planned.

**Shutdown.** Require zero workers even after confirmation. Recheck all seats under the existing launch lock. Refuse unsent input or ambiguous identities. Include unfinished panel work in the current warning and one-Enter flow. Close peer reviewers, chair, lead and dashboard in that order. Verify the native Antigravity exit gesture in a disposable session before enabling it. Stop on a changed roster or timeout. Never send a forced exit.

## Validation and release criteria

**TL;DR** Use isolated stand-ins first, then a small live rehearsal. No production session is a test fixture.

| Planned test location | Cases and pass criteria |
| --- | --- |
| `tests/test_launcher.py`, `tests/test_install.py` | Check precedence, double confirmation on each fresh start, changed files, copied checkout, unsafe files, explicit opt-out and reattachment. Legacy default unchanged. Single Antigravity, two-seat and three-seat launch. Missing model, missing executable, partial launch, conflicting flags and old templates. Verify exact client arguments in default and YOLO modes across parallel teams, replacement and restart. Verify zero-worker shutdown, busy confirmation and unsent input handling. |
| `tests/test_context.py`, `tests/test_inbox.py` | Separate Claude identities, canonical Antigravity tool, stale readings, hold and resume, missing seat, queued critique, late reply and interrupted delivery. No duplicate work or cross-team delivery. |
| New `tests/test_panel.py` | Both stages. Require a joint recommendation on approval, disagreement and changes. Reject a missing section and stale confirmations. Verify regenerated reports. All drafts before sharing, bounded challenges, no hidden dissent, same revision, forged or stale verdict refusal, old-format bypass refusal, one lead reply and one round. Replay mixed archives, acceptance, extensions and crash recovery. |
| New disposable rehearsal under `benchmarks/` | Compare single Codex and the panel on identical synthetic planning and final snapshots. Include a planted file-loss bug, legitimate test wait, lost coordinator and changed revision. Verify an idle start, one safe tool call per client and clean exit. Test YOLO only under external isolation. |

Planned suite command from the HCO root is `python3 -B -m unittest discover -s tests -v` with a dedicated scratch temporary directory. For live trials, first check the scratch mount and free space, set a numeric disk and token budget, use private tmux and HCOM instances and keep raw outputs out of Git. Report unique reproduced defects, false positives, duplicate test executions, lead input tokens, total tokens, elapsed time and manual recoveries. Stop rollout on a false approval, lost finding, permission leak or duplicate round. Keep the panel opt-in until measured benefits justify its cost.
