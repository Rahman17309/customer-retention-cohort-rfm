-- What is a customer who comes back worth, compared with one who goes quiet? Measured on history.
-- At a past snapshot ($snapshot, exclusive), for every customer active in the 365 days before it:
--   * churned          : no counted order-day in the next $horizon days (the label the churn list predicts);
--   * fwd_net_365      : net product revenue in the 365 days from the snapshot (what the business actually got);
--   * prior_gross_365  : gross product value in the 365 days before (the "spend" the risk list multiplies by,
--                        same definition as gross_365 in 06_churn_features.sql);
--   * spend_band       : quintile of prior_gross_365 among these customers (1 = smallest), so returners and
--                        churners are compared at the same size;
--   * q4_share         : Sep-Dec share of all order-days before the snapshot (as in 06_churn_features.sql);
--   * segment          : RFM segment at the snapshot. Needs the table rfm_snap = sql/03_rfm.sql at $snapshot;
--   * came_back_*      : ordered after the window, and in the next Sep-Nov gift season.
-- The value of a save in a band is then fwd revenue per £ of prior spend, came back minus churned.
WITH od AS (
    SELECT customer_id, CAST(invoice_ts AS DATE) AS day, SUM(gross_value) AS gross, SUM(net_value) AS net
    FROM orders
    WHERE counts_as_order
    GROUP BY ALL
),
prior AS (
    SELECT customer_id,
           SUM(gross)  FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY)           AS prior_gross_365,
           COUNT(*)    FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY)           AS prior_order_days_365,
           COUNT(*)    FILTER (WHERE month(day) IN (9, 10, 11, 12)) / COUNT(*)                    AS q4_share
    FROM od
    WHERE day < CAST($snapshot AS DATE)
    GROUP BY customer_id
    HAVING COUNT(*) FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY) > 0
),
fwd AS (
    SELECT customer_id,
           COUNT(*) FILTER (WHERE day <= CAST($snapshot AS DATE) + INTERVAL ($horizon) DAY)           AS window_order_days,
           COALESCE(SUM(net) FILTER (WHERE day <  CAST($snapshot AS DATE) + INTERVAL 365 DAY), 0)       AS fwd_net_365,
           COUNT(*) FILTER (WHERE day <  CAST($snapshot AS DATE) + INTERVAL 365 DAY)                    AS fwd_order_days_365,
           COUNT(*) FILTER (WHERE day >  CAST($snapshot AS DATE) + INTERVAL ($horizon) DAY
                              AND day <  CAST($snapshot AS DATE) + INTERVAL 365 DAY)                   AS later_order_days,
           COUNT(*) FILTER (WHERE day >  CAST($snapshot AS DATE) + INTERVAL ($horizon) DAY
                              AND day <  CAST($snapshot AS DATE) + INTERVAL 365 DAY
                              AND month(day) IN (9, 10, 11))                                            AS season_order_days
    FROM od
    WHERE day >= CAST($snapshot AS DATE)
    GROUP BY customer_id
)
SELECT CAST($snapshot AS DATE)                                       AS snapshot,
       p.customer_id,
       s.segment,
       p.prior_gross_365,
       p.prior_order_days_365,
       p.q4_share,
       NTILE(5) OVER (ORDER BY p.prior_gross_365, p.customer_id)    AS spend_band,
       COALESCE(f.window_order_days, 0) = 0                          AS churned,
       COALESCE(f.fwd_net_365, 0)                                    AS fwd_net_365,
       COALESCE(f.fwd_order_days_365, 0)                             AS fwd_order_days_365,
       COALESCE(f.later_order_days, 0) > 0                           AS came_back_later,
       COALESCE(f.season_order_days, 0) > 0                          AS came_back_in_season
FROM prior p
JOIN rfm_snap s USING (customer_id)
LEFT JOIN fwd f USING (customer_id)
ORDER BY p.customer_id;
