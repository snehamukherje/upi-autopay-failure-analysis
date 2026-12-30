# UPI AutoPay failure analysis and Smart Retry

A product case study on failed UPI AutoPay payments: what goes wrong, which retries are worth sending, and whether a model is worth building. The data is simulated, so this is a method demo, not a launch.

## The question

When a recurring payment fails, what should a platform do next? Retry the same way every time, retry differently depending on why it failed, or build a prediction model?

## What I found

All numbers come from `analysis.py` and `retry_model.py` (see `results/`). The core ones can also be checked in plain SQL (`sql/queries.sql`).

| | Number |
| :--- | :--- |
| Billing cycles / payment attempts | 37,515 / 50,000 |
| First attempt failure rate, peak (10 AM to 1 PM) vs off-peak | 32.7% vs 15.4% |
| Share of peak failures that are system failures (timeout or congestion) | 67.3% |
| Retry success after insufficient funds vs other reasons | 38.6% vs 68.9% to 76.4% |
| Retry success after a bank timeout, off-peak slot vs peak slot | 85.9% vs 66.5% |
| Upper bound if peak slot retries after system failures matched off-peak ones | retry success 60.0% to 67.9%, about 995 more recovered payments |
| Test months AUC: reason-only rule / logistic regression / boosted trees | 0.675 / 0.714 / 0.714 |

The decision: test three simple rules (move system failure retries off-peak, keep but reschedule insufficient funds retries, fix missing notices at the source) before building any model. Skipping insufficient funds retries would save 36.2% of retries but lose 22.8% of recoveries.

Read the product thinking in [docs/PRD.md](docs/PRD.md) and [docs/DECISION_MEMO.md](docs/DECISION_MEMO.md).

![charts](results/charts.png)

## Repository

| File | What it is |
| :--- | :--- |
| `analysis.py` | Computes every headline number. Writes `results/metrics.json`, `results/retry_success_by_reason.csv`, `results/charts.png` |
| `sql/queries.sql`, `run_sql.py` | The core failure and retry numbers in SQL (window functions, CTEs), run on SQLite |
| `retry_model.py` | Compares a rule, logistic regression and boosted trees on later months. Writes `results/model_results.json`, `results/policy_tradeoff.csv` |
| `docs/PRD.md` | One page product requirements: problem, metrics, rules, A/B test plan, risks |
| `docs/DECISION_MEMO.md` | Rules first, model later, and why |
| `subscription_logs.csv` | The simulated payment logs (50,000 rows) |
| `Smart-Retry-Case-Study-Deck.pdf` | Four slide case study deck. Every number in it comes from `results/` |

The first version of the deck used numbers that the code could not reproduce, so it was replaced. It is still in the git history.

## Run it

```
pip install -r requirements.txt
python analysis.py
python retry_model.py
python run_sql.py
```

## Limits, stated plainly

- The data is simulated. Patterns are likely cleaner than real ones.
- Every retry in the data happens exactly 24 hours after the original attempt. So the data can show who to retry, but not when to retry. The off-peak idea rests on a gap between slots and needs an A/B test.
- Only 167 retries happened between 3 and 5 AM (66.5% success against 59.9% for the rest), too few to conclude anything on their own.
- Compliance rules on retries and debit timing are not checked here.

## Definitions

- Peak: payments scheduled from 10:00 to 12:59.
- System failure: Bank_Timeout or Peak_Hour_Congestion.
- Retry success: a retry that ends in a successful debit.
