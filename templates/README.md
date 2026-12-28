# Local project sessions

**TL;DR** Run `hcom-project my-feature "Describe the feature"` from the development repository. Reopen with `hcom-project my-feature`.

Use `hco -l` to list saved features and `hco -r` to choose a stopped feature for permanent deletion. After selecting the feature, press Enter twice to confirm or Ctrl+C to cancel.

Use `hco my-feature -l` to see the windows or jump to one with `--claude`, `--codex`, `--dashboard` or `--view work-A`. Press Ctrl+b then w to choose a window, or Ctrl+b then d to detach.

If planning stalls, run `hco my-feature --check-reviews plan`. At the ceiling, review the open issues. You can pause, accept that revision with `hco my-feature --accept-plan`, or allow another planning round with `hco my-feature --extend-review plan 1`. Confirm with the displayed revision prefix and a description of the open findings. Ask the lead to resume and recheck. An extension leaves the plan blocked until the team secures approval or you accept a revision. Final reviews still apply.

Run `hco my-feature --reviews` to refresh the history of reviews and user decisions. If the team has exited, reopen it with `hco my-feature` and explicitly ask the lead to resume from STATUS.md.

[PROTOCOL.md](PROTOCOL.md) guides the agents. Each feature has its own plan, status, reports, reviews and HCOM history. Local files stay in this checkout. Reinstalling preserves your customized templates and project files.
