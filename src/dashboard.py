"""Build the retention "lab notebook" page: one self-contained HTML file from the dashboard marts.

Run:  python src/dashboard.py [--out dashboard/retention_lab_notebook.html]

Steps: build the marts (dashboard/marts.sql) on the clean tables, run tie-out checks against the clean tables,
the Day 3 SQL files and the Day 4 model outputs, export the marts as CSV (data/output/dashboard/), and only if
every check passes write the page. Observable Plot 0.6.16 and d3 7.9.0 (ISC) and the two typefaces
(IBM Plex Mono, Source Serif 4; SIL OFL) are inlined from dashboard/vendor, so the page makes no external requests.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data" / "clean"
MODEL = ROOT / "data" / "model"
OUT_CSV = ROOT / "data" / "output" / "dashboard"
VENDOR = ROOT / "dashboard" / "vendor"
SNAPSHOT = "2011-12-10"          # the day after the last transaction; the date the churn list was scored
SEG_ORDER = ["Champions", "Loyal", "New", "Promising", "Needs attention", "Cannot lose", "At risk",
             "Hibernating", "Lost"]


def sql(name: str) -> str:
    return (ROOT / "sql" / name).read_text().rstrip().rstrip(";")


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    # One thread: DuckDB adds floating-point sums in a different order on each parallel run, which moved
    # cohort revenue in the 11th decimal between rebuilds. The data is small, so this costs nothing.
    con.execute("SET threads = 1")
    for t in ["orders", "customers"]:
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet('{(CLEAN / t).as_posix()}.parquet')")
    con.execute((ROOT / "sql" / "00_order_days.sql").read_text())
    con.execute(f"CREATE TABLE rfm_now AS {sql('03_rfm.sql')}", {"snapshot": SNAPSHOT})
    con.execute(f"""CREATE TABLE risk AS SELECT * FROM read_csv('{(MODEL / 'churn_risk_2011-12-10.csv').as_posix()}',
                    types={{'customer_id': 'VARCHAR'}})""")
    con.execute((ROOT / "dashboard" / "marts.sql").read_text())
    return con


MARTS = ["mart_cohort_grid", "mart_retention_curve", "mart_cohort_summary", "mart_customers", "mart_segments",
         "mart_call_curve"]


def load(con) -> tuple[dict[str, pd.DataFrame], list[tuple[str, bool, str]]]:
    m = {t: con.sql(f"SELECT * FROM {t}").df() for t in MARTS}
    m["calibration"] = pd.read_csv(MODEL / "calibration_test_2011-09-01.csv")
    g = m["mart_cohort_grid"]

    # independent references, computed without the marts or the order_days view where possible
    first_orders = con.sql("""
        SELECT customer_id, CAST(date_trunc('month', MIN(invoice_ts)) AS DATE) AS cohort
        FROM orders WHERE counts_as_order GROUP BY customer_id""").df()
    in_range = pd.to_datetime(first_orders.cohort).between("2010-01-01", "2011-11-01")
    sq01 = con.sql(sql("01_cohort_retention.sql")).df()
    sq02 = con.sql(sql("02_revenue_retention.sql")).df()
    j1 = g.merge(sq01, on=["cohort_month", "month_k"], how="inner", suffixes=("", "_sql"))
    j2 = g.merge(sq02, on=["cohort_month", "month_k"], how="inner", suffixes=("", "_sql"))
    before = con.execute(f"""SELECT COUNT(DISTINCT customer_id) AS n,
              SUM(net_value) FILTER (WHERE invoice_ts >= TIMESTAMP '{SNAPSHOT}' - INTERVAL 365 DAY) AS net365
              FROM orders WHERE counts_as_order AND invoice_ts < TIMESTAMP '{SNAPSHOT}'""").fetchone()
    risk_csv = pd.read_csv(MODEL / "churn_risk_2011-12-10.csv")
    cust = m["mart_customers"]
    curve = m["mart_call_curve"].set_index(["ranking", "n_called"])
    seg = m["mart_segments"].set_index("segment")

    ties = [
        ("cohort sizes = customers whose first order is Jan 2010 - Nov 2011 (orders table)",
         int(g.drop_duplicates("cohort_month").cohort_size.sum()) == int(in_range.sum()),
         f"{int(g.drop_duplicates('cohort_month').cohort_size.sum()):,} vs {int(in_range.sum()):,}"),
        ("every non-zero cohort cell = sql/01 (active customers and retention %)",
         len(j1) == len(sq01) == int((g.active_customers > 0).sum())
         and (j1.active_customers == j1.active_customers_sql).all()
         and (j1.retention_pct == j1.retention_pct_sql).all(),
         f"{len(j1)} of {len(sq01)} cells"),
        ("cumulative revenue per customer = sql/02 on every cell",
         len(j2) == len(sq02) == len(g)
         and (j2.cum_revenue_per_customer - j2.cum_revenue_per_customer_sql).abs().max() < 1e-6,
         f"{len(j2)} cells, max diff below £0.000001"),
        ("month-1 size-weighted retention = 20.9% (Day 3 notebook)",
         float(m["mart_retention_curve"].set_index("month_k").retention_pct[1]) == 20.9,
         f"{m['mart_retention_curve'].set_index('month_k').retention_pct[1]}%"),
        (f"customer register = customers with an order before {SNAPSHOT} (orders table)",
         len(cust) == before[0] and cust.customer_id.is_unique, f"{len(cust):,} vs {before[0]:,}"),
        ("segment 12-month net revenue = orders table, 365 days before the snapshot",
         abs(seg.net_365.sum() - before[1]) < 0.01, f"£{seg.net_365.sum():,.2f} vs £{before[1]:,.2f}"),
        ("scored customers and expected spend lost = notebook 04 risk list",
         int(cust.churn_risk.notna().sum()) == len(risk_csv)
         and abs(seg.expected_spend_lost.sum() - risk_csv.expected_spend_lost.sum()) < 1.0,
         f"{int(cust.churn_risk.notna().sum()):,} customers, £{seg.expected_spend_lost.sum():,.0f} vs "
         f"£{risk_csv.expected_spend_lost.sum():,.0f}"),
        ("850 calls ranked by risk x spend reach 47.1% of expected spend lost (Day 4 notebook)",
         round(float(curve.loc[("risk x spend", 850), "pct_reached"]), 1) == 47.1,
         f"{curve.loc[('risk x spend', 850), 'pct_reached']:.2f}%"),
        ("calibration deciles cover the 5,216 test customers (Day 4)",
         int(m["calibration"].customers.sum()) == 5216, f"{int(m['calibration'].customers.sum()):,}"),
        ("segments are the nine RFM segments and shares add to 100%",
         set(seg.index) == set(SEG_ORDER) and abs(seg.pct_customers.sum() - 100) < 0.3,
         f"{len(seg)} segments, {seg.pct_customers.sum():.1f}%"),
    ]
    return m, ties


def headline_numbers(m: dict[str, pd.DataFrame]) -> dict:
    rc = m["mart_retention_curve"].set_index("month_k")
    seg = m["mart_segments"].set_index("segment")
    cc = m["mart_call_curve"].set_index(["ranking", "n_called"])
    cal = m["calibration"]
    cust = m["mart_customers"]
    summ = m["mart_cohort_summary"]
    low_k = int(rc.retention_pct.loc[1:11].idxmin())
    scored = int(cust.churn_risk.notna().sum())
    top_n = int(round(scored * 0.2 / 25) * 25)
    return {
        "customers": len(cust), "scored": scored, "cohorts": len(summ),
        "new_customers": int(summ.cohort_size.sum()),
        "m1": rc.retention_pct[1], "low_k": low_k, "low": rc.retention_pct[low_k], "m12": rc.retention_pct[12],
        "rev_m0": round(float(m["mart_cohort_grid"].query("month_k == 0").pipe(
            lambda d: d.revenue.sum() / d.cohort_size.sum())), 2),
        "champ_pct": seg.loc["Champions", "pct_customers"], "champ_rev": seg.loc["Champions", "pct_net_365"],
        "lost_pct": seg.loc["Lost", "pct_customers"],
        "champ_risk": seg.loc["Champions", "pct_spend_at_risk"],
        "loyal_risk": seg.loc["Loyal", "pct_spend_at_risk"],
        "spend_at_risk": float(seg.expected_spend_lost.sum()),
        "top_n": top_n,
        "reach_value": float(cc.loc[("risk x spend", top_n), "pct_reached"]),
        "reach_risk": float(cc.loc[("risk alone", top_n), "pct_reached"]),
        "cal_pred": round(float((cal.predicted * cal.customers).sum() / cal.customers.sum()), 1),
        "cal_obs": round(float((cal.observed * cal.customers).sum() / cal.customers.sum()), 1),
        "best_m12": summ.dropna(subset=["m12"]).sort_values("m12").iloc[-1][["cohort_month", "m12"]].tolist(),
        "worst_m12": summ.dropna(subset=["m12"]).sort_values("m12").iloc[0][["cohort_month", "m12"]].tolist(),
    }


def payload(m: dict[str, pd.DataFrame]) -> dict:
    lab = lambda s: pd.to_datetime(s).dt.strftime("%Y-%m")   # noqa: E731
    g = m["mart_cohort_grid"].assign(c=lambda d: lab(d.cohort_month))
    s = m["mart_cohort_summary"].assign(c=lambda d: lab(d.cohort_month))
    cust = m["mart_customers"]
    cols = ["customer_id", "segment", "r", "f", "m", "recency_days", "order_days_365", "net_365", "country",
            "churn_risk", "expected_spend_lost"]
    rows = [[None if pd.isna(v) else (round(float(v), 4) if isinstance(v, float) else
                                      int(v) if hasattr(v, "item") and not isinstance(v, str) else v)
             for v in r] for r in cust[cols].itertuples(index=False)]
    seg = m["mart_segments"].set_index("segment").reindex(SEG_ORDER).reset_index()
    return {
        "grid": g[["c", "month_k", "cohort_size", "active_customers", "retention_pct",
                   "cum_revenue_per_customer"]].round(2).values.tolist(),
        "curve": m["mart_retention_curve"][["month_k", "retention_pct", "cohorts", "customers"]].values.tolist(),
        "summary": s[["c", "cohort_size", "m1", "m3", "m6", "m12", "cum_rev_12"]].round(1)
                     .astype(object).where(s[["c", "cohort_size", "m1", "m3", "m6", "m12", "cum_rev_12"]].notna(), None)
                     .values.tolist(),
        "segments": seg[["segment", "customers", "pct_customers", "pct_net_365", "pct_spend_at_risk",
                         "median_recency", "scored", "mean_risk", "expected_spend_lost", "net_365"]]
                       .round(4).astype(object).where(seg.notna(), None).values.tolist(),
        "custCols": cols, "customers": rows,
        "call": m["mart_call_curve"][["ranking", "n_called", "pct_called", "pct_reached"]].values.tolist(),
        "calibration": m["calibration"].values.tolist(),
    }


def fonts_css() -> str:
    faces = [("IBM Plex Mono", 400, "normal", "ibm-plex-mono-latin-400-normal.woff2"),
             ("IBM Plex Mono", 500, "normal", "ibm-plex-mono-latin-500-normal.woff2"),
             ("IBM Plex Mono", 600, "normal", "ibm-plex-mono-latin-600-normal.woff2"),
             ("Source Serif 4", 400, "normal", "source-serif-4-latin-400-normal.woff2"),
             ("Source Serif 4", 400, "italic", "source-serif-4-latin-400-italic.woff2"),
             ("Source Serif 4", 600, "normal", "source-serif-4-latin-600-normal.woff2")]
    out = []
    for fam, w, style, f in faces:
        b64 = base64.b64encode((VENDOR / "fonts" / f).read_bytes()).decode()
        out.append(f'@font-face{{font-family:"{fam}";font-weight:{w};font-style:{style};font-display:swap;'
                   f'src:url(data:font/woff2;base64,{b64}) format("woff2")}}')
    return "\n".join(out)


def fmt_month(d) -> str:
    return pd.Timestamp(d).strftime("%b %Y")


def build_html(m, ties, h) -> str:
    data = json.dumps(payload(m), separators=(",", ":"))
    d3 = (VENDOR / "d3-7.9.0.min.js").read_text()
    plot = (VENDOR / "plot-0.6.16.umd.min.js").read_text()
    tie_rows = "".join(f"<tr><td>{n}</td><td class='num'>{v}</td><td>{'ties' if ok else 'FAILS'}</td></tr>"
                       for n, ok, v in ties)
    tpl = (ROOT / "dashboard" / "template.html").read_text()
    repl = {
        "{{FONTS}}": fonts_css(), "{{TIES}}": tie_rows,
        "{{N_TIES}}": str(len(ties)),
        "{{CUSTOMERS}}": f"{h['customers']:,}", "{{SCORED}}": f"{h['scored']:,}", "{{COHORTS}}": str(h["cohorts"]),
        "{{NEW_CUSTOMERS}}": f"{h['new_customers']:,}",
        "{{M1}}": f"{h['m1']:.1f}", "{{LOW_K}}": str(h["low_k"]), "{{LOW}}": f"{h['low']:.1f}",
        "{{M12}}": f"{h['m12']:.1f}", "{{REV_M0}}": f"{h['rev_m0']:,.0f}",
        "{{CHAMP_PCT}}": f"{h['champ_pct']:.1f}", "{{CHAMP_REV}}": f"{h['champ_rev']:.1f}",
        "{{LOST_PCT}}": f"{h['lost_pct']:.1f}", "{{CHAMP_RISK}}": f"{h['champ_risk']:.1f}",
        "{{LOYAL_RISK}}": f"{h['loyal_risk']:.1f}", "{{SPEND_AT_RISK}}": f"{h['spend_at_risk']:,.0f}",
        "{{TOP_N}}": f"{h['top_n']:,}", "{{REACH_VALUE}}": f"{h['reach_value']:.1f}",
        "{{REACH_RISK}}": f"{h['reach_risk']:.1f}", "{{CAL_PRED}}": f"{h['cal_pred']:.1f}",
        "{{CAL_OBS}}": f"{h['cal_obs']:.1f}",
        "{{BEST_M12_C}}": fmt_month(h["best_m12"][0]), "{{BEST_M12}}": f"{h['best_m12'][1]:.1f}",
        "{{WORST_M12_C}}": fmt_month(h["worst_m12"][0]), "{{WORST_M12}}": f"{h['worst_m12'][1]:.1f}",
    }
    for k, v in repl.items():
        tpl = tpl.replace(k, v)
    rest = tpl.replace("{{D3}}", "").replace("{{PLOT}}", "").replace("{{DATA}}", "")
    assert "{{" not in rest, "unfilled placeholder in template"
    # libraries and data last, so text inside them is never mistaken for a placeholder
    return tpl.replace("{{DATA}}", data).replace("{{D3}}", d3).replace("{{PLOT}}", plot)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "dashboard" / "retention_lab_notebook.html")
    a = ap.parse_args()
    con = connect()
    m, ties = load(con)
    for name, ok, val in ties:
        print(f"[{'ok' if ok else 'FAIL'}] {name}: {val}")
    if not all(ok for _, ok, _ in ties):
        print("tie-out failed: page not written", file=sys.stderr)
        return 1
    OUT_CSV.mkdir(parents=True, exist_ok=True)
    for t in MARTS:
        m[t].to_csv(OUT_CSV / f"{t.removeprefix('mart_')}.csv", index=False)
    h = headline_numbers(m)
    a.out.write_text(build_html(m, ties, h), encoding="utf-8")
    print(f"wrote {a.out.relative_to(ROOT)} ({a.out.stat().st_size / 1024:,.0f} KB); marts -> "
          f"{OUT_CSV.relative_to(ROOT)}/")
    for k, v in h.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
