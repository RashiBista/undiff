---
name: undiff
description: Use before saying a code change is finished, or when asked whether the tests cover a change. Runs Undiff, which undoes each piece of the change in a throwaway copy and re-runs the tests, to find edits no test notices.
---

# Check a change with Undiff

1. From the project folder run:

   ```
   undiff --json - --no-html
   ```

   Add `--test "<command>"` if Undiff says it can't find the test command. Undiff never edits the
   project; it works in temporary copies.

2. Read the JSON. For each entry in `pieces` with `verdict` `unnoticed` or `not_loaded`:
   - needed change: add a test that fails without it;
   - unneeded change: remove it.
   `noticed` and `breaks_loading` need no action; `skipped` and `cant_tell` give a `reason`.

3. Run Undiff again until no unnoticed pieces remain, or the remaining ones are deliberate.

4. In your summary, say which pieces were unnoticed, what you did about each, and what remains and why.

If the exit code is 2, read the message: usually the tests fail before anything is undone, or no
test command was found. If it is 3, the tests are flaky and the results can't be trusted.
Never describe an unnoticed piece as wrong or dead: it only means no test checks it.
