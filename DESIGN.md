# Diulize — design and demo notes

## What it does

Diulize turns the challenge's four synthetic CSV files into a local SQLite
research store. Direct identifiers and source record IDs are discarded;
patient dates are consistently shifted and only stable made-up patient IDs
remain. Researchers can request aggregate diagnosis, medication, or lab counts.
Results under 10 are suppressed.

The required demo question counts patients who were at least 18 on their first
metformin start date, had type 2 diabetes (SNOMED `44054006` on any date), and
had an HbA1c above 5.7% (LOINC `4548-4`) on a strictly later calendar date.
The answer is computed from input files on every run; patient IDs and the
dataset answer are not hard-coded.

## Choices and limits

- Dates use calendar dates as written, with timestamps reduced to their
  written date. Every date for one patient, including birth date, uses the
  same shift. A uniform shift leaves age and event ordering invariant.
- Exact normalized duplicates are kept once. Every rejected or removed row is
  recorded by source filename, line number, and reason; reports expose only
  aggregate reason counts, never rejected values or patient identifiers.
- A row-level provenance ledger is the extra feature: it makes every rejection
  and deduplication auditable without copying raw values into the log. It is
  inspired by the need to make data-cleaning decisions explainable to
  researchers.
- Required fields and invalid dates are rejected. Optional blanks are stored
  as null. HbA1c values without `%` are rejected. Other incompatible lab units
  are quarantined rather than converted using unsafe assumptions; direct
  equivalent conversions such as `g/dL` to `g/L` are allowed.
- Common brand names are mapped to generic names. Unrecognized names are
  normalized but not guessed.
- No individual-level query output is exposed. A single-result threshold does
  not prevent differencing across repeated overlapping queries; an operational
  service would need query-history controls and a privacy budget.
- The data are synthetic. This demo is not a clinical decision tool, and
  pseudonymized records must still be protected.

## Demo sequence

1. Run `py -m diulize run --data-dir "<dataset-folder>" --output-dir output`.
2. Show the aggregate research answer (66 for the supplied data) and
   row-rejection counts in the run summary and `output/report.json`. The answer
   was independently cross-checked against the original CSV dates and records.
3. Run the example diagnosis, medication, and lab queries from the README;
   show that a result below 10 is suppressed.
4. Run the pipeline again with `--shift-days 80`; the computed answer must be
   unchanged.
5. Run `py -m unittest discover -s tests -v` to show the bad-input checks:
   impossible date, unknown patient, and HbA1c in an incompatible unit.

The supplied data contain 14,640 observation rows with LOINC `33914-3` in
`mL/min` while the canonical unit is `mL/min/{1.73_m2}`. These are rejected:
the units represent different eGFR normalization, and the required body
surface-area conversion is unavailable. Ten records using `g/dL` were safely
converted to the equivalent canonical `g/L`.

## AI-use log

AI assistance was used to interpret the brief, draft the pipeline, and create
synthetic edge-case tests. AI can make mistakes in clinical terminology, unit
conversion, date handling, and privacy design. The implementation avoids
unverified unit conversions, uses the exact SNOMED/LOINC codes and calendar
date rules from the brief, and tests date-shift invariance and small-count
suppression. An initial draft failed to reject invalid medication dates and
rejected equivalent unit variants; the tests exposed both, so the pipeline now
records the bad dates and converts only directly equivalent units. Review the
generated report and pipeline output against the challenge instructions before
submission.
