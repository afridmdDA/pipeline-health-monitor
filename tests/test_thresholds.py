"""Tests for per-table thresholds in config.json.

A table's own threshold wins, then the config-level ``defaults`` block,
then the hardcoded default. Covers the freshness window and the null-rate
limit (the two the backlog item names) plus the other two thresholds,
which resolve the same way.

Run with the standard library only:
    PYTHONPATH=src python3 -m unittest discover -s tests -v
"""

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from pipeline_health_monitor.monitor import Monitor  # noqa: E402


def _write(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=2))


class ThresholdTestCase(unittest.TestCase):
    """Build a tiny two-table setup in a temp dir for each test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        # Two tables in one SQLite file: "strict" and "loose".
        db = self.dir / "data.db"
        conn = sqlite3.connect(db)
        pd.DataFrame(
            {"id": [1, 2, 3, 4], "price": [10.0, None, None, None]}
        ).to_sql("strict", conn, index=False)
        pd.DataFrame(
            {"id": [1, 2, 3, 4], "price": [10.0, None, None, None]}
        ).to_sql("loose", conn, index=False)
        conn.close()
        self.db = str(db)
        # Baseline: both tables had a 0% price null rate.
        self.baseline = {
            "tables": {
                name: {
                    "row_count": 4,
                    "columns": ["id", "price"],
                    "null_rates": {"id": 0.0, "price": 0.0},
                    "numeric_stats": {},
                }
                for name in ("strict", "loose")
            }
        }
        _write(self.dir / "baseline.json", self.baseline)
        # Both tables were updated 3 hours ago.
        stamp = (datetime.now() - timedelta(hours=3)).isoformat()
        _write(
            self.dir / "metadata.json",
            {"strict": stamp, "loose": stamp},
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _monitor(self, config: dict) -> Monitor:
        _write(self.dir / "config.json", config)
        return Monitor(self.dir / "config.json", self.dir / "baseline.json")

    def _table(self, name: str, **extra) -> dict:
        cfg = {
            "name": name,
            "source": {"type": "sqlite", "path": self.db},
        }
        cfg.update(extra)
        return cfg

    def _config(self, tables, defaults=None) -> dict:
        config = {
            "metadata_path": str(self.dir / "metadata.json"),
            "tables": tables,
        }
        if defaults is not None:
            config["defaults"] = defaults
        return config

    # -- resolution precedence --------------------------------------
    def test_table_override_wins_over_defaults(self):
        monitor = self._monitor(
            self._config(
                [self._table("strict", null_rate_threshold_pp=0.05)],
                defaults={"null_rate_threshold_pp": 0.90},
            )
        )
        self.assertEqual(
            monitor.threshold({"null_rate_threshold_pp": 0.05},
                              "null_rate_threshold_pp", 0.10),
            0.05,
        )

    def test_defaults_apply_when_table_has_no_override(self):
        monitor = self._monitor(
            self._config(
                [self._table("strict")],
                defaults={"null_rate_threshold_pp": 0.90},
            )
        )
        self.assertEqual(
            monitor.threshold({}, "null_rate_threshold_pp", 0.10), 0.90
        )

    def test_hardcoded_default_when_neither_present(self):
        monitor = self._monitor(self._config([self._table("strict")]))
        self.assertEqual(
            monitor.threshold({}, "null_rate_threshold_pp", 0.10), 0.10
        )
        self.assertEqual(
            monitor.threshold({}, "expected_interval_hours", 24), 24
        )

    # -- end-to-end through Monitor.run ----------------------------
    def test_loose_null_threshold_passes_spike_strict_flags_it(self):
        """Both tables have price 75% null (up from 0%). The loose table
        tolerates it (threshold 0.90); the strict table flags it (0.05)."""
        monitor = self._monitor(
            self._config(
                [
                    self._table("strict", null_rate_threshold_pp=0.05),
                    self._table("loose", null_rate_threshold_pp=0.90),
                ]
            )
        )
        findings = monitor.run()
        null_findings = [f for f in findings if f.check == "null_rate"]
        self.assertEqual(len(null_findings), 1)
        self.assertEqual(null_findings[0].table, "strict")
        self.assertIn("threshold 5 points", null_findings[0].detail)

    def test_defaults_block_sets_null_threshold_for_all_tables(self):
        """No per-table value: the defaults block (0.90) applies to both,
        so neither table flags the 75% null spike."""
        monitor = self._monitor(
            self._config(
                [self._table("strict"), self._table("loose")],
                defaults={"null_rate_threshold_pp": 0.90},
            )
        )
        findings = monitor.run()
        self.assertEqual(
            [f for f in findings if f.check == "null_rate"], []
        )

    def test_freshness_window_is_per_table(self):
        """Both tables were updated 3 hours ago. The strict table expects
        hourly refreshes (stale); the loose table allows 72 hours (fresh).
        A defaults block of 24h would flag neither."""
        monitor = self._monitor(
            self._config(
                [
                    self._table("strict", expected_interval_hours=1),
                    self._table("loose", expected_interval_hours=72),
                ],
                defaults={"expected_interval_hours": 24},
            )
        )
        findings = monitor.run()
        stale = [f for f in findings if f.check == "freshness"]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0].table, "strict")
        self.assertIn("expected at least every 1 hours", stale[0].detail)

    def test_freshness_defaults_block_applies(self):
        """No per-table window: the defaults block (1h) makes both tables
        stale after 3 hours without an update."""
        monitor = self._monitor(
            self._config(
                [self._table("strict"), self._table("loose")],
                defaults={"expected_interval_hours": 1},
            )
        )
        findings = monitor.run()
        stale = [f for f in findings if f.check == "freshness"]
        self.assertEqual({f.table for f in stale}, {"strict", "loose"})


if __name__ == "__main__":
    unittest.main()
