# Diulize

**Strain clinical data into research-ready cohorts.**

The name is inspired by Greek *διυλίζω* (*diulízō*), “to strain” or “filter.”

Diulize is a local, privacy-first pipeline for the Dumroo Hackathon 2026 Mini
Clinical Data Platform. It uses only Python's standard library and the
challenge's synthetic CSV files. It does not upload data or store names,
addresses, government identifiers, source patient IDs, encounter IDs, or payer
IDs.

## Run

Use Python 3.11 or later. Unzip the supplied dataset; the input folder must
contain `patients.csv`, `conditions.csv`, `medications.csv`, and
`observations.csv`.

From this repository:

```powershell
py -m diulize run --data-dir "C:\path\to\coherent-clinical-data-csv" --output-dir output
```

One command ingests all four CSVs, normalizes dates, generic drug names, and
units, de-identifies patient records, records rejected/removed rows, and
answers the required research question. By default, each patient receives a
stable date shift derived from their generated pseudonym. To test another
uniform shift:

```powershell
py -m diulize run --data-dir "C:\path\to\coherent-clinical-data-csv" --output-dir shifted-output --shift-days 80
```

The run writes `output\diulize.sqlite` and `output\report.json`. Do not submit
the source data or generated database; submit code and aggregate demo output
only. The terminal prints a compact run summary; the JSON report also lists
the full per-LOINC canonical-unit registry.

The challenge dataset is the MITRE Coherent Data Set (CC BY 4.0); download it
from the Dumroo tracking page. Diulize does not redistribute it.

## Let others use it

Diulize is a local command-line tool, not a hosted website. To share it, publish
the source code as a public GitHub repository, then share the repository URL.
Do not add the challenge CSVs or generated `output` folder to GitHub; both are
excluded by `.gitignore`.

Each user needs Python 3.11 or later and their own copy of the synthetic
challenge dataset, downloaded from the Dumroo tracking page. After cloning the
repository and unzipping the CSVs:

```powershell
git clone <public-repository-url>
cd Diulize
py -m diulize run --data-dir "C:\path\to\coherent-clinical-data-csv" --output-dir output
```

They can then use the aggregate query commands above. Only share aggregate
reports; keep the local SQLite database and source data out of public uploads.

## Aggregate query API

Only aggregate counts are returned. Cohorts smaller than 10 are suppressed:

```powershell
py -m diulize query --kind diagnosis --value 44054006
py -m diulize query --kind drug --value metformin
py -m diulize query --kind lab --code 4548-4 --operator gt --value 5.7
```

Lab comparisons support `eq`, `gt`, `gte`, `lt`, and `lte`. The API never
returns patient-level records or IDs.

## Design and rules

- Patient IDs are replaced by stable `PAT-000001`-style identifiers derived
  from sorted source IDs. Identifiers and direct patient details are not
  written to the output database or report.
- All clinical dates are normalized to `YYYY-MM-DD`. Calendar dates from
  timestamps are retained as written; time zones are not used to move a record
  across calendar days.
- Each patient's dates receive the same deterministic offset (or the explicit
  `--shift-days` test offset), including birth and death dates. Relative timing
  and age therefore remain unchanged.
- Duplicate normalized rows are retained once. Optional blank values remain
  null; required blank fields and invalid dates are rejected with a row-number
  and reason in the local audit table. The report aggregates rejection,
  removal, and retained-blank counts.
- Generic drug labels are normalized and common brand aliases are mapped to
  generic names. Unrecognized names are not guessed.
- Each lab code has one canonical unit: the most frequent normalized input
  unit, except HbA1c (LOINC `4548-4`), which is fixed to `%`. Rows in
  incompatible units are rejected. Equivalent units with a direct scale
  conversion (such as `g/dL` to `g/L`) are converted; analyte-dependent
  conversions are not guessed.
- Diabetes includes any condition row with SNOMED `44054006`, regardless of
  diagnosis date. The earliest metformin start date is used. HbA1c counts only
  when its calendar date is later than that date and its value is greater than
  5.7.

## Privacy limits

Small-count suppression protects single query results, but repeated overlapping
queries can still reveal a person by differencing. A deployed service should
authenticate researchers, log and rate-limit queries, detect overlapping
cohorts, use a privacy budget or controlled noise, and require review before
releasing outputs. Those cross-query controls are described but are not
implemented in this local demo. Pseudonymized health data is still sensitive;
keep the database local and restrict access.

## Validate and demonstrate

```powershell
py -m unittest discover -s tests -v
```

The tests create their own synthetic inputs and demonstrate date-shift
invariance, small-cohort suppression, and handling of an unknown patient, an
impossible date, and an HbA1c unit mismatch. They do not contain the challenge
dataset or its answer.

See [DESIGN.md](DESIGN.md) for the one-page design summary and AI-use log.
