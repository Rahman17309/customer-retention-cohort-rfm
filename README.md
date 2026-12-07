# Customer Retention: Cohorts, RFM Segmentation and Churn Signals

How well does a UK online gift-ware wholesaler keep its customers, which customers are worth fighting
for, and which behaviours warn that a customer is about to go quiet? Built on **two years of real
transactions** (UCI Online Retail II, Dec 2009 – Dec 2011) with Python, DuckDB SQL and executed notebooks.

> Status: **in progress** (week 3 of my weekly portfolio plan, 7–13 Dec 2026). Day 1: problem, data
> download, data-quality pipeline and data dictionary.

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
