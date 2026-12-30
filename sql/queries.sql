-- UPI AutoPay failures: the headline numbers in plain SQL (SQLite 3.25+).
-- Table: logs, loaded from subscription_logs.csv. Run with: python run_sql.py

-- name: peak_vs_offpeak
-- First attempts only, so retries do not distort the failure rate.
SELECT CASE WHEN CAST(strftime('%H', scheduled_time) AS INTEGER) BETWEEN 10 AND 12
            THEN 'peak' ELSE 'off_peak' END AS slot,
       COUNT(*) AS first_attempts,
       ROUND(100.0 * AVG(transaction_status = 'Fail'), 2) AS failure_rate_pct
FROM logs
WHERE attempt_number = 1
GROUP BY slot
ORDER BY slot DESC;

-- name: peak_failure_reasons
SELECT failure_reason,
       COUNT(*) AS failures,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS share_pct
FROM logs
WHERE attempt_number = 1
  AND transaction_status = 'Fail'
  AND CAST(strftime('%H', scheduled_time) AS INTEGER) BETWEEN 10 AND 12
GROUP BY failure_reason
ORDER BY failures DESC;

-- name: retry_success_by_previous_reason
-- LAG puts each retry next to the reason the attempt before it failed.
WITH attempts AS (
    SELECT *,
           LAG(failure_reason) OVER (
               PARTITION BY user_id, cycle_id ORDER BY attempt_number
           ) AS previous_reason
    FROM logs
)
SELECT previous_reason,
       COUNT(*) AS retries,
       ROUND(100.0 * AVG(transaction_status = 'Success'), 1) AS success_rate_pct
FROM attempts
WHERE attempt_number > 1
GROUP BY previous_reason
ORDER BY success_rate_pct;

-- name: cycles_still_unpaid
-- The last attempt of each billing cycle decides whether it was paid.
WITH ranked AS (
    SELECT transaction_status,
           ROW_NUMBER() OVER (
               PARTITION BY user_id, cycle_id ORDER BY attempt_number DESC
           ) AS from_last
    FROM logs
)
SELECT COUNT(*) AS billing_cycles,
       SUM(transaction_status = 'Fail') AS unpaid,
       ROUND(100.0 * AVG(transaction_status = 'Fail'), 2) AS unpaid_pct
FROM ranked
WHERE from_last = 1;
