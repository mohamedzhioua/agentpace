# Re-answer a quoted timeline

Suppose someone has called a customer-import feature "a 3-month project". The skill splits it into agent tasks, as in [examples/quote-plan.json](../examples/quote-plan.json), and passes the quote on exactly as it was given:

```bash
agentpace estimate examples/quote-plan.json --quoted "3 months"
```

```text
<!-- claim:quote_example_output -->
Plan total on the session clock: P50 3.5 h, P80 7.4 h, P90 11.1 h
Quoted: "3 months" (calendar time, as quoted; unverified, not converted)
The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so waiting on you between runs sits inside the total up to that cap.
Human part (review, testing, decisions, waiting between agent turns): not measured. No allowance for it is added to the total above. State the human part separately; do not derive it from the plan total.

task               P50        P80        P90  critical  cell (n)
schema          24 min     61 min      1.7 h     100%  feature x normal x claude-opus-5-5 (n=502)
importer        24 min     61 min      1.7 h      41%  feature x normal x claude-opus-5-5 (n=502)
api             24 min     61 min      1.7 h      59%  feature x normal x claude-opus-5-5 (n=502)
settings-ui     24 min     62 min      1.7 h      26%  feature x normal x claude-opus-5-5 (n=502)
tests           42 min      2.0 h      3.5 h      74%  tests x normal x claude-opus-5-5 (n=3)
review           3 min      8 min     13 min     100%  review x low x claude-opus-5-5 (n=1943)

Critical path: schema -> importer -> tests -> review (longest in 41% of simulations)
Effective parallelism at cap 2 (agent_cap is 3, but this plan can run at most 2 tasks at once): 0.91 (from 39 sessions). Throughput set the total in 92% of simulations.
Method: shrunk. 5384 runs, 67 not completed so excluded. 20000 simulations, seed 20261107.
Not completed, by harness: claude-code 28 of 5184 (0.5%; 6 failed, 22 unknown), codex 39 of 267 (14.6%; 37 failed, 2 unknown). These are recorded harness outcomes, not task acceptance, and they are left out of the fit.
Rows: completed runs from 2026-W40 to 2026-W50. Latest week by model in this plan: claude-opus-5-5 2026-W50.

Warnings:
  - cell tests x normal x claude-opus-5-5: n=3, effective n=3.0, below 30. Mean shrunk toward broader cells; residuals pooled from all; interval widened.
<!-- /claim -->
```

The quote is calendar time, as quoted, and nothing has checked it. The range is built from measured agent runs on the session clock, which counts the gaps between runs up to the idle cap. The human part is stated apart, on its own line, and no allowance for it is added to either. The quote is shown beside the range, never converted or set against it.
