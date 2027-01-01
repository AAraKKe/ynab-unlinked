## Running tests

To run tests with coverage, run the `cov` task through uv:

```bash
uv run poe cov
```

It also support passing arguments as you would do with pytest:

```bash
uv run poe cov -k test_name
```

## Writing tests

Tests are written using the `pytest` framework. Make use of the `pytest` parameterization whenever possible to reduce the number of tests to be written.

If you need to have files to read at some point, you can use store them in the `tests/assets` directory. You can read them using the `assets` module in the `tests/helpers` directory.

## Working with timing

Some tests require to work with the current date. To do so, you can use the `today` fixture in the `tests/conftest.py` file. This uses the `freezegun` library to freeze the time to the date provided in the fixture.

```python
def test_something(today: datetime.datetime):
    assert today == datetime.datetime.now()
```

## No flaky tests

A hard rule of the project (`AGENTS.md`): a test passes every time, on every machine and
in any order. A failure that comes and goes is a bug in the test or in the code, and is
fixed at its cause. Rerunning, a longer timeout, a sleep, a skip or a retry marker are not
fixes. What keeps the suite that way:

- **Wait for the thing you read.** After a click, wait for the element or the state that
  only exists once the work is done, then assert. A line drawn before the work ends (a
  "saved" note ahead of a removal that runs off the loop) proves nothing about what comes
  after it. For state with nothing on screen (a file, the store, the config), wait with
  `eventually(lambda: ...)`.
- **`uv run poe races`** runs the web tests with every `run.io_bound` call slowed
  (`YUL_TEST_SLOW_IO=0.05`). A test that reads the page or the disk before the work it
  depends on has finished then fails every time instead of now and then on a busy runner.
  CI runs it on every PR. Run it before pushing a change under `tests/web` or `web/`.
- **A text with a marker checks both.** `should_see("3 new / 7", marker="count-1")` is the
  element marked `count-1` showing that text, itself or in something it holds
  (`tests.helpers.web.User`). NiceGUI's own `User` drops the marker and finds the text
  anywhere on the page, a toast included, so the check returned too early or passed for
  the wrong reason. A text with `kind=` or `content=` is refused.
  The text is looked for as a part: "1 transaction" is in "31 transactions". Where one
  text can hold the other, wait for the whole text, `eventually(lambda: texts(user,
  "tx-head") == "1 transaction")`.
- **A handler that raises fails the test.** NiceGUI logs what a click handler, a timer or
  a background task raises and carries on, so the page can look right while the handler
  died half way. `user` and `guest` keep those exceptions in `user.raised` and fail the
  test that leaves one there; a test about such a failure asserts on `user.raised` and
  clears it. What a handler sends to the browser besides the page (`ui.run_javascript`) is
  in `user.scripts`: assert on it, a script that was never sent leaves nothing on screen.
- **A test ends once the app is done.** The browser fixtures wait for the threads of
  `run.io_bound` before the config and the keychain of the test are undone
  (`finish_background_work`), and fail when one never ends. Still wait for what the app says
  after a save: the file on disk is right a moment before the save is over.
- **No real time, no real machine.** Dates come from `today`, intervals are module
  constants a test patches down, and the autouse fixtures keep every test off the real
  config, keychain, PyPI and disk (`yul_home`, `no_keychain`, `no_newer_yul`,
  `downloads`).
- **No order.** A test sets up what it needs and leaves nothing behind; the suite passes
  in any order.

When a flaky test shows that one of these tools is missing or too weak, the change that
fixes the test adds the tool, a test of the tool, and a line here.

## Nothing real is ever touched

A hard rule of the project. On 2026-11-29 a test ended while the app was still reloading the
config in a thread. The fixtures that kept it off the real config were undone under that
thread, which saved the test's settings and token over the developer's own.

Fixtures cannot keep that promise: they end, threads do not. `tests/helpers/isolation.py`
runs once, as the root conftest is imported, and is never undone:

- `YUL_HOME` is a scratch folder for the process. The `yul_home` fixture sets one per test, and
  its end goes back to that folder.
- The only keychain is one that refuses everything, for subprocesses too. A real one cannot
  be set.
- An audit hook refuses to open, change or remove anything in yul's real folders, from any
  thread, and the run fails even when the app caught the error.

`tests/test_isolation.py` tests each one. A test that has to leave `YUL_HOME` unset may read
the paths yul works out, never use them.

## What a test must do

A test exists to catch a regression in *our* logic. Before writing one, ask what bug it would
catch. If the answer is "none", do not write it.

Never write tests that:

- Assert that a constructor stored its arguments, that a dataclass or pydantic model round-trips,
  or that an enum has its members. That tests the language or the library, not this project.
- Call a function and assert it returned without checking the result.
- Mirror the implementation line by line (asserting the same arithmetic the code performs).
- Mock the very function under test, so the assertion is about the mock.
- Exist only to raise the coverage number. Uncovered lines are a hint of missing behaviour
  tests, not a target in themselves.

Prefer tests that pin down behaviour at a boundary: parsing real-looking input, a matching
decision with a near-miss, an error path a user can hit, a CLI invocation end to end with the
YNAB client stubbed (`ynab_api` fixture).

## Comments

Comments must earn their place. Do not narrate what the code already says (`# create the
parser`, `# assert the result`). Write a comment only for a non-obvious *why*: a bank quirk,
a regression being pinned, a workaround. Test names carry the intent; keep them descriptive.

## Layout and reuse

- The `tests` tree mirrors `src/ynab_unlinked`: `src/ynab_unlinked/pkg/mod.py` is tested from
  `tests/pkg/test_mod.py` (the CLI from `tests/cli/`, its commands from `tests/cli/commands/`). When a test file grows large, split it into a subpackage named after
  the module (`tests/pkg/mod/test_concern.py`) even though `src` has no such package.
- Reuse what exists before writing anything new: fixtures in `tests/conftest.py` (`yul`, `config`,
  `context_obj`, `today`, `ynab_api`), stubs and readers in `tests/helpers/`, factories in
  `tests/factories.py`. Do not re-implement a runner, a stub, or object construction in a test
  module.
- Prefer one parametrized test with descriptive `ids` over several tests that differ only in
  inputs and expected outputs.

## Fixtures and helpers to reach for

- `real_data` (root conftest, autouse) fails the test during which something reached for real
  data (`isolation.refused`).
- `yul_home` (root conftest, autouse) sets `YUL_HOME` to a folder under `tmp_path` for every
  test, so no test reaches the real config, budget copy, preferences or keychain item, even
  without the fixtures below. `keychain.service_name()` follows it; never cache it.
- `downloads` (root conftest, autouse) keeps the search for the files of an import
  (`core.imported_files`) off the real computer, where a file found could be removed:
  Spotlight answers nothing and the only folder searched is the scratch folder it returns.
  A test that removes a file through `yul load` imports a copy under `tmp_path`, never one
  of `tests/assets`.
- `config_files` (root conftest) points every config path into a scratch directory and returns
  the `ConfigFiles` paths. `config` writes the asset for `@pytest.mark.version("V1".."V4")` there
  and yields the version; `"missing"` leaves it empty. Use `"V4"` (the latest) unless the test is
  about migrations. `config_v4` loads it through `get_config()`; `config_v3` reads it as a
  `ConfigV3` without migrating.
  Tests may save, migrate and reset freely; the assets under `tests/assets/config_*` are never
  written to.
- `yul` runs the CLI (`yul("load --show test", input="y\n")`); `ynab_api` stubs the YNAB client
  with one MagicMock per API (`ynab_api.api("transactions")`).
  `ynab_api.refuse_import_ids(*ids)` makes creating transactions answer as YNAB does, which
  never takes an import id twice: the rows sent with one of those ids (a transaction
  imported, then deleted there) come back as duplicates, and so does a row whose id an
  earlier request of the test created in the same account (YNAB holds it: two files of one
  import sharing a row, the same file imported again); the others are created as real
  transactions. Call it, with no ids if none is refused, in every test that sends more than
  one file or imports twice: the bare mock takes anything. It does not change what YNAB
  lists: a second import in a test sets the listing to what the first one created.
  `ynab_api.update_silently(transactions)` makes updating them answer as YNAB does for a
  split adding up to zero: the answer and a listing since a date hold the
  change, and no later delta brings it.
  `ynab_api.refuse_future_dates(today)` makes creating transactions answer as YNAB does to a
  date after that day: it refuses the whole request. Call it in every test with a row after
  today. `answer_scheduled(*scheduled)` is what YNAB has scheduled (nothing by default),
  `scheduled_payees()` what was scheduled, `fail_scheduling(fail)` makes it fail by payee, and
  `ynab_error(detail)` is YNAB refusing a request with the reason it gives.
  `ynab_api.answer_payees(*payees)` sets the payees YNAB lists, none by default.
  `load_entity` registers a stub
  entity as `yul load test`; `today` freezes time to 2025-05-15.
- `tests/factories.py` builds domain and SDK objects: `TransactionFactory`,
  `PendingImportFactory`, `ImportRowFactory`, `TransactionDetailFactory`,
  `ScheduledTransactionFactory`, `AccountFactory`,
  `PlanDetailFactory`. Extend a factory rather than constructing these by hand in a test.
- `tests/helpers/statements.py` holds the bank statement builders and, run as a script,
  regenerates the binary fixtures under `tests/assets/{parsers,bbva,sabadell,cobee}`.
- `isolated_migration_registry` (tests/config) gives a test its own `MigrationEngine` registry.
- `tests/core` has a `client` fixture: a real `Client` whose SDK calls land on `ynab_api`.
- Textual apps are driven with `asyncio.run()` around `app.run_test()` through `run_app` in
  `tests/cli/commands/apps/reconcile/harness.py` (button and row helpers there too). It turns
  animations off and makes the pilot's idle wait poll every 5 ms instead of 20.

## Keeping the suite fast

The whole suite runs in seconds. A test that takes more than a few hundred milliseconds
is almost always waiting for a fixed interval, not working. Measure before you accept it:

- Never wait for a real timer. A view's interval is a module constant (`SYNC_POLL_SECONDS`
  in the home view, `TICK_SECONDS` in net worth) that the test patches down.
- Wait for a condition with `should_see` or `eventually`, never `asyncio.sleep(n)`.
- A timeout under test gets the shortest value that still proves it.
- Prefer `spec=` to `autospec=True` on big classes (a Textual app): autospec builds a mock
  for every attribute, every test.

## Web app tests (`tests/web/`)

- `guest` builds the app through `web.app.build` exactly as `yul app` does, after the config
  fixtures, with the YNAB client stubbed by `ynab_api`; it is a browser without the session
  cookie (for the token guard). `user` is the same browser with the cookie: use it for views.
  Both are `tests.helpers.web.User`, NiceGUI's `User` checking the page every 5 ms for up to
  `WAIT_SECONDS` (10 s) whatever `retries` says: `await user.open("/")`, `user.find(marker=...)`,
  `await user.should_see(...)`. A passing check returns as soon as the page is right, so the
  long ceiling costs nothing; a short one is a guess of how fast a runner is, and flakes. Mark
  elements in the views with `.mark("name")` and find them by marker rather than by text;
  `should_see("text", marker="name")` asks for that text in that element (see "No flaky
  tests").
- After a click that goes to another page, check the address with `await arrived(user, path)`
  (`tests/helpers/web.py`), never `assert user.back_history[-1] == path`: the page is on screen
  one turn of the event loop before the browser has its address, so the assert fails now and
  then on a slow runner.
- Never `user.find(...)` an element you have not waited for: wait for that element, not for
  another one drawn before it. Views read what they need first and draw a page in one go, so
  a page is never half drawn around an `await`.
- `uv run poe races` (`YUL_TEST_SLOW_IO=0.05 pytest tests/web`, also a CI step) delays every
  `run.io_bound` call, as a busy CI runner does. A test that passes only without it reads
  the page before the work it waits for has finished: fix the wait, or the view if it
  draws around an await. A longer delay (`YUL_TEST_SLOW_IO=0.3`) shows the same failures.
- Request every fixture that changes the config or the store before `user`, which loads the
  app state from them. A test that changes the config afterwards calls `state().reload()`.
- `tests/web/conftest.py` resets the `AppState` global for every test, so a sync a view
  started cannot leak its task or error into the next test. `fresh_nicegui()`
  (`tests/helpers/web.py`) wraps NiceGUI's global reset, which otherwise unloads
  `ynab_unlinked` from `sys.modules`.
- `no_newer_yul` (`tests/web/conftest.py`, autouse) keeps every web test from asking PyPI:
  the running yul is the latest. A test about an update patches
  `ynab_unlinked.web.update.latest_version` again (and `run_upgrade`, `app.shutdown`).
- `store_file` (root conftest) is `store_path()` under the scratch `YUL_HOME`. Seed the store
  with `tests.helpers.store.upsert` and `Store.log(..., at=...)` after one empty `Store.sync` so
  `last_sync` is set (the `store` fixture in `tests/web/views/test_home.py`), or through
  `Store.sync` with the `ynab_api` stub answering (`serve()` in `test_networth.py`).
- `statement_day` (`tests/web/conftest.py`, autouse) pins `clock.today()` to 2026-06-01: which
  year a Sabadell row is of, and which rows are scheduled, would change with the calendar. Ask
  for it to write a row after today, never `dt.date.today()`.
- `nicegui.testing.user_plugin` is loaded in the root conftest and `pytest-asyncio` runs with
  `asyncio_mode = "auto"`: web tests are plain `async def` functions.
- Never give an element a class named `xs`, `sm`, `md`, `lg` or `xl`: Quasar hides those
  outside their breakpoint. Small buttons are `button(small=True)` (class `small`).
