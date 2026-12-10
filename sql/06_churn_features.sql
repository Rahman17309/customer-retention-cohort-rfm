-- Churn-model features at a snapshot date ($snapshot, exclusive) and the outcome over the next $horizon days.
-- One row per customer with at least one counted order before the snapshot (same population as 03_rfm.sql).
--
-- Point-in-time rules, so no feature can see the future:
--   * money is GROSS product value at the time of the order. Net value (gross minus matched returns) would
--     subtract returns made AFTER the snapshot, a small look-ahead that 03_rfm.sql accepts for segmenting;
--   * returns are counted on the date of the credit note, not on the purchase they reverse;
--   * peak_days_ahead is calendar only: how many of the next $horizon days fall in the Sep-Nov gift season;
--   * the outcome window starts on the snapshot day and ends $horizon days later (inclusive).
WITH od AS (                                   -- order-days before the snapshot
    SELECT customer_id,
           CAST(invoice_ts AS DATE)  AS day,
           SUM(gross_value)          AS gross,
           SUM(n_products)           AS products,
           COUNT(*)                  AS invoices
    FROM orders
    WHERE counts_as_order AND invoice_ts < CAST($snapshot AS TIMESTAMP)
    GROUP BY ALL
),
od_gap AS (
    SELECT *, date_diff('day', LAG(day) OVER (PARTITION BY customer_id ORDER BY day), day) AS gap_days
    FROM od
),
hist AS (
    SELECT customer_id,
           MIN(day)                                                                     AS first_day,
           MAX(day)                                                                     AS last_day,
           COUNT(*)                                                                     AS order_days_life,
           COUNT(*)    FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 90 DAY)  AS order_days_90,
           COUNT(*)    FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY) AS order_days_365,
           COALESCE(SUM(gross) FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY), 0) AS gross_365,
           SUM(gross)                                                                   AS gross_life,
           SUM(products) / SUM(invoices)                                                AS products_per_order,
           MEDIAN(gap_days)                                                             AS median_gap,
           COUNT(gap_days)                                                              AS n_gaps,
           COUNT(*) FILTER (WHERE month(day) IN (9, 10, 11, 12)) / COUNT(*)            AS q4_share
    FROM od_gap
    GROUP BY customer_id
),
rets AS (                                      -- product returns dated by the credit note
    SELECT customer_id, -SUM(line_value) AS returns_365
    FROM lines
    WHERE is_cancellation AND line_type = 'product' AND customer_id IS NOT NULL
      AND invoice_ts <  CAST($snapshot AS TIMESTAMP)
      AND invoice_ts >= CAST($snapshot AS TIMESTAMP) - INTERVAL 365 DAY
    GROUP BY customer_id
),
cty AS (                                       -- country on the customer's latest order before the snapshot
    SELECT customer_id, arg_max(country, invoice_ts) AS country
    FROM orders
    WHERE counts_as_order AND invoice_ts < CAST($snapshot AS TIMESTAMP)
    GROUP BY customer_id
),
future AS (
    SELECT customer_id, COUNT(DISTINCT CAST(invoice_ts AS DATE)) AS future_order_days, SUM(gross_value) AS future_gross
    FROM orders
    WHERE counts_as_order
      AND CAST(invoice_ts AS DATE) BETWEEN CAST($snapshot AS DATE) AND CAST($snapshot AS DATE) + INTERVAL ($horizon) DAY
    GROUP BY customer_id
)
SELECT CAST($snapshot AS DATE)                                              AS snapshot,
       h.customer_id,
       date_diff('day', h.last_day,  CAST($snapshot AS DATE))               AS recency_days,
       date_diff('day', h.first_day, CAST($snapshot AS DATE))               AS tenure_days,
       h.order_days_life, h.order_days_90, h.order_days_365,
       h.gross_365, h.gross_life,
       CASE WHEN h.order_days_365 > 0 THEN h.gross_365 / h.order_days_365 END AS basket_365,
       h.products_per_order,
       CASE WHEN h.n_gaps >= 3 THEN h.median_gap END                        AS median_gap,
       CASE WHEN h.n_gaps >= 3 AND h.median_gap > 0
            THEN date_diff('day', h.last_day, CAST($snapshot AS DATE)) / h.median_gap END AS overdue_ratio,
       COALESCE(r.returns_365, 0)                                           AS returns_365,
       CASE WHEN h.gross_365 > 0 THEN COALESCE(r.returns_365, 0) / h.gross_365 END AS return_rate_365,
       h.q4_share,
       (SELECT COUNT(*) FROM range(CAST($snapshot AS DATE), CAST($snapshot AS DATE) + INTERVAL ($horizon + 1) DAY, INTERVAL 1 DAY) t(d)
         WHERE month(d) IN (9, 10, 11))                                     AS peak_days_ahead,  -- calendar, known in advance
       c.country = 'United Kingdom'                                         AS is_uk,
       f.customer_id IS NULL                                                AS churned,       -- no order-day in the window
       COALESCE(f.future_gross, 0)                                          AS future_gross
FROM hist h
LEFT JOIN rets   r USING (customer_id)
LEFT JOIN cty    c USING (customer_id)
LEFT JOIN future f USING (customer_id)
ORDER BY h.customer_id;
