# Data dictionary

Source: **Online Retail II** (Chen, D. 2019, UCI Machine Learning Repository, CC BY 4.0,
https://doi.org/10.24432/C5CG6D). Every invoice line of a UK-based, registered, non-store online retailer
of all-occasion gift-ware between **1 Dec 2009 and 9 Dec 2011**. Many customers are wholesalers. Money is
in **pounds sterling (GBP, £)**, excluding VAT as far as the source states. Timestamps are UK local time to
the minute.

`src/download_data.py` fetches the CSV export (pinned commit, SHA-256 checked). `src/clean.py` turns it into
the Parquet tables below in `data/clean/`. Rule IDs (R01…) refer to `data/clean/dq_log.csv`.

## Raw file — `online_retail_II.csv`, 1,067,371 rows, one per invoice line

| Column | Meaning | Traps found |
|---|---|---|
| Invoice | 6-digit invoice number. Prefix `C` = cancellation / credit note, `A` = bad-debt adjustment | `A` rows are accounting entries, not sales (R04) |
| StockCode | 5-digit product code, sometimes with a letter suffix | Lower-case variants (R05); non-product codes such as POST, DOT, M, D, BANK CHARGES, AMAZONFEE (R10–R12); test codes (R06) |
| Description | Product name | 4,382 blanks, trailing spaces, 601 codes with several names (R14–R15) |
| Quantity | Units on the line | Negative on cancellations, and on normal invoices for stock write-offs (R07) |
| InvoiceDate | Invoice date and time | An invoice can straddle a minute (R16) |
| Price | Unit price, £ | Zero on write-offs and samples; negative only on bad-debt rows |
| Customer ID | 5-digit customer number | Blank on 22.77% of lines (guest / unregistered, R19); exported as a float ("13085.0") |
| Country | Customer's country | Codes such as EIRE, RSA, USA (R17); "Unspecified", "European Community" (R18) |

The UCI workbook has two sheets, 2009-2010 and 2010-2011, and **both contain 1–9 Dec 2010**: every line in
those nine days appears twice in the export (R02).

## How the clean tables join

```
customers (customer_id) 1──* orders (invoice) 1──* lines (invoice)
                                     ▲
lines.matched_invoice ───────────────┘   (a cancellation line points at the purchase it reverses)
quarantine: removed raw rows, same columns as the raw file + reason
```

**Grain traps:** `lines` holds both purchase and cancellation lines; a cancellation has its own `C` invoice
number, so returns must be matched back to purchases (R21) before an invoice can be called an order.
`orders` contains every purchase invoice from a known customer, but only rows with
`counts_as_order = True` are orders for retention purposes.

## lines — 1,027,070 rows, one per kept invoice line

| Column | Type | Meaning |
|---|---|---|
| raw_row | int | Row number in the raw file (0-based), to trace any line back |
| invoice | str | Invoice number (`C…` for cancellations) |
| stock_code | str | Product code, upper-cased |
| description | str | Description as exported, trimmed; blanks filled from the code's most common name |
| product_name | str | One name per stock code: its most common description |
| quantity | int | Units (negative on cancellations) |
| invoice_ts | datetime | Invoice time; the invoice's first timestamp |
| unit_price | float | £ per unit |
| line_value | float | quantity × unit_price, £ (negative on cancellations) |
| customer_id | str | 5-digit customer ID; null for guests |
| country | str | Country as exported, codes renamed (EIRE → Ireland, RSA → South Africa, USA → United States) |
| is_cancellation | bool | Invoice starts with `C` |
| line_type | str | product, shipping (POST, DOT, C2), fee_or_adjustment (M, D, S, BANK CHARGES, AMAZONFEE, CRUK, ADJUST…), gift_voucher |
| flag_zero_price | bool | Unit price is 0 on a customer line (samples, replacements) |
| is_guest | bool | No customer ID |
| month | datetime | First day of the invoice month |
| in_window | bool | Invoice in the complete months Dec 2009 – Nov 2011 (1–9 Dec 2011 is False) |
| matched_invoice | str | For a customer's product cancellation: the latest earlier purchase invoice of the same customer and stock code |
| flag_return_unmatched | bool | Customer product cancellation with no earlier purchase in the data (bought before Dec 2009) |

## orders — 36,963 rows, one per purchase invoice from a known customer

| Column | Type | Meaning |
|---|---|---|
| invoice | str | Invoice number (key) |
| customer_id | str | → `customers` |
| n_customer_ids | int | Distinct customer IDs on the invoice (validated = 1) |
| invoice_ts | datetime | Invoice time |
| country | str | Country on the invoice |
| gross_value | float | £ of product lines |
| n_lines, n_products, units | int | Product lines, distinct products and units on the invoice |
| shipping_value | float | £ of postage / carriage lines |
| returned_value | float | £ of later product cancellations matched to this invoice (positive) |
| net_value | float | gross_value − returned_value |
| month | datetime | First day of the invoice month |
| in_window | bool | Invoice in Dec 2009 – Nov 2011 |
| is_reversed | bool | Had product value but net_value ≤ 0: cancelled in full (R25) |
| counts_as_order | bool | gross_value > 0 and not reversed: **the definition of an order** used for retention |

## customers — 5,839 rows, one per customer with at least one counted order

| Column | Type | Meaning |
|---|---|---|
| customer_id | str | Key |
| country | str | Country on most of the customer's lines ("Unknown" if only Unspecified / European Community) |
| first_order_ts, last_order_ts | datetime | First and last counted order |
| cohort_month | datetime | Month of the first counted order. **Dec 2009 is left-censored**: those customers may have bought before the data starts |
| first_order_in_window | bool | First order before 1 Dec 2011 |
| n_orders | int | Counted orders |
| gross_value, returned_value, net_value | float | Sums over counted orders, £ |

## quarantine — 40,301 rows removed from the raw file

Same columns as the raw file (renamed as in `lines`) plus `reason`: duplicate (sheet overlap 1–9 Dec 2010,
or a repeated identical line), inventory adjustment (negative quantity on a sales invoice, or zero price with
no customer), test product, accounting adjustment (bad debt). Raw rows = lines + quarantine, checked in
`validation_report.csv`.

## Definitions used all week

| Term | Definition |
|---|---|
| Order | A purchase invoice from a known customer with `counts_as_order = True` |
| Monetary value | Net product revenue: product lines minus returns matched to them. Excludes postage, fees and manual adjustments |
| Cohort | Customers grouped by the month of their first counted order (Jan 2010 onward; Dec 2009 = existing base) |
| Analysis window | 1 Dec 2009 – 30 Nov 2011 (24 complete months). 1–9 Dec 2011 is used only as outcome data |
