"""Day 6 impact sizing: what a win-back programme and a second-order programme are worth.

Run:  python src/impact.py          (writes data/impact/*.csv; notebook 06 runs it and draws the charts)

Two measured inputs, both taken from history the list never saw:
  1. Value of a save (sql/07): at 10 Dec 2010, one year before the live list and on the same calendar date (so
     the same Dec-Mar window), net revenue over the next 365 days per £ of prior-year spend, for customers who
     came back in the 99-day window minus those who did not, by spend band. It replaces Day 4's shortcut that a
     churner loses exactly their last 12 months of spend.
  2. Value of a second order (sql/08): new customers of Jan-Dec 2010, revenue in the 365 days after the first
     order for those who reordered within 90 days minus those who did not, by first-order size band.

Three business assumptions, NOT in the data and labelled as such everywhere they are used:
  contact cost per customer, gross margin, and the save rate (share of would-be churners a call keeps).
Results are reported with break-even save rates, so the decision does not rest on a guessed save rate.

Uncertainty: 1,000 bootstrap resamples of the historical customers (rows sorted by customer id first, seeded),
re-estimating the band values each time.
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CLEAN, MODEL, OUT = ROOT / "data/clean", ROOT / "data/model", ROOT / "data/impact"
HIST_SNAP, LIVE_SNAP, HORIZON = "2010-12-10", "2011-12-10", 99
COHORT_FROM, COHORT_TO = "2010-01-01", "2010-12-09"        # 365 days of follow-up inside the data for every joiner
N_CALLS, N_BOOT, SEED = 850, 1000, 42                       # 850 = the top 20% of the scored list (Day 4 / Day 5)
SEASONAL = 0.75                                             # q4_share at or above this = buys almost only Sep-Dec

# Business assumptions (not measured; see the sensitivity tables)
ASSUME = {
    "call_cost_gbp": 12.0,      # one account-manager call with follow-up, fully loaded
    "email_cost_gbp": 1.0,      # one templated second-order email with a reminder
    "gross_margin": 0.40,       # gift-ware wholesale product margin
    "save_rate": 0.10,          # share of contacted would-be churners who stay because of the call
}


def sql(name: str) -> str:
    return (ROOT / "sql" / name).read_text().rstrip().rstrip(";")


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for t in ["orders", "customers", "lines"]:
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet('{(CLEAN / t).as_posix()}.parquet')")
    con.execute((ROOT / "sql" / "00_order_days.sql").read_text())
    return con


def load(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    con.execute(f"CREATE OR REPLACE TABLE rfm_snap AS {sql('03_rfm.sql')}", {"snapshot": HIST_SNAP})
    hist = con.execute(sql("07_value_of_a_save.sql"), {"snapshot": HIST_SNAP, "horizon": HORIZON}).df()
    new = con.execute(sql("08_second_order_value.sql"), {"cohort_from": COHORT_FROM, "cohort_to": COHORT_TO}).df()
    live = pd.read_csv(MODEL / "churn_risk_2011-12-10.csv", dtype={"customer_id": str})
    # new customers today: first order-day in the 90 days before the live snapshot and no second order-day yet
    live_new = con.execute("""
        SELECT customer_id, day AS first_day, net_value AS first_net
        FROM order_days
        WHERE visit_no = 1 AND day >= CAST($s AS DATE) - INTERVAL 90 DAY AND day < CAST($s AS DATE)
          AND customer_id NOT IN (SELECT customer_id FROM order_days WHERE visit_no = 2)
        ORDER BY customer_id""", {"s": LIVE_SNAP}).df()
    hist = hist.sort_values("customer_id", ignore_index=True)
    new = new.sort_values("customer_id", ignore_index=True)
    return hist, new, live, live_new


# ---------------------------------------------------------------- value of a save
def band_edges(values: pd.Series, bands: pd.Series) -> list[float]:
    """Upper £ edge of each historical band, so live customers are banded on the same £ scale."""
    hi = values.groupby(bands).max().sort_index().tolist()
    return [-np.inf] + hi[:-1] + [np.inf]


def save_value_by_band(h: pd.DataFrame, band: str = "spend_band", spend: str = "prior_gross_365",
                       fwd: str = "fwd_net_365", flag: str = "churned") -> pd.DataFrame:
    """Forward revenue per £ of prior spend: came back minus churned, by band (ratio of sums)."""
    g = h.groupby([band, flag])[[fwd, spend]].sum()
    r = (g[fwd] / g[spend]).unstack(flag)
    n = h.groupby([band, flag]).size().unstack(flag)
    out = pd.DataFrame({"ratio_came_back": r[False], "ratio_churned": r[True],
                        "n_came_back": n[False], "n_churned": n[True]})
    out["save_value_per_gbp"] = out.ratio_came_back - out.ratio_churned
    return out


def live_value(live: pd.DataFrame, per_gbp: pd.Series, edges: list[float]) -> pd.DataFrame:
    d = live.copy()
    d["spend_band"] = pd.cut(d.gross_365, edges, labels=range(1, 6)).astype(int)
    d["save_value"] = d.gross_365 * d.spend_band.map(per_gbp)
    d["value_at_stake"] = d.churn_risk * d.save_value          # expected revenue a perfect save would keep
    return d


def lists(d: pd.DataFrame) -> dict[str, pd.Index]:
    """Who gets called under each policy (index labels into d)."""
    return {
        "Call everyone scored (4,250)": d.index,
        "Top 850 by risk × spend (Day 4 list)": d.nlargest(N_CALLS, "expected_spend_lost").index,
        "Top 850 by risk × value of a save": d.nlargest(N_CALLS, "value_at_stake").index,
        "Top 850 by risk alone": d.nlargest(N_CALLS, "churn_risk").index,
    }


def programme(d: pd.DataFrame, idx: pd.Index, a: dict = ASSUME) -> dict:
    stake = d.loc[idx, "value_at_stake"].sum()
    n = len(idx)
    cost = n * a["call_cost_gbp"]
    kept = a["save_rate"] * stake
    return {"contacts": n, "expected_churners": d.loc[idx, "churn_risk"].sum(),
            "value_at_stake": stake, "stake_per_contact": stake / n,
            "revenue_kept": kept, "contribution_kept": kept * a["gross_margin"], "contact_cost": cost,
            "net_contribution": kept * a["gross_margin"] - cost,
            "breakeven_save_rate": cost / (a["gross_margin"] * stake),
            "roi": (kept * a["gross_margin"] - cost) / cost}


def shift_risk(p: pd.Series, target_mean: float) -> pd.Series:
    """Calibration-in-the-large: add one constant to the log-odds so the mean risk hits target_mean."""
    lo, hi = -5.0, 5.0
    logit = np.log(p / (1 - p))
    for _ in range(100):
        mid = (lo + hi) / 2
        m = (1 / (1 + np.exp(-(logit + mid)))).mean()
        lo, hi = (mid, hi) if m < target_mean else (lo, mid)
    return 1 / (1 + np.exp(-(logit + (lo + hi) / 2)))


# ---------------------------------------------------------------- value of a second order
def second_order_by_band(new: pd.DataFrame) -> pd.DataFrame:
    g = new.groupby(["first_band", "repeat_90"]).net_after_365.agg(["mean", "size"]).unstack("repeat_90")
    out = pd.DataFrame({"first_net_max": new.groupby("first_band").first_net.max(),
                        "rev_repeat": g[("mean", True)], "rev_no_repeat": g[("mean", False)],
                        "n_repeat": g[("size", True)], "n_no_repeat": g[("size", False)]})
    out["second_order_value"] = out.rev_repeat - out.rev_no_repeat
    return out


# ---------------------------------------------------------------- bootstrap
def bootstrap(hist: pd.DataFrame, new: pd.DataFrame, live: pd.DataFrame, live_new: pd.DataFrame,
              edges: list[float], new_edges: list[float]) -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    rows = []
    for b in range(N_BOOT):
        hb = hist.iloc[rng.integers(0, len(hist), len(hist))]
        nb = new.iloc[rng.integers(0, len(new), len(new))]
        d = live_value(live, save_value_by_band(hb).save_value_per_gbp, edges)
        so = second_order_by_band(nb).second_order_value
        ln = pd.cut(live_new.first_net, new_edges, labels=range(1, 6)).astype(int).map(so)
        r = {"draw": b, "stake_all": d.value_at_stake.sum(), "naive_all": d.expected_spend_lost.sum(),
             "second_order_value_mean": ln.mean()}
        for name, idx in lists(d).items():
            r[f"stake::{name}"] = d.loc[idx, "value_at_stake"].sum()
        rows.append(r)
    return pd.DataFrame(rows)


def ci(s: pd.Series) -> tuple[float, float]:
    return float(s.quantile(.025)), float(s.quantile(.975))


def main() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    con = connect()
    hist, new, live, live_new = load(con)

    # 1. value of a save, measured on the same window one year earlier
    bands = save_value_by_band(hist)
    edges = band_edges(hist.prior_gross_365, hist.spend_band)
    bands["prior_gross_max"] = hist.groupby("spend_band").prior_gross_365.max()
    d = live_value(live, bands.save_value_per_gbp, edges)

    # robustness: finer strata (spend band x prior order-day band) for the same quantity
    hist["freq_band"] = pd.cut(hist.prior_order_days_365, [0, 1, 3, 9, np.inf], labels=["1", "2-3", "4-9", "10+"])
    fine = hist.groupby(["spend_band", "freq_band", "churned"], observed=True)[["fwd_net_365", "prior_gross_365"]].sum()
    fine_r = (fine.fwd_net_365 / fine.prior_gross_365).unstack("churned")
    fine_n = hist.groupby(["spend_band", "freq_band", "churned"], observed=True).size().unstack("churned")
    fine_ok = (fine_n.min(axis=1) >= 20)
    fine_gap = (fine_r[False] - fine_r[True])[fine_ok]
    d["freq_band"] = pd.cut(d.order_days_365, [0, 1, 3, 9, np.inf], labels=["1", "2-3", "4-9", "10+"])
    key = list(zip(d.spend_band, d.freq_band.astype(str)))
    fine_map = {(int(b), str(f)): v for (b, f), v in fine_gap.items()}
    d["save_value_fine"] = [g * fine_map.get(k, np.nan) for g, k in zip(d.gross_365, key)]
    d["save_value_fine"] = d.save_value_fine.fillna(d.save_value)      # thin cells keep the band value
    fine_stake = (d.churn_risk * d.save_value_fine).sum()

    # 2. programmes on the live list at the baseline assumptions
    L = lists(d)
    prog = pd.DataFrame({name: programme(d, idx) for name, idx in L.items()}).T
    # calibration check: churn in last year's same window vs the model's mean risk today
    hist_churn = hist.churned.mean()
    d["risk_shifted"] = shift_risk(d.churn_risk, hist_churn)
    shifted = d.assign(churn_risk=d.risk_shifted, value_at_stake=d.risk_shifted * d.save_value)
    prog_shift = pd.DataFrame({name: programme(shifted, idx) for name, idx in L.items()}).T

    # 3. how many to call: net contribution by list depth, ranked by value at stake
    order = d.sort_values("value_at_stake", ascending=False).reset_index(drop=True)
    depth = []
    for s in [0.05, 0.10, 0.20]:
        a = {**ASSUME, "save_rate": s}
        cum = (order.value_at_stake * s * a["gross_margin"] - a["call_cost_gbp"]).cumsum()
        depth.append(pd.DataFrame({"save_rate": s, "n_called": np.arange(1, len(order) + 1), "net_contribution": cum}))
    depth = pd.concat(depth, ignore_index=True)
    best = depth.loc[depth.groupby("save_rate").net_contribution.idxmax()].set_index("save_rate")

    # 4. sensitivity of the 850-call list to the three assumptions
    top = L["Top 850 by risk × value of a save"]
    sens = []
    for cost in [6, 12, 24]:
        for margin in [0.25, 0.40, 0.55]:
            for s in [0.05, 0.10, 0.20]:
                p = programme(d, top, {"call_cost_gbp": cost, "gross_margin": margin, "save_rate": s})
                sens.append({"call_cost_gbp": cost, "gross_margin": margin, "save_rate": s,
                             "net_contribution": p["net_contribution"], "breakeven_save_rate": p["breakeven_save_rate"]})
    sens = pd.DataFrame(sens)

    # 5. seasonal buyers: who on the list will probably come back next autumn without a call
    hc = hist[hist.churned]
    seas = pd.DataFrame({
        "group": ["Christmas buyers (q4 share ≥ 0.75)", "Everyone else"],
        "churners_dec_2010": [int((hc.q4_share >= SEASONAL).sum()), int((hc.q4_share < SEASONAL).sum())],
        "came_back_sep_nov_2011_pct": [100 * hc[hc.q4_share >= SEASONAL].came_back_in_season.mean(),
                                       100 * hc[hc.q4_share < SEASONAL].came_back_in_season.mean()],
        "came_back_by_dec_2011_pct": [100 * hc[hc.q4_share >= SEASONAL].came_back_later.mean(),
                                      100 * hc[hc.q4_share < SEASONAL].came_back_later.mean()],
    })
    top_df = d.loc[top]
    seasonal_on_list = top_df[top_df.q4_share >= SEASONAL]

    # 6. second-order programme for today's new customers
    so = second_order_by_band(new)
    new_edges = band_edges(new.first_net, new.first_band)
    live_new["first_band"] = pd.cut(live_new.first_net, new_edges, labels=range(1, 6)).astype(int)
    live_new["second_order_value"] = live_new.first_band.map(so.second_order_value)
    so_mean = live_new.second_order_value.mean()
    annual_new = con.execute("""SELECT COUNT(*) FROM order_days WHERE visit_no = 1
        AND day >= CAST($s AS DATE) - INTERVAL 365 DAY AND day < CAST($s AS DATE)""", {"s": LIVE_SNAP}).fetchone()[0]
    so_breakeven = ASSUME["email_cost_gbp"] / (ASSUME["gross_margin"] * so_mean)
    so_conv = pd.DataFrame([{"extra_second_orders_pct": c, "customers": len(live_new),
                             "extra_second_orders": c / 100 * len(live_new),
                             "revenue": c / 100 * live_new.second_order_value.sum(),
                             "net_contribution": c / 100 * live_new.second_order_value.sum() * ASSUME["gross_margin"]
                                                 - len(live_new) * ASSUME["email_cost_gbp"]}
                            for c in [1, 2, 5, 10]])

    # 7. holdout test on the 850-call list: what save rate can a 50/50 split detect?
    from statsmodels.stats.power import NormalIndPower
    from statsmodels.stats.proportion import proportion_effectsize
    base = d.loc[top, "churn_risk"].mean()                  # expected churn on the list without calls
    pw = NormalIndPower()
    power_rows = []
    for sr in [0.05, 0.10, 0.15, 0.20]:
        es = proportion_effectsize(base, base * (1 - sr))
        power_rows.append({"save_rate": sr, "churn_called_pct": 100 * base * (1 - sr),
                           "power_425_vs_425": pw.power(es, nobs1=N_CALLS / 2, alpha=0.05, ratio=1.0),
                           "n_per_arm_for_80pct": pw.solve_power(es, power=0.8, alpha=0.05, ratio=1.0)})
    power = pd.DataFrame(power_rows)
    power.to_csv(OUT / "holdout_power.csv", index=False, float_format="%.4f")

    # 8. bootstrap intervals
    boot = bootstrap(hist, new, live, live_new, edges, new_edges)

    # write
    bands.to_csv(OUT / "save_value_by_band.csv", float_format="%.6f")
    prog.to_csv(OUT / "programmes.csv", float_format="%.6f")
    prog_shift.to_csv(OUT / "programmes_recalibrated.csv", float_format="%.6f")
    depth.iloc[::10].to_csv(OUT / "call_depth.csv", index=False, float_format="%.2f")
    sens.to_csv(OUT / "sensitivity.csv", index=False, float_format="%.6f")
    seas.to_csv(OUT / "seasonal_buyers.csv", index=False, float_format="%.4f")
    so.to_csv(OUT / "second_order_by_band.csv", float_format="%.6f")
    so_conv.to_csv(OUT / "second_order_programme.csv", index=False, float_format="%.2f")
    boot.to_csv(OUT / "bootstrap.csv", index=False, float_format="%.4f")
    cols = ["risk_rank", "customer_id", "segment", "churn_risk", "gross_365", "spend_band", "save_value",
            "value_at_stake", "expected_spend_lost", "q4_share"]
    call = d.loc[top, cols].sort_values("value_at_stake", ascending=False)
    call["call_rank"] = range(1, len(call) + 1)
    call["christmas_buyer"] = call.q4_share >= SEASONAL
    call.to_csv(OUT / "call_list_2011-12-10.csv", index=False, float_format="%.4f")

    tl = "Top 850 by risk × value of a save"
    summary = {
        "assumptions": ASSUME,
        "hist_customers": len(hist), "hist_churn_pct": 100 * hist_churn, "live_mean_risk_pct": 100 * d.churn_risk.mean(),
        "naive_spend_lost_all": d.expected_spend_lost.sum(), "value_at_stake_all": d.value_at_stake.sum(),
        "value_at_stake_all_ci": ci(boot.stake_all), "value_at_stake_fine_strata": fine_stake,
        "value_at_stake_all_recalibrated": shifted.value_at_stake.sum(),
        "top850_stake": prog.loc[tl, "value_at_stake"], "top850_stake_ci": ci(boot[f"stake::{tl}"]),
        "top850_share_of_all_pct": 100 * prog.loc[tl, "value_at_stake"] / d.value_at_stake.sum(),
        "overlap_day4_vs_value_list": len(set(L[tl]) & set(L["Top 850 by risk × spend (Day 4 list)"])),
        "best_depth": best.to_dict(orient="index"), "top850_expected_churn_pct": 100 * base,
        "seasonal_on_top850": len(seasonal_on_list), "seasonal_stake_on_top850": seasonal_on_list.value_at_stake.sum(),
        "new_customers_live": len(live_new), "new_customers_last_365": annual_new, "new_cohort_customers": len(new),
        "new_repeat_90_pct": 100 * new.repeat_90.mean(),
        "second_order_value_mean": so_mean, "second_order_value_mean_ci": ci(boot.second_order_value_mean),
        "second_order_breakeven_pct": 100 * so_breakeven,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    return summary


if __name__ == "__main__":
    s = main()
    print(json.dumps(s, indent=2, default=float))
