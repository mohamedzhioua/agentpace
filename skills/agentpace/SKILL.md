---
name: agentpace
description: Estimates how long software work will take when coding agents do it, from measured agent runs, as P50/P80/P90 ranges with a critical path and the human part stated separately. Use whenever anyone asks how long software work will take, a feature, a fix, a plan, a roadmap or a task list, even when agents are not mentioned, and whenever a timeline is quoted in days, weeks or months. Assume agents do the implementation unless told otherwise. Not for non-software work.
license: MIT
compatibility: Requires Python 3.10+ and the agentpace CLI. No network access is needed at run time.
---

# agentpace

**Use when** someone asks how long software work will take, or quotes a timeline in days, weeks or months for work agents will do.

**Produces** a measured P50/P80/P90 range with its critical path, the human part on its own line, and any quoted timeline shown beside it as unverified.

Answer "how long will this take?" with measured ranges from real agent runs, and state the human part on its own. Do not quote human-team timelines, and never give a single number.

This skill triggers on natural-language questions. `/pace-estimate` (`/agentpace:pace-estimate` when installed as a Claude Code plugin) is the explicit command for a given plan.

## Check the tool

Run `agentpace --version`. If that fails, show the install command below and stop there: installing is the user's call, so do not install anything without being asked. If they would rather not install it, answer from [assets/portable-prompt.md](assets/portable-prompt.md) and label the result a rule of thumb.

```text
uv tool install agentpace
```

## Estimate

1. Assume agents do the implementation unless the user says otherwise. If it is unclear and the answer would change, ask once.
2. Break the work into tasks an agent would run as separate runs.
3. Give each task an `id` and a `kind`, plus `depends_on` when it must wait for another task. Set `model` to the model that will run it when you know it, and `agent_cap` to the number of agents that will run at once. Leave `risk` out, except for research (below).
4. Write the plan to a new file and run the estimator on that file. Use an existing plan file instead only when the user names it or this conversation has already made it the plan for this work. A file that just happens to be in the folder, `plan.json` included, is not evidence that it describes the request: never estimate it as the answer and never overwrite it. If it might be the plan they mean, ask which to use before running anything. In the commands below, `<file>` is the file you wrote, or the one the user named.

```json
{
  "agent_cap": 3,
  "model": "claude-opus-5-5",
  "tasks": [
    { "id": "survey", "kind": "other", "risk": "low" },
    { "id": "schema", "kind": "feature", "depends_on": ["survey"] },
    { "id": "api", "kind": "feature", "depends_on": ["schema"] },
    { "id": "review", "kind": "review", "depends_on": ["api"] }
  ]
}
```

```text
agentpace estimate <file>
```

For a question about a short chain of tasks, each waiting on the one before, with one model for all or none, and no research task, you may skip the file: give the kinds in order, split at commas. `--model` is the model of every task. It runs at `agent_cap` 1 and ends with a line that says the tasks run one after another. For tasks side by side, or a research task, write the file.

```text
agentpace estimate --tasks "feature, feature, review" --model claude-opus-5-5
```

- Kinds: `feature`, `bugfix`, `refactor`, `migration`, `tests`, `docs`, `review`, `other`, as the data records them: `feature` is implementation work of any kind, `review` a read-only review, `other` anything else.
- Risk: leave it out. In the rows it is the agent's role, not how hard or how reversible the work is, so `high` buys nothing, and the output says when a written risk was not used. The one exception is research: `other` with `risk: low`, a recorded cell.
- Model: set `model` whenever you know which model will run the task; it is the strongest split in the data.
- `bugfix`, `refactor` and `migration` have few or no seed runs: an estimate with them leans on broader runs, up to all runs, and says so; pass that on rather than relabel the work. The one exception is a warning that itself says to give the task the kind `feature`: then you may run again with `feature` for the tasks of that cell, and say that you did.

## Re-answer a human quote

When the conversation already holds a timeline in days, weeks or months, from the user, a document or an earlier answer, estimate the plan anyway, and pass the quote verbatim, in the words it was given:

```text
agentpace estimate <file> --quoted "3 months"
```

The output then has a `Quoted:` line under the total, marking the quote as calendar time, as quoted and unverified. Relay that line as printed, beside the measured range, and leave the two side by side: the measured range is the plan total on the session clock, and the human part stays on its own line. Never convert the quote, and never compare it with the range or give a ratio or difference between them. Do not guess what the quote counts, and do not call the difference the human part. Say why in one sentence: nobody has checked what the quote counts, so a ratio or a difference would look like a measurement and is not one, and the human part is never derived from the plan total.

If the user wants to see later which number held, offer the cycle under Record, work, score.

## Report the result

- Start the answer with one fenced code block, tagged `text`, holding the CLI's own lines copied character for character: with `--record`, the `recorded forecast <id> in <path>` line first; then the `Plan total on the session clock:` line, each `Model:` line as printed when there are any, the `Quoted:` line as printed when there is one, the `Idle cap:` line as printed when there is one, the session-clock line and the human part line, the `Review capacity:` line as printed when there is one, and the whole `Warnings:` block, heading included, when the output has one. Nothing inside the block is reworded, shortened, merged, rounded or re-ordered; whatever you want to say about a line goes below the block. Copy each line from its own line of the output, to its last word: two warnings can start alike and end differently. Recommend P80 for planning.
- A `Model:` line says whose runs the range comes from when that is not simply the model asked: another version of it, several models mixed, or the newest version for a name that gave none. Relay it as printed. Never call such a range a forecast for the model asked, and never leave the line out because the same sentence is also a warning.
- Pass on the session-clock line and the human part line as the CLI prints them. The first says that gaps between runs count toward the total up to the idle cap, so short waits on the user sit inside it. So below the block, name the numbers as the CLI does, "the plan total on the session clock" or "the P80 on the session clock", with the CLI's value and unit, and never as hours of agent time, active time, working time or effort. When you say what the total or its P80 covers, say what the session-clock line says: agent runs and the gaps between them, each gap up to the idle cap. That is more than agent time or agent work, so never call it that, not even to set it against the human part. Tell the user plainly what the range leaves open: it adds no allowance for their own review, testing and decisions, or for waiting beyond the idle cap, so on the calendar the work can take longer than the range says. Say the other half with it: waits shorter than the idle cap already sit inside the session clock. That is why "not included" alone is only half true, and why you never tell the user to add the human part to the total or to count it on top: a full human figure on top would count those short waits twice. If you show the per-task rows, call them agent run time, not the session clock. Unmeasured, the human part line says no allowance for review, testing, decisions and waiting between agent turns is added. Measured by `agentpace turns`, it quotes the user's own wait per human turn, from their local history. Either way, do not derive a number for it from the total, and do not multiply the per-turn wait by a guessed number of turns. If the user gives their own figure, repeat it and label it as theirs.
- If the user states their review capacity, such as "4 PRs a day", pass it verbatim with `--review-capacity "<figure>"`, relay the `Review capacity:` line as printed, and never turn it into a timeline. Pass the figure itself, not the sentence around it, in at most 80 characters; if it does not fit, leave the flag off and repeat the user's figure as theirs beside the result.
- When the block has an `Idle cap:` line, it says which idle cap the rows behind the range were clipped at, and whether they share one clock. Pass it on as printed; do not explain it away, and do not rename, delete or edit anything in `~/.agentpace` because of it unless the user asks. If the CLI refuses instead of answering, with one line starting `agentpace:`, relay that line as printed and stop: no range, and no retry with other flags.
- Name the critical path and the effective parallelism. For a plan of one task, the output says instead that the plan total is its task row; pass that on. Do not pass `--short`: it leaves out lines this answer names.
- Pass every warning on, as printed. One names a cell with no or few recorded runs and says what the range could not use (the kind, the risk level or the model) and where it leaned instead; one says a written risk or size was not used; one counts keys of the plan that were not read; one says parallelism was assumed.
- Do not state a single number, even when pressed. If someone needs one figure to plan around, give the P80 and call it the P80.

## Record, work, score

Use this when the user asks to check later how the range held up. When they have not asked, you may offer it, and record nothing until they say yes: a recorded forecast is a line in their own ledger, `~/.agentpace/forecasts.jsonl`.

1. **Record.** Run the same `agentpace estimate <file>` command with `--record` added. Add `--plan-name "<name>"` only with a short name the user gave or agreed to: one line, at most 80 characters, never a file name. When re-estimating a plan already recorded, add `--revises <id>` with that forecast's id: the revision is a new forecast, and the original stays as it was. The `recorded forecast <id> in <path>` line goes first in the block, as printed; giving the id in your own words does not replace it.
2. **Work.** The user does the work, in a session started after the forecast. Once they say it is done, run `agentpace ingest` (`--source codex` for Codex) so that session is in the store, and say which harness you ingested; it does no harm when the hook already logged it. Leave `--idle-cap` alone.
3. **Score.** `agentpace score` with no id lists the forecasts not yet scored, with id, issue date, P80, and the plan name and the forecast it revises when they were recorded; `agentpace runs` lists run references. Take the forecast id from this conversation or from that list; when the list holds more than one and the user has not said which, ask. Ask the user which session did this work, and run `agentpace score <id> --session <ref>` only on the one they name. Never pick a session yourself, not even the latest one. A session fits only when it held all of this plan's work and nothing else; when none does, only the user's own timed figure can score it. If the user timed the work themselves, run `agentpace score <id> --actual "<their figure>"` instead, the figure as a number and a unit (`min`, `h`, `d`, `w` or `mo`): that actual is attested by them, so never work one out yourself, from run durations, timestamps or anything else. Relay the output lines as printed, inside a fenced `text` block, every character of the id and a `note:` line included. A session of one completed run scores only a plan of one task, and is compared with that task's row, agent run time, not the plan total; the `Forecast` line says so. If the CLI refuses at any step of this cycle, with one line starting `agentpace:`, relay that line as printed and stop: no retry with other flags or another session, no figure of your own, and nothing in `~/.agentpace` renamed, deleted or edited unless the user asks.
4. **How they held up.** `agentpace score` with no id also shows how the scored forecasts held up. Those verified by a session and those attested by the user are rated apart, and each group shows rates only from 5 scored forecasts. Relay those lines as printed. Never compute a rate yourself, and never call the rates published data or a measure of agentpace's accuracy: they are the user's own forecasts, kept on their machine.

## Limits to state when they matter

- The seed data is one person's workflow, so it may not resemble the user's. `agentpace ingest` pools the user's own runs with it; `--data ~/.agentpace/runs.jsonl` uses only theirs. The Gemini CLI, OpenCode and Cline adapters are experimental, not yet verified on real sessions, so say so when an estimate leans on rows from them.
- Without reading prompts, metadata cannot separate features from bug fixes or refactors, so those kinds may share data.
- `size` is ignored unless `--use-size` is passed, because stored size is measured after a run. Do not pass it unless the user asks.

See [references/method.md](references/method.md) for how the estimate works.
