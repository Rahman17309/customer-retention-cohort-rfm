-- Monthly cohort retention: share of each first-order cohort active in month k after joining.
-- Cohorts Jan 2010 - Nov 2011 (Dec 2009 is left-censored). Activity months up to Nov 2011, the last
-- complete month, so no cell is read off a partial month.
WITH activity AS (
    SELECT DISTINCT customer_id, cohort_month,
           CAST(date_trunc('month', day) AS DATE) AS active_month
    FROM order_days
    WHERE cohort_month BETWEEN DATE '2010-01-01' AND DATE '2011-11-01'
      AND day < DATE '2011-12-01'
),
cells AS (
    SELECT cohort_month,
           date_diff('month', cohort_month, active_month) AS month_k,
           COUNT(*)                                        AS active_customers
    FROM activity
    GROUP BY ALL
)
SELECT cohort_month,
       month_k,
       active_customers,
       FIRST_VALUE(active_customers) OVER (PARTITION BY cohort_month ORDER BY month_k) AS cohort_size,
       ROUND(100.0 * active_customers
             / FIRST_VALUE(active_customers) OVER (PARTITION BY cohort_month ORDER BY month_k), 1) AS retention_pct
FROM cells
ORDER BY cohort_month, month_k;
