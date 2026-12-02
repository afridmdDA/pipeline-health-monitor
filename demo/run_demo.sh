#!/usr/bin/env bash
# End-to-end demo: generate clean data, verify a healthy run, inject
# three faults, and verify the monitor catches all three.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=src

echo "=== 1. Generate sample pipeline data ==="
python3 demo/generate_data.py

echo ""
echo "=== 2. Clean run (expect: healthy, exit 0) ==="
python3 -m pipeline_health_monitor.cli run \
    --config demo/config.json \
    --baseline demo/baseline.json \
    --report reports/clean.md \
    --alerts alerts.log

echo ""
echo "=== 3. Inject three faults ==="
python3 demo/inject_faults.py

echo ""
echo "=== 4. Faulted run (expect: 3 fault types caught, exit 1) ==="
set +e
python3 -m pipeline_health_monitor.cli run \
    --config demo/config.json \
    --baseline demo/baseline.json \
    --report reports/faulted.md \
    --alerts alerts.log
code=$?
set -e
if [ "$code" -ne 1 ]; then
    echo "FAIL: expected exit code 1 (critical findings), got $code"
    exit 1
fi

echo ""
echo "=== 5. Verify all three injected faults were caught ==="
for check in freshness schema_drift null_rate; do
    if grep -q "Check:\*\* $check" reports/faulted.md; then
        echo "  caught: $check"
    else
        echo "  MISSED: $check"
        exit 1
    fi
done

echo ""
echo "=== 6. Verify per-table thresholds were honoured ==="
# products uses its own null-rate limit (0.05 -> "5 points"), not the
# config default (0.10); orders uses its own 24-hour freshness window.
if grep -q "threshold 5 points" reports/faulted.md; then
    echo "  per-table null-rate threshold used for products (5 points)"
else
    echo "  MISSED: products null-rate finding does not show its 5-point threshold"
    exit 1
fi
if grep -q "expected at least every 24 hours" reports/faulted.md; then
    echo "  per-table freshness window used for orders (24 hours)"
else
    echo "  MISSED: orders freshness finding does not show its 24-hour window"
    exit 1
fi
echo ""
echo "DEMO PASS: stale table, schema change, and null spike all caught."
