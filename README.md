# HCOM Conductor

**TL;DR** Start a Claude Code lead, a Codex reviewer and an HCOM dashboard from a Git checkout. Use one command to reopen a feature, jump to a role or launch a fresh worker.

Use `hco` for HCOM Conductor. The existing `hcom-project` command still works. [HCOM](https://github.com/aannoo/hcom) carries messages between interactive agents. The tmux terminal manager keeps their windows alive when you disconnect. Each checkout and feature gets a distinct session, even when different repositories use the same feature name.

## One-line install

**TL;DR** On Linux, paste this line once to install `hco` for your user. It needs Git and uses the public repository without a GitHub login.

```bash
git clone https://github.com/CansWang/hcom-conductor ~/.hco && mkdir -p ~/.local/bin && ln -s ~/.hco/hcom-project ~/.local/bin/hco
```

Check with `hco --help`. If your shell cannot find it, add `export PATH="$HOME/.local/bin:$PATH"` to your shell profile and reopen the terminal. To update this installation, run `git -C ~/.hco pull --ff-only`.

Already using `hcom-project`? Keep your existing checkout and add the short name with `ln -s "$(command -v hcom-project)" ~/.local/bin/hco` instead.

## Start a feature

**TL;DR** Run `hco` inside a development checkout. The launcher needs Python 3.9 or later, Git, tmux, HCOM, Claude Code and Codex. Install those separately and sign in to both agents before starting a session.

```bash
hco demo "Describe the result you want"
```

First launch finds the checkout root, creates `.hcom-local/` and appends a single `/.hcom-local/` rule to the root `.gitignore` if Git does not already ignore the folder. The rule is visible to Git. Project state stays private to this checkout unless explicitly added. Existing local exclusions, plans and customized templates are preserved. The launcher refuses tracked project state. To prepare a feature without starting any agents, use `hco demo --init`.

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
