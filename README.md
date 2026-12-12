# Customer Retention: Cohorts, RFM Segmentation and Churn Signals

How well does a UK online gift-ware wholesaler keep its customers, which customers are worth fighting
for, and which behaviours warn that a customer is about to go quiet? Built on **two years of real
transactions** (UCI Online Retail II, Dec 2009 – Dec 2011) with Python, DuckDB SQL and executed notebooks.

> Status: **in progress** (week 3 of my weekly portfolio plan, 7–13 Dec 2026). Day 1: problem, data
> download, data-quality pipeline and data dictionary. Day 2: exploratory analysis and first findings.
> Day 3: SQL deep-dive (cohorts, revenue retention, RFM, segment migration, lapse vs own rhythm).
> Day 4: churn-signal model with out-of-time validation and a ranked risk list. Day 5: an interactive
> lab-notebook dashboard ([live page ↗](https://rahman17309.github.io/work/retention-dashboard.html)). Day 6: £ sizing
> of a win-back and a second-order programme, and a [recommendations report](reports/recommendations.md).

## The business problem

The company sells all-occasion gift-ware (lanterns, cake stands, bunting, Christmas decorations)
through its own website. Most customers are small shops and wholesalers who reorder through the year,
so revenue depends on customers coming back, not on one-off shoppers. The Head of CRM has a small
retention budget and asks five questions:

1. **Retention:** of the customers who make their first order in a given month, what share order again
   after 1, 3, 6 and 12 months? Do newer cohorts hold up better or worse than the first ones, and how much
   of a cohort's revenue is still there a year later?
2. **Segments:** who are the customers today? An RFM (recency, frequency, monetary) segmentation that the
   CRM team can act on, and how revenue is concentrated across those segments.
3. **Churn signals:** which observable behaviours (a longer gap than the customer's usual rhythm, fewer
   orders, smaller baskets, more returns) predict that a customer will not order in the next 90 days,
   and how well does that hold up on a later period the model never saw?
4. **Seasonality:** gift-ware peaks before Christmas. How much of the apparent churn is just customers
   who only buy in Q4?
5. **Value:** how much revenue is at risk, and what is a targeted win-back programme worth compared with
   contacting everyone?

The deliverable is a segment playbook, a ranked churn-risk list and £-sized recommendations.

## Data

**UCI Online Retail II** (Chen, 2019, CC BY 4.0): every invoice line of a UK-based, registered, non-store
online retailer between 1 Dec 2009 and 9 Dec 2011. 1,067,371 rows, 8 columns: invoice, stock code,
description, quantity, invoice date, unit price (£), customer ID and country.

`src/download_data.py` downloads a CSV export of both workbook sheets from a mirror pinned to one commit and
checks it against SHA-256 hashes, so every rebuild runs on exactly the same data.

## Day 1: data quality

`src/clean.py` applies 28 logged rules (`data/clean/dq_log.csv`), moves 40,301 rows (3.78%) to a quarantine
table with a reason, and stops if any of 17 validation checks fails. Notebook
[01_data_quality](notebooks/01_data_quality.ipynb) re-checks the results in DuckDB SQL.

| What was wrong | Rows | £ | What I did |
|---|---:|---:|---|
| 1–9 Dec 2010 exported twice (both workbook sheets contain those days) | 22,844 | 378,710 | removed, quarantined |
| Other exact repeated lines (same invoice, item, quantity, price, minute) | 11,491 | 53,007 | removed, first copy kept |
| Stock write-offs on sales invoices ("damaged", "check", "?") and zero-price lines with no customer | 5,943 | 0 | removed: inventory movements, not sales |
| Bad-debt adjustments (`A` invoices) and test products | 23 | −147,411 | removed |
| No customer ID (guest or unregistered) | 229,201 | 2,568,806 of products | kept in totals, excluded from customer analyses |
| Postage, fees, discounts, manual lines | 5,737 | — | labelled, excluded from customer spend |
| Customer product cancellations | 17,587 | −709,990 | 16,057 matched back to the purchase they reverse; 1,530 have no earlier purchase in the data (bought before Dec 2009) |
| Purchase invoices cancelled in full later (one 80,995-unit order, £168,470) | 275 | 392,719 | not counted as orders |

![Sheet overlap](images/01_sheet_overlap_duplicates.png)

![Revenue bridge](images/02_revenue_bridge.png)

What the clean data supports: **5,839 customers, 36,319 orders and £16.40m of net product revenue**,
Dec 2009 – Dec 2011. Two caveats carry into every result:

- **Dec 2009 is left-censored.** Everyone active in the first month looks new, so cohort comparisons start
  with Jan 2010 and Dec 2009 is treated as the existing base.
- **Guests are invisible.** 22.77% of lines have no customer ID and their share of sales jumps in November
  (19.1% in 2010, 21.7% in 2011), so cohorts understate peak-season acquisition.

![Monthly active customers](images/03_monthly_active_customers.png)

Definitions (order, monetary value, cohort, window) and the traps in each raw column are in the
[data dictionary](docs/data_dictionary.md).

## Day 2: exploratory analysis and first findings

Notebook [02_eda](notebooks/02_eda.ipynb). Gaps and frequency use **order-days** (distinct days with a counted
order), because 3,611 of 36,319 orders (9.9%) were a second invoice on the same day.

| Finding | Number | Method |
|---|---:|---|
| Customers who bought on one day only | 28.5% of customers, 3.8% of revenue | order-day counts |
| Customers with 11+ order-days | 12.8% of customers, 62.3% of revenue | order-day counts |
| Revenue concentration | Gini 0.736; top 10% of customers = 63.2% | Lorenz curve |
| New customers with a 2nd order by day 90 / 365 | 42.0% / 70.5% (median wait 126 days) | Kaplan-Meier, censored at 9 Dec 2011, cohorts from Jan 2010 |
| Sep–Nov joiners vs other months, by day 365 | 61.2% vs 73.2% | log-rank p = 0.00044 |
| Regular customers' own median gap between visits | 50 days (77.4% under 90 days) | customers with 4+ order-days |
| Silent 90+ days on 1 Sep 2011 who ordered again by 9 Dec | 29.7% (979 of 3,298) | follow-up of a naive 90-day churn flag |
| Christmas share of past buying, holding frequency fixed | odds of coming back ×1.065 per +10 points (95% CI 1.043–1.088) | logistic regression |
| Reorder within 365 days, lowest vs highest first-order value quintile | 57.7% vs 78.6% (AUC 0.602) | Mann-Whitney, 2010 joiners |

![Order frequency vs revenue](images/04_order_frequency_vs_revenue.png)

![Time to second order](images/06_time_to_second_order.png)

![Purchase rhythm](images/07_customer_purchase_rhythm.png)

![Seasonal comeback](images/08_seasonal_comeback.png)

What this changes for the rest of the week:

- **The second order is the hurdle.** Three in ten new customers never place one within a year, so a
  second-order programme is the first lever to size on Saturday.
- **Christmas joiners need a different clock.** They reorder as fast as everyone else for 90 days (41.8% vs
  41.7%) and then stall until the next season. Calling them churned in spring would waste win-back spend.
- **No flat 90-day churn rule.** Most regular customers reorder far more often than every 90 days, and almost
  a third of "churned" customers came back within 100 days. Thursday's model will measure the current gap
  against each customer's own rhythm and include seasonality.
- **First orders say a little, not a lot.** Bigger first orders come back more often, but value alone separates
  reorderers only weakly (AUC 0.602); UK vs abroad shows no significant difference (p = 0.29). First orders
  that were later partly returned reorder *more* (79.8% vs 67.5%), likely because a return is itself contact
  from an engaged account, so returns need care as a churn feature.

Other charts: [Lorenz curve](images/05_revenue_lorenz.png),
[first-order value vs reorder](images/09_first_order_value_vs_reorder.png).

## Day 3: SQL deep-dive

Six DuckDB queries in [`sql/`](sql), run and checked in notebook [03_sql_deep_dive](notebooks/03_sql_deep_dive.ipynb).
Each result is tied back to the clean tables with an assert (customer counts, order counts and £) before it is charted.

| Query | What it answers | SQL techniques |
|---|---|---|
| [00_order_days](sql/00_order_days.sql) | One row per customer per order-day, with visit number, gap and cohort | `ROW_NUMBER`, `LAG`, `MIN() OVER`, named `WINDOW` |
| [01_cohort_retention](sql/01_cohort_retention.sql) | Share of each monthly cohort active k months later | CTEs, `date_diff('month')`, `FIRST_VALUE` as the denominator |
| [02_revenue_retention](sql/02_revenue_retention.sql) | Cumulative net revenue per new customer by month | zero-filled grid with `range()`, running `SUM() OVER` |
| [03_rfm](sql/03_rfm.sql) | RFM scores and segments at any snapshot date | parameters (`$snapshot`), `FILTER`, tie-safe `PERCENT_RANK` scores |
| [04_gap_vs_rhythm](sql/04_gap_vs_rhythm.sql) | Days since last order ÷ the customer's own median gap, with the next 99 days as outcome | `MEDIAN`, forward-looking join |
| [05_segment_migration](sql/05_segment_migration.sql) | Where Dec 2010 segments were a year later | joining two snapshots, `SUM(COUNT(*)) OVER (PARTITION BY …)` |

| Finding | Number |
|---|---:|
| New customers in cohorts Jan 2010 – Nov 2011 | 4,861 |
| Size-weighted retention, month 1 / 3 / 6 / 11 / 12 | 20.9% / 21.1% / 18.4% / 13.9% / 18.4% |
| Ordered again in months 1–6: Jan–May 2010 vs Jan–May 2011 cohorts | 65.0% vs 53.5% (p = 8.5e-07), see caveat |
| Net revenue per new customer, month 0 → month 12 (11 cohorts) | £446 → £1,512 (3.4×) |
| Champions at 1 Dec 2011: share of customers / of last-12-month revenue | 16.6% / 69.9% |
| Segments at 1 Sep 2011 who ordered by 9 Dec: Champions / Loyal / Hibernating / Lost | 87.3% / 62.1% / 27.3% / 13.4% |
| R + F + M score sum as a ranker of coming back (out of time) | AUC 0.801 |
| Dec 2010 Champions still Champions a year later / lapsing | 57.5% / 11.6% |
| Dec 2010 New customers who were Hibernating or Lost a year later | 30.1% + 21.2% |
| Regular customers who came back in 99 days, by days since last ÷ own gap: under 1× / 2–3× / 5×+ | 77.4% / 73.1% / 38.4% |
| AUC for not coming back: overdue ratio vs plain days since last order | 0.643 vs 0.709 |

![Cohort retention heatmap](images/10_cohort_retention_heatmap.png)

![RFM segments](images/12_rfm_segments.png)

![Out-of-time check of RFM segments](images/13_rfm_forward_validation.png)

![Segment migration](images/14_segment_migration.png)

What this changes:

- **The annual return is visible in the cohorts.** Retention drifts from 20.9% in month 1 to 13.9% in month 11, then
  jumps to 18.4% in month 12 as last year's Christmas buyers come back (Nov 2010 joiners: 25.1% in Nov 2011).
- **I am not claiming 2011 cohorts are worse.** The 2010 cohorts include customers who bought before Dec 2009 and
  only look new because the data starts there (left-censoring), which flatters 2010. The gap is an upper bound.
- **A second-order programme has room to spend.** A new customer is worth £1,512 net by month 12 against £446 in
  their first month, and 30.1% of last year's New customers were Hibernating a year later.
- **RFM is a strong baseline.** Scored on 1 Sep 2011, it ranked who came back over the next 99 days with AUC 0.801.
  Thursday's churn model has to beat that to be worth its complexity.
- **Own-rhythm lapse adds to recency, it does not replace it.** On its own it ranks worse than days since the last
  order (0.643 vs 0.709), but among customers silent for 90+ days those past 2× their usual gap came back less
  (47.3% vs 58.9%, p = 0.0051). Both go into Thursday's model.

Other charts: [cumulative revenue per customer](images/11_cumulative_revenue_per_customer.png),
[overdue vs own rhythm](images/15_overdue_vs_own_rhythm.png).

## Day 4: churn-signal model with out-of-time validation

Notebook [04_churn_model](notebooks/04_churn_model.ipynb), features in
[`sql/06_churn_features.sql`](sql/06_churn_features.sql). The question: can a model beat the RFM score the CRM
team already has at predicting who will **not order in the next 99 days**?

**Design.** One row per customer per monthly snapshot (Jul 2010 – Sep 2011, 15 snapshots). Features are
point-in-time: gross value at the time of the order, returns dated by their credit note (net value would already
include £15,435 of returns credited after the 1 Sep 2011 snapshot, 3.5%), the customer's own median gap and how
overdue they are against it, Christmas share of past buying, and one calendar feature (days of Sep–Nov ahead).
A **purge gap** keeps training labels in the past: a snapshot can train a model tested at date *t* only if its
99-day outcome window closed before *t*. Settings and the model family were chosen on a validation snapshot
(1 May 2011); the test snapshot (1 Sep 2011, the same window as Day 3's RFM check) was scored once.

| Out of time, 1 Sep → 9 Dec 2011 | Everyone (5,216, 55.3% churn) | Active in last 12 months (4,316, 48.2% churn) |
|---|---:|---:|
| Days since last order | 0.766 | 0.712 |
| RFM score sum (Day 3) | 0.801 | 0.765 |
| Gradient-boosted trees | 0.801 | 0.763 |
| **Logistic regression (chosen on validation)** | **0.806** | **0.771** |
| Logistic regression minus RFM, paired bootstrap 95% CI | +0.005 (+0.002 to +0.009) | +0.006 (+0.000 to +0.011) |

AUC for "did not order in the window"; 2,000 paired bootstrap resamples of test customers.

| Riskiest 20% of active customers (863) | Churners caught | Churners' 12-month spend caught |
|---|---:|---:|
| RFM score sum | 31.2% | 9.0% |
| Logistic regression, risk alone | 31.6% | 10.8% |
| RFM churn rate × 12-month spend | 13.2% | 45.6% |
| **Model risk × 12-month spend** | 18.5% | **48.9%** |

![Out-of-time ROC](images/16_churn_model_roc.png)

![Gains by churners and by spend](images/19_churn_gains.png)

![Churn drivers](images/18_churn_drivers.png)

![Calibration](images/17_churn_calibration.png)

What this changes:

- **RFM was already most of the answer.** Fifteen features add +0.006 AUC among active customers, and the riskiest
  20% contain 31.6% of churners against RFM's 31.2%. Measurable, but not worth a black box on its own; the trees
  model did not beat RFM at all.
- **The model earns its place by ranking money.** The riskiest customers are small accounts, so a risk-only list
  reaches 10.8% of the spend at risk. Ranking by risk × 12-month spend reaches 48.9% with the same number of calls.
  Saturday's win-back list uses that ranking.
- **Frequency and rhythm carry the signal.** Shuffling lifetime order-days costs 0.073 AUC and 12-month order-days
  0.032; being overdue against your own rhythm raises the odds of churn ×1.36 per SD. Plain recency adds nothing
  once these are known.
- **The ranking travels across time; the level does not.** For the gift-season test window the model predicted
  44.2% churn and 55.3% happened, because the one earlier season it could learn from (autumn 2010) had low churn.
  Off-season (1 May 2011 validation) it was 67.4% vs 63.4%. Seasonal windows are sized on observed churn by risk
  decile ([`data/model/calibration_test_2011-09-01.csv`](data/model/calibration_test_2011-09-01.csv)).

**Output:** [`data/model/churn_risk_2011-12-10.csv`](data/model/churn_risk_2011-12-10.csv), the 4,250 customers who
ordered in the last 12 months, scored on 10 Dec 2011 (the day after the last transaction) by a model refit on every
snapshot whose window had closed, with risk band, RFM segment and expected spend lost. The top 20% by risk × spend
(850 customers) hold 47.1% of the expected spend lost; most are Champions (291) and Loyal (252) customers, so the
win-back programme is about protecting large accounts, not chasing the Hibernating tail.

## Day 5: interactive dashboard

**[Live page ↗](https://rahman17309.github.io/work/retention-dashboard.html)** · source:
[`dashboard/retention_lab_notebook.html`](dashboard/retention_lab_notebook.html) (one self-contained file) ·
build: [`src/dashboard.py`](src/dashboard.py), marts [`dashboard/marts.sql`](dashboard/marts.sql) ·
walk-through: [notebook 05](notebooks/05_dashboard.ipynb)

A one-page "lab notebook" for the Head of CRM: numbered figures with serif prose, monochrome with one cobalt accent,
and a cohort index down the left. Three sections, each headed by its finding:

| Section | Headline (computed in the marts) | What you can do |
|---|---|---|
| §1 Cohorts | Month-1 retention is 20.9%, it slides to 13.4% by month 10, and Christmas pulls month 12 back to 18.4%. Month 12 ranges from 12.8% (Jul 2010 cohort) to 25.1% (Nov 2010) | Hover a cohort in the index, a small-multiple panel, a line or a heatmap row: it lights up in all four cohort figures, with a read-out line; click to pin it |
| §2 Segments at 10 Dec 2011 | Champions are 16.6% of customers and 69.9% of 12-month net revenue; they also hold 28.4% of the spend the model expects to lose, Loyal 22.2% | Click a segment (chart or table) to list its customers, sorted by expected spend lost, and download the list as CSV |
| §3 Who to call | 850 calls ranked by risk × spend reach 47.1% of the £1,961,832 expected to be lost; ranked by risk alone, 8.2% | Calibration by decile keeps the gift-season miss visible (44.2% predicted, 55.3% observed) |

![Cohorts section, Nov 2010 cohort pinned](images/20_dashboard_cohorts.png)

![Segments and customer register](images/21_dashboard_segments.png)

![Who to call](images/22_dashboard_calls.png)

**Tie-outs before publishing.** `src/dashboard.py` writes the page only if all 10 checks pass: cohort sizes match
first orders in the orders table (4,861); all 276 non-zero cohort cells match `sql/01` and cumulative revenue per
customer matches `sql/02` on every cell; month-1 retention matches Wednesday's 20.9%; the register holds every
customer with an order before 10 Dec 2011 (5,839) and its 12-month net revenue ties to the orders table
(£7,989,339.85); scored customers and expected spend lost match the notebook 04 list (4,250, £1,961,832); the
850-call reach matches Thursday's 47.1%; calibration deciles cover the 5,216 test customers. The marts are also
exported to `data/output/dashboard/*.csv`, so the page can be rebuilt in Power BI or Tableau.

**Build choices.** Observable Plot 0.6.16 and d3 7.9.0 are inlined and the two typefaces (IBM Plex Mono, Source
Serif 4) are self-hosted as base64 woff2, so the page makes no external requests. Each cohort mark carries an
`aria-label`, so one highlight function finds it in every chart without re-drawing. `src/screenshot_dashboard.py`
opens the page in headless Chromium and fails on any JavaScript error, an incomplete cohort highlight, a segment
click that does not refill the register, or sideways scroll at 390 px.

**Segment snapshot.** The page scores RFM on 10 Dec 2011, the date the churn list was scored, so the segment and
the risk on each register row describe the same day. Wednesday's segment table used 1 Dec 2011; the Champion
shares (16.6% of customers, 69.9% of revenue) came out the same on both dates.

## Day 6: £ impact sizing and recommendations

Notebook [06_impact](notebooks/06_impact.ipynb), code [`src/impact.py`](src/impact.py), queries
[`sql/07_value_of_a_save`](sql/07_value_of_a_save.sql) and [`sql/08_second_order_value`](sql/08_second_order_value.sql).
**Report for the Head of CRM: [reports/recommendations.md](reports/recommendations.md).**

Day 4's list valued a churner at their whole last-12-months spend. Today replaces that with **measured values**:

- **Value of a save.** At 10 Dec 2010, the same calendar date one year before the live list (so the same Dec–Mar window),
  customers who ordered in the next 99 days are compared with those who did not on net revenue over the next 365 days,
  per £1 of prior-year spend, within five spend bands (`NTILE`, ratio of sums).
- **Value of a second order.** 2010 joiners, revenue in the 365 days after the first order, reordered within 90 days vs
  not, within five first-order size bands.
- **Assumptions, labelled as such:** £12 per call, £1 per email, 40% gross margin, 10% save rate. Every result also comes
  as a break-even save rate and a 27-cell sensitivity grid; ranges are 1,000 seeded bootstrap resamples (identical on rerun).

| Finding | Number |
|---|---:|
| Value of a save per £1 of prior-year spend: under £251 / £966–£2,064 / over £2,064 | £2.24 / £0.78 / £0.59 |
| Revenue at stake on the 10 Dec 2011 list: Day 4 shortcut vs measured | £1,961,832 vs **£1,696,404** (95% CI £1.54m–£1.86m) |
| Same, finer strata / risk shifted to last year's 67.3% churn | £1,915,955 / £2,080,037 |
| Top 850 by risk × value of a save: at stake, per call | £622,836 (CI £556,007–£709,330), £733 |
| Per call: everyone (4,250) / top 850 by risk alone | £399 / £306 |
| Break-even save rate: top 850 by value / everyone / risk alone | **4.1%** / 7.5% / 9.8% |
| The other 3,400 calls at a 10% save rate | +£2,143 net for +£40,800 of calls |
| Best number of calls at a 5% / 10% / 20% save rate | 432 / 2,870 / 4,079 |
| Holdout of 425 / 425 detects a 10% save rate | 34% of the time (80% power needs 1,374 per arm) |
| Dec 2010 churners back in Sep–Nov 2011: Christmas buyers vs others | 32.3% vs 29.3% (p = 0.100) |
| Early second order: extra first-year revenue for today's 371 new customers | £1,353 (CI £1,166–£1,587), break-even at 0.18% extra second orders |

![Value of a save by spend band](images/23_value_of_a_save.png)

![Four call policies](images/24_programmes.png)

![Net contribution by number of calls](images/25_call_depth.png)

What this changes:

- **A save is not worth a year of spend.** Churners still brought £0.33–£0.71 per £1 because many came back later, and big
  accounts that stayed spent less than the year before. Revenue at risk is a range, about £1.5m–£2.1m, not £1.96m.
- **Target by value, and call fewer people.** The 850 customers with the most value at stake pay for the calls at half the
  save rate that calling everyone needs. Ranking by value of a save moves 130 names and adds £10,964 at stake against the
  Day 4 list, so that list was already close.
- **Measure the save rate first.** Every depth decision hangs on it, and an 850-customer test is too small to see a 10%
  effect reliably. Recommendation 1 in the report is a properly sized holdout.
- **Christmas buyers stay on the list.** I expected them to come back in the autumn on their own; the data says they do
  not do so more than other churners.
- **The second-order email is the cheapest win.** Even as an upper bound (early reorderers were keener to begin with), it
  pays at 0.18% extra second orders.

Outputs: [`data/impact/call_list_2011-12-10.csv`](data/impact/call_list_2011-12-10.csv) (the 850 to call, ranked, with value
at stake) and the tables behind every figure in [`data/impact/`](data/impact). Second-order chart:
[`images/26_second_order_value.png`](images/26_second_order_value.png).

## Plan for the week

| Day | Work |
|---|---|
| Mon | Problem, data download, logged cleaning pipeline, data dictionary, data-quality notebook |
| Tue | Exploratory analysis and first findings |
| Wed | SQL deep-dive: cohorts, RFM, inter-purchase gaps (DuckDB, CTEs and window functions) |
| Thu | Churn-signal model with out-of-time validation |
| Fri | Dashboard |
| Sat | £ impact sizing and recommendations |
| Sun | Final write-up, interview Q&A, fresh-clone check |

## Reproduce

```bash
pip install -r requirements.txt
bash run_all.sh
```
