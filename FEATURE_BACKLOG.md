# Feature backlog — pipeline-health-monitor

One item per Wednesday. Pick the top unchecked item, implement it, run the
tests + demo, update the README, push to GitHub, and mark it done here.
Do not repeat a shipped feature. Keep every feature small, real, and
demo-verified — no fake metrics, no production claims.

## Backlog

- [ ] `check` CLI command — run checks for a single table instead of the whole config
- [ ] Row-count trend in the report — show the last 7 runs of row counts next to the current value
- [ ] Slack webhook alert — post a short message to a Slack webhook on critical findings
- [ ] Anomaly check on row counts — flag a count outside mean ± 3 standard deviations of history
- [ ] CSV freshness check — freshness for CSV inputs based on file modification time
- [ ] HTML report option — render the markdown report as a simple standalone HTML page
- [ ] Duplicate-row check — flag duplicate primary keys in a table
- [ ] Config validation command — `validate` checks the config file for bad table names, missing files, and bad thresholds before a run

## Shipped

- 2026-12-02 — Per-table thresholds in config.json: a `defaults` block sets the freshness window, null-rate limit, row-count threshold and value-drift z-score for all tables; any table can override any of them (demo: customers 48h freshness, products 5-point null-rate limit). 7 new tests; demo verifies the per-table values appear in the faulted report.
- 2026-11-26 — Email alert output: run with findings sends the plain-English summary by email (SMTP via stdlib); skipped gracefully when unconfigured.
