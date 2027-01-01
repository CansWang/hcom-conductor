# HCOM Conductor

**TL;DR** HCOM Conductor (`hco`) is a command-line tool that gives each feature in your Git repository its own team of coding agents. Choose [providers by role](#choose-providers-by-role) for the lead, independent review seats and workers. By default Claude Code leads and handles implementation while Codex reviews.

Run `hco demo` to open a team that waits for your first task. You can talk to any agent directly. [HCOM](https://github.com/aannoo/hcom) carries messages between agents, and **tmux** keeps their terminal windows running when you disconnect.

[Install](#one-line-install) · [Try it](#try-it-in-a-repository) · [Gemini and review panels](#review-panels-and-saved-teams) · [Panel guide](docs/review-panel.md) · [Launch profiles](#launch-profiles) · [Model pins](#pin-models-by-role) · [Common commands](#common-commands) · [Saved features](#list-and-remove-saved-features) · [Planning recovery](#resolve-a-blocked-plan) · [Final review recovery](#resolve-a-blocked-final-review) · [Browse reviews](#read-the-review-history)

```mermaid
sequenceDiagram
    accTitle: From a feature request to a reviewed change
    accDescr: The implementation lead asks the reviewer or panel to critique the plan, escalates blocked plans to the user, assigns authorized tasks to workers, integrates their changes, and reviews the result independently with the same reviewers before reporting back to you.
    actor U as You
    participant L as Implementation lead
    participant C as Reviewer or panel
    participant W as Workers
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

The lead and the assigned reviewers inspect the integrated changes independently. If they find a problem, the lead coordinates fixes and another review. If problems remain at the review limit or the team needs your approval, the lead reports what’s blocking progress.

## Try it in a repository

**TL;DR** After [installation](#one-line-install), run this anywhere in a Git checkout.

```bash
hco demo
```

`demo` is a feature name you choose. A fresh team **waits for your instructions**. You land in the lead’s window. The default team has a Codex reviewer and the HCOM dashboard in separate windows. A configured panel adds one window per reviewer in place of the single reviewer.

For a first task, type this in the lead window.

> Find the test commands for this repository. Ask Codex to verify them, then tell me how to run one test. Don’t run tests or edit project files.

Press **Ctrl+b**, release, then press **w** to pick a window or **d** to detach. Run `hco demo` again to reconnect. **Detaching keeps the agents running.** A new team with a saved plan waits for you to ask it to resume.

First launch creates a Git-ignored folder at `.hcom-local/demo/` for the plan, progress, reviews and message history. Each feature name gets its own folder. If needed, HCO adds `/.hcom-local/` to the repository’s `.gitignore`.

## Bring in history from earlier features

**TL;DR** Use `--prior` or uppercase `-P` to give the new lead a read-only briefing task. Lowercase `-p` still sets the planning review count.

```bash
hco --projects
hco next-phase --prior previous --panel
```

For two predecessors, use a fresh name and repeat the flag. Both predecessors must be saved feature names from this checkout.

```bash
hco combined -P first -P second
```

```text
first/  ── copy documents ──> combined/prior/first/  ──┐
second/ ── copy documents ──> combined/prior/second/ ─┴─> Lead reads the index
                                                          ↓
                                                 Summary, then wait
```

HCO saves the index at `.hcom-local/combined/prior/README.md`. The lead summarizes completed work, outstanding or uncertain issues, user answers, accepted risks and recommendations, citing the source files. Reviewers remain idle. If you also supply a new task on the command line, the lead receives it after the briefing instructions. Old decisions never authorize new work.

| When | What happens |
| --- | --- |
| Prepare with `hco next-phase --init -P previous` | Save the snapshot now. The first fresh launch requests the briefing. |
| Reattach or restart normally | Keep the reference index. No automatic replay of the briefing. |
| Repeat the same flags on a fresh launch | Request another briefing from the same frozen copies. |
| Need different or updated sources | Use a new destination feature. Source changes and deletion leave existing copies intact. |
| Already running | Reattach without `--prior`. To add a first snapshot to a saved feature, [stop the destination team cleanly](#stop-a-team) first. |

The private copies include the plan and status, phase and proposal records when present, Markdown reports and reviews, and review and decision logs. With older features, start from `STATUS.md` and the review history. HCO excludes the live message bus, inbox, agent checkpoints, team settings and nested predecessor copies. A running source may have unsaved work. Save its handoff first if you need the latest results.

HCO stages up to 2,048 source documents totaling 32 MiB. It rejects linked documents and verifies copies against saved checksums at fresh launch. Owner-only read permissions help prevent accidental edits. A process with your account's privileges can still change permissions or access the original checkout. The briefing is an agent instruction, not a filesystem sandbox. Use [proposal promotion](#phase-closure) when you want to start one specific deferred item.

## Choose providers by role

**TL;DR** A provider is a coding client (`claude`, `codex` or `agy`). Choose the lead, default worker and review seats independently. A seat is one session with one vote. The chair counts as a seat. The number of entries sets panel size.

```bash
# Codex leads and handles work. Gemini chairs, with Codex as the second reviewer.
# Below 20% weekly quota, the chair switches to another independent Codex session.
hco demo --lead codex --workers codex --reviewers agy,codex \
  --seat-fallback R1 20 codex gpt-astra 6.3 high

# Claude leads, Codex handles most work, Claude takes the exact task ID Docs.
hco docs-demo --lead claude --workers codex --task-worker Docs claude --reviewers codex,claude

# Three independent Codex seats, with a specific model for the last one.
hco triple --lead codex --workers codex --reviewers codex,codex,codex \
  --role-model R3 gpt-astra 6.2 high
```

Save this two-provider example in the private, Git-ignored `.hcom-local/team.toml` with mode `600`. Run `hco demo` to launch or `hco demo -l` to inspect the assignments.

```toml
version = 1

[lead]
provider = "codex"
model = "gpt-astra"
version = "latest"
effort = "high"

[workers]
provider = "codex"
max = 2

[workers.tasks.Docs]
provider = "agy"

[review]
chair = "R1"

[[review.seats]]
id = "R1"
provider = "agy"
model = "gemini-neon"
version = "4"
effort = "xhigh"

[[review.seats]]
id = "R2"
provider = "codex"

[review.fallback.R1]
remaining_below = 20
provider = "codex"
model = "gpt-astra"
version = "6.3"
effort = "high"
```

- Choose one review format. Existing `review.reviewers` cards use distinct provider names. For repeated providers in TOML, give every `[[review.seats]]` entry a unique ID, such as `R1` or `Tests`. Choose the chair by ID or leave it as the first seat. Use exact window names from `-l` to view or replace reviewers.
- `--reviewers` replaces the saved roster and seat-specific rules for one launch. The first entry chairs and positional IDs are `R1`, `R2`, and so on. `--panel` selects the standard three. Without a review selection HCO retains the original single Codex reviewer.
- Set all three model fields together or omit them. `model` is the family. A pin of `latest` resolves at team start. Unpinned Claude and Codex roles use client defaults. Antigravity defaults to Gemini Neon. Check model availability before using example pins. Changing providers discards an incompatible inherited pin.
- A feature-level `[workers]` table replaces the pool and task map. At launch `--workers` sets the pool default and `--task-worker TASK PROVIDER` overrides a specific task. Use `--role-model worker_Docs gemini-neon 4 xhigh` for a declared Docs override. The lead still runs `--worker Docs WORKTREE` after plan clearance. The launcher reads the frozen task mapping, even if the file has changed.
- For named seats the weekly rule replaces only the affected Gemini seat. Its chair or peer position stays fixed. The default substitute is Claude Opus 5.5 xhigh below 20%. Specify a Codex fallback if you have no Claude subscription. An explicit rule can use any whole percentage from 0 through 100. At exactly the threshold Gemini stays. Every AGY launch requires a verified current version, including later workers. Weekly review routing does not switch the implementation lead or workers.
- Reattach without launch overrides. Use a fresh start to change assignments.

## Review panels and saved teams

**TL;DR** Run `hco demo --panel` for a fresh managed team with Gemini Neon as chair, Codex and a separate Claude reviewer. To make `hco demo` sufficient, save the settings below once. With no settings the single Codex reviewer remains the default.

![The Claude lead sends a plan, then integrated code and tests, to the same Gemini, Codex and Claude panel. One joint critique comes back per round.](docs/review-pipeline.svg)

[Open the pipeline diagram](docs/review-pipeline.svg) · [Read the full guide to panel roles, messages and decisions](docs/review-panel.md)

### How HCO forms the team

**TL;DR** HCO opens the reviewer sessions at launch. The first reviewer in a command-line roster chairs the panel. This example uses the default `--panel` roster.

```mermaid
flowchart TB
    Start["hco demo --panel"] --> HCO["HCO checks coordination,<br/>the agy version and Gemini model"]
    HCO --> Lead["Claude Code lead<br/>Owns implementation"]
    HCO --> Chair["Gemini Neon via agy<br/>Chair and reviewer"]
    HCO --> Codex["Codex<br/>Reviewer"]
    HCO --> Claude["Claude Code<br/>Separate reviewer session"]
    Lead -->|After plan clearance and authorization| Workers["Fresh Claude workers"]
    Chair --> Joint["One confirmed CRITIQUE.md"]
    Codex --> Joint
    Claude --> Joint
```

The chair coordinates the three existing reviewers, including its own investigation. Workers join later and report to the implementation lead. Each review round returns one linked summary to that lead.

### Gemini through Antigravity

**TL;DR** `agy` is the Antigravity command-line client. Install it and sign in separately if you want a Gemini reviewer. HCO uses the direct Gemini model you select. The default for an `agy` seat is `gemini-4-neon-xhigh`.

**Every fresh team that includes Gemini requires the [latest stable Antigravity CLI](https://github.com/google-antigravity/antigravity-cli/releases/latest).** HCO uses `curl` to check [Google's GitHub release endpoint](https://api.github.com/repos/google-antigravity/antigravity-cli/releases/latest) once per launch. The installed version must match exactly. HCO checks the local version again before creating the team. Saved profiles, custom reviewer lists and `--yolo` follow the same rule.

If the version differs, HCO shows both versions and stops. Run `agy update` if behind, then check `agy --version` and retry. If GitHub is unreachable, rate-limited or returns unverifiable release details, HCO stops without using a cached result. Retry later or explicitly select a team without Gemini. Reattaching, listing and stopping a running team require no release lookup. HCO never updates clients automatically.

**Weekly quota for the standard panel and legacy cards.** For per-seat rules see [Choose providers by role](#choose-providers-by-role). After the version check, each fresh launch requesting `agy` reads `agy usage --json` once. HCO uses the remaining fraction of `gemini-weekly` only. The five-hour limit and other models' weekly limits do not affect this choice.

| Gemini weekly quota left | Startup decision |
| --- | --- |
| 20% or more | Keep the requested chair, reviewers and model settings. |
| Less than 20% | Replace Gemini with an Opus 5.5 `xhigh` chair. Keep a requested Claude reviewer in a separate Opus 5.6 `xhigh` session. Keep Codex if requested. |
| Missing, ambiguous or unreadable | Stop before starting the team. Check `agy usage --json` or select reviewers without Gemini. |

At 19% the usual panel still has three votes. The Opus 5.5 chair (`review`), Codex (`review-codex`) and Opus 5.6 peer (`review-claude`) each confirm the same critique. A smaller panel keeps its original size too. The fallback pins override Claude reviewer preferences for that run, including `latest`. HCO stops if a required version or effort is unavailable. The lead, workers and team file stay unchanged.

Check the active seats and pinned models with `hco demo -l`. Reattaching or replacing a reviewer keeps the original seat settings. HCO checks quota only at fresh startup. A running two-reviewer team from an older release retains its original panel.

> **Disk-write warning.** HCO also enforces a hard minimum of **1.5.31**. Older builds could repeatedly rewrite a growing background task log, causing excessive writes and accelerated solid-state drive (SSD) wear. Save work and restart old clients after updating. This launch check cannot change an already running process or guarantee future releases are free of defects. See [Google's fix information](https://discuss.ai.google.dev/t/bug-severe-ssd-write-amplification-background-task-logs-task-log-truncated-via-o-trunc-and-rewritten-in-full-every-second-agy-1-5-30-language-server-2-40-0/213749) and [the original report](https://github.com/google-antigravity/antigravity-cli/issues/1641).

After checking the version, use `agy models` to find an available direct model and `hcom agy --help` to check HCOM support. HCO checks the adapter, required flags and requested model before starting the team. If a prerequisite fails, it stops without silently choosing a different model.

Choose one of these examples for a fresh feature. The first reviewer listed is the requested chair. The chair also tests the work. The Claude reviewer has a separate session from the Claude lead.

```bash
hco demo --panel                              # Gemini chair, Codex, independent Claude
hco demo --reviewers agy                      # Gemini alone
hco demo --reviewers codex,agy                # Codex chairs, Gemini reviews
hco demo --panel --agy-model gemini-4-neon-xhigh
hco demo --reviewers codex,claude --no-yolo   # no Antigravity needed
```

The panel uses [managed coordination](#managed-coordination). For a stopped legacy feature, explicitly select `hco demo --coordination managed --panel`. Reconnecting to a running feature preserves its original reviewers. The [agent protocol](templates/PROTOCOL.md#review-panel) explains how to handle each step.

### Save the team

**TL;DR** Save your preferred roster once, then start with `hco demo`. The optional TOML configuration (Python 3.11+) lives in `.hcom-local/team.toml` for this checkout or `.hcom-local/demo/team.toml` for just one feature. Use `hco demo --init` to create the private directories first. Keep each file owned by you and private (`chmod 600`). HCO refuses linked, tracked or group/other-writable settings. Change the sample's `yolo` to `true` only in an externally isolated environment.

```toml
version = 1
yolo = false

[review]
reviewers = ["agy", "codex", "claude"]
chair = "agy"
agy_model = "gemini-4-neon-xhigh"
```

**When saved YOLO is on**, every fresh launch asks twice. Press Enter twice to enable it. Answer `no` or `n` at either prompt to start normally for this run. Use `hco demo --no-yolo` to skip both prompts and start normally. No answer changes the file. Reconnecting inherits the running team's permissions. See [permission effects](#optional-unattended-permissions).

The feature file overrides the checkout settings. Each file needs `version = 1`. Omit the review table to inherit it, or replace the whole table. Launch flags override the roster and model for one run. Review your existing local protocol for conflicting role or round limits. HCO preserves local templates.

### Follow a panel review

**TL;DR** The lead receives one linked summary for the entire panel in each planning or implementation round. The full `CRITIQUE.md` includes a joint recommendation, priorities, trade-offs, verification steps and any dissent. Confirming that the critique represents a reviewer accurately is separate from voting to approve.

The [panel workflow](templates/PROTOCOL.md#review-panel) applies to both stages. Each reviewer's private first pass stays out of ordinary peer status until everyone submits. All seats confirm the same joint recommendation. Any open blocker, CHANGES vote or unanswered challenge keeps the panel verdict at CHANGES. The lead independently assesses the revision and receives one summary with the report path. One recorded exchange counts as one round.

```bash
hco demo -l                    # roster, model, status and review progress
hco demo -v agy                # Gemini window, whether chair or member
hco demo --codex               # Codex reviewer, if assigned
hco demo -v review-claude      # Claude reviewer in the default three-seat panel
hco demo --claude              # implementation lead
hco demo --panel-action status # pending steps and dependencies
```

Open the [archived critique](#read-the-review-history) for detailed evidence. From an operator terminal, `hco demo --panel-action status` shows the saved attempt. Use `--panel-action wake` to remind reviewers after a missed notice. If an identity or revision changed, preserve the evidence with `--panel-action cancel`, reconcile outstanding inbox items and have the lead send a fresh request. Cancellation does not spend a round. A partial team must be reconciled before a fresh launch. No automatic provider substitution.

## Launch profiles

**TL;DR** Save team defaults in `.hcom-local/team.toml`. To use a different file for one fresh start, run `hco demo --config heavy.toml`. Explicit options win anywhere on the command line.

Save this example as `.hcom-local/heavy.toml` and run `chmod 600 .hcom-local/heavy.toml`. Use Python 3.11 or later for profiles. Each setting except `version = 1` is optional. Omit the entire review table for a single Codex reviewer.

```toml
version = 1
yolo = false
max_workers = 6
plan_reviews = 3
final_reviews = 3
coordination = "managed"

[context]
mode = "assist"
prepare_threshold = 65
interval = 30

[review]
reviewers = ["agy", "codex", "claude"]
chair = "agy"
agy_model = "gemini-4-neon-xhigh"
```

These two alternatives both give the same team two worker slots and normal permissions.

```bash
hco demo --config heavy.toml -j 2 --no-yolo
hco demo -j 2 --no-yolo --config heavy.toml
```

The next fresh launch with `heavy.toml` gets six slots again. Use `hco demo -l` to see the profile, launch overrides and live settings. Reconnect with `hco demo`. Editing a profile while the team runs affects future starts only.

| Setting | Override | Allowed values |
| --- | --- | --- |
| `max_workers` | `-j` or `--max-workers` | Integer ≥ 0. Zero pauses new workers |
| `plan_reviews`, `final_reviews` | `-p` or `--plan-reviews`, `-f` or `--final-reviews` | Positive required rounds within the repository limit |
| `context.mode` | `--context` | `off`, `observe`, `assist`, `auto` |
| `context.prepare_threshold` | `--prepare-threshold` | 1–100 percent |
| `context.interval` | `--context-interval` | 1–3600 seconds |
| `coordination` | `--coordination` | `managed` or `legacy` |
| `review.reviewers`, `review.chair` | `--reviewers` or `--panel` | First command-line seat chairs. A configured Gemini model applies while `agy` remains on the panel |
| `models.ROLE` | `--role-model ROLE FAMILY VERSION EFFORT` | [Pin a role](#pin-models-by-role) at fresh launch |
| `review.agy_model` | `--agy-model` | Direct model from `agy models` |
| `yolo` | `--yolo` or `--no-yolo` | Boolean. A saved true still asks twice with `--yolo`. Answer no at either prompt to start normally |

**Which file wins?** Without `--config`, the feature's `demo/team.toml` overrides the checkout's `team.toml` field by field, including individual context values. A feature review table replaces the entire checkout review table. With `--config`, HCO reads only that one file. Give a plain filename inside `.hcom-local/` even from a subdirectory. Missing explicit files, unsafe files and invalid settings stop launch. Unspecified fields use saved feature settings where available, then built-in defaults.

**What persists?** On a profile launch, worker limits, review counts and context options, including command-line overrides, apply to that run. HCO keeps a private `launch.json` for the team and retains its review requirements for inspection after shutdown. Fresh launches use the saved baseline again. To change persistent values, use `--init` with explicit flags, or update the worker cap or context settings live. Launches without any TOML file retain their existing persistence rules. No command rewrites your TOML.

A new feature can take coordination from the profile. Changing an existing feature's coordination is a durable migration that requires an explicit `--coordination` choice on a fresh start. Keep tasks, review decisions, worker launches, shutdown and removal as explicit commands. Use `--config` only to start a team.

### Pin models by role

**TL;DR** Set a model family, version and effort for each role you want to control. To keep workers on Opus 5.6 even when your Claude Code default changes, use just the worker table below in your existing card. For a full example, save this as `.hcom-local/pinned.toml` with permissions `600`.

```toml
version = 1

[review]
reviewers = ["agy", "codex", "claude"]

[models.lead]
family = "opus"
version = "5.6"
effort = "xhigh"

[models.worker]
family = "opus"
version = "5.6"
effort = "high"

[models.review_claude]
family = "sonnet"
version = "latest"
effort = "high"

[models.review_codex]
family = "gpt-astra"
version = "6.3"
effort = "high"

[models.review_agy]
family = "gemini-neon"
version = "4"
effort = "xhigh"
```

```bash
hco demo --config pinned.toml
hco demo -l
# On another fresh launch, override just the worker for this run.
hco next --role-model worker sonnet latest medium --config pinned.toml
```

**How selection works.** Versions are quoted strings. An exact version must be listed. `"latest"` selects the highest numeric version in that family at fresh startup. HCO uses the installed Claude and Codex clients' model lists without sending a coding prompt. For Gemini, HCO first checks the Antigravity release and then matches the complete ID in `agy models`, including the effort suffix. In this example the IDs include `claude-opus-5-6`, `gpt-6.3-astra` and `gemini-4-neon-xhigh`. Availability depends on your client. These checks cannot guarantee account access, remaining quota or service availability.

**What stays fixed.** The team saves the exact IDs and efforts in its tmux session. Use `-l` to see the launch choices. Later worker launches and reviewer replacements recheck the original model, even for `latest`. HCO refuses unavailable combinations and inconsistent saved pins. Changing the card or reconnecting leaves a running team alone. The display shows launch settings and cannot detect a manual model switch inside a client.

**Precedence.** A feature card can replace one complete role table and inherit the rest. A named card stands alone. Repeat `--role-model ROLE FAMILY VERSION EFFORT` once per override, before or after `--config`. A reviewer setting follows its client even when that reviewer chairs. Saved settings for absent reviewers are dormant. A command-line override must target an active role. Omitted roles keep the existing client defaults or the usual Gemini selection. Use either `review.agy_model` or `models.review_agy` per file. The existing `--agy-model` flag overrides a saved Gemini pin. Choose only one Gemini override per command.

## Common commands

**TL;DR** Run `hco -l` to see all saved features in this checkout. Add a name, as in `hco demo -l`, to see one running team’s windows and progress.

| Command | What it does |
| --- | --- |
| `hco -l` | List saved features, including stopped teams |
| `hco demo` | Reconnect to `demo` or open a fresh team that waits for your task |
| `hco demo --config heavy.toml` | Start with a named [launch profile](#launch-profiles) |
| `hco demo -l` | Show windows, coordination, worker slots and review progress |
| `hco demo --stop --dry-run` | Check whether [shutdown](#stop-a-team) is safe without sending any keys |
| `hco demo --stop` | Exit this team's agents and dashboard, preserving saved work |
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
| `hco demo -P earlier` | [Brief the lead from an earlier feature](#bring-in-history-from-earlier-features) |
| [`hco demo --diagnose`](#recover-stalled-handoffs) | Inspect outstanding handoffs and compaction recovery without sending anything |
| `hco demo --recover` | Ask verified idle agents to check their current obligations |
| `hco demo --replace-reviewer review --dry-run` | Preview [replacement of a missing reviewer](#replace-a-missing-reviewer) |
| `hco demo --phase-status` | Inspect [phase closure](#phase-closure) and outstanding work |
| [`hco --backlog`](#browse-deferred-proposals) | Browse open proposals across this checkout and optionally prepare a linked feature |
| `hco demo --proposals [P1]` | Read all deferred ideas or one proposal, even after shutdown |
| `hco demo --start-proposal P1 --as demo-p2` | Prepare a linked planning feature after confirmation |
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

If you use a different combination of clients, you can run the executable directly from a local checkout, for example `~/hcom-project/hcom-project demo --lead codex --workers codex --reviewers codex` from your target Git repository. The standalone installer still checks for both Claude and Codex. The launcher checks the providers selected for the run.

The installer checks the base dependencies first. Gemini teams also need [Antigravity](#gemini-through-antigravity), checked separately at launch. TOML profiles require Python 3.11+. If any are missing or broken, it stops and suggests fixes. Rerun the command after fixing them. Sign in to Claude Code and Codex separately, then [try your first task](#try-it-in-a-repository).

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

## Stop a team

**TL;DR** Run the check from another terminal in the same checkout. **Every worker in this feature must exit first**, even an idle worker. Confirmations cannot override that rule. Other features can keep running.

```bash
hco demo --stop --dry-run
hco demo --stop
hco -l
```

1. Save the team's progress and worker reports. Shut down any remaining workers in their own clients. Clear or save unsent input. The dry run reports activity and warnings without requesting exits.
2. With zero workers and idle agents, `--stop` proceeds immediately. Active or uncertain clients, unread or held messages, unfinished managed deliveries, pending recovery and unrecorded jobs trigger a warning. Check the feature name, then **press Enter once** to stop or **Ctrl+C** to cancel. Typed text or closed input also cancels.
3. HCO checks the team again under the worker launch lock. It asks reviewers to exit first, then the lead, then the dashboard. Claude and Codex receive Ctrl+D twice and the dashboard receives it once. Antigravity receives one Ctrl+D. If its empty prompt asks for another, HCO verifies the same agent and pane before sending the second Ctrl+D.

The background monitor exits when the team ends. The saved feature, messages, reports and review history remain available. Repeating `--stop` on a stopped team is harmless.

HCO cannot see every detached job or prevent a person typing at the same instant. Avoid using the panes during shutdown. Unverified identities, extra or shared panes, unsent text and worker presence block shutdown. If activity changes or a client does not exit within 15 seconds, HCO halts without force-killing anything. Some windows may already have closed. Inspect the rest with `hco demo -l` and exit manually if needed. Use `hco demo` later to start a fresh team. [Removal](#list-and-remove-saved-features) deletes saved state.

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

Outside a [profile launch](#launch-profiles), settings persist per feature. New teams and older teams without saved settings use `assist` at 65%. HCO preserves saved modes, including `off` and `observe`, and custom percentages. For a team already running during an upgrade, reopen it with `hco demo` or run `hco demo --context assist` to enable monitoring without attaching. Listing or viewing a team does not enable monitoring. Use `--init` with any of these settings to preconfigure a stopped team. Updating a running team returns without attaching or switching windows. New agents get startup guidance. Existing agents receive instructions in the first request. Customized local templates stay intact.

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
3. Only an active agent gets a request. For example, a reviewer at 80% can finish a failing test, explain it and submit the verdict before declaring readiness. Jobs and analysis are reported by the agent. HCO cannot independently discover every detached process. Preparation requests never wake idle agents, send keystrokes or force compaction. The [watchdog](#recover-stalled-handoffs) can wake an idle agent for an unfinished handoff or a detected compaction, even with an empty inbox.
4. A native compaction marker initiates [checkpoint recovery](templates/PROTOCOL.md#save-and-restore-context). Two fresh readings below 60% (or 80% of your threshold if lower) also rearm preparation. At the default 65%, both readings must be below 52%. A usage drop alone never proves compaction. Short-lived events can go unseen between samples.

Each enabled feature has one Python monitor and a small supervisor. They survive detachment, use no worker slots or extra tmux windows and exit when the team stops. Private settings, monitor status and per-session notes live under `.hcom-local/demo/context/`. Keep secrets out of notes. See the [design and safety limits](docs/context-compaction-plan.md).

## Check or replace a monitor

**TL;DR** Check `hco demo -l` first. If a supervised monitor exits unexpectedly, HCO restarts it automatically. To load compatible monitor changes while keeping a running team, use `hco demo --restart-monitor` from your own terminal.

```text
Supervisor ── watches one monitor ──► poll and check handoffs
   │                                       │
   ├─ confirmed crash ── wait and retry    ├─ replacement requested
   │                                       └─ finish poll and exit
   └─ verify same team + exclusive lock ──► new monitor ──► first successful sweep
```

- **Crash.** The supervisor waits 1, 2 and 4 seconds before retries. After three automatic restarts within ten minutes it stops retrying. Check the error, resolve the cause and reopen the feature after the retry window clears. Closing the team or setting `--context off` prevents further starts.
- **No recent success.** An attempted poll and a successful sweep are tracked separately. After two sampling intervals plus 15 seconds without a successful sweep, inspect the live process. A stuck process holding its lock is never forcibly replaced. If the supervisor itself disappears, a surviving monitor keeps working. Status warns that automatic restart is unavailable.
- **Operator replacement.** HCO checks the monitor and supervisor identities, asks the monitor to exit between polls and verifies a successful sweep by the replacement. Allow up to 20 seconds for confirmation. On failure or timeout, recheck `-l` before retrying. The command preserves agent panes, settings, checkpoints, outstanding messages and reminder limits. It does not reload agent instructions.
- **Older teams.** An unsupervised monitor cannot handle the replacement request. Leave it running until a fresh team start. The command also refuses disabled monitoring, incompatible state, concurrent replacement and shutdown. Use `--recover` for eligible handoff reminders on an existing team.

## Recover stalled handoffs

**TL;DR** The existing background monitor checks for missed handoffs in `assist` and `auto`. It can remind idle agents to finish the current review or restore a checkpoint. It never types into a terminal, starts compaction, approves a report or restarts a team.

```bash
hco demo -l          # Check coordination health alongside context usage
hco demo --diagnose  # Read live dependencies and reminder counts
hco demo --recover   # Operator only. Request eligible reminders now
```

**Example** Two reviewers owe the chair a check of a revised critique. One deferred compaction. The other already compacted while idle.

```text
Revised critique
  ├─ A deferred compaction → Check the revised critique ───────────┐
  └─ B already compacted → Restore → Acknowledge → Check critique ─┤
                                                                  ↓
        Lead receives one critique ← Chair verifies all confirmations
```

Each seat must still check the current report and confirm its exact hash or challenge it. An old confirmation cannot approve the revision. A lead preparing to compact can receive a verified reply or a report tied to its existing worker assignment. New assignments wait. After compaction the agent must reconcile its checkpoint and acknowledge recovery before resuming.

**Timing** Add these optional keys to the existing `[context]` section of your [launch profile](#launch-profiles). These are the defaults. Timers are checked on each monitor poll. Durations accept 1–86400 whole seconds and the reminder limit accepts 1–10.

```toml
[context]
recovery_seconds = 60
reminder_seconds = 180
alert_seconds = 600
max_reminders = 3
```

- A pending panel notice, a released queued item or a recovery with inbox work can prompt a check on the next poll. Empty-inbox recovery waits 60 seconds. Other idle handoffs wait 180 seconds. When a new assignment is queued behind preparation, the reminder asks the agent to check its checkpoint first.
- HCO checks the live identity, idle status, empty prompt and reported jobs. Running tests and unfinished analysis stay protected. The monitor cannot discover every detached process. The agent must check the actual revision, approvals and evidence.
- If a lead is recovering from compaction and its only outstanding jobs are `running` markers like `worker-T1`, the monitor checks each one against the latest assignment, its original worker and the saved report. Each assignment must be complete and the report must still match its inbox copy and plan. A missing report, active worker or unfinished analysis keeps the protection in place. When all checks pass, the idle lead gets a reminder to verify jobs and reconcile the reports. Only the lead can acknowledge recovery. The monitor never marks work complete or releases an operator hold.
- `--recover` skips the initial delay only. It shares the retry interval and limit with the monitor. An uncertain delivery counts toward the limit. HCO sends reminders, never a second copy of an operation.
- Check `-l` or `--diagnose` for **ATTENTION** after the alert interval, an exhausted budget or a circular panel wait. Inspect `--panel-action status` and `--inbox list` before acting. A reminder is not proof of progress.
- The watchdog uses managed panel and inbox records. Legacy teams get checkpoint recovery only. Existing monitor processes continue running their loaded code. The new launcher can diagnose and request a one-time recovery on an existing team. A fresh monitor picks up automatic checks.

**Interrupted handoffs.** New managed features record notice attempts in the private inbox database. For an older feature, select `--coordination managed` on a fresh start to enable the shared retry budget. Panel wakes, inbox reminders and watchdog checks for the same obligation share the interval and limit. A restored reviewer can receive a fresh reminder after acknowledging recovery. A successful wake only means the send command succeeded. A matching submission or receipt is still required.

HCO saves the sealed critique and the lead's inbox entry together. If publication was interrupted, the original chair can inspect `--inbox show panel-REQUEST` and use `--inbox retry panel-REQUEST` for a verified queued delivery. Replace REQUEST with the original request number. HCO restores a missing critique and refuses conflicting contents. For uncertain delivery, check the original HCOM event before any operator resolution. Never submit a second verdict to work around a missing receipt.

**Reading a wait.** In `--diagnose` or the last monitor sample in `-l`, each arrow points to the next person or result needed. For example, `lead -> review -> review-claude (panel #663 draft)` means Claude owes a draft. The chair can be idle. HCOM may still issue a separate idle warning. Check the saved dependency before intervening.

The monitor reports missing or failed prerequisites, circular inbox dependencies, panel waits and outstanding jobs. It checks released inbox work through the same safety checks as other automatic reminders. It verifies the current plan or integrated checkout before reminding a reviewer. The time since recorded progress is independent of the retry timer. An active agent can trigger an overdue warning without receiving a reminder. A long legitimate test can do that too. Inspect its output before intervening. Messages in progress stay available for reconciliation.

See the [offline handoff drill](benchmarks/continuity/README.md#handoff-failure-drill) and [coordination reliability plan](docs/coordination-reliability-plan.md) for the evidence and remaining safeguards.

## Browse deferred proposals

**TL;DR** Run `hco --backlog` from anywhere in the checkout. Pick a row by title to read the full proposal, including the recommendation, verification steps and saved answers. You can do this with every team stopped.

Example output from two features

```text
Deferred proposals in this checkout
export · CLOSED
  Row  ID   Priority  Title
    1  P2   high      Preserve column order
    2  P3   low       Add a spreadsheet example
import · ACTIVE
  Row  ID   Priority  Title
    3  P1   medium    Check duplicate headers
```

1. Enter **1** to inspect `export` proposal **P2**. Row numbers refer to this list only.
2. Press Enter to return, or type a fresh feature name such as `column_order` for a closed phase. Press Enter at the confirmation to prepare that one proposal for planning. Ctrl+C cancels. The original review history stays with `export`.
3. When ready, run `hco column_order` and ask the lead to plan it. Browsing and preparation never launch agents. Press Enter at the row prompt to exit.

The browser reads saved phase records. It shows unlinked proposals, flags safety alerts and offers to retry interrupted starts under the reserved name. ACTIVE and CLOSING items are view-only. See `hco export --proposals` for previously linked items. For older features without a phase record, check `--phase-status` and the saved status notes. Free-form notes aren't automatically converted into proposals.

Pipes, redirected input or output, and HCOM agents get the summary only. For a non-interactive listing in a terminal, use `hco --backlog | cat`.

## List and remove saved features

**TL;DR** Run `hco -l` from your checkout to see saved features. Use `hco -r` to choose one for permanent removal.

```bash
hco -l               # List saved features, including stopped teams
hco --backlog        # Browse deferred proposals across saved features
hco -r               # Pick a number, then press Enter twice to confirm
hco demo --remove    # Skip the picker, then press Enter twice to confirm
```

`hco -l` (also `hco --projects`) shows the feature name, the last edit time of its plan or status file, and whether its team is running on the current tmux server. A stopped team may have unfinished work. Use `hco demo -l` for the windows of a running team.

Before removing a feature, exit its agents and dashboard. Detaching keeps them running. If you use more than one tmux server, check the others too. HCO refuses removal if it detects a running team or cannot check the server.

At the number prompt, press Enter with no selection to cancel. After you select a feature, HCO shows its exact path. **Press Enter twice** to confirm. The Enter that submits the feature number only selects it. Press **Ctrl+C** at either confirmation prompt to cancel. **This permanently deletes everything in that feature folder**, including the plan, reports, review history and HCOM messages. Save anything you need first. Other features, shared templates, Git branches and separate worktrees stay in place.

## Plan, delegate and review

**TL;DR** The team shares one `PLAN.md`. The lead can run independent tasks in parallel. Tasks with dependencies wait until their prerequisites are ready.

The lead drafts the plan and asks the assigned reviewer or panel for a critique. After the plan passes review or you [accept outstanding findings](#resolve-a-blocked-plan), and after any separate approvals, the lead can assign each task to a fresh worker in a **Git worktree**, a separate checkout of the same repository. The lead integrates and tests the changes, then the lead and reviewers independently check the same result. On a new feature, the lead then [closes the phase](#phase-closure), reports the outcome and gives you a check to run.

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

A worker receives the plan path and revision in a fresh session. The launcher checks the worktree and active windows for that feature. HCO checks review and phase state before dispatch. It relies on agents to report checks accurately and respect dependencies and separate approvals. The launcher does not enforce permissions or isolate filesystem access. Coordinate overlapping edits across features. The launcher disables HCOM workspace auto-trust and requests that the Codex workspace-write network override stay disabled.

## Limit parallel workers

**TL;DR** The lead can start up to three workers per feature by default. Use `-j N` or `--max-workers N` to choose a lower or higher ceiling. A new feature starts with zero workers.

```bash
hco demo -j 2           # Open or resume with a two-worker cap
hco demo -l             # Show usage, remaining slots and open windows
hco demo --init -j 0    # Pause new workers without attaching
hco demo --init -j 2    # Allow up to two workers again
```

The saved cap lives in `.hcom-local/demo/max-workers`. A [profile launch](#launch-profiles) can override it for one run. Reducing it leaves existing workers running. A worker still occupies a slot while idle. Preserve its output and exit the session when done. The lead, all reviewers and the dashboard use no worker slots.

Conductor checks both the feature cap and the total number of workers across features on the same tmux server. The second ceiling uses the launching process's allowed logical processors and any visible Linux cgroup v2 CPU quotas, rounded down with at least one slot. These are session counts. They do not limit threads inside a worker, account for other programs, or cover independent tmux servers.

If either limit is full, `--worker` exits with an explanation. The lead tracks pending tasks in `STATUS.md` and retries when capacity is available. The inbox preserves messages. It does not schedule worker launches. Direct launches outside Conductor bypass these checks.

## Set review rounds

**TL;DR** Run this from your Git checkout for two planning rounds, three final rounds and up to two workers. The team waits for your task.

```sh
hco demo -p 2 -f 3 -j 2
```

Use `-p` (`--plan-reviews`) and `-f` (`--final-reviews`) independently. Each defaults to one and accepts positive integers. The default counts also require recorded checks. Outside a [profile launch](#launch-profiles), settings persist per feature under `.hcom-local/demo/reviews/required.json`. Omitted settings keep their saved values. Exit the team before changing them. Use `--init` to save settings without starting agents. A checkout can set a limit per stage in `.hcom-local/.review-limit`. You can grant extra rounds for either stage of one feature without changing this file.

Each round includes the lead's assessment and one linked reply from Codex or the whole panel. Three panel members still count as one round. Both `CHANGES` and `APPROVED` count as completed rounds. Early approval still requires the remaining rounds.

The **minimum** is the number of rounds you require. The **ceiling** is where the team stops to ask you for a decision if the stage is still blocked. Planning and final review each default to a ceiling of three rounds. A lower repository limit brings escalation forward. A higher required count raises that stage’s ceiling to its minimum. For example, with `-p 2` and the default ceiling, the team can proceed after two rounds if the lead and reviewer or panel approve the current plan. If they request changes, the team has one more round before escalation.

```sh
hco demo -l                       # recorded progress in a running team
hco demo --check-reviews plan     # required before worker launch
hco demo --check-reviews final    # includes the plan check
```

The lead runs the checks before and after each review. A check prints the current revision and exits with a nonzero status while blocked. The planning revision identifies PLAN.md. The final revision also covers the Git index, tracked changes and non-ignored untracked files. Ignored artifacts and changes inside submodules need separate evidence. A new planning round resets final progress.

Every worker launch requires a passing plan check, including the first worker on a default team. The lead and worker checkouts must both contain the approved or explicitly accepted commit in their Git history. Both can advance through normal integration. Final approval and final acceptance require the reviewed snapshot and the exact starting commit. Even an empty commit changes that final target. The lead must check the final result before reporting completion.

```text
lead requests review -> reviewer replies to that event -> HCO verifies both messages
                                                             |
current PLAN.md + authorized base in both histories <----------+
                    |
              dispatch worker
```

When reconnecting or running `-l`, a missing, dead or ambiguous reviewer pane triggers a warning. Inspect the team before continuing. Reconnecting preserves existing windows and never appoints a replacement reviewer.

## Replace a missing reviewer

**TL;DR** From an operator terminal, run `hco demo -l` and preview **one missing seat**. Use `review` for a single Codex reviewer or the panel chair. For a panel peer, use the exact missing role shown by the warning, for example `review-codex`.

```sh
hco demo -l
hco demo --replace-reviewer review-codex --dry-run
hco demo --replace-reviewer review-codex
```

1. Check for unfinished tests, shell jobs or analysis. The preview checks recorded jobs, surviving agents, permissions, inbox deliveries, the current review and client availability. Replacing Gemini also checks the latest stable AGY version online. Use the same executable search path as the original launch.
2. Read the proposed change, including any review being superseded and whether the team runs in YOLO mode. Press Enter once to confirm that no unrecorded job remains. Type `no` to cancel. HCO checks again after confirmation. The replacement keeps the live team's client, model selection and permissions. Profile edits apply only to future launches.
3. Verify the new role with `-l`. HCO opens one new pane and checks its HCOM registration. The lead, other reviewers, workers and monitor keep running. If the reviewer still has a window or a registered agent, inspect that session first. Use [handoff recovery](#recover-stalled-handoffs) for a missed notice.

```text
reviewer lost during round 2
  |-- sealed verdict or uncertain delivery -> stop and reconcile evidence
  `-- confirmed missing seat -> preserve unfinished attempt -> new reviewer
                                               |
                          fresh request -> repeat round 2 with no inherited votes
```

**What survives?** Completed rounds, decisions and checkpoints stay intact. On managed teams HCO keeps an interrupted panel attempt under `panel/superseded/<event>` in the inbox database and marks its delivery superseded. HCO asks the lead for a new independent review after registration if a pending request was retired. The lead must check that work is still authorized. On legacy teams, ask the lead to issue a new request for any interrupted review. Replies to the previous request cannot authorize a new review.

**When to pause.** A sealed verdict, uncertain delivery, missing ownership, unresolved jobs, a closing or closed phase, or multiple missing reviewers needs operator attention. If launch or registration fails after retirement, inspect `-l` before retrying. The previous votes stay retired. If the lead is preparing for compaction or the notification is uncertain, check its inbox and relay the printed instructions at a safe boundary. HCO never retries the launch automatically.

## Resolve a blocked plan

**TL;DR** When the planning rounds run out, you can accept the risk for the current revision, extend review for this feature, or leave work paused. The final review requirements stay in force.

Run `hco demo --check-reviews plan` to see the current revision, number of completed rounds and planning ceiling. Read the lead's list of open issues and the [review history](#read-the-review-history). If round three requested changes and the lead has already drafted revision four, check **revision four** before deciding.

| Choice | Command from the repository | Effect |
| --- | --- | --- |
| Proceed | `hco demo --accept-plan` | Records `USER_ACCEPTED` for the displayed plan and Git base. Workers may start once other approvals and prerequisites are satisfied. |
| Extend | `hco demo --extend-review plan 1` | Adds one available planning round at the ceiling. Replace 1 with any positive count. The plan stays `BLOCKED` until accepted or approved. |
| Pause | Leave the decision pending | Preserves the plan, findings and review history. |

For either command, check the feature and the proposed change. **Press Enter once to confirm** or **Ctrl+C to cancel**. Typed text or closed input also cancels. HCO records the revision and findings automatically. If the plan changed after review, HCO labels the earlier findings and shows the current revision. It rechecks the plan, commit and review history before saving.

For example, running `hco demo --extend-review plan 2` at round three ends with this prompt.

```text
Review limit for demo (plan): 3 → 5 rounds.
Press Enter to confirm or Ctrl+C to cancel:
```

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

Check the displayed action and latest findings. **Press Enter once to confirm** or **Ctrl+C to cancel**. HCO saves the revision and findings automatically after rechecking the implementation, commit and review history. Ask the lead to resume and rerun `hco demo --check-reviews final`. The decision does not trigger a message, push or deployment.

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
  panel/
    plan/<request-event>/CRITIQUE.md
    final/<request-event>/CRITIQUE.md
  rounds.jsonl              saved exchanges used to rebuild the pages
  decisions.jsonl           separate user decisions, when present
  required.json             persistent review counts, when configured
```

Run `hco demo --reviews` to refresh the index, restore missing round pages and print the index path without starting agents. HCO preserves existing round pages. A revised plan marks earlier final rounds as superseded and keeps their original numbers. Older records without full text label the missing sections explicitly.

Each page shows the original request, Codex comments or the confirmed panel critique, the lead's independent assessment, its response to each finding, resolutions and open issues, both verdicts, the reviewed revision and the two HCOM message numbers. Later rounds document follow-up fixes. The records stay in this checkout's Git-ignored feature directory.

On single-Codex teams the lead runs `hco demo --record-review` after each exchange. It accepts one JSON object on standard input with `stage` (`plan` or `final`), `revision`, integer HCOM message event IDs `request` and `reply`, verdicts `lead` and `codex` (each `APPROVED` or `CHANGES`), and nonempty text fields `assessment`, `response` and `resolution`. The active lead must record the exchange while the target and team are still current. HCO checks both HCOM events against the assigned lead and Codex session, their recipients, the reply link, the live snapshot and the structured verdict. Managed teams must also have matching inbox receipts. A conflicting verdict or stale target fails before a round is spent.

For a single reviewer, put one exact line **after** the full explanation in each message. Substitute the stage, full revision from `--check-reviews`, full commit from `git rev-parse HEAD` and the actual verdict.

```text
Lead request      HCO-REVIEW STAGE REVISION BASE
Codex reply       HCO-VERDICT STAGE REVISION BASE VERDICT
```

Use only the text beginning with `HCO-`. See the [agent protocol](templates/PROTOCOL.md#carry-out-the-review) for the managed fields and legacy reply link. Existing sessions retain their old startup instructions. Share the new format with both peers before the next exchange and reconcile any customized local protocol.

**Older records.** HCO preserves earlier exchanges and identifies unverifiable ones in the rebuilt index and stage checks. They still occupy their historical round slots, but cannot supply ordinary approval. Obtain fresh verified rounds, extending the affected stage if necessary. Existing explicit acceptance stays distinct and bound to its own revision and base. A new final acceptance requires a verified final base. These checks assume trustworthy local storage and agent identities. They cannot protect against someone rewriting the underlying database or review files.

On panel teams, HCO derives the panel verdict from the saved results and checks the managed request, reply, revision, seat identities and confirmations. `--reviews` can rebuild a missing `reviews/panel/<stage>/<request-event>/CRITIQUE.md` from the archive. The [design notes](docs/review-panel-plan.md) describe the trade-offs and planned live evaluation.

**Proposed workflow.** The [scope-based review plan](docs/review-convergence-plan.md) describes how future rounds could separate first-run blockers from owned follow-ups. The backlog and qualified approval label are planned features.

## Phase closure

**TL;DR** New features pause after final approval or explicit final acceptance. The lead records outstanding evidence, closes the phase and waits. Answering a question about future work only updates the proposal.

```text
ACTIVE ── final review clears ──> CLOSING
                                    │
                               handoff saved
                                    ↓
                                  CLOSED
                                    ├─ Discuss P1 → save answer, stay closed
                                    └─ Start P1   → separate planning task
```

```bash
hco demo --phase-status
hco demo --proposals P1
hco demo --start-proposal P1 --as demo-p2
hco demo-p2
```

The first two commands only inspect saved work. The third asks for one Enter in your terminal and creates a linked feature. After the last command, ask the new lead to plan P1. The completed feature keeps its own approval history. `--stop` only ends sessions.

**Older features** keep their existing behavior. Review `--phase-status`, save drafts and pending decisions, reconcile outstanding work and [stop the team](#stop-a-team). Run `hco demo --adopt-phase` before a fresh launch. For a legacy feature moving to a panel, launch with `hco demo --coordination managed --panel` and reconcile imported messages. HCO preserves customized protocols. See the [handoff guide](docs/phase-closure-plan.md) for agent commands, migration and recovery.

HCO blocks its own worker launches, new reviews and managed work claims during closure. Agents with direct shell access still need to follow the [protocol](templates/PROTOCOL.md#phase-closure).

## Optional unattended permissions

**TL;DR** Use `--yolo` only in an externally isolated, disposable environment. It disables Claude permission checks and removes both Codex command approval and sandbox protection. This includes the reviewer, whose read-only role is an instruction. Processes can access files and credentials available to your account.

```bash
hco demo -j 2 --yolo
```

This starts an idle team with a two-worker cap. The Claude Code lead and later Claude workers get [`--dangerously-skip-permissions`](https://code.claude.com/docs/en/cli-reference). The independent Claude reviewer also skips checks. Antigravity gets [its native `--dangerously-skip-permissions`](https://antigravity.google/docs/cli/reference/). Codex gets [Codex's `--dangerously-bypass-approvals-and-sandbox`](https://developers.openai.com/codex/cli/reference/), also called `--yolo`. Login, first-use or trust prompts may still appear. Required project approvals and task boundaries still apply.

Check `hco demo -l` for the active mode. Detaching preserves it. A running team cannot switch modes. Exit the team and launch with `--no-yolo` for normal tool settings. HCO never writes command-line overrides into your TOML files.

## Verification

**TL;DR** Run the local integration tests with real Git and tmux. Stand-ins replace HCOM and the agent clients, so the tests do not use agent accounts.

```bash
python3 -B -m unittest discover -s tests -v
```

Tests use disposable directories under Python's temporary directory and a private tmux socket. Set `TMPDIR` to choose a short writable location.
