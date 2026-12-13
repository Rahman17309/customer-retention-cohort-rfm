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

## Day 4 (Thu 10 Dec 2026) — churn-signal model with out-of-time validation

### What I did
- Wrote `sql/06_churn_features.sql`: 15 point-in-time features per customer at any snapshot date (recency, tenure,
  order-days over 90 / 365 days / lifetime, gross spend, basket, products per order, own median gap and overdue
  ratio, returns dated by credit note, Christmas share, UK flag, and the Sep–Nov days ahead) plus a 99-day outcome.
- Built a panel of 15 monthly snapshots (Jul 2010 – Sep 2011) and two purged out-of-time folds: validation at
  1 May 2011 (train on 7 snapshots), test at 1 Sep 2011 (train on 11 snapshots, 43,684 rows).
- Compared two baselines (days since last order, the Day 3 RFM score sum) with a logistic regression and
  gradient-boosted trees; picked settings and the model family on validation only (logistic regression, 0.8125 vs
  0.8085), then scored the test once.
- Measured AUC with paired bootstrap CIs, PR-AUC, Brier score, calibration by decile, permutation importance,
  odds ratios, and gains by customers and by spend. Ran an ablation of the calendar feature.
- Refit on every closed snapshot and scored the 4,250 active customers on 10 Dec 2011 into
  `data/model/churn_risk_2011-12-10.csv`.

### Key concepts
- **Point-in-time features.** A feature must use only what was known on the snapshot date. Net order value
  subtracts returns that may be credited later: at 1 Sep 2011, £15,435 (3.5%) of returns against earlier purchases
  came after the snapshot. Using gross value and dating returns by the credit note removes that look-ahead.
- **Purge gap.** With overlapping outcome windows, a snapshot from 1 Jun 2011 has labels that run into Sep 2011. If it
  trains a model tested on 1 Sep, the model has seen part of the test period. Rule: train only on snapshots whose
  window closed before the test date (Jun–Aug 2011 snapshots were left out of the test fold).
- **Choose on validation, test once.** Both the settings and the model family were chosen on 1 May 2011. Trees
  looked better on one test cut in an earlier run; switching to them because of that would be selecting on test.
- **Paired bootstrap for "does it beat the baseline?"** Resampling customers and scoring both rankings on the same
  resample gives a CI for the difference (+0.006, 0.000 to 0.011), which is much tighter than comparing two
  separate CIs that overlap.
- **Discrimination vs calibration.** AUC says the order is right; calibration says the percentages are right. The
  model ranked the gift-season window well but predicted 44.2% churn against 55.3% observed.
- **Seasonality from one season is not learnable.** With two years of data there is one earlier autumn. The calendar
  feature fitted it (low churn in autumn 2010) and over-applied it to 2011; removing it flipped the error to +8.8
  points (64.1% predicted). The honest fix is to size seasonal windows on observed rates by decile.
- **Rank by expected loss, not by risk.** The riskiest customers are small. Risk × 12-month spend reaches 48.9% of
  the spend at risk in the top 20%, against 10.8% for risk alone.
- **Permutation importance with correlated features.** Recency looks useless (0.000) only because tenure,
  frequency and the overdue ratio carry the same information; on its own it ranks with AUC 0.712. Importance
  describes this model, not causation.

### Interview Q&A

**Q: Your churn model only beats RFM by 0.006 AUC. Was it worth building?**
A: As a ranking of people, barely, and I would say so. The paired bootstrap CI is 0.000 to 0.011, and the riskiest
20% contain 31.6% of churners against 31.2% for RFM. Its value is elsewhere: it gives a probability, so I can rank
by expected spend lost, and that list reaches 48.9% of the spend at risk with the same number of calls. RFM ranks
by score, not money, and reaches 9.0%. I would keep RFM for segment language and use the model for the call list.

**Q: How did you validate a churn model on two years of data?**
A: Out of time, not with a random split. Monthly snapshots form a panel; the model is trained on snapshots whose
99-day outcome window had already closed before the test date, tuned on a validation snapshot (1 May 2011), and
scored once on 1 Sep 2011. A random split would put the same customer's March and April rows on both sides and
let future behaviour leak into training.

**Q: What is leakage, and where did you find it here?**
A: Any information in a feature that would not have been available at prediction time. Two places: net order value
already subtracts returns credited after the snapshot (3.5% of returns at 1 Sep 2011), and overlapping label
windows between training and test snapshots. I used gross value with returns dated by credit note, and a purge gap.

**Q: The model's predicted churn was 11 points below actual. What do you do?**
A: Check whether it is a ranking or a level problem. Deciles were still in order (6.7% observed churn in the lowest
decile, 91.8% in the highest), so the ranking holds and the level is off. The cause was seasonality learned from a
single earlier season. I would not use those raw probabilities to size money for a gift-season window; I would use
the observed churn rate per risk decile from the last comparable window, and recalibrate once another season exists.

**Q: Why logistic regression over gradient boosting?**
A: It won on validation (0.8125 vs 0.8085) and on test (0.771 vs 0.763 among active customers), and it is easier to
explain: odds ratios per standard deviation, such as ×1.36 for being further overdue against your own rhythm. With
tabular behavioural features and a few strong monotonic signals, a regularised linear model on log features is
often as good as trees.

**Q: Which features drive churn?**
A: How often the customer has ordered (lifetime and 12-month order-days), then tenure and how overdue they are
against their own usual gap. Shuffling lifetime order-days drops AUC by 0.073. Days since last order matters on its
own but adds nothing once those are in the model, because they already contain it.

## Day 5 (Fri 11 Dec 2026) — interactive dashboard

### What I did
- Wrote `dashboard/marts.sql`: a zero-filled cohort grid (23 cohorts × observable months), a size-weighted
  retention curve, a one-row-per-cohort index, a customer register at 10 Dec 2011 (RFM + churn risk), a segment
  table, and a curve comparing two orderings of the call list.
- Wrote `src/dashboard.py`: builds the marts, runs 10 tie-out checks against the clean tables, Wednesday's SQL files
  and Thursday's model outputs, exports the marts as CSV, and only then writes one self-contained HTML page.
- Designed the page as a lab notebook (IBM Plex Mono + Source Serif 4, monochrome with one cobalt accent, numbered
  figures) with Observable Plot: retention curves, 23 small multiples, a retention heatmap, cumulative revenue per
  customer, a segment arrow chart, a clickable customer register with CSV download, a call-ordering curve and a
  calibration chart.
- Added a headless-Chromium check that fails on JavaScript errors, a broken highlight, a register that does not
  refill, or sideways scroll at 390 px; notebook 05 runs the build and the check.

### Key concepts
- **Zero-filled grids.** `sql/01` only returns cohort-months with at least one active customer. A dashboard grid
  needs every observable cell, with zeros, or a missing cell is read as "no data" rather than "nobody came back".
  The grid is a cross join of cohorts and month numbers, limited to months each cohort has actually lived through.
- **Size-weighted averages over a ragged triangle.** Month k averages only cohorts observed for k months, weighted by
  cohort size (sum of active / sum of sizes). Averaging percentages would let the 73-customer Jan 2011 cohort count
  as much as the 440-customer Mar 2010 one.
- **Tie-outs as a gate, not a report.** The build refuses to write the page if a mart disagrees with an independent
  source (orders table, earlier SQL, model output). A wrong dashboard that looks right does more damage than no
  dashboard.
- **One snapshot per page.** Segments and churn risk are both taken on 10 Dec 2011, so a row in the register never
  mixes a segment from one date with a risk from another.
- **Linked highlighting without re-drawing.** Every cohort mark carries an `aria-label` like `c:2010-11`; one
  function toggles a class on matching marks in every chart. That keeps hover fast and makes the marks addressable
  for screen readers and for the automated check.
- **Expected vs observed.** The call curve on the page uses expected spend lost (risk × spend) on the current list,
  because the outcome is not known yet; the observed version is Thursday's out-of-time test (48.9%). The page says
  which is which.

### Interview Q&A

**Q: How do you make sure the numbers on a dashboard are right?**
A: I treat the dashboard as the last step of a pipeline, not a separate tool. The marts are SQL in the repo, and the
build compares them with independent sources before anything is written: here, cohort sizes against first orders in
the orders table, every cohort cell against the earlier cohort query, 12-month revenue against the orders table to
the penny (£7,989,339.85), and the scored list against the model's output file. If any of the 10 checks fails, no
page is published. Then a browser test checks that the page itself runs without errors.

**Q: Why a heatmap and small multiples and a line chart for the same cohort data?**
A: They answer different questions. The heatmap shows the whole triangle at once and makes the diagonal Christmas
effect visible. Small multiples show each cohort's shape without 23 lines on top of each other. The line chart puts
every cohort against the weighted average. Linking them with one hover means a reader can spot something in one view
and check it in the others, e.g. the Nov 2010 cohort is weak in months 3–10 (9.5% at month 3) but has the highest
month-12 retention (25.1%).

**Q: Your segment table says Champions are 69.9% of revenue. Why not just show that as a KPI card?**
A: Because the decision is about the gap between share of customers and share of revenue, so the chart shows both
for every segment as an arrow (16.6 → 69.9 for Champions, 20.1 → 0.0 for Lost). A single card hides the comparison
that matters.

**Q: What would you do to put this into production?**
A: Schedule the pipeline (clean → marts → tie-outs → page) after the nightly load, move the marts into the warehouse
as views, keep the tie-outs as data tests (e.g. dbt tests) that block the refresh, and send the ranked call list to
the CRM tool rather than asking people to download a CSV. I would also add the observed outcome to the call list
after 99 days, so the calibration chart updates itself.

**Q: The dashboard shows a "risk × spend" ranking reaching 47.1%. Is that a promise?**
A: No. It is the share of *expected* spend lost reached by the top 850 customers, using the model's probabilities.
The out-of-time test gave 48.9% on observed outcomes, which is reassuring, but the model under-predicted the gift
season (44.2% vs 55.3%), so I would trust the order of the list more than the level, and size the budget on observed
churn by decile.

## Day 6 (Sat 12 Dec 2026) — £ impact sizing and recommendations

### What I did
- Wrote `sql/07_value_of_a_save.sql`: at a past snapshot (10 Dec 2010), every customer active in the prior year with
  their prior-year gross spend, a spend quintile (`NTILE`), whether they ordered in the next 99 days, and their net
  revenue over the next 365 days.
- Wrote `sql/08_second_order_value.sql`: 2010 joiners with their first-order value band, whether they reordered within
  90 days, and their revenue over the 365 days after the first order.
- Wrote `src/impact.py`: values today's 4,250-customer list with the measured value of a save, compares four call
  policies, finds the best call depth for three save rates, runs a 27-cell sensitivity grid, a recalibration check,
  a power calculation for a holdout test, a Christmas-buyer test, a second-order programme, and 1,000 seeded bootstrap
  draws. Two runs give byte-identical outputs.
- Notebook 06 runs it and draws four charts; `reports/recommendations.md` turns it into six ranked actions.

### Key concepts
- **Value of a save vs value at risk.** "Risk × last year's spend" assumes a churner loses all of it and a stayer repeats
  it. Neither is true: churners still brought £0.33–£0.71 per £1 over the next year (many came back later), and the
  largest accounts that stayed brought only £0.92. The difference between the two groups (£0.59 to £2.24 per £1) is
  what a save is worth.
- **Measure on the same calendar window.** The live list covers Dec–Mar, so the value was measured from 10 Dec 2010,
  exactly a year earlier. A snapshot in May would mix in a different season.
- **Break-even instead of a guessed effect.** With no campaign in the data, the save rate is unknown. The break-even save
  rate (call cost ÷ (margin × value at stake per call)) does not depend on it, so it is the number to decide on: 4.1% for
  the targeted list, 7.5% for calling everyone.
- **Average vs marginal.** Calling everyone has a positive total at a 10% save rate, but the last 3,400 calls add £2,143
  for £40,800. Decisions about depth should look at the marginal call, which is what the call-depth curve shows.
- **Power before the test.** A 425 / 425 holdout detects a 10% save rate 34% of the time. Running an underpowered test
  and reading "no significant effect" as "calls don't work" would be a costly mistake.
- **Calibration-in-the-large.** The model's mean risk (58.5%) is below last year's churn in the same window (67.3%).
  Shifting every log-odds by one constant to match keeps the ranking and shows how much the level matters (£2.08m vs £1.70m).
- **Selection bias in "value of X".** Customers who come back or reorder early differ from those who don't. Comparing
  within spend bands controls size, not keenness, so both values are upper estimates; finer strata gave a higher total,
  which is evidence that size was not hiding the bias, not proof that there is none.

### Interview Q&A

**Q: The dashboard said £1.96m of spend at risk. Why does your report say £1.70m?**
A: The dashboard multiplied each customer's churn probability by their last 12 months of spend, which assumes a churner
loses all of it and a customer who stays spends the same again. I measured both on history: on the same Dec–Mar window
a year earlier, churners still brought £0.33–£0.71 per £1 over the following year and large accounts that stayed brought
£0.92. Using the measured difference by spend band gives £1.70m (95% CI £1.54m–£1.86m). Two other reasonable versions
give £1.92m and £2.08m, so I report a range of about £1.5m–£2.1m.

**Q: You don't know the save rate. How can you recommend anything?**
A: By deciding on the break-even instead of the guess. The 850 customers with the most value at stake pay for £12 calls
if a call keeps 4.1% of would-be churners; calling everyone needs 7.5%, and a list of the riskiest customers needs 9.8%.
Whatever the true save rate is, the targeted list is the better bet. The depth (432 to 4,079 calls) does depend on the
save rate, so the first recommendation is a holdout test that measures it.

**Q: How would you design that test?**
A: Randomise customers on the value-ranked list into called and not called, fix the outcome (an order within 99 days) and
the analysis before starting, and size it first. At the list's expected 53.4% churn, a 425 / 425 split detects a 10% save
rate only 34% of the time; 80% power needs 1,374 per arm. So either test deeper down the list or be clear that only a
large effect will show. I would also stratify the randomisation by spend band so the arms are balanced on value.

**Q: Why not just call the customers most likely to churn?**
A: Because the riskiest customers are mostly small and already drifting away: the top 850 by risk hold £259,795 of value at
stake (£306 per call), against £622,836 (£733 per call) for the top 850 by risk × value. Risk tells you who is leaving;
value tells you whether it matters.

**Q: What was the most surprising result?**
A: Christmas buyers. Day 2 showed Sep–Nov joiners stall and then come back next season, so I expected customers who buy
almost only in Sep–Dec to return in the autumn on their own and planned to hold them out of the January calls. On history
they did not: 32.3% vs 29.3% of other churners came back in Sep–Nov (p = 0.100). The 156 on the list stay on it.

**Q: Your second-order value is £1,353 per customer. Isn't that inflated?**
A: Probably, and the report says so. Customers who reorder within 90 days were likely keener from the start, so £1,353 is
an upper estimate of what an email causes. The decision survives it: at £1 per email the programme pays if it adds 0.18%
second orders, so even a small fraction of that value is enough. A holdout on the email measures the real effect.

## Day 7 (Sun 13 Dec 2026) — fresh-clone check and final write-up

### What I did
- Cloned the repo into an empty folder, installed `requirements.txt` into a new environment (Python 3.13, pandas 3.0,
  DuckDB 2.0) and ran `run_all.sh`: download with hash check, cleaning, then all six notebooks, which also build the
  dashboard and run the impact sizing. Exit code 0 in 68 seconds.
- Added `src/verify_rebuild.py`: every committed table and every notebook's printed output is compared with the
  version at HEAD, numbers to 12 significant digits and never by half a penny. It exits 1 if anything differs.
- The first comparison passed 29 of 32 files. What it found:
  - Three dashboard marts differed in the 11th decimal (cohort revenue, up to 8.7e-11). DuckDB sums floats in
    parallel and the order of additions changes from run to run. Fixed with `SET threads = 1` on the dashboard
    connection; two rebuilds in a row then wrote byte-identical files.
  - Notebook 05 printed that noise (a tie-out difference of £5.68e-13 vs £4.55e-13, and the month-0 revenue per
    customer to 16 digits). Both now print at a precision that does not move.
  - Notebooks 02 and 06 differed only in how Jupyter had split the same printed text into chunks. The check now
    joins each cell's printed text before comparing.
  - `requirements.txt` did not list Playwright, which the dashboard's browser check imports. Added it, and pinned the
    tested versions in `requirements-lock.txt`.
- A second fresh clone, installed from the lock file: 32 of 32 files reproduce (22 CSVs byte-identical, Parquet equal in
  content, all 6 notebooks with identical text output), and every chart came out byte-identical.
- Final README: results at a glance, the five questions answered, project structure, reproduce-and-verify with what the
  check found, and what I would do with current data.

### Key concepts
- **Floating-point addition is not associative.** (a + b) + c can differ from a + (b + c) in the last bit. A parallel
  engine splits a SUM across threads and combines the parts in whatever order they finish, so the same query can return
  values that differ around the 1e-11 level. Harmless for decisions, but it breaks byte-level checks.
- **Make it deterministic or compare with a tolerance; know which you are doing.** I did both: one thread where the data
  is small enough that it costs nothing, and a tolerance in the checker (12 significant digits, never half a penny) for
  library upgrades that can still move the last bit.
- **Don't print noise.** A printed 5.68e-13 or a 16-digit average looks precise but changes run to run, so every rebuild
  shows a diff that means nothing. Print what the reader needs (below £0.000001, £446.14).
- **Compare meaning, not packaging.** Two notebooks with the same printed text in a different number of output chunks
  are the same result. The checker should compare what a reader sees, or it trains people to ignore its failures.
- **A dependency used anywhere in the pipeline belongs in the requirements.** Playwright was installed on the machine I
  built on, so I never noticed it was missing from `requirements.txt`. Only a clean environment shows that.
- **Minimums vs a lock file.** `requirements.txt` says what the code needs at least; `requirements-lock.txt` says
  exactly what the committed results were produced with. Use the lock to reproduce, the minimums to upgrade.

### Interview Q&A

**Q: Walk me through this project in two minutes.**
A: A UK online gift-ware wholesaler, two years of real invoices (UCI Online Retail II). The Head of CRM asked how
cohorts retain, who the customers are, what predicts churn, how much churn is just Christmas buying, and what a win-back
programme is worth. I cleaned 1,067,371 lines with 28 logged rules (including a week exported twice) down to 5,839
customers and £16.40m. Cohorts showed 20.9% month-1 retention with a Christmas bump at month 12. RFM already ranked who
comes back with AUC 0.801 out of time; a 15-feature model added only +0.006, but ranking by risk × spend reached 48.9%
of churners' spend instead of 10.8%. I then measured what a save is worth on the same window a year earlier, which put
£1.70m at stake rather than £1.96m, and showed the top 850 customers by value break even at a 4.1% save rate. Because
nobody knows the save rate, the first recommendation is a properly sized holdout test.

**Q: What would you say was the hardest decision in the project?**
A: Being honest that the churn model barely beat RFM. It would have been easy to lead with AUC 0.806 and stop. The paired
bootstrap showed the gain over RFM among active customers was +0.006 with a confidence interval touching zero, so I said
so, and put the model's value where it is real: ranking by expected money lost, not by probability.

**Q: Why does reproducibility matter for an analyst, not only for engineers?**
A: Because the numbers end up in a report someone acts on. If a rerun next month gives a different revenue-at-stake figure
with no change in the data, nobody can tell whether the business changed or the code did. Here the check found
differences that did not change any decision, but it also found that a clean environment could not run the pipeline at
all because a dependency was missing. That is exactly what a colleague would have hit on day one.

**Q: The differences were 1e-11. Why fix them at all?**
A: Because a check that always shows small differences gets ignored, and then it misses the big one. Making the marts
byte-identical costs nothing on 5,839 customers and means any future diff is a real change. Where I can't remove the
noise, library upgrades for example, the checker has an explicit tolerance tied to the unit: half a penny.

**Q: How would you put this into production?**
A: Run the cleaning, the RFM snapshot and the risk scoring monthly on new data, with the validation checks as a gate. Keep
`verify_rebuild.py` in CI for code changes. Recalibrate the churn level before each gift season, since the model
under-predicted it (44.2% vs 55.3%). Feed the value-ranked list to the CRM tool with a random holdout flag built in, so
every month also measures the save rate.

**Q: What would you do differently?**
A: Ask for margin and contact-history data on day one: the £ sizing rests on an assumed 40% margin and £12 a call, and
those could be real numbers. And I would build the reproducibility check on day one, not day seven, so the
float-ordering issue and the missing dependency never reach a commit.
