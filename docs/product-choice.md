# Product choice: Undiff

21 December 2026. Covers market research, the shortlist, feasibility and the choice.
The full product document (requirements, design, risk management, launch plan) comes next, before any product code.

## The choice in short

**Undiff tells you which parts of a code change your tests would not miss.** It undoes each piece of a change in a throwaway copy, re-runs your tests, and lists the pieces where nothing failed. Those are the lines a person should read first.

- **For:** developers who review code written by AI agents, and the agents themselves before they say "done".
- **Form:** a free, open-source command-line tool that runs on your machine and needs no AI, account or upload.
- **Working name:** `undiff` was unregistered on PyPI and npm on 21 December. No trademark check has been done.

## 1. The market today

Source quality: **[read]** means the page was opened. **[excerpt]** means only a search summary was seen, so treat it as a lead.

### Doing well

| Product type | Evidence |
|---|---|
| AI apps | Downloads up 148% in 2025; ChatGPT was the third-highest-grossing app [read: [Sensor Tower][st]] |
| Short-drama apps | Downloads up 278% in 2025 [read: [Sensor Tower][st]] |
| Non-game apps overall | Spending up 21% in 2025, passing games for the first time [read: [Sensor Tower][st]] |
| AI coding agents | Claude Code used at work by 39% of developers, up from 18% in January; Codex 16%, up from 3%. The two surveys differ, so the trend is approximate [read: [blog on JetBrains' survey][jb]] |
| Data infrastructure | Snowflake revenue up 34%, shares up about 37% after the report [read: [TechTimes, June][tt]] |

### Lagging

| Product type | Evidence |
|---|---|
| Software sold per employee seat | About $285 billion wiped off software stocks in early February; Salesforce was down about 30% for the year by the end of May [read: [TechTimes][tt]] |
| AI subscription apps, on retention | 21.1% of annual subscribers stay, against 30.7% for non-AI apps, although AI apps convert trials better (8.5% against 5.6%) [read: [TechCrunch on RevenueCat][tc]] |
| Investing, finance-management and crypto apps | Declined in 2025, no percentage given [read: [Sensor Tower][st]] |
| Retail apps | Downloads and time spent fell in 2025 [read: [Sensor Tower][st]] |

Software shares also rallied 21% in May, so "software is dying" is too strong. Pricing per seat is what is under pressure. I found no reliable December share-price data.

### How users behave and what they expect

- **They use AI but don't trust it unchecked.** 96% of 1,100+ developers don't fully trust AI code to be correct, but only 48% always check it before committing [read: [Sonar][so]].
- **Checking is now the slow part.** Reviewing AI code was the main delivery constraint for 26% of developers and 26% of leaders [read: [Qodo][qo], a vendor survey].
- **Agents' own reports are unreliable.** 162 of 435 sampled agent work reports (37%) held at least one unfaithful claim [read: [Yang et al.][ya]].
- **They try, then cancel.** 53% of 2,000 US AI subscribers say they cancel and restart tools as needed [excerpt: [Bango][ba]].
- **They want control of their data.** 24% of 11,000 consumers cancelled or stopped buying over AI data use [excerpt: [Usercentrics][uc], which sells consent tools].

### What this demands of a new product

1. Help people **check** AI output, not produce more of it.
2. Give proof someone can repeat, not another AI opinion.
3. Be useful on the first run, with no subscription.
4. Keep code on the user's machine.
5. Work with any agent, because the leading one changed within a year.

## 2. The shortlist

Scores are my judgement, 1 (poor) to 5 (strong).

| Idea | Need | Room in market | Feasible for us | I would use it | Total |
|---|---|---|---|---|---|
| **Undo-and-retest change checker** | 5 | 4 | 5 | 5 | **19** |
| Hook that catches false "done" claims | 5 | 1 | 5 | 3 | 14 |
| AI code reviewer | 5 | 1 | 2 | 3 | 11 |
| Memory and handoff between AI sessions | 4 | 2 | 4 | 4 | 14 |
| Subscription tracker | 3 | 1 | 4 | 1 | 9 |

The memory and subscription ideas were scored without a competitor search. The others were researched.

**The idea I dropped.** I first favoured the "done" claim checker. At least ten open-source versions exist, and [overclaim][oc], a study of that approach, found no measurable reduction in false completions (small samples, one agent family). It checks what an agent *says*. Undiff checks the *change*, so it doesn't matter what anyone says or who wrote the code.

**Why I would use it.** When I finish a coding task, I know whether tests passed. I don't know whether they would have failed had I got a particular line wrong. This answers that, and tells me where to add a test or remove an edit.

## 3. Competitors

| Alternative | What it does | What it leaves open |
|---|---|---|
| [sin-caso-rojo][sc] | **Same core idea.** Undoes one piece at a time. 0 stars, sold for $19, built from Rust source | Edits your real files, and Ctrl-C leaves a piece undone; one full test run per piece; no JSON or HTML output mentioned |
| [AWS sample project][aw] | Same idea, as an internal script for one repo | Not a product; skips its UI code |
| [failtopass][fp] | Checks that a fix's tests fail without the fix. 0 stars | Judges the whole fix, not each piece |
| [diff-cover][dc] | Shows changed lines that tests executed. 861 stars | A line can run without any test checking its result |
| [mutmut][mm], [cargo-mutants][cm] | Plant artificial bugs and see if tests notice | One language each; mutmut has no git-diff mode |
| AI reviewers (CodeRabbit, Qodo, Greptile) | Read the change and comment | An opinion, usually paid; most send code to a service |

**The idea is not new, and we should never claim it is.** Several projects have built it by hand for themselves, which suggests real demand, but I found no polished, widely used version. The opening is execution: never touching your files, fewer runs, any language, and a report you can read in a minute.

**Main competitive risk:** an agent vendor or a tool like diff-cover could add this. The core is simple to copy.

## 4. Feasibility

### Research support

[A November study][oe] used the same undo-and-retest method on 7,660 agent solutions. On average 11% of an agent patch's code pieces were unneeded by the tests, and 89% of those changed behaviour.

It also found agents left slightly **less** unneeded code than human developers. So the pitch can't be "AI is sloppier than people". It is "nobody can see which lines are unchecked".

### Test on real code

I ran a throwaway script on ten real commits from the Cell Architect game. All work was done in temporary copies.

| Result | Pieces |
|---|---|
| Tests noticed the piece was gone | 11 |
| **Tests did not notice** | **18** |
| Comments or docs only, skipped | 2 |

- **In 6 of 10 commits, the entire change could be undone and all tests still passed.** Three are sandbox fixes; no test covers that screen.
- **It exposes risky gaps.** In "Count menu stars only for current campaign levels", undoing only the menu's half leaves it calling a function without an argument it now requires. That should crash the menu when drawn, yet the tests pass. The game's current code is fine; the test is missing.
- **Speed is acceptable for small suites.** 49 test runs took 157 seconds, four at a time.
- **Undoing everything first saves time.** It would have answered those 6 commits immediately and avoided 17 of the 49 runs.

This is one small Python project. It shows the method works, not that results are typical.

### What tomorrow's design must solve

| Problem | Why it matters | Likely answer |
|---|---|---|
| Slow test suites | Each piece costs a test run | Undo everything first, then files, then pieces; run in parallel; set a limit |
| Pieces that depend on each other | Seen here: undoing one import broke the code, though undoing the whole commit passed | Test groups as well as single pieces |
| Flaky tests | A random failure looks like "noticed" | Repeat the untouched run at the end and warn if it changes |
| "Unnoticed" read as "wrong" | A correct line can simply lack a test | Careful wording; advice by default, not a failure |
| Tests loading code from elsewhere | Would make everything look unnoticed | Break a file on purpose and confirm the tests react |

## 5. Will people use it?

- **Reason to try it:** one command, and a surprising result about your own code.
- **Reason to keep it:** it runs on every change, by hand, in automated checks, or by the agent itself.
- **Limits:** it is useless without tests, and awkward if they take many minutes.
- **Money:** treat it as a free tool that earns users and reputation. I found no evidence that people would pay for it.

**Stop or rethink if:** results on 3 to 5 other projects are mostly noise, typical changes take over about 5 minutes, or five developers try it and none would run it again.

## 6. Decisions for tomorrow

1. Confirm Undiff, or pick another idea from the shortlist.
2. Confirm the name.
3. Then: full product document, your review, build.

[st]: https://sensortower.com/press/press-release-boosted-by-gen-ai-services-consumers-spent-more-money-in-apps-than-games-for-first-time
[jb]: https://aibacon.net/posts/jetbrains-devecosystem-2026-claude-code-39-percent-copilot-21-cursor-12.html
[tt]: https://www.techtimes.com/articles/317543/20260601/software-stocks-rally-21-may-ai-agents-are-sorting-winners-losers.htm
[tc]: https://techcrunch.com/2026/03/10/ai-powered-apps-struggle-with-long-term-retention-new-report-shows/
[so]: https://www.sonarsource.com/company/press-releases/sonar-data-reveals-critical-verification-gap-in-ai-coding/
[qo]: https://www.qodo.ai/blog/state-of-ai-code-quality-report-2026/
[ya]: https://arxiv.org/abs/2611.25760
[ba]: https://thedesk.net/2025/11/bango-american-survey-subscription-ai-bundles/
[uc]: https://usercentrics.com/wp-content/uploads/2026/09/Resigned-Consent-Report-2026.pdf
[oc]: https://github.com/h-a-forster/overclaim
[sc]: https://github.com/isazajuancarlos/sin-caso-rojo
[aw]: https://github.com/aws-samples/sample-aws-genai-db-modernizer/pull/1888
[fp]: https://github.com/LaCampanella1811/failtopass
[dc]: https://github.com/Bachmann1234/diff_cover
[mm]: https://github.com/boxed/mutmut
[cm]: https://mutants.rs/in-diff.html
[oe]: https://arxiv.org/abs/2611.34875
