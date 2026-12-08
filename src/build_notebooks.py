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


NOTEBOOKS = {"01_data_quality": NB01, "02_eda": NB02}

if __name__ == "__main__":
    filt = sys.argv[1] if len(sys.argv) > 1 else ""
    for name, cells in NOTEBOOKS.items():
        if filt in name:
            build(name, cells)
