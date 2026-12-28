# Diulize — design and demo

## Why I built it

I chose the Mini Clinical Data Platform track because I wanted to build
something at the intersection of clinical data and trustworthy software. For
me, the interesting part was not just getting a query to return a number. It
was deciding what the pipeline should do when the input is incomplete,
duplicated, or ambiguous—and making those decisions visible.

I named the project Diulize after Greek *διυλίζω* (*diulízō*), “to strain” or
“filter.” It captures the balance I wanted: make the data useful for research
while being careful not to invent meaning the source does not support.

## The question it answers

Diulize counts patients who:

1. Were at least 18 on their first metformin start date.
2. Had type 2 diabetes, represented by SNOMED `44054006`.
3. Had an HbA1c above 5.7%, represented by LOINC `4548-4`, on a strictly
   later calendar date.

The answer for the supplied challenge data is **66**. The pipeline derives it
from the CSVs on each run; neither the patient list nor the answer is
hard-coded.

## How I approached the data

The pipeline turns the four synthetic CSV files into a local SQLite research
store. It replaces patient IDs with stable pseudonyms, normalizes dates, drug
names, and compatible lab units, and exposes aggregate diagnosis, medication,
and lab queries. Individual records and IDs are never returned by the query
interface, and counts below 10 are suppressed.

I wanted the cleaning work to be auditable without making the audit log another
place where sensitive values accumulate. Each rejected or removed row is
tracked by source file, line number, and reason; the log does not copy the raw
row values. The report shows aggregate counts by reason.

One choice illustrates the approach. In the supplied data, 14,640 eGFR
observations use `mL/min` while the canonical unit is
`mL/min/{1.73_m2}`. I reject them rather than convert them: the units represent
different normalizations, and the information needed for a safe conversion is
not available. By contrast, `g/dL` to `g/L` is a direct scale conversion, so
the 10 equivalent observations can be converted safely. I would rather show a
clear rejection than produce a plausible-looking result based on a guess.

Dates are handled consistently too. A timestamp is reduced to the calendar
date written in the source; one deterministic offset is applied to every date
for a patient, including birth and death dates. This preserves age and event
ordering. The tests also confirm that applying a different uniform offset does
not change the research answer.

## Demo sequence

1. Run `py -m diulize run --data-dir "<dataset-folder>" --output-dir output`.
2. Show the result, **66**, and the rejection/removal summary in the terminal
   and `output/report.json`.
3. Run the example diagnosis, medication, and lab queries from the README;
   show that a cohort below 10 is suppressed.
4. Run the pipeline again with `--shift-days 80` and show that the answer is
   unchanged.
5. Run `py -m unittest discover -s tests -v` to show the checks for an
   impossible date, an unknown patient, and an incompatible HbA1c unit.

The result was independently cross-checked against the original CSV dates and
records. The challenge data are synthetic and are not included in this
repository.

## What this demo does not claim

This is a local command-line prototype, not a hosted research service or a
clinical decision tool. Suppressing small counts helps protect a single query,
but repeated overlapping queries can still reveal information by
differencing. A production service would need access controls, query-history
and overlap checks, rate limits, and a privacy budget or controlled noise.
Pseudonymized health data still needs protection.

## How I used AI

I used AI assistance to interpret the brief, draft parts of the pipeline, and
create synthetic edge-case tests. I reviewed the choices against the challenge
requirements rather than treating generated code or explanations as
authoritative—especially for clinical terminology, unit conversion, date
handling, and privacy.

The tests caught two issues in an early version: invalid medication dates
were not being rejected, and equivalent unit variants were being rejected
instead of normalized. I updated the pipeline and tests so invalid dates are
recorded and only directly equivalent units are converted. That review process
is part of why the project favors visible, testable decisions over silent
cleanup.
