# Decision memo: rules first, model later

Decision: run an A/B test of three retry rules (docs/PRD.md, section 5). Do not build a prediction model yet.

## Why

1. The problem is concentrated. Peak window failures are 32.7% against 15.4% off-peak, and two thirds of peak failures are system failures that a retry can fix.
2. One reason stands out. Retries after insufficient funds succeed 38.6% of the time and make up 54.3% of all failed retries.
3. A simple rule captures most of what a model can. Logistic regression (AUC 0.714) beats a reason-only rule (0.675), but the gain comes from adding the time slot, which is also a rule. Gradient boosted trees (0.714) add nothing.
4. Skipping retries is the wrong lever. Dropping insufficient funds retries saves 36.2% of retries but loses 22.8% of recoveries.

## What we do not know

- Whether the slot gap is causal. It holds inside every failure reason, but all retries here were 24 hours after the original, so we never saw a payment retried at a different time of day. Only the A/B test can answer this.
- Whether a heads-up message helps customers with insufficient funds. It is a hypothesis.
- How much of this survives on real data. This data is simulated.

## When to revisit a model

- The version 1 test shows a gap between the rules and the best possible choice.
- We get inputs that rules cannot use, such as balance signals or salary dates.
- Volume is high enough to test a model against the rules with a proper A/B test.

## Ship, hold or stop

- Ship to a 5% test: yes, once compliance confirms the retry timing rules.
- Stop the test if any guardrail in the PRD gets worse against control.
