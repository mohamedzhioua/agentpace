# agentpace

[![PyPI](https://img.shields.io/pypi/v/agentpace)](https://pypi.org/project/agentpace/)
[![CI](https://github.com/mohamedzhioua/agentpace/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamedzhioua/agentpace/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-blue)
[![Code: MIT](https://img.shields.io/badge/code-MIT-blue)](LICENSE)
[![Data: CC0-1.0](https://img.shields.io/badge/data-CC0--1.0-blue)](data/LICENSE)
[![skills.sh](https://skills.sh/b/mohamedzhioua/agentpace)](https://www.skills.sh/mohamedzhioua)

**Ask a coding agent how long a job will take, and it guesses. agentpace answers from <!-- claim:completed -->5,925<!-- /claim --> measured agent runs, and publishes how often it was wrong.**

Give it a plan of agent tasks. It prints how long agents needed for such work before, as a range: P50, P80 and P90. Your own part (review, testing, decisions) is not measured. It stays on its own line and is never derived from agent time.

With [uv](https://docs.astral.sh/uv/) you can try it now. No install, no clone, no account:

```bash
uvx agentpace estimate --example --short
```

<!-- claim:example_output_short -->
```text
Plan total on the session clock: P50 2.6 h, P80 5.6 h, P90 8.3 h
The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so waiting on you between runs sits inside the total up to that cap.
Human part (review, testing, decisions, waiting between agent turns): not measured. No allowance for it is added to the total above. State the human part separately; do not derive it from the plan total.

Critical path: schema -> api -> docs (longest in 66% of simulations)
Rows: completed runs from 2026-W40 to 2026-W52. Latest week by model in this plan: claude-opus-5-5 2026-W52.

Warnings:
  - cell docs x normal x claude-opus-5-5: n=1, effective n=1.0, below 30. Mean shrunk toward broader cells; residuals pooled from all; interval widened.
Short form. Left out: the task table, effective parallelism, the method and the runs that did not complete. Run it without --short to see them.
```
<!-- /claim -->

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/mohamedzhioua/agentpace/media/scene.jpg">
  <img alt="A short film in the loft of a clock tower above a harbour. A tall cream robot studies a wall of blank leaves, turns and gives a time. A small teal robot, the timekeeper, sets three brass rings on a tall sand-glass: the measured range. The agents do the work, the sand falls, and it stops. At sunrise many lights come into the harbour. Most stop inside the breakwater, some stop outside." src="https://raw.githubusercontent.com/mohamedzhioua/agentpace/media/scene.webp" width="100%">
</picture>

<sub>**The film is one real job,** the first we tried: building this release of agentpace itself. Claude Opus 5.6 was asked once, with no tools and no sight of the code: “<!-- claim:film_quote -->About 40 minutes of my working time, with a likely range of 25 to 75 minutes.<!-- /claim -->” agentpace recorded its range before the work, from the <!-- claim:film_runs -->5,384<!-- /claim --> runs published that day. Claude Opus 5.5 agents then did the work in one session, <!-- claim:film_actual -->2.2 h<!-- /claim --> on its own clock. Within: <!-- claim:film_within -->P50 yes, P80 yes, P90 yes<!-- /claim -->, but <!-- claim:film_over_p90 -->2 of its 6 tasks (review, docs)<!-- /claim --> ran past their own P90. The quote is shown, not scored. [The whole answer and the score](docs/example-forecast.json).<br>**The last scene:** <!-- claim:plan_sessions -->64<!-- /claim --> other sessions, held out, from the weeks that chose the method. <!-- claim:plan_p80_inside -->52<!-- /claim --> ended inside their P80, <!-- claim:plan_p80_outside -->12<!-- /claim --> outside. The [newer test](#how-often-it-is-wrong) is below. AI painted the pictures.</sub>

[Web page](https://mohamedzhioua.github.io/agentpace/) · [Your own work](#your-own-work) · [In your agent](#in-your-agent) · [How often it is wrong](#how-often-it-is-wrong) · [Limits](#limits) · [How it compares](docs/compare.md)

## Your own work

For a short chain of tasks, name their kinds and the model:

```bash
uvx agentpace estimate --tasks "feature, feature, review" --model opus
```

The kinds are `feature`, `bugfix`, `refactor`, `migration`, `tests`, `docs`, `review` and `other`. In the data `feature` means any implementation work, so use it when you are not sure.

For tasks side by side, write a plan. This is [examples/plan.json](examples/plan.json), the plan behind `--example`. Each task is one agent run:

```json
{
  "agent_cap": 2,
  "model": "claude-opus-5-5",
  "tasks": [
    { "id": "schema", "kind": "feature", "risk": "normal" },
    { "id": "api", "kind": "feature", "risk": "normal", "depends_on": ["schema"] },
    { "id": "ui", "kind": "feature", "risk": "normal", "depends_on": ["schema"] },
    { "id": "docs", "kind": "docs", "risk": "normal", "depends_on": ["api"] },
    { "id": "review", "kind": "review", "risk": "low", "depends_on": ["api", "ui"] }
  ]
}
```

Run `agentpace estimate plan.json`, or pass `-` to read the plan from stdin. `depends_on` and `risk` can be left out. Name the `model`: without it the range mixes fast and slow models, and the output says so. A task can also name its own. A model with no recorded runs gets the range of the nearest version of its line, and the output names that version.

- **Plan on the P80, not the middle.** Eight of ten such plans should finish within it. Run times have a long tail, so any single number would mostly be wrong.
- **The clock counts the agents' session:** their runs, and the gaps between them up to 15 minutes each.
- **Warnings are part of the answer.** They say when a task has few or no recorded runs, and what the range used instead.

[Every line of the output](docs/cli.md#reading-the-output) · [A timeline someone already quoted](docs/quoted-timeline.md) · [Record a forecast and score it later](docs/cli.md#score)

## In your agent

```bash
npx skills add mohamedzhioua/agentpace
```

or, in Claude Code 2.1.275 or later, as a plugin:

```text
/plugin install agentpace --marketplace mohamedzhioua/agentpace
```

Install the CLI first ([Install](#install)). Install one route, not both, or each skill loads twice. Then ask "How long will the billing feature take?".

| Skill | Say this | You get |
|---|---|---|
| [`agentpace`](skills/agentpace/SKILL.md) | "How long will the billing feature take?", or "my manager says this is a 3-month project" | The work split into agent tasks, a measured P50/P80/P90 range with its critical path, the human part on its own line, and any quoted timeline shown beside it as unverified. Ask it to record the forecast, and when you tell it in the same conversation that the work is done, it scores the forecast against the session you name or your own timed figure |
| [`/pace-estimate`](skills/pace-estimate/SKILL.md) | `/pace-estimate plan.json`, or a task list | The same estimate for a plan you hand it, with the same record and score when you ask |
| [`/pace-log`](skills/pace-log/SKILL.md) | `/pace-log`, "log my agent runs", "that run was a bug fix" | Your runs ingested into `~/.agentpace`, labels corrected, and the opt-in hook that logs each run as it finishes |
| [`/pace-share`](skills/pace-share/SKILL.md) | `/pace-share`, only when you ask | The exact rows you could contribute, previewed first. It writes a file only after you say yes, and sends nothing |

`agentpace` triggers by itself. The three `/pace-*` skills run when you call them; the plugin names them `/agentpace:pace-estimate`, `/agentpace:pace-log` and `/agentpace:pace-share`. Without Node, copy the four folders under [skills/](skills/) into your agent's skills folder, for example `~/.claude/skills/` for Claude Code. No skills in your assistant? Paste [the portable prompt](skills/agentpace/assets/portable-prompt.md).

## How often it is wrong

**Bottom line.** On <!-- claim:plan_sessions -->64<!-- /claim --> held-out sessions, the whole-session P80 covered <!-- claim:plan_p80 -->81% (CI 70% to 91%)<!-- /claim --> and the P90 covered <!-- claim:plan_p90 -->91% (CI 83% to 97%)<!-- /claim -->. For a single task, the P80 covered <!-- claim:task_p80 -->80.7% (CI 75.0% to 86.2%)<!-- /claim -->, but the median miss of its P50 is <!-- claim:task_mdape -->76%<!-- /claim -->, so plan on the range, never the middle. Calibration drifts from week to week: per-session P80 coverage ran from <!-- claim:weekly_p80 -->66% to 86%<!-- /claim -->.

Forecasts use only what is known before a run: model, kind and risk. Whole sessions are held out, so no run can leak into its own forecast. A session counts in the week it began, with every run it made later. These headline numbers come from the same time folds that chose the method, so treat them as slightly optimistic. Weeks after <!-- claim:selection_last_week -->2026-W45<!-- /claim --> form a locked holdout that never takes part in selection. Its status: <!-- claim:locked_status -->ok<!-- /claim -->. On <!-- claim:locked_sessions -->89<!-- /claim --> whole sessions from those weeks the P80 covered <!-- claim:locked_plan_p80 -->93%<!-- /claim --> and the P90 <!-- claim:locked_plan_p90 -->98%<!-- /claim -->; a single task's P80 covered <!-- claim:locked_task_p80 -->80.0% (CI 75.0% to 84.3%)<!-- /claim -->, and week by week it ran from <!-- claim:locked_weekly_p80 -->71% to 88%<!-- /claim -->. This is the forward test. Coverage above target is also a miss, on the cautious side: on those sessions the P50 covered <!-- claim:locked_plan_p50 -->63%<!-- /claim -->, and the P90 was typically <!-- claim:locked_plan_width -->3.2x<!-- /claim --> the P50. Every interval in this section is a 95% bootstrap interval that resamples whole sessions.

**Where it falls short.**

- The median error on a single task is <!-- claim:task_mdape -->76%<!-- /claim -->. Use the range, not the middle.
- The whole-session test knows two things that a real forecast does not: the tasks each session really ran, and how many ran at once. So it tests the range for a plan that is already right, not how well a plan can be written before the work.
- Pooled, P80 coverage is <!-- claim:task_p80_row -->89.8%<!-- /claim --> when each run counts equally rather than each session, so the ranges are too wide for the small, fast runs that dominate the row count.
- The report lists <!-- claim:loss_count -->16<!-- /claim --> places where a baseline won. That list is generated, so it cannot be edited out.
- On the project split, which runs over both harnesses and where the largest project, a <!-- claim:project_top_harness -->codex<!-- /claim --> one, holds <!-- claim:project_top_sessions -->137 of 329<!-- /claim --> held-out sessions, P80 coverage is <!-- claim:project_p80 -->81.6%<!-- /claim -->. The contributor split <!-- claim:contributor_split -->could not run (1 contributor)<!-- /claim -->.

Every number here comes from the published rows. `agentpace backtest` regenerates them, and CI fails if they drift. The [full report](docs/backtest.md) has every split, every baseline and every loss.

## Install

```bash
uv tool install agentpace
```

`pipx install agentpace` works too. It needs Python 3.10 or later and has no dependencies. After installing, drop `uvx` from the commands above.

| You want to | Works with |
|---|---|
| Estimate a plan | Anything. The published runs ship inside the package |
| Add your own runs | Claude Code (subagent runs) and Codex (one turn per run) |
| Add runs of Gemini CLI, OpenCode or Cline | Experimental, [not yet verified on real sessions](docs/verify-adapter.md) |

## Commands

| Command | What it does |
|---|---|
| `agentpace estimate` | P50, P80 and P90 for a plan. `--tokens` adds a token range, `--record` keeps the forecast |
| `agentpace compare <a> <b>` | Two plans side by side on the same data |
| `agentpace score [id]` | Score a recorded forecast against the session that did the work |
| `agentpace remaining <id>` | The time left of a recorded forecast, by P50, P80 and P90 |
| `agentpace ingest` | Read your own agent runs into `~/.agentpace`, on your machine |
| `agentpace share` | Preview the exact rows you could contribute |

The [command reference](docs/cli.md) has all of them. To log every run as it finishes, add the opt-in hook that [`/pace-log`](skills/pace-log/SKILL.md) shows or, in Claude Code 2.1.275 or later, install the opt-in [`agentpace-hooks`](plugins/agentpace-hooks/README.md) plugin: `/plugin install agentpace-hooks --marketplace mohamedzhioua/agentpace`. Use one of the two, not both, or the ingest runs twice. The [leaderboard](https://mohamedzhioua.github.io/agentpace/) shows the recorded times by model and kind.

## Privacy

agentpace never stores prompts, code or commit messages, and the rows you publish hold no content, file paths or repo names. Paths live in one local place, the ingest cache in `~/.agentpace/`, which is never shared. It holds two kinds: the path of each transcript, so the next ingest re-reads only what changed, and the project folder (for Codex, the working folder), which reaches a row only as a keyed hash.

- **What gets read.** From each transcript: timestamps, model ids, token counts, tool names, error flags and two metadata keys, plus the project folder as a hash input. JSON is decoded one line at a time, so other text passes through memory, but only those values are copied out. A test plants marker strings in every sensitive field and proves none reach any output.
- **What a row holds.** Only the fields in [schema/run.schema.json](schema/run.schema.json). Every string is an enum or a strict pattern, so free text has nowhere to land.
- **Who you are.** Keyed hashes under a random secret that never leaves your machine. No email, handle or hostname goes in, so nobody can reverse them by guessing names.
- **Nothing is sent.** There is no network code in this package at all, and a test fails if any is added. Contributing is a git push you run yourself. The site loads nothing from anywhere else.

Rows are not anonymous in every sense. They link to each other, they show roughly when you worked, and a pull request ties them to your GitHub account. `agentpace share` says so before it writes anything.

## Limits

- **One person's runs.** All of them come from <!-- claim:contributors -->1<!-- /claim --> contributor, across <!-- claim:projects -->92<!-- /claim --> projects and <!-- claim:sessions -->593<!-- /claim --> sessions. Your setup may be faster or slower.
- **Not a ranking of models.** People give harder work to stronger models.
- **Kinds are coarse.** The rows record implementation work of any kind as `feature`, and the size of your repository is not known.
- **Failed runs are under-counted,** so the P90 may run low.
- **Dependencies are untested.** The rows do not record them.

[All limits, with numbers](docs/limitations.md)

## Contribute

The most useful thing you can do is share your runs: a second person's data is what this project lacks most ([issue #2](https://github.com/mohamedzhioua/agentpace/issues/2)). Sharing is opt-in, and your rows join a public-domain dataset.

```bash
agentpace ingest
agentpace share --dry-run    # prints the exact rows and writes nothing
```

[CONTRIBUTING.md](CONTRIBUTING.md) has the steps after that, and how to work on the code. The [pilot](https://github.com/mohamedzhioua/agentpace/blob/main/docs/pilot.md) tests whether the range helps you plan: two forecasts on your own work, until 31 January ([sign up](https://github.com/mohamedzhioua/agentpace/issues/68)). The reasoning behind the design is in [docs/DESIGN.md](docs/DESIGN.md).

## License

Code: [MIT](LICENSE). Data: [CC0-1.0](data/LICENSE).
