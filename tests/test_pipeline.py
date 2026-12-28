import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from diulize.pipeline import query_count, run_pipeline


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.output = self.root / "output"
        patients = [
            [
                f"source-{i:02}",
                "1980-06-01",
                "2022-02-01" if i == 0 else "",
                f"Name {i}",
                f"private-{i}",
            ]
            for i in range(10)
        ]
        patients.extend([
            ["source-10", "1980-06-01", "", "Same Day", "private-10"],
            ["source-11", "2005-06-01", "", "Underage", "private-11"],
        ])
        self._write(
            "patients.csv",
            ["Id", "BIRTHDATE", "DEATHDATE", "FIRST", "SSN"],
            patients,
        )
        conditions = [
            ["2010-01-01", "", f"source-{i:02}", "44054006", "Diabetes"]
            for i in range(12)
        ]
        conditions.extend([
            ["2010-01-01", "", f"source-{i:02}", "small-cohort", "Other"]
            for i in range(9)
        ])
        self._write(
            "conditions.csv",
            ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
            conditions,
        )
        self._write(
            "medications.csv",
            ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
            [
                ["2020-01-01T09:15:00Z", "", f"source-{i:02}", "1",
                 "metformin hydrochloride 500 MG Oral Tablet"]
                for i in range(12)
            ] + [
                ["2020-01-01T09:15:00Z", "", "source-00", "1",
                 "metformin hydrochloride 500 MG Oral Tablet"],
                ["2021-01-01", "", "source-00", "1", "Metformin 500 MG"],
                ["2020-01-01", "", "unknown-patient", "1", "Metformin 500 MG"],
                ["not-a-date", "", "source-00", "1", "Metformin 500 MG"],
            ],
        )
        self._write(
            "observations.csv",
            ["DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS"],
            [
                ["2020-01-02", f"source-{i:02}", "4548-4", "HbA1c", "6.1", "%"]
                for i in range(10)
            ] + [
                ["2020-01-01", "source-10", "4548-4", "HbA1c", "6.1", "%"],
                ["2020-01-02", "source-10", "4548-4", "HbA1c", "5.7", "%"],
                ["2020-01-02", "source-11", "4548-4", "HbA1c", "6.1", "%"],
                ["2020-01-02", "source-00", "4548-4", "HbA1c", "6.1", "mg/dL"],
                ["2020-99-99", "source-01", "4548-4", "HbA1c", "6.1", "%"],
                ["2020-01-02", "source-00", "test-unit", "test", "2", "g/L"],
                ["2020-01-02", "source-01", "test-unit", "test", "2", "g/L"],
                ["2020-01-02", "source-02", "test-unit", "test", "0.2", "g/dL"],
            ],
        )

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, name, header, rows):
        with (self.data / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)

    def test_research_count_is_invariant_under_uniform_date_shift(self):
        first = run_pipeline(self.data, self.output / "shift-0", shift_days=0)
        second = run_pipeline(self.data, self.output / "shift-80", shift_days=80)
        default_shift = run_pipeline(self.data, self.output / "default-shift")
        self.assertEqual(first["research_count"], 10)
        self.assertEqual(first["research_count"], second["research_count"])
        self.assertEqual(first["research_count"], default_shift["research_count"])
        dates = []
        for output in ("shift-0", "shift-80"):
            connection = sqlite3.connect(
                self.output / output / "diulize.sqlite"
            )
            try:
                dates.append(
                    connection.execute(
                        "SELECT birth_date, death_date FROM patients "
                        "WHERE patient_id = 'PAT-000001'"
                    ).fetchone()
                )
            finally:
                connection.close()
        self.assertEqual(dates[0][0], "1980-06-01")
        self.assertEqual(dates[1][0], "1980-08-20")
        self.assertEqual(dates[1][1], "2022-04-22")

    def test_bad_rows_are_counted_without_exposing_source_identifiers(self):
        report = run_pipeline(self.data, self.output / "bad-inputs", shift_days=0)
        reasons = {
            (item["file"], item["reason"]): item["rows"]
            for item in report["rows_rejected_or_removed"]
        }
        self.assertEqual(
            reasons[("medications.csv", "unknown_or_invalid_patient")], 1
        )
        self.assertEqual(reasons[("medications.csv", "invalid_date")], 1)
        self.assertEqual(
            reasons[("observations.csv", "hba1c_unit_not_percent")], 1
        )
        self.assertEqual(reasons[("observations.csv", "invalid_date")], 1)
        self.assertEqual(
            reasons[("medications.csv", "duplicate_row")], 1
        )
        conversions = {
            (item["file"], item["reason"]): item["rows"]
            for item in report["normalization_events"]
        }
        self.assertEqual(
            conversions[("observations.csv", "equivalent_unit_converted")], 1
        )
        serialized = json.dumps(report)
        self.assertNotIn("source-00", serialized)
        self.assertNotIn("private-0", serialized)
        self.assertNotIn("Name 0", serialized)
        database = (self.output / "bad-inputs" / "diulize.sqlite").read_bytes()
        self.assertNotIn(b"source-00", database)
        self.assertNotIn(b"private-0", database)
        self.assertNotIn(b"Name 0", database)

    def test_small_query_counts_are_suppressed(self):
        database = self.output / "bad-inputs" / "diulize.sqlite"
        run_pipeline(self.data, self.output / "bad-inputs", shift_days=0)
        result = query_count(database, "drug", "metformin")
        self.assertTrue(result["suppressed"] is False)
        self.assertEqual(result["patient_count"], 12)
        small_drug = query_count(self.output / "bad-inputs" / "diulize.sqlite", "drug", "unknown")
        self.assertTrue(small_drug["suppressed"])
        small = query_count(database, "diagnosis", "unknown-code")
        self.assertTrue(small["suppressed"])
        self.assertIsNone(small["patient_count"])
        nine = query_count(database, "diagnosis", "small-cohort")
        self.assertTrue(nine["suppressed"])
        self.assertIsNone(nine["patient_count"])
        diagnosis = query_count(database, "diagnosis", "44054006")
        lab = query_count(
            database, "lab", "5.7", operator="gt", code="4548-4"
        )
        self.assertEqual(diagnosis["patient_count"], 12)
        self.assertEqual(lab["patient_count"], 12)
        connection = sqlite3.connect(database)
        try:
            medication_count = connection.execute(
                "SELECT COUNT(DISTINCT patient_id) FROM medications "
                "WHERE generic_name = 'metformin'"
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(medication_count, 12)
        connection = sqlite3.connect(database)
        try:
            converted_value, converted_unit = connection.execute(
                "SELECT value, unit FROM observations "
                "WHERE code = 'test-unit' AND patient_id = 'PAT-000003'"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(converted_value, "2")
        self.assertEqual(converted_unit, "g/l")


if __name__ == "__main__":
    unittest.main()
