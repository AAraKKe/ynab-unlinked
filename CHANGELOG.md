# Release notes

Welcome to the official ledger for `ynab-unlinked`! Just like you meticulously track your transactions, we keep a detailed account of every change we make to the project. Here you'll find a transparent record of new features hitting the market, bugs we've written off, and all the behind-the-scenes investments in our codebase.

To help us keep our books in order, these release notes are automatically generated using the wonderful [Towncrier](https://github.com/twisted/towncrier).

<!-- towncrier release notes start -->

## ynab-unlinked 1.7.0 (2027-01-01)

### Polished Until It Shines
* [[#199](https://github.com/AAraKKe/ynab-unlinked/issues/199)] When YNAB refuses something, the app and the command line show the reason it gives instead of only "400: Bad Request".

### Bugs Squashed, Peace Restored
* [[#196](https://github.com/AAraKKe/ynab-unlinked/issues/196)] A payee or a category renamed in YNAB takes its new name in every transaction yul shows, not only in the ones changed since.
* [[#199](https://github.com/AAraKKe/ynab-unlinked/issues/199)] Importing a statement with rows dated after today no longer fails: those rows are created in YNAB as scheduled transactions on their date, unless an equal one is there already, and the rest of the file is imported as usual.
* [[#195](https://github.com/AAraKKe/ynab-unlinked/issues/195)] Reconcile no longer keeps listing a split that adds up to zero once it is reconciled, in yul or in YNAB.

### Under the Hood Upgrades
* [[#194](https://github.com/AAraKKe/ynab-unlinked/issues/194)] Bump docutils from 0.23 to 0.23.1
* [[#184](https://github.com/AAraKKe/ynab-unlinked/issues/184)] Bump lxml-html-clean from 0.4.6 to 0.4.7
* [[#192](https://github.com/AAraKKe/ynab-unlinked/issues/192)] Bump softprops/action-gh-release from 3.0.5 to 3.0.6 in the github-actions group
* [[#198](https://github.com/AAraKKe/ynab-unlinked/issues/198)] Bump the python-dependencies group across 1 directory with 8 updates

## ynab-unlinked 1.6.0 (2026-12-08)

### On the Chopping Block (Use at your own risk!)
* [[#181](https://github.com/AAraKKe/ynab-unlinked/issues/181)] `yul reconcile` lists every transaction not reconciled, so `--all` and `--buffer` do nothing anymore and will be removed.

### Polished Until It Shines
* [[#185](https://github.com/AAraKKe/ynab-unlinked/issues/185)] The Plan splits what is left over each month between investing and saving, each with its own slider, and says when the goal fills from what you save; every figure next to a slider can be typed instead of dragged, and one out of reach is said as it is typed.

### Bugs Squashed, Peace Restored
* [[#185](https://github.com/AAraKKe/ynab-unlinked/issues/185)] Buttons that cannot be pressed yet, such as Save before anything is typed, look it: they are dimmer than before.
* [[#181](https://github.com/AAraKKe/ynab-unlinked/issues/181)] Reconcile always lists every transaction not reconciled, whatever its date: rows older than the last reconciliation were hidden while the sidebar still counted them, and the sidebar and Home now count only the cleared ones that can be reconciled.

### For the Builders: Dev Experience Upgrades
* [[#179](https://github.com/AAraKKe/ynab-unlinked/issues/179)] The tests cannot touch the settings, the budget copy or the keychain of the computer they run on, not even from work that outlives a test: the isolation is of the whole run and is never undone.

## ynab-unlinked 1.5.1 (2026-11-29)

### Bugs Squashed, Peace Restored
* [[#175](https://github.com/AAraKKe/ynab-unlinked/issues/175)] The web app shows the history of any category you click in Spending, with this month as a faded bar when it is the range: steady and variable ones only showed the months of the range.

### Under the Hood Upgrades
* [[#169](https://github.com/AAraKKe/ynab-unlinked/issues/169)] Bump astral-sh/setup-uv from 10.3.3 to 10.4.0 in the github-actions group across 1 directory
* [[#174](https://github.com/AAraKKe/ynab-unlinked/issues/174)] Bump the python-dependencies group across 1 directory with 8 updates

### For the Builders: Dev Experience Upgrades
* [[#177](https://github.com/AAraKKe/ynab-unlinked/issues/177)] The tests run on every dependency update and on every push to `main`: the changelog check is a job of its own, and `poe release` writes the notes of dependabot's PRs instead of a workflow pushing them to the PR, where no check ran on them.

## ynab-unlinked 1.5.0 (2026-11-23)

### Polished Until It Shines
* [[#171](https://github.com/AAraKKe/ynab-unlinked/issues/171)] The panel under the Months chart lists every payee, category or account behind Income, Spending or Growth (pick one on the waterfall) and their transactions, and an "i" explains what each counts.
* [[#168](https://github.com/AAraKKe/ynab-unlinked/issues/168)] When YNAB does not take rows of an import because a transaction imported before was deleted there, the Import's Done step and `yul load` now list those rows and say why, and the app lets you stop importing them for good, one by one or all at once.

### Bugs Squashed, Peace Restored
* [[#168](https://github.com/AAraKKe/ynab-unlinked/issues/168)] A row that two files of one import have for the same account is sent to YNAB once, with the first file, instead of being sent again and turned away as a duplicate.
* [[#167](https://github.com/AAraKKe/ynab-unlinked/issues/167)] Net worth › Movers puts "Change" over the change figure, shows that it is Your money + Growth, and says under each account what it holds now.
* [[#171](https://github.com/AAraKKe/ynab-unlinked/issues/171)] The net worth figure on Home and Net worth counts up as it appears again.

### For the Builders: Dev Experience Upgrades
* [[#171](https://github.com/AAraKKe/ynab-unlinked/issues/171)] Web tests fail when a click handler, a timer or a background task of the app raised, instead of passing on a page that still looks right.

## ynab-unlinked 1.4.0 (2026-11-15)

### Fresh Out of the Feature Oven
* [[#162](https://github.com/AAraKKe/ynab-unlinked/issues/162)] After an import, yul offers to remove the statement files from your computer, in the app (a dialog with "Don't ask again") and in `yul load` (yes, no, always, never); only a file with exactly the bytes that were imported is removed, Home's recent activity lists what went, and Settings › Data & privacy or `yul config set imported_files` change the choice.

### Polished Until It Shines
* [[#163](https://github.com/AAraKKe/ynab-unlinked/issues/163)] A category in Spending draws how its months spread in up to twenty slices instead of six: the most that leave no more than three of them empty, so the shape shows.
* [[#163](https://github.com/AAraKKe/ynab-unlinked/issues/163)] Hovering a month in Net worth, Cash flow or a category of Spending shows the note written on that month in YNAB.
* [[#160](https://github.com/AAraKKe/ynab-unlinked/issues/160)] The app looks for a new version every half hour instead of once a day, so an open app offers a release within the hour it came out.
* [[#161](https://github.com/AAraKKe/ynab-unlinked/issues/161)] The Import tables list only the rows to import or to check: a switch next to the steps, on by default and remembered, hides the rows already in YNAB or left out and counts them under each table.

### For the Builders: Dev Experience Upgrades
* [[#164](https://github.com/AAraKKe/ynab-unlinked/issues/164)] No flaky tests and root causes over consequences are now hard rules in AGENTS.md; CI runs the web tests a second time with slowed off-loop work (`uv run poe races`) so a test that reads the page too early fails every time, and a text checked with a marker is now checked in that element.

## ynab-unlinked 1.3.4 (2026-11-12)

### Polished Until It Shines
* [[#157](https://github.com/AAraKKe/ynab-unlinked/issues/157)] Money coming in now reads with a + in green wherever transactions are listed (import review, rows left out, reconcile, an account's last transactions, `yul load` and `yul reconcile`), so a refund no longer hides among the spending.

### Bugs Squashed, Peace Restored
* [[#156](https://github.com/AAraKKe/ynab-unlinked/issues/156)] Imports no longer go to a bank's saved account once it is closed or deleted in YNAB: `yul load` and the app ask for another account (`--yes` stops with an error), and Settings › Banks points it out.

## ynab-unlinked 1.3.3 (2026-11-11)

### Polished Until It Shines
* [[#153](https://github.com/AAraKKe/ynab-unlinked/issues/153)] Net worth calls what an account changed by on its own Growth instead of Assets, and the "i" next to Return explains, step by step, how Return and Growth can point different ways.
* [[#154](https://github.com/AAraKKe/ynab-unlinked/issues/154)] Spending: a category is lumpy when it has an expense in few of its months (fewer than 2 of 5), whatever each one costs, so a yearly subscription with one stray purchase or something bought now and then is no longer called spiky. Spiky is now a category that keeps coming with some months far bigger than the rest.

### Bugs Squashed, Peace Restored
* [[#153](https://github.com/AAraKKe/ynab-unlinked/issues/153)] Net worth Movers shows the return of an account that was emptied during the range, such as stock sold and moved out, marked with * when it covers only part of the range.
* [[#152](https://github.com/AAraKKe/ynab-unlinked/issues/152)] The cash flow chart names what pushed a month's income and its spending each over its own bar, no longer only the income when both were high, and its tooltip says what stood out.

## ynab-unlinked 1.3.2 (2026-11-11)

### Bugs Squashed, Peace Restored
* [[#150](https://github.com/AAraKKe/ynab-unlinked/issues/150)] After an update the app could draw new pages with the stylesheet of the version before, which the browser kept for up to an hour (the Plan page of 1.3.0 looked unstyled). The browser no longer keeps a copy of the app's files.

## ynab-unlinked 1.3.1 (2026-11-11)

### Bugs Squashed, Peace Restored
* [[#148](https://github.com/AAraKKe/ynab-unlinked/issues/148)] Updating from the app works right after a release: an update started within ten minutes of installing or upgrading yul said "already at latest version" and kept the old one, because pip was reading a list of releases it had saved before the new one came out.

## ynab-unlinked 1.3.0 (2026-11-11)

### Fresh Out of the Feature Oven
* [[#146](https://github.com/AAraKKe/ynab-unlinked/issues/146)] New Plan page under Finances: net worth and your goal in the years ahead, starting from what your last months measured (income, spending, where your saving goes, what your assets return), with sliders to try another future against it. The budget copy now keeps what each category held in the last 36 months, so the first sync after the update asks YNAB for those months.

### For the Builders: Dev Experience Upgrades
* [[#145](https://github.com/AAraKKe/ynab-unlinked/issues/145)] The tag command in the release PR makes a signed, annotated tag on `origin/main`, and only once `origin/main` has the new version.

## ynab-unlinked 1.2.0 (2026-11-11)

### Fresh Out of the Feature Oven
* [[#142](https://github.com/AAraKKe/ynab-unlinked/issues/142)] The app tells you when a newer yul is out: an **Update** button shows next to the version in the sidebar, and a click updates yul with the tool that installed it (uv, pipx or pip) and restarts it in the same tab. It asks PyPI once a day, sends nothing about you, and Settings › Data & privacy turns it off.

### Polished Until It Shines
* [[#139](https://github.com/AAraKKe/ynab-unlinked/issues/139)] Import: a row that was probably matched in YNAB with a transaction you entered by hand is tagged "may be in YNAB" and held back until you import it anyway or leave it out, a legend above the rows says what each tag means, and what an import creates is kept in the budget copy at once so later matches are recognised.

### Bugs Squashed, Peace Restored
* [[#139](https://github.com/AAraKKe/ynab-unlinked/issues/139)] Net worth › Months: a click anywhere outside the chart and the month's panel goes back to the whole range, not only a click on the card's empty space.
* [[#140](https://github.com/AAraKKe/ynab-unlinked/issues/140)] Spending: with a category open in the chart's place, a click on a group or a word of How it moves brings the chart back with the dots of that filter, instead of waiting for the back arrow.

### Under the Hood Upgrades
* [[#131](https://github.com/AAraKKe/ynab-unlinked/issues/131)] Bump the github-actions group across 1 directory with 2 updates
* [[#135](https://github.com/AAraKKe/ynab-unlinked/issues/135)] Bump the python-dependencies group across 1 directory with 11 updates

### For the Builders: Dev Experience Upgrades
* [[#141](https://github.com/AAraKKe/ynab-unlinked/issues/141)] `src` is type checked with ty instead of pyright, with the same strictness where ty has a matching rule.
* [[#139](https://github.com/AAraKKe/ynab-unlinked/issues/139)] Tests wait for the address of a page they navigated to: reading it right after the page showed failed now and then on a slow CI runner.
* [[#143](https://github.com/AAraKKe/ynab-unlinked/issues/143)] The test that runs `python -m ynab_unlinked` passes on GitHub too, where the help comes out in colour.

## ynab-unlinked 1.1.0 (2026-11-10)

### Fresh Out of the Feature Oven
* [[#136](https://github.com/AAraKKe/ynab-unlinked/issues/136)] New Finances pages. Net worth gets Months and Movers tabs: what moved net worth each month (saving, assets, the rest), with a panel for any month or the whole range showing where money came in from and went, and how each account moved with its return. Cash flow shows income against spending, the savings rate and cash runway, with months labelled by their YNAB note or what stood out. Spending shows spending by group and category and how steady or swingy each category is. Closed accounts count for the time they held money, in the net worth history too. Settings gets a Categories tab that explains how income and spending are read and marks categories as not spending, and Net worth settings pick the accounts whose return is shown and the category of your savings goal. The budget copy now keeps split lines, categories and month notes, so the first sync after the update fetches everything again.

### Polished Until It Shines
* [[#137](https://github.com/AAraKKe/ynab-unlinked/issues/137)] Confirmations no longer drop over the page as toasts: what worked is said in one quiet line in the top bar, and only warnings and errors are toasts. An info button next to income and spending explains why they can differ from YNAB's reports, and every kind of category (steady, variable, lumpy, spiky, bought once) is described in its own words with what to set aside for it.
* [[#137](https://github.com/AAraKKe/ynab-unlinked/issues/137)] Setup, Settings and the command line link to the page in YNAB where a Personal Access Token is created, and the README walks through getting started in three steps.
* [[#137](https://github.com/AAraKKe/ynab-unlinked/issues/137)] Spending tells what a category is (steady, variable, spiky, lumpy) from up to three years of history instead of the range on screen, so a yearly charge is lumpy even when you look at one month, and the 1M range shows the month so far.
* [[#137](https://github.com/AAraKKe/ynab-unlinked/issues/137)] The app is easier to move around and keeps itself current: a command palette (⌘K, Ctrl+K or /) reaches every page, tab, category and account; Home shows the month so far against a usual one; the sidebar counts what is waiting; the finance pages share one remembered range; the budget copy syncs on its own; the layout works on a phone, and the look is more refined (lit cards, accent tinted selection, clearer figures).

### Bugs Squashed, Peace Restored
* [[#136](https://github.com/AAraKKe/ynab-unlinked/issues/136)] A change made in Settings while an earlier one was still saving (two quick clicks on the same account) is now shown on the page; before, it was saved but the page stayed as it was.
* [[#136](https://github.com/AAraKKe/ynab-unlinked/issues/136)] A full sync now drops the transactions YNAB no longer has, so a delete that a sync missed no longer stays in the budget copy, and the other side of a transfer made from a split line no longer counts as money from nowhere. The first sync after the update fetches everything again.
* [[#137](https://github.com/AAraKKe/ynab-unlinked/issues/137)] Hovering a card on Home no longer draws a lighter band along the edge of the card next to it.

### Read All About It! (Docs Updates)
* [[#136](https://github.com/AAraKKe/ynab-unlinked/issues/136)] The README describes yul as it is now: it imports every statement at once into the right accounts and shows what your budget data means, with a table of the supported banks and screenshots of every page.

### For the Builders: Dev Experience Upgrades
* [[#138](https://github.com/AAraKKe/ynab-unlinked/issues/138)] Every entry of the release notes links to the PR that made it: `uv run poe tc-check` now fails while a changelog fragment is not named after its PR.
* [[#134](https://github.com/AAraKKe/ynab-unlinked/issues/134)] The test suite runs about five times faster: the web tests check the page every 5 ms instead of every 100 ms and no longer walk the whole heap on every garbage collection NiceGUI forces, the reconcile TUI tests run without animations, and no test waits for a real one second timer.

## ynab-unlinked 1.0.0 (2026-11-08)

### Fresh Out of the Feature Oven
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `yul app` opens a local web app in your browser (install it with the `[web]` extra, e.g. `uv tool install 'ynab-unlinked[web]'`): a first run that connects YNAB, picks the budget and where each bank's statements go, then copies the budget; Home with your net worth, what needs attention and recent activity; Import, where dropped statements are detected and imported after one confirmation; Reconcile, comparing each account's cleared balance with the bank and reconciling the transactions; Net worth with its history, buckets and inline balance updates for accounts you update by hand; and Settings for the connection, banks, accounts, net worth and local data. It only listens on 127.0.0.1 and needs the link it prints.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Add `yul load auto <files...>`, which works out the bank of each statement (and the Cobee language and the Sabadell year) and imports them all in one go.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Keep a local copy of your budget's transactions and accounts, plus an activity log, so the web app can work without refetching everything from YNAB.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] The YNAB token is kept in the system keychain (macOS Keychain, Windows Credential Manager, Secret Service or KWallet on Linux) instead of the config file; an existing token moves there the next time yul runs, and the file keeps plain text only where no keychain exists.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120), [#124](https://github.com/AAraKKe/ynab-unlinked/issues/124)] Leave a row out of imports for good from the app's import review, and bring it back from there or from Settings › Data & privacy; yul then skips it in every later import of the same statement.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Settings › Appearance picks one of four palettes, Midnight (default), Twilight, Graphite and Aurora, each with a dark and a light variant.

### Polished Until It Shines
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `yul load auto` shows the transactions of every file first and asks a single confirmation to import them all, then reports how many were created in each account.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Every open account now counts in net worth by default; Settings › Accounts lets you leave one out.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Net worth in `yul app` has "Update balances": every balance you keep by hand becomes a field at once, Tab moves from one to the next, each shows how much it changes, and one Save (or Enter) updates them all in YNAB.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Home is laid out in three blocks: net worth, an Import section with the drop zone and when each bank was last imported, and a Needs you section with only what is waiting for you.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Settings in `yul app`: Banks and Accounts are grids of cards that light up when switched on, Accounts saves every change at once with the bucket as pills and a pencil for balances entered by hand, and every bank logo has the same size.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Setup now ends by copying your budget from YNAB while you watch, and no longer asks which accounts to track: every open account counts until you change it in Settings.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] The config moves to V4 (migrated automatically) and gains account settings, balance adjustment settings and debt mappings.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Reconcile in `yul app` shows each account as YNAB does, cleared balance + uncleared = working balance with how many are left to reconcile, groups its transactions under Cleared, Uncleared and Reconciled, opens them with one "Show transactions" bar before anything can be reconciled, and says reconcile instead of lock.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `yul load <bank>` without a value for an option (the Cobee language, the Sabadell year) now uses the one saved for that bank in Settings › Banks before reading it from the file.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `yul setup` asks before replacing an existing config; `--yes` replaces it without asking.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `yul load <bank> --show` prints the transactions before asking for an account, and `--help` works without a config.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `yul reconcile` without a date asks YNAB for every transaction of the account, and only the transactions you chose to skip hold the reconciliation date back, in the CLI and in the app.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] A YNAB or network error in any command is reported as one line with exit code 1 instead of a traceback, and every YNAB request has a connect and read timeout instead of hanging.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] The config file and the local data folder are written atomically and readable by you only.

### Bugs Squashed, Peace Restored
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Transactions merged by YNAB's matching no longer linger in the local store as "to reconcile".
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120), [#126](https://github.com/AAraKKe/ynab-unlinked/issues/126)] Reconcile in `yul app` checks YNAB every time it opens, and the budget copy drops a transaction YNAB hid after matching it into a reconciled one, so neither shows up as a transaction to reconcile.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120), [#124](https://github.com/AAraKKe/ynab-unlinked/issues/124)] A row YNAB matched with a reconciled transaction you entered by hand is no longer imported again on the next run.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] A Sabadell row dated after today is moved back one year, so a December statement read in January is not dated in the future; `MOVIMIENTOS.XLS` and `Cobee.HTML` are accepted whatever the case of the extension.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] A Sabadell, BBVA or Cobee row that cannot be read stops the import with one line naming the row, instead of a traceback or a silently dropped transaction; BBVA dates typed as date cells are read.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] A payee with brackets no longer crashes `yul load` or `yul reconcile`, and a payee longer than the 200 characters YNAB accepts is cut instead of failing the whole file.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] An unreadable config file is reported as an error pointing at `yul config reset`, its validation errors never print part of the token, and a config migration saves the new file before deleting the old one.

### Read All About It! (Docs Updates)
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Document the local web app: the architecture contract and design document kept with the `yul-web-design` project skill, a Web app section in the README and the local web server in the privacy notice.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] The README is rewritten for 1.0: what yul is, how to install it, and how to use the web app and the command line.

### For the Builders: Dev Experience Upgrades
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Add the net worth, debt netting and balance adjustment core shared by the CLI and the web app.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Move importing and reconciling into UI independent core services shared by the CLI and the web app.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] `src` is type checked with pyright in strict mode; `uv run poe check` fails when lint, format or types fail.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] The PR checks run on Ubuntu and macOS with Python 3.13 and 3.14, on every pull request whatever its base; the release refuses a tag off `main` or with a changelog fragment pending, and runs the checks on the tagged commit.
* [[#120](https://github.com/AAraKKe/ynab-unlinked/issues/120)] Every test gets its own scratch `YUL_HOME`, and a run with `YUL_HOME` set uses a keychain item named after that folder, so a scratch run never touches the real token.
* [[#121](https://github.com/AAraKKe/ynab-unlinked/issues/121), [#122](https://github.com/AAraKKe/ynab-unlinked/issues/122)] Development runs on uv: `uv.lock` pins every dependency, `uv run poe <task>` replaces the hatch scripts, releases build with `uv build`, and `uv run poe release X.Y.Z` opens the release PR.

## ynab-unlinked 0.10.0 (2026-10-31)

### Fresh Out of the Feature Oven
* [[#117](https://github.com/AAraKKe/ynab-unlinked/issues/117)] `yul load --yes` imports without asking for confirmation so it can run unattended, and exits with an error instead of prompting when there is no config, the entity has no saved account, or `-a/--acount` is used.

### Polished Until It Shines
* [[#109](https://github.com/AAraKKe/ynab-unlinked/issues/109)] `yul load` now identifies transactions by YNAB's own import id convention (`YNAB:<milliunits>:<date>:<occurrence>`) and lets YNAB do the matching against transactions you entered yourself. The local date, amount and payee matcher, the partial-match prompt and the payee rename rules are gone; two identical purchases on the same day now import as two transactions, transactions already in YNAB are dimmed instead of re-sent, and anything YNAB rejects as a duplicate is reported. The config moves to V3, dropping payee rules and per-entity checkpoints.

### Bugs Squashed, Peace Restored
* [[#108](https://github.com/AAraKKe/ynab-unlinked/issues/108)] Fix a batch of bugs found while raising test coverage: duplicated rows in one export were uploaded with the same import id so YNAB kept only one; amounts were truncated instead of rounded to milliunits; the checkpoint recorded the earliest processed date instead of the latest; `--reconcile` did not apply to new transactions; rejecting a partial match against a reconciled transaction created it as reconciled; very short payees matched unrelated YNAB payees; the resolved YNAB payee was never sent on upload; `yul load -a` crashed for an entity without a config entry; an empty export crashed; BBVA and Cobee could not read amounts over a thousand and BBVA crashed on a blank PDF cell; a Cobee cancellation marker could drop the wrong transaction; an unsupported input file ended in a traceback instead of an error message; the budget list was not shown during setup; a partial match without a payee rendered `None`; amount colours were dropped for symbol-first currencies; reconciling with nothing selected crashed; the reconcile confirmation read "1 transactions".
* [[#111](https://github.com/AAraKKe/ynab-unlinked/issues/111)] Fix Cobee amounts being imported a hundred times too large: the page writes `21.90 €` with a dot as the decimal separator, and the recent thousands-separator fix stripped it. Amounts are now parsed by one function that accepts both `1.234,56` and `1,234.56` for every entity.
* [[#101](https://github.com/AAraKKe/ynab-unlinked/issues/101)] Fix Sabadell parsing of amounts with thousands separators (e.g. `1.212,16EUR`), which previously crashed the `load sabadell` command.

### Under the Hood Upgrades
* [[#110](https://github.com/AAraKKe/ynab-unlinked/issues/110)] Bump platformdirs from 4.11.10 to 4.11.11 in the python-dependencies group
* [[#107](https://github.com/AAraKKe/ynab-unlinked/issues/107)] Bump platformdirs from 4.11.9 to 4.11.10 in the python-dependencies group
* [[#115](https://github.com/AAraKKe/ynab-unlinked/issues/115)] Bump the github-actions group across 1 directory with 3 updates
* [[#100](https://github.com/AAraKKe/ynab-unlinked/issues/100)] Bump the github-actions group across 1 directory with 5 updates
* [[#106](https://github.com/AAraKKe/ynab-unlinked/issues/106)] Bump the github-actions group with 2 updates
* [[#116](https://github.com/AAraKKe/ynab-unlinked/issues/116)] Bump the python-dependencies group across 1 directory with 4 updates
* [[#104](https://github.com/AAraKKe/ynab-unlinked/issues/104)] Bump the python-dependencies group across 1 directory with 7 updates
* Bump ynab from 4.1.0 to 4.4.0

### For the Builders: Dev Experience Upgrades
* [[#103](https://github.com/AAraKKe/ynab-unlinked/issues/103)] Add `AGENTS.md` and `CLAUDE.md` with a project overview and workflow for coding agents.
* [[#105](https://github.com/AAraKKe/ynab-unlinked/issues/105)] Raise test coverage of `src` from 51% to 98% with behaviour tests for matching, the load pipeline, entities, parsers, config, reconcile and the TUI. Strict xfails pin the bugs found on the way. Coverage now reports `src` only.

## ynab-unlinked 0.9.0 (2026-05-01)

### Fresh Out of the Feature Oven
* New `yul privacy` command that prints what data YNAB Unlinked stores on your computer, where it lives, and how to delete it. New `yul config reset` command that wipes all locally stored data, including your YNAB API key. Pass `--yes` to skip the confirmation prompt.

### Polished Until It Shines
* `yul setup` and `yul config set api_key` now show a short notice explaining where your YNAB API key will be stored before asking for it.

### Read All About It! (Docs Updates)
* Added a [privacy notice](https://github.com/AAraKKe/ynab-unlinked/blob/main/PRIVACY.md) describing what data YNAB Unlinked reads from YNAB, what stays on your machine and where, and how to delete it. Added the corresponding "Privacy" and "Disclaimer" sections to the README.

## ynab-unlinked 0.8.0 (2026-05-01)

### Under the Hood Upgrades
* [[#83](https://github.com/AAraKKe/ynab-unlinked/issues/83)] Pin all dependencies to exact versions and adapt the YNAB SDK wrapper to the 4.x `budgets` → `plans` rename
* [[#80](https://github.com/AAraKKe/ynab-unlinked/issues/80)] Update pydantic requirement from >=2.0.0 to >=2.13.3
* [[#82](https://github.com/AAraKKe/ynab-unlinked/issues/82)] Bump textual from 7.5.0 to 8.2.5
* [[#74](https://github.com/AAraKKe/ynab-unlinked/issues/74)] Bump pypa/gh-action-pypi-publish from 1.13.0 to 1.14.0
* [[#76](https://github.com/AAraKKe/ynab-unlinked/issues/76)] Bump softprops/action-gh-release from 2.5.0 to 3.0.0

### For the Builders: Dev Experience Upgrades
* [[#85](https://github.com/AAraKKe/ynab-unlinked/issues/85)] Ignore `.coverage` and `.vscode/` in `git status` and skip towncrier check for `.gitignore`-only changes

## ynab-unlinked 0.7.0 (2026-02-14)
_Note_: This release was published from a commit that was never merged back into `main`. The entry below mirrors what actually shipped to PyPI.

### Bugs Squashed, Peace Restored
* [[#10](https://github.com/AAraKKe/ynab-unlinked/issues/10)] Fix matching algorithm to properly consider imported IDs

### Under the Hood Upgrades
* [[#61](https://github.com/AAraKKe/ynab-unlinked/issues/61)] Bump platformdirs from 4.5.1 to 4.7.0
* [[#59](https://github.com/AAraKKe/ynab-unlinked/issues/59)] Bump textual from 7.3.0 to 7.5.0

## ynab-unlinked 0.6.1 (2026-01-25)
_Note_: Version 0.6.0 was skipped due to a mistake in the release process.

### Polished Until It Shines
* Improve how Sabadell handles year changes. Now it automatically detects mixed-years transactions and update the year accordingly

### Under the Hood Upgrades
* [[#56](https://github.com/AAraKKe/ynab-unlinked/issues/56)] Bump actions/checkout from 6.0.1 to 6.0.2
* [[#55](https://github.com/AAraKKe/ynab-unlinked/issues/55)] Bump actions/setup-python from 6.1.0 to 6.2.0
* [[#54](https://github.com/AAraKKe/ynab-unlinked/issues/54)] Bump textual from 6.11.0 to 7.3.0

## ynab-unlinked 0.5.2 (2026-01-25)

### Bugs Squashed, Peace Restored
* [[#57](https://github.com/AAraKKe/ynab-unlinked/issues/57)] Fix sabadell issue that was preventing it from loading refunds from credit card balance

## ynab-unlinked 0.5.1 (2026-01-01)

### Bugs Squashed, Peace Restored
* Fix missing argument when creating SabadellParser breaking Sabdell load command

## ynab-unlinked 0.5.0 (2026-01-01)

### Fresh Out of the Feature Oven
* Add a `--year` option to the Sabdell entity. Sabadell does not include the year in the transaction history. By default, the current year is used but if the year of the transaction is not the current year, this option allows you to specify it.

### Under the Hood Upgrades
* [[#45](https://github.com/AAraKKe/ynab-unlinked/issues/45)] Bump actions/checkout from 5.0.0 to 6.0.1
* [[#47](https://github.com/AAraKKe/ynab-unlinked/issues/47)] Bump pyexcel from 0.7.3 to 0.7.4
* [[#46](https://github.com/AAraKKe/ynab-unlinked/issues/46)] Bump stefanzweifel/git-auto-commit-action from 6.0.1 to 7.1.0
* [[#48](https://github.com/AAraKKe/ynab-unlinked/issues/48)] Bump textual from 5.3.0 to 6.11.0

## ynab-unlinked 0.4.0 (2025-12-20)

### Fresh Out of the Feature Oven
* Add a button to reconcile to select/unselect all accounts

### Bugs Squashed, Peace Restored
* Fix reconcile command quit action. Now when quiting recondile no transactions will be reconciled
* Fix the Reconcile.action_quit method making it async
* Remove unnecessary print as a left over from previous change

### Under the Hood Upgrades
* [[#28](https://github.com/AAraKKe/ynab-unlinked/issues/28)] Bump actions/checkout from 4.2.2 to 5.0.0
* [[#33](https://github.com/AAraKKe/ynab-unlinked/issues/33)] Bump actions/setup-python from 5.6.0 to 6.0.0
* [[#40](https://github.com/AAraKKe/ynab-unlinked/issues/40)] Bump platformdirs from 4.3.8 to 4.5.0
* [[#34](https://github.com/AAraKKe/ynab-unlinked/issues/34)] Bump pypa/gh-action-pypi-publish from 1.12.4 to 1.13.0
* [[#42](https://github.com/AAraKKe/ynab-unlinked/issues/42)] Bump softprops/action-gh-release from 2.3.2 to 2.4.1
* [[#29](https://github.com/AAraKKe/ynab-unlinked/issues/29)] Bump stefanzweifel/git-auto-commit-action from 5.2.0 to 6.0.1
* [[#26](https://github.com/AAraKKe/ynab-unlinked/issues/26)] Bump textual from 5.0.0 to 5.3.0

### For the Builders: Dev Experience Upgrades
* Upate towncrier configuration to ignore updates on the .github directory

## ynab-unlinked 0.3.0 (2025-08-10)

### Bugs Squashed, Peace Restored
* Fix XLS files in Sabadell when pending transactions where present. Sabadell can also now identify file type automatically.

## ynab-unlinked 0.2.1 (2025-08-10)

### Bugs Squashed, Peace Restored
* Fix an issue by which Sabadell entity was not properly ignoring pending transactions in txt format
* Fix issue with Cobee entity causing transactions with 0 euros showing as transactions to import

## ynab-unlinked 0.2.0 (2025-07-26)

### Polished Until It Shines
* Improved how the reconcile command works. Now it launches a Textual app to more easily review all transactions to reconcile.

## ynab-unlinked 0.1.0 (2025-07-15)

### Fresh Out of the Feature Oven
* [[#14](https://github.com/AAraKKe/ynab-unlinked/issues/14)] Add option to the load command that prompts to select an account to import to
* [[#18](https://github.com/AAraKKe/ynab-unlinked/issues/18)] Add support for XLS parsing to Sabadell entity
* Add support for XLSX files to BBVA improving how to handle multiple files types
* [[#1](https://github.com/AAraKKe/ynab-unlinked/issues/1)] Yul Config can now be versioned and migrated from older to newer versions.

### Polished Until It Shines
* Bring match days threshold to the same value as YNAB has it
* [[#9](https://github.com/AAraKKe/ynab-unlinked/issues/9)] Improve amount formatting based on the settings in the used YNAB budget
* [[#1](https://github.com/AAraKKe/ynab-unlinked/issues/1)] Improve display handling by centralizing styles in the display module and moving complex display logic to utils
* Instead of avoid loading transactions from the last time the tool was run, we are now tryingto match transactions with YNAB transactions that are a number of days prior to the earliest transaction in the import file. This is configurable through the `--buffer` option in the load command.
* Make the menu to select accounts to reconcile interactive. This type of menu will be used whenever the user needs to selet an option

### Bugs Squashed, Peace Restored
* [[#11](https://github.com/AAraKKe/ynab-unlinked/issues/11)] Fix in Cobee entity that prevents it from importing accumulations lines
* [[#20](https://github.com/AAraKKe/ynab-unlinked/issues/20)] Sabadell import ignores cash withdrawals. These appear in the linked bank acccount

## ynab-unlinked 0.0.3 (2025-05-18)

### Fresh Out of the Feature Oven
* Add new reconcile command. Run `yul reconcile` and reconcile all your accounts in one go.

### Bugs Squashed, Peace Restored
* Fix reconcile command that would break when selecting all accounts

### For the Builders: Dev Experience Upgrades
* [[#4](https://github.com/AAraKKe/ynab-unlinked/issues/4)] Add towncrier support. This includes configuration, hatch environment and scripts.
* [[#5](https://github.com/AAraKKe/ynab-unlinked/issues/5)] Add GitHub workflow to validate PRs. This includes: format checkts, linter, type checker and towncrier validation
