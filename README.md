# Undiff

**See which lines of a change your tests would never miss.**

Your tests pass. But would they fail if a line of the change were wrong? Undiff finds out. It
undoes each piece of a change in a throwaway copy of your project, re-runs your tests, and lists
the pieces where nothing failed. Those are the lines to read first, and the places a test is missing.

```text
$ undiff
Checking your uncommitted changes against HEAD, using: .venv/Scripts/python.exe -m pytest -q -x
Tests pass (4.4 s). 5 pieces to check, at most 12 test runs (about 1 min).

  UNNOTICED      app/menu.py:138      lines = wrap(card.title, font, card.width - 16)[:2]
  breaks loading app/menu.py:12-21     CARD_HEIGHT = 150
  noticed        app/menu.py:3-4       import math
  noticed        app/menu.py:27-39     """Screen positions of the cards, in order.
  noticed        app/menu.py:44-49     row, col = divmod(index, per_row)

1 of 5 pieces can be undone and every test still passes.
9 test runs in 35 s.
```

- **Works with any language** that has a test command: pytest, npm, cargo, go test, or your own.
- **Never touches your files.** All undoing happens in temporary copies; git is only read.
- **No AI, no account, no network.** Results you can reproduce by hand.
- **Made for reviewing AI-written code**, and for coding agents to check their own work.

## Install

```
pipx install undiff
```

or `uvx undiff`, or `pip install undiff`. Needs Python 3.11 or newer and git.

## Use

Run it inside a git repository:

| Command | Checks |
|---|---|
| `undiff` | uncommitted changes; if there are none, this branch against `main`; otherwise the last commit |
| `undiff HEAD~3` | everything since that commit, including uncommitted work |
| `undiff main..feature` | a range of commits |
| `undiff --commit abc123` | one commit against its parent |

Undiff detects pytest, npm/pnpm/yarn, cargo and go. For anything else, pass the command:

```
undiff --test "make test"
```

It always prints which change it chose and which command it runs before it starts.

## What the results mean

| Result | Meaning |
|---|---|
| **Unnoticed** | Undoing this piece leaves every test passing. No test checks it. |
| **Not loaded** | The tests pass even when this file is deliberately broken: no test even loads it. |
| **Can't tell** | A run timed out or the tests behaved inconsistently. Nothing is assumed. |
| **Breaks loading** | Undoing it stops the code compiling or importing. Tests noticed, but its behaviour may still be untested. |
| **Noticed** | At least one test fails without this piece. |
| **Skipped** | Not checked: test files, docs, comments, binary files, lock files, or over the run limit. |

**Unnoticed doesn't mean wrong.** A correct line can simply have no test. Read it, then add a test
that fails without it, or remove it if it isn't needed. `undiff --explain unnoticed` says more.

When a whole file or the whole change can be undone with the tests still passing, Undiff reports
the pieces as a group instead of testing each one: no test tells the old code from the new.

## How it works

1. Reads the change from git and splits it into pieces: nearby edits are merged, and long new
   classes are split into their members.
2. Copies the project to a temporary folder (your `.venv` is used in place; `node_modules` is linked).
3. Runs your tests on the change as it is. If they fail, Undiff stops: it can't judge a failing suite.
4. Undoes everything at once. If the tests still pass, nothing in the change is checked, and it's done.
5. Otherwise undoes one file at a time, then one piece at a time.
6. Breaks each file with unnoticed pieces on purpose, to see whether any test loads it at all.
7. Undoes all unnoticed pieces together, in case they are only redundant with each other.
8. Runs the unchanged tests once more. If they now fail, the tests are flaky and Undiff says the
   results can't be trusted.

The worst case is about one test run per piece, plus a few. Undiff prints the estimate first.
Use `--jobs 4` to run several at once (only if your tests don't share ports, databases or files),
and `--max-runs` to cap the cost: pieces it can't reach are listed as skipped.

## Output

- Terminal summary, unnoticed pieces first. Respects `NO_COLOR`.
- An HTML report in your temp folder (or `--html PATH`), with each piece's diff, the test output
  that noticed it, filters, and a **Copy as a task** button for you or your coding agent.
- `--json PATH` (or `--json -`): a stable format for scripts and agents.
- `--markdown PATH`: a table for pull requests.

Exit codes: `0` done · `1` unnoticed pieces and `--strict` was given · `2` couldn't judge (failing
tests, no test command, not a git repo) · `3` results unreliable (flaky tests) · `130` interrupted.

## Settings

Put these in `.undiff.toml`, or under `[tool.undiff]` in `pyproject.toml`. Every one also has a flag.

```toml
test = "pytest -q -x"
build = "npm run build"        # run before each test run; tells "won't build" apart from "test failed"
jobs = 1
max_runs = 100                 # 0 means no limit
timeout = "auto"               # or seconds per run; auto is 5x the first run, at least 60
exclude = ["migrations/**"]
tests = ["checks/**"]          # extra patterns treated as test files
link = ["vendor"]              # big ignored folders to share into the copies
strict = false
```

## In GitHub Actions

```yaml
on: pull_request
jobs:
  undiff:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0          # Undiff needs the pull request's base commit
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt   # whatever your tests need
      - uses: RashiBista/undiff@v0
        with:
          test: pytest -q -x
          strict: false            # true fails the job on unnoticed pieces
```

The table goes in the job summary and the HTML report is uploaded as a build file. In advice mode
the step never fails the build, even when Undiff can't judge the change.

## For coding agents

Add [agents/AGENTS-snippet.md](agents/AGENTS-snippet.md) to your `AGENTS.md` or `CLAUDE.md`, or copy
[agents/skills/undiff](agents/skills/undiff) into `.claude/skills/`. The agent then runs
`undiff --json - --no-html` before it says it's done, and adds tests or removes edits for anything
unnoticed.

## Compared with

| Tool | What it tells you |
|---|---|
| Line coverage (coverage.py, diff-cover) | which changed lines *ran* during tests. A line can run without any test checking its result. |
| Mutation testing (mutmut, Stryker, cargo-mutants) | whether tests catch small artificial bugs. Finer, but slower and one language each. |
| AI code reviewers | an opinion about the change, usually paid, usually sent to a service. |
| **Undiff** | which real pieces of *this* change could be undone without any test failing. |

## Limits

- It needs tests, and it is slow if one test run takes minutes. Use `--test` to run a subset,
  `--jobs`, or `--max-runs`.
- The copies have no `.git` folder, so tests that need git won't work.
- Tests that write into a linked folder such as `node_modules` write into your real one.
- Running Undiff runs your tests, so only run it on code you'd trust running tests for.
- Results are only as good as the tests are reliable. Undiff checks for flakiness once, at the end.

## Credits

The idea of undoing each part of a change and re-running the tests is not new. Undiff is a careful,
general version of it. See the study of unneeded edits in coding agents' patches
([arXiv 2611.34875](https://arxiv.org/abs/2611.34875)), and projects that built the same check by
hand for themselves.

## License

MIT
