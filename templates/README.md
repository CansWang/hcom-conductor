# Local project sessions

**TL;DR** Run `hcom-project my-feature "Describe the feature"` from the development repository. Reopen with `hcom-project my-feature`.

Use `hco -l` to list saved features and `hco -r` to choose a stopped feature for permanent deletion. After selecting the feature, press Enter twice to confirm or Ctrl+C to cancel.

Use `hco my-feature -l` to see the windows or jump to one with `--claude`, `--codex`, `--dashboard` or `--view work-A`. Press Ctrl+b then w to choose a window, or Ctrl+b then d to detach.

Each [review report](PROTOCOL.md#explain-every-review) starts with a short explanation. Each blocker gets a drawing, an example, the consequence of accepting it and a way to check the fix. Use `--check-reviews plan` or `--check-reviews final` to see the current status and any missing explanations.

New features use [managed coordination](PROTOCOL.md#managed-inbox). Check `hco my-feature -l` and `hco my-feature --inbox list`. Old saved features keep legacy coordination until a fresh start with `hco my-feature --coordination managed`. Reattaching cannot migrate an active team. Preserve existing work and resolve uncertain deliveries before proceeding. Never use removal to upgrade.

Opening or reconnecting with `hco my-feature` starts [cooperative checkpoints](PROTOCOL.md#save-and-restore-context) by default. A background process checks every 30 seconds with a 65% preparation threshold. Change it live with `hco my-feature --prepare-threshold 70`. Saved settings take precedence. Use `--context observe` for status only, `-l` to check progress and `--context off` to stop monitoring. These settings persist per feature. Leave built-in compaction enabled. Even `auto` stays in assist mode when the tool cannot protect new input.

If planning stalls, run `hco my-feature --check-reviews plan`. At the ceiling, review the open issues. You can pause, accept that revision with `hco my-feature --accept-plan`, or allow another planning round with `hco my-feature --extend-review plan 1`. Confirm with the displayed revision prefix and a description of the open findings. Ask the lead to resume and recheck. An extension leaves the plan blocked until the team secures approval or you accept a revision. Final reviews still apply.

For a stalled implementation review, check `hco my-feature --check-reviews final`. At the limit, pause, extend with `hco my-feature --extend-review final 1`, or accept the unchanged reviewed implementation with `hco my-feature --accept-final`. Confirm with the final revision prefix and open findings, then have the lead recheck. User acceptance preserves failed tests and the reviewers’ verdicts.

Run `hco my-feature --reviews` to refresh the history of reviews and user decisions. If the team has exited, reopen it with `hco my-feature` and explicitly ask the lead to resume from STATUS.md.

[PROTOCOL.md](PROTOCOL.md) guides the agents. Each feature has its own plan, status, reports, reviews and HCOM history. Local files stay in this checkout. Reinstalling preserves your customized templates and project files.
