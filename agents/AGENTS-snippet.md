# Undiff instructions for coding agents

Copy this section into your project's `AGENTS.md`, `CLAUDE.md` or equivalent.

## Before saying a code change is finished

1. Run `undiff --json - --no-html` from the project folder.
   (Add `--test "<your test command>"` if Undiff can't detect it.)
2. For each piece whose `verdict` is `unnoticed` or `not_loaded`:
   - if the change is needed, add a test that fails without it;
   - if it isn't needed, remove it.
3. Run Undiff again. Repeat until nothing is left, or until what is left is deliberate.
4. In your final report, list any pieces still unnoticed and say why.

Exit codes: 0 finished, 1 unnoticed pieces with `--strict`, 2 Undiff could not judge
(for example the tests already fail), 3 the tests were flaky so the results are unreliable.
"Unnoticed" means no test checks the piece. It does not mean the piece is wrong.
