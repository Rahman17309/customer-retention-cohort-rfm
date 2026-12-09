# Learning log — Customer Retention: Cohorts, RFM and Churn Signals

What I built each day, the concepts behind it, and the interview questions it prepares me for
(with the answers I would give).

## Day 1 (Mon 7 Dec 2026) — problem, data and data quality

### What I did
- Framed the business problem as five questions from a Head of CRM (retention, segments, churn signals,
  seasonality, value), so every later chart answers one of them.
- Chose the UCI Online Retail II dataset: two years of real invoice lines from a UK gift-ware wholesaler,
  1,067,371 rows. `src/download_data.py` pulls a CSV export pinned to one commit and checks SHA-256 hashes.
- Wrote `src/clean.py`: 28 logged rules, a quarantine of 40,301 removed rows (3.78%), returns matched back to
  the purchases they reverse, and 17 validation checks. Output: `lines`, `orders`, `customers` Parquet tables.
- Notebook 01 profiles the raw file, shows where the duplicates come from, builds a £ bridge from raw line
  value (£19.29m) to customer net revenue (£16.40m) that ties exactly to the customers table, and re-checks
  the counts in DuckDB SQL.
- Wrote the data dictionary with the traps in each raw column and the definitions used all week.

### Key concepts
- **Find the cause of duplicates before deleting them.** Counting duplicates per day showed 100% of lines on
  1–9 Dec 2010 were duplicated and only a few percent on other days. The cause: UCI's workbook has two sheets and
  both contain those nine days. Knowing the cause makes the fix safe (22,844 lines, £378,710).
- **Define an "order" for retention.** A purchase invoice is not automatically an order. 275 invoices were
  cancelled in full later (one 80,995-unit order worth £168,470 was cancelled the same day). Counting them
  would create customers and repeat purchases that never happened.
- **Match returns to purchases.** Cancellations have their own `C` invoice numbers. I attach each one to the
  latest earlier purchase of the same item by the same customer (`merge_asof` backward), so returns reduce
  the right order's value. 1,530 cancellation lines had no earlier purchase in the data (bought before
  Dec 2009); they are flagged and left out of customer revenue.
- **Measure money on products.** Postage, bank charges, Amazon fees and manual adjustments are real lines but
  not customer spend. RFM "monetary" uses net product revenue only.
- **Left-censoring.** The data starts on 1 Dec 2009, so everyone active that month looks like a new customer.
  The Dec 2009 "cohort" is really the existing base and is excluded from new-cohort comparisons.
- **Missing IDs are a bias, not just a gap.** 22.77% of lines have no customer ID, and their share of sales
  rises in November (19.1% in 2010, 21.7% in 2011). Cohort sizes will understate peak-season acquisition.
- **Bridges prove completeness.** Walking from the raw total to the analysis total, step by step, shows that
  every pound is either in the analysis or excluded for a stated reason.

### Interview Q&A

**Q: You find 34,335 exact duplicate rows in a transactions file. Do you drop them?**
A: Not before I know why they exist. I counted them by day: on 1–9 Dec 2010 every line was duplicated, on
other days only a few percent. That pattern pointed to the source, a workbook with two overlapping sheets, so
those 22,844 copies are certainly not real sales. The other 11,491 identical lines (same invoice, item,
quantity, price and minute) are most likely double scans; I removed them too but logged the £53,007 involved
so the decision is visible and can be reversed.

**Q: How do you handle cancellations when computing customer metrics?**
A: Cancellations come as separate credit-note invoices with negative quantities. I match each one back to the
purchase it most likely reverses: the latest earlier invoice of the same customer for the same item. Then an
order's net value is gross minus matched returns, and an invoice whose net value is zero or less does not
count as an order. Without this, a customer who orders and cancels looks like a buyer, and frequency is
inflated.

**Q: A quarter of the rows have no customer ID. What do you do?**
A: I keep them in revenue totals but exclude them from customer analyses, because a cohort needs a person.
Then I check whether the missing share is stable over time. Here it rises in November, so I say in the
write-up that cohort sizes understate peak-season acquisition and that retention rates describe registered
customers only. If the business could link guest orders by email or address, that would be the first data
fix to ask for.

**Q: What is left-censoring and where does it show up in cohort analysis?**
A: It means history before the start of the data is unobserved. In a cohort table the first month looks
like a huge acquisition month because every existing customer appears "new". Here 951 customers were active in
Dec 2009; most were probably existing customers. I treat that month as the existing base and start cohort
comparisons from Jan 2010.

**Q: How do you prove your cleaned data still adds up?**
A: Row conservation (kept lines plus quarantine equals the raw row count) and a £ bridge from the raw total to
the analysis total, where each step is a named rule. Here the bridge goes from £19.29m of raw line value to
£16.40m of identified customers' net product revenue, and the end point matches the customers table exactly.
The cleaning script also exits with an error if any of its 17 validation checks fails, so a bad rebuild cannot
pass silently.

**Q: Why use the most common description per stock code?**
A: 601 stock codes have more than one description because of renames and typos. For grouping and charts I
need one stable name per product, so `product_name` is the most frequent description of the code, while the
original description is kept on each line for traceability.

## Day 2 (Tue 8 Dec 2026) — exploratory analysis and first findings

### What I did
- Notebook 02 explores purchase behaviour on the clean tables: frequency vs revenue, concentration, time to
  second order, each customer's own rhythm, seasonality of apparent churn, and what a first order says about a
  second. Six charts in `images/` (04–09).
- Switched from invoices to **order-days**: 9.9% of orders were a second invoice on the same day.
- Used Kaplan-Meier for time to second order (70.5% by day 365, median 126 days) and a log-rank test to compare
  Sep–Nov joiners with everyone else (61.2% vs 73.2% by day 365, p = 0.00044).
- Followed up a naive "silent 90 days = churned" flag at 1 Sep 2011: 29.7% of those customers ordered again by
  9 Dec 2011. A logit holding frequency fixed shows Christmas-leaning buyers were more likely to come back.

### Key concepts
- **Unit of analysis.** Invoices, order-days and customers give different answers. Same-day split invoices
  would shrink the gap between visits and inflate frequency, so gaps use distinct order-days.
- **Right-censoring and Kaplan-Meier.** A customer who joined in Oct 2011 cannot have reordered within a year
  yet. A plain "% who reordered" counts them as failures. Kaplan-Meier uses each customer only for the time
  they were observed, so recent joiners do not drag the curve down.
- **Log-rank test.** Compares two whole survival curves, not one point on them. Useful when curves cross:
  here Sep–Nov joiners are level at day 90 and behind at day 365.
- **Confounding and stratification.** Customers who bought only in Sep–Dec looked no more likely to come back
  (25.0%), because most of them were one-time buyers. Splitting by frequency, or adding it to a logistic
  regression, showed the opposite: at each frequency level Christmas-leaning buyers came back more.
- **Gini and the Lorenz curve.** Gini 0.736 means revenue is highly unequal across customers; the top 10%
  bring 63.2%. Retention budgets should be weighted by value, not spread evenly.
- **AUC from Mann-Whitney.** U divided by (n1 × n2) is the probability that a random reorderer has a higher
  value than a random non-reorderer. 0.602 is statistically clear (p = 6.8e-21) but weak as a predictor:
  significance and usefulness are different questions.

### Interview Q&A

**Q: How would you measure "time to second purchase" when many customers joined recently?**
A: With a survival method. If I take "% who made a second purchase" over everyone, customers who joined last
month count as non-repeaters only because they have not had time. Kaplan-Meier treats them as censored: they
contribute while observed and then drop out of the risk set. Here it gives 42.0% by day 90 and 70.5% by day
365 for customers who joined from Jan 2010.

**Q: Two groups have the same 90-day repeat rate. Are they the same?**
A: Not necessarily. Sep–Nov joiners and other joiners were both about 42% at day 90, but by day 365 it was
61.2% against 73.2%. The curves have different shapes: Christmas joiners buy again quickly in the season and
then wait a year. A log-rank test on the full curves picked up the difference (p = 0.00044), a single-point
comparison at day 90 would not.

**Q: Why not define churn as "no purchase in 90 days"?**
A: Because customers have different rhythms. Regular customers here reorder every 50 days at the median, so for
most of them 90 days is a late warning, while seasonal buyers go quiet for most of the year and come back
every Christmas. Of the customers flagged by a 90-day rule on 1 Sep 2011, 29.7% ordered again within about
100 days. I prefer a relative measure, current gap divided by the customer's usual gap, plus seasonality.

**Q: A breakdown shows the opposite of what a model says. Which do you trust?**
A: I look for a confounder. Raw, the "only buys at Christmas" group came back 25.0% of the time, close to the
lowest group. But that group was mostly one-time buyers, and frequency is the strongest driver of coming back
(odds ×1.85 per doubling of past order-days). Within each frequency band the Christmas-leaning customers came
back more, and the logit agrees (odds ×1.065 per +10 points of Christmas share). The raw table mixed two
effects.

**Q: A feature is highly significant. Is it a good predictor?**
A: Not necessarily. First-order value differs between reorderers and non-reorderers with p = 6.8e-21, but its
AUC is 0.602, only a little better than a coin flip at ranking customers. With thousands of rows, small
effects become significant. For prediction I care about effect size and out-of-sample performance.

**Q: Customers whose first order had a return reordered more. Should returns be a positive signal?**
A: I would be careful. A return is itself a later contact with the company, so customers who return items are,
by definition, still engaged; the direction may be the other way round. It belongs in the model only measured
at a point in time (returns before the scoring date) and checked on out-of-time data, not read as causal.


## Day 3 (Wed 9 Dec 2026) — SQL deep-dive

### What I did
- Moved the retention logic into six plain DuckDB SQL files in `sql/`, so a BI team could schedule them: an
  order-day base view, monthly cohort retention, revenue retention, an RFM snapshot that takes a date parameter,
  a lapse-vs-own-rhythm query with a forward outcome, and a segment migration matrix.
- Notebook 03 runs every query, prints the SQL, and asserts that each result ties back to the clean tables
  (5,839 customers, 36,319 orders, £16,404,543 in the base view; 4,861 cohort customers; £7,949,573 of 12-month
  revenue in the RFM snapshot) before charting it.
- Validated RFM out of time: scored customers on 1 Sep 2011 and followed them to 9 Dec 2011.
- Six charts: cohort heatmap, cumulative revenue per customer, segment shares, out-of-time check, migration
  matrix, return rate by overdue ratio.

### Key concepts
- **Cohort denominators.** `FIRST_VALUE(active_customers) OVER (PARTITION BY cohort ORDER BY month_k)` gives
  each cohort's size on every row without a self-join. Activity stops at the last complete month, so no cell is
  read off a partial month, and averages across cohorts are size-weighted and only use cohorts observed that long.
- **Zero-filled grids.** If a cohort buys nothing in a month, a plain `GROUP BY` drops the row and a running
  total skips it. Building every (cohort, month) cell first with `range()` and a `LEFT JOIN` keeps the zeros.
- **Ties in scoring.** `NTILE(5)` splits tied values across buckets arbitrarily: two customers with 2 orders can
  get different F scores. `PERCENT_RANK` gives ties the same rank, so the score depends only on the value.
- **Score among the right population.** Ranking F and M across everyone, including customers with no orders in
  the last year, let the share of lapsed customers move the bands between snapshots. Ranking only active
  customers keeps the bands stable (F=5 means 6+ order-days at both 2011 snapshots).
- **Out-of-time validation of a segmentation.** A segment map is a hypothesis about future behaviour. Scoring at
  1 Sep 2011 and checking who ordered by 9 Dec showed a clean ranking (87.3% of Champions vs 13.4% of Lost) and
  an AUC of 0.801 for the plain R+F+M sum. That is the baseline any churn model must beat.
- **Migration matrices.** Joining two snapshots shows flow, not just stock: 57.5% of Dec 2010 Champions stayed
  Champions, and 51.3% of Dec 2010 New customers were Hibernating or Lost a year later.
- **Left-censoring changes comparisons, not just levels.** Customers who bought before Dec 2009 look new in
  early 2010, and they are habitual buyers. That inflates 2010 cohort retention compared with 2011, so a 65.0%
  vs 53.5% gap cannot be read as acquisition getting worse.
- **Relative vs absolute recency.** Days since last order divided by the customer's own median gap sounded
  better than a flat threshold, but on its own it ranked lapse worse (AUC 0.643 vs 0.709). It still added
  information inside the 90-day-silent group. Test a clever feature against the simple one before adopting it.

### Interview Q&A

**Q: Write a cohort retention query. What are the traps?**
A: Assign each customer a cohort month from their first order (`MIN(day) OVER (PARTITION BY customer)`), compute
the month offset of every active month with `date_diff('month', cohort, active_month)`, count distinct customers per
cell and divide by the month-0 count with `FIRST_VALUE`. The traps: counting invoices instead of distinct
customers; partial months at the end of the data; averaging percentages across cohorts of different sizes (weight
by cohort size); comparing a cohort at month 12 with one observed for six months; and a first month in the data
that is not really a cohort (left-censoring).

**Q: NTILE or PERCENT_RANK for RFM scores?**
A: NTILE forces equal-sized buckets, so tied values get split. In this data 1,607 active customers had exactly one
order-day in the last year; NTILE would give some of them F=1 and others F=2 depending on row order. PERCENT_RANK
gives ties the same score, which makes the score reproducible and explainable. The cost is unequal bucket sizes.

**Q: How would you know an RFM segmentation is any good?**
A: Score customers at a past date and check what happened next. Scored on 1 Sep 2011, segments ranked the share
who ordered by 9 Dec from 87.3% (Champions) to 13.4% (Lost), and the R+F+M sum ranked customers with AUC 0.801. I
would also check the segments are actionable (sizes big enough to run a campaign) and stable over time
(the migration matrix).

**Q: Newer cohorts retain worse. What do you tell the business?**
A: First check whether the comparison is fair. Here the early 2010 cohorts include existing customers who only
look new because the data starts in Dec 2009, and those customers reorder more. So 65.0% vs 53.5% is an upper
bound on any decline, not proof of one. I would say that clearly and suggest the fix: compare cohorts that start
after a long enough clean history, or look at it again once another year of data is available.

**Q: You built a feature that was worse than the simple one. What did you do?**
A: Kept the simple one as the baseline and checked where the new one helps. Days since last order ranked lapse
with AUC 0.709 against 0.643 for the overdue ratio, but among customers already silent for 90+ days, those past
twice their usual gap came back less often (47.3% vs 58.9%, p = 0.0051). So both go into the model and the model
decides the weights, judged on out-of-time data.

**Q: Why put SQL in .sql files instead of strings in a notebook?**
A: They can be reviewed in a diff, run by a scheduler or a BI tool without Python, and reused with parameters (the
RFM query runs at three snapshot dates unchanged). The notebook only runs them, checks the results tie out and
charts them.
