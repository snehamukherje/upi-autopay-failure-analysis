# PRD: Smarter retries for failed UPI AutoPay payments

Status: draft for discussion
Author: Sneha Mukherjee
Data: simulated (50,000 payment attempts, 37,515 billing cycles, January to June 2026). Every number below is produced by `analysis.py` or `retry_model.py` and saved in `results/`.

## 1. Problem

When a recurring debit fails, the merchant loses revenue and the customer may lose access without ever deciding to leave. This is involuntary churn.

- 9,076 of 37,515 billing cycles (24.2%) fail on the first attempt.
- Retries recover 82.5% of those, but 1,589 cycles (4.2%) still end unpaid.
- Today every failure gets the same treatment: one retry, exactly 24 hours later, at the same time of day.

## 2. Who is affected

- Subscribers: a failed payment can mean a lapsed plan they wanted to keep.
- Merchants: lost recurring revenue.
- The platform: every retry is load on a bank and a chance of a complaint.

## 3. What the data says

| Finding | Number |
| :--- | :--- |
| First attempt failure rate, peak window (10:00 to 12:59) vs off-peak | 32.7% vs 15.4% |
| Share of peak failures that are system failures (bank timeout or congestion) | 67.3% (off-peak: 29.6%) |
| Retry success after insufficient funds vs after other reasons | 38.6% vs 68.9% to 76.4% |
| Retries after insufficient funds, as a share of all retries and of failed retries | 35.4% and 54.3% |
| Retry success after a bank timeout, off-peak slot vs peak slot | 85.9% vs 66.5% |
| Retry success after insufficient funds, off-peak slot vs peak slot | 48.0% vs 30.3% |

The slot gap shows up inside every failure reason, so it is not just a mix effect. It is still an observed gap, not proof of cause. In this data every retry happens exactly 24 hours after the original attempt, so a retry is stuck in the same slot as the failure. We cannot test other retry times from this data, only compare slots that happened to differ.

Upper bound on the prize: 5,597 retries after system failures landed in the peak slot and succeeded 67.9% of the time, against 85.7% off-peak. If those had matched the off-peak rate, about 995 more payments would have been recovered. Retry success would move from 60.0% to 67.9%, which is about 20% of all failed retries (4,998). This assumes the gap is causal, so treat it as a ceiling.

## 4. Goal and metrics

Primary metric: retry success rate (baseline 60.0%).

Secondary:
- Share of billing cycles that end unpaid (baseline 4.2%).
- Days from first failure to recovery.

Guardrails (these must not get worse):
- Retries per failed payment, within bank and NPCI rules.
- Bank side error rate on retries.
- Support tickets and complaints per 1,000 payments.
- Duplicate or wrong debits: zero tolerance.

## 5. Proposal

Version 1 is rules only, no model.

| Failure reason | Rule |
| :--- | :--- |
| Bank timeout or congestion | Retry in an off-peak slot, not the same peak slot |
| Insufficient funds | Keep the retry, move it off-peak, and test a heads-up message to the customer before it |
| Pre-debit notice missing | Fix at the source: send the notice, then retry |

Why keep retrying after insufficient funds: skipping those retries would save 36.2% of retries but lose 22.8% of recovered payments in the test months. That is a bad trade.

Version 2 (only if the version 1 test leaves value on the table): score each retry with a small model and use the score to pick the slot and the order.

## 6. Why not start with a model

On the two test months (4,757 retries), a score based only on the failure reason reaches an AUC of 0.675. Logistic regression reaches 0.714 and gradient boosted trees also reach 0.714. The extra trees add nothing over the simple model, and most of the gain comes from two inputs, the reason and the slot. Both can be written as rules. A model starts to pay off when it can use inputs a rule cannot, such as real balance signals or salary dates, which this data does not have.

## 7. Experiment

- Randomise by user, 50/50. Control: today's behaviour. Treatment: the version 1 rules.
- Primary metric: retry success rate.
- Size: to detect +5 points on a 60% base, about 1,467 retries per arm. To detect +8 points, about 561 per arm. At this data's volume (about 2,080 retries a month) that is roughly six weeks at full traffic for +5 points.
- The heads-up message test for insufficient funds needs about 1,309 users per arm to detect +5 points. This data has 2,756 such failures in six months, so a small platform would need to run it for months, or only test a bigger effect.
- Rollout: 5%, then 25%, then 100%, with stop rules on the guardrails agreed with the bank, risk and support teams before launch.

## 8. Risks and open questions

- Compliance: retry limits, debit timing and customer notice rules from NPCI, RBI and each bank must be checked before any change. I have not verified current limits and this PRD does not assume them.
- The mandate may restrict the time of day a debit is allowed. Check that an off-peak slot is permitted.
- The data is simulated. Real patterns are usually noisier and weaker than these.
- The heads-up message needs a channel, wording and consent. Not designed here.
