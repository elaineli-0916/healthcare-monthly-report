#!/usr/bin/env python3
"""Offline tests for the deliberately small monthly source collector."""

from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))

from collect_monthly_sources import collect_sources, parse_rss


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "source_collection"
MONTH = "2026-08"


class MonthlySourceCollectionTests(unittest.TestCase):
    def test_fixture_collection_is_pending_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / f"{MONTH}-monthly-supplement.xlsx"
            raw_dir = root / f"{MONTH}-source-raw"

            first = collect_sources(month=MONTH, output=output, raw_dir=raw_dir, fixture_dir=FIXTURES)
            self.assertEqual(first["status"], "PASS")
            self.assertEqual(first["added"], 2)
            self.assertEqual(len(list(raw_dir.glob(f"{MONTH}-clinicaltrials-gov-*.json"))), 1)
            self.assertEqual(len(list(raw_dir.glob(f"{MONTH}-ema-rss-*.xml"))), 1)
            self.assertEqual(len(first["sources"][0]["raw_sha256"]), 64)

            workbook = load_workbook(output)
            clinical = workbook["clinical"]
            clinical_headers = [cell.value for cell in clinical[1]]
            clinical_row = dict(zip(clinical_headers, [cell.value for cell in clinical[2]]))
            self.assertEqual(clinical_row["trial_id"], "NCT09999999")
            self.assertEqual(clinical_row["review_status"], "pending_review")
            self.assertEqual(clinical_row["data_highlight"], None)
            clinical.cell(2, clinical_headers.index("review_status") + 1).value = "approved"
            workbook.save(output)
            workbook.close()

            second = collect_sources(month=MONTH, output=output, raw_dir=raw_dir, fixture_dir=FIXTURES)
            self.assertEqual(second["added"], 0)
            self.assertEqual(second["duplicate"], 2)
            workbook = load_workbook(output, read_only=True)
            self.assertEqual(workbook["clinical"].max_row, 2)
            self.assertEqual(workbook["regulatory"].max_row, 2)
            approved_row = [cell.value for cell in workbook["clinical"][2]]
            self.assertEqual(approved_row[clinical_headers.index("review_status")], "approved")
            workbook.close()

    def test_atom_feed_is_supported(self) -> None:
        raw = b"""<?xml version='1.0' encoding='UTF-8'?>
        <feed xmlns='http://www.w3.org/2005/Atom'>
          <entry><title>Policy candidate</title><link href='https://example.com/policy'/>
          <updated>2026-08-20T10:00:00Z</updated><summary>Summary</summary></entry>
        </feed>"""
        rows = parse_rss(raw, month=MONTH, source_name="Official Feed", source_url="https://example.com/feed.xml", sheet="policy", source_rating="A")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["issuer"], "Official Feed")
        self.assertEqual(rows[0]["review_status"], "pending_review")


if __name__ == "__main__":
    unittest.main()
