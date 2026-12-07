"""Write the analysis notebooks from source cells, so they are diff-able and rebuildable.

Run:  python src/build_notebooks.py [name-filter]   (then python src/run_notebooks.py to execute them)
"""
from __future__ import annotations

import sys
from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
NB = ROOT / "notebooks"

SETUP = '''\
from pathlib import Path
import duckdb
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import pandas as pd

ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
CLEAN, RAW, IMG = ROOT / "data/clean", ROOT / "data/raw", ROOT / "images"
IMG.mkdir(exist_ok=True)
pd.set_option("display.width", 160, "display.max_colwidth", 80)
plt.rcParams.update({"figure.dpi": 110, "savefig.dpi": 150, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.alpha": .25,
                     "font.size": 10, "svg.hashsalt": "retention"})
INK, ACCENT, MUTED, BAD = "#1f2937", "#1d4ed8", "#9ca3af", "#dc2626"
con = duckdb.connect()
for t in ["lines", "orders", "customers", "quarantine"]:
    con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet('{(CLEAN / t).as_posix()}.parquet')")
'''

NB01 = [
    ("md", """\
# 01 · Data quality: raw invoice lines → customers you can measure retention on

**Question for this notebook:** can the raw Online Retail II export be trusted for cohort, RFM and churn
analysis, and what exactly had to change to make it trustworthy?

Retention metrics are fragile. A duplicated invoice inflates frequency, a purchase that was cancelled the
same day looks like a loyal customer, and a missing customer ID silently drops a buyer from every cohort.
The cleaning lives in `src/clean.py` (one place, re-runnable). This notebook reads its outputs (rule log,
quarantine, validation report) and re-checks the important counts independently with DuckDB SQL."""),
    ("code", SETUP),
    ("md", "## 1. What arrived: the raw export"),
    ("code", '''\
raw = pd.read_csv(RAW / "online_retail_II.csv", dtype=str, keep_default_na=False, na_values=[""])
profile = pd.DataFrame({"non_null": raw.notna().sum(), "null": raw.isna().sum(),
                        "null_%": (raw.isna().mean() * 100).round(2), "distinct": raw.nunique()})
print(f"{len(raw):,} rows x {raw.shape[1]} columns | {raw['Invoice'].nunique():,} invoices | "
      f"{raw['Customer ID'].nunique():,} customer IDs | {raw['InvoiceDate'].min()} to {raw['InvoiceDate'].max()}")
print(f"exact duplicate rows: {raw.duplicated().sum():,}")
profile'''),
    ("md", """\
## 2. The biggest trap: the two workbook sheets overlap

UCI publishes the data as an Excel workbook with one sheet for 2009-2010 and one for 2010-2011. Counting
exact duplicate lines per day shows where they come from."""),
    ("code", '''\
dups = con.sql("""
WITH r AS (
    SELECT CAST(strptime(InvoiceDate, '%Y-%m-%d %H:%M:%S') AS DATE) AS day,
           COUNT(*) OVER (PARTITION BY Invoice, StockCode, Description, Quantity, InvoiceDate,
                                       Price, "Customer ID", Country) AS copies
    FROM raw
)
SELECT day, COUNT(*) AS line_rows, COUNT(*) FILTER (WHERE copies > 1) AS rows_in_duplicate_groups,
       ROUND(100.0 * COUNT(*) FILTER (WHERE copies > 1) / COUNT(*), 1) AS dup_pct
FROM r GROUP BY day ORDER BY day
""").df()
dups["day"] = pd.to_datetime(dups["day"])
win = dups[dups["day"].between("2010-11-22", "2010-12-22")]
print(win.to_string(index=False))'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(9, 3.4))
d = dups[dups["day"].between("2010-10-01", "2011-01-31")]
ax.bar(d["day"], d["dup_pct"], width=0.8,
       color=[BAD if pd.Timestamp("2010-12-01") <= x < pd.Timestamp("2010-12-10") else MUTED for x in d["day"]])
ax.set_ylabel("% of the day's lines that are duplicated")
ax.set_title("Every line on 1-9 Dec 2010 appears twice: the two workbook sheets overlap", loc="left")
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
fig.tight_layout(); fig.savefig(IMG / "01_sheet_overlap_duplicates.png"); plt.show()'''),
    ("md", "## 3. The cleaning rules that fired (from `dq_log.csv`)"),
    ("code", '''\
dq = pd.read_csv(CLEAN / "dq_log.csv")
dq'''),
    ("code", '''\
q = con.sql("""
SELECT reason, COUNT(*) AS rows, ROUND(SUM(quantity * unit_price), 2) AS gbp
FROM quarantine GROUP BY reason ORDER BY rows DESC
""").df()
print(f"quarantined rows: {q['rows'].sum():,} of {len(raw):,} ({q['rows'].sum() / len(raw):.2%})")
q'''),
    ("md", """\
## 4. From raw line value to customer revenue: a bridge

Every £ in the raw file is accounted for. The bridge walks from the raw sum of quantity × price to the
net product revenue of identified customers, which is the money retention analysis can use."""),
    ("code", '''\
raw_val = (raw["Quantity"].astype(int) * raw["Price"].astype(float)).sum()
b = con.sql("""
WITH q AS (SELECT reason, SUM(quantity * unit_price) AS v FROM quarantine GROUP BY reason),
l AS (
    SELECT
        SUM(line_value) FILTER (WHERE line_type <> 'product')                            AS non_product,
        SUM(line_value) FILTER (WHERE line_type = 'product' AND is_guest)                AS guest_product,
        SUM(line_value) FILTER (WHERE line_type = 'product' AND NOT is_guest AND NOT is_cancellation) AS known_gross,
        SUM(line_value) FILTER (WHERE line_type = 'product' AND NOT is_guest AND is_cancellation
                                  AND matched_invoice IS NOT NULL)                        AS matched_returns,
        SUM(line_value) FILTER (WHERE line_type = 'product' AND NOT is_guest AND flag_return_unmatched) AS unmatched_returns
    FROM lines
),
o AS (SELECT SUM(net_value) FILTER (WHERE counts_as_order) AS counted_net,
             SUM(net_value) FILTER (WHERE NOT counts_as_order) AS not_counted_net FROM orders)
SELECT
    (SELECT SUM(v) FILTER (WHERE reason LIKE 'duplicate%') FROM q)       AS duplicates,
    (SELECT SUM(v) FILTER (WHERE reason NOT LIKE 'duplicate%') FROM q)   AS adjustments_and_tests,
    non_product, guest_product, unmatched_returns, known_gross, matched_returns, counted_net, not_counted_net
FROM l, o
""").df().iloc[0]
steps = pd.Series({
    "Raw line value": raw_val,
    "duplicate lines": -b.duplicates,
    "bad-debt adjustments, write-offs, tests": -b.adjustments_and_tests,
    "postage, fees, manual lines": -b.non_product,
    "guest (no customer ID) products": -b.guest_product,
    "returns of items bought before Dec 2009": -b.unmatched_returns,
    "invoices with net value ≤ 0": -b.not_counted_net,
})
end = steps.sum()
print(steps.round(0).map("{:,.0f}".format).to_string())
print(f"= net product revenue of identified customers: £{end:,.0f}")
print(f"check vs customers table: £{con.sql('SELECT SUM(net_value) AS v FROM customers').df().v[0]:,.0f}")
print(f"\\nof which gross sales £{b.known_gross:,.0f} less returns matched to their purchase £{-b.matched_returns:,.0f} "
      f"({-b.matched_returns / b.known_gross:.1%} of gross)")'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(9, 4.4))
labels = list(steps.index) + ["= Customer net revenue"]
cum = steps.cumsum()
starts = [0] + list(cum.iloc[:-1])
for i, (lab, v) in enumerate(steps.items()):
    left = 0 if i == 0 else min(starts[i], starts[i] + v)
    width = v if i == 0 else abs(v)
    ax.barh(i, width, left=left, color=INK if i == 0 else (BAD if v < 0 else ACCENT), height=0.6)
    ax.text(left + width + 1.5e5, i, f"£{v / 1e6:.2f}m" if i == 0 else f"{v / 1e6:+.2f}m",
            va="center", fontsize=8.5)
ax.barh(len(steps), end, color=ACCENT, height=0.6)
ax.text(end + 1.5e5, len(steps), f"£{end / 1e6:.2f}m", va="center", fontsize=8.5, weight="bold")
ax.set_yticks(range(len(labels)), labels)
ax.invert_yaxis(); ax.set_xlim(0, 22e6); ax.grid(axis="y", visible=False)
ax.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"£{v / 1e6:.0f}m"))
ax.set_xticks(range(0, 22_000_001, 4_000_000))
ax.set_title("Guest checkouts are the biggest gap to measurable customer revenue", loc="left")
fig.tight_layout(); fig.savefig(IMG / "02_revenue_bridge.png"); plt.show()'''),
    ("md", """\
## 5. Who is missing: guest lines by month

Lines without a customer ID cannot be put into a cohort. If their share changed over time, cohort
comparisons would be biased, so check the trend before trusting them."""),
    ("code", '''\
g = con.sql("""
SELECT month,
       ROUND(100.0 * SUM(line_value) FILTER (WHERE is_guest) / SUM(line_value), 1) AS guest_value_pct,
       ROUND(100.0 * COUNT(DISTINCT invoice) FILTER (WHERE is_guest) / COUNT(DISTINCT invoice), 1) AS guest_invoice_pct
FROM lines
WHERE in_window AND line_type = 'product' AND NOT is_cancellation
GROUP BY month ORDER BY month
""").df()
print(g.to_string(index=False))
print(f"\\nguest share of product sales value, Dec 2009-Nov 2010: "
      f"{g[g.month < '2010-12-01'].guest_value_pct.mean():.1f}% | Dec 2010-Nov 2011: {g[g.month >= '2010-12-01'].guest_value_pct.mean():.1f}% (mean of months)")'''),
    ("md", """\
## 6. Independent re-checks in SQL

Re-derive the key counts from the clean tables, rather than trusting the pipeline's own log."""),
    ("code", '''\
con.sql("""
SELECT
    (SELECT COUNT(*) FROM lines)                                                   AS kept_lines,
    (SELECT COUNT(*) FROM quarantine)                                              AS quarantined_lines,
    (SELECT COUNT(*) FROM lines) + (SELECT COUNT(*) FROM quarantine)               AS total_vs_raw,
    (SELECT COUNT(*) FROM orders)                                                  AS purchase_invoices,
    (SELECT COUNT(*) FROM orders WHERE counts_as_order)                            AS counted_orders,
    (SELECT COUNT(*) FROM orders WHERE is_reversed)                                AS fully_reversed,
    (SELECT COUNT(*) FROM customers)                                               AS customers,
    (SELECT COUNT(*) FROM customers WHERE first_order_in_window)                   AS customers_in_window,
    (SELECT COUNT(*) FROM customers WHERE n_orders = 1)                            AS one_order_customers
""").df().T.rename(columns={0: "value"})'''),
    ("code", '''\
# The largest reversed invoices: a buy-then-cancel would otherwise count as an order and a customer.
con.sql("""
SELECT o.invoice, o.customer_id, o.invoice_ts, o.gross_value, o.returned_value, o.net_value,
       ANY_VALUE(l.product_name) AS product, SUM(l.quantity) AS units
FROM orders o JOIN lines l USING (invoice)
WHERE o.is_reversed
GROUP BY ALL ORDER BY o.gross_value DESC LIMIT 5
""").df()'''),
    ("md", """\
## 7. The analysis window and the monthly customer base

Monthly active customers split into first-time and returning, with window functions for the month-on-month
change and the running count of customers acquired. Only complete months (Dec 2009 – Nov 2011) are used
for trends; 1–9 Dec 2011 is kept as outcome data only."""),
    ("code", '''\
m = con.sql("""
WITH monthly AS (
    SELECT o.month,
           COUNT(DISTINCT o.customer_id)                                              AS active,
           COUNT(DISTINCT o.customer_id) FILTER (WHERE c.cohort_month = o.month)     AS new,
           COUNT(*)                                                                   AS orders,
           SUM(o.net_value)                                                           AS net_value
    FROM orders o JOIN customers c USING (customer_id)
    WHERE o.counts_as_order
    GROUP BY o.month
)
SELECT month, active, new, active - new AS returning,
       ROUND(100.0 * (active - new) / active, 1)                                     AS returning_pct,
       orders, ROUND(net_value) AS net_value,
       ROUND(100.0 * (active / LAG(active) OVER (ORDER BY month) - 1), 1)            AS active_mom_pct,
       SUM(new) OVER (ORDER BY month ROWS UNBOUNDED PRECEDING)                       AS cumulative_customers
FROM monthly ORDER BY month
""").df()
m["month"] = pd.to_datetime(m["month"])
print(m.to_string(index=False))'''),
    ("code", '''\
mw = m[m["month"] < "2011-12-01"]
fig, ax = plt.subplots(figsize=(9.5, 3.8))
ax.bar(mw["month"], mw["returning"], width=25, color=ACCENT, label="returning")
ax.bar(mw["month"], mw["new"], width=25, bottom=mw["returning"], color=MUTED, label="first order")
ax.text(mw["month"].iloc[0], mw["active"].iloc[0] + 40, "Dec 2009: everyone\\nlooks new", fontsize=8)
ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(0.18, 1))
ax.set_ylabel("active customers")
ax.set_title("Active customers per month: the base is mostly returning buyers, peaking each Nov", loc="left")
fig.tight_layout(); fig.savefig(IMG / "03_monthly_active_customers.png"); plt.show()'''),
    ("md", "## 8. Validation report"),
    ("code", '''\
v = pd.read_csv(CLEAN / "validation_report.csv")
print(f"{v['passed'].sum()} of {len(v)} checks passed")
v'''),
    ("md", """\
## What this means for the rest of the week

- **The sheet overlap would have faked loyalty.** 22,844 lines (£378,710) on 1–9 Dec 2010 exist twice because
  both workbook sheets contain those days. Left in, every customer who bought that week would show an extra
  order in the busiest retention month of the year. Another 11,491 exact repeats elsewhere (£53,007) are removed
  the same way, first copy kept.
- **Buy-then-cancel is not a customer.** 275 purchase invoices are fully reversed by later cancellations,
  including an 80,995-unit order worth £168,470 cancelled the same day. They do not count as orders, so they
  cannot create a cohort member or a "frequent" customer. Returns matched to their purchase are 4.0% of gross.
- **Guests are the blind spot.** 22.77% of raw lines carry no customer ID; £2.57m of product sales cannot be put
  into any cohort. Their share of monthly sales jumps in November (19.1% in 2010, 21.7% in 2011), so cohort
  sizes understate peak-season acquisition. Retention rates are measured on registered customers only and the
  write-up will say so.
- **Dec 2009 is not a cohort.** The export starts on 1 Dec 2009, so the 951 customers active that month look
  new only because their earlier history is missing (left-censoring). Cohort comparisons start with Jan 2010;
  Dec 2009 is treated as the pre-existing base.
- **Measurable base:** 5,839 customers with at least one counted order (5,812 first seen in the complete-month
  window), 36,319 counted orders and £16.40m of net product revenue, which ties exactly to the line-level bridge.
  1,613 customers ordered only once."""),
]


def build(name: str, cells: list[tuple[str, str]]) -> None:
    nb = nbf.v4.new_notebook()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    for i, (kind, src) in enumerate(cells):
        cell = nbf.v4.new_markdown_cell(src) if kind == "md" else nbf.v4.new_code_cell(src)
        cell["id"] = f"{name[:2]}-{i:02d}"  # stable ids: rebuilds diff cleanly
        nb.cells.append(cell)
    NB.mkdir(exist_ok=True)
    nbf.write(nb, NB / f"{name}.ipynb")
    print("wrote", f"notebooks/{name}.ipynb")


NOTEBOOKS = {"01_data_quality": NB01}

if __name__ == "__main__":
    filt = sys.argv[1] if len(sys.argv) > 1 else ""
    for name, cells in NOTEBOOKS.items():
        if filt in name:
            build(name, cells)
