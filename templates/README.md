# Local project sessions

**TL;DR** Run `hcom-project my-feature "Describe the feature"` from the development repository. Reopen with `hcom-project my-feature`.

For a [review panel](PROTOCOL.md#review-panel) on a fresh managed feature, use `hco my-feature --panel`. Save checkout settings in `.hcom-local/team.toml` or per-feature overrides in `.hcom-local/my-feature/team.toml`. Each needs `version = 1`. A saved `yolo = true` requires two confirmations each fresh launch. Answer no at either prompt or pass `--no-yolo` to run with normal permissions once. Use `-l` to check the live team.

Choose providers independently on a fresh launch with `hco my-feature --lead codex --workers claude --task-worker Tests codex --reviewers codex,claude`. The first reviewer chairs. In a team card use `[lead]`, `[workers]`, optional `[workers.tasks.Tests]` and one `[[review.seats]]` entry per reviewer. Set `provider` in each, give seats distinct `id` values and select `review.chair` by ID. Multiple seats can use the same provider. Use the exact window names from `-l` to tell them apart.

**Gemini version check.** Each fresh Gemini launch uses `curl` to verify that `agy --version` matches the [latest stable release](https://github.com/google-antigravity/antigravity-cli/releases/latest) exactly, even in YOLO mode. A mismatch, failed lookup or unverified version stops launch. Run `agy update` if behind. If offline, retry later or choose `--reviewers codex,claude`. HCO also blocks versions below 1.5.31 because of [excessive disk writes](https://discuss.ai.google.dev/t/antigravity-ssd-tearout-issue/213525). Existing sessions stay open.

For the default three-reviewer panel, Gemini chairs, Codex reviews and a separate Claude session reviews independently. Use `agy models` to check availability and `--agy-model` to select a direct model. Use `--reviewers codex,agy` for a two-person panel chaired by Codex or `--reviewers codex,claude` to omit Gemini. Reconnecting keeps the existing roster. Use `hco my-feature -v agy` to visit Gemini and `hco my-feature --panel-action status` to inspect the round. The review chair sends one linked summary. The full recommendation and dissent live in `reviews/panel/<stage>/<request-event>/CRITIQUE.md` inside the feature folder.

To pin a role on a fresh launch, set `family`, `version` and `effort` as strings in `[models.worker]`, `[models.lead]`, `[models.review_claude]`, `[models.review_codex]` or `[models.review_agy]`. For example, `hco my-feature --role-model worker opus 5.6 high` pins later workers for this team. Use `hco my-feature -l` to see the resolved choices. Even `latest` stays fixed until the next fresh team.

To select a different profile on a fresh start, save a private file such as `.hcom-local/heavy.toml` and run `hco my-feature --config heavy.toml`. This loads only that file. Flags win in either order, so `-j 2 --config heavy.toml` and `--config heavy.toml -j 2` both give this run two worker slots. The same applies to review counts, context settings and reviewer choices. Use `--no-yolo` for one run with normal permissions. Reconnect without `--config`.

Use `hco -l` to list saved features and `hco -r` to choose a stopped feature for permanent deletion. After selecting the feature, press Enter twice to confirm or Ctrl+C to cancel.

Use `hco my-feature -l` to see the windows or jump to one with `--claude`, `--codex`, `--dashboard` or `--view work-A`. Press Ctrl+b then w to choose a window, or Ctrl+b then d to detach.

Even the first worker needs a passing plan check. The lead and worker checkouts must both include the reviewed or explicitly accepted starting commit in their history. For single Codex teams, follow the [review message format](PROTOCOL.md#carry-out-the-review). A historical exchange with no proof remains readable. Request fresh verification and extend the affected stage if necessary.

Each [review report](PROTOCOL.md#explain-every-review) starts with a short explanation. Each blocker gets a drawing, an example, the consequence of accepting it and a way to check the fix. Use `--check-reviews plan` or `--check-reviews final` to see the current status and any missing explanations.

New features use [managed coordination](PROTOCOL.md#managed-inbox). Check `hco my-feature -l` and `hco my-feature --inbox list`. Old saved features keep legacy coordination until a fresh start with `hco my-feature --coordination managed`. Reattaching cannot migrate an active team. Preserve existing work and resolve uncertain deliveries before proceeding. Never use removal to upgrade.

Opening or reconnecting with `hco my-feature` starts [cooperative checkpoints](PROTOCOL.md#save-and-restore-context) by default. A background process checks every 30 seconds with a 65% preparation threshold. Change it live with `hco my-feature --prepare-threshold 70`. Saved settings take precedence. Use `--context observe` for status only, `-l` to check progress and `--context off` to stop monitoring. Live changes persist per feature. Profile launch settings last for one run. Leave built-in compaction enabled. Even `auto` stays in assist mode when the tool cannot protect new input.

If planning stalls, run `hco my-feature --check-reviews plan`. At the ceiling, review the open issues. You can pause, accept that revision with `hco my-feature --accept-plan`, or allow another planning round with `hco my-feature --extend-review plan 1`. Check the action, then press Enter once to confirm or Ctrl+C to cancel. HCO saves the revision and findings automatically. Ask the lead to resume and recheck. An extension leaves the plan blocked until the team secures approval or you accept a revision. Final reviews still apply.

For a stalled implementation review, check `hco my-feature --check-reviews final`. At the limit, pause, extend with `hco my-feature --extend-review final 1`, or accept the unchanged reviewed implementation with `hco my-feature --accept-final`. Check the action, then press Enter once to confirm or Ctrl+C to cancel. HCO saves the revision and findings automatically. Have the lead recheck after confirmation. User acceptance preserves failed tests and the reviewers’ verdicts.

Use `hco my-feature --diagnose` to see pending coordination work and `hco my-feature --recover` to request safe reminders. In assist or auto mode the monitor checks idle handoffs automatically. Reminders never grant permission or count as review confirmations.

Use `hco --backlog` to browse deferred proposals across saved features. Choose a row for details. Press Enter to go back, or for a closed phase, enter a new feature name and confirm to prepare that proposal for planning. Launch the new team separately with `hco NAME`.

[Phase closure](PROTOCOL.md#phase-closure) applies to new features. Run `hco my-feature --phase-status` to see the handoff. CLOSING means the lead still needs to settle evidence. CLOSED means a reply only updates the record. Use `hco my-feature --proposals` or `hco my-feature --proposals P1` even after shutdown. To select that item, run `hco my-feature --start-proposal P1 --as next-feature`, check the scope and press Enter. Open `hco next-feature` and ask for planning. For an older saved feature, reconcile outstanding work and local instructions, stop cleanly, then run `hco my-feature --adopt-phase` before starting fresh.

If exactly one reviewer window is gone, inspect `hco my-feature -l`. From an operator terminal preview `hco my-feature --replace-reviewer review --dry-run`, using the exact missing role. Omit `--dry-run` and press Enter to confirm. Check for unfinished jobs first. An interrupted review needs a fresh request. Completed rounds remain intact.

Run `hco my-feature --reviews` to refresh the history of reviews and user decisions. If the team has exited, reopen it with `hco my-feature` and explicitly ask the lead to resume from STATUS.md.

[PROTOCOL.md](PROTOCOL.md) guides the agents. Each feature has its own plan, status, reports, reviews and HCOM history. Local files stay in this checkout. Reinstalling preserves your customized templates and project files.
