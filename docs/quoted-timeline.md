# Re-answer a quoted timeline

Suppose someone has called a customer-import feature "a 3-month project". The skill splits it into agent tasks, as in [examples/quote-plan.json](../examples/quote-plan.json), and passes the quote on exactly as it was given:

```bash
agentpace estimate examples/quote-plan.json --quoted "3 months"
```

<!-- claim:quote_example_output -->
```text
Plan total on the session clock: P50 3.8 h, P80 7.8 h, P90 11.5 h
Quoted: "3 months" (calendar time, as quoted; unverified, not converted)
The session clock counts agent runs and the gaps between them, each gap up to the idle cap (900 s by default), so waiting on you between runs sits inside the total up to that cap.
Human part (review, testing, decisions, waiting between agent turns): not measured. No allowance for it is added to the total above. State the human part separately; do not derive it from the plan total.

task               P50        P80        P90  critical  cell (n)
schema          25 min     67 min      1.9 h     100%  feature x normal x claude-opus-5-5 (n=543)
importer        25 min     69 min      1.9 h      41%  feature x normal x claude-opus-5-5 (n=543)
api             26 min     67 min      1.9 h      59%  feature x normal x claude-opus-5-5 (n=543)
settings-ui     25 min     66 min      1.9 h      27%  feature x normal x claude-opus-5-5 (n=543)
tests           42 min      2.0 h      3.4 h      73%  tests x normal x claude-opus-5-5 (n=3)
review           3 min      8 min     13 min     100%  review x low x claude-opus-5-5 (n=1953)

Critical path: schema -> importer -> tests -> review (longest in 41% of simulations)
Effective parallelism at cap 2 (agent_cap is 3, but this plan can run at most 2 tasks at once): 0.91 (from 43 sessions). Throughput set the total in 91% of simulations.
Method: shrunk. 5925 runs, 89 not completed so excluded. 20000 simulations, seed 20261107.
Not completed, by harness: claude-code 40 of 5622 (0.7%; 12 failed, 28 unknown), codex 49 of 392 (12.5%; 47 failed, 2 unknown). These are recorded harness outcomes, not task acceptance, and they are left out of the fit.
Rows: completed runs from 2026-W40 to 2026-W52. Latest week by model in this plan: claude-opus-5-5 2026-W52.

Warnings:
  - cell tests x normal x claude-opus-5-5: n=3, effective n=3.0, below 30. Mean shrunk toward broader cells; residuals pooled from all; interval widened.
```
<!-- /claim -->

The quote is calendar time, as quoted, and nothing has checked it. The range is built from measured agent runs on the session clock, which counts the gaps between runs up to the idle cap. The human part is stated apart, on its own line, and no allowance for it is added to either. The quote is shown beside the range, never converted or set against it.
