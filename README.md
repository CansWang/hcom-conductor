# HCOM Conductor

**TL;DR** After [installation](#one-line-install), open a terminal anywhere inside the Git repository you want to work on and run this command.

```bash
hco demo
```

You’ll land in the Claude Code lead window. Conductor also opens an independent Codex reviewer and an [HCOM](https://github.com/aannoo/hcom) dashboard. HCOM carries messages between agents. The tmux terminal manager keeps their windows alive.

A name alone opens a fresh team **without sending either agent a task**. After local setup, type your request in Claude. Even with a saved plan, a fresh team waits for you to ask it to resume. Reattaching to a running team leaves its current work alone.

Once assigned, the lead coordinates planning, independent review, authorized implementation and final checks. The lead is instructed to report the outcome and how you can verify it, then wait for your next request. This ends the task and leaves the windows open.

Press **Ctrl+b**, release, then press **w** to choose a window or **d** to detach. Run `hco demo` again to reconnect. Use a different name for each feature.

## Optional unattended permissions

**TL;DR** Use `--yolo` only in an externally isolated, disposable environment. It disables Claude permission checks and removes both Codex command approval and sandbox protection. This includes the reviewer, whose read-only role is an instruction. Processes can access files and credentials available to your account.

```bash
hco demo -j 2 --yolo
```

This starts an idle team with a two-worker cap. The Claude Code lead and later Claude workers get [`--dangerously-skip-permissions`](https://code.claude.com/docs/en/cli-reference). The reviewer gets [Codex's `--dangerously-bypass-approvals-and-sandbox`](https://developers.openai.com/codex/cli/reference/), also called `--yolo`. Login, first-use or trust prompts may still appear. Required project approvals and task boundaries still apply.

Check `hco demo -l` for the active mode. Detaching preserves it. A running team cannot switch modes. Exit the entire team and launch without `--yolo` to restore your normal tool settings. Conductor never saves this choice in the feature folder.

## Quick example

**TL;DR** To give Claude a task directly from the terminal, include the request the first time you start a feature. Try this in any repository.

```bash
hco test-guide "Find the test commands for this repository. Ask Codex to verify them, then summarize without running tests or editing code."
```

From another terminal in the same checkout, run `hco test-guide -l` to see the team or `hco test-guide --codex` to talk to the reviewer. Reopen with `hco test-guide` alone. The quoted request is only for a new feature.

First launch creates `.hcom-local/` at the repository root. If Git does not already ignore that folder, Conductor adds one `/.hcom-local/` line to `.gitignore`. The plan lives at `.hcom-local/test-guide/PLAN.md`. To prepare files without starting agents, use `hco demo --init`.

## One-line install

**TL;DR** On Linux with curl and Bash, run this once to check prerequisites and install `hco` for your user.

```bash
curl -fsSL https://raw.githubusercontent.com/CansWang/hcom-conductor/main/install.sh | bash
```

This executes the [installer](install.sh) from the main branch. To check without installing, replace `| bash` with `| bash -s -- --check`. To review the script locally first, download it, inspect it and run `bash install.sh --check`.

The installer checks Python 3.9+, Git, tmux, HCOM, Claude Code and Codex. It reports missing or broken commands together and stops before installing Conductor. It prints suggested fixes without running them. After fixing the prerequisites, rerun the same command. Version checks do not verify account access.

On a fresh install, the script clones into `~/.hco` and links `~/.local/bin/hco`. If the directory is missing it creates it. If the shell's command search path (`PATH`) lacks that directory, the script adds a guarded entry to Bash's `.bashrc`, Zsh's `.zshrc`, Fish's `config.fish` or the `.profile` used by sh and Dash. It respects exported `ZDOTDIR` and `XDG_CONFIG_HOME`. Unknown shells and linked profile files get a warning and no profile edit.

Use `| bash -s -- --shell zsh` to override detection, or `| bash -s -- --no-modify-path` to leave profiles alone. Reopen the terminal or run the printed activation command, then try `hco --help`. A repeat install preserves an existing Conductor link. Update a default checkout with `git -C ~/.hco pull --ff-only`.

Sign in to Claude Code and Codex before starting a session. Existing `hcom-project` installations also support the examples above using the longer command name.

## Set review rounds

**TL;DR** Run this from your Git checkout for two planning rounds, three final rounds and up to two workers. The team waits for your task.

```sh
hco demo -p 2 -f 3 -j 2
```

Use `-p` (`--plan-reviews`) and `-f` (`--final-reviews`) independently. Each defaults to one and accepts positive integers. Either flag turns on recorded checks for both stages. Settings persist per feature under `.hcom-local/demo/reviews/required.json`. Omitted settings keep their saved values. Exit the team before changing them. Use `--init` to save settings without starting agents. A checkout may set a maximum per stage in `.hcom-local/.review-limit`.

One round includes the lead's assessment and a distinct Codex response to a linked review request. Early approval never skips remaining rounds. Change requests count as rounds, but both reviewers must approve the latest version to pass. If fixes require extra reviews, the repository's limit still applies. At the limit the lead reports blockers. Use a separate feature name for a new task.

```sh
hco demo -l                       # recorded progress in a running team
hco demo --check-reviews plan     # required before worker launch
hco demo --check-reviews final    # includes the plan check
```

The lead runs the checks before and after each review. A check prints the current revision and exits with a nonzero status while blocked. The planning revision identifies PLAN.md. The final revision also covers the Git index, tracked changes and non-ignored untracked files. Ignored artifacts and changes inside submodules need separate evidence. A new planning round resets final progress.

The launcher checks saved verdicts before starting a worker when you set either review count or when a record exists. The lead must check the final result before reporting completion.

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
  required.json             present when you set review counts
```

Run `hco demo --reviews` to refresh the index, restore missing round pages and print the index path without starting agents. HCO preserves existing round pages. A revised plan marks earlier final rounds as superseded and keeps their original numbers. Older records without full text label the missing sections explicitly.

Each page shows the original request, Codex comments, the Claude lead's independent assessment, its response to each finding, resolutions and open issues, both verdicts, the reviewed revision and the two HCOM message numbers. Later rounds document follow-up fixes. The records stay in this checkout's Git-ignored feature directory.

The lead runs `hco demo --record-review` after each exchange. It accepts one JSON object on standard input with `stage` (`plan` or `final`), `revision`, integer HCOM message event IDs `request` and `reply`, verdicts `lead` and `codex` (each `APPROVED` or `CHANGES`), and nonempty text fields `assessment`, `response` and `resolution`. HCO copies both messages from this feature's HCOM database and refuses missing messages. It trusts the lead to cite the correct exchange and report accurate verdicts. Recording depends on the lead running the command.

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

If either limit is full, `--worker` exits with an explanation. The lead tracks pending tasks in `STATUS.md` and retries when capacity is available. There is no background queue. Direct launches outside Conductor bypass these checks.

## Monitor and reconnect

**TL;DR** Omit the request to reattach. To choose a running window, use a role flag. Monitoring commands never start agents.

```bash
hco demo
hco demo -l
hco demo --claude
hco demo --codex
hco demo --dashboard
hco demo -v work-A
```

Inside tmux, press Ctrl+b and then w for the window picker, l to toggle windows, or d to detach. Complete any login and trust prompts in the appropriate window. Clients sharing a tmux session share its selected window. Reattaching does not restart an individual closed agent. If the entire session ends, the next ordinary launch starts new agents using the saved files. Keep the helper checkout in place while using its symbolic link.

## Plan, delegate and review

**TL;DR** The lead owns one plan. Codex critiques it. Approved independent tasks can run in separate Git worktrees. Both original sessions review the integrated result.

```text
.hcom-local/
  PROTOCOL.md           instructions shared across features
  PLAN.template.md      starting point for new plans
  README.md             local usage
  my-feature/
    PLAN.md             shared specification and dependencies
    STATUS.md           assignments, decisions and approvals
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

## Verification

**TL;DR** Run the local integration tests with real Git and tmux. Stand-ins replace HCOM and both agents, so the tests do not use agent accounts.

```bash
python3 -B -m unittest discover -s tests -v
```

Tests use disposable directories under Python's temporary directory and a private tmux socket. Set `TMPDIR` to choose a short writable location.
