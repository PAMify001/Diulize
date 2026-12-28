# Diulize

**A careful filter between clinical data and research-ready answers.**

I built Diulize for the Mini Clinical Data Platform track of Dumroo Hackathon
2026. The name comes from Greek *διυλίζω* (*diulízō*), “to strain” or “filter”:
that felt right for a tool that has to clean data without quietly changing what
it means.

I chose this problem because clinical data work sits at the intersection of
usefulness and trust. A pipeline should do more than produce a number; it
should make its cleaning decisions understandable and avoid pretending to know
what it cannot safely infer.

## What it does

Diulize reads the challenge's four synthetic CSV files and builds a local
SQLite database. It normalizes dates, generic drug names, and compatible units;
replaces patient IDs with pseudonyms; and records rejected or duplicate rows
without copying their raw values into the audit log.

It answers the challenge question: how many patients were at least 18 on their
first metformin start date, had type 2 diabetes (SNOMED `44054006`), and had an
HbA1c above 5.7% (LOINC `4548-4`) on a later calendar date? On the supplied
challenge data, the result is **66**. The pipeline computes the answer from the
input files each time; it is not hard-coded.

This is a local command-line demo, not a hosted service. It uses Python's
standard library and does not send data over the network.

## Try it

You need Python 3.11 or later and your own copy of the synthetic challenge
dataset. The dataset is not included in this repository; download it from the
Dumroo tracking page and unzip it so the folder contains
`patients.csv`, `conditions.csv`, `medications.csv`, and `observations.csv`.
The dataset is the MITRE Coherent Data Set (CC BY 4.0); Diulize does not
redistribute it.

```powershell
git clone https://github.com/PAMify001/Diulize.git
cd Diulize
py -m diulize run --data-dir "C:\path\to\coherent-clinical-data-csv" --output-dir output
```

The run writes `output\diulize.sqlite` and `output\report.json`. The terminal
shows a compact summary; the report also includes the canonical-unit registry.
Keep the source CSVs and generated database local. Share aggregate results,
not patient-level data.

To check that the research answer is unchanged under another uniform date
shift, run:

```powershell
py -m diulize run --data-dir "C:\path\to\coherent-clinical-data-csv" --output-dir shifted-output --shift-days 80
```

Each patient's dates receive the same shift, so their ages and event ordering
stay consistent. The explicit shift is useful for testing that the result does
not depend on the displayed dates.

## Ask aggregate questions

The query interface returns counts, never patient records or IDs. Cohorts
smaller than 10 are suppressed:

```powershell
py -m diulize query --kind diagnosis --value 44054006
py -m diulize query --kind drug --value metformin
py -m diulize query --kind lab --code 4548-4 --operator gt --value 5.7
```

Lab comparisons support `eq`, `gt`, `gte`, `lt`, and `lte`.

## A choice I care about

I made the pipeline conservative around lab units. For example, it does not
convert eGFR results from `mL/min` to `mL/min/{1.73_m2}`: those units describe
different normalizations, and the data needed for a safe conversion is not
available. It records why the rows were rejected instead of making them look
compatible. Equivalent units with a direct scale conversion, such as `g/dL`
and `g/L`, can be converted.

That principle runs through the rest of the pipeline too: normalize what can
be justified, keep a record of what was removed, and do not guess at the rest.

## Privacy and limitations

- Patient IDs are replaced with stable `PAT-000001`-style pseudonyms. Names,
  addresses, government identifiers, source patient IDs, encounter IDs, and
  payer IDs are not written to the output database or report.
- Each patient's dates receive one deterministic offset, including birth and
  death dates. Relative timing and age remain unchanged.
- Duplicate normalized rows are retained once. Invalid required fields and
  dates are rejected with a source filename, row number, and reason in the
  local audit table. Optional blanks remain null.
- Common brand names are mapped to generic names. Unrecognized names are not
  guessed.
- HbA1c is fixed to `%`. Incompatible units are rejected; only direct,
  equivalent conversions are applied.

Small-count suppression protects an individual query, but repeated overlapping
queries can still reveal information by differencing. A production service
would need authentication, query-history controls, rate limits, and a privacy
budget or controlled noise. Those controls are not implemented here.
Pseudonymized health data is still sensitive, so keep the database local and
restrict access. This project uses synthetic data and is not a clinical
decision tool.

## Run the tests

```powershell
py -m unittest discover -s tests -v
```

The tests use their own synthetic inputs. They cover date-shift invariance,
small-cohort suppression, and bad inputs such as an unknown patient, an
impossible date, and an incompatible HbA1c unit.

For the implementation choices, demo steps, limitations, and AI-use notes,
see [DESIGN.md](DESIGN.md).
