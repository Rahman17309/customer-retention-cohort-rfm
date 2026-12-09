-- Base view used by every query this week: one row per customer per order-day.
-- An order-day is a distinct day with at least one counted order (notebook 02: 9.9% of orders were a
-- second invoice on the same day, so invoices overstate visits).
CREATE OR REPLACE VIEW order_days AS
WITH d AS (
    SELECT customer_id,
           CAST(invoice_ts AS DATE)      AS day,
           COUNT(*)                      AS invoices,
           SUM(net_value)                AS net_value
    FROM orders
    WHERE counts_as_order
    GROUP BY ALL
)
SELECT d.*,
       ROW_NUMBER() OVER w                                  AS visit_no,
       date_diff('day', LAG(day) OVER w, day)               AS gap_days,
       CAST(date_trunc('month', MIN(day) OVER (PARTITION BY customer_id)) AS DATE) AS cohort_month
FROM d
WINDOW w AS (PARTITION BY customer_id ORDER BY day);
