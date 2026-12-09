-- Where did last year's segments go? Joins two RFM snapshots (built by 03_rfm.sql and stored as
-- rfm_before / rfm_after) and counts customers moving between segments. Customers first seen after the
-- earlier snapshot are excluded (they had no segment to move from).
SELECT b.segment                                                   AS segment_before,
       a.segment                                                   AS segment_after,
       COUNT(*)                                                    AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY b.segment), 1) AS pct_of_before,
       SUM(a.monetary)                                             AS revenue_after_12m
FROM rfm_before b
JOIN rfm_after a USING (customer_id)
GROUP BY b.segment, a.segment
ORDER BY segment_before, customers DESC;
