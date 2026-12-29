"""
UPI AutoPay failure analysis: every headline number in the README comes from here.

Run:  python analysis.py
Reads subscription_logs.csv (simulated data) and writes results/metrics.json,
results/retry_success_by_reason.csv and results/charts.png.

Definitions used everywhere in this repo
- Peak window: payments scheduled between 10:00 and 12:59 (hours 10, 11, 12).
- First attempt: attempt_number == 1. Retries: attempt_number 2 and 3.
- System failure: Bank_Timeout or Peak_Hour_Congestion.
- Funds failure: Insufficient_Funds.
- Notice failure: Pre_Debit_Notification_Missing.
"""
import json
import math
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

DATA = "subscription_logs.csv"
OUT = "results"
os.makedirs(OUT, exist_ok=True)

SYSTEM = ["Bank_Timeout", "Peak_Hour_Congestion"]


def load():
    df = pd.read_csv(DATA, parse_dates=["scheduled_time"])
    df["hour"] = df.scheduled_time.dt.hour
    df["success"] = df.transaction_status.eq("Success")
    df["is_peak"] = df.hour.between(10, 12)
    # Put each payment next to the attempt before it (same user, same billing cycle).
    df = df.sort_values(["user_id", "cycle_id", "attempt_number"])
    df["prev_reason"] = df.groupby(["user_id", "cycle_id"]).failure_reason.shift()
    return df


def pct(x):
    return round(100 * float(x), 2)


def ci95(p, n):
    """Plain normal approximation, enough for a demo."""
    return round(100 * 1.96 * math.sqrt(p * (1 - p) / n), 2)


def sample_size_per_arm(p_base, lift, z_alpha=1.96, z_power=0.84):
    """Two-proportion sample size, 5% significance, 80% power."""
    p2 = p_base + lift
    var = p_base * (1 - p_base) + p2 * (1 - p2)
    return int(math.ceil(((z_alpha + z_power) ** 2) * var / (lift**2)))


def main():
    df = load()
    first = df[df.attempt_number == 1]
    retries = df[df.attempt_number > 1]
    m = {}

    # 1. Scale of the problem
    cycles = df.groupby(["user_id", "cycle_id"]).tail(1)
    m["rows"] = int(len(df))
    m["payment_cycles"] = int(len(cycles))
    m["first_attempt_failures"] = int((~first.success).sum())
    m["first_attempt_failure_rate_pct"] = pct((~first.success).mean())
    m["finally_unrecovered_cycles"] = int((~cycles.success).sum())
    m["finally_unrecovered_pct_of_cycles"] = pct((~cycles.success).mean())
    m["share_of_first_failures_recovered_by_retries_pct"] = pct(
        1 - (~cycles.success).sum() / (~first.success).sum()
    )

    # 2. Peak vs off-peak (first attempts only, so retries do not distort the rate)
    peak = first[first.is_peak]
    off = first[~first.is_peak]
    m["peak_first_attempts"] = int(len(peak))
    m["peak_failure_rate_pct"] = pct((~peak.success).mean())
    m["offpeak_failure_rate_pct"] = pct((~off.success).mean())

    pf = peak[~peak.success]
    of = off[~off.success]
    m["peak_failure_mix_pct"] = {
        "system": pct(pf.failure_reason.isin(SYSTEM).mean()),
        "insufficient_funds": pct(pf.failure_reason.eq("Insufficient_Funds").mean()),
        "notice_missing": pct(pf.failure_reason.eq("Pre_Debit_Notification_Missing").mean()),
    }
    m["offpeak_failure_mix_pct"] = {
        "system": pct(of.failure_reason.isin(SYSTEM).mean()),
        "insufficient_funds": pct(of.failure_reason.eq("Insufficient_Funds").mean()),
        "notice_missing": pct(of.failure_reason.eq("Pre_Debit_Notification_Missing").mean()),
    }

    # 3. Do retries work, and does it depend on why the payment failed?
    by_reason = (
        retries.groupby("prev_reason")
        .success.agg(retries="count", recovered="sum")
        .reset_index()
    )
    by_reason["success_rate_pct"] = (100 * by_reason.recovered / by_reason.retries).round(1)
    by_reason["ci95_pct"] = [
        ci95(r / n, n) for r, n in zip(by_reason.recovered, by_reason.retries)
    ]
    by_reason.to_csv(f"{OUT}/retry_success_by_reason.csv", index=False)
    m["retries_sent"] = int(len(retries))
    m["retries_recovered"] = int(retries.success.sum())
    m["retry_success_rate_pct"] = pct(retries.success.mean())
    m["retry_success_by_previous_reason_pct"] = {
        r.prev_reason: r.success_rate_pct for r in by_reason.itertuples()
    }
    funds = retries[retries.prev_reason == "Insufficient_Funds"]
    m["retries_after_insufficient_funds"] = int(len(funds))
    m["share_of_all_retries_after_insufficient_funds_pct"] = pct(len(funds) / len(retries))
    m["wasted_retries_after_insufficient_funds"] = int((~funds.success).sum())
    m["share_of_all_failed_retries_after_insufficient_funds_pct"] = pct(
        (~funds.success).sum() / (~retries.success).sum()
    )

    # 4. Can the data say when to retry? Every retry is exactly 24 hours later.
    gaps = (
        df.groupby(["user_id", "cycle_id"]).scheduled_time.diff().dropna().dt.total_seconds() / 3600
    )
    m["retry_gap_hours_unique_values"] = sorted({round(float(g), 1) for g in gaps})
    window = retries[retries.hour.between(3, 5)]
    other = retries[~retries.hour.between(3, 5)]
    m["retries_in_3_to_5am"] = int(len(window))
    m["retry_success_3_to_5am_pct"] = pct(window.success.mean())
    m["retry_success_other_hours_pct"] = pct(other.success.mean())

    # 4b. Within the same failure reason, do retries in the peak slot do worse?
    # (Retries always happen at the same hour as the original attempt, so a
    # "peak retry" is a retry stuck in the peak slot. This is an observed gap,
    # not proof of cause, which is why docs/PRD.md asks for an A/B test.)
    tab = retries.groupby(["prev_reason", "is_peak"]).success.agg(["mean", "count"])
    m["retry_success_by_reason_and_slot_pct"] = {
        reason: {
            "peak_slot": {"success_pct": pct(tab.loc[(reason, True), "mean"]),
                          "retries": int(tab.loc[(reason, True), "count"])},
            "off_peak_slot": {"success_pct": pct(tab.loc[(reason, False), "mean"]),
                              "retries": int(tab.loc[(reason, False), "count"])},
        }
        for reason in sorted(retries.prev_reason.unique())
    }
    sysr = retries[retries.prev_reason.isin(SYSTEM)]
    sys_peak = sysr[sysr.is_peak]
    sys_off = sysr[~sysr.is_peak]
    extra = len(sys_peak) * (sys_off.success.mean() - sys_peak.success.mean())
    failed_retries = int((~retries.success).sum())
    m["timing_scenario_upper_bound"] = {
        "assumption": "peak slot retries after system failures succeed as often as off-peak ones",
        "system_failure_retries_in_peak_slot": int(len(sys_peak)),
        "peak_slot_success_pct": pct(sys_peak.success.mean()),
        "off_peak_slot_success_pct": pct(sys_off.success.mean()),
        "extra_recovered_payments": int(round(extra)),
        "retry_success_rate_after_pct": pct((retries.success.sum() + extra) / len(retries)),
        "retry_success_rate_before_pct": pct(retries.success.mean()),
        "share_of_failed_retries_recovered_pct": pct(extra / failed_retries),
    }

    # 5. A/B test sizing for the idea in docs/PRD.md
    failed_cycles = df[df.attempt_number == 1][~df[df.attempt_number == 1].success]
    final_ok = cycles.set_index(["user_id", "cycle_id"]).success
    failed_cycles = failed_cycles.assign(
        final_ok=final_ok.reindex(
            list(zip(failed_cycles.user_id, failed_cycles.cycle_id))
        ).values
    )
    rec = failed_cycles.groupby("failure_reason").final_ok.agg(["mean", "count"])
    m["eventual_recovery_by_first_failure_reason_pct"] = {
        k: pct(v) for k, v in rec["mean"].items()
    }
    base = float(rec.loc["Insufficient_Funds", "mean"])
    rs = float(retries.success.mean())
    m["ab_test"] = {
        "retry_success_baseline_pct": pct(rs),
        "retry_success_plus_5_points_retries_per_arm": sample_size_per_arm(rs, 0.05),
        "retry_success_plus_8_points_retries_per_arm": sample_size_per_arm(rs, 0.08),
        "baseline_recovery_for_insufficient_funds_pct": pct(base),
        "funds_nudge_plus_5_points_users_per_arm": sample_size_per_arm(base, 0.05),
        "insufficient_funds_first_failures_in_data": int(rec.loc["Insufficient_Funds", "count"]),
    }

    with open(f"{OUT}/metrics.json", "w") as f:
        json.dump(m, f, indent=2)

    # Charts
    hourly = 100 * (~first.success).groupby(first.hour).mean()
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
    colors = ["#8a1c1c" if 10 <= h <= 12 else "#9aa5b1" for h in hourly.index]
    ax[0].bar(hourly.index, hourly.values, color=colors)
    ax[0].set_title("First attempt failure rate by hour (peak in red)")
    ax[0].set_xlabel("Hour of day")
    ax[0].set_ylabel("% of payments failing")
    labels = [r.prev_reason.replace("_", " ") for r in by_reason.itertuples()]
    ax[1].bar(range(len(by_reason)), by_reason.success_rate_pct, color="#2f5d8a",
              yerr=by_reason.ci95_pct, capsize=4)
    ax[1].set_xticks(range(len(by_reason)))
    ax[1].set_xticklabels([l.replace(" ", "\n", 1) for l in labels], fontsize=8)
    ax[1].set_title("Retry success rate by why the last attempt failed")
    ax[1].set_ylabel("% of retries that succeed")
    ax[1].set_ylim(0, 100)
    for a in ax:
        a.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(f"{OUT}/charts.png", dpi=140)

    print(json.dumps(m, indent=2))


if __name__ == "__main__":
    main()
