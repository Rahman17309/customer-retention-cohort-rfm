-- Revenue view of the same cohorts: cumulative net revenue per acquired customer by month k
-- (a simple historical LTV curve) and month-k revenue as a share of the month-0 revenue.
-- Only cohorts observed for the full horizon contribute to a given k (no survivorship from short cohorts).
WITH rev AS (
    SELECT cohort_month,
           date_diff('month', cohort_month, CAST(date_trunc('month', day) AS DATE)) AS month_k,
           SUM(net_value) AS revenue
    FROM order_days
    WHERE cohort_month BETWEEN DATE '2010-01-01' AND DATE '2011-11-01'
      AND day < DATE '2011-12-01'
    GROUP BY ALL
),
sizes AS (
    SELECT cohort_month, COUNT(DISTINCT customer_id) AS cohort_size
    FROM order_days
    WHERE cohort_month BETWEEN DATE '2010-01-01' AND DATE '2011-11-01'
    GROUP BY ALL
),
grid AS (   -- every observable (cohort, k) cell, including months with zero revenue
    SELECT s.cohort_month, s.cohort_size, k.month_k
    FROM sizes s
    CROSS JOIN range(0, 23) AS k(month_k)
    WHERE k.month_k <= date_diff('month', s.cohort_month, DATE '2011-11-01')
)
SELECT g.cohort_month,
       g.month_k,
       g.cohort_size,
       COALESCE(r.revenue, 0)                                                   AS revenue,
       SUM(COALESCE(r.revenue, 0)) OVER c / g.cohort_size                       AS cum_revenue_per_customer,
       COALESCE(r.revenue, 0) / FIRST_VALUE(r.revenue) OVER c                   AS revenue_vs_month0
FROM grid g
LEFT JOIN rev r USING (cohort_month, month_k)
WINDOW c AS (PARTITION BY g.cohort_month ORDER BY g.month_k ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
ORDER BY g.cohort_month, g.month_k;
