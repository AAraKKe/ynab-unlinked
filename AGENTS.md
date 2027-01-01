# ynab-unlinked

`yul` is a CLI that imports bank statement exports into YNAB. It parses a file from a bank
("entity"), skips the transactions already in YNAB (by import id), and creates the rest
through the YNAB API. `yul app` serves the same features as a local web app.

## Hard rules

Three rules hold whatever else is going on. None is traded for speed or for a green check.

- **No flaky tests.** A test passes every time, on every machine, in any order, or it is
  broken. One that fails now and then is fixed before anything else merges, never rerun
  until green, skipped, marked, given a longer timeout or a sleep. If it cannot be made to
  fail every time, or cannot be written properly, with the tools the suite has, the tool
  is what is missing: build it in the same change (`tests/AGENTS.md`, "No flaky tests").
- **Tests never reach the yul of the computer they run on.** Not its settings, its budget
  copy or its keychain, whatever a test or a thread it left behind does. It holds for the
  whole process (`tests/helpers/isolation.py`), not by a fixture that is undone when a test
  ends. Never weaken it; a test refused by it is a test to fix.
- **Fix root causes, not consequences.** When something breaks, find why it could break
  and close that, so the whole class of failure is gone: the helper that let the mistake
  through, the check CI did not run, the contract that was not written down. A change that
  only makes this one symptom go away is not a fix.

## Layout

```
src/ynab_unlinked/
  main.py            Typer app entry point (`yul`). Wires the subcommands.
  cli/               Everything only the terminal uses. `__init__.py` builds the Typer `app`.
    commands/        `load` (incl. `load auto`), `config`, `privacy`, `reconcile`, `app`.
                     `apps/` holds the Textual TUI.
    process.py       Pipeline run by every `load <entity>` command.
    setup.py         First-run setup and loading the `YnabUnlinkedContext` for commands.
    context_object.py  `YnabUnlinkedContext`, the options every command shares.
    cli_errors.py    The `yul` command group: a YNAB or network error from any command is
                     one line (worded on `ynab_api/errors.classify`) and exit code 1, not a
                     traceback.
    display.py       Rich console output, prompts and the `CliProgress` spinner.
    utils.py         The token and budget prompts and the transaction tables.
    choices.py       `Choice`, the selectable rows of `yul reconcile`.
  core/              UI independent services shared by the CLI and the web app: importing,
                     reconcile, loader detection, balances and net worth, history, finance
                     (where a period's money came from: income, spending, assets), the plan
                     (those months carried forward), update (a newer yul on PyPI, and how
                     this install is upgraded), imported files (finding the statements of
                     an import on disk and removing them).
                     Never imports typer, rich, textual or nicegui.
  entities/          One package per bank (bbva, cobee, sabadell). `registry.py` discovers
                     their `LoaderSpec`s; `_sniff.py` has helpers for `sniff()`.
  parsers/           Shared file readers (xls, pdf) used by entities.
  activity.py        Activity log entries the CLI writes to the store (`import`, `reconcile`).
  privacy.py         The privacy notice and summary the CLI prints.
  models.py          `Transaction` and import id assignment.
  clock.py           `today()`, the day the rows of a statement are compared with; pin it in tests.
  text.py            `plural`, the one wording helper the CLI and the web app share.
  buckets.py         Net worth `Bucket` and the default bucket of a YNAB account type.
  store/             SQLite copy of the budget's accounts, transactions (split lines too),
                     categories and what they held in past months, synced by server
                     knowledge, plus the activity log. Its schema
                     is `store/migrations/NNNN_*.sql`, one numbered script per step; add the
                     next number, never edit one.
  local_data.py      What yul stores on this machine; shared by `config reset` and the app.
  keychain.py        The YNAB token in the system keychain (`keyring`); `ConfigV4.save/load`
                     move it there and back, the file holds `@keychain` in its place.
  ynab_api/          Thin wrapper around the `ynab` SDK (`Client`). The only SDK caller.
  config/            Versioned config (`ConfigV1`..`ConfigV4`, use `LatestConfig`) with a
                     migration engine. Save through `update_config` / `edit_config` (read
                     again, change, save), never `save()` on a copy loaded earlier; a budget
                     change goes through `switch_budget`. `budget.py` builds the saved
                     `Budget` from YNAB's answer.
  web/               NiceGUI app behind `yul app`, only importable with the `web` extra.
tests/               Mirrors `src`. Fixtures in `tests/assets`, helpers in `tests/helpers`.
typings/             Local stubs ty reads (`environment.extra-paths`) for the untyped parts of
                     pyexcel and html_text.
changelog/           Towncrier fragments, each named after the PR that made it.
.claude/skills/      Project skills. `yul-web-design/` holds the web app's architecture
                     contract (ARCHITECTURE.md) and design (DESIGN.md).
```

## Adding an entity

Import ids follow YNAB's own file import convention, `YNAB:<milliunits>:<date>:<occurrence>`,
so YNAB's matching and its own file imports agree with yul. That is deliberate; do not add
the bank to the id. The id does not name the bank, so one YNAB account should receive
statements from one bank only: two banks feeding the same account can collide on a row of
the same day and amount imported in separate runs, and the second one is skipped as already
imported.

1. Create `src/ynab_unlinked/entities/<name>/` with a parser class implementing the
   `Entity` protocol from `entities/_protocol.py`: `parse(path)` returns
   `list[Transaction]` and raises `ParsingError` naming the line or row it cannot read,
   `name()` returns the entity name, `sniff()` returns a `Match` (confidence and a short
   reason) after reading only the head of the file, and never raises. Options (a language,
   a year) are constructor arguments: the parser never sees the CLI context.
2. Expose a `spec: LoaderSpec` (`entities/registry.py`: key, name, title, input types,
   options, `build`, the command `help`) in the package. `build(options)` binds every option.
   `key` is the package name, used on the command line, in URLs and for the logo
   (`yul load bbva`); `name` is `Entity.name()`, the key of the bank in the config
   (`loaders[name]`, where its account and options are saved). They are the same for new
   banks; BBVA keeps `name="BBVA Credit Card"` (key `bbva`) so existing configs still find
   its account.
   `cli/commands/load.py` generates `yul load <key>` from the spec, one command line option per
   `LoaderOption` (`flags`, `help`), and runs `process_transactions()` from `cli/process.py`;
   `yul load auto` and the web app find the loader through the same `spec`.
3. A value not given on the command line comes from the bank's saved options (Settings ›
   Banks), then from the file (`auto`), as `core.detect.options_for_file` resolves it.
4. Add tests under `tests/entities/`, including `sniff()` on real-looking files and on
   files of the other banks.
5. Optionally add the bank's logo as `src/ynab_unlinked/web/static/logos/<key>.svg`:
   `viewBox="0 0 120 60"`, artwork centered with at least 8% padding on every side, brand
   colours on a white tile, no scripts or external references, `role="img"` and an
   `aria-label` (see "Bank logos" in `.claude/skills/yul-web-design/DESIGN.md`). Without it the app shows a
   monogram.

## Working on the repo

Everything runs through uv. `uv sync` creates `.venv` from `uv.lock` (committed, every
dependency pinned, transitive ones included) with the `dev` group, which pulls in the `web`
extra. `uv run` syncs before running, so a pull that changes the lock needs nothing else.
Tasks are `[tool.poe.tasks]` in `pyproject.toml` (`uv run poe` lists them).

```bash
uv run poe cov               # tests with coverage, accepts pytest args (-k name)
uv run poe races             # web tests with slowed off-loop work: a race fails every time
uv run poe check             # lint + format check + ty (strict on src); check-all for a full report
uv run poe fix               # ruff format + autofix
uv run poe tc-check          # verify a changelog fragment exists for the branch, named after its PR
uv run yul app               # run the web app from the checkout
uv run --with playwright python scripts/readme_screenshots.py  # README screenshots, made-up budget
uv run python scripts/readme_screenshots.py --demo            # the app on that budget, to click around
```

CI runs the checks and both test runs on every PR and on every push to `main`, after `uv sync
--locked`, and the changelog check on every PR in a job of its own, so a missing fragment never
hides whether the tests pass. The "All checks" job passes only when all of them do: it is the
one to require. Nothing pushes commits to a PR from a workflow: GitHub runs no checks on them.
See `tests/AGENTS.md` for test conventions.

## Web app

`yul app` (`web/`, extra `web`) is a NiceGUI app on 127.0.0.1 with a per run session
token. Views call `core/` and `store/`, run blocking work through `run.io_bound`, and read
shared state from `web.state.state()`. `.claude/skills/yul-web-design/ARCHITECTURE.md` is the contract
(names, signatures, activity log shapes); update it in the same change when deviating.
`DESIGN.md` next to it is the visual language: use the `yul-*` classes and the `components`
helpers. Its section 5 lists the frozen rules; the project skill
`.claude/skills/yul-web-design/SKILL.md` (load it before touching `web/`) repeats them with
the building blocks, the test routine and how to look at the app on a scratch home
(`YUL_HOME=/tmp/... uv run yul app`, never the real config; with `YUL_HOME` set the
token goes to a keychain item named after that folder, never the real one).

The app looks for a newer yul on PyPI (`core/update.py`, `web/update.py`; the only call that
is not to YNAB, off with `check_for_updates` in the config) and updates itself with the tool
that installed it, then restarts in place on the same port and session. From a checkout it
never offers to: the install is from source.

## Conventions

- Dependencies are pinned exactly in `pyproject.toml` (`uv add 'name==X.Y.Z'`, or `--dev`
  for the `dev` group) and locked in `uv.lock`; dependabot bumps both in the same PR.
- Import SDK names from the package root: `from ynab import TransactionDetail`.
- Every PR needs a changelog fragment in `changelog/` named `<pr-number>.<type>.md`, a single
  line describing the change for users. The number is not optional: the release notes link
  every entry to the PR that made it, and a fragment named `+<slug>.<type>.md` builds an entry
  without one. The PR number only exists once the PR is open, so the order is: commit the
  fragment as `+<slug>.<type>.md`, push, open the PR, then `git mv` it to
  `<pr-number>.<type>.md` and push again. Do it in the same sitting, before asking for a
  review. `uv run poe tc-check` (CI runs it on every PR) fails while a `+` fragment is left.
  One PR can have several fragments of different types, all with its number. Types:
  - `added`: new feature.
  - `improved`: new behaviour in an existing feature.
  - `bugfix`: undesired behaviour corrected.
  - `removed`: feature removed (should have been `deprecated` in a previous release).
  - `deprecated`: feature still present but warns about removal.
  - `bumped`: dependency updates. A dependabot PR carries none: `poe release` writes the ones
    of the bumps merged since the last release.
  - `doc`: documentation changes.
  - `contrib`: contributor experience (tests, checks, CI, tooling).
  - `misc`: anything that fits nowhere else.
- Releases: `uv run poe release X.Y.Z [-m MESSAGE]` from an up to date `main` opens the
  release PR: branch `release-X.Y.Z`, `uv version X.Y.Z` (the version lives in
  `pyproject.toml`; `__about__.py` reads it from the installed metadata), `uv run poe
  tc-build`, commit, push, `gh pr create`. The changelog build must stay the LAST change of
  the release branch (the release workflow refuses a tag while a fragment is pending). Merge,
  then push a signed, annotated `yul-X.Y.Z` tag on the merge commit (`origin/main`, not the
  local checkout) with the command the release PR gives. The release workflow checks the tag
  against `uv version`, runs the checks and tests, then `uv build` and publishes to PyPI.
