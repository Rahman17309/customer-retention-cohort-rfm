-- How overdue is each customer at a snapshot, measured against their own rhythm?
-- overdue_ratio = days since last order-day / the customer's median gap between order-days (before the
-- snapshot). Needs at least 3 past gaps (4+ order-days) for a stable median.
-- The outcome columns look forward from the snapshot, so the query doubles as an out-of-sample check.
WITH hist AS (
    SELECT * FROM order_days WHERE day < CAST($snapshot AS DATE)
),
rhythm AS (
    SELECT customer_id,
           COUNT(*)                                             AS order_days,
           MAX(day)                                             AS last_day,
           MEDIAN(gap_days)                                     AS median_gap,
           COUNT(gap_days)                                      AS n_gaps
    FROM hist
    GROUP BY customer_id
),
future AS (
    SELECT customer_id, MIN(day) AS next_day, SUM(net_value) AS future_value
    FROM order_days
    WHERE day >= CAST($snapshot AS DATE) AND day < CAST($snapshot AS DATE) + INTERVAL ($horizon) DAY
    GROUP BY customer_id
)
SELECT r.customer_id,
       r.order_days,
       r.median_gap,
       date_diff('day', r.last_day, CAST($snapshot AS DATE))                    AS days_since_last,
       date_diff('day', r.last_day, CAST($snapshot AS DATE)) / r.median_gap     AS overdue_ratio,
       f.next_day IS NOT NULL                                                   AS ordered_in_horizon,
       COALESCE(f.future_value, 0)                                              AS future_value
FROM rhythm r
LEFT JOIN future f USING (customer_id)
WHERE r.n_gaps >= 3 AND r.median_gap > 0;
