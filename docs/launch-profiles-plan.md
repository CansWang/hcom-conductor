# Selectable HCO launch profiles

**TL;DR** Keep `hco demo` as the everyday command. Add `--config heavy.toml` to pick a different local profile. Explicit command-line options win in either order. Launching never edits a TOML file. HCO implements this extension to the [review panel plan](review-panel-plan.md#saved-team-configuration). See the [operator guide](../README.md#launch-profiles).

TOML is a plain-text settings format. A profile is one file of team launch defaults. YOLO lets every agent skip permission checks and disables the Codex sandbox.

## Operator experience

**TL;DR** A named profile replaces the automatic files for one fresh launch. Keep profiles in the checkout's Git-ignored `.hcom-local/` directory.

```text
.hcom-local/
  team.toml            checkout defaults
  demo/team.toml       optional overrides for demo
  heavy.toml           explicitly selected profile
  light.toml           another independent profile
```

Example for `.hcom-local/heavy.toml` (private, owned by the operator, mode 600).

```toml
version = 1
yolo = true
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

```sh
hco demo                                            # automatic files
hco demo --config heavy.toml                        # ask twice about YOLO
hco demo --config heavy.toml -j 2 --no-yolo         # two workers, normal permissions
hco demo -j 2 --no-yolo --config heavy.toml         # identical outcome
hco demo --prepare-threshold 50 --config heavy.toml # change only the threshold
hco demo -l                                         # inspect the running team
```

Each launch example assumes a stopped team. The two `-j 2` examples keep all three reviewers and three rounds per stage. The next fresh launch with `heavy.toml` returns to six slots and asks twice again. A plain launch goes back to automatic selection.

## Resolution rules

**TL;DR** Parse the whole command first. Choose one source of defaults, then apply only explicitly supplied options. Keep false, zero and omitted values distinct.

```text
                        fresh launch
                              |
             +----------------+----------------+
             |                                 |
       --config FILE                    no --config
       only that file             checkout then feature TOML
             |                                 |
             +----------------+----------------+
                              v
        fill missing fields from saved feature settings
           then built-in defaults for remaining gaps
                              |
                    apply explicit flags
                              |
            validate, confirm, recheck, launch
```

1. Accept a single plain `.toml` filename relative to the checkout's `.hcom-local/`, even from a subdirectory. Reject repeated selectors, absolute paths, separators, traversal, links and missing explicit files. Never silently fall back. Retain the existing owner, permissions, size, regular-file, Git-ignore and untracked checks. Continue to support launches without TOML on older Python versions.
2. Without a selector, keep the existing checkout and feature lookup. A missing automatic file is fine. Merge scalar settings and individual context fields. A feature's complete review table replaces the checkout review table as today. With a selector, skip both automatic files entirely, including any saved YOLO choice. Only validate files actually selected.
3. Require `version = 1`, known keys, exact types and valid values. Reject malformed input even if a flag would mask it. Evaluate compatibility such as panel versus coordination on the final choices. Indicate the source and field on errors. Do not execute strings or pass arbitrary client arguments.
4. Apply explicit options last. A command-line roster chooses the chair by order. Keep a configured model when the resulting roster still includes `agy`, unless `--agy-model` overrides it. Drop an inherited model when removing `agy`. Reject an explicit model with no `agy` seat. Keep conflicting explicit switches mutually exclusive.

| TOML field | Command-line equivalent | Validation |
| --- | --- | --- |
| `max_workers` | `-j`, `--max-workers` | Integer ≥ 0. Zero pauses new workers |
| `plan_reviews`, `final_reviews` | `-p`, `-f` or long forms | Positive integers within the repository limit. Preserve extensions and review history |
| `coordination` | `--coordination` | `managed` or `legacy`. Panels require managed coordination |
| `context.mode` | `--context` | `off`, `observe`, `assist`, `auto`. Existing compaction safeguards apply |
| `context.prepare_threshold` | `--prepare-threshold` | Integer 1–100 percent |
| `context.interval` | `--context-interval` | Integer 1–3600 seconds |
| `review.reviewers`, `review.chair` | `--panel` or `--reviewers` | One to three distinct supported reviewers. Chair must hold a seat |
| `review.agy_model` | `--agy-model` | Available direct Gemini model |
| `yolo` | `--yolo`, `--no-yolo` | Boolean. Apply the confirmation rules below |

Keep the team name and task explicit. A reusable file must never issue a new task, approve a review, start a worker, stop or remove a team. Reject `--config` with non-launch commands, including `--init`. Those commands continue to work independently of any profile errors.

## Safety and persistence

**TL;DR** A launch must produce one consistent set of settings across the lead, panel, workers and monitor. Changing a file must never change a running team.

- **Permissions.** If the selected defaults enable YOLO, require the existing two interactive confirmations on every fresh launch, even with explicit `--yolo`. Enter or yes twice enables it. No or an unknown answer at either prompt continues with normal permissions. Treat that outcome as a valid fresh launch. Limit the launcher's current `args.yolo and not yolo` conflict check to reattachment. `--no-yolo` always skips prompting. Explicit `--yolo` with normal defaults retains today's opt-in behavior. Never cache consent.
- **Saved feature settings.** Today `worker_limit()`, `review_counts()` and `hco_context.configure()` persist changes. Do not simply copy profile values into those writers. For profile launches, keep the effective numeric and monitor settings in a private per-run snapshot separate from the saved baseline. Bind it to the checkout, feature and tmux session identity. Use it for worker admission, review gates, prompts, monitor startup/restart and status. Keep the last review requirements available to inspect that run when stopped. Never use an expired run as the next launch's defaults. Preserve existing persistence for ordinary launches without profiles, explicit `--init` settings and deliberate live adjustments. Update the active snapshot when a supported live adjustment succeeds.
- **Coordination.** Apply profile coordination to new features. Preserve an existing feature's inbox mode unless the operator explicitly supplies `--coordination` at a fresh start. Explain a mismatch and show the required command. Mode migration is durable and keeps existing outstanding-work checks. Never let changing profiles invalidate a pending panel, discard messages or rewrite decisions.
- **Active teams.** Plain reattachment reads live settings. Reject `--config` for running teams with instructions to reattach or start fresh. List the selected file, effective values and overrides in `-l` without reopening the file. Older sessions without a snapshot continue to use the existing path.
- **Launch failure.** Resolve and check limits before changing feature settings. Prompt outside locks. Under the existing launch locks, verify the selected inputs, saved baseline and stopped state again before applying settings. On a changed file, concurrent start or failed launch, never reuse consent or leave a snapshot applying to another session.

## Implementation and verification

**TL;DR** Implement the resolver first, then connect the launcher and all consumers. Validate with disposable teams before updating the usage guides. No changes to sizing, review evidence formats or HCOM message payloads are planned.

| Scope | Work and checks |
| --- | --- |
| [hco_panel.py](../hco_panel.py) and [panel tests](../tests/test_panel.py) | Extend `settings()`, `config()`, `permissions()` and live metadata. Test standalone selection, automatic inheritance, invalid and unsafe files, explicit false/zero, chair and model precedence, and both confirmation answers at each prompt |
| [hcom-project](../hcom-project) and [launcher tests](../tests/test_launcher.py) | Add `--config`, share validation, handle fresh launch versus active commands, and resolve runtime limits. Test each flag on both sides of the selector, conflicting flags, persisted baselines, changed files during confirmation, profile switching, launch failures, legacy mode, pending reviews and unmodified TOML bytes |
| [hco_context.py](../hco_context.py) and launcher tests | Resolve the same run settings in `settings()`, `configure()`, monitor start and live updates. Test a restart, later profile edits, a stale snapshot and two concurrent teams with different thresholds |
| [README](../README.md), [local guide](../templates/README.md) and [panel plan](review-panel-plan.md) | Document default and explicit selection, option mapping, one-run versus persistent changes, confirmation behavior, errors and status. Check all example files and commands |

Use an isolated scratch checkout with simulated clients and a private tmux server. Run focused profile tests first, then `python3 -B -m unittest discover -s tests -v` and `git diff --check`. Rehearse switching heavy → light → automatic on the same stopped feature, including a profile omitting worker and context fields. Confirm no overrides leak, required reviews remain enforceable and existing running teams are untouched.
