# Win-back and second orders: what they are worth, and what to do first

**To:** Head of CRM · **From:** Data Analytics · **List date:** 10 Dec 2011 (the day after the last transaction) · **Basis:** [`notebooks/06_impact.ipynb`](../notebooks/06_impact.ipynb), [`sql/07`](../sql/07_value_of_a_save.sql), [`sql/08`](../sql/08_second_order_value.sql), [`src/impact.py`](../src/impact.py)

## In one paragraph

Of the 4,250 customers who ordered in the last 12 months, the churn model expects 58.5% not to order again in the next
99 days. Measured on the same window a year earlier, keeping one of them is worth **£0.59 to £2.24 of extra net revenue
over the following year per £1 they spent last year** (more for small accounts, less for large ones), so the revenue
at stake is **£1.70m (95% CI £1.54m–£1.86m)**, not the £1.96m the dashboard's shortcut shows; other reasonable
estimates give £1.92m and £2.08m. Calling the **850 customers with the most value at stake** reaches £622,836 of it,
£733 per call, and pays for itself if calls keep **4.1%** of would-be churners. Calling all 4,250 needs 7.5%, and the
extra 3,400 calls add £2,143 for £40,800 of call time at a 10% save rate. Nobody knows the save rate yet, so the
first job is to measure it with a holdout test. Separately, an email that wins an early second order from a new
customer pays at **0.18%** extra second orders.

![Money per call and break-even save rate, four policies](../images/24_programmes.png)

## What the money is

| Measure | Value | How it is computed |
|---|---:|---|
| Customers scored on 10 Dec 2011 | 4,250 | ordered in the last 12 months (Day 4 list) |
| Expected churners in the next 99 days | 2,487 (58.5%) | sum of model risk |
| Dashboard shortcut: risk × last-12-month spend | £1,961,832 | assumes a churner loses exactly last year's spend and a stayer repeats it |
| **Revenue at stake: risk × value of a save** | **£1,696,404 (£1,537,126–£1,861,797)** | value of a save measured at 10 Dec 2010 by spend band, 1,000 bootstrap draws |
| Same, finer strata (spend band × order-day band) | £1,915,955 | robustness |
| Same, risk shifted to last year's 67.3% churn | £2,080,037 | the model's mean risk (58.5%) is below last year's churn in the same window |

**Value of a save.** At 10 Dec 2010, customers who ordered in the next 99 days brought this much net revenue over the next
year per £1 of the previous year's gross spend, against customers who did not:

| Prior-year spend | Came back | Did not | Value of a save per £1 |
|---|---:|---:|---:|
| up to £251 | £2.95 | £0.71 | **£2.24** |
| £251–£496 | £1.73 | £0.52 | **£1.21** |
| £496–£966 | £1.36 | £0.47 | **£0.89** |
| £966–£2,064 | £1.21 | £0.43 | **£0.78** |
| over £2,064 | £0.92 | £0.33 | **£0.59** |

Two things the shortcut missed: churners are not lost for good (they still brought £0.33–£0.71 per £1, because many
came back later in the year), and large accounts that stay spend less the next year than they did the last.

![Value of a save by spend band](../images/23_value_of_a_save.png)

## Four ways to spend the calls (baseline: £12 a call, 40% margin, 10% save rate, all three assumptions)

| Policy | Calls | Revenue at stake | Per call | Net contribution | Break-even save rate |
|---|---:|---:|---:|---:|---:|
| Call everyone scored | 4,250 | £1,696,404 | £399 | £16,856 | 7.5% |
| Top 850 by risk × spend (Day 4 list) | 850 | £611,872 | £720 | £14,275 | 4.2% |
| **Top 850 by risk × value of a save** | 850 | **£622,836** | **£733** | £14,713 | **4.1%** |
| Top 850 by risk alone | 850 | £259,795 | £306 | £192 | 9.8% |

- The break-even save rate does not depend on the save-rate assumption, so it is the column to decide on.
- Calling everyone earns slightly more in total at a 10% save rate, but the extra 3,400 calls add £2,143 for £40,800 of
  call time. At a 5% save rate calling everyone loses £17,072, while the top 850 still make £2,257.
- The value-ranked list shares 720 of its 850 customers with Day 4's list and adds £10,964 at stake: the Day 4 ranking
  was already close.
- How deep to call depends on the save rate: 432 calls is best at 5%, 2,870 at 10% and 4,079 at 20%.

![Net contribution by number of calls](../images/25_call_depth.png)

## Recommendations, in order

| # | Recommendation | Owner | Sized effect | Effort | Evidence |
|---|---|---|---|---|---|
| 1 | **Measure the save rate before scaling.** Randomly hold out half of the call list and compare 99-day reorder rates. A 425 / 425 split of the top 850 would detect a 10% save rate only 34% of the time (a 20% one 88%); 80% power at 10% needs **1,374 customers per arm**, so either test deeper down the value-ranked list or accept that only a large effect will show. | CRM + Analytics | decides between 432 and 4,079 calls | Low (randomise the list) | NB06 §3 |
| 2 | **Call from the value-ranked list, not the riskiest customers.** [`data/impact/call_list_2011-12-10.csv`](../data/impact/call_list_2011-12-10.csv): 850 customers, £622,836 at stake. Most of the at-risk money sits with large accounts that are only moderately likely to lapse. | Account managers | breaks even at a 4.1% save rate; £14,713 net at 10% | Low | NB06 §2 |
| 3 | **Don't call everyone.** Beyond the top of the list the money per call falls fast: the last 3,400 calls return £2,143 for £40,800 at a 10% save rate. | CRM | avoids £40,800 of low-yield calls | – | NB06 §2–3 |
| 4 | **Keep Christmas buyers on the list.** Customers who buy almost only in Sep–Dec did not come back on their own more than others: 32.3% vs 29.3% returned in Sep–Nov 2011 (p = 0.100). 156 of the 850 are Christmas buyers with £111,225 at stake. | CRM | £111,225 at stake stays covered | – | NB06 §4 |
| 5 | **Send a second-order email to every new customer.** Only 40.5% of 2010 joiners reordered within 90 days. An early second order goes with £798–£2,790 more first-year revenue depending on the first order's size; for today's 371 new customers without one it averages £1,353 (£1,166–£1,587). At £1 per email the programme pays at 0.18% extra second orders; 1,565 customers joined in the last year. Use a holdout here too. | CRM / e-commerce | 2% extra second orders on today's 371: £10,038 revenue, £3,644 net | Low (automated email) | NB06 §5 |
| 6 | **Report revenue at risk as a range.** £1.5m–£2.1m depending on method, not £1.96m. Replace the dashboard's "expected spend lost" with value at stake when the page is next rebuilt. | Analytics | – | Low | NB06 §1 |

![Value of an early second order](../images/26_second_order_value.png)

## Sensitivity (top 850 by value)

| Call cost | Margin | Net at 5% save rate | Net at 10% | Net at 20% | Break-even save rate |
|---:|---:|---:|---:|---:|---:|
| £6 | 40% | £7,357 | £19,813 | £44,727 | 2.0% |
| £12 | 25% | −£2,415 | £5,371 | £20,942 | 6.6% |
| £12 | 40% | £2,257 | £14,713 | £39,627 | 4.1% |
| £12 | 55% | £6,928 | £24,056 | £58,312 | 3.0% |
| £24 | 40% | −£7,943 | £4,513 | £29,427 | 8.2% |

Full grid in [`data/impact/sensitivity.csv`](../data/impact/sensitivity.csv).

## Assumptions and limits

- **Three numbers are assumptions, not data:** £12 per call (an account-manager call with follow-up), £1 per email, and a
  40% gross margin. The data has no costs or margins. Every result is also given as a break-even and a sensitivity grid.
- **The save rate is unknown.** No retention campaign is recorded in the data, which is why recommendation 1 comes first.
  A "save" means a would-be churner who then behaves like a customer who came back.
- **Both values are observational.** Customers who come back, or reorder early, may have been more engaged to begin with,
  so the value of a save and of a second order are upper estimates of what a call or an email causes. Finer strata
  (spend × frequency) gave a higher, not lower, total (£1.92m), so size alone is not hiding that bias, but only a test
  measures the causal effect.
- **Values come from one year (Dec 2010 → Dec 2011).** The value of a save is measured on the same calendar window as the
  live list; the second-order value on 2010 joiners. Left-censoring (Day 1) affects the 2010 joiners slightly: some
  "new" customers in early 2010 had bought before Dec 2009.
- **Guests are not included.** 22.77% of lines have no customer ID, so none of this covers them.
- **Ranges** are 1,000 bootstrap resamples of the historical customers. They measure sampling noise in the values, not
  model error in the risk scores or a change in behaviour next year.
- **Data:** UCI Online Retail II (CC BY 4.0), Dec 2009 – Dec 2011. The method transfers to current data; the £ figures do not.
