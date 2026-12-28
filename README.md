# HCOM Conductor

**TL;DR** HCOM Conductor (`hco`) is a command-line tool that gives each feature in your Git repository its own team of coding agents. Claude Code leads the work, Codex reviews the plan and the result, and fresh Claude Code workers handle individual tasks.

Run `hco demo` to open a team that waits for your first task. You can talk to any agent directly. [HCOM](https://github.com/aannoo/hcom) carries messages between agents, and **tmux** keeps their terminal windows running when you disconnect.

[Install](#one-line-install) · [Try it](#try-it-in-a-repository) · [Common commands](#common-commands) · [Saved features](#list-and-remove-saved-features) · [Planning recovery](#resolve-a-blocked-plan) · [Final review recovery](#resolve-a-blocked-final-review) · [Browse reviews](#read-the-review-history)

```mermaid
sequenceDiagram
    accTitle: From a feature request to a reviewed change
    accDescr: The Claude Code lead asks Codex to critique the plan, escalates blocked plans to the user, assigns authorized tasks to Claude workers, integrates their changes, and reviews the result independently with Codex before reporting back to you.
    actor U as You
    participant L as Claude Code lead
    participant C as Codex reviewer
    participant W as Claude workers
    U->>L: Give a task
    L->>C: Share the plan
    C-->>L: Critique or approve
    opt Plan still blocked at the planning limit
        L-->>U: Report open findings and their consequences
        U->>L: Accept this revision, extend review, or pause
    end
    Note over L,W: Continue only when authorized
    L->>W: Assign tasks and outstanding findings
    W-->>L: Return changes and test results
    L->>C: Share the integrated result
    C-->>L: Findings or approval
    opt Final review still blocked at its limit
        L-->>U: Report failed checks and remaining findings
        U->>L: Accept the reviewed result, extend review, or pause
    end
    L-->>U: Report outcome and checks
```

Both the lead and Codex review the integrated changes independently. If either finds a problem, the lead coordinates fixes and another review. If problems remain at the review limit or the team needs your approval, the lead reports what’s blocking progress.

## Try it in a repository

**TL;DR** After [installation](#one-line-install), run this anywhere in a Git checkout.

```bash
hco demo
```

`demo` is a feature name you choose. A fresh team **waits for your instructions**. You land in the Claude Code lead’s window, with Codex and the HCOM dashboard in their own windows.

For a first task, type this in Claude Code.

> Find the test commands for this repository. Ask Codex to verify them, then tell me how to run one test. Don’t run tests or edit project files.

Press **Ctrl+b**, release, then press **w** to pick a window or **d** to detach. Run `hco demo` again to reconnect. **Detaching keeps the agents running.** A new team with a saved plan waits for you to ask it to resume.

First launch creates a Git-ignored folder at `.hcom-local/demo/` for the plan, progress, reviews and message history. Each feature name gets its own folder. If needed, HCO adds `/.hcom-local/` to the repository’s `.gitignore`.

## Common commands

**TL;DR** Run `hco -l` to see all saved features in this checkout. Add a name, as in `hco demo -l`, to see one running team’s windows and progress.

| Command | What it does |
| --- | --- |
| `hco -l` | List saved features, including stopped teams |
| `hco demo` | Reconnect to `demo` or open a fresh team that waits for your task |
| `hco demo -l` | Show windows, coordination, worker slots and review progress |
| `hco demo --inbox list` | Inspect [managed coordination](#managed-coordination) |
| `hco demo --context assist --prepare-threshold 70` | [Request checkpoints](#manage-context-pressure) at 70% usage |
| `hco demo --prepare-threshold 65` | Change this feature’s threshold while agents run |
| `hco demo --claude` | Talk to the Claude Code lead |
| `hco demo --codex` | Talk to the Codex reviewer |
| `hco demo --dashboard` | Watch HCOM activity |
| `hco demo -v work-A` | Visit the worker handling task A |
| `hco demo --accept-plan` | Accept a blocked revision and record outstanding findings |
| `hco demo --extend-review plan 1` | Allow one extra planning round for this feature |
| `hco demo --accept-final` | Accept the last reviewed implementation with open findings |
| `hco demo --extend-review final 2` | Allow two extra rounds in the current final review |
| `hco demo --reviews` | Refresh the review index and print its path |
| `hco -r` | Pick a stopped feature by number, then press Enter twice to confirm permanent deletion |
| `hco demo --remove` | Skip the picker and press Enter twice to permanently delete `demo` |

[Switch windows and reconnect](#monitor-and-reconnect) · [What removal deletes](#list-and-remove-saved-features)

## One-line install

**TL;DR** Install once per Linux user. You’ll need Bash, curl, Python 3.9+, Git, tmux, HCOM, Claude Code and Codex.

```bash
curl -fsSL https://raw.githubusercontent.com/CansWang/hcom-conductor/main/install.sh | bash
```

This executes the [installer](install.sh) from the main branch. To check without installing, replace `| bash` with `| bash -s -- --check`. To review the script locally first, download it, inspect it and run `bash install.sh --check`.

The installer checks dependencies first. If any are missing or broken, it stops and suggests fixes. Rerun the command after fixing them. Sign in to Claude Code and Codex separately, then [try your first task](#try-it-in-a-repository).

<details>
<summary>Install location, shell settings and updates</summary>

On a fresh install, the script clones into `~/.hco` and links `~/.local/bin/hco`. If the directory is missing it creates it. If the shell's command search path (`PATH`) lacks that directory, the script adds a guarded entry to Bash's `.bashrc`, Zsh's `.zshrc`, Fish's `config.fish` or the `.profile` used by sh and Dash. It respects exported `ZDOTDIR` and `XDG_CONFIG_HOME`. Unknown shells and linked profile files get a warning and no profile edit.

Use `| bash -s -- --shell zsh` to override detection, or `| bash -s -- --no-modify-path` to leave profiles alone. Reopen the terminal or run the printed activation command, then try `hco --help`. A repeat install preserves an existing Conductor link. Update a default checkout with `git -C ~/.hco pull --ff-only`.

Existing `hcom-project` installations also support the examples above using the longer command name.

</details>

## Monitor and reconnect

**TL;DR** Use the feature name to reconnect. From another terminal in the same checkout, add a role flag to jump straight to an agent.

The monitoring flags never launch agents. Clients attached to the same tmux session share the selected window. Reattaching leaves closed windows closed. Keep the helper checkout in place while using its symbolic link.

To prepare files without starting a team, use `hco demo --init`. To **start work immediately**, include a quoted request when creating a new feature.

```bash
hco test-guide "Find the test commands for this repository. Ask Codex to verify them, then summarize without running tests or editing code."
```

Reopen that feature with `hco test-guide`. Give follow-up instructions directly to the lead.

## Managed coordination

**TL;DR** Every new feature gets a durable inbox. A saved feature without a coordination version stays on its original workflow until you explicitly upgrade it. A running team and its future workers keep the same version until the team exits.

```bash
hco demo -l                                      # check team mode and backlog
hco demo --inbox list                            # inspect saved work, even while stopped
hco demo --inbox show task-A                     # replace task-A with a listed ID
hco demo --coordination managed                   # fresh launch of a stopped feature
hco demo --coordination legacy                    # fresh launch after resolving pending work
```

**Upgrade** Let active work finish. Have the lead save status and outstanding obligations, then exit the agents and dashboard. Detaching leaves the team running. Start the saved feature with `--coordination managed` and explicitly tell the new lead what to resume. Choose permission flags anew. HCO preserves custom templates, saved settings, plans, reports and review history. It does not import a previous team's authorization to act.

The feature stores its choice in a private SQLite database at `.hcom-local/demo/coordination/inbox.sqlite3`. SQLite is a local transactional file with no separate server. At launch the tmux session records the protocol version. Use `--context off` to disable monitoring independently of the inbox. Reconnecting and listing cannot migrate a team. Ordinary launches remember a previous upgrade. The legacy option preserves the inbox and refuses a switch while work or history gaps remain unresolved.

```text
Worker saves full report ──> HCO commits it ──> worker can finish
                                     |
Lead already checking a test         | report waits outside chat
      ↓                              |
Record results and checkpoint        |
      ↓                              ↓
Check for interrupted actions ──> read report ──> integrate and record outcome
```

**What survives** Managed senders save originals before sending through HCOM. A storage receipt proves custody. Each recipient still has to claim the work and record an outcome. A review requires a real HCOM request and linked verdict. When the reviewer or lead is busy, HCO can ask the original author to send the saved exchange after release. See the [agent commands](templates/PROTOCOL.md#managed-inbox).

**What still needs judgment** Direct HCOM messages bypass the hold. HCO imports available addressed events on polls and agent commands, including already-read messages. Messages lost from HCOM before import cannot be reconstructed. Older events, changed identities, ambiguous sends, stale revisions and interrupted effects need evidence before replay. Agent-reported jobs and client compaction markers can be incomplete. Never use a live project for a recovery experiment.

**Benchmarks** See the [six original runs](benchmarks/continuity/results.md), [eight inbox-first trials](benchmarks/continuity/inbox-first.md) and [six targeted retrieval trials](benchmarks/continuity/targeted.md). [Run the checks or reproduce the comparisons in scratch](benchmarks/continuity/README.md). The tables and diagrams are in Markdown. Raw measurements stay local.

**Operator recovery** Inspect `--inbox list` and `--inbox show ID` outside an agent. Compare commits, reports, the review archive and the current assignment. Run the following only for a verified outcome on a running managed team. Replace the sample recipient, ID and evidence.

```bash
echo '{"recipient":"lead","action":"PROCESSED","reason":"Verified commit abc123 and its test report"}' |
  hco demo --inbox resolve task-A
```

Use `CANCELLED`, `SUPERSEDED` or `FAILED` with a reason to close other outcomes. Use `transfer` after verifying the same assignment can safely resume on a replacement session. For an unbound historical recipient, also supply `"to":"lead"` or the verified recipient role. An unresolved send may need manual verification and cancellation before resubmission with a fresh ID. If the bus was reset, check archived events and any reused review IDs before sending a JSON object containing `reason` to `--inbox resolve history`. This clears the warning only. It cannot repair missing messages or renumber the review log. Anyone with the same operating-system account can access these records. Keep credentials out of the inbox.

## Manage context pressure

**TL;DR** Opening or reconnecting with `hco demo` starts background assistance by default. HCO asks active agents to save their place at a safe point. You can tune the threshold live. Leave the clients’ built-in automatic compaction enabled.

A context window is the text an agent can consider at once. Compaction summarizes older conversation to make room. A checkpoint is the agent’s saved account of what happened and what to do next.

```bash
hco demo                                           # start or reconnect with saved settings
hco demo --context assist --prepare-threshold 70   # enable or override for this team
hco demo --prepare-threshold 65                    # change only the percentage
hco demo --context-interval 15                     # sample every 15 seconds
hco demo -l                                        # see usage, age and pending work
hco demo --context off                             # stop the monitor, keep the team
```

Settings persist per feature. New teams and older teams without saved settings use `assist` at 65%. HCO preserves saved modes, including `off` and `observe`, and custom percentages. For a team already running during an upgrade, reopen it with `hco demo` or run `hco demo --context assist` to enable monitoring without attaching. Listing or viewing a team does not enable monitoring. Use `--init` with any of these settings to preconfigure a stopped team. Updating a running team returns without attaching or switching windows. New agents get startup guidance. Existing agents receive instructions in the first request. Customized local templates stay intact.

| Mode | What happens |
| --- | --- |
| `off` | No monitor. Setting a percentage alone preserves this mode. |
| `observe` | Report usage without sending context requests. Managed coordination remains separate. |
| `assist` (default) | Request a checkpoint once per pressure episode. Ask the agent to verify its work after detected compaction. |
| `auto` | Shows **assist only** for both interactive clients. HCOM 0.7.32 cannot safely start compaction while protecting new user input. |

```text
two fresh high readings → one request → test running → defer
                                             ↓
                         record findings ← analyze result
                               ↓
                       save checkpoint → wait for native or manual compaction
```

1. Each lead, reviewer and worker has an independent counter. The default is 65% (whole numbers 1–100), sampled every 30 seconds (1–3600). Changing the threshold restarts the count and preserves outstanding requests. At 85% the status also shows a warning.
2. Repeated readings of one record count once. Missing, inconsistent or stale data cannot trigger preparation. The monitor checks the latest 1 MiB of each local session transcript against HCOM usage. A reading expires after three intervals or 90 seconds, whichever is longer.
3. Only an active agent gets a request. For example, a reviewer at 80% can finish a failing test, explain it and submit the verdict before declaring readiness. Jobs and analysis are reported by the agent. HCO cannot independently discover every detached process. Preparation requests never wake idle agents, send keystrokes or force compaction. Managed delivery and recovery notices can wake a recipient with work pending.
4. A native compaction marker initiates [checkpoint recovery](templates/PROTOCOL.md#save-and-restore-context). Two fresh readings below 60% (or 80% of your threshold if lower) also rearm preparation. At the default 65%, both readings must be below 52%. A usage drop alone never proves compaction. Short-lived events can go unseen between samples.

One background Python process per enabled feature survives detachment, uses no worker slot or extra tmux window and exits when its team stops. Reopen the feature to restart a stopped monitor. Private settings, bounded status history and per-session notes live under `.hcom-local/demo/context/`. Keep secrets out of notes. See the [design and safety limits](docs/context-compaction-plan.md).

## List and remove saved features

**TL;DR** Run `hco -l` from your checkout to see saved features. Use `hco -r` to choose one for permanent removal.

```bash
hco -l               # List saved features, including stopped teams
hco -r               # Pick a number, then press Enter twice to confirm
hco demo --remove    # Skip the picker, then press Enter twice to confirm
```

`hco -l` (also `hco --projects`) shows the feature name, the last edit time of its plan or status file, and whether its team is running on the current tmux server. A stopped team may have unfinished work. Use `hco demo -l` for the windows of a running team.

Before removing a feature, exit its agents and dashboard. Detaching keeps them running. If you use more than one tmux server, check the others too. HCO refuses removal if it detects a running team or cannot check the server.

At the number prompt, press Enter with no selection to cancel. After you select a feature, HCO shows its exact path. **Press Enter twice** to confirm. The Enter that submits the feature number only selects it. Press **Ctrl+C** at either confirmation prompt to cancel. **This permanently deletes everything in that feature folder**, including the plan, reports, review history and HCOM messages. Save anything you need first. Other features, shared templates, Git branches and separate worktrees stay in place.

## Plan, delegate and review

**TL;DR** The team shares one `PLAN.md`. The lead can run independent tasks in parallel. Tasks with dependencies wait until their prerequisites are ready.

The lead drafts the plan and asks Codex for a critique. After the plan passes review or you [accept outstanding findings](#resolve-a-blocked-plan), and after any separate approvals, the lead can assign each task to a fresh Claude worker in a **Git worktree**, a separate checkout of the same repository. The lead integrates and tests the changes, then both original sessions review the same result. After reporting the outcome and a check you can run, the lead waits for your next request.

[Limit workers](#limit-parallel-workers) · [Set review rounds](#set-review-rounds) · [Read review history](#read-the-review-history) · [Unattended permissions](#optional-unattended-permissions)

```text
.hcom-local/
  PROTOCOL.md           instructions shared across features
  PLAN.template.md      starting point for new plans
  README.md             local usage
  my-feature/
    PLAN.md             shared specification and dependencies
    STATUS.md           assignments, decisions and approvals
    coordination/       managed inbox and checkpoints, when enabled
    reports/            worker evidence
    reviews/            review records
    bus/                private HCOM state
```

Adapt the local copies of the [workflow](templates/PROTOCOL.md) and [plan template](templates/PLAN.template.md) for your repository. Launching another feature restores missing templates and leaves existing copies intact. Use `hco --install /path/to/repository` to prepare only the shared folder and templates.

After approval and once dependencies are met, the lead can send a task to an existing clean, separate Git worktree of the same repository.

```bash
hco demo --worker A /absolute/path/to/worktree
```

A worker receives the plan path and revision in a fresh session. The launcher checks the worktree and active windows for that feature. Beyond the [configured review checks](#set-review-rounds), approvals, dependencies and completion reporting rely on agent instructions. The launcher does not enforce permissions or isolate filesystem access. Coordinate overlapping edits across features. The launcher disables HCOM workspace auto-trust and requests that the Codex workspace-write network override stay disabled.

## Limit parallel workers

**TL;DR** The lead can start up to three Claude workers per feature by default. Use `-j N` or `--max-workers N` to choose a lower or higher ceiling. A new feature starts with zero workers.

```bash
hco demo -j 2           # Open or resume with a two-worker cap
hco demo -l             # Show usage, remaining slots and open windows
hco demo --init -j 0    # Pause new workers without attaching
hco demo --init -j 2    # Allow up to two workers again
```

The setting stays in `.hcom-local/demo/max-workers`. Reducing it leaves existing workers running. A worker still occupies a slot while idle. Preserve its output and exit the session when done. The lead, reviewer and dashboard use no worker slots.

Conductor checks both the feature cap and the total number of workers across features on the same tmux server. The second ceiling uses the launching process's allowed logical processors and any visible Linux cgroup v2 CPU quotas, rounded down with at least one slot. These are session counts. They do not limit threads inside a worker, account for other programs, or cover independent tmux servers.

If either limit is full, `--worker` exits with an explanation. The lead tracks pending tasks in `STATUS.md` and retries when capacity is available. The inbox preserves messages. It does not schedule worker launches. Direct launches outside Conductor bypass these checks.

## Set review rounds

**TL;DR** Run this from your Git checkout for two planning rounds, three final rounds and up to two workers. The team waits for your task.

```sh
hco demo -p 2 -f 3 -j 2
```

Use `-p` (`--plan-reviews`) and `-f` (`--final-reviews`) independently. Each defaults to one and accepts positive integers. Either flag turns on recorded checks for both stages. Settings persist per feature under `.hcom-local/demo/reviews/required.json`. Omitted settings keep their saved values. Exit the team before changing them. Use `--init` to save settings without starting agents. A checkout can set a limit per stage in `.hcom-local/.review-limit`. You can grant extra rounds for either stage of one feature without changing this file.

Each round includes the lead's assessment and a distinct Codex response to a linked review request. Both `CHANGES` and `APPROVED` count as completed rounds. Early approval still requires the remaining rounds.

The **minimum** is the number of rounds you require. The **ceiling** is where the team stops to ask you for a decision if the stage is still blocked. Planning and final review each default to a ceiling of three rounds. A lower repository limit brings escalation forward. A higher required count raises that stage’s ceiling to its minimum. For example, with `-p 2` and the default ceiling, the team can proceed after two rounds if both reviewers approve the current plan. If they request changes, the team has one more round before escalation.

```sh
hco demo -l                       # recorded progress in a running team
hco demo --check-reviews plan     # required before worker launch
hco demo --check-reviews final    # includes the plan check
```

The lead runs the checks before and after each review. A check prints the current revision and exits with a nonzero status while blocked. The planning revision identifies PLAN.md. The final revision also covers the Git index, tracked changes and non-ignored untracked files. Ignored artifacts and changes inside submodules need separate evidence. A new planning round resets final progress.

The launcher checks saved verdicts before starting a worker when you set either review count or when a record exists. The lead must check the final result before reporting completion.

## Resolve a blocked plan

**TL;DR** When the planning rounds run out, you can accept the risk for the current revision, extend review for this feature, or leave work paused. The final review requirements stay in force.

Run `hco demo --check-reviews plan` to see the current revision, number of completed rounds and planning ceiling. Read the lead's list of open issues and the [review history](#read-the-review-history). If round three requested changes and the lead has already drafted revision four, check **revision four** before deciding.

| Choice | Command from the repository | Effect |
| --- | --- | --- |
| Proceed | `hco demo --accept-plan` | Records `USER_ACCEPTED` for the displayed plan and Git base. Workers may start once other approvals and prerequisites are satisfied. |
| Extend | `hco demo --extend-review plan 1` | Adds one available planning round at the ceiling. Replace 1 with any positive count. The plan stays `BLOCKED` until accepted or approved. |
| Pause | Leave the decision pending | Preserves the plan, findings and review history. |

For either command, check that the displayed Git commit is the intended base. Type the displayed 12-character plan prefix, a space and a description of the open findings. For example, if the prefix were `abc123def456`, you could enter `abc123def456 Check timeout handling and retry counts`. A blank line cancels. HCO rechecks the plan, commit and review history before saving.

An extension allows more reviews across revisions of this feature. You can still accept the plan during an extension. The minimum counts, final review limit and other features stay unchanged.

### Resume the team

**TL;DR** Check the saved decision, then tell the lead to resume. Saving a decision alone does not start workers or message the agents.

```sh
hco demo --check-reviews plan
hco demo --reviews              # refresh the index, including user decisions
hco demo --claude               # switch to the lead of a running team
```

| Plan status | Next action |
| --- | --- |
| `APPROVED` | Both reviewers approved the current plan. The lead can assign eligible tasks after any separate approvals. |
| `USER_ACCEPTED` | The lead can assign eligible tasks after any separate approvals. Assign each open finding to a worker and revisit it during final review. |
| `BLOCKED` | The check exits with a nonzero status. If rounds remain after an extension, have the lead request the next review. Otherwise keep work paused until you decide. |

A changed plan, a newer planning review, or a checkout that no longer descends from the accepted commit invalidates acceptance. Normal integration commits can advance the branch. A new planning decision resets final progress and preserves earlier reviews. Final review has its own [recovery choices](#resolve-a-blocked-final-review).

### Upgrade an existing team

**TL;DR** Keep the same feature name and its saved files. Reopening a running team reattaches to its existing sessions.

1. Run `hco --help` and check for `--accept-plan`, `--accept-final` and `--extend-review`. For a default installation, update with `git -C ~/.hco pull --ff-only`.
2. Compare `.hcom-local/PROTOCOL.md` with the [current protocol](templates/PROTOCOL.md). HCO preserves customized copies. Merge the recovery instructions while keeping repository-specific approval rules.
3. Ask the lead and reviewer to recheck the plan. If old session instructions still impose a fixed limit, save progress in `STATUS.md` and let active workers finish. Exit the old team, including the dashboard. Run `hco demo` to open a fresh team for the same feature and explicitly ask the lead to resume from the saved plan and status. Avoid `--remove`, which deletes the feature history.

These commands rely on the same trusted local account as review recording. HCO instructs agents to leave decisions to you. It cannot authenticate who types a confirmation or protect files from other processes with your permissions.

## Resolve a blocked final review

**TL;DR** Run `hco demo --check-reviews final`. When the final review reaches its limit, you can accept the exact reviewed implementation with open findings, allow more rounds, or pause. The planning check must still pass.

For example, if the third review requests changes, read the unresolved findings and any failed tests in the lead’s report. Choose one action from the project checkout.

| Choice | Command | What happens |
| --- | --- | --- |
| Accept | `hco demo --accept-final` | Records `Final USER_ACCEPTED` for the current commit and last reviewed implementation. The lead reports the unresolved findings and actual test results. |
| Extend | `hco demo --extend-review final 2` | Raises the current ceiling from three to five. The lead may coordinate fixes and request another review. The check stays blocked until both reviewers approve or you accept the reviewed result. |
| Pause | Leave the decision pending | The team waits with its evidence intact. |

Confirm the displayed commit and type the first 12 characters of the **final revision**, a space and the remaining findings. A blank line cancels. Ask the lead to resume and rerun `hco demo --check-reviews final`. The decision does not trigger a message, push or deployment.

- If the implementation changed after the latest review, request another review before accepting. Extend first if no rounds remain. HCO checks the plan, Git index, tracked edits and non-ignored untracked files. Ignored files and submodule contents still need separate checks.
- A different commit, a changed final revision or a later final round invalidates final acceptance. A new planning round or planning decision starts a fresh final review with its own original ceiling. Earlier evidence remains available through `hco demo --reviews`.
- An extension allows up to the specified number of additional rounds. You may accept a reviewed result during an extension or extend again at the new ceiling. Planning limits, other features and repository settings keep their existing values.
- Only joint reviewer approval produces `Final APPROVED`. User acceptance preserves failed checks and reviewer verdicts. Only the user should issue either decision command.

## Understand a review

**TL;DR** Each reviewer explains the result in plain language. When a review stalls, the lead shows where each problem starts, what it breaks and how to check a fix before asking you to decide.

Run `hco demo --check-reviews plan` or `hco demo --check-reviews final`. HCO distinguishes a request for changes from a missing round or a changed revision. It shows the last verdicts, identifies earlier findings on a superseded revision and points to the saved report. The lead brings the two assessments together and explains what changed since last time.

Here is an illustrative final review. The order and test are fictional.

> **TL;DR** One click can place two orders. I recommend another round because a customer could pay twice.
>
> **Blocker B1 — High — A slow reply can cause a second order**
>
> **Goal** A shopper wants to buy one book.
>
> **Example** The store saves order 42. The reply takes longer than the app will wait.
>
> **Expected** The shopper gets one book and one receipt.
>
> **Actual** The app tries again and creates a new order.
>
> ```text
> Expected   Buy once -> save #42 -> receipt for #42
>
> Actual     Buy once -> save #42 -> reply arrives late
>                                     |
>                                     v
>                           retry -> save #43  <-- second order
>
> Proposed   retry with #42 -> find #42 -> resend receipt
> ```
>
> **Impact** The store could charge the shopper twice.
>
> **Evidence** In this example, the delayed-reply test found two orders for a single click.
>
> **Fix** Give each purchase a number and reuse it on every retry.
>
> **Verify** Delay the first reply, retry the same purchase and check for exactly one order and one charge.
>
> **Decision** Extend final review by one round to verify the fix. Accepting leaves the double-charge risk open. Pausing keeps the work on hold.

For planning, the same format identifies conflicting requirements or missing decisions. A predicted outcome must be labeled as a prediction. For a passing round, reviewers explain what worked, the evidence and any limits.

HCO [instructs both agents](templates/PROTOCOL.md#explain-every-review) and checks the structure of their reports and the lead’s summary. It flags missing sections, drawings and omitted blocker identifiers. The lead must address gaps in the handoff. The checks cannot judge whether a drawing is accurate or an explanation is clear. Formatting warnings do not alter verdicts, spend review rounds or rewrite old reports.

## Read the review history

**TL;DR** Open `.hcom-local/demo/reviews/README.md` for links to every round and both verdicts. The lead records reviews even when you use the default counts.

```text
reviews/
  README.md                 generated index
  planning/
    round-01.md
    round-02.md
  final/
    round-01.md
  rounds.jsonl              saved exchanges used to rebuild the pages
  decisions.jsonl           separate user decisions, when present
  required.json             present when you set review counts
```

Run `hco demo --reviews` to refresh the index, restore missing round pages and print the index path without starting agents. HCO preserves existing round pages. A revised plan marks earlier final rounds as superseded and keeps their original numbers. Older records without full text label the missing sections explicitly.

Each page shows the original request, Codex comments, the Claude lead's independent assessment, its response to each finding, resolutions and open issues, both verdicts, the reviewed revision and the two HCOM message numbers. Later rounds document follow-up fixes. The records stay in this checkout's Git-ignored feature directory.

The lead runs `hco demo --record-review` after each exchange. It accepts one JSON object on standard input with `stage` (`plan` or `final`), `revision`, integer HCOM message event IDs `request` and `reply`, verdicts `lead` and `codex` (each `APPROVED` or `CHANGES`), and nonempty text fields `assessment`, `response` and `resolution`. HCO copies both messages from this feature's HCOM database and refuses missing messages. It trusts the lead to cite the correct exchange and report accurate verdicts. Recording depends on the lead running the command.

## Optional unattended permissions

**TL;DR** Use `--yolo` only in an externally isolated, disposable environment. It disables Claude permission checks and removes both Codex command approval and sandbox protection. This includes the reviewer, whose read-only role is an instruction. Processes can access files and credentials available to your account.

```bash
hco demo -j 2 --yolo
```

This starts an idle team with a two-worker cap. The Claude Code lead and later Claude workers get [`--dangerously-skip-permissions`](https://code.claude.com/docs/en/cli-reference). The reviewer gets [Codex's `--dangerously-bypass-approvals-and-sandbox`](https://developers.openai.com/codex/cli/reference/), also called `--yolo`. Login, first-use or trust prompts may still appear. Required project approvals and task boundaries still apply.

Check `hco demo -l` for the active mode. Detaching preserves it. A running team cannot switch modes. Exit the entire team and launch without `--yolo` to restore your normal tool settings. Conductor never saves this choice in the feature folder.

## Verification

**TL;DR** Run the local integration tests with real Git and tmux. Stand-ins replace HCOM and both agents, so the tests do not use agent accounts.

```bash
python3 -B -m unittest discover -s tests -v
```

Tests use disposable directories under Python's temporary directory and a private tmux socket. Set `TMPDIR` to choose a short writable location.
