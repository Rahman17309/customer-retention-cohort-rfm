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
