from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable


FILES = {
    "patients": "patients.csv",
    "conditions": "conditions.csv",
    "medications": "medications.csv",
    "observations": "observations.csv",
}
REQUIRED_COLUMNS = {
    "patients": {"id", "birthdate", "deathdate"},
    "conditions": {"start", "stop", "patient", "code", "description"},
    "medications": {"start", "stop", "patient", "code", "description"},
    "observations": {"date", "patient", "code", "description", "value", "units"},
}
DIABETES_CODE = "44054006"
HBA1C_CODE = "4548-4"
METFORMIN_NAME = "metformin"
METFORMIN_ALIASES = {
    "fortamet",
    "glucophage",
    "glucophage xr",
    "glumetza",
    "riomet",
}
BRAND_TO_GENERIC = {
    "advil": "ibuprofen",
    "amoxil": "amoxicillin",
    "lipitor": "atorvastatin",
    "motrin": "ibuprofen",
    "nexium": "esomeprazole",
    "prilosec": "omeprazole",
    "tylenol": "acetaminophen",
    "zocor": "simvastatin",
    **{brand: METFORMIN_NAME for brand in METFORMIN_ALIASES},
}
UNIT_ALIASES = {
    "%": "%",
    "percent": "%",
    "mg/dl": "mg/dL",
    "mg / dl": "mg/dL",
    "mmol/l": "mmol/L",
    "mmol / l": "mmol/L",
    "g/dl": "g/dL",
    "g / dl": "g/dL",
    "10^3/ul": "10^3/uL",
    "10*3/ul": "10^3/uL",
    "10^6/ul": "10^6/uL",
    "10*6/ul": "10^6/uL",
    "[iu]/l": "u/l",
    "iu/l": "u/l",
    "": "unitless",
}
FIXED_UNITS = {HBA1C_CODE: "%"}
STRENGTH = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|μg|ug|g|kg|ml|l|meq|mmol|"
    r"actuat|actuations?|puffs?|units?)\b",
    re.IGNORECASE,
)
FORMULATION_WORDS = re.compile(
    r"\b(?:oral|tablet|capsule|extended|release|delayed|immediate|"
    r"solution|suspension|injection|intravenous|intramuscular|subcutaneous|"
    r"topical|cream|chewable|disintegrating|patch|inhaler|metered|dose|"
    r"actuat|actuations|ophthalmic|nasal|rectal|transdermal|syringe|"
    r"prefilled|prefill|pen|powder|spray|liquid|vial|hour|hr)\b",
    re.IGNORECASE,
)


class PipelineError(Exception):
    """Raised when an input folder or pipeline run is invalid."""


def _field(row: dict[str, str], *names: str) -> str:
    for name in names:
        value = row.get(name.casefold())
        if value is not None:
            return value.strip()
    return ""


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    value = value.strip()
    try:
        if "T" in value or " " in value:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise ValueError("invalid_date") from exc


def _shift(value: date | None, days: int) -> str | None:
    if value is None:
        return None
    try:
        return (value + timedelta(days=days)).isoformat()
    except OverflowError as exc:
        raise ValueError("date_shift_out_of_range") from exc


def _stable_offset(pseudonym: str) -> int:
    digest = hashlib.sha256(pseudonym.encode("ascii")).digest()
    return int.from_bytes(digest[:4], "big") % 731 - 365


def _generic_drug(description: str) -> str:
    text = " ".join(description.casefold().split())
    if not text:
        return ""
    text = re.sub(r"^\d+\s*(?:hr|hour)\s+", "", text)
    first = re.match(r"([a-z][a-z0-9-]*(?:\s+[a-z][a-z0-9-]*)?)", text)
    if first:
        possible_brand = first.group(1)
        if possible_brand in BRAND_TO_GENERIC:
            return BRAND_TO_GENERIC[possible_brand]
        first_word = possible_brand.split()[0]
        if first_word in BRAND_TO_GENERIC:
            return BRAND_TO_GENERIC[first_word]
    text = STRENGTH.sub("", text)
    text = FORMULATION_WORDS.sub("", text)
    text = re.sub(r"[^a-z0-9\s-]", " ", text)
    text = " ".join(text.replace("-", " ").split()).strip()
    if text.startswith("metformin hydrochloride"):
        return METFORMIN_NAME
    return text


def _normalized_unit(value: str) -> str:
    unit = " ".join(value.strip().split()).casefold()
    return UNIT_ALIASES.get(unit, unit)


def _unit_conversion_factor(source: str, target: str) -> float | None:
    source_key, target_key = source.casefold(), target.casefold()
    if source_key == target_key:
        return 1.0
    if source_key == "g/dl" and target_key == "g/l":
        return 10.0
    if source_key == "g/l" and target_key == "g/dl":
        return 0.1
    return None


def _read_csv(path: Path) -> Iterable[tuple[int, dict[str, str]]]:
    try:
        handle = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise PipelineError(f"Cannot open required file: {path.name}") from exc
    with handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise PipelineError(f"CSV has no header: {path.name}")
        required = next(
            REQUIRED_COLUMNS[key]
            for key, filename in FILES.items()
            if filename == path.name
        )
        headers = {header.strip().casefold() for header in reader.fieldnames if header}
        missing = sorted(required - headers)
        if missing:
            raise PipelineError(
                f"{path.name} is missing required column(s): {', '.join(missing)}"
            )
        for row_number, row in enumerate(reader, start=2):
            normalized = {
                key.strip().casefold(): str(value or "").strip()
                for key, value in row.items()
                if key
            }
            yield row_number, normalized


def _check_inputs(data_dir: Path) -> dict[str, Path]:
    paths = {key: data_dir / filename for key, filename in FILES.items()}
    missing = [path.name for path in paths.values() if not path.is_file()]
    if missing:
        raise PipelineError(
            f"Missing required CSV file(s) in {data_dir}: {', '.join(missing)}"
        )
    return paths


def _setup(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA foreign_keys = ON;
        CREATE TABLE patients (
            patient_id TEXT PRIMARY KEY,
            birth_date TEXT,
            death_date TEXT
        );
        CREATE TABLE conditions (
            patient_id TEXT NOT NULL REFERENCES patients(patient_id),
            code TEXT NOT NULL,
            start_date TEXT,
            stop_date TEXT
        );
        CREATE TABLE medications (
            patient_id TEXT NOT NULL REFERENCES patients(patient_id),
            generic_name TEXT NOT NULL,
            start_date TEXT NOT NULL,
            stop_date TEXT
        );
        CREATE TABLE observations (
            patient_id TEXT NOT NULL REFERENCES patients(patient_id),
            code TEXT NOT NULL,
            observation_date TEXT NOT NULL,
            value TEXT,
            numeric_value REAL,
            unit TEXT NOT NULL
        );
        CREATE TABLE row_issues (
            source_file TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            reason TEXT NOT NULL,
            action TEXT NOT NULL
        );
        CREATE UNIQUE INDEX conditions_dedupe ON conditions(
            patient_id, code, COALESCE(start_date, ''), COALESCE(stop_date, '')
        );
        CREATE UNIQUE INDEX medications_dedupe ON medications(
            patient_id, generic_name, start_date, COALESCE(stop_date, '')
        );
        CREATE UNIQUE INDEX observations_dedupe ON observations(
            patient_id, code, observation_date, COALESCE(value, ''), unit
        );
        CREATE INDEX idx_conditions_code ON conditions(code, patient_id);
        CREATE INDEX idx_medications_patient_name
            ON medications(patient_id, generic_name, start_date);
        CREATE INDEX idx_observations_patient_code_date
            ON observations(patient_id, code, observation_date);
        """
    )


def _research_count(connection: sqlite3.Connection) -> int:
    rows = connection.execute(
        """
        WITH first_metformin AS (
            SELECT patient_id, MIN(start_date) AS first_date
            FROM medications
            WHERE generic_name = ?
            GROUP BY patient_id
        ),
        eligible AS (
            SELECT p.patient_id, fm.first_date
            FROM patients p
            JOIN first_metformin fm USING (patient_id)
            WHERE p.birth_date IS NOT NULL
              AND EXISTS (
                  SELECT 1 FROM conditions c
                  WHERE c.patient_id = p.patient_id AND c.code = ?
              )
              AND CAST(strftime('%Y', fm.first_date) AS INTEGER)
                  - CAST(strftime('%Y', p.birth_date) AS INTEGER)
                  - (strftime('%m-%d', fm.first_date)
                     < strftime('%m-%d', p.birth_date)) >= 18
        )
        SELECT COUNT(DISTINCT e.patient_id)
        FROM eligible e
        WHERE EXISTS (
            SELECT 1 FROM observations o
            WHERE o.patient_id = e.patient_id
              AND o.code = ?
              AND o.unit = '%'
              AND o.numeric_value > 5.7
              AND o.observation_date > e.first_date
        )
        """,
        (METFORMIN_NAME, DIABETES_CODE, HBA1C_CODE),
    ).fetchone()
    return int(rows[0])


def _unit_modes(path: Path) -> dict[str, str]:
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for _, row in _read_csv(path):
        code = _field(row, "CODE")
        if code:
            counts[code][_normalized_unit(_field(row, "UNITS"))] += 1
    modes = {
        code: sorted(units.items(), key=lambda item: (-item[1], item[0]))[0][0]
        for code, units in counts.items()
        if units
    }
    modes.update(FIXED_UNITS)
    return modes


def run_pipeline(
    data_dir: Path,
    output_dir: Path,
    *,
    shift_days: int | None = None,
) -> dict[str, object]:
    """Normalize synthetic clinical CSVs and write a de-identified SQLite store."""
    data_dir = data_dir.expanduser().resolve()
    output_dir = output_dir.expanduser().resolve()
    paths = _check_inputs(data_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    database = output_dir / "diulize.sqlite"
    if database.exists():
        database.unlink()

    units = _unit_modes(paths["observations"])
    source_to_pseudo: dict[str, str] = {}
    issue_counts: Counter[tuple[str, str, str]] = Counter()

    connection = sqlite3.connect(database)
    try:
        _setup(connection)

        def issue(
            file_name: str,
            row_number: int,
            reason: str,
            action: str = "rejected",
        ) -> None:
            connection.execute(
                "INSERT INTO row_issues VALUES (?, ?, ?, ?)",
                (file_name, row_number, reason, action),
            )
            issue_counts[(file_name, reason, action)] += 1

        with connection:
            patient_ids: set[str] = set()
            valid_patients: list[tuple[int, str, date | None, date | None]] = []
            for row_number, row in _read_csv(paths["patients"]):
                source_id = _field(row, "Id", "ID")
                if not source_id:
                    issue(FILES["patients"], row_number, "missing_patient_id")
                    continue
                if source_id in patient_ids:
                    issue(FILES["patients"], row_number, "duplicate_patient")
                    continue
                birth_raw = _field(row, "BIRTHDATE")
                try:
                    birth = _parse_date(birth_raw) if birth_raw else None
                except ValueError:
                    issue(FILES["patients"], row_number, "invalid_birth_date")
                    continue
                death_raw = _field(row, "DEATHDATE")
                try:
                    death = _parse_date(death_raw) if death_raw else None
                except ValueError:
                    issue(
                        FILES["patients"],
                        row_number,
                        "invalid_death_date_retained_as_null",
                        "retained",
                    )
                    death = None
                patient_ids.add(source_id)
                valid_patients.append((row_number, source_id, birth, death))

            valid_patients.sort(key=lambda item: item[1])
            for index, (row_number, source_id, birth, death) in enumerate(
                valid_patients, start=1
            ):
                pseudonym = f"PAT-{index:06d}"
                source_to_pseudo[source_id] = pseudonym
                days = shift_days if shift_days is not None else _stable_offset(pseudonym)
                try:
                    shifted_birth = _shift(birth, days)
                    shifted_death = _shift(death, days)
                except ValueError:
                    issue(
                        FILES["patients"], row_number, "date_shift_out_of_range"
                    )
                    source_to_pseudo.pop(source_id, None)
                    continue
                connection.execute(
                    "INSERT INTO patients VALUES (?, ?, ?)",
                    (pseudonym, shifted_birth, shifted_death),
                )

            for row_number, row in _read_csv(paths["conditions"]):
                source_id = _field(row, "PATIENT")
                patient_id = source_to_pseudo.get(source_id)
                if patient_id is None:
                    issue(
                        FILES["conditions"],
                        row_number,
                        "unknown_or_invalid_patient",
                    )
                    continue
                code = _field(row, "CODE")
                if not code:
                    issue(FILES["conditions"], row_number, "missing_code")
                    continue
                try:
                    start = _parse_date(_field(row, "START"))
                    stop = _parse_date(_field(row, "STOP"))
                    days = shift_days if shift_days is not None else _stable_offset(patient_id)
                    start_text, stop_text = _shift(start, days), _shift(stop, days)
                except ValueError as exc:
                    issue(FILES["conditions"], row_number, str(exc))
                    continue
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO conditions VALUES (?, ?, ?, ?)
                    """,
                    (patient_id, code, start_text, stop_text),
                )
                if cursor.rowcount == 0:
                    issue(
                        FILES["conditions"], row_number, "duplicate_row", "removed"
                    )

            for row_number, row in _read_csv(paths["medications"]):
                source_id = _field(row, "PATIENT")
                patient_id = source_to_pseudo.get(source_id)
                if patient_id is None:
                    issue(
                        FILES["medications"],
                        row_number,
                        "unknown_or_invalid_patient",
                    )
                    continue
                try:
                    start = _parse_date(_field(row, "START"))
                except ValueError as exc:
                    issue(FILES["medications"], row_number, str(exc))
                    continue
                if start is None:
                    issue(FILES["medications"], row_number, "missing_start_date")
                    continue
                try:
                    stop = (
                        _parse_date(_field(row, "STOP"))
                        if _field(row, "STOP")
                        else None
                    )
                except ValueError as exc:
                    issue(FILES["medications"], row_number, str(exc))
                    continue
                drug = _generic_drug(_field(row, "DESCRIPTION"))
                if not drug:
                    issue(FILES["medications"], row_number, "missing_drug_name")
                    continue
                days = shift_days if shift_days is not None else _stable_offset(patient_id)
                try:
                    start_text, stop_text = _shift(start, days), _shift(stop, days)
                except ValueError as exc:
                    issue(FILES["medications"], row_number, str(exc))
                    continue
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO medications
                    VALUES (?, ?, ?, ?)
                    """,
                    (patient_id, drug, start_text, stop_text),
                )
                if cursor.rowcount == 0:
                    issue(
                        FILES["medications"], row_number, "duplicate_row", "removed"
                    )

            for row_number, row in _read_csv(paths["observations"]):
                source_id = _field(row, "PATIENT")
                patient_id = source_to_pseudo.get(source_id)
                if patient_id is None:
                    issue(
                        FILES["observations"],
                        row_number,
                        "unknown_or_invalid_patient",
                    )
                    continue
                code = _field(row, "CODE")
                if not code:
                    issue(FILES["observations"], row_number, "missing_code")
                    continue
                try:
                    observed = _parse_date(_field(row, "DATE"))
                    if observed is None:
                        raise ValueError("missing_observation_date")
                    days = shift_days if shift_days is not None else _stable_offset(patient_id)
                    observed_text = _shift(observed, days)
                except ValueError as exc:
                    issue(FILES["observations"], row_number, str(exc))
                    continue
                value = _field(row, "VALUE") or None
                if value is None:
                    issue(
                        FILES["observations"],
                        row_number,
                        "blank_value_retained_as_null",
                        "retained",
                    )
                raw_unit = _normalized_unit(_field(row, "UNITS"))
                unit = units.get(code, raw_unit)
                if code == HBA1C_CODE and raw_unit != "%":
                    issue(FILES["observations"], row_number, "hba1c_unit_not_percent")
                    continue
                conversion = _unit_conversion_factor(raw_unit, unit)
                if conversion is None:
                    issue(FILES["observations"], row_number, "incompatible_unit")
                    continue
                numeric_value: float | None = None
                if value is not None:
                    try:
                        numeric_value = float(value)
                        if not math.isfinite(numeric_value):
                            if conversion != 1:
                                issue(
                                    FILES["observations"],
                                    row_number,
                                    "unit_conversion_requires_finite_value",
                                )
                                continue
                            numeric_value = None
                            issue(
                                FILES["observations"],
                                row_number,
                                "non_finite_value_retained_as_text",
                                "retained",
                            )
                        elif conversion != 1:
                            numeric_value *= conversion
                            value = format(numeric_value, ".15g")
                            issue(
                                FILES["observations"],
                                row_number,
                                "equivalent_unit_converted",
                                "retained",
                            )
                    except ValueError:
                        if conversion != 1:
                            issue(
                                FILES["observations"],
                                row_number,
                                "unit_conversion_requires_numeric_value",
                            )
                            continue
                        issue(
                            FILES["observations"],
                            row_number,
                            "non_numeric_value_retained_as_text",
                            "retained",
                        )
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO observations
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        patient_id,
                        code,
                        observed_text,
                        value,
                        numeric_value,
                        unit,
                    ),
                )
                if cursor.rowcount == 0:
                    issue(
                        FILES["observations"], row_number, "duplicate_row", "removed"
                    )

        result = _research_count(connection)
        events = [
            {"file": file_name, "reason": reason, "action": action, "rows": count}
            for (file_name, reason, action), count in sorted(issue_counts.items())
        ]
        manifest = {
            "product": "Diulize",
            "input_files": list(FILES.values()),
            "patients_loaded": connection.execute(
                "SELECT COUNT(*) FROM patients"
            ).fetchone()[0],
            "conditions_loaded": connection.execute(
                "SELECT COUNT(*) FROM conditions"
            ).fetchone()[0],
            "medications_loaded": connection.execute(
                "SELECT COUNT(*) FROM medications"
            ).fetchone()[0],
            "observations_loaded": connection.execute(
                "SELECT COUNT(*) FROM observations"
            ).fetchone()[0],
            "research_question": (
                "Patients aged 18 or over when they started metformin, with "
                "type 2 diabetes (SNOMED 44054006), and at least one HbA1c "
                "above 5.7% (LOINC 4548-4) on a later calendar date."
            ),
            "research_count": None if result < 10 else result,
            "research_count_suppressed": result < 10,
            "date_shift": (
                "A stable patient-specific offset between -365 and +365 days"
                if shift_days is None
                else f"{shift_days} days applied to every patient's dates"
            ),
            "canonical_unit_count": len(units),
            "canonical_units": units,
            "rows_rejected_or_removed": [
                event for event in events if event["action"] != "retained"
            ],
            "normalization_events": [
                event for event in events if event["action"] == "retained"
            ],
            "privacy": (
                "Names, addresses, government identifiers, source patient IDs, "
                "encounter IDs, payer IDs, and other patient identifiers are "
                "not stored. Outputs contain only stable PAT- pseudonyms."
            ),
        }
        report_path = output_dir / "report.json"
        report_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )
        return manifest
    finally:
        connection.close()


def query_count(
    database: Path,
    kind: str,
    value: str,
    *,
    operator: str = "eq",
    code: str | None = None,
) -> dict[str, object]:
    """Return an aggregate count, suppressing groups smaller than ten."""
    if not database.is_file():
        raise PipelineError(f"Database file not found: {database}")
    connection = sqlite3.connect(database)
    try:
        if kind == "diagnosis":
            count = connection.execute(
                "SELECT COUNT(DISTINCT patient_id) FROM conditions WHERE code = ?",
                (value,),
            ).fetchone()[0]
        elif kind == "drug":
            count = connection.execute(
                """
                SELECT COUNT(DISTINCT patient_id) FROM medications
                WHERE generic_name = ?
                """,
                (_generic_drug(value),),
            ).fetchone()[0]
        elif kind == "lab":
            if not code:
                raise PipelineError("Lab queries require a LOINC code")
            if operator not in {"eq", "gt", "gte", "lt", "lte"}:
                raise PipelineError(f"Unsupported lab comparison: {operator}")
            try:
                number = float(value)
            except ValueError as exc:
                raise PipelineError("Lab query value must be numeric") from exc
            sql_operator = {"eq": "=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[operator]
            count = connection.execute(
                f"""
                SELECT COUNT(DISTINCT patient_id) FROM observations
                WHERE code = ? AND numeric_value {sql_operator} ?
                """,
                (code, number),
            ).fetchone()[0]
        else:
            raise PipelineError("Query kind must be diagnosis, drug, or lab")
        return {
            "kind": kind,
            "suppressed": count < 10,
            "patient_count": None if count < 10 else int(count),
            "minimum_group_size": 10,
        }
    finally:
        connection.close()
