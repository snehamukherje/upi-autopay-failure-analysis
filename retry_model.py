"""
Should a failed AutoPay payment be retried? A rule versus a small model.

Run:  python retry_model.py   (run analysis.py first is not required)
Writes results/model_results.json and results/policy_tradeoff.csv.

The product question
  Every failed payment in this data was retried, exactly 24 hours later. So we can
  honestly test WHO to retry (a selection decision): for any payment we choose to skip,
  we know what we would have lost, because it really was retried.
  We can NOT test WHEN to retry (3 to 5 AM and so on), because no retry ever
  happened at a different time of day than the original attempt. That needs an A/B test.

Three ways to score a retry (higher score = more likely to succeed)
  1. Rule:     success rate seen in training for the reason the last attempt failed.
  2. Logistic: logistic regression on reason, bank, peak hour, attempt number, amount.
  3. Boosted:  gradient boosted trees on the same inputs, as a "more powerful" check.

Split: train on billing cycles 2026-01 to 2026-04, test on 2026-05 and 2026-06.
Testing on later months, not a random split, is how this would be judged in real life.
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score

DATA = "subscription_logs.csv"
OUT = "results"
os.makedirs(OUT, exist_ok=True)

df = pd.read_csv(DATA, parse_dates=["scheduled_time"])
df["hour"] = df.scheduled_time.dt.hour
df["success"] = df.transaction_status.eq("Success")
df["is_peak"] = df.hour.between(10, 12)
df = df.sort_values(["user_id", "cycle_id", "attempt_number"])
df["prev_reason"] = df.groupby(["user_id", "cycle_id"]).failure_reason.shift()

# One row per retry. The question for each row: will this retry succeed?
r = df[df.attempt_number > 1].copy()
train = r[r.cycle_id <= "2026-04"]
test = r[r.cycle_id >= "2026-05"]


def features(d):
    x = pd.get_dummies(
        d[["prev_reason", "bank_name"]].astype(str), dtype=float
    )
    x["is_peak"] = d.is_peak.astype(float).values
    x["attempt_3"] = (d.attempt_number == 3).astype(float).values
    x["amount_k"] = d.amount_inr.values / 1000.0
    return x


x_train = features(train)
x_test = features(test).reindex(columns=x_train.columns, fill_value=0.0)
y_train, y_test = train.success.values, test.success.values

scores = {}

# 1. Rule: just look up the training success rate for each reason
rate = train.groupby("prev_reason").success.mean()
scores["rule_by_reason"] = test.prev_reason.map(rate).values

# 2. Logistic regression
lr = LogisticRegression(max_iter=1000).fit(x_train, y_train)
scores["logistic_regression"] = lr.predict_proba(x_test)[:, 1]

# 3. Gradient boosted trees
gb = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.1, random_state=0)
gb.fit(x_train, y_train)
scores["boosted_trees"] = gb.predict_proba(x_test)[:, 1]

results = {
    "train_retries": int(len(train)),
    "test_retries": int(len(test)),
    "test_retry_success_rate_pct": round(100 * float(y_test.mean()), 2),
    "models": {},
}
for name, s in scores.items():
    results["models"][name] = {
        "test_auc": round(float(roc_auc_score(y_test, s)), 3),
        "test_log_loss": round(float(log_loss(y_test, s)), 3),
    }
results["models"]["no_model_same_score_for_everyone"] = {
    "test_auc": 0.5,
    "test_log_loss": round(float(log_loss(y_test, np.full(len(y_test), y_train.mean()))), 3),
}

# What the logistic model leans on (odds ratio above 1 pushes toward success)
coef = pd.Series(lr.coef_[0], index=x_train.columns)
results["logistic_odds_ratios"] = {
    k.replace("prev_reason_", "after ").replace("bank_name_", "bank "): round(float(np.exp(v)), 2)
    for k, v in coef.items()
    if k.startswith("prev_reason") or k in ("is_peak", "attempt_3")
}

# Policy trade-off on the test months: skip the retries with the lowest scores.
# "Recovered" = a retry that succeeded. Skipping a retry loses it if it would have succeeded.
rows = []
total_retries = len(test)
total_recovered = int(y_test.sum())
for label, s in [("rule_by_reason", scores["rule_by_reason"]),
                 ("logistic_regression", scores["logistic_regression"])]:
    order = np.argsort(s, kind="stable")  # lowest score first
    for skip_pct in (0, 10, 20, 30, 35, 40, 50):
        k = int(round(total_retries * skip_pct / 100))
        skipped = order[:k]
        kept = order[k:]
        sent = len(kept)
        recovered = int(y_test[kept].sum())
        rows.append({
            "scoring": label,
            "skip_lowest_pct_of_retries": skip_pct,
            "retries_sent": sent,
            "retries_saved": total_retries - sent,
            "recovered_payments": recovered,
            "recovered_payments_lost": total_recovered - recovered,
            "share_of_recoveries_kept_pct": round(100 * recovered / total_recovered, 1),
            "success_per_retry_pct": round(100 * recovered / sent, 1),
        })
trade = pd.DataFrame(rows)
trade.to_csv(f"{OUT}/policy_tradeoff.csv", index=False)

# The simplest policy a PM could ship tomorrow: do not blindly retry after insufficient funds
mask_keep = test.prev_reason.ne("Insufficient_Funds").values
results["skip_insufficient_funds_rule_on_test_months"] = {
    "retries_sent": int(mask_keep.sum()),
    "retries_saved": int((~mask_keep).sum()),
    "retries_saved_pct": round(100 * float((~mask_keep).mean()), 1),
    "recovered_payments_lost": int(y_test[~mask_keep].sum()),
    "share_of_recoveries_lost_pct": round(100 * float(y_test[~mask_keep].sum()) / total_recovered, 1),
}

with open(f"{OUT}/model_results.json", "w") as f:
    json.dump(results, f, indent=2)
print(json.dumps(results, indent=2))
print()
print(trade.to_string(index=False))
