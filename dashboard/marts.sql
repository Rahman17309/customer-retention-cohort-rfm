-- Dashboard marts (Day 5). Run after sql/00_order_days.sql, with two inputs registered by src/dashboard.py:
--   rfm_now : sql/03_rfm.sql at snapshot 2011-12-10 (the day after the last transaction)
--   risk    : data/model/churn_risk_2011-12-10.csv (notebook 04's scored list, 4,250 active customers)
-- Every mart is small and pre-aggregated so the page does no arithmetic that a reader could not re-check here.

-- 1. Cohort grid: every observable (cohort, month k) cell, zero-filled, with retention and cumulative revenue.
--    Same population and cut-off as sql/01 and sql/02 (cohorts Jan 2010 - Nov 2011, activity before Dec 2011).
CREATE OR REPLACE TABLE mart_cohort_grid AS
WITH base AS (
    SELECT customer_id, cohort_month, day, net_value,
           date_diff('month', cohort_month, CAST(date_trunc('month', day) AS DATE)) AS month_k
    FROM order_days
    WHERE cohort_month BETWEEN DATE '2010-01-01' AND DATE '2011-11-01'
      AND day < DATE '2011-12-01'
),
sizes AS (
    SELECT cohort_month, COUNT(DISTINCT customer_id) AS cohort_size FROM base GROUP BY ALL
),
cells AS (
    SELECT cohort_month, month_k,
           COUNT(DISTINCT customer_id) AS active_customers,
           SUM(net_value)              AS revenue
    FROM base GROUP BY ALL
),
grid AS (
    SELECT s.cohort_month, s.cohort_size, k.month_k
    FROM sizes s
    CROSS JOIN range(0, 23) AS k(month_k)
    WHERE k.month_k <= date_diff('month', s.cohort_month, DATE '2011-11-01')
)
SELECT g.cohort_month,
       g.month_k,
       g.cohort_size,
       COALESCE(c.active_customers, 0)                                         AS active_customers,
       ROUND(100.0 * COALESCE(c.active_customers, 0) / g.cohort_size, 1)       AS retention_pct,
       COALESCE(c.revenue, 0)                                                  AS revenue,
       SUM(COALESCE(c.revenue, 0)) OVER (PARTITION BY g.cohort_month ORDER BY g.month_k
                                         ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) / g.cohort_size
                                                                               AS cum_revenue_per_customer
FROM grid g
LEFT JOIN cells c USING (cohort_month, month_k)
ORDER BY g.cohort_month, g.month_k;

-- 2. Size-weighted retention curve across cohorts: only cohorts observed for k months count at k.
CREATE OR REPLACE TABLE mart_retention_curve AS
SELECT month_k,
       COUNT(*)                                                     AS cohorts,
       SUM(cohort_size)                                             AS customers,
       ROUND(100.0 * SUM(active_customers) / SUM(cohort_size), 1)   AS retention_pct,
       SUM(revenue) / SUM(cohort_size)                              AS revenue_per_customer
FROM mart_cohort_grid
WHERE month_k BETWEEN 1 AND 12
GROUP BY month_k
ORDER BY month_k;

-- 3. One line per cohort for the index: size, retention at 1/3/6/12 months (NULL if not yet observable),
--    and cumulative revenue per customer at month 12.
CREATE OR REPLACE TABLE mart_cohort_summary AS
SELECT cohort_month,
       ANY_VALUE(cohort_size)                                          AS cohort_size,
       MAX(retention_pct) FILTER (WHERE month_k = 1)                   AS m1,
       MAX(retention_pct) FILTER (WHERE month_k = 3)                   AS m3,
       MAX(retention_pct) FILTER (WHERE month_k = 6)                   AS m6,
       MAX(retention_pct) FILTER (WHERE month_k = 12)                  AS m12,
       MAX(cum_revenue_per_customer) FILTER (WHERE month_k = 12)       AS cum_rev_12,
       MAX(month_k)                                                    AS months_observed
FROM mart_cohort_grid
GROUP BY cohort_month
ORDER BY cohort_month;

-- 4. Customer register at 10 Dec 2011: RFM scores and segment for every customer, plus churn risk for the
--    4,250 who ordered in the last 12 months (the others have no forward-looking score).
CREATE OR REPLACE TABLE mart_customers AS
SELECT f.customer_id,
       f.segment,
       f.r, f.f, f.m,
       f.recency_days,
       f.frequency                         AS order_days_365,
       ROUND(f.monetary, 2)                AS net_365,
       ROUND(f.lifetime_value, 2)          AS lifetime_net,
       c.country,
       k.risk_rank,
       k.churn_risk,
       k.risk_band,
       ROUND(k.expected_spend_lost, 2)     AS expected_spend_lost,
       ROUND(k.gross_365, 2)               AS gross_365
FROM rfm_now f
LEFT JOIN customers c USING (customer_id)
LEFT JOIN risk k      USING (customer_id)
ORDER BY net_365 DESC NULLS LAST, customer_id;

-- 5. Segment table: size, share of customers and of 12-month net revenue, and the money at risk.
CREATE OR REPLACE TABLE mart_segments AS
WITH s AS (
    SELECT segment,
           COUNT(*)                                              AS customers,
           SUM(net_365)                                          AS net_365,
           MEDIAN(recency_days)                                  AS median_recency,
           COUNT(churn_risk)                                     AS scored,
           AVG(churn_risk)                                       AS mean_risk,
           COALESCE(SUM(expected_spend_lost), 0)                 AS expected_spend_lost
    FROM mart_customers GROUP BY segment
)
SELECT *,
       ROUND(100.0 * customers / SUM(customers) OVER (), 1)                         AS pct_customers,
       ROUND(100.0 * net_365 / SUM(net_365) OVER (), 1)                             AS pct_net_365,
       ROUND(100.0 * expected_spend_lost / SUM(expected_spend_lost) OVER (), 1)     AS pct_spend_at_risk
FROM s
ORDER BY net_365 DESC;

-- 6. Two ways to spend the same number of calls on the 10 Dec list: cumulative share of expected spend lost
--    reached when customers are ranked by churn risk alone vs by risk x 12-month spend. Expected, not observed.
CREATE OR REPLACE TABLE mart_call_curve AS
WITH ranked AS (
    SELECT expected_spend_lost,
           ROW_NUMBER() OVER (ORDER BY churn_risk DESC, customer_id)          AS by_risk,
           ROW_NUMBER() OVER (ORDER BY expected_spend_lost DESC, customer_id) AS by_value
    FROM risk
),
total AS (SELECT SUM(expected_spend_lost) AS t, COUNT(*) AS n FROM risk),
curve AS (
    SELECT 'risk alone' AS ranking, by_risk AS n_called,
           SUM(expected_spend_lost) OVER (ORDER BY by_risk) AS reached FROM ranked
    UNION ALL
    SELECT 'risk x spend', by_value,
           SUM(expected_spend_lost) OVER (ORDER BY by_value) FROM ranked
)
SELECT ranking,
       n_called,
       ROUND(100.0 * n_called / total.n, 2)    AS pct_called,
       ROUND(100.0 * reached / total.t, 2)     AS pct_reached
FROM curve, total
WHERE n_called % 25 = 0 OR n_called = total.n
ORDER BY ranking, n_called;
