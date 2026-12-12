-- What is a second order worth? New customers who joined between $cohort_from and $cohort_to (first order-day),
-- followed for 365 days after their first order-day. Needs the order_days view (00_order_days.sql).
--   * first_net        : net value of the first order-day;
--   * repeat_90        : a second order-day within 90 days of the first (the hurdle Day 2 found);
--   * net_after_365    : net revenue on later order-days, up to 365 days after the first;
--   * first_band       : quintile of first_net within these cohorts, so repeaters and one-timers are compared at
--                        the same first-order size.
WITH firsts AS (
    SELECT customer_id, day AS first_day, net_value AS first_net
    FROM order_days
    WHERE visit_no = 1
      AND day BETWEEN CAST($cohort_from AS DATE) AND CAST($cohort_to AS DATE)
),
later AS (
    SELECT f.customer_id,
           MIN(o.day)                                                                       AS second_day,
           SUM(o.net_value) FILTER (WHERE o.day <= f.first_day + INTERVAL 365 DAY)          AS net_after_365,
           COUNT(*)        FILTER (WHERE o.day <= f.first_day + INTERVAL 365 DAY)          AS order_days_after_365
    FROM firsts f
    JOIN order_days o ON o.customer_id = f.customer_id AND o.visit_no > 1
    GROUP BY f.customer_id
)
SELECT f.customer_id,
       f.first_day,
       f.first_net,
       NTILE(5) OVER (ORDER BY f.first_net, f.customer_id)                   AS first_band,
       COALESCE(date_diff('day', f.first_day, l.second_day) <= 90, FALSE)    AS repeat_90,
       COALESCE(l.net_after_365, 0)                                          AS net_after_365,
       COALESCE(l.order_days_after_365, 0)                                   AS order_days_after_365
FROM firsts f
LEFT JOIN later l USING (customer_id)
ORDER BY f.customer_id;
