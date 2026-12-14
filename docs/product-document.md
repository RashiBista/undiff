# Undiff: product document

Version 1, 22 December 2026. Status: **draft for review**. No product code exists yet.

This document is everything needed to build Undiff v0.1 and get its first users. The market research and the reasons for choosing it are in [product-choice.md](product-choice.md); they are summarised here, not repeated.

---

## 1. Summary

**Undiff shows which parts of a code change your tests would not miss.**

It takes a change (your uncommitted edits, a commit, or a branch), splits it into small pieces, and undoes each piece in a throwaway copy of the project. After each undo it re-runs your tests. If the tests still pass with a piece undone, nothing protects that piece. Undiff lists those pieces first, so a reviewer knows where to read and where a test is missing.

```text
$ undiff
Checking your uncommitted changes against HEAD, using: pytest -q
Tests pass on your changes (4.4 s). 7 pieces to check, at most 12 test runs (about 1 min).

  UNNOTICED  game/interface/menu.py:87       total_stars(levels) ... STARS
  UNNOTICED  game/screens/level.py:135-140   def save_result() -> None:
  noticed    game/campaign/progress.py:36-38 def total_stars(self, levels...
  ...
2 of 7 pieces can be undone and every test still passes.
Report: undiff-report.html
```

It runs locally, uses no AI, needs no account, sends nothing anywhere, and never edits the user's files.

## 2. Why build it

### The problem
- Developers now accept much more code than they write: AI agents write a growing share of it, and reviewing it is the slow part. 96% of developers don't fully trust AI code, but only 48% always check it ([Sonar][so]).
- "The tests pass" is the usual evidence that a change is right. It says nothing about whether the tests would have *failed* had a line been wrong.
- An agent's own report of its work is unreliable: 37% of sampled agent work reports held at least one false or unsupported claim ([Yang et al.][ya]).

### The evidence it helps
- A November study applied the same undo-and-retest method to 7,660 agent solutions. On average 11% of a patch's code pieces were not needed by the tests, and 89% of those still changed behaviour ([arXiv 2611.34875][oe]).
- A throwaway trial on ten commits of the Cell Architect game found 18 of 29 changed pieces unnoticed by its 148 tests. In 6 of 10 commits the whole change could be undone with every test still passing. One case: undoing only the menu's half of a fix would make the menu call `total_stars()` without the argument it now needs, which would crash when the menu is drawn, yet every test passed.

### Why now
- Coding agents went mainstream in 2026, and users want checks they can repeat, not another AI opinion.
- Projects keep building this check by hand for themselves (an AWS sample project, dotnet/maui's agent skill, and others), but nobody offers a safe, polished, general tool. The one standalone tool found (sin-caso-rojo) has 0 stars and edits the user's real files while it runs.

## 3. Who it is for

| User | Situation | What they want from Undiff |
|---|---|---|
| **Developer reviewing agent work** (main user) | An agent changed 12 files. Tests are green. They have 10 minutes. | "Which of these lines should I actually read?" |
| **The coding agent itself** | Finishing a task, about to say "done". | A command it can run that tells it which of its edits are untested, as JSON, so it can add tests or remove edits. |
| **Maintainer of an open-source project** | Receiving pull requests, some AI-written, from strangers. | An automatic note on each pull request saying which changes no test covers. |
| **Team lead** | Wants a bar for AI-written code without buying another seat-priced tool. | A free check in automated builds that can be advisory or strict. |

**Not for (in v0.1):** projects without automated tests; projects whose full test run takes more than about 10 minutes; people who want style or security review.

## 4. Goals, non-goals and anti-goals

### Goals for v0.1
1. A developer with a Python, JavaScript/TypeScript, Rust or Go project gets a useful result from one command, with no configuration, in under 2 minutes on a small project.
2. Every verdict is something the user could reproduce by hand.
3. The user's files and git history are never modified, even if Undiff crashes or is interrupted.
4. Agents can run it and act on the result without a person.
5. It works the same on Windows, macOS and Linux.

### Non-goals (deliberately left out of v0.1)
- Writing tests or fixing code for the user.
- Planting artificial bugs (mutation testing); tools such as mutmut already do this.
- Posting comments on pull requests (v0.1 writes a summary in the build log instead).
- An editor plugin, a web service, or paid tiers.
- Choosing which tests to run for speed.

### Anti-goals (would make it a failure even if it works)
- **Saying a line is "wrong" or "dead" when it is only untested.** Wording must always be about what the tests notice.
- **Touching the user's work.** One lost edit would destroy trust permanently.
- **Being noisy.** If most results on a typical change are trivial (imports, logging, comments), people will stop running it.
- **Hiding uncertainty.** If Undiff could not judge something, it must say so, not guess.
- **Collecting data.** No telemetry of any kind.

## 5. Approaches considered

### Form of the product

| Option | Pros | Cons | Decision |
|---|---|---|---|
| **Command-line tool, plus a thin GitHub Action and an agent instruction file** | Works locally, in any automated build, and for any agent. Code stays on the machine. Cheap to build and run. | Needs Python installed. | **Chosen** |
| Hosted GitHub app | Zero install for maintainers | Must run strangers' tests on our servers: costly and a security burden. Code leaves the machine. | Rejected |
| Editor plugin | Visible while coding | Ties us to one editor; agents can't use it easily | Later, built on the CLI |
| Plugin for one test runner (e.g. pytest) | Deep integration | One language only | Rejected |

### How to find unnoticed pieces

| Option | Pros | Cons | Decision |
|---|---|---|---|
| Undo one piece at a time | Simple, exact | One test run per piece (slow). Misses pieces that only matter together. | Part of the method |
| **Undo in stages: everything, then per file, then per piece, then a joint check** | Often far fewer runs (the trial would have saved 17 of 49). Catches pieces that only make sense together. | More logic to build and test | **Chosen** |
| Line coverage (as diff-cover does) | Fast | Shows code that *ran*, not code whose result is *checked* | Rejected; could be added later as a hint |
| Mutation testing | Finer detail | Needs per-language mutators; slow | Rejected |

### Implementation language
**Python 3.11+, standard library only.** It runs on every platform, installs with `pipx` or `uvx`, and needs no compile step. The trial script showed it is fast enough, because test runs dominate the time.

## 6. How the user meets it

### 6.1 Install
```text
pipx install undiff        (or: uvx undiff, or: pip install undiff)
```

### 6.2 What it compares
`undiff` with no arguments picks the change in this order and always prints which one it chose:
1. Uncommitted changes (including new untracked files) against `HEAD`.
2. Otherwise, on a branch other than the main one: the branch against where it split from `main` (or `master`, or the remote's default branch).
3. Otherwise: the last commit against its parent.

The user can choose explicitly:
```text
undiff HEAD~3          changes since that commit, including uncommitted work
undiff main..feature   one range of commits
undiff --commit abc123 one commit
```

### 6.3 Which tests it runs
In order:
1. `--test "command"` on the command line.
2. `test = "..."` in `.undiff.toml` or in `[tool.undiff]` in `pyproject.toml`.
3. Auto-detection:

| Found | Command |
|---|---|
| pytest configured (`pytest.ini`, `[tool.pytest...]`, `conftest.py`, or a `tests/` folder of `test_*.py`) | `<python> -m pytest -q -x`, where `<python>` is, in order: the project's `.venv` or `venv` interpreter by its full path in the real project folder; the active virtual environment (`VIRTUAL_ENV`); `python` on `PATH`. Never the Python that runs Undiff, because a `pipx` or `uvx` install is isolated and has neither pytest nor the project's libraries |
| `package.json` with a `test` script | `npm test` (or `pnpm test` / `yarn test` if their lock file is present) |
| `Cargo.toml` | `cargo test` |
| `go.mod` | `go test ./...` |

If nothing is found, Undiff stops and explains how to pass `--test`. The command is always printed before it runs.

### 6.4 The verdicts

| Verdict | Meaning shown to the user | Counts as |
|---|---|---|
| **Unnoticed** | Undoing this piece leaves every test passing. | The main finding |
| **Not loaded** | The tests still pass even when this file is deliberately broken, so no test even loads it. | A stronger finding, shown with Unnoticed |
| **Noticed** | At least one test fails when this piece is undone. | Good |
| **Breaks loading** | Undoing it stops the code compiling or importing. Tests noticed, but only because nothing could run; its behaviour may still be untested. | Shown separately so it isn't mistaken for proof |
| **Skipped** | Not checked, with the reason (comments only, test file, docs, binary file, over the run limit). | Listed in the report |
| **Can't tell** | A run timed out, or the tests behaved inconsistently. | Listed, never counted as good |

**Groups.** When undoing a whole file, or the whole change, leaves every test passing, Undiff marks all its pieces Unnoticed with a group label ("the whole file can be undone") and does **not** test them one by one. The group answer is the useful one: no test tells the old code from the new. It also saves runs, and it avoids a misleading "Noticed" for a piece that only fails because a related piece is still there (for example, undoing an import while the code using it stays).

The summary line always says: "N of M pieces can be undone and every test still passes." Never "N lines are dead" or "wrong".

### 6.5 Outputs
- **Terminal:** the summary above. Unnoticed first, then Can't tell, then the rest. Colour only when the terminal supports it; respects `NO_COLOR`.
- **HTML report** (`undiff-report-<project>.html` in the system temp folder by default, so a report never becomes part of the next change; `--html PATH`, `--no-html`): one self-contained file with no network requests. Per file, the change with each piece coloured by verdict, filters, the test output from the run that noticed it, and a **"Copy as a task"** button that copies a plain-text instruction such as "Add a test that fails if lines 135-140 of game/screens/level.py are removed, or remove them if not needed."
- **JSON** (`--json PATH`, or `--json -` for standard output): the stable format for agents and scripts, described in section 8.3.
- **Markdown** (`--markdown PATH`): a short table for a pull request or build summary.

### 6.6 Exit codes
| Code | Meaning |
|---|---|
| 0 | Finished. Advice only (default); or `--strict` and nothing Unnoticed or Not loaded; or nothing to check (only docs, tests or comments changed: says so) |
| 1 | `--strict` was given and at least one piece is Unnoticed or Not loaded, including "Unnoticed individually, but not all together". Can't tell and Skipped pieces never cause code 1; they are listed as warnings |
| 2 | Could not judge: tests fail before anything is undone, no test command, not a git repo |
| 3 | Results unreliable: the closing re-run of the untouched code failed |
| 130 | Interrupted by the user |

### 6.7 Use from automated builds (GitHub Action)
```yaml
- uses: undiff/undiff-action@v0   # final location decided at release
  with:
    test: pytest -q
    strict: false
```
Runs on pull requests, compares against the base branch, writes the Markdown table to the job summary and uploads the HTML report as a build file. With `strict: false` the step never fails the build: codes 2 and 3 become a warning in the job summary (failing tests are the test job's business, not Undiff's). With `strict: true` it fails on codes 1, 2 and 3.

### 6.8 Use by coding agents
The repository ships a short instruction file that users can copy into `AGENTS.md`, `CLAUDE.md` or a Claude Code skill:

> Before saying a code change is finished, run `undiff --json - --no-html`. For each piece marked `unnoticed`, either add a test that fails without it or remove it, then run Undiff again. Report anything left unnoticed and why.

### 6.9 Settings
`.undiff.toml` (or `[tool.undiff]` in `pyproject.toml`):
```toml
test = "pytest -q -x"
build = "npm run build"        # optional: tells "won't build" apart from "test failed"
jobs = 1                       # test runs at once
max_runs = 100
timeout = "auto"               # or seconds per run
exclude = ["migrations/**", "*.generated.ts"]
tests = ["tests/**", "**/*_test.go"]   # extra patterns treated as test files
link = ["node_modules"]        # big ignored folders shared into the copies
strict = false
```
Every setting also exists as a command-line flag; flags win.

## 7. How it works

### 7.1 Overview
1. **Read the change** with git.
2. **Split it into pieces.**
3. **Make throwaway copies** of the changed project.
4. **Check that the tests pass** on the change as it is (the baseline).
5. **Undo in stages** and run the tests each time.
6. **Confirm** with a joint check and a closing control run.
7. **Report.**

### 7.2 Reading the change
- Undiff runs git only to read (`diff`, `show`, `ls-files`, `archive`, `rev-parse`, `merge-base`, `status`). It never runs commands that write to the repository: no `stash`, `checkout`, `worktree`, `apply` or `reset`.
- Git is always called with `--no-ext-diff --no-textconv --no-color` and `core.quotePath=false`, and with line endings read exactly as stored.
- For each changed file it gets the "before" text from git and the "after" text from the working tree or the commit.
- Renamed files are treated as edits of the new path. Deleted files are a single piece ("restore this file"). New files are split like any added code.
- If git refuses to run because of folder ownership ("dubious ownership"), Undiff explains the git setting that fixes it rather than changing git settings itself.

### 7.3 Splitting into pieces
1. Take the changed regions from `git diff -U0`.
2. Merge regions separated by 2 or fewer unchanged lines into one piece.
3. Split large *added* blocks (over 12 lines) at boundaries that look like the start of a new function or member: a blank line followed by a line at the block's outer indentation. For a block whose first line opens a class or object, split its members the same way, keeping the opening and closing lines together as one piece. Pieces can therefore cover more than one region of a file.
4. Classify every piece:
   - **Test file** (matches `test_*.py`, `*_test.py`, `*_test.go`, `*.test.*`, `*.spec.*`, `conftest.py`, or sits under `tests/`, `test/`, `__tests__/`, `spec/`, plus the user's `tests` patterns): skipped. Undiff asks whether the tests protect the code, so it never undoes test changes.
   - **Docs** (`.md`, `.rst`, `.adoc`, `.txt` documentation files, images): skipped. Files such as `requirements.txt` and `CMakeLists.txt` are not docs.
   - **Binary, or not valid UTF-8:** skipped.
   - **Comments only:** for Python, the code's syntax tree is identical with and without the piece once docstrings are ignored. For other languages, every changed line is blank or starts with that language's comment marker (`//`, `#`, `--`, `/*`, `* `, `*/`), with directives such as `//go:` and `#include` counted as code. Skipped.
   - Everything else is checked.
5. Line endings: if the "after" file uses CRLF and the "before" text from git uses LF, restored lines are converted to CRLF, so an undo never changes every line of the file.

### 7.4 Throwaway copies
- Each copy is a new folder in the system temp directory, named `undiff-<random>`.
- For uncommitted changes, it contains the files git lists as tracked or untracked-but-not-ignored, copied from the working tree. For commits, it is extracted with `git archive`.
- Big ignored folders that tests need are shared, not copied: `node_modules` automatically, plus anything in `link`. Sharing uses a symbolic link, or a directory junction on Windows, and is removed by unlinking before the copy is deleted so the real folder is never deleted through it. The README warns that tests writing into shared folders affect the real ones.
- The copy has no `.git` folder. Tests that need git are listed as a known limitation.
- **Python projects load the copy, not the real folder.** The real `.venv` is used by full path (it is never copied), and `PYTHONPATH` is set with the copy's root first, plus the copy's `src/` folder if it has one, ahead of anything already in `PYTHONPATH`. This makes an editable install (`pip install -e .`) still import the copy, because Python searches `PYTHONPATH` before the installed-package finders. The Not loaded check (7.6 step 6) confirms this worked on every run. This is part of M1, not documentation.
- Runs use the environment variables `PYTHONDONTWRITEBYTECODE=1` (so Python never uses stale compiled files after an undo) and `UNDIFF=1` (so a project can tell when it's being checked).
- With `--jobs N`, Undiff makes N copies and runs one test command in each at a time.
- Copies are deleted on exit, on error and on Ctrl-C. Copies left over from a killed run are deleted on the next run if their owning process no longer exists.

### 7.5 Running the tests
- The command runs in the copy, through the system shell, with the user's environment.
- **Timeout per run:** with `timeout = "auto"`, the larger of 60 seconds and 5 times the baseline time. A timeout gives **Can't tell**.
- On timeout or Ctrl-C, Undiff stops the whole process tree it started (`taskkill /T` on Windows, the process group elsewhere) and nothing else.
- Output is kept (last 200 lines) for the report.
- **Breaks loading** is decided by, in order: a Python piece whose undo doesn't compile (checked without running anything); a failing `build` command, when one is set; or a run that fails with a known loading error (pytest exit codes 2, 4 or 5, `SyntaxError`, `ImportError while importing`, `Cannot find module`, TypeScript `error TS`, Rust `could not compile`, Go `build failed`).

### 7.6 The stages
1. **Baseline:** run the tests on the change. If they fail, stop with exit code 2 and show the output. This run also sets the timeout and the time estimate.
2. **Estimate and budget:** print the most runs that could be needed and the time they would take. `max_runs` (default 100, flag `--max-runs N`, `0` for no limit) is a budget, never a question: Undiff doesn't prompt, so agents and CI behave the same as people. Runs are spent in stage order (steps 3 to 8), and within step 5 on the largest pieces first. Steps 7 and 8 always get their runs, which are reserved up front. When the budget runs out, the pieces not yet judged are Skipped ("over run limit"), the result is still reported, and the summary says how many were skipped and the `--max-runs` value that would cover them. The exit code follows 6.6 as usual.
3. **Undo everything** checkable. If the tests pass, every piece is Unnoticed together; go to step 6.
4. **Undo per file** for files with 2 or more pieces. If the tests pass, that file's pieces are Unnoticed together.
5. **Undo per piece** for the remaining pieces. Pass gives Unnoticed; fail gives Noticed or Breaks loading.
6. **Not loaded check:** for each file holding Unnoticed pieces, replace it with text that can't compile in any language and run the tests. If they still pass, those pieces become Not loaded. If this happens to *every* changed file, the report warns that the tests may be loading the code from somewhere else (for example an installed copy of the package) and the results may be meaningless.
7. **Joint check:** undo all Unnoticed pieces together. If the tests now fail, mark those pieces "Unnoticed individually, but not all together" and say so in the summary.
8. **Control run:** run the untouched change again. If it fails, exit with code 3: results are unreliable (flaky or order-dependent tests).

Worst case is about (pieces + files + 4) runs. Undiff prints that number before it starts.

### 7.7 Safety rules (must never break)
1. No write to any file in the user's project, including `.git`, ever. Tests check this by comparing a checksum of every file before and after.
2. No process is stopped except ones Undiff started.
3. A failure anywhere leaves the user's project exactly as it was, and temp copies are cleaned up.
4. Code from the project is only ever run through the test or build command the user configured or confirmed.

## 8. Requirements

**Must** = needed for v0.1. **Should** = v0.1 if time allows. **Later** = after launch. Each has a check that proves it.

### 8.1 Functional

| ID | Requirement | Priority | Proved by |
|---|---|---|---|
| F1 | Compares uncommitted changes, a branch, a range or a commit, choosing as in 6.2 and printing which | Must | Tests on generated repos for each case |
| F2 | Finds the test command as in 6.3 and prints it before running | Must | Tests for each detection rule |
| F3 | Splits changes into pieces as in 7.3, including merging, splitting large additions, renames, deletions and new files | Must | Unit tests with fixed before/after texts |
| F4 | Skips test, docs, binary and comment-only pieces, with the reason | Must | Unit tests per rule and per language |
| F5 | Keeps CRLF files' line endings when undoing | Must | Test with a CRLF file |
| F6 | Runs the stages in 7.6 and gives the verdicts in 6.4 | Must | End-to-end tests on sample projects with known answers |
| F7 | Groups pieces that are Unnoticed together | Must | Sample project where two pieces depend on each other |
| F8 | Not loaded check, with the "every file" warning | Must | Sample with a file no test imports; sample using an installed copy |
| F9 | Joint check and control run, with exit code 3 | Must | Sample with a deliberately flaky test |
| F10 | Terminal, HTML, JSON and Markdown output | Must | Snapshot tests; JSON checked against its schema |
| F11 | Exit codes as in 6.6 | Must | Tests for each code |
| F12 | `--jobs`, `--max-runs`, `--timeout`, `--strict`, `--build`, `--link`, `--exclude` | Must | Tests per flag |
| F13 | Settings file `.undiff.toml` and `[tool.undiff]` | Must | Tests |
| F14 | Ctrl-C stops runs and cleans up within 5 seconds | Must | Test that interrupts a run |
| F15 | Cleans up copies left by killed runs | Should | Test |
| F16 | GitHub Action with job summary and HTML upload | Must | Action runs on this project's own pull requests |
| F17 | Agent instruction file | Must | Tried with at least one coding agent |
| F18 | "Copy as a task" button in the HTML report | Should | Manual check |
| F19 | `undiff --explain <verdict>` prints what a verdict means and what to do | Should | Test |
| F20 | Flags test changes that remove assertions or add skips | Later | |
| F21 | Comments on pull requests | Later | |
| F22 | Runs only tests related to a piece, for speed | Later | |

### 8.2 Quality requirements

| ID | Requirement | Proved by |
|---|---|---|
| Q1 | Never writes to the user's project (rule 7.7.1) | Checksum test in every end-to-end test |
| Q2 | Python 3.11, 3.12, 3.13 on Windows, macOS and Linux | CI on all nine combinations |
| Q3 | No third-party packages at run time | Package metadata check in CI |
| Q4 | Undiff's own work (apart from test runs) under 2 seconds for a change of 50 files | Timed test |
| Q5 | No network access, no telemetry | Code review; no network modules imported |
| Q6 | HTML report escapes all code and output, and loads nothing from outside | Test with a file containing `<script>` |
| Q7 | Every message a user sees states what happened and what to do next | Review of all messages before release |
| Q8 | Undiff's own test coverage, and Undiff run on its own changes before each release, with the result in the release notes | Release checklist |
| Q9 | MIT licence | Licence file |

### 8.3 JSON format (version 1)
```json
{
  "schema": 1,
  "undiff_version": "0.1.0",
  "compared": {"kind": "uncommitted", "base": "a1b2c3d", "head": "working tree"},
  "test_command": "pytest -q -x",
  "runs": 9,
  "seconds": 41.2,
  "reliable": true,
  "summary": {"checked": 7, "unnoticed": 2, "not_loaded": 0, "noticed": 4,
              "breaks_loading": 1, "skipped": 3, "cant_tell": 0},
  "pieces": [
    {"id": "p3", "file": "game/screens/level.py", "lines": [[135, 140]],
     "verdict": "unnoticed", "group": null, "together_ok": true,
     "reason": null, "excerpt": "def save_result() -> None:",
     "noticed_by": null}
  ],
  "warnings": []
}
```
Field names won't change within schema version 1; new fields may be added.

## 9. Risk assessment and management

Likelihood and impact: L = low, M = medium, H = high.

| # | Risk | Likelihood | Impact | How we prevent it | What we do if it happens |
|---|---|---|---|---|---|
| R1 | A bug edits or deletes the user's files | L | **H** | Read-only git use; all writes go to temp copies; shared folders unlinked before deletion; checksum test in every end-to-end test | Release a fix the same day; tell users in the README and release notes |
| R2 | Users read "Unnoticed" as "wrong" and delete working code | M | H | Wording rules (section 4); `--explain`; the report says what to do for each verdict | Change the wording; add examples |
| R3 | Too slow on real projects | H | H | Stages, `--jobs`, an estimate before starting, `max_runs`, a narrower `--test` | Build test selection (F22) sooner |
| R4 | Too noisy (trivial pieces such as imports and logging) | M | H | Skip comment-only pieces; group pieces; sort by size | Add "ignore patterns" defaults based on user reports |
| R5 | Flaky tests give false Noticed results | M | M | Control run; timeouts count as Can't tell | Optional repeat of Noticed runs (`--confirm`) |
| R6 | Tests load an installed copy instead of the copy, making everything look Unnoticed | M | H | Not loaded check with a warning | Document the fix per language |
| R7 | Projects whose tests need git, databases, ports or secrets | M | M | Default `--jobs 1`; shared folders; `UNDIFF=1` variable | Document; add `--in-place-git` later only if safe |
| R8 | Running tests from an untrusted repository runs untrusted code | M | H | Same risk as running its tests by hand; README says so; command always printed; settings file never adds commands beyond `test` and `build` | Advise running in a container |
| R9 | A competitor, an agent maker or diff-cover adds the same feature | M | M | Move fast; be the safest and clearest; work with every agent | Compete on quality, or welcome it: the goal is users checking their code |
| R10 | Nobody adopts it | M | H | Section 10 plan; test with 5 developers before launch | Kill criteria in 11.3 |
| R11 | Windows-specific failures (paths, line endings, process stopping, junctions) | H | M | Built and tested on Windows first; CI on all platforms | Fix with priority; Windows is the builder's own platform |
| R12 | Very large changes (thousands of pieces) | L | M | `max_runs`; clear message suggesting a smaller range | Add sampling later |
| R13 | Name conflict or trademark | L | M | Check PyPI, npm, GitHub and a trademark search before release | Rename before launch |
| R14 | Maintaining it takes more time than expected | M | M | Small scope; no service to run; good tests | Ask for co-maintainers once there are users |

## 10. Requirements for winning users

### 10.1 Positioning
- **One line:** "See which lines of a change your tests would never miss."
- **For:** developers reviewing AI-written code, and the agents writing it.
- **Unlike** coverage tools, which show code that ran, Undiff shows code whose removal nobody would notice. **Unlike** AI reviewers, it gives proof you can repeat, free, without sending code anywhere.
- **Be open about prior work:** credit the research paper and the earlier hand-built versions. Never claim the idea is new.

### 10.2 What must be true before launch
1. **Install and first result in under 2 minutes** on a small Python or JavaScript project, with no settings.
2. **The first result is clear without reading docs:** the summary and one example.
3. **README sells it in 10 seconds:** a short animated recording of a real run, the one-line pitch, a three-line install, and a real finding.
4. **A real case study:** the Cell Architect example, with permission, or a well-known open-source project.
5. **An honest comparison table** against coverage, mutation testing and AI reviewers.
6. **The GitHub Action** published on the GitHub Marketplace.
7. **The agent instruction file** working with at least Claude Code and one other agent.
8. **Tried by 5 developers** who aren't us, with their confusions fixed.

### 10.3 Launch channels, in order
1. **5 hand-picked trial users** (week before launch): developers using coding agents daily.
2. **Write-up:** "I undid every line of my last 10 commits. My tests missed 62% of them." Published on dev.to and the author's blog, using the real numbers from the trial.
3. **Show HN** post on a weekday morning (US time), linking the repository, not a landing page.
4. **Agent communities:** Claude Code plugin and skill directories, forums and Discord channels for coding agents, `AGENTS.md` examples.
5. **Python and JavaScript communities:** r/Python, r/javascript, r/programming (following each forum's self-promotion rules).
6. **Open-source maintainers:** offer to run it on 10 active projects and share results privately first. Open a pull request adding the Action only when the maintainer asks for one.

### 10.4 Keeping users
- It must be worth running on **every** change. Speed is the most important feature after correctness.
- The Action makes it automatic, and the agent file makes the agent run it.
- Answer every GitHub issue within 48 hours for the first two months.

## 11. Measuring success

No telemetry, so only public signals are used.

### 11.1 Signals
GitHub stars, PyPI downloads (from public PyPI statistics), public repositories using the Action (GitHub code search), issues and discussions from users who aren't us, and mentions in posts.

### 11.2 Targets for 6 weeks after launch
- 200 GitHub stars.
- 1,000 PyPI downloads in a week.
- 10 issues or discussions from real users.
- 3 public repositories using the Action.
- At least 3 of the 5 trial users still running it.

These are first guesses with no comparable data behind them, and will be reset after the first two weeks.

### 11.3 Kill or rethink criteria
- Results on 3 to 5 other projects are mostly noise.
- A typical change takes more than about 5 minutes even with stages and `--jobs`.
- After the trial, no trial user would run it again.
- After 6 weeks, under 50 stars and no real user issues.

## 12. Release plan

| Milestone | Contents | Done when |
|---|---|---|
| M1: Core | Reading changes, pieces, copies, stages, verdicts, terminal output (F1-F9, F11, F12, F14) | End-to-end tests pass on Windows; run on the 10 game commits matches the trial |
| M2: Outputs | HTML, JSON, Markdown, settings file, `--explain` (F10, F13, F18, F19) | Snapshot tests pass |
| M3: Reach | GitHub Action, agent file, CI on all platforms, packaging (F15-F17, Q2, Q3) | Installs with `pipx` from a built package on all three systems |
| M4: Trial | 5 users, fix findings, README, case study | 10.2 checklist complete |
| M5: Launch | Publish to PyPI, Marketplace, write-up, Show HN | Released as v0.1.0 |

## 13. Testing Undiff itself
- **Unit tests** for splitting, classification, line endings, choosing what to compare, and detecting the test command.
- **End-to-end tests** that create small git repositories with known answers: a fully tested change, an untested function, two pieces that depend on each other, a file no test loads, a flaky test, a failing baseline, a CRLF file, a renamed file, a deleted file, a new file, and an interruption.
- **Real-world check:** the ten Cell Architect commits (repository `D:\GitHub\Gaame_of_Life`, used read-only): `c19138c 62195ad c09fab8 78b63f5 70b1ff1 de3542e ea40b67 c470af2 1b71719 3cb9174`, each compared with its parent, test command `.venv\Scripts\python.exe -m pytest -q -x`. The throwaway trial script and its output are in [trial/spike.py](trial/spike.py) and [trial/results.txt](trial/results.txt). It undid one piece at a time, so the expected results are:
  - In the 6 commits where undoing everything passes (`c19138c 62195ad c09fab8 78b63f5 de3542e 3cb9174`), every checked piece is Unnoticed or Not loaded as a group. This includes the `functools` import in `de3542e`, which the trial called Noticed only because its user stayed in place.
  - In the other 4, each piece gets the trial's verdict, with "Noticed" allowed to become "Breaks loading".
  - The 2 comment-only pieces are Skipped.
  - Total runs are lower than the trial's 49.
- Every end-to-end test checks that the project's files are byte-for-byte unchanged.

## 14. Decided calls, and what's left to the builder

### Changes made while building (v0.1)
- The HTML report goes to the temp folder by default, and files named `undiff-report*` are always skipped, so running Undiff twice never checks its own report.
- Lock files (`package-lock.json`, `Cargo.lock`, `go.sum` and similar) are skipped.
- List settings (`exclude`, `tests`, `link`) from the file and from flags are combined rather than replaced.
- Folders holding part of the change are never shared into the copies, and every write is refused if it would land outside the copy (found in review: undoing a commit that stopped tracking `node_modules` would otherwise have written into the real folder).
- For pytest, "Breaks loading" is decided from pytest's exit code only, because its output can quote any error text.
- Any unexpected error exits with code 2, never 1.

### Calls made in this document (please check)
1. Python, standard library only, MIT licence.
2. Advice by default: exit code 0 even when pieces are Unnoticed; `--strict` to fail builds.
3. Test file changes are never undone.
4. `--jobs 1` by default, because tests often share ports, databases or files.
5. No telemetry at all, which means usage can only be measured from public signals.
6. The GitHub Action writes a job summary in v0.1; comments on pull requests come later.
7. The Cell Architect example is used in the launch write-up only with your permission.
8. When a whole file or change can be undone, its pieces aren't tested one by one (section 6.4).
9. Undiff finds the project's own Python and makes tests load the copy itself, instead of only warning (sections 6.3 and 7.4).
10. The run limit cuts the run short with a partial result; it never asks a question (section 7.6).
11. Advice mode never fails a build, even when Undiff can't judge; a change with nothing to check exits 0 (sections 6.6 and 6.7).
12. The first build session covers M1 to M3. M4 (trial users) and M5 (publishing) need you: choosing people, and accounts on PyPI and the GitHub Marketplace.

### Left to the builder
- Internal code structure and module names.
- Exact colours and layout of the terminal and HTML output, within the rules above.
- The exact unique text used to break a file in the Not loaded check.
- Final install location for the GitHub Action.

[so]: https://www.sonarsource.com/company/press-releases/sonar-data-reveals-critical-verification-gap-in-ai-coding/
[ya]: https://arxiv.org/abs/2611.25760
[oe]: https://arxiv.org/abs/2611.34875
