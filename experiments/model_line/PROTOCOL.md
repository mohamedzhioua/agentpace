# `model-line-v1`: registration protocol

**Status:** registered, frozen. **Registered:** 2027-01-01, on `main` at `267975e` (agentpace 0.19.3), before any run row from ISO week 2026-W51 or later existed in `data/runs/`. **Ruled by:** Fable 5.2, with an independent answer from Opus 5.6 on the same brief, both at the highest effort (DESIGN section 11, "Ruling for the 0.20 round").

This file is the registration. Its definition, streams, gates and decision rule do not change after it is pushed: any change is `model-line-v2`, registered before the weeks it is scored on.

**Why.** A plan that names a model with no recorded run in its `kind × risk` takes that cell's mean, whatever the model. For `feature × normal` that mean mixes two model lines whose medians in the published rows are 30 times apart, so a new version of the slower line is answered mostly from the faster line. `model-line-v1` asks whether the nearest recorded version of the same line forecasts such a run better.

**It is a rule on the question, and it ships.** Unlike `model-offset-v1`, it is applied by `estimate` and `compare` from 0.20 on, at the plan boundary, with a label in the output. It was ruled on grounds that need no score: the label names the model whose range is shown, and that range is one the backtest scores. This registration is how the rule can be found wrong. It claims no accuracy.

## What had been seen

- **Published rows, up to 2026-W50.** The Opus advisor tried the rule on them before it was registered. Of the held-out runs in all nine time folds, 173 fell on a model with no run in their cell, and 38 of those had an earlier version of their line there. None of the 38 is an Opus run and none is a `feature` run. That is too thin for a claim, and none is made.
- **Local, unpublished rows.** The main session of this round had looked at run times from 2026-W51 to 2026-W53 on the maintainer's machine, Opus 5.6 runs among them, before the rule was written. The advisor who wrote the rule had not. The advisor who chose it was told.
- **So weeks 2026-W46 to 2026-W53 never count for this rule.** A report may print them as "rule fixed before these rows were published", and no decision reads them.

## Definition

**Line and version.** A model family as `ingest.normalize_model` stores it is split at its hyphens into words and numbers. The numbers, in order, are the version, compared as a tuple of integers with missing places read as 0. The words, in order, are the line. So `claude-opus-5-5` is line `claude-opus`, version (5, 5); `gpt-6.1-sol` is line `gpt-sol`, version (6, 1); `gpt-6-sol` is version (6, 0). A family with no number, and `other`, has no line.

**Stand-in.** For a query with `task_kind`, `risk` and `model`, and a set of training rows: if a completed run with a duration has that kind, risk and model, there is no stand-in. Otherwise take the models of the same line that have such a run in that kind and risk. The stand-in is the one with the highest version below the asked version; if there is none below, the one with the lowest version above it; if there is none at all, there is no stand-in.

**Query.** With a stand-in, `L = base.locate(query with model = stand-in)`. Without one, `L = base.locate(query)`. `base = est.fit(fold.train, "shrunk")`, unchanged. `fit`, `locate`, the five candidates and the frozen fixture are not touched.

## Forecasts

Task: the loop of `backtest._candidate` with the query above, `est.cell_quantiles` called once per distinct query per fold, `rng = random.Random(f"{backtest.SEED}:model-line-v1:False")`, one stream in fold order over `[*time, *locked]`. Incumbent: the report's own `shrunk` forecasts. Both as `model-offset-v1` takes them. Plan: `est.estimate` on Claude Code sessions with 5 or more completed runs, each task located as above, `backtest.PLAN_DRAWS`, `backtest.SEED`.

**Scored weeks:** the locked weeks from 2027-W01 on, and no other. **Affected:** a held-out row in those weeks for which a stand-in exists. A session is affected when any of its rows is. Every harness counts, because a Codex user meets the same case.

## Decision

- **G0, gates:** `docs/backtest.json` `locked.status == "ok"`, at least 10 affected sessions and at least 50 affected rows.
- **G1:** the 95% session-bootstrap interval of `model-line-v1`'s pinball loss minus the incumbent's, on the affected sessions' forecasts, has its upper end below zero. Stream `random.Random(f"{SEED}:model-line-v1:affected")`.
- **G2:** session-weighted P80 and P90 coverage on affected rows at least the incumbent's minus 5 points.
- **G3:** plan pinball on affected sessions at most 1.05 times the incumbent's, point estimate.
- **At each data change, if G0 holds, decide once.** "win" when G1 to G3 hold. "lose" when G1's lower end is above zero. "not shown" otherwise. All three close the experiment.
- **After "lose",** a ruling withdraws the rule from `estimate` and `compare` in the next release. After "win" or "not shown" the rule and its label stay, and DESIGN says which it was.
- If G0 has not held by the data change that closes 2027-W26, it closes as "not testable", and the label stays.

A model is affected only until its first completed run in a cell enters the training weeks, so one new model gives few rows. The gates may never be met. That is a limit of the test, not a result.

## Report

`python -m experiments.model_line` and its `--check` are written with the first data change that holds a row from 2027-W01 or later, before that change's rows are scored. They follow this file. No number from the experiment enters the README, the site or a claim.
