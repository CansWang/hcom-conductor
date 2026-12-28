# HCOM Conductor

**TL;DR** Start a Claude Code lead, a Codex reviewer and an HCOM dashboard from a Git checkout. Use one command to reopen a feature, jump to a role or launch a fresh worker.

Use `hco` for HCOM Conductor. The existing `hcom-project` command still works. [HCOM](https://github.com/aannoo/hcom) carries messages between interactive agents. The tmux terminal manager keeps their windows alive when you disconnect. Each checkout and feature gets a distinct session, even when different repositories use the same feature name.

## One-line install

**TL;DR** On Linux with curl and Bash, run this once to check prerequisites and install `hco` for your user.

```bash
curl -fsSL https://raw.githubusercontent.com/CansWang/hcom-conductor/main/install.sh | bash
```

This executes the [installer](install.sh) from the main branch. To check without installing, replace `| bash` with `| bash -s -- --check`. To review the script locally first, download it, inspect it and run `bash install.sh --check`.

The installer checks Python 3.9+, Git, tmux, HCOM, Claude Code and Codex. It reports missing or broken commands together and stops before installing Conductor. It prints suggested fixes without running them. After fixing the prerequisites, rerun the same command. Version checks do not verify account access.

On a fresh install, the script clones into `~/.hco` and links `~/.local/bin/hco`. If the directory is missing it creates it. If the shell's command search path (`PATH`) lacks that directory, the script adds a guarded entry to Bash's `.bashrc`, Zsh's `.zshrc`, Fish's `config.fish` or the `.profile` used by sh and Dash. It respects exported `ZDOTDIR` and `XDG_CONFIG_HOME`. Unknown shells and linked profile files get a warning and no profile edit.

Use `| bash -s -- --shell zsh` to override detection, or `| bash -s -- --no-modify-path` to leave profiles alone. Reopen the terminal or run the printed activation command, then try `hco --help`. A repeat install preserves an existing Conductor link. Update a default checkout with `git -C ~/.hco pull --ff-only`.

## Start a feature

**TL;DR** Run `hco` inside a development checkout. The launcher needs Python 3.9 or later, Git, tmux, HCOM, Claude Code and Codex. Install those separately and sign in to both agents before starting a session.

```bash
hco demo "Describe the result you want"
```

First launch finds the checkout root, creates `.hcom-local/` and appends a single `/.hcom-local/` rule to the root `.gitignore` if Git does not already ignore the folder. The rule is visible to Git. Project state stays private to this checkout unless explicitly added. Existing local exclusions, plans and customized templates are preserved. The launcher refuses tracked project state. To prepare a feature without starting any agents, use `hco demo --init`.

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

A worker receives the plan path and revision in a fresh session. The launcher checks the worktree and active windows for that feature. Plan approval, dependencies, review behavior and completion reporting rely on agent instructions. The launcher does not enforce permissions or isolate filesystem access. Coordinate overlapping edits across features. The launcher disables HCOM workspace auto-trust and requests that the Codex workspace-write network override stay disabled.

## Verification

**TL;DR** Run the local integration tests with real Git and tmux. Stand-ins replace HCOM and both agents, so the tests do not use agent accounts.

```bash
python3 -B -m unittest discover -s tests -v
```

Tests use disposable directories under Python's temporary directory and a private tmux socket. Set `TMPDIR` to choose a short writable location.
