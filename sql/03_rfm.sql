-- RFM segmentation at a snapshot date ($snapshot, exclusive). Look-back: the 365 days before the snapshot
-- for F and M, so segments describe the customer now, not two years ago. Every customer with an order
-- before the snapshot is scored; a customer with no order in the look-back gets F = M = 0.
-- Scores use PERCENT_RANK so tied values always get the same score (NTILE would split ties arbitrarily).
-- F and M are ranked only among customers active in the look-back; inactive customers get F = M = 1, so the
-- share of lapsed customers cannot shift the bands of the active ones between snapshots.
WITH hist AS (
    SELECT * FROM order_days WHERE day < CAST($snapshot AS DATE)
),
base AS (
    SELECT customer_id,
           MIN(day)                                                        AS first_day,
           date_diff('day', MAX(day), CAST($snapshot AS DATE))             AS recency_days,
           COUNT(*) FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY)           AS frequency,
           COALESCE(SUM(net_value) FILTER (WHERE day >= CAST($snapshot AS DATE) - INTERVAL 365 DAY), 0) AS monetary,
           SUM(net_value)                                                  AS lifetime_value
    FROM hist
    GROUP BY customer_id
),
scored AS (
    SELECT *,
           LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY recency_days DESC)))::INT AS r,
           CASE WHEN frequency = 0 THEN 1
                ELSE LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (PARTITION BY frequency > 0 ORDER BY frequency)))::INT END AS f,
           CASE WHEN frequency = 0 THEN 1
                ELSE LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (PARTITION BY frequency > 0 ORDER BY monetary)))::INT END  AS m
    FROM base
)
SELECT *,
       CASE
           WHEN first_day >= CAST($snapshot AS DATE) - INTERVAL 90 DAY  THEN 'New'
           WHEN r >= 4 AND f >= 4 AND m >= 4                            THEN 'Champions'
           WHEN r >= 3 AND f >= 3                                       THEN 'Loyal'
           WHEN r >= 4                                                  THEN 'Promising'
           WHEN r = 3                                                   THEN 'Needs attention'
           WHEN r <= 2 AND f >= 4 AND m >= 4                            THEN 'Cannot lose'
           WHEN r <= 2 AND f >= 2                                       THEN 'At risk'
           WHEN r = 2                                                   THEN 'Hibernating'
           ELSE 'Lost'
       END AS segment
FROM scored;
