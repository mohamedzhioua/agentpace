# How agentpace compares

Read from each project's README on 2027-01-01, at the commits in the last column. We did not run the other tools. The figures in their column are theirs, as they state them. If something here is wrong or old, please [open an issue](https://github.com/mohamedzhioua/agentpace/issues).

## Which tool for which question

- **How long will this plan of agent tasks take, and how far can I trust the answer?** agentpace.
- **How long until the task in front of me is done?** A live tool, such as tidemark, claude-eta or ai-time-estimator. agentpace has no live display.
- **What will it cost, and what would a person need for it?** agent-estimate gives a cost and a human-speed figure. agentpace gives neither.
- **How much of my week and my usage limit will a project take?** mythical-agent-month separates agent time, human effort, waiting and usage.

## Side by side

| Tool | Where its numbers come from | What it prints | Its own check, as it states it | Read at |
|---|---|---|---|---|
| **agentpace** | Measured runs, published in the repo as rows | P50, P80 and P90 for a whole plan, on the session clock | [Held-out weeks and projects](backtest.md), with every loss, regenerated in CI | this repo |
| [agent-estimate](https://github.com/kiloloop/agent-estimate) | PERT tiers, with priors from 33 coding and 6 brainstorm dispatches | Best, expected and worst case, a human-speed figure and a cost | Single jobs, hits and misses, in its README | `0a467fe` |
| [ai-time-estimator](https://github.com/noambrand/ai-time-estimator) | Claude's own range, widened, beside your past sessions | A range in minutes for the next answer | 81 of 100 inside the range for Opus 5.6, on 508 jobs of its author | `7eb4132` |
| [mythical-agent-month](https://github.com/MedAdemBHA/mythical-agent-month) | 398 subagent runs of one build | Likely, range and plan, with human effort and waiting | One held-out part of that build: -37% for likely, -19% for plan | `b60165f` |
| [tidemark](https://github.com/Sagargupta16/tidemark) | Your past asks, Claude's corrected guess and the pace of the steps | A live range for the time left | How it was judged is in its docs | `29dbea6` |
| [Agent-eta](https://github.com/jaymay549/Agent-eta) | Your own finished tasks, which correct the agent's guess | Low, middle and high | Median miss from 79 to 8 minutes, on 27 tasks of its author | `9ac2932` |
| [claude-eta](https://github.com/MMMProd-Org/claude-eta) | Your own sessions, through hooks | P50 and P80 for the current turn | P80 typically holds for 75 to 80% of prompts | `5448ae4` |
| [agent-estimation](https://github.com/ZhangHanDong/agent-estimation) | Tool-call rounds at a fixed 3 minutes, with risk factors | Rounds and one time for the plan | Example prompts | `71a4697` |
| [web-dev-estimation](https://github.com/ecappa/web-dev-estimation) | The code it reads, and a table of multipliers for agents | A range for one web task or a batch | Example prompts | `c61fb1c` |

We found no file of raw runs in the other repositories. Most of them learn from your own history instead, on your machine, which agentpace does only when you ask with `ingest`.

## What each does better than agentpace

- **agent-estimate** starts from a sentence, a file or a list of GitHub issues, runs as a GitHub Action, and gives a cost.
- **ai-time-estimator** scores every estimate by itself when the job ends, and tells you its record in the next answer. Its check covers several models, each on more than 100 jobs.
- **mythical-agent-month** counts human effort, waiting and your weekly usage limit, each on its own line, and publishes its own held-out miss.
- **tidemark** needs no setup. It shows the time left above the prompt, and marks when a job waits for you.
- **Agent-eta** times the main conversation until the work is verified. agentpace times subagent runs in Claude Code and turns in Codex, not the main conversation.
- **claude-eta** gives a time for each turn while it runs, and notices repair loops.
- **agent-estimation** is the simplest model here to teach, and it needs no data and no program.
- **web-dev-estimation** estimates a batch of work from documents, before any history exists.

Smaller live displays are [agent-progress](https://github.com/csinva/agent-progress), a progress bar for long jobs, [claude-eta-statusline](https://github.com/jcpsimmons/claude-eta-statusline), a countdown in the status line, and [wen](https://github.com/0x2kNJ/wen), which plans tokens and models for a task.
