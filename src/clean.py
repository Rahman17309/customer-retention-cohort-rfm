"""Cleaning pipeline: raw Online Retail II invoice lines -> typed, validated Parquet tables.

Outputs (data/clean/)
- lines.parquet       every kept invoice line, typed, with line_type and flags
- orders.parquet      one row per purchase invoice from a known customer, with returns matched back
- customers.parquet   one row per known customer: country, cohort, orders, net revenue, returns
- quarantine.parquet  every removed raw row with the reason, so nothing disappears silently
- dq_log.csv          every rule, with the rows (and £) it touched
- validation_report.csv  checks on the outputs; the script exits non-zero if any fails

Principles
- Flag, don't drop. Lines are only removed when they are not sales at all (exact duplicates from
  the workbook's overlapping sheets, inventory write-offs, accounting adjustments, test products).
- Every rule is logged with the rows it touched; removed rows keep their reason in quarantine.
- Money is measured on product lines. Postage, fees and manual adjustments are kept and labelled,
  but they are not customer spend and are excluded from monetary value.

Run:  python src/clean.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "online_retail_II.csv"
CLEAN = ROOT / "data" / "clean"

# Complete months only: the export starts on 1 Dec 2009 and stops on 9 Dec 2011.
WINDOW_START = pd.Timestamp("2009-12-01")
WINDOW_END = pd.Timestamp("2011-12-01")  # exclusive; 1-9 Dec 2011 is a partial month
# UCI's workbook has two sheets (2009-2010, 2010-2011) that both contain 1-9 Dec 2010.
OVERLAP = (pd.Timestamp("2010-12-01"), pd.Timestamp("2010-12-10"))

SHIPPING = {"POST", "DOT", "C2"}
FEES_ADJ = {"M", "D", "S", "BANK CHARGES", "AMAZONFEE", "CRUK", "B", "ADJUST", "ADJUST2"}
TEST = {"TEST001", "TEST002"}
COUNTRY_FIX = {"EIRE": "Ireland", "RSA": "South Africa", "USA": "United States",
               "Korea": "South Korea"}
COUNTRY_UNKNOWN = {"Unspecified", "European Community"}


class DQLog:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, rule: str, n: int, action: str, gbp: float | None = None) -> None:
        self.rows.append({"rule_id": f"R{len(self.rows) + 1:02d}", "rule": rule,
                          "rows_affected": int(n),
                          "gbp_affected": None if gbp is None else round(float(gbp), 2),
                          "action": action})

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows)


def value(df: pd.DataFrame) -> pd.Series:
    return df["quantity"] * df["unit_price"]


# ---------------------------------------------------------------- lines
def load(log: DQLog) -> pd.DataFrame:
    df = pd.read_csv(RAW, dtype=str, keep_default_na=False, na_values=[""])
    df.columns = ["invoice", "stock_code", "description", "quantity", "invoice_ts",
                  "unit_price", "customer_id", "country"]
    df.insert(0, "raw_row", np.arange(len(df)))
    # Fingerprint of the line exactly as exported, so duplicate checks survive later normalisation.
    df["src_hash"] = pd.util.hash_pandas_object(df.iloc[:, 1:], index=False).astype("uint64")
    df["quantity"] = df["quantity"].astype(int)
    df["unit_price"] = df["unit_price"].astype(float)
    df["invoice_ts"] = pd.to_datetime(df["invoice_ts"], format="%Y-%m-%d %H:%M:%S")
    # Customer IDs arrive as floats ("13085.0") because the Excel column had blanks.
    df["customer_id"] = (df["customer_id"].astype(float).astype("Int64").astype("string"))
    log.add("Parse quantity (int), unit_price (float), invoice_ts; customer_id '13085.0' -> '13085'",
            len(df), "typed")
    return df


def quarantine(df: pd.DataFrame, mask: pd.Series, reason: str, q: list) -> pd.DataFrame:
    out = df[mask].copy()
    out["reason"] = reason
    q.append(out)
    return df[~mask].copy()


def clean_lines(df: pd.DataFrame, log: DQLog) -> tuple[pd.DataFrame, pd.DataFrame]:
    q: list[pd.DataFrame] = []
    src_cols = ["invoice", "stock_code", "description", "quantity", "invoice_ts",
                "unit_price", "customer_id", "country"]

    dup = df.duplicated(subset=src_cols, keep="first")
    in_overlap = df["invoice_ts"].between(*OVERLAP, inclusive="left")
    m = dup & in_overlap
    log.add("Exact duplicate line inside 1-9 Dec 2010 (the two workbook sheets overlap)",
            m.sum(), "removed -> quarantine", value(df[m]).sum())
    df = quarantine(df, m, "duplicate: workbook sheet overlap 1-9 Dec 2010", q)
    dup = df.duplicated(subset=src_cols, keep="first")
    log.add("Exact duplicate line elsewhere (same invoice, item, qty, price, minute)",
            dup.sum(), "removed -> quarantine (first copy kept)", value(df[dup]).sum())
    df = quarantine(df, dup, "duplicate: repeated identical line", q)

    m = df["invoice"].str.startswith("A")
    log.add("Invoice prefix 'A': bad-debt accounting adjustments (no customer)", m.sum(),
            "removed -> quarantine", value(df[m]).sum())
    df = quarantine(df, m, "accounting adjustment (bad debt)", q)

    lower = df["stock_code"].ne(df["stock_code"].str.upper())
    df["stock_code"] = df["stock_code"].str.upper().str.strip()
    log.add("Stock code in lower case (e.g. '85123a' vs '85123A')", lower.sum(),
            "upper-cased so one product has one code")

    m = df["stock_code"].isin(TEST)
    log.add("Test products (TEST001, TEST002)", m.sum(), "removed -> quarantine",
            value(df[m]).sum())
    df = quarantine(df, m, "test product", q)

    df["is_cancellation"] = df["invoice"].str.startswith("C")
    m = (~df["is_cancellation"]) & (df["quantity"] < 0)
    log.add("Negative quantity on a normal invoice (stock write-off: 'damaged', 'check', '?')",
            m.sum(), "removed -> quarantine (inventory movement, not a sale)")
    df = quarantine(df, m, "inventory adjustment: negative qty on a sales invoice", q)

    m = df["customer_id"].isna() & df["unit_price"].eq(0)
    log.add("Zero price and no customer (stock found / relabelled lines)", m.sum(),
            "removed -> quarantine (inventory movement, not a sale)")
    df = quarantine(df, m, "inventory adjustment: zero price, no customer", q)

    m = df["is_cancellation"] & (df["quantity"] > 0)
    log.add("Cancellation invoice with positive quantity (a manual credit-note line)", m.sum(),
            "kept as exported (non-product line, no customer)")

    # Line types: money is measured on products only.
    code = df["stock_code"]
    df["line_type"] = np.select(
        [code.isin(SHIPPING), code.isin(FEES_ADJ), code.str.startswith("GIFT_0001")],
        ["shipping", "fee_or_adjustment", "gift_voucher"], default="product")
    for lt in ["shipping", "fee_or_adjustment", "gift_voucher"]:
        m = df["line_type"].eq(lt)
        log.add(f"Non-product line labelled '{lt}'", m.sum(),
                "kept, excluded from product revenue", value(df[m]).sum())

    m = df["unit_price"].eq(0)
    df["flag_zero_price"] = m
    log.add("Zero unit price on a customer line (free samples / replacements)", m.sum(),
            "flagged, kept (adds units, no revenue)")

    # Descriptions: strip spaces, fill blanks from the code's most common description.
    df["description"] = df["description"].str.strip()
    blank = df["description"].isna()
    modal = (df.dropna(subset=["description"]).groupby("stock_code")["description"]
             .agg(lambda s: s.value_counts().index[0]))
    df.loc[blank, "description"] = df.loc[blank, "stock_code"].map(modal)
    log.add("Blank description", blank.sum(),
            f"filled from the code's most common description ({df['description'].isna().sum()} left blank)")
    n_desc = df.groupby("stock_code")["description"].nunique()
    log.add("Stock codes with more than one description (renames, typos)", (n_desc > 1).sum(),
            "kept; product_name = most common description per code")
    df["product_name"] = df["stock_code"].map(modal).fillna(df["description"])

    # Invoice-level time: an invoice can straddle a minute boundary.
    n_ts = df.groupby("invoice")["invoice_ts"].nunique()
    log.add("Invoices whose lines carry two different timestamps", (n_ts > 1).sum(),
            "invoice_ts set to the invoice's first timestamp")
    df["invoice_ts"] = df.groupby("invoice")["invoice_ts"].transform("min")

    # Countries.
    fixed = df["country"].isin(COUNTRY_FIX)
    df["country"] = df["country"].replace(COUNTRY_FIX)
    log.add("Country codes as exported ('EIRE', 'RSA', 'USA', 'Korea')", fixed.sum(),
            "renamed to the country name")
    unk = df["country"].isin(COUNTRY_UNKNOWN)
    log.add("Country 'Unspecified' or 'European Community'", unk.sum(),
            "kept; customer country set to 'Unknown' unless known from other invoices")

    df["is_guest"] = df["customer_id"].isna()
    log.add("No customer ID (guest checkout or unregistered account)", df["is_guest"].sum(),
            "kept in revenue totals, excluded from customer analyses",
            value(df[df["is_guest"] & df["line_type"].eq("product")]).sum())

    df["month"] = df["invoice_ts"].dt.to_period("M").dt.to_timestamp()
    df["in_window"] = (df["invoice_ts"] >= WINDOW_START) & (df["invoice_ts"] < WINDOW_END)
    log.add("Outside the complete-month window Dec 2009 - Nov 2011 (1-9 Dec 2011)",
            (~df["in_window"]).sum(), "in_window = False (kept; outcome window only)")

    df["line_value"] = value(df).round(2)
    quar = pd.concat(q, ignore_index=True)
    return df.reset_index(drop=True), quar


# ---------------------------------------------------------------- returns matching
def match_returns(lines: pd.DataFrame, log: DQLog) -> pd.DataFrame:
    """Attach each customer product cancellation to the purchase it most likely reverses:
    the latest earlier invoice of the same customer for the same stock code."""
    lines["matched_invoice"] = pd.Series(pd.NA, index=lines.index, dtype="string")
    known = ~lines["is_guest"] & lines["line_type"].eq("product")
    canc = lines[known & lines["is_cancellation"]].sort_values("invoice_ts")
    buys = (lines[known & ~lines["is_cancellation"]]
            .groupby(["customer_id", "stock_code", "invoice"], as_index=False)["invoice_ts"].min()
            .rename(columns={"invoice": "buy_invoice", "invoice_ts": "buy_ts"})
            .sort_values("buy_ts"))
    m = pd.merge_asof(canc[["invoice_ts", "customer_id", "stock_code"]].reset_index(),
                      buys, left_on="invoice_ts", right_on="buy_ts",
                      by=["customer_id", "stock_code"], direction="backward")
    m = m.set_index("index")
    lines.loc[m.index, "matched_invoice"] = m["buy_invoice"].astype("string")
    unmatched = lines.index.isin(m.index[m["buy_invoice"].isna()])
    lines["flag_return_unmatched"] = unmatched
    matched = m["buy_invoice"].notna()
    log.add("Customer product cancellations matched to the latest earlier purchase of the same item",
            matched.sum(), "returned value attributed to that purchase invoice",
            lines.loc[m.index[matched], "line_value"].sum())
    log.add("Customer product cancellations with no earlier purchase in the data "
            "(bought before Dec 2009, or under another account)", unmatched.sum(),
            "flagged; excluded from customer net revenue", lines.loc[unmatched, "line_value"].sum())
    other = ~lines["is_guest"] & lines["is_cancellation"] & lines["line_type"].ne("product")
    log.add("Customer credits on non-product lines (discounts, postage refunds, manual credits)",
            other.sum(), "kept, excluded from product revenue", lines.loc[other, "line_value"].sum())
    return lines


# ---------------------------------------------------------------- orders & customers
def build_orders(lines: pd.DataFrame, log: DQLog) -> pd.DataFrame:
    known = lines[~lines["is_guest"]]
    buy = known[~known["is_cancellation"]]
    prod = buy[buy["line_type"].eq("product")]
    orders = (buy.groupby("invoice")
              .agg(customer_id=("customer_id", "first"), n_customer_ids=("customer_id", "nunique"),
                   invoice_ts=("invoice_ts", "min"), country=("country", "first"))
              .join(prod.groupby("invoice").agg(gross_value=("line_value", "sum"),
                                                n_lines=("stock_code", "size"),
                                                n_products=("stock_code", "nunique"),
                                                units=("quantity", "sum")))
              .join(buy[buy["line_type"].eq("shipping")].groupby("invoice")["line_value"].sum()
                    .rename("shipping_value")))
    ret = (known[known["matched_invoice"].notna()].groupby("matched_invoice")["line_value"].sum()
           .rename("returned_value"))
    orders = orders.join(ret)
    for c in ["gross_value", "n_lines", "n_products", "units", "shipping_value", "returned_value"]:
        orders[c] = orders[c].fillna(0)
    orders[["n_lines", "n_products", "units"]] = orders[["n_lines", "n_products", "units"]].astype(int)
    orders["returned_value"] = -orders["returned_value"]          # positive £ returned
    orders["net_value"] = (orders["gross_value"] - orders["returned_value"]).round(2)
    orders["gross_value"] = orders["gross_value"].round(2)
    orders["returned_value"] = orders["returned_value"].round(2)
    orders["month"] = orders["invoice_ts"].dt.to_period("M").dt.to_timestamp()
    orders["in_window"] = (orders["invoice_ts"] >= WINDOW_START) & (orders["invoice_ts"] < WINDOW_END)

    no_prod = orders["gross_value"].le(0)
    reversed_ = ~no_prod & orders["net_value"].le(0)
    orders["is_reversed"] = reversed_
    orders["counts_as_order"] = ~no_prod & ~reversed_
    log.add("Purchase invoices with no product value (postage-only, samples, zero price)",
            no_prod.sum(), "counts_as_order = False")
    log.add("Purchase invoices fully reversed by later cancellations (net value <= 0)",
            reversed_.sum(), "is_reversed = True, counts_as_order = False",
            orders.loc[reversed_, "gross_value"].sum())
    return orders.reset_index().sort_values(["invoice_ts", "invoice"]).reset_index(drop=True)


def build_customers(lines: pd.DataFrame, orders: pd.DataFrame, log: DQLog) -> pd.DataFrame:
    known = lines[~lines["is_guest"]]
    # Country: most common known country across the customer's lines.
    c = known[~known["country"].isin(COUNTRY_UNKNOWN)]
    country = (c.groupby(["customer_id", "country"]).size().rename("n").reset_index()
               .sort_values(["customer_id", "n", "country"], ascending=[True, False, True])
               .drop_duplicates("customer_id").set_index("customer_id")["country"])
    multi = c.groupby("customer_id")["country"].nunique()
    log.add("Customers seen with more than one country", (multi > 1).sum(),
            "country = the one on most of their lines")

    o = orders[orders["counts_as_order"]]
    cust = (o.groupby("customer_id")
            .agg(first_order_ts=("invoice_ts", "min"), last_order_ts=("invoice_ts", "max"),
                 n_orders=("invoice", "nunique"), gross_value=("gross_value", "sum"),
                 returned_value=("returned_value", "sum"), net_value=("net_value", "sum")))
    cust["country"] = cust.index.map(country).fillna("Unknown")
    cust["cohort_month"] = cust["first_order_ts"].dt.to_period("M").dt.to_timestamp()
    cust["first_order_in_window"] = cust["first_order_ts"] < WINDOW_END
    for col in ["gross_value", "returned_value", "net_value"]:
        cust[col] = cust[col].round(2)
    all_ids = known["customer_id"].unique()
    no_order = len(set(all_ids) - set(cust.index))
    log.add("Customer IDs with no counted order (only cancellations, reversed or zero-value invoices)",
            no_order, "not in customers table (no purchase to retain)")
    log.add("Customers whose first order is 1-9 Dec 2011 (after the window)",
            (~cust["first_order_in_window"]).sum(), "first_order_in_window = False")
    return cust.reset_index().sort_values("customer_id").reset_index(drop=True)


# ---------------------------------------------------------------- validation
def validate(raw_n: int, raw: pd.DataFrame, lines: pd.DataFrame, quar: pd.DataFrame,
             orders: pd.DataFrame, cust: pd.DataFrame) -> pd.DataFrame:
    checks = []

    def chk(name, passed, detail=""):
        checks.append({"check": name, "passed": bool(passed), "detail": str(detail)})

    chk("Row conservation: kept lines + quarantine = raw rows", len(lines) + len(quar) == raw_n,
        f"{len(lines):,} + {len(quar):,} = {len(lines) + len(quar):,} vs {raw_n:,}")
    chk("Every raw row appears exactly once (by raw_row)",
        pd.concat([lines["raw_row"], quar["raw_row"]]).is_unique)
    chk("No exact duplicate lines remain (as exported)", lines["src_hash"].is_unique)
    chk("All product cancellation lines have negative quantity",
        lines.loc[lines["is_cancellation"] & lines["line_type"].eq("product"), "quantity"].lt(0).all())
    chk("All sales lines have positive quantity",
        lines.loc[~lines["is_cancellation"], "quantity"].gt(0).all())
    chk("No negative unit prices", lines["unit_price"].ge(0).all())
    chk("Customer IDs are 5-digit numbers", lines["customer_id"].dropna().str.fullmatch(r"\d{5}").all())
    chk("Orders: one row per invoice", orders["invoice"].is_unique)
    chk("Orders: one customer per invoice", orders["n_customer_ids"].eq(1).all(),
        f"{orders['n_customer_ids'].gt(1).sum()} invoices with >1 customer")
    known_buy_prod = lines[~lines["is_guest"] & ~lines["is_cancellation"]
                           & lines["line_type"].eq("product")]["line_value"].sum()
    chk("Orders gross value ties to sales product lines (known customers)",
        abs(orders["gross_value"].sum() - known_buy_prod) < 1,
        f"{orders['gross_value'].sum():,.2f} vs {known_buy_prod:,.2f}")
    matched = -lines.loc[lines["matched_invoice"].notna(), "line_value"].sum()
    chk("Orders returned value ties to matched cancellation lines",
        abs(orders["returned_value"].sum() - matched) < 1,
        f"{orders['returned_value'].sum():,.2f} vs {matched:,.2f}")
    o = orders[orders["counts_as_order"]]
    chk("Customers net value ties to counted orders", abs(cust["net_value"].sum() - o["net_value"].sum()) < 1)
    chk("Customers n_orders ties to counted orders", cust["n_orders"].sum() == len(o))
    chk("Counted orders all have positive net value", o["net_value"].gt(0).all())
    chk("first_order_ts <= last_order_ts", (cust["first_order_ts"] <= cust["last_order_ts"]).all())
    chk("Every customer has a known country or 'Unknown'", cust["country"].notna().all(),
        f"{cust['country'].eq('Unknown').sum()} Unknown")
    chk("Data spans 1 Dec 2009 - 9 Dec 2011",
        lines["invoice_ts"].min() >= pd.Timestamp("2009-12-01")
        and lines["invoice_ts"].max() < pd.Timestamp("2011-12-10"))
    return pd.DataFrame(checks)


def main() -> int:
    CLEAN.mkdir(parents=True, exist_ok=True)
    log = DQLog()
    raw = load(log)
    raw_n = len(raw)
    lines, quar = clean_lines(raw, log)
    lines = match_returns(lines, log)
    orders = build_orders(lines, log)
    cust = build_customers(lines, orders, log)
    val = validate(raw_n, raw, lines, quar, orders, cust)

    lines.drop(columns=["src_hash"]).to_parquet(CLEAN / "lines.parquet", index=False)
    orders.to_parquet(CLEAN / "orders.parquet", index=False)
    cust.to_parquet(CLEAN / "customers.parquet", index=False)
    quar.drop(columns=["src_hash"]).to_parquet(CLEAN / "quarantine.parquet", index=False)
    log.frame().to_csv(CLEAN / "dq_log.csv", index=False)
    val.to_csv(CLEAN / "validation_report.csv", index=False)

    print(log.frame().to_string(index=False, max_colwidth=70))
    print()
    print(val.to_string(index=False, max_colwidth=70))
    print(f"\nlines {len(lines):,} | quarantine {len(quar):,} | orders {len(orders):,} "
          f"(counted {orders['counts_as_order'].sum():,}) | customers {len(cust):,}")
    failed = (~val["passed"]).sum()
    if failed:
        print(f"\n{failed} validation check(s) FAILED")
        return 1
    print(f"\nall {len(val)} validation checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
