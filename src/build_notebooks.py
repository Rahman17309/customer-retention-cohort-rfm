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

NB02 = [
    ("md", """\
# 02 · Exploratory analysis: how customers buy, and what the first findings say

**Question for this notebook:** before building cohorts, RFM and a churn model, what does purchase behaviour
actually look like? How often do customers come back, how long do they take, how concentrated is revenue,
how much does Christmas distort the picture, and does anything in a first order hint at a second one?

Everything runs on the clean tables from notebook 01: registered customers, counted orders only (fully
reversed invoices excluded), net product revenue in £. The data ends on 9 Dec 2011 12:50."""),
    ("code", SETUP + '''
import numpy as np
from scipy import stats
from statsmodels.duration.survfunc import SurvfuncRight, survdiff
END = pd.Timestamp("2011-12-09 12:50")'''),
    ("md", """\
## 1. An order is not always a visit: split baskets on the same day

Some customers place several invoices on the same day (a forgotten item, a second delivery address). For
"time between purchases" those are one visit, so gaps are measured between **order-days**: distinct days on
which a customer had at least one counted order."""),
    ("code", '''\
od = con.sql("""
WITH o AS (
    SELECT customer_id, CAST(invoice_ts AS DATE) AS day, COUNT(*) AS invoices, SUM(net_value) AS net_value
    FROM orders WHERE counts_as_order GROUP BY ALL
)
SELECT *, ROW_NUMBER() OVER w AS k,
       date_diff('day', LAG(day) OVER w, day) AS gap_days
FROM o WINDOW w AS (PARTITION BY customer_id ORDER BY day)
""").df()
od["day"] = pd.to_datetime(od["day"])
n_orders = int(od["invoices"].sum())
print(f"{n_orders:,} counted orders on {len(od):,} customer order-days "
      f"({n_orders - len(od):,} orders, {(n_orders - len(od)) / n_orders:.1%}, were a second invoice on the same day)")
print(f"customers: {od.customer_id.nunique():,}")'''),
    ("md", "## 2. How often do customers buy?"),
    ("code", '''\
cust = od.groupby("customer_id").agg(order_days=("k", "max"), net_value=("net_value", "sum"),
                                     first_day=("day", "min"), last_day=("day", "max")).reset_index()
bins, labels = [0, 1, 2, 5, 10, 20, 10_000], ["1", "2", "3-5", "6-10", "11-20", "21+"]
cust["band"] = pd.cut(cust["order_days"], bins, labels=labels)
freq = cust.groupby("band", observed=True).agg(customers=("customer_id", "size"), revenue=("net_value", "sum"))
freq["customers_%"] = (100 * freq.customers / freq.customers.sum()).round(1)
freq["revenue_%"] = (100 * freq.revenue / freq.revenue.sum()).round(1)
freq["revenue_per_customer"] = (freq.revenue / freq.customers).round(0)
print(f"median order-days per customer: {cust.order_days.median():.0f} | one order-day only: "
      f"{(cust.order_days == 1).sum():,} ({(cust.order_days == 1).mean():.1%})")
freq'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(9, 3.6))
x = range(len(freq))
ax.bar([i - .2 for i in x], freq["customers_%"], width=.4, color=MUTED, label="share of customers")
ax.bar([i + .2 for i in x], freq["revenue_%"], width=.4, color=ACCENT, label="share of revenue")
for i, (c, r) in enumerate(zip(freq["customers_%"], freq["revenue_%"])):
    ax.text(i - .2, c + .8, f"{c:.0f}%", ha="center", fontsize=8, color=INK)
    ax.text(i + .2, r + .8, f"{r:.0f}%", ha="center", fontsize=8, color=ACCENT)
ax.set_xticks(list(x), freq.index.astype(str)); ax.set_xlabel("order-days per customer, Dec 2009 - Dec 2011")
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0)); ax.grid(axis="x", visible=False)
ax.legend(frameon=False)
top = freq.loc[["11-20", "21+"]]
ax.set_title(f"Customers with 11+ order-days are {top['customers_%'].sum():.0f}% of the base and "
             f"{top['revenue_%'].sum():.0f}% of revenue", loc="left")
fig.tight_layout(); fig.savefig(IMG / "04_order_frequency_vs_revenue.png"); plt.show()'''),
    ("md", """\
## 3. Revenue concentration

A Lorenz curve and Gini coefficient of net revenue per customer. High concentration means a retention budget
should be weighted to a small group, and that losing one large account moves the total."""),
    ("code", '''\
v = cust.loc[cust.net_value > 0, "net_value"].sort_values().to_numpy()
lor = np.concatenate([[0], v.cumsum() / v.sum()])
pop = np.linspace(0, 1, len(lor))
gini = 1 - 2 * np.trapezoid(lor, pop)
desc = np.sort(v)[::-1].cumsum() / v.sum()
share = {p: desc[int(np.ceil(p * len(v))) - 1] for p in [.01, .05, .10, .20, .50]}
print(f"customers with positive net revenue: {len(v):,} | Gini = {gini:.3f}")
for p, s in share.items():
    print(f"top {p:>4.0%} of customers -> {s:.1%} of net revenue")
top10 = cust.nlargest(10, "net_value")
print(f"\\nlargest single customer: £{top10.net_value.iloc[0]:,.0f} ({top10.net_value.iloc[0] / v.sum():.1%} of total); "
      f"top 10 customers: {top10.net_value.sum() / v.sum():.1%}")'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(5.6, 5))
ax.plot(pop, lor, color=ACCENT, lw=2)
ax.plot([0, 1], [0, 1], color=MUTED, ls="--", lw=1)
ax.fill_between(pop, lor, pop, color=ACCENT, alpha=.08)
p80 = 1 - .20
ax.annotate(f"top 20% of customers\\n= {share[.20]:.0%} of revenue", xy=(p80, 1 - share[.20]),
            xytext=(.25, .62), fontsize=9, arrowprops=dict(arrowstyle="->", color=INK, lw=.8))
ax.set_xlabel("customers, smallest to largest"); ax.set_ylabel("cumulative share of net revenue")
ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
ax.set_title(f"Revenue is concentrated: Gini {gini:.2f}", loc="left")
fig.tight_layout(); fig.savefig(IMG / "05_revenue_lorenz.png"); plt.show()'''),
    ("md", """\
## 4. How long until a new customer comes back?

The share of new customers who have placed a second order N days after their first. Customers who joined
late have had less time to return, so a plain "% who reordered" would be biased downward for recent cohorts.
A **Kaplan-Meier** estimate handles that: each customer counts only for as long as they were observed
(right-censored at 9 Dec 2011). Cohorts start in Jan 2010; Dec 2009 is left-censored (notebook 01)."""),
    ("code", '''\
first = od[od.k == 1][["customer_id", "day"]].rename(columns={"day": "first_day"})
second = od[od.k == 2][["customer_id", "day"]].rename(columns={"day": "second_day"})
t2 = first.merge(second, on="customer_id", how="left")
t2 = t2[(t2.first_day >= "2010-01-01") & (t2.first_day < "2011-12-01")].copy()
t2["event"] = t2.second_day.notna().astype(int)
t2["time"] = np.where(t2.event == 1, (t2.second_day - t2.first_day).dt.days,
                      (END.normalize() - t2.first_day).dt.days)
km = SurvfuncRight(t2["time"], t2["event"])
def reorder_by(d, sf=km):
    return 1 - sf.surv_prob[np.searchsorted(sf.surv_times, d, side="right") - 1]
print(f"new customers Jan 2010 - Nov 2011: {len(t2):,} | observed second order: {t2.event.sum():,}")
print(pd.Series({f"within {d} days": f"{reorder_by(d):.1%}" for d in [30, 90, 180, 365, 540]}).to_string())
print(f"median days to second order (KM): {km.quantile(.5):.0f}" if reorder_by(700) >= .5 else
      "fewer than half of new customers reorder within the observed window")'''),
    ("md", """\
Does the month a customer joins matter? Compare customers whose first order was in the Christmas build-up
(Sep–Nov) with everyone else, with a log-rank test on the full time-to-second-order curves."""),
    ("code", '''\
t2["joined"] = np.where(t2.first_day.dt.month.isin([9, 10, 11]), "Sep-Nov", "other months")
curves = {g: SurvfuncRight(d["time"], d["event"]) for g, d in t2.groupby("joined")}
chi2, p = survdiff(t2["time"], t2["event"], t2["joined"])
tab = pd.DataFrame({g: {"customers": int((t2.joined == g).sum()),
                        **{f"reorder by {d}d": f"{reorder_by(d, sf):.1%}" for d in [90, 180, 365]}}
                    for g, sf in curves.items()}).T
print(tab.to_string())
print(f"\\nlog-rank test: chi2 = {chi2:.1f}, p = {p:.2g}")'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(9, 3.9))
for g, col, xy in [("other months", ACCENT, (150, .81)), ("Sep-Nov", BAD, (300, .45))]:
    sf = curves[g]
    ax.step(sf.surv_times, 1 - sf.surv_prob, where="post", color=col, lw=2)
    ax.text(*xy, f"joined {g}: {reorder_by(365, sf):.0%} by day 365", color=col, va="center", fontsize=9)
for d in [90, 365]:
    ax.axvline(d, color=MUTED, lw=.8, ls=":")
ax.set_xlim(0, 720); ax.set_ylim(0, .88)
ax.set_xlabel("days since first order"); ax.set_ylabel("share with a second order (Kaplan-Meier)")
ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
ax.set_title("Sep-Nov first-timers keep pace for 90 days, then stall until the next Christmas", loc="left")
fig.tight_layout(); fig.savefig(IMG / "06_time_to_second_order.png"); plt.show()'''),
    ("md", """\
## 5. Every customer has their own rhythm

A churn rule like "no order for 90 days" treats a weekly buyer and a twice-a-year buyer the same. For
customers with at least 4 order-days, compare their own median gap between visits."""),
    ("code", '''\
gaps = od.dropna(subset=["gap_days"])
rhythm = gaps.groupby("customer_id").agg(median_gap=("gap_days", "median"), gaps=("gap_days", "size"))
rhythm = rhythm[rhythm.gaps >= 3]
q = rhythm.median_gap.quantile([.1, .25, .5, .75, .9])
print(f"customers with 4+ order-days: {len(rhythm):,}")
print("their own median gap between order-days (days):")
print(q.round(0).to_string())
for d in [30, 90]:
    print(f"customers whose usual gap is under {d} days: {(rhythm.median_gap < d).mean():.1%}")'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(9, 3.6))
ax.hist(rhythm.median_gap.clip(upper=300), bins=np.arange(0, 305, 10), color=ACCENT, alpha=.85)
ax.axvline(90, color=BAD, lw=1.2)
ax.text(93, ax.get_ylim()[1] * .9, "a flat 90-day\\nchurn rule", color=BAD, fontsize=9, va="top")
ax.set_xlabel("customer's own median days between order-days (4+ order-days; 300+ shown at 300)")
ax.set_ylabel("customers"); ax.grid(axis="x", visible=False)
ax.set_title(f"Half of regular customers reorder every {q[.5]:.0f} days or less: a flat 90-day rule "
             "spots their lapse late", loc="left", fontsize=9.5)
fig.tight_layout(); fig.savefig(IMG / "07_customer_purchase_rhythm.png"); plt.show()'''),
    ("md", """\
## 6. How much "churn" is just seasonality?

Take every customer with a history at 31 Aug 2011 and flag those who had been silent for 90+ days (no order
since 2 Jun 2011). A naive 90-day rule would call them churned. How many ordered again before the data ends
(Sep – 9 Dec 2011), and does that depend on how Christmas-heavy their past buying was?"""),
    ("code", '''\
cut = pd.Timestamp("2011-09-01")
hist = od[od.day < cut]
h = hist.groupby("customer_id").agg(last_day=("day", "max"), order_days=("k", "size"),
                                    q4_days=("day", lambda d: d.dt.month.isin([9, 10, 11, 12]).sum()))
h["q4_share"] = h.q4_days / h.order_days
back = od[od.day >= cut].groupby("customer_id").size().rename("orders_after")
h = h.join(back).fillna({"orders_after": 0})
h["came_back"] = h.orders_after > 0
silent = h[h.last_day < cut - pd.Timedelta(days=90)].copy()
silent["history"] = pd.cut(silent.q4_share, [-.01, .25, .5, .99, 1.0],
                           labels=["<25% in Sep-Dec", "25-50%", "50-99%", "only Sep-Dec"])
silent["frequency"] = pd.cut(silent.order_days, [0, 1, 3, 10_000], labels=["1 order-day", "2-3", "4+"])
print(f"customers with history before 1 Sep 2011: {len(h):,} | silent 90+ days at that date: {len(silent):,} "
      f"({len(silent) / len(h):.1%})")
print(f"of the silent, ordered again 1 Sep - 9 Dec 2011: {silent.came_back.sum():,} ({silent.came_back.mean():.1%})")
by = silent.groupby("history", observed=True).agg(customers=("came_back", "size"), came_back=("came_back", "sum"))
by["came_back_%"] = (100 * by.came_back / by.customers).round(1)
print(by.to_string())'''),
    ("md", """\
The "only Sep-Dec" group looks no better than the rest, but it is mostly one-time buyers, and one-time
buyers rarely come back whatever the season. Holding purchase frequency fixed changes the picture:"""),
    ("code", '''\
two_way = silent.pivot_table(index="history", columns="frequency", values="came_back",
                             aggfunc=["mean", "size"], observed=True)
print((100 * two_way["mean"]).round(1).to_string()); print(); print(two_way["size"].to_string())
import statsmodels.formula.api as smf
lg = smf.logit("came_back ~ q4_share + np.log(order_days)", data=silent.assign(came_back=silent.came_back.astype(int))).fit(disp=0)
ci = np.exp(lg.conf_int())
print(f"\\nlogit, odds ratio per +10 points of Sep-Dec share (holding frequency): {np.exp(lg.params.q4_share / 10):.3f} "
      f"(95% CI {ci.loc['q4_share', 0] ** .1:.3f}-{ci.loc['q4_share', 1] ** .1:.3f}), p = {lg.pvalues.q4_share:.2g}")
print(f"odds ratio per doubling of past order-days: {np.exp(lg.params['np.log(order_days)'] * np.log(2)):.2f}, "
      f"p = {lg.pvalues['np.log(order_days)']:.2g}")'''),
    ("code", '''\
rate = 100 * two_way["mean"]
fig, ax = plt.subplots(figsize=(9, 3.8))
for f, col in zip(rate.columns, [MUTED, "#6b7280", ACCENT]):
    r = rate[f].dropna()
    xs = [list(rate.index).index(i) for i in r.index]
    ax.plot(xs, r.values, marker="o", color=col, lw=2, ls="-" if len(r) == len(rate) else ":")
    ax.text(xs[-1] + .08, r.values[-1], f"{f}", color=col, va="center", fontsize=9)
ax.set_xticks(range(len(rate)), rate.index.astype(str)); ax.set_xlim(-.3, len(rate) - .3)
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.set_xlabel("share of the customer's past order-days in Sep-Dec")
ax.set_ylabel("ordered again, 1 Sep - 9 Dec 2011")
ax.set_title("Silent for 90+ days on 1 Sep 2011: at every frequency, Christmas-leaning buyers came back more",
             loc="left", fontsize=9.5)
fig.tight_layout(); fig.savefig(IMG / "08_seasonal_comeback.png"); plt.show()'''),
    ("md", """\
## 7. Does the first order hint at a second?

For customers who joined Jan – 8 Dec 2010 (so every one has at least 365 days of follow-up), compare
first-order value, basket breadth and country between those who reordered within 365 days and those who
did not. Mann-Whitney U for the skewed £ values, chi-square for proportions."""),
    ("code", '''\
fo = con.sql("""
WITH first_inv AS (
    SELECT customer_id, CAST(invoice_ts AS DATE) AS day, SUM(net_value) AS first_value,
           SUM(n_products) AS first_products, ANY_VALUE(country) AS country,
           MAX(CASE WHEN returned_value > 0 THEN 1 ELSE 0 END) AS first_had_return
    FROM orders o
    WHERE counts_as_order AND CAST(invoice_ts AS DATE) =
          (SELECT CAST(MIN(invoice_ts) AS DATE) FROM orders x WHERE x.customer_id = o.customer_id AND x.counts_as_order)
    GROUP BY ALL
)
SELECT * FROM first_inv
""").df()
fo["day"] = pd.to_datetime(fo["day"])
fo = fo.merge(t2[["customer_id", "second_day"]], on="customer_id", how="left")
fo = fo[(fo.day >= "2010-01-01") & (fo.day <= "2010-12-08")].copy()
fo["reorder_365"] = (fo.second_day - fo.day).dt.days.le(365)
fo["uk"] = fo.country.eq("United Kingdom")
print(f"customers: {len(fo):,} | reordered within 365 days: {fo.reorder_365.mean():.1%}")
grp = fo.groupby("reorder_365").agg(customers=("customer_id", "size"), median_first_value=("first_value", "median"),
                                    median_first_products=("first_products", "median"))
print(grp.round(1).to_string())
for col in ["first_value", "first_products"]:
    u, p = stats.mannwhitneyu(fo.loc[fo.reorder_365, col], fo.loc[~fo.reorder_365, col])
    auc = u / (fo.reorder_365.sum() * (~fo.reorder_365).sum())
    print(f"{col}: Mann-Whitney p = {p:.2g}, AUC (prob. a reorderer's value is higher) = {auc:.3f}")'''),
    ("code", '''\
fo["value_quintile"] = pd.qcut(fo.first_value, 5, labels=["Q1 lowest", "Q2", "Q3", "Q4", "Q5 highest"])
qv = fo.groupby("value_quintile", observed=True).agg(customers=("customer_id", "size"),
                                                     min_value=("first_value", "min"), max_value=("first_value", "max"),
                                                     reorder_pct=("reorder_365", "mean"))
qv["reorder_pct"] = (100 * qv.reorder_pct).round(1)
print(qv.round({"min_value": 0, "max_value": 0}).to_string())
for name, col in [("UK vs abroad", "uk"), ("first order had a later return", "first_had_return")]:
    ct = pd.crosstab(fo[col], fo.reorder_365)
    chi2, p, _, _ = stats.chi2_contingency(ct)
    rates = (100 * fo.groupby(col).reorder_365.mean()).round(1).to_dict()
    print(f"{name}: reorder % {rates} | n = {fo[col].value_counts().to_dict()} | chi2 = {chi2:.1f}, p = {p:.2g}")'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(9, 3.5))
ax.bar(qv.index.astype(str), qv.reorder_pct, color=[MUTED] * 4 + [ACCENT], width=.6)
for i, (r, lo, hi) in enumerate(zip(qv.reorder_pct, qv.min_value, qv.max_value)):
    ax.text(i, r + 1, f"{r:.0f}%", ha="center", fontsize=9, weight="bold")
    ax.text(i, 3, f"£{lo:,.0f}-{hi:,.0f}", ha="center", fontsize=7.5, color="white")
ax.axhline(100 * fo.reorder_365.mean(), color=INK, lw=.8, ls="--")
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0)); ax.grid(axis="x", visible=False)
ax.set_ylabel("reordered within 365 days"); ax.set_xlabel("first-order value quintile (customers who joined in 2010)")
ax.set_title("Bigger first orders come back more often, but the signal is modest", loc="left")
fig.tight_layout(); fig.savefig(IMG / "09_first_order_value_vs_reorder.png"); plt.show()'''),
    ("md", "## 8. First findings (numbers from the cells above)"),
    ("code", '''\
findings = pd.Series({
    "customers / order-days": f"{len(cust):,} / {len(od):,}",
    "one order-day only": f"{(cust.order_days == 1).mean():.1%}",
    "Gini of net revenue": f"{gini:.3f}",
    "top 10% / top 20% of customers, share of revenue": f"{share[.10]:.1%} / {share[.20]:.1%}",
    "new customers with a 2nd order by day 90 / 365 (KM)": f"{reorder_by(90):.1%} / {reorder_by(365):.1%}",
    "Sep-Nov joiners vs others, by day 365": f"{reorder_by(365, curves['Sep-Nov']):.1%} vs {reorder_by(365, curves['other months']):.1%}",
    "median of customers' own gap (4+ order-days)": f"{q[.5]:.0f} days",
    "silent 90+ days at 1 Sep 2011 who came back by 9 Dec": f"{silent.came_back.mean():.1%}",
    "reorder within 365d, first-order value Q1 vs Q5": f"{qv.reorder_pct.iloc[0]:.1f}% vs {qv.reorder_pct.iloc[-1]:.1f}%",
})
findings.to_frame("value")'''),
    ("md", """\
## What this means for the rest of the week

- **Retention is the business.** 28.5% of customers bought on one day only and bring 3.8% of net revenue; the
  12.8% with 11+ order-days bring 62.3%. Revenue is concentrated (Gini 0.736; top 10% of customers = 63.2%),
  so the RFM segments on Wednesday must separate the few accounts that carry the business from the long tail.
- **Count visits, not invoices.** 9.9% of counted orders were a second invoice on the same day. Gaps and
  frequency from here on use order-days.
- **The second order is the hurdle.** Among new customers (Jan 2010 onward, Kaplan-Meier with censoring),
  42.0% have reordered by day 90, 70.5% by day 365; the median wait is 126 days. A welcome / second-order
  programme is the first lever to size on Saturday.
- **Christmas joiners need a different clock.** Customers whose first order fell in Sep-Nov reorder as fast
  for 90 days (41.8% vs 41.7%) and then stall: 61.2% by day 365 against 73.2% for other months (log-rank
  p = 0.00044). Many of them are next-Christmas buyers, not lost customers.
- **A flat 90-day churn rule is wrong for most customers.** Regular customers' own median gap is 50 days
  (77.4% under 90 days), and of customers silent for 90+ days on 1 Sep 2011, 29.7% ordered again before
  9 Dec. Holding frequency fixed, each +10 points of Christmas share in past buying raises the odds of coming
  back by 6.5% (logit, p = 3.2e-09). Thursday's churn model will use gap relative to the customer's own rhythm
  and seasonality as features, not one fixed threshold.
- **First orders carry a modest signal.** Reorder within 365 days rises from 57.7% (lowest first-order value
  quintile) to 78.6% (highest), but on its own value separates reorderers only weakly (AUC 0.602). Country
  (UK vs abroad) shows no significant difference (p = 0.29). First orders with a later return reorder *more*
  (79.8% vs 67.5%), most likely because a return is itself a sign of an engaged account, so returns will be
  treated carefully as a churn feature."""),
]

NB03 = [
    ("md", """\
# 03 · SQL deep-dive: cohorts, revenue retention, RFM segments and rhythm-relative lapse

**Question for this notebook:** answer the Head of CRM's retention and segment questions in SQL that a BI
team could schedule: how each monthly cohort holds up, how much revenue a new customer brings over time,
who the customers are today (RFM), whether those segments predict what happens next, and how far each
regular customer is past their own usual gap.

The queries live in [`sql/`](../sql) as plain DuckDB files (CTEs and window functions, parameterised by
snapshot date). This notebook runs them, checks that every result ties back to the clean tables, and charts
the answers. Order-days (distinct days with a counted order) are the unit of a visit, as in notebook 02."""),
    ("code", SETUP + """
import numpy as np
from scipy import stats
from IPython.display import Markdown, display
SQL = ROOT / "sql"
def sql_text(name):
    return (SQL / name).read_text()
def show(name):
    display(Markdown(f"`sql/{name}`\\n```sql\\n{sql_text(name)}\\n```"))
def run(name, **params):
    return con.execute(sql_text(name), params).df() if params else con.sql(sql_text(name)).df()
con.execute(sql_text("00_order_days.sql"))
base = con.sql("SELECT COUNT(*) AS order_days, COUNT(DISTINCT customer_id) AS customers, SUM(invoices) AS orders, "
               "SUM(net_value) AS net_value FROM order_days").df().iloc[0]
tie = con.sql("SELECT COUNT(*) AS customers, SUM(n_orders) AS orders, SUM(net_value) AS net_value FROM customers").df().iloc[0]
assert base.customers == tie.customers and base.orders == tie.orders and abs(base.net_value - tie.net_value) < 0.01
print(f"order_days view: {int(base.order_days):,} order-days, {int(base.customers):,} customers, "
      f"{int(base.orders):,} orders, £{base.net_value:,.0f} (ties to the customers table)")"""),
    ("code", 'show("00_order_days.sql")'),
    ("md", """\
## 1. Monthly cohort retention

Customers grouped by the month of their first order (Jan 2010 – Nov 2011; Dec 2009 is left-censored). A cell
is the share of the cohort with an order-day in month *k* after joining. Activity stops at Nov 2011, the last
complete month, so no cell is read from the partial December. `FIRST_VALUE` over the cohort partition gives
the denominator without a self-join."""),
    ("code", 'show("01_cohort_retention.sql")'),
    ("code", """\
coh = run("01_cohort_retention.sql")
coh["cohort_month"] = pd.to_datetime(coh["cohort_month"])
sizes = coh[coh.month_k == 0].set_index("cohort_month").cohort_size
check = con.execute("SELECT COUNT(*) FROM customers WHERE cohort_month BETWEEN '2010-01-01' AND '2011-11-01'").fetchall()[0][0]
assert sizes.sum() == check
grid = coh.pivot(index="cohort_month", columns="month_k", values="retention_pct")
print(f"{len(sizes)} cohorts, {sizes.sum():,} new customers (ties to customers table) | "
      f"cohort size {sizes.min()}-{sizes.max()}")
grid.index = grid.index.strftime("%b %Y")
grid[[1, 2, 3, 6, 9, 11, 12]]"""),
    ("md", """\
Size-weighted average retention by month *k*, using only cohorts observed for that long, and the same for
the first five cohorts of 2010 against the first five of 2011 (Q1: are newer cohorts holding up better?)."""),
    ("code", """\
def weighted(df):
    return (df.active_customers.sum() / df.cohort_size.sum() * 100)
avg = coh[coh.month_k.between(1, 12)].groupby("month_k").apply(weighted, include_groups=False).round(1)
print("all cohorts, size-weighted retention % by month k:")
print(avg.to_string())
early = {"Jan-May 2010": ("2010-01-01", "2010-05-01"), "Jan-May 2011": ("2011-01-01", "2011-05-01")}
cmp = pd.DataFrame({name: coh[coh.cohort_month.between(*rng) & coh.month_k.between(1, 6)]
                    .groupby("month_k").apply(weighted, include_groups=False)
                    for name, rng in early.items()}).round(1)
cmp.loc["mean k=1-6"] = cmp.mean().round(1)
print(); print(cmp.to_string())
# a two-proportion test on "active in month 1-6" customer-months would double count customers; compare customers instead
ever = con.sql(\"\"\"
SELECT cohort_month, customer_id,
       MAX(CASE WHEN date_diff('month', cohort_month, CAST(date_trunc('month', day) AS DATE)) BETWEEN 1 AND 6
                THEN 1 ELSE 0 END) AS active_k1_6
FROM order_days
WHERE (cohort_month BETWEEN '2010-01-01' AND '2010-05-01') OR (cohort_month BETWEEN '2011-01-01' AND '2011-05-01')
GROUP BY ALL\"\"\").df()
ever["year"] = pd.to_datetime(ever.cohort_month).dt.year
ct = pd.crosstab(ever.year, ever.active_k1_6)
chi2, p_year, _, _ = stats.chi2_contingency(ct)
rate_year = (100 * ever.groupby("year").active_k1_6.mean()).round(1)
print(f"\\nordered again in months 1-6: 2010 cohorts {rate_year[2010]}% (n={ct.loc[2010].sum()}), "
      f"2011 cohorts {rate_year[2011]}% (n={ct.loc[2011].sum()}), chi2 = {chi2:.1f}, p = {p_year:.2g}")"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(10, 6.4))
g = grid.drop(columns=0)
im = ax.imshow(g.values, cmap="Blues", vmin=0, vmax=40, aspect="auto")
for i in range(g.shape[0]):
    for j in range(g.shape[1]):
        v = g.values[i, j]
        if not np.isnan(v):
            ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=6.5, color="white" if v > 25 else INK)
ax.set_xticks(range(g.shape[1]), g.columns); ax.set_yticks(range(g.shape[0]),
              [f"{m}  (n={n})" for m, n in zip(g.index, sizes.values)], fontsize=7.5)
ax.set_xlabel("months since first order"); ax.grid(False)
nov = list(g.index).index("Nov 2010")
ax.add_patch(plt.Rectangle((12 - 1 - .5, nov - .5), 1, 1, fill=False, ec=BAD, lw=1.5))
ax.annotate("Nov 2010 joiners come back\\nthe next November", xy=(11.5, nov), xytext=(14.5, nov + 4.5), fontsize=8,
            color=BAD, arrowprops=dict(arrowstyle="->", color=BAD, lw=.8))
fig.colorbar(im, ax=ax, shrink=.6, label="% of cohort active")
ax.set_title(f"Typically {avg[1]:.0f}% of a cohort orders in its second month and {avg[12]:.0f}% in month 12",
             loc="left")
fig.tight_layout(); fig.savefig(IMG / "10_cohort_retention_heatmap.png"); plt.show()"""),
    ("md", """\
**Caveat on the 2010 vs 2011 comparison.** The data starts on 1 Dec 2009, so a customer who last bought in, say,
Oct 2009 and came back in Mar 2010 is counted as a *new* Mar 2010 customer. Those are existing accounts with a
habit of reordering, and they can only appear in the early 2010 cohorts (a 2011 "new" customer must have been
absent for all of 2010 as well). The drop from 65.0% to 53.5% is therefore an upper bound on any real decline;
some or all of it may be this left-censoring, and the data cannot separate the two."""),
    ("md", """\
## 2. Revenue retention: what is a new customer worth over time?

Cumulative net revenue per acquired customer by month since joining, a historical LTV curve. A grid of every
observable (cohort, month) cell is built first with `range()`, so months where a cohort spent nothing count as
zero instead of disappearing, and each cohort contributes only to the months it was observed."""),
    ("code", 'show("02_revenue_retention.sql")'),
    ("code", """\
rr = run("02_revenue_retention.sql")
rr["cohort_month"] = pd.to_datetime(rr["cohort_month"])
total_cohort_rev = rr.revenue.sum()
check = con.execute(\"\"\"SELECT SUM(net_value) FROM order_days
                   WHERE cohort_month BETWEEN '2010-01-01' AND '2011-11-01' AND day < '2011-12-01'\"\"\").fetchall()[0][0]
assert abs(total_cohort_rev - check) < 0.01
ltv = rr.pivot(index="cohort_month", columns="month_k", values="cum_revenue_per_customer")
full12 = rr[(rr.month_k == 12)]
w12 = (full12.cum_revenue_per_customer * full12.cohort_size).sum() / full12.cohort_size.sum()
m0 = rr[rr.month_k == 0]; w0 = (m0.revenue.sum() / m0.cohort_size.sum())
print(f"cohort revenue in the grid: £{total_cohort_rev:,.0f} (ties to order_days)")
print(f"cohorts with 12 months observed: {len(full12)} ({full12.cohort_size.sum():,} customers)")
print(f"net revenue per new customer: month 0 £{w0:,.0f} | by month 12 £{w12:,.0f} "
      f"({w12 / w0:.1f}x the first month)")
print(f"month-12 cumulative per customer, range across cohorts: £{full12.cum_revenue_per_customer.min():,.0f} "
      f"({full12.loc[full12.cum_revenue_per_customer.idxmin(), 'cohort_month']:%b %Y}) to "
      f"£{full12.cum_revenue_per_customer.max():,.0f} ({full12.loc[full12.cum_revenue_per_customer.idxmax(), 'cohort_month']:%b %Y})")
out = ltv[[0, 3, 6, 12]].round(0); out.index = out.index.strftime("%b %Y"); out.head(14)"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(9, 4.2))
for cm, row in ltv.iterrows():
    r = row.dropna()
    if len(r) < 7: continue
    col = ACCENT if cm.year == 2010 and cm.month <= 3 else MUTED
    ax.plot(r.index, r.values, color=col, lw=1.6 if col == ACCENT else 1, alpha=1 if col == ACCENT else .7)
    if col == ACCENT: ax.text(r.index[-1] + .3, r.values[-1], f"{cm:%b %Y}", color=col, fontsize=8, va="center")
ax.yaxis.set_major_formatter(mtick.StrMethodFormatter("£{x:,.0f}"))
ax.set_xlabel("months since first order"); ax.set_ylabel("cumulative net revenue per new customer")
ax.set_title(f"A new customer is worth {w12 / w0:.1f}x their first month by month 12 (early-2010 cohorts lead, partly from left-censoring)",
             loc="left", fontsize=10)
fig.tight_layout(); fig.savefig(IMG / "11_cumulative_revenue_per_customer.png"); plt.show()"""),
    ("md", """\
## 3. RFM segmentation: who the customers are today

Snapshot **1 Dec 2011** (everything before it). Recency = days since the last order-day; Frequency = order-days and
Monetary = net revenue in the 365 days before the snapshot, so segments describe customers now. Scores 1-5 use
`PERCENT_RANK`, which gives tied values the same score (`NTILE` splits ties across buckets at random). F and M are
ranked only among customers active in the look-back, so lapsed customers do not shift the bands. Segments are
named rules on the scores, with "New" (first order in the last 90 days) taking priority."""),
    ("code", 'show("03_rfm.sql")'),
    ("code", """\
SNAP = "2011-12-01"
rfm = run("03_rfm.sql", snapshot=SNAP)
order = ["Champions", "Loyal", "Promising", "New", "Needs attention", "Cannot lose", "At risk", "Hibernating", "Lost"]
assert rfm.customer_id.is_unique and set(rfm.segment) <= set(order)
check = con.execute(f"SELECT COUNT(DISTINCT customer_id) FROM order_days WHERE day < '{SNAP}'").fetchall()[0][0]
assert len(rfm) == check
m12 = con.execute(f"SELECT SUM(net_value) FROM order_days WHERE day >= DATE '{SNAP}' - INTERVAL 365 DAY AND day < '{SNAP}'").fetchall()[0][0]
assert abs(rfm.monetary.sum() - m12) < 0.01
print(f"customers scored at {SNAP}: {len(rfm):,} | 12-month net revenue £{rfm.monetary.sum():,.0f} (ties to order_days)")
bands = pd.concat({k: rfm[rfm.frequency > 0].groupby(k)[c].agg(["min", "max", "size"]) for k, c in
                   [("f", "frequency"), ("m", "monetary")]}, axis=1).round(0)
print("score bands among active customers (F = order-days, M = £ in 12 months):"); print(bands.to_string())
seg = rfm.groupby("segment").agg(customers=("customer_id", "size"), median_recency=("recency_days", "median"),
                                 median_orders_12m=("frequency", "median"), revenue_12m=("monetary", "sum"),
                                 lifetime_revenue=("lifetime_value", "sum")).reindex(order)
seg["customers_%"] = (100 * seg.customers / seg.customers.sum()).round(1)
seg["revenue_12m_%"] = (100 * seg.revenue_12m / seg.revenue_12m.sum()).round(1)
seg.round(0)"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(9, 4.2))
y = np.arange(len(seg))[::-1]
ax.barh(y + .2, seg["customers_%"], height=.4, color=MUTED, label="share of customers")
ax.barh(y - .2, seg["revenue_12m_%"], height=.4, color=ACCENT, label="share of last-12-month revenue")
for yi, c, r in zip(y, seg["customers_%"], seg["revenue_12m_%"]):
    ax.text(c + .6, yi + .2, f"{c:.0f}%", va="center", fontsize=8, color=INK)
    ax.text(r + .6, yi - .2, f"{r:.0f}%", va="center", fontsize=8, color=ACCENT)
ax.set_yticks(y, seg.index); ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.grid(axis="y", visible=False); ax.legend(frameon=False, loc="lower right")
ch = seg.loc["Champions"]
ax.set_title(f"Champions are {ch['customers_%']:.0f}% of customers and {ch['revenue_12m_%']:.0f}% of the last 12 months' revenue",
             loc="left")
fig.tight_layout(); fig.savefig(IMG / "12_rfm_segments.png"); plt.show()"""),
    ("md", """\
## 4. Do the segments predict anything? An out-of-time check

A segmentation is only useful if it ranks what happens next. Re-run the same query at **1 Sep 2011** and follow
each segment through 9 Dec 2011 (99 days, which includes the Christmas peak): share who ordered again and the
revenue they brought."""),
    ("code", """\
VSNAP, HORIZON_END = "2011-09-01", "2011-12-09"
past = run("03_rfm.sql", snapshot=VSNAP)
fut = con.sql(f"SELECT customer_id, SUM(net_value) AS future_value FROM order_days "
              f"WHERE day >= '{VSNAP}' AND day <= '{HORIZON_END}' GROUP BY ALL").df()
past = past.merge(fut, on="customer_id", how="left").fillna({"future_value": 0})
past["came_back"] = past.future_value > 0
val = past.groupby("segment").agg(customers=("customer_id", "size"), came_back_pct=("came_back", "mean"),
                                  future_revenue=("future_value", "sum")).reindex(order)
val["came_back_pct"] = (100 * val.came_back_pct).round(1)
val["future_revenue_%"] = (100 * val.future_revenue / past.future_value.sum()).round(1)
val["revenue_per_customer"] = (val.future_revenue / val.customers).round(0)
new_cust_rev = con.execute(f"SELECT SUM(net_value) FROM order_days WHERE cohort_month >= '{VSNAP}'").fetchall()[0][0]
print(f"customers scored at {VSNAP}: {len(past):,} | came back by {HORIZON_END}: {past.came_back.mean():.1%} | "
      f"their revenue £{past.future_value.sum():,.0f} (customers first seen after the snapshot add £{new_cust_rev:,.0f})")
# Rank power of the RFM score sum on its own
past["rfm_sum"] = past.r + past.f + past.m
u, p_auc = stats.mannwhitneyu(past.loc[past.came_back, "rfm_sum"], past.loc[~past.came_back, "rfm_sum"])
auc_rfm = u / (past.came_back.sum() * (~past.came_back).sum())
print(f"R+F+M score sum as a ranker of 'came back': AUC = {auc_rfm:.3f}")
val"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(9, 4))
v = val.sort_values("came_back_pct")
cols = [ACCENT if s in ("Champions", "Loyal", "Cannot lose") else BAD if s in ("Lost", "Hibernating") else MUTED for s in v.index]
ax.barh(v.index, v.came_back_pct, color=cols)
for i, (r, n) in enumerate(zip(v.came_back_pct, v.customers)):
    ax.text(r + .8, i, f"{r:.0f}%  (n={n:,})", va="center", fontsize=8)
ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0)); ax.grid(axis="y", visible=False)
ax.set_xlabel(f"ordered again {VSNAP} to {HORIZON_END}")
ax.set_title(f"Segments set on 1 Sep 2011 ranked who came back: {val.loc['Champions', 'came_back_pct']:.0f}% of Champions, "
             f"{val.loc['Lost', 'came_back_pct']:.0f}% of Lost", loc="left", fontsize=10)
fig.tight_layout(); fig.savefig(IMG / "13_rfm_forward_validation.png"); plt.show()"""),
    ("md", """\
## 5. Segment migration: where did last year's segments go?

Score customers at 1 Dec 2010 and again at 1 Dec 2011 with the same query, then join the two snapshots. The
transition matrix shows how sticky each segment is, and where the next Champions come from."""),
    ("code", 'show("05_segment_migration.sql")'),
    ("code", """\
con.register("rfm_before", run("03_rfm.sql", snapshot="2010-12-01"))
con.register("rfm_after", rfm)
mig = run("05_segment_migration.sql")
n_before = con.execute("SELECT COUNT(*) FROM rfm_before").fetchall()[0][0]
assert mig.customers.sum() == n_before   # every customer scored in 2010 is scored again in 2011
mat = mig.pivot(index="segment_before", columns="segment_after", values="pct_of_before").reindex(index=order, columns=order).fillna(0)
before_n = mig.groupby("segment_before").customers.sum().reindex(order)
print(f"customers scored at both snapshots: {n_before:,}")
stay = pd.Series({s: mat.loc[s, s] for s in order if s in mat.index and before_n.get(s, 0) > 0})
print("share that stayed in the same segment:"); print(stay.dropna().to_string())
src = mig[mig.segment_after == "Champions"].set_index("segment_before").customers
print(f"\\nChampions at Dec 2011 who were already scored in Dec 2010: {src.sum():,}; their Dec 2010 segment:")
print((100 * src / src.sum()).round(1).sort_values(ascending=False).to_string())
champ_drop = mig[(mig.segment_before == "Champions") & mig.segment_after.isin(["Lost", "Hibernating", "At risk", "Cannot lose"])]
nw = mig[mig.segment_before == "New"].set_index("segment_after").pct_of_before
print(f"\\nDec 2010 New customers a year later: Hibernating {nw.get('Hibernating', 0)}% + Lost {nw.get('Lost', 0)}% = "
      f"{nw.get('Hibernating', 0) + nw.get('Lost', 0):.1f}%")
print(f"\\nDec 2010 Champions that were lapsing a year later (At risk, Cannot lose, Hibernating, Lost): "
      f"{champ_drop.customers.sum()} ({champ_drop.pct_of_before.sum():.1f}%)")
mat.round(1)"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(9, 6))
m = mat.loc[[s for s in order if before_n.get(s, 0) > 0]]
ax.imshow(m.values, cmap="Blues", vmin=0, vmax=70, aspect="auto")
for i in range(m.shape[0]):
    for j in range(m.shape[1]):
        val_ = m.values[i, j]
        if val_ >= .5:
            ax.text(j, i, f"{val_:.0f}", ha="center", va="center", fontsize=8, color="white" if val_ > 40 else INK)
ax.set_xticks(range(len(order)), order, rotation=35, ha="right", fontsize=8)
ax.set_yticks(range(m.shape[0]), [f"{s} (n={before_n[s]:,})" for s in m.index], fontsize=8)
ax.set_xlabel("segment at 1 Dec 2011"); ax.set_ylabel("segment at 1 Dec 2010"); ax.grid(False)
ax.set_title(f"{stay['Champions']:.0f}% of Dec 2010 Champions were still Champions a year later", loc="left")
fig.tight_layout(); fig.savefig(IMG / "14_segment_migration.png"); plt.show()"""),
    ("md", """\
## 6. Lapse relative to each customer's own rhythm

Notebook 02 showed that regular customers each have their own rhythm. For customers with 4+ order-days at
1 Sep 2011, the query divides days since the last order by the customer's own median gap and joins what happened
in the next 99 days. Does "overdue against your own rhythm" beat a plain "days since last order"?"""),
    ("code", 'show("04_gap_vs_rhythm.sql")'),
    ("code", """\
gr = run("04_gap_vs_rhythm.sql", snapshot=VSNAP, horizon=99)
gr["band"] = pd.cut(gr.overdue_ratio, [0, 1, 2, 3, 5, np.inf], right=False,
                    labels=["under 1x", "1-2x", "2-3x", "3-5x", "5x+"])
tb = gr.groupby("band", observed=True).agg(customers=("customer_id", "size"),
                                           median_days_since=("days_since_last", "median"),
                                           came_back_pct=("ordered_in_horizon", "mean"))
tb["came_back_pct"] = (100 * tb.came_back_pct).round(1)
print(f"regular customers (4+ order-days) at {VSNAP}: {len(gr):,} | ordered in next 99 days: {gr.ordered_in_horizon.mean():.1%}")
print(tb.to_string())
def auc(score):   # probability a customer who did NOT come back has the higher score
    u, _ = stats.mannwhitneyu(gr.loc[~gr.ordered_in_horizon, score], gr.loc[gr.ordered_in_horizon, score])
    return u / ((~gr.ordered_in_horizon).sum() * gr.ordered_in_horizon.sum())
auc_ratio, auc_days = auc("overdue_ratio"), auc("days_since_last")
print(f"\\nAUC for 'did not come back': overdue ratio {auc_ratio:.3f} | days since last order {auc_days:.3f}")
gr["silent_90"] = np.where(gr.days_since_last >= 90, "silent 90+ days", "ordered in last 90 days")
gr["overdue_2x"] = np.where(gr.overdue_ratio >= 2, "2x+ own gap", "under 2x own gap")
two = gr.pivot_table(index="silent_90", columns="overdue_2x", values="ordered_in_horizon", aggfunc=["mean", "size"])
print(); print((100 * two["mean"]).round(1).to_string()); print(two["size"].to_string())
sil = gr[gr.days_since_last >= 90]
ct = pd.crosstab(sil.overdue_ratio >= 2, sil.ordered_in_horizon)
chi2_s, p_s, _, _ = stats.chi2_contingency(ct)
print(f"within the silent-90 group, 2x+ vs under 2x: chi2 = {chi2_s:.1f}, p = {p_s:.2g}")"""),
    ("code", """\
fig, ax = plt.subplots(figsize=(9, 3.6))
ax.bar(tb.index.astype(str), tb.came_back_pct, color=[ACCENT, ACCENT, MUTED, BAD, BAD], width=.6)
for i, (r, n, d) in enumerate(zip(tb.came_back_pct, tb.customers, tb.median_days_since)):
    ax.text(i, r + 1.2, f"{r:.0f}%", ha="center", fontsize=9, weight="bold")
    ax.text(i, 4, f"n={n}\\nmedian {d:.0f}d", ha="center", fontsize=7.5, color="white")
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0)); ax.grid(axis="x", visible=False)
ax.set_xlabel(f"days since last order / customer's own median gap, at {VSNAP} (4+ order-days)")
ax.set_ylabel("ordered in the next 99 days")
ax.set_title("Return rates hold to about 3x a customer's usual gap, then fall away", loc="left")
fig.tight_layout(); fig.savefig(IMG / "15_overdue_vs_own_rhythm.png"); plt.show()"""),
    ("md", "## 7. Results (numbers from the cells above)"),
    ("code", """\
res = pd.Series({
    "new customers in cohorts Jan 2010 - Nov 2011": f"{sizes.sum():,}",
    "size-weighted retention, month 1 / 3 / 6 / 12": f"{avg[1]}% / {avg[3]}% / {avg[6]}% / {avg[12]}%",
    "ordered again in months 1-6: Jan-May 2010 vs Jan-May 2011 cohorts": f"{rate_year[2010]}% vs {rate_year[2011]}% (p = {p_year:.2g})",
    "net revenue per new customer, month 0 -> month 12": f"£{w0:,.0f} -> £{w12:,.0f}",
    "Champions at 1 Dec 2011: customers / 12-month revenue": f"{seg.loc['Champions', 'customers_%']}% / {seg.loc['Champions', 'revenue_12m_%']}%",
    "came back by 9 Dec 2011, by segment at 1 Sep: Champions / Lost": f"{val.loc['Champions', 'came_back_pct']}% / {val.loc['Lost', 'came_back_pct']}%",
    "R+F+M sum, AUC for coming back": f"{auc_rfm:.3f}",
    "Dec 2010 Champions still Champions a year later": f"{stay['Champions']:.1f}%",
    "AUC (did not come back): overdue ratio vs days since last": f"{auc_ratio:.3f} vs {auc_days:.3f}",
})
res.to_frame("value")"""),
    ("md", """\
## What this means for the rest of the week

- **Cohorts lose most customers in month 1 and then hold.** Size-weighted, 20.9% of a cohort orders in its second
  month, still 18.4% in month 6, and month 12 jumps back to 18.4% from 13.9% in month 11: the annual Christmas
  return shows up as a diagonal in the heatmap (Nov 2010 joiners: 25.1% active in Nov 2011).
- **2011 cohorts look weaker than 2010 (53.5% vs 65.0% ordering again in months 1-6, p = 8.5e-07), but the 2010
  cohorts are flattered by left-censored existing customers.** I will not claim acquisition quality fell.
- **A new customer is worth 3.4x their first month by month 12** (£446 → £1,512 net, 11 cohorts with a full
  year). That is the ceiling for what a second-order programme can spend per customer on Saturday.
- **RFM separates the base sharply and it predicts.** Champions are 16.6% of customers and 69.9% of the last
  12 months' revenue. Segments set on 1 Sep 2011 ranked who came back by 9 Dec (87.3% of Champions, 13.4% of
  Lost); the R+F+M sum alone has an AUC of 0.801. That is the baseline Thursday's churn model must beat.
- **Champions are fairly sticky; the middle is not.** 57.5% of Dec 2010 Champions were still Champions a year
  later and 11.6% were lapsing. Of last year's Promising customers 43.8% are now Hibernating, and 30.1% of New
  customers went Hibernating within the year: the second-order hurdle again.
- **"Overdue against your own rhythm" is useful but not on its own.** Return rates hold up to about 3x a customer's
  usual gap (73.1%) and then fall (38.4% at 5x+). As a single ranker it is weaker than plain days since the last
  order (AUC 0.643 vs 0.709), because a long absolute gap already says a lot. Inside the 90-day-silent group it
  adds information (47.3% vs 58.9% came back, p = 0.0051), so Thursday's model will use both."""),
]


NB04 = [
    ("md", """\
# 04 · Churn-signal model with out-of-time validation

**Question for this notebook:** which observable behaviours warn that a customer will not order in the next
99 days, and can a model built on them rank customers better than the RFM score the CRM team already has?

Design, decided before looking at test results:

- **Unit and label.** One row per customer per snapshot date. `churned` = no counted order-day from the snapshot
  to 99 days later (inclusive), the same window as notebook 03's segment check (1 Sep → 9 Dec 2011).
- **Point-in-time features only** ([`sql/06_churn_features.sql`](../sql/06_churn_features.sql)): money is gross
  product value at the time of the order and returns are dated by their credit note, so nothing after the
  snapshot leaks in.
- **Out-of-time, with a purge gap.** Monthly snapshots from Jul 2010. A model may only train on snapshots whose
  99-day outcome window has *closed* before the date it is tested on. Model choices are made on a validation
  snapshot (1 May 2011); the test snapshot (1 Sep 2011) is scored once, at the end.
- **Baselines to beat:** days since last order, and the R+F+M score sum from notebook 03 (AUC 0.801 for
  coming back on the same population and window)."""),
    ("code", SETUP + """
import numpy as np
from scipy import stats
from IPython.display import Markdown, display
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score, roc_curve
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler
SQL, MODEL = ROOT / "sql", ROOT / "data/model"
MODEL.mkdir(exist_ok=True)
def sql_text(name):
    return (SQL / name).read_text()
def show(name):
    display(Markdown(f"`sql/{name}`\\n```sql\\n{sql_text(name)}\\n```"))
def run(name, **params):
    return con.execute(sql_text(name), params).df() if params else con.sql(sql_text(name)).df()
con.execute(sql_text("00_order_days.sql"))
HORIZON, VAL_SNAP, TEST_SNAP, SCORE_SNAP = 99, pd.Timestamp("2011-05-01"), pd.Timestamp("2011-09-01"), pd.Timestamp("2011-12-10")
SEED = 42"""),
    ("md", """\
## 1. Features at a snapshot

Behaviour the CRM team can see on the snapshot date: recency, tenure, frequency over 90 days, 365 days and
lifetime, spend and basket size, products per order, the customer's own median gap and how overdue they are
against it (4+ order-days only), returns, the Christmas (Sep–Dec) share of past order-days, and UK vs abroad.
One calendar feature, `peak_days_ahead` (how many of the next 99 days fall in Sep–Nov), is known in advance and
lets the model learn that the same customer is more likely to order when the gift season is ahead."""),
    ("code", 'show("06_churn_features.sql")'),
    ("code", '''\
test_raw = run("06_churn_features.sql", snapshot=str(TEST_SNAP.date()), horizon=HORIZON)
# tie-outs against the clean tables
n_before = con.execute(f"SELECT COUNT(DISTINCT customer_id) FROM order_days WHERE day < '{TEST_SNAP.date()}'").fetchall()[0][0]
g365 = con.execute(f"""SELECT SUM(gross_value) FROM orders WHERE counts_as_order AND customer_id IS NOT NULL
                       AND invoice_ts >= TIMESTAMP '{TEST_SNAP}' - INTERVAL 365 DAY AND invoice_ts < TIMESTAMP '{TEST_SNAP}'""").fetchall()[0][0]
back = con.execute(f"""SELECT COUNT(DISTINCT customer_id) FROM order_days
                       WHERE day BETWEEN '{TEST_SNAP.date()}' AND DATE '{TEST_SNAP.date()}' + INTERVAL {HORIZON} DAY
                         AND customer_id IN (SELECT customer_id FROM order_days WHERE day < '{TEST_SNAP.date()}')""").fetchall()[0][0]
assert len(test_raw) == n_before and test_raw.customer_id.is_unique
assert abs(test_raw.gross_365.sum() - g365) < 0.01
assert (~test_raw.churned).sum() == back
print(f"test snapshot {TEST_SNAP.date()}: {len(test_raw):,} customers (ties to order_days), "
      f"12-month gross £{g365:,.0f} (ties to orders), {back:,} ordered by {(TEST_SNAP + pd.Timedelta(days=HORIZON)).date()}")
print(f"churn rate (no order in the window): {test_raw.churned.mean():.1%}")

# How big is the look-ahead that point-in-time features avoid? Returns on pre-snapshot purchases, by credit-note date.
la = con.execute(f"""
SELECT SUM(-l.line_value) FILTER (WHERE l.invoice_ts <  TIMESTAMP '{TEST_SNAP}') AS returned_before,
       SUM(-l.line_value) FILTER (WHERE l.invoice_ts >= TIMESTAMP '{TEST_SNAP}') AS returned_after
FROM lines l JOIN orders o ON o.invoice = l.matched_invoice
WHERE l.is_cancellation AND l.line_type = 'product' AND o.invoice_ts < TIMESTAMP '{TEST_SNAP}'
""").df().iloc[0]
print(f"returns against purchases made before {TEST_SNAP.date()}: £{la.returned_before:,.0f} credited before it, "
      f"£{la.returned_after:,.0f} after it ({la.returned_after / (la.returned_before + la.returned_after):.1%}): "
      "net value at the snapshot would already include those later returns")'''),
    ("md", """\
## 2. A panel of monthly snapshots and the out-of-time folds

Each snapshot scores everyone who has ordered before it. A purge gap keeps every training label strictly in the
past of the date being predicted: snapshot *s* can train a model tested at *t* only if *s* + 99 days < *t*."""),
    ("code", '''\
snaps = pd.date_range("2010-07-01", "2011-09-01", freq="MS")
panel = pd.concat([run("06_churn_features.sql", snapshot=str(s.date()), horizon=HORIZON) for s in snaps], ignore_index=True)
panel["snapshot"] = pd.to_datetime(panel["snapshot"])
assert panel.groupby("snapshot").customer_id.apply(lambda s: s.is_unique).all()
closes = panel.snapshot + pd.Timedelta(days=HORIZON)
FOLDS = {"validation": (closes < VAL_SNAP, panel.snapshot == VAL_SNAP),
         "test":       (closes < TEST_SNAP, panel.snapshot == TEST_SNAP)}
summary = panel.groupby("snapshot").agg(customers=("customer_id", "size"), churn_rate=("churned", "mean"))
summary["churn_rate"] = (100 * summary.churn_rate).round(1)
summary["role"] = ["test" if s == TEST_SNAP else "validation" if s == VAL_SNAP else
                   "train (both folds)" if s + pd.Timedelta(days=HORIZON) < VAL_SNAP else
                   "train (test fold)" if s + pd.Timedelta(days=HORIZON) < TEST_SNAP else "not used (window overlaps test)"
                   for s in summary.index]
summary.index = summary.index.strftime("%d %b %Y")
for k, (tr, te) in FOLDS.items():
    print(f"{k:>10} fold: train {tr.sum():,} rows from {panel[tr].snapshot.nunique()} snapshots "
          f"(last {panel[tr].snapshot.max():%d %b %Y}), evaluate {te.sum():,} customers at {panel[te].snapshot.iloc[0]:%d %b %Y}")
summary'''),
    ("md", """\
## 3. Two models and how they were chosen

- **Logistic regression**: log-transformed counts and money, a flag for customers without a stable rhythm
  (fewer than 4 order-days) instead of dropping them, standardised, L2-penalised. Readable as odds ratios.
- **Gradient-boosted trees** (`HistGradientBoostingClassifier`): raw features with missing values handled
  natively, so it can find thresholds and interactions such as "long gap *and* Christmas buyer".

Settings are chosen on the validation fold only."""),
    ("code", '''\
FEATURES = ["recency_days", "tenure_days", "order_days_life", "order_days_90", "order_days_365", "gross_365",
            "gross_life", "basket_365", "products_per_order", "median_gap", "overdue_ratio", "return_rate_365",
            "q4_share", "peak_days_ahead", "is_uk"]
LOG = ["recency_days", "tenure_days", "order_days_life", "order_days_90", "order_days_365", "gross_365",
       "gross_life", "basket_365", "products_per_order", "median_gap", "overdue_ratio"]
panel["return_rate_365"] = panel.return_rate_365.clip(upper=1)   # returns of pre-window purchases can exceed 12-month spend
panel["is_uk"] = panel.is_uk.astype(float)

def logit_frame(X):
    X = X.copy()
    X["no_rhythm"] = X.overdue_ratio.isna().astype(float)
    X["no_spend_365"] = X.basket_365.isna().astype(float)
    for c in LOG:
        X[c] = np.log1p(X[c].astype(float))
    return X.fillna(0)            # filled values are absorbed by the two flags

def make_model(kind, **kw):
    if kind == "logit":
        return make_pipeline(FunctionTransformer(logit_frame), StandardScaler(), LogisticRegression(max_iter=2000, **kw))
    return HistGradientBoostingClassifier(random_state=0, **kw)

GRID = {"logit": [{"C": c} for c in (0.01, 0.1, 1.0)],
        "trees": [{"learning_rate": .05, "max_iter": n, "max_leaf_nodes": l, "min_samples_leaf": 50}
                  for n in (150, 400) for l in (8, 31)]}
tr, va = FOLDS["validation"]
y = panel.churned.astype(int)
rows = []
for kind, params in GRID.items():
    for p in params:
        m = make_model(kind, **p).fit(panel.loc[tr, FEATURES], y[tr])
        rows.append({"model": kind, "params": str(p).replace("'", ""),
                     "validation_auc": roc_auc_score(y[va], m.predict_proba(panel.loc[va, FEATURES])[:, 1])})
sel = pd.DataFrame(rows)
best = {k: GRID[k][int(sel[sel.model == k].validation_auc.values.argmax())] for k in GRID}
best_val = sel.groupby("model").validation_auc.max()
CHOSEN = best_val.idxmax()                      # the model family is picked on validation too, not on test
NAME = {"logit": "logistic regression", "trees": "gradient-boosted trees"}
print("best settings per family:", best)
print(f"chosen model: {NAME[CHOSEN]} (validation AUC {best_val[CHOSEN]:.4f} vs {best_val.drop(CHOSEN).iloc[0]:.4f})")
sel.round(4)'''),
    ("md", """\
## 4. The test: 1 Sep 2011, scored once

Refit the chosen settings on every snapshot whose window closed before 1 Sep 2011, then score the test snapshot.
AUC uncertainty comes from 2,000 bootstrap resamples of test customers; differences against RFM are paired (the
same resample for both scores), which is what a "does the model beat RFM?" question needs."""),
    ("code", '''\
tr, te = FOLDS["test"]
test = panel[te].copy()
rfm_t = run("03_rfm.sql", snapshot=str(TEST_SNAP.date()))
test = test.merge(rfm_t[["customer_id", "r", "f", "m", "segment"]], on="customer_id", validate="1:1")
assert len(test) == len(test_raw)
models = {k: make_model(k, **best[k]).fit(panel.loc[tr, FEATURES], y[tr]) for k in GRID}
SCORES = {"days since last order": test.recency_days.values,
          "RFM score sum (notebook 03)": -(test.r + test.f + test.m).values,
          "logistic regression": models["logit"].predict_proba(test[FEATURES])[:, 1],
          "gradient-boosted trees": models["trees"].predict_proba(test[FEATURES])[:, 1]}
for k in GRID:
    test[f"p_{k}"] = SCORES[NAME[k]]
test["p"] = test[f"p_{CHOSEN}"]
yt = test.churned.astype(int).values
assert abs((1 - roc_auc_score(yt, SCORES["RFM score sum (notebook 03)"])) - (1 - 0.801)) < 0.001  # same AUC as notebook 03

rng = np.random.default_rng(SEED)
def boot_auc(mask, n=2000):
    idx = np.flatnonzero(mask); yy = yt[idx]
    out = {k: [] for k in SCORES}
    for _ in range(n):
        b = rng.choice(len(idx), len(idx))
        if yy[b].min() == yy[b].max(): continue
        for k, s in SCORES.items():
            out[k].append(roc_auc_score(yy[b], s[idx][b]))
    return pd.DataFrame(out)

def table(mask, label):
    bs = boot_auc(mask)
    t = pd.DataFrame({k: {"AUC": roc_auc_score(yt[mask], s[mask]),
                          "95% CI": f"{bs[k].quantile(.025):.3f}-{bs[k].quantile(.975):.3f}",
                          "PR-AUC": average_precision_score(yt[mask], s[mask])} for k, s in SCORES.items()}).T
    d = bs.sub(bs["RFM score sum (notebook 03)"], axis=0)
    t["vs RFM (paired)"] = [f"{d[k].mean():+.3f} [{d[k].quantile(.025):+.3f}, {d[k].quantile(.975):+.3f}]" for k in SCORES]
    print(f"{label}: {mask.sum():,} customers, churn rate {yt[mask].mean():.1%}")
    return t, bs

all_mask = np.ones(len(test), bool)
act_mask = (test.order_days_365 > 0).values
t_all, bs_all = table(all_mask, "everyone who had ordered before 1 Sep 2011")
display(t_all.round(3))
t_act, bs_act = table(act_mask, "customers who ordered in the 12 months before 1 Sep 2011")
display(t_act.round(3))
brier = {k: brier_score_loss(yt, test[f"p_{k}"]) for k in GRID}
print("Brier score (lower is better):", {k: round(v, 4) for k, v in brier.items()},
      f"| always predicting the base rate: {brier_score_loss(yt, np.full(len(yt), yt.mean())):.4f}")'''),
    ("code", '''\
fig, axes = plt.subplots(1, 2, figsize=(10, 4.4), sharey=True)
cols = {"days since last order": MUTED, "RFM score sum (notebook 03)": INK, NAME[CHOSEN]: ACCENT,
        NAME[{"logit": "trees", "trees": "logit"}[CHOSEN]]: "#93c5fd"}
for ax, mask, t, ttl in [(axes[0], all_mask, t_all, "everyone ordered before 1 Sep"),
                         (axes[1], act_mask, t_act, "ordered in the last 12 months")]:
    for k, s in SCORES.items():
        fpr, tpr, _ = roc_curve(yt[mask], s[mask])
        ax.plot(fpr, tpr, color=cols[k], lw=2 if k == NAME[CHOSEN] else 1.2,
                label=f"{k}  {t.loc[k, 'AUC']:.3f}")
    ax.plot([0, 1], [0, 1], ls=":", color=MUTED, lw=.8)
    ax.set_title(f"{ttl} (n={mask.sum():,})", fontsize=9, loc="left")
    ax.set_xlabel("false alarm rate (came back, flagged)"); ax.legend(frameon=False, fontsize=7.5, loc="lower right")
axes[0].set_ylabel("churners caught")
g, r = t_act.loc[NAME[CHOSEN], "AUC"], t_act.loc["RFM score sum (notebook 03)", "AUC"]
fig.suptitle(f"Out of time, {len(FEATURES)} features barely beat the 3-score RFM sum (active customers: {g:.3f} vs {r:.3f})",
             x=.01, ha="left", fontsize=11)
fig.tight_layout(); fig.savefig(IMG / "16_churn_model_roc.png"); plt.show()'''),
    ("md", """\
## 5. Are the probabilities honest? Calibration on the test snapshot

Ranking is what a call list needs, but Saturday's £ sizing will use the probabilities themselves. Compare
predicted and observed churn by decile of predicted risk."""),
    ("code", '''\
test["decile"] = pd.qcut(test.p.rank(method="first"), 10, labels=range(1, 11))
cal = test.groupby("decile", observed=True).agg(customers=("customer_id", "size"), predicted=("p", "mean"),
                                                observed=("churned", "mean"))
cal[["predicted", "observed"]] = (100 * cal[["predicted", "observed"]]).round(1)
train_rate = y[tr].mean()
print(f"churn rate in the training snapshots {train_rate:.1%} | test actual {yt.mean():.1%} | "
      f"test mean predicted: {NAME[CHOSEN]} {test.p.mean():.1%}")
print(f"largest gap between predicted and observed decile: {(cal.predicted - cal.observed).abs().max():.1f} points")
cal.to_csv(MODEL / "calibration_test_2011-09-01.csv")
trv, vav = FOLDS["validation"]
pv = make_model(CHOSEN, **best[CHOSEN]).fit(panel.loc[trv, FEATURES], y[trv]).predict_proba(panel.loc[vav, FEATURES])[:, 1]
print(f"off-season check, validation snapshot {VAL_SNAP.date()} (no gift season ahead): "
      f"predicted {pv.mean():.1%} vs observed {y[vav].mean():.1%}")
cal'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(6.4, 4.6))
ax.plot([0, 100], [0, 100], ls=":", color=MUTED, lw=.8)
ax.plot(cal.predicted, cal.observed, "o-", color=ACCENT, label=NAME[CHOSEN])
for d, (p, o) in cal[["predicted", "observed"]].iterrows():
    if d in (1, 5, 10): ax.annotate(f"decile {d}", (p, o), textcoords="offset points", xytext=(6, -10), fontsize=7.5)
ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0)); ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.set_xlabel("predicted churn (mean in decile)"); ax.set_ylabel("observed churn, 1 Sep - 9 Dec 2011")
ax.legend(frameon=False, fontsize=8, loc="upper left")
ax.set_title(f"The ranking holds but the level is off: predicted {test.p.mean():.0%}, observed {yt.mean():.0%}",
             loc="left", fontsize=10)
fig.tight_layout(); fig.savefig(IMG / "17_churn_calibration.png"); plt.show()'''),
    ("md", """\
**Why is the level off? Seasonality learned from a single season.** The test window (1 Sep – 9 Dec) is the gift
peak. The only earlier peak the model can learn from is autumn 2010, when churn was unusually low (39.7% at the
1 Sep 2010 snapshot). Refitting without the calendar feature shows the trade-off: ranking barely moves, the
level error flips sign."""),
    ("code", '''\
NO_CAL = [c for c in FEATURES if c != "peak_days_ahead"]
abl = {}
for label, feats in [("with peak_days_ahead", FEATURES), ("without", NO_CAL)]:
    m = make_model(CHOSEN, **best[CHOSEN]).fit(panel.loc[tr, feats], y[tr])
    p_ = m.predict_proba(test[feats])[:, 1]
    abl[label] = {"AUC everyone": roc_auc_score(yt, p_), "AUC active": roc_auc_score(yt[act_mask], p_[act_mask]),
                  "mean predicted %": 100 * p_.mean(), "observed %": 100 * yt.mean()}
abl = pd.DataFrame(abl).T.round(3)
print(f"{NAME[CHOSEN]}, test snapshot {TEST_SNAP.date()}")
abl'''),
    ("md", """\
With one year of history the seasonal *level* cannot be pinned down for windows that run into the gift season.
Off-season (the 1 May validation snapshot above) the level was much closer. The list scored below covers
10 Dec 2011 – 18 Mar 2012, an off-season window, so its probabilities are usable for sizing; any window that
includes Sep–Nov should be sized on the observed rates by decile (`data/model/calibration_test_2011-09-01.csv`)."""),
    ("md", """\
## 6. What drives the risk?

Two views that should agree: permutation importance on the test snapshot (how much AUC drops when one feature
is shuffled, among active customers where the decision matters) and the logistic regression's odds ratios per
one standard deviation of each (logged) feature."""),
    ("code", '''\
act = test[act_mask]
pi = permutation_importance(models[CHOSEN], act[FEATURES], act.churned.astype(int), scoring="roc_auc",
                            n_repeats=20, random_state=SEED)
imp = pd.DataFrame({"auc_drop": pi.importances_mean, "sd": pi.importances_std}, index=FEATURES).sort_values("auc_drop", ascending=False)
lr = models["logit"][-1]
names = list(logit_frame(panel.loc[tr, FEATURES].head()).columns)
odds = pd.Series(np.exp(lr.coef_[0]), index=names).rename("odds_ratio_per_sd")
imp = imp.join(odds)
imp.round(4)'''),
    ("code", '''\
fig, ax = plt.subplots(figsize=(8, 4.6))
top = imp.head(10)[::-1]
ax.barh(top.index, top.auc_drop, xerr=top.sd, color=[ACCENT if v > .01 else MUTED for v in top.auc_drop],
        error_kw=dict(lw=.8, ecolor=MUTED))
for i, (v, sd, o) in enumerate(zip(top.auc_drop, top.sd, top.odds_ratio_per_sd)):
    ax.text(v + sd + .002, i, f"{v:.3f}   odds x{o:.2f}/SD", va="center", fontsize=7.5)
ax.set_xlabel(f"drop in test AUC when the feature is shuffled ({NAME[CHOSEN]}, active customers, 20 repeats)"); ax.grid(axis="y", visible=False)
ax.set_title(f"How often a customer has ordered carries most of the signal; being overdue adds to it", loc="left", fontsize=10)
fig.tight_layout(); fig.savefig(IMG / "18_churn_drivers.png"); plt.show()'''),
    ("md", """\
## 7. Is the list useful? Gains among active customers

A CRM team calls the top of a list. Among customers who ordered in the 12 months before 1 Sep 2011: if they
contact the riskiest 20%, how many of the eventual churners, and how much of churners' last-12-month spend
(the value at risk), does each ranking catch?"""),
    ("code", '''\
def gains(score, weight=None):
    o = np.argsort(-score[act_mask], kind="stable")
    yy = yt[act_mask][o]
    w = yy * (act.gross_365.values[o] if weight == "gbp" else 1)
    return np.concatenate([[0], np.cumsum(w) / w.sum()])
share = np.linspace(0, 1, act_mask.sum() + 1)
k20 = int(round(.2 * act_mask.sum()))
# Expected spend lost = churn probability x 12-month spend. For a fair baseline, RFM gets a probability too: the
# churn rate of each R+F+M sum in the training snapshots (the same snapshots the model learned from).
rfm_train = pd.concat([run("03_rfm.sql", snapshot=str(s.date())).assign(snapshot=s) for s in panel[tr].snapshot.unique()])
rfm_train = rfm_train.merge(panel.loc[tr, ["snapshot", "customer_id", "churned"]], on=["snapshot", "customer_id"], validate="1:1")
rfm_rate = rfm_train.assign(rfm_sum=rfm_train.r + rfm_train.f + rfm_train.m).groupby("rfm_sum").churned.mean()
test["p_rfm"] = (test.r + test.f + test.m).map(rfm_rate)
RANKS = {**SCORES, "RFM churn rate x 12-month spend": (test.p_rfm * test.gross_365).values,
         "model risk x 12-month spend": (test.p * test.gross_365).values}
gt = pd.DataFrame({k: {"churners caught in top 20%": gains(s)[k20], "value at risk caught in top 20%": gains(s, "gbp")[k20],
                       "precision in top 20%": yt[act_mask][np.argsort(-s[act_mask], kind="stable")][:k20].mean()}
                   for k, s in RANKS.items()}).T
gt = (100 * gt).round(1)
print(f"active customers {act_mask.sum():,}, top 20% = {k20:,} customers, base churn rate {yt[act_mask].mean():.1%}, "
      f"churners' 12-month gross spend £{(act.gross_365 * act.churned).sum():,.0f}")
gt'''),
    ("code", '''\
fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), sharey=True)
for ax, w, ttl in [(axes[0], None, "churners caught"), (axes[1], "gbp", "churners' 12-month spend caught")]:
    for k, s in SCORES.items():
        ax.plot(share, gains(s, w), color=cols[k], lw=2 if k == NAME[CHOSEN] else 1.2, label=k)
    ax.plot([0, 1], [0, 1], ls=":", color=MUTED, lw=.8); ax.axvline(.2, color=MUTED, lw=.6)
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0)); ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, decimals=0))
    ax.set_xlabel("active customers contacted, riskiest first"); ax.set_title(ttl, fontsize=9, loc="left")
axes[1].plot(share, gains(RANKS["RFM churn rate x 12-month spend"], "gbp"), color=INK, ls="--", lw=1.2, label="RFM churn rate x spend")
axes[1].plot(share, gains(RANKS["model risk x 12-month spend"], "gbp"), color=BAD, lw=1.8, label="model risk x spend")
axes[1].legend(frameon=False, fontsize=7.5, loc="lower right")
axes[0].legend(frameon=False, fontsize=7.5, loc="lower right")
fig.suptitle(f"Ranking by risk x spend puts {gt.loc['model risk x 12-month spend', 'value at risk caught in top 20%']:.0f}% of the "
             f"spend at risk in the top 20% (risk alone: {gt.loc[NAME[CHOSEN], 'value at risk caught in top 20%']:.0f}%)",
             x=.01, ha="left", fontsize=11)
fig.tight_layout(); fig.savefig(IMG / "19_churn_gains.png"); plt.show()'''),
    ("md", """\
## 8. Today's ranked risk list (input to Friday's dashboard and Saturday's £ sizing)

Refit on every snapshot whose 99-day window has closed by the end of the data (through 1 Sep 2011), then score
the base on 10 Dec 2011, the day after the last transaction. The list covers customers who ordered in the last
12 months, with their RFM segment on the same date."""),
    ("code", '''\
closed = (panel.snapshot + pd.Timedelta(days=HORIZON)) <= pd.Timestamp("2011-12-09")
final = make_model(CHOSEN, **best[CHOSEN]).fit(panel.loc[closed, FEATURES], y[closed])
now = run("06_churn_features.sql", snapshot=str(SCORE_SNAP.date()), horizon=HORIZON)
now["return_rate_365"] = now.return_rate_365.clip(upper=1); now["is_uk"] = now.is_uk.astype(float)
now = now.merge(run("03_rfm.sql", snapshot=str(SCORE_SNAP.date()))[["customer_id", "segment"]], on="customer_id", validate="1:1")
now["churn_risk"] = final.predict_proba(now[FEATURES])[:, 1]
now["expected_spend_lost"] = now.churn_risk * now.gross_365     # last 12 months' gross spend x churn probability
risk = now[now.order_days_365 > 0].sort_values("churn_risk", ascending=False)
risk["risk_rank"] = np.arange(1, len(risk) + 1)
risk["risk_band"] = pd.qcut(risk.churn_risk.rank(method="first"), [0, .5, .8, 1], labels=["low", "medium", "high"])
cols_out = ["risk_rank", "customer_id", "churn_risk", "risk_band", "expected_spend_lost", "segment", "recency_days", "order_days_365",
            "gross_365", "median_gap", "overdue_ratio", "q4_share", "is_uk"]
risk[cols_out].round(4).to_csv(MODEL / "churn_risk_2011-12-10.csv", index=False)
print(f"final model ({NAME[CHOSEN]}) trained on {closed.sum():,} rows from {panel[closed].snapshot.nunique()} snapshots; "
      f"scored {len(risk):,} active customers at {SCORE_SNAP.date()} -> data/model/churn_risk_2011-12-10.csv")
band = risk.groupby("risk_band", observed=True).agg(customers=("customer_id", "size"), mean_risk=("churn_risk", "mean"),
                                                    gross_365=("gross_365", "sum"))
band["mean_risk"] = (100 * band.mean_risk).round(1); band["gross_365_%"] = (100 * band.gross_365 / band.gross_365.sum()).round(1)
print(band.round(0).to_string())
top_ev = risk.nlargest(int(round(.2 * len(risk))), "expected_spend_lost")
print(f"expected 12-month spend lost across the list: £{risk.expected_spend_lost.sum():,.0f}; the top 20% by risk x spend "
      f"({len(top_ev):,} customers) hold £{top_ev.expected_spend_lost.sum():,.0f} "
      f"({top_ev.expected_spend_lost.sum() / risk.expected_spend_lost.sum():.1%}), segments: "
      + ", ".join(f"{k} {v}" for k, v in top_ev.segment.value_counts().head(4).items()))
seg_risk = risk.groupby("segment").agg(customers=("customer_id", "size"), mean_risk=("churn_risk", "mean"),
                                       high_band=("risk_band", lambda b: (b == "high").mean()))
seg_risk[["mean_risk", "high_band"]] = (100 * seg_risk[["mean_risk", "high_band"]]).round(1)
seg_risk.sort_values("mean_risk")'''),
    ("code", '''\
comp = pd.concat({"all": t_all, "active": t_act}, names=["population", "score"]).reset_index()
comp["churners_caught_top20_active_%"] = comp.score.map(gt["churners caught in top 20%"])
comp["value_caught_top20_active_%"] = comp.score.map(gt["value at risk caught in top 20%"])
comp.round(4).to_csv(MODEL / "model_comparison_test_2011-09-01.csv", index=False)
res = pd.Series({
    "test customers / churn rate": f"{len(test):,} / {yt.mean():.1%}",
    "chosen model (on validation)": NAME[CHOSEN],
    "AUC, everyone: logit / trees / RFM / recency": " / ".join(f"{t_all.loc[k, 'AUC']:.3f}" for k in
        ["logistic regression", "gradient-boosted trees", "RFM score sum (notebook 03)", "days since last order"]),
    "AUC, active 12m: logit / trees / RFM / recency": " / ".join(f"{t_act.loc[k, 'AUC']:.3f}" for k in
        ["logistic regression", "gradient-boosted trees", "RFM score sum (notebook 03)", "days since last order"]),
    "chosen vs RFM, active, paired bootstrap": t_act.loc[NAME[CHOSEN], "vs RFM (paired)"],
    "top 20% of active: churners caught, chosen vs RFM": f"{gt.loc[NAME[CHOSEN], 'churners caught in top 20%']}% vs "
                                                       f"{gt.loc['RFM score sum (notebook 03)', 'churners caught in top 20%']}%",
    "top 20% of active: spend at risk caught, model x spend / RFM x spend / RFM": " / ".join(
        f"{gt.loc[k, 'value at risk caught in top 20%']}%" for k in
        ["model risk x 12-month spend", "RFM churn rate x 12-month spend", "RFM score sum (notebook 03)"]),
    "predicted vs observed churn at test": f"{test.p.mean():.1%} vs {yt.mean():.1%}",
    "top driver (AUC drop when shuffled)": f"{imp.index[0]} {imp.auc_drop.iloc[0]:.3f}",
    "active customers scored at 10 Dec 2011": f"{len(risk):,}",
})
res.to_frame("value")'''),
    ("md", """\
## What this means

- **RFM was already most of the answer.** Chosen on validation, the logistic regression beats the R+F+M sum by
  +0.006 AUC among active customers (0.771 vs 0.765; paired 95% CI +0.000 to +0.011) and reaches 31.6% vs 31.2%
  of churners in the riskiest 20%. Gradient-boosted trees did no better (0.763). Statistically detectable,
  operationally small: the CRM team does not need a black box to know who is drifting away.
- **What the model is good for is ranking money, not people.** Ranked by risk alone, the top 20% of active
  customers hold 10.8% of churners' 12-month spend (RFM: 9.0%), because the riskiest accounts are small. Ranked by
  risk × spend, the same 20% hold 48.9%, ahead of RFM's churn rate × spend (45.6%). Saturday's win-back list
  will be ranked by expected spend lost.
- **Frequency and rhythm, not plain recency, carry the signal once everything is known.** Lifetime and 12-month
  order-days matter most (AUC drops 0.073 and 0.032 when shuffled), then tenure and the overdue ratio (odds ×1.36
  per SD). Recency on its own ranks well (0.712) but adds nothing on top of these.
- **The ranking travels across time, the level does not.** At 1 Sep 2011 the model predicted 44.2% churn and
  55.3% happened, because the only earlier gift season it could learn from (autumn 2010) had unusually low churn.
  Off-season (1 May 2011) it was 67.4% vs 63.4%. Windows that include Sep–Nov are sized on observed rates by
  decile, not on raw probabilities.
- **Point-in-time features matter, a little here.** £15,435 (3.5%) of the returns against pre-snapshot purchases
  were credited after 1 Sep 2011; net value at the snapshot would have used them. The model uses gross value and
  dates returns by their credit note."""),
]

NB05 = [
    ("md", """\
# 05 · Dashboard: a lab-notebook page for the CRM team

**Question for this notebook:** can the week's findings (cohort retention, RFM segments, the ranked churn list)
be put in one page that a CRM manager can use without the notebooks, with every number traceable?

The page is built by `src/dashboard.py` from DuckDB marts in `dashboard/marts.sql`. Before anything is written,
10 tie-out checks compare the marts with the clean tables, Wednesday's SQL files and Thursday's model outputs.
If one fails, no page is written. This notebook runs that build, shows the checks and the marts, and runs the
browser check (`src/screenshot_dashboard.py`), which fails on any JavaScript error."""),
    ("code", """\
import subprocess, sys
from pathlib import Path
import pandas as pd
ROOT = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
OUT = ROOT / "data/output/dashboard"
pd.set_option("display.width", 160)
r = subprocess.run([sys.executable, "src/dashboard.py"], cwd=ROOT, capture_output=True, text=True)
print(r.stdout); print(r.stderr)
assert r.returncode == 0, "tie-out failed"
"""),
    ("md", "## 1. Marts behind §1: the retention curve and the cohort index"),
    ("code", """\
curve = pd.read_csv(OUT / "retention_curve.csv")
print(curve.round(1).to_string(index=False))
summ = pd.read_csv(OUT / "cohort_summary.csv")
print(); print(summ.round(1).to_string(index=False))
obs12 = summ.dropna(subset=["m12"])
print(f"\\nmonth-12 retention across {len(obs12)} cohorts observed that long: "
      f"{obs12.m12.min()}% ({obs12.loc[obs12.m12.idxmin(), 'cohort_month']}) to "
      f"{obs12.m12.max()}% ({obs12.loc[obs12.m12.idxmax(), 'cohort_month']})")"""),
    ("md", "## 2. Marts behind §2: segments at 10 Dec 2011 and the customer register"),
    ("code", """\
seg = pd.read_csv(OUT / "segments.csv")
print(seg.round(3).to_string(index=False))
cust = pd.read_csv(OUT / "customers.csv", dtype={"customer_id": str})
print(f"\\nregister: {len(cust):,} customers, {cust.churn_risk.notna().sum():,} with a churn score")"""),
    ("md", "## 3. Marts behind §3: who to call"),
    ("code", """\
call = pd.read_csv(OUT / "call_curve.csv")
at = call[call.n_called == 850].set_index("ranking")
print(at.to_string())
print(f"\\n850 calls (20% of the scored list): risk x spend reaches {at.loc['risk x spend', 'pct_reached']:.1f}% "
      f"of expected spend lost, risk alone {at.loc['risk alone', 'pct_reached']:.1f}%")"""),
    ("md", "## 4. Browser check: no JavaScript errors, cross-highlighting works, no sideways scroll at 390 px"),
    ("code", """\
r = subprocess.run([sys.executable, "src/screenshot_dashboard.py"], cwd=ROOT, capture_output=True, text=True)
print(r.stdout); print(r.stderr)
assert r.returncode == 0, "browser check failed\""""),
    ("md", """\
## What the page shows and how it was built

- **Cohorts (§1).** Month-1 retention is 20.9% across cohorts, the low point is 13.4% in month 10, and month 12
  rises back to 18.4% as Christmas buyers return. Hovering a cohort anywhere highlights it in the curve chart, its
  small-multiple panel, its heatmap row and its revenue line; a click pins it.
- **Segments (§2).** At 10 Dec 2011 Champions are 16.6% of customers and 69.9% of 12-month net revenue. Clicking a
  segment fills the register (Table 2) sorted by expected spend lost, with a CSV download for the CRM team.
- **Who to call (§3).** The same 850 calls reach 47.1% of expected spend lost when ranked by risk x spend and
  8.2% when ranked by risk alone; the calibration chart keeps the gift-season level miss visible.
- **Build.** One HTML file: Observable Plot 0.6.16 and d3 7.9.0 inlined, fonts self-hosted as base64 woff2, no
  external requests. The marts are also exported as CSV so the page can be rebuilt in Power BI or Tableau."""),
]

NB06 = [
    ("md", """\
# 06 · Impact: what a targeted win-back programme is worth

**Question for this notebook:** how much revenue is really at risk on the 10 Dec 2011 churn list, what is calling
the top of the list worth compared with calling everyone, and what is a second-order programme for new customers
worth?

Day 4's list valued a churner at their whole last-12-months spend. That is a shortcut: some churners come back
later anyway, and some customers who stay spend less next year. This notebook replaces it with two values
**measured on history** (`src/impact.py`):

- **Value of a save** ([`sql/07`](../sql/07_value_of_a_save.sql)). At 10 Dec 2010, the same calendar date one year
  earlier (so the same Dec–Mar window), compare net revenue over the next 365 days for customers who ordered in
  the 99-day window and those who did not, per £ of prior-year spend, within five spend bands.
- **Value of a second order** ([`sql/08`](../sql/08_second_order_value.sql)). New customers of 2010: revenue in the
  365 days after their first order, reordered within 90 days vs not, within five first-order size bands.

Three things are **not in the data** and are labelled as assumptions: £12 per account-manager call, a 40% gross
margin, and a 10% save rate (share of would-be churners a call keeps). Each result comes with the break-even save
rate and a sensitivity grid, so the decision does not rest on a guessed save rate. Uncertainty: 1,000 seeded
bootstrap resamples of the historical customers."""),
    ("code", SETUP + """
import json, sys
import numpy as np
from IPython.display import Markdown, display
from statsmodels.stats.proportion import proportions_ztest
sys.path.insert(0, str(ROOT / "src"))
import impact
summary = impact.main()
IMP = ROOT / "data/impact"
S = json.loads((IMP / "summary.json").read_text())   # the written file, so keys match what was saved
def show(name):
    display(Markdown(f"`sql/{name}`\\n```sql\\n{(ROOT / 'sql' / name).read_text()}\\n```"))
print("assumptions:", S["assumptions"])
print(f"history: {S['hist_customers']:,} customers active in the year to 10 Dec 2010; "
      f"{S['hist_churn_pct']:.1f}% did not order in the next 99 days")"""),
    ("md", "## 1. What is a save worth? Measured one year earlier, on the same window"),
    ("code", 'show("07_value_of_a_save.sql")'),
    ("code", """\
bands = pd.read_csv(IMP / "save_value_by_band.csv", index_col="spend_band")
print(bands.round(3).to_string())
fig, ax = plt.subplots(figsize=(8, 3.8))
x = np.arange(5)
ax.bar(x - .2, bands.ratio_came_back, .4, color=ACCENT, label="ordered in the 99-day window")
ax.bar(x + .2, bands.ratio_churned, .4, color=MUTED, label="did not (churned)")
for i, r in enumerate(bands.itertuples()):
    ax.annotate(f"save = £{r.save_value_per_gbp:.2f}\\nper £1", (i, max(r.ratio_came_back, r.ratio_churned) + .08),
                ha="center", fontsize=8, color=INK)
lo = [0] + bands.prior_gross_max.tolist()[:-1]
ax.set_xticks(x, [f"band {b}\\n£{l:,.0f}–{h:,.0f}" if b < 5 else f"band 5\\nover £{l:,.0f}"
                  for b, l, h in zip(bands.index, lo, bands.prior_gross_max)], fontsize=8)
ax.set_ylabel("net revenue next 365 days\\nper £1 of prior-year spend")
ax.set_ylim(0, bands.ratio_came_back.max() + .6)
ax.set_title("A save is worth less than a year of spend for big accounts, more for small ones (10 Dec 2010 → 2011)",
             fontsize=10, loc="left")
ax.legend(frameon=False, fontsize=8, loc="upper right")
fig.tight_layout(); fig.savefig(IMG / "23_value_of_a_save.png"); plt.show()"""),
    ("code", """\
lo, hi = S["value_at_stake_all_ci"]
print(f"Day 4 shortcut (risk x last-12-month spend), all 4,250 scored: £{S['naive_spend_lost_all']:,.0f}")
print(f"measured value at stake (risk x value of a save):            £{S['value_at_stake_all']:,.0f}  (95% CI £{lo:,.0f}–£{hi:,.0f})")
print(f"  with finer strata (spend band x order-day band):            £{S['value_at_stake_fine_strata']:,.0f}")
print(f"  with risk shifted to last year's {S['hist_churn_pct']:.1f}% churn (model mean {S['live_mean_risk_pct']:.1f}%): "
      f"£{S['value_at_stake_all_recalibrated']:,.0f}")"""),
    ("md", """\
## 2. Four ways to spend the calls

Each policy is valued with the same numbers: value at stake = risk × value of a save, revenue kept = save rate ×
value at stake, net contribution = margin × revenue kept − calls × £12. The break-even save rate is the share of
would-be churners a call has to keep for the programme to pay for itself; it does not depend on the save-rate
assumption."""),
    ("code", """\
prog = pd.read_csv(IMP / "programmes.csv", index_col=0)
show_cols = ["contacts", "expected_churners", "value_at_stake", "stake_per_contact", "contact_cost",
             "net_contribution", "roi", "breakeven_save_rate"]
print(prog[show_cols].round(3).to_string())
tl, d4 = "Top 850 by risk × value of a save", "Top 850 by risk × spend (Day 4 list)"
lo, hi = S["top850_stake_ci"]
print(f"\\ntop 850 by value: £{S['top850_stake']:,.0f} at stake (95% CI £{lo:,.0f}–£{hi:,.0f}), "
      f"{S['top850_share_of_all_pct']:.1f}% of all value at stake with 20% of the calls; "
      f"{S['overlap_day4_vs_value_list']} of 850 customers are also on the Day 4 list")
ev, t8 = prog.loc["Call everyone scored (4,250)"], prog.loc[tl]
print(f"re-ranking by value of a save vs the Day 4 list: +£{t8.value_at_stake - prog.loc[d4, 'value_at_stake']:,.0f} at stake, "
      f"{850 - S['overlap_day4_vs_value_list']} names change")
print(f"calling the other {ev.contacts - t8.contacts:,.0f} customers too: +£{ev.net_contribution - t8.net_contribution:,.0f} net "
      f"for +£{ev.contact_cost - t8.contact_cost:,.0f} of calls (at the baseline assumptions)")
m = S["assumptions"]["gross_margin"]
print(f"at a 5% save rate: everyone nets £{.05 * m * ev.value_at_stake - ev.contact_cost:,.0f}, "
      f"the top 850 £{.05 * m * t8.value_at_stake - t8.contact_cost:,.0f}")
rc = pd.read_csv(IMP / "programmes_recalibrated.csv", index_col=0)
print("\\nrecalibrated to last year's churn level:"); print(rc[["value_at_stake", "net_contribution", "breakeven_save_rate"]].round(3).to_string())

fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
names = ["Call everyone scored (4,250)", d4, tl, "Top 850 by risk alone"]
short = ["everyone\\n(4,250)", "top 850\\nrisk × spend", "top 850\\nrisk × save value", "top 850\\nrisk alone"]
cols = [MUTED, INK, ACCENT, BAD]
axes[0].barh(short, prog.loc[names, "stake_per_contact"], color=cols)
for i, v in enumerate(prog.loc[names, "stake_per_contact"]):
    axes[0].text(v + 10, i, f"£{v:,.0f}", va="center", fontsize=9)
axes[0].set_xlabel("value at stake per call (£)"); axes[0].invert_yaxis()
axes[0].set_title("Money per call", loc="left", fontsize=10)
axes[1].barh(short, 100 * prog.loc[names, "breakeven_save_rate"], color=cols)
for i, v in enumerate(prog.loc[names, "breakeven_save_rate"]):
    axes[1].text(100 * v + .2, i, f"{100 * v:.1f}%", va="center", fontsize=9)
axes[1].set_xlabel("save rate needed to break even (%)"); axes[1].invert_yaxis(); axes[1].set_yticklabels([])
axes[1].set_title("A targeted list pays at half the save rate", loc="left", fontsize=10)
fig.suptitle("£12 a call, 40% margin (assumptions); value at stake measured on 2010-11", x=.01, ha="left", fontsize=8, color="#6b7280")
fig.tight_layout(); fig.savefig(IMG / "24_programmes.png"); plt.show()"""),
    ("md", "## 3. How far down the list to call"),
    ("code", """\
depth = pd.read_csv(IMP / "call_depth.csv")
best = pd.DataFrame(S["best_depth"]).T
print("best depth by save rate (list ranked by value at stake):"); print(best.round(0).to_string())
fig, ax = plt.subplots(figsize=(8, 3.6))
for s, c in zip([0.05, 0.10, 0.20], [MUTED, ACCENT, INK]):
    q = depth[depth.save_rate == s]
    ax.plot(q.n_called, q.net_contribution / 1000, color=c, lw=1.8)
    b = S["best_depth"][str(s)]
    ax.plot(b["n_called"], b["net_contribution"] / 1000, "o", color=c, ms=5)
    ax.annotate(f"save rate {s:.0%}: best at {b['n_called']:,.0f} calls, £{b['net_contribution'] / 1000:,.1f}k",
                (b["n_called"], b["net_contribution"] / 1000), xytext=(6, 4), textcoords="offset points", fontsize=8, color=c)
ax.axhline(0, color=INK, lw=.6); ax.axvline(850, color=MUTED, lw=.6, ls=":")
ax.text(860, ax.get_ylim()[0] * .8 if ax.get_ylim()[0] < 0 else 1, "850 calls", fontsize=8, color="#6b7280")
ax.set_xlabel("customers called, highest value at stake first"); ax.set_ylabel("net contribution (£k)")
ax.set_title("How deep to call depends on the save rate, which nobody has measured yet", loc="left", fontsize=10)
fig.tight_layout(); fig.savefig(IMG / "25_call_depth.png"); plt.show()"""),
    ("code", """\
sens = pd.read_csv(IMP / "sensitivity.csv")
grid = sens.pivot_table(index=["call_cost_gbp", "gross_margin"], columns="save_rate", values="net_contribution")
print("top 850 by value, net contribution (£) by call cost, margin and save rate:"); print(grid.round(0).to_string())
be = sens.drop_duplicates(["call_cost_gbp", "gross_margin"]).pivot(index="call_cost_gbp", columns="gross_margin", values="breakeven_save_rate")
print("\\nbreak-even save rate:"); print((100 * be).round(1).to_string())"""),
    ("md", """\
**Measuring the save rate.** Split the top 850 at random into called and not called. Without calls the list is expected
to churn at the mean model risk; the table shows how often a 425 / 425 split would detect each save rate (two-sided,
α = 0.05) and how many customers per arm 80% power needs."""),
    ("code", """\
pw = pd.read_csv(IMP / "holdout_power.csv")
print(f"expected churn on the top 850 without calls: {S['top850_expected_churn_pct']:.1f}%")
print(pw.round(3).to_string(index=False))"""),
    ("md", """\
## 4. Christmas buyers: do they come back on their own?

Day 2 found that Sep–Nov joiners stall after 90 days and come back the next season. If customers who buy almost only
in Sep–Dec reliably return in the autumn, a January call to them is wasted. Test on history: among the 10 Dec 2010
churners, did Christmas buyers (q4 share ≥ 0.75) come back in Sep–Nov 2011 more often than everyone else?"""),
    ("code", """\
seas = pd.read_csv(IMP / "seasonal_buyers.csv")
print(seas.round(1).to_string(index=False))
n = seas.churners_dec_2010.values
k = np.round(seas.came_back_sep_nov_2011_pct.values / 100 * n).astype(int)
z, p = proportions_ztest(k, n)
print(f"\\ncame back in Sep–Nov 2011: {k[0]}/{n[0]} vs {k[1]}/{n[1]}, two-proportion z = {z:.2f}, p = {p:.3f}")
print(f"Christmas buyers on today's top-850 list: {S['seasonal_on_top850']}, £{S['seasonal_stake_on_top850']:,.0f} at stake")"""),
    ("md", "## 5. A second-order programme for new customers"),
    ("code", 'show("08_second_order_value.sql")'),
    ("code", """\
so = pd.read_csv(IMP / "second_order_by_band.csv", index_col="first_band")
print(so.round(1).to_string())
lo, hi = S["second_order_value_mean_ci"]
print(f"\\n2010 joiners: {S['new_cohort_customers']:,}; reordered within 90 days: {S['new_repeat_90_pct']:.1f}%")
print(f"new customers today (first order in the last 90 days, no second order yet): {S['new_customers_live']}; "
      f"new customers in the last 365 days: {S['new_customers_last_365']:,}")
print(f"value of a second order for today's new customers: £{S['second_order_value_mean']:,.0f} on average (95% CI £{lo:,.0f}–£{hi:,.0f})")
print(f"break-even: {S['second_order_breakeven_pct']:.2f}% extra second orders at £1 per email and 40% margin")
print(pd.read_csv(IMP / "second_order_programme.csv").round(0).to_string(index=False))

fig, ax = plt.subplots(figsize=(8, 3.4))
x = np.arange(5)
ax.bar(x - .2, so.rev_repeat, .4, color=ACCENT, label="second order within 90 days")
ax.bar(x + .2, so.rev_no_repeat, .4, color=MUTED, label="no second order by day 90")
for i, r in enumerate(so.itertuples()):
    ax.annotate(f"+£{r.second_order_value:,.0f}", (i - .2, r.rev_repeat + 60), ha="center", fontsize=8, color=ACCENT)
lo_e = [0] + so.first_net_max.tolist()[:-1]
ax.set_xticks(x, [f"£{l:,.0f}–{h:,.0f}" if b < 5 else f"over £{l:,.0f}" for b, l, h in zip(so.index, lo_e, so.first_net_max)], fontsize=8)
ax.set_xlabel("first-order value band"); ax.set_ylabel("net revenue, next 365 days (£)")
ax.set_title("2010 joiners: an early second order goes with £800–2,800 more in the first year", loc="left", fontsize=10)
ax.legend(frameon=False, fontsize=8)
fig.tight_layout(); fig.savefig(IMG / "26_second_order_value.png"); plt.show()"""),
    ("md", """\
## What this changes

- **A save is not worth a year of spend.** Measured on the same Dec–Mar window a year earlier, a customer who came
  back brought £0.59 more net revenue over the next year per £1 of prior spend than one who went quiet, if they spent
  over £2,064, and £2.24 more if they spent under £251. On today's list that puts the value at stake at £1.70m (95% CI
  £1.54m–£1.86m) instead of Day 4's £1.96m; finer strata give £1.92m and last year's churn level £2.08m, so the honest
  range is about £1.5m–£2.1m.
- **Targeting halves the save rate a call needs.** The top 850 by risk × value of a save hold £622,836 at stake (95% CI
  £556,007–£709,330), £733 per call against £399 for calling all 4,250 and £306 for the 850 riskiest. The programme
  breaks even if calls keep 4.1% of would-be churners, against 7.5% for calling everyone and 9.8% for a risk-only
  list. Re-ranking by value of a save moves 130 names and adds £10,964 at stake, so Day 4's list was already close.
- **Calling everyone buys little.** At a 10% save rate the other 3,400 calls add £2,143 of contribution for £40,800
  of call time.
- **The right depth is unknown until the save rate is measured.** It is 432 calls at 5%, 2,870 at 10% and 4,079 at
  20%. The first step is a holdout test on the top of the list, not a full roll-out.
- **Christmas buyers are not coming back on their own.** Among Dec 2010 churners, 32.3% of Christmas buyers ordered
  in Sep–Nov 2011 against 29.3% of everyone else (p = 0.100). The 156 on today's top 850 (£111,225 at stake) stay on
  the list.
- **A second-order email is cheap to justify.** An early second order goes with £1,353 more first-year revenue for
  today's 371 new customers (95% CI £1,166–£1,587). That is an upper bound, because customers who reorder early
  were keener to begin with, but even so the email pays at 0.18% extra second orders. 1,565 customers joined in the
  last year, so this is a standing programme, not a one-off."""),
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


NOTEBOOKS = {"01_data_quality": NB01, "02_eda": NB02, "03_sql_deep_dive": NB03, "04_churn_model": NB04, "05_dashboard": NB05, "06_impact": NB06}

if __name__ == "__main__":
    filt = sys.argv[1] if len(sys.argv) > 1 else ""
    for name, cells in NOTEBOOKS.items():
        if filt in name:
            build(name, cells)
