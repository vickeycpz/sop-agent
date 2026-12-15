# Data profile: conclusions

The numbers are in `reports/data_profile_auto.md` (generated). This page holds **your
conclusions**: what the data can and can't support, and what it means for the project.
Keep it to one page.

## 1. SupplyGraph (FMCG manufacturer)

**Coverage:** _products, days, date range_

**What it can support:** _e.g. the demand → production → factory issue → delivery cascade,
fill rate by product and week, shared plants_

**Data quality issues found:**
- Column `POP001L12P.1` in the daily files is not in the product master, which lists
  `POP001L12P` twice; its numbers differ from `POP001L12P`. → _decision: ..._
- Product–plant–storage mapping: many duplicate rows. → _decision: deduplicate in staging_
- _add the others from the report (fractional units, sparse days, ...)_

**Patterns worth turning into agent stories (3–5):**
1. _e.g. which products miss deliveries repeatedly, in which weeks_
2. _e.g. the April / June dip: demand, production or factory issue?_
3. ...

## 2. USAID SCMS (pharma procurement)

**Coverage:** _rows, vendors, countries, years_

**What it can support:** _on-time delivery, lead time, price spread by vendor_

**Data quality issues found:** _columns where dates or numbers are mixed with text,
and what each text value means_

**Patterns worth turning into agent stories:**
1. ...

## 3. Gaps → synthetic data needed

| Needed for | Missing from the public data | Plan |
|---|---|---|
| Outlook vs. budget | Budget, forecast versions | _generate from actuals with controlled error_ |
| Value / margin | Prices, standard cost | _..._ |
| CMO terms | MOQ, batch size, price tiers | _..._ |

## 4. Next steps
- [ ] ...
