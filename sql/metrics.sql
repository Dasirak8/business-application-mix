-- Annual totals, matched Jan-Nov sensitivity, and exact midpoint share bridge.
-- Monthly table grain: a unique (YYYY-MM, geography) pair.
CREATE TEMP VIEW annual_counts AS
SELECT CAST(substr(month, 1, 4) AS INTEGER) AS year, geo,
       SUM(applications) AS applications, SUM(high_propensity) AS high_propensity,
       100.0 * SUM(high_propensity) / SUM(applications) AS hba_pct
FROM monthly
GROUP BY year, geo;

CREATE TEMP VIEW matched_counts AS
SELECT CAST(substr(month, 1, 4) AS INTEGER) AS year, geo,
       SUM(applications) AS applications, SUM(high_propensity) AS high_propensity,
       100.0 * SUM(high_propensity) / SUM(applications) AS hba_pct
FROM monthly
WHERE substr(month, 6, 2) <= '11'
GROUP BY year, geo;

CREATE TEMP VIEW regional_bridge AS
WITH shares AS (
    SELECT *, 1.0 * applications / SUM(applications) OVER (PARTITION BY year) AS weight
    FROM annual_counts
    WHERE geo <> 'US'
)
SELECT old.geo,
       new.applications - old.applications AS applications_delta,
       new.high_propensity - old.high_propensity AS high_propensity_delta,
       old.hba_pct AS hba_pct_2024, new.hba_pct AS hba_pct_2025,
       (new.hba_pct - old.hba_pct) * (old.weight + new.weight) / 2.0 AS within_pp,
       (new.weight - old.weight) * (old.hba_pct + new.hba_pct) / 2.0 AS mix_pp
FROM shares AS old JOIN shares AS new USING (geo)
WHERE old.year = 2024 AND new.year = 2025;
