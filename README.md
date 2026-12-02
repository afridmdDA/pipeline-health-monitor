# Pipeline Health Monitor

A small Python tool that watches data tables for pipeline problems and
explains them in plain English — so a data team finds out a pipeline
broke **before** a stakeholder finds out the dashboard is wrong.

## The real problem

Data pipelines usually fail silently. A source system renames a column,
an upstream job stops sending a field, or a daily load quietly stops
running. Nothing alerts anyone. The first sign of trouble is a manager
asking why the numbers look wrong — days later, after bad decisions
have already been made on stale or broken data.

This tool is the smoke alarm for that: it compares each table against a
stored baseline from a known-good run and flags the five most common
failure modes, each with a plain-English explanation of what broke and
why it matters.

## What it checks

| Check | What it catches |
|---|---|
| **Freshness** | A table that hasn't been updated within its expected schedule (stale data) |
| **Row-count change** | A sudden drop or spike in rows vs the baseline (failed load, duplicates) |
| **Null-rate spike** | A column that suddenly goes mostly missing (source stopped sending a field) |
| **Schema drift** | Columns added or removed vs the baseline (source changed its shape) |
| **Value drift** | A numeric column whose average moved far from normal (unit change, new population) |

Every failed check produces a plain-English explanation — not just a
metric. Example:

> **[CRITICAL] products.price null rate spiked from 2.0% to 62.0%**
> The price column in products went from 2.0% missing to 62.0% missing.
> That is not random noise — something upstream stopped sending this
> field, a source changed its format, or a transformation started
> blanking values. Any report, filter or model that uses price is now
> working with mostly empty data, so results will be incomplete or
> misleading.

## Architecture

```
pipeline-health-monitor/
├── src/pipeline_health_monitor/
│   ├── checks.py      # pure check functions (freshness, row count, nulls, schema, drift)
│   ├── monitor.py     # loads tables, runs checks, writes reports
│   ├── explain.py     # optional LLM rewrite of explanations (OpenAI, stdlib only)
│   ├── email_alerts.py  # optional email alert output (SMTP, stdlib only)
│   └── cli.py         # `run` and `baseline` commands
├── demo/
│   ├── generate_data.py  # builds sample orders/customers/products tables
│   ├── inject_faults.py  # injects a stale table, a schema change, a null spike
│   └── run_demo.sh       # end-to-end demo with verification
├── tests/
│   ├── test_checks.py    # unit tests for the check functions (unittest, no extra deps)
│   ├── test_thresholds.py  # unit tests for per-table thresholds (defaults block + overrides)
│   └── test_email_alerts.py  # unit tests for the email output (fake SMTP, no network)
├── requirements.txt   # pandas only
└── README.md
```

Design choices:

- **Zero external services.** Inputs are SQLite databases and CSV files.
  The only dependency is pandas; everything else is the standard library.
- **Baseline comparison.** A baseline snapshot (row counts, null rates,
  schemas, numeric means/stds, last-updated times) is captured once on
  known-good data. Every later run is diffed against it.
- **Checks are pure functions.** Each check takes a snapshot and a
  baseline and returns a finding — easy to test, easy to extend.
- **Three outputs.** A console summary, a markdown report, and a
  JSON-lines alerts log (one line per finding, append-only).
- **Optional email alerts.** When an `email` block is present and
  enabled in `config.json`, a run with at least one finding also sends
  the plain-English summary by email (stdlib `smtplib`, password from
  an env var, never from the config file). Without it, the monitor
  runs exactly as before — email is never required and a failed send
  never breaks a run.
- **Optional AI explanations.** If `OPENAI_API_KEY` is set, the
  `--enhance` flag asks an LLM to rewrite each explanation in shorter,
  manager-friendly language. Without a key the tool works fully on its
  built-in explanations — the AI layer is a convenience, not a
  requirement.

## How to run

```bash
pip install -r requirements.txt

# 1. Build a baseline from known-good data
python -m pipeline_health_monitor.cli baseline \
    --config demo/config.json --baseline demo/baseline.json

# 2. Run the checks
python -m pipeline_health_monitor.cli run \
    --config demo/config.json --baseline demo/baseline.json \
    --report reports/latest.md --alerts alerts.log

# Exit code is 1 when a critical finding exists, 0 otherwise.

# 3. (Optional) email the summary when a run finds problems.
#    Add an "email" block to config.json (see "Config format" below)
#    and export the SMTP password — the run sends one plain-text
#    email per failing run and prints "Email alert sent to ...".
#    With no email block, the run above works exactly as before.

# 4. (Optional) friendlier explanations via OpenAI
export OPENAI_API_KEY=sk-...
python -m pipeline_health_monitor.cli run --config demo/config.json \
    --baseline demo/baseline.json --enhance
```

Run from the project root with `PYTHONPATH=src`, or install the package
with `pip install -e .` (no `setup.py` is included yet — the demo uses
`PYTHONPATH=src`).

### Config format

`config.json` lists the tables to watch and their sources:

```json
{
  "metadata_path": "demo/metadata.json",
  "defaults": {
    "expected_interval_hours": 24,
    "null_rate_threshold_pp": 0.10
  },
  "tables": [
    {
      "name": "orders",
      "source": {"type": "sqlite", "path": "demo/data/pipeline.db"},
      "expected_interval_hours": 24
    },
    {
      "name": "customers",
      "source": {"type": "sqlite", "path": "demo/data/pipeline.db"},
      "expected_interval_hours": 48
    },
    {
      "name": "products",
      "source": {"type": "csv", "path": "demo/data/products.csv"},
      "null_rate_threshold_pp": 0.05
    }
  ]
}
```

`metadata.json` maps each table to the ISO timestamp of its last update
— written by whatever loads the tables. The freshness check compares it
against `expected_interval_hours`.

### Per-table thresholds

Every threshold can be set per table, so a slow dimension table and a
strict fact table don't share one tolerance. Precedence for each
threshold is: the table's own value, then the config-level `defaults`
block, then the built-in default.

| Setting | What it controls | Built-in default |
|---|---|---|
| `expected_interval_hours` | Freshness window — how often the table should refresh | 24 |
| `null_rate_threshold_pp` | Null-rate rise (percentage points) that counts as a spike | 0.10 |
| `row_count_threshold` | Fractional row-count change that counts as suspicious | 0.20 |
| `value_drift_z` | Mean shift, in baseline standard deviations, that counts as drift | 2.0 |

In the demo config above, `customers` gets a 48-hour freshness window
(it refreshes every two days) while `orders` keeps 24 hours, and
`products` gets a stricter 5-point null-rate limit because price
completeness matters more there. Any threshold not set on a table falls
back to `defaults`, and anything not in `defaults` falls back to the
built-in default — so a config with no `defaults` block and no
per-table values behaves exactly as before.

### Email alerts (optional)

Add an `email` block to `config.json`. It is only read when `enabled`
is `true`; the password is never stored in the file — set the env var
named by `password_env` before running:

```json
{
  "email": {
    "enabled": true,
    "host": "smtp.gmail.com",
    "port": 587,
    "use_tls": true,
    "user": "alerts@example.com",
    "password_env": "PIPELINE_SMTP_PASSWORD",
    "from": "alerts@example.com",
    "to": ["data-team@example.com", "oncall@example.com"]
  }
}
```

```bash
export PIPELINE_SMTP_PASSWORD='...'
```

- An email is sent only when the run finds at least one problem;
  healthy runs send nothing.
- The subject is a one-line count (`Pipeline Health Monitor:
  4 problem(s) - 3 critical, 1 warning`); the body is the same
  plain-English summary the console shows.
- `use_tls` is STARTTLS (port 587). For implicit SSL (port 465) set
  `"use_ssl": true` instead. `to` accepts one address or a list.
- A failed send (wrong credentials, unreachable server, missing
  password env var) prints a warning on stderr and the run continues
  normally — the exit code and the report are unaffected.

## Demo

The demo builds a small simulated order pipeline (2,500 orders,
800 customers, 300 products), verifies a healthy run, then injects three
realistic faults and verifies the monitor catches all of them:

```bash
bash demo/run_demo.sh
```

What it does:

1. **Generate** sample tables and a baseline.
2. **Clean run** — the monitor reports healthy (exit 0).
3. **Inject faults:**
   - (a) the `orders` table goes stale — its last-updated time is
     backdated 3 days, as if the daily job stopped running;
   - (b) the `customers` table changes shape — the `email` column is
     dropped and a new `loyalty_tier` column appears;
   - (c) the `products` table gets a null spike — ~60% of prices are
     blanked, as if the source stopped sending the field.
4. **Faulted run** — the monitor reports all three (exit 1), and the
   script verifies each check type appears in the report.

Example faulted output (from `reports/faulted.md`):

```
## Result: 4 problem(s) (3 critical, 1 warning)

### [CRITICAL] orders is stale: last updated 3d 0h ago
### [CRITICAL] customers lost column(s): email
### [WARNING] customers gained new column(s): loyalty_tier
### [CRITICAL] products.price null rate spiked from 2.0% to 62.0%
```

(The schema change produces two findings — one critical for the dropped
column, one warning for the added column — from a single injected fault.)

## Tests

```bash
python -m unittest discover -s tests -v
```

14 unit tests cover the five check functions and the snapshot builder.
23 more cover the email output (formatting, config parsing, sending
via a fake SMTP class, and the Monitor wiring). 7 more cover per-table
thresholds (precedence: table override, then the `defaults` block,
then the built-in default). They use only the standard library.

## What this is not

- This is a portfolio project built on simulated data. It has not been
  used in production and makes no claim about real companies or real
  incidents.
- The sample data is randomly generated. The "faults" are deliberately
  injected for demonstration.
- The thresholds (20% row-count change, 10-point null-rate rise,
  2-standard-deviation value drift, 24-hour freshness window) are
  sensible defaults, not tuned values — a real deployment would tune
  them per table, which the config supports via the `defaults` block
  and per-table overrides (see "Per-table thresholds").
