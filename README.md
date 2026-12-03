# U.S. business applications: more filings, smaller high-propensity share

**2024–2025 · Python, SQLite, and U.S. Census Bureau data**

U.S. business applications increased **9.0%** in 2025, but high-propensity applications declined **0.9%**. That brought the high-propensity share down from **32.60% to 29.65%**. The share fell in all four Census regions; shifts in where applications were filed accounted for little of the national decline.

![U.S. business applications: volume, high-propensity share, and regional contributions](reports/brief.svg)

## The decision

If you're tracking demand for services that help new employers get started, don't use all business applications as a stand-in for employer formation. Track **total applications** and **high-propensity count and share** separately. If the decision depends on how many employers actually opened, follow up with the Census formation series once outcomes are observed. High-propensity applications are a subset classified using filing characteristics associated with later payroll activity, not observed employer births.[6]

## What changed

| Metric | 2024 | 2025 | Change |
|---|---:|---:|---:|
| Business applications | 5,228,063 | 5,696,742 | +468,679 (+9.0%) |
| High-propensity applications | 1,704,402 | 1,689,119 | −15,283 (−0.9%) |
| High-propensity share | 32.60% | 29.65% | −2.95 percentage points |

- **Volume:** The South added **181,128** applications, or **38.6%** of the national increase. The West was the only region where high-propensity count increased (+10,726), but its share still fell because its total count grew faster.
- **Share:** The midpoint decomposition attributes **−2.941 pp** to changes in high-propensity share within regions and **−0.010 pp** to changes in regions' weights. This is an accounting identity, not a causal explanation.
- **Sensitivity:** The Census Bureau flags a scheduled IRS online EIN outage spanning December 30, 2025 to January 5, 2026.[4] Excluding December from **both** years leaves the result intact: total applications increased **7.3%**, and high-propensity share fell from **32.60% to 29.83%**.

## How it was measured

1. Use the official monthly [download page](https://www.census.gov/econ/bfs/data.html).[5]
   Pin the national and four-region counts from the November 12, 2026 vintage.[4][8]
   The data dictionary identifies the unadjusted (`U`), all-industry (`TOTAL`) business application (`BA_BA`) and high-propensity (`BA_HBA`) series.[2]
2. In Python, require exactly one row per month and geography after reshaping: 24 months × 5 geographies = 120 aggregate rows. Verify the four regions sum to the U.S. total for both metrics in every month, and reject missing, duplicate, or invalid counts.
3. In [SQLite](sql/metrics.sql), divide annual high-propensity count by annual application count. This is a ratio of sums, not an average of monthly percentages. Use the U.S. row for national totals; do not sum it with the four regions.
4. For each region, let `s` be its high-propensity share and `w` its share of U.S. applications. Break the national change into `Σ(mean(w) × Δs)` and `Σ(mean(s) × Δw)`, where each mean spans 2024 and 2025. This midpoint split allocates the interaction equally and reconciles back to the unrounded national change.

**Limitations.** This compares two calendar years, does not identify drivers within regions, and does not measure business openings. The Census Bureau applied a revised high-propensity definition retroactively across the series, excluding internet-sales applications; do not compare this snapshot directly with figures published under the older definition.[4] Both years are from the same vintage.

## Reproduce

Python 3.11+; standard library only. From the repository root:

```sh
python -m unittest discover -s tests -v
python study.py
```

This regenerates [metrics.json](reports/metrics.json) and [brief.svg](reports/brief.svg) offline from [the pinned aggregate CSV](data/monthly.csv). To independently check that the current feed matches the pinned 2024–2025 scope, use a new cache file:

```sh
python study.py --verify-source --cache .cache/fresh-bfs.csv --output-dir .cache/rebuilt
```

The full rolling CSV is not tracked. Only the sorted scoped rows are used for the reproduction lock, so out-of-scope updates do not trigger drift. A revised in-scope feed fails explicitly; the committed snapshot remains available for the original analysis. See [source-lock.json](data/source-lock.json).

## Sources

[2] https://www.census.gov/econ/bfs/pdf/bfs_monthly_data_dictionary.pdf
[4] https://www.census.gov/econ/bfs/index.html
[5] https://www.census.gov/econ/bfs/data.html
[6] https://www.census.gov/econ/bfs/about_the_data.html
[8] https://www.census.gov/econ/bfs/csv/bfs_monthly.csv
