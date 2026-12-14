# Population concordance audit — 10 November 2026

The population layer is a **static whole-LGA approximation**, using retained
2025 estimated resident populations and the NDIA service-district-to-LGA 2021
mapping. Complete matching does not certify exact district boundaries or
quarter-matched resident populations.

## Inputs and explicit decisions

- Authoritative district mapping:
  `data/raw/ndia/service_district_to_lga_2021.csv`, downloaded from
  <https://dataresearch.ndis.gov.au/media/3218/download?attachment=>.
- LGA populations: `data/processed/lga_population_2025_erp.csv`. Its historical
  `lga_code_2021` column name must not be taken as proof that every code still
  matches the older district mapping.
- Moreland code `25250` is resolved to Merri-bek code `24700` only when the
  caller supplies that reviewed alias. The function does not guess renamed
  councils or choose new codes from similar names.
- Named `No usual address` and `Migratory - Offshore - Shipping` pseudo-LGAs
  are excluded from residential denominators. Other unmatched LGAs are not
  assumed to have zero population.
- A district mapped to one real LGA may be recovered from one exact,
  case-insensitive council-name match after removing administrative type/state
  suffixes. Ambiguous names remain unavailable.
- A real LGA resolved to more than one district is quarantined. No equal,
  land-area or other allocation fractions are invented.
- An independent national denominator must be passed explicitly. The updater
  retains its source/vintage receipt separately; the country total is never
  calculated by summing service-area estimates.
  The reviewed 2025 figure is 27,613,654 from ABS Data by Region
  (`ERP_P_20`, year 2025), retrieved 10 November 2026:
  <https://dbr.abs.gov.au/region.html?lyr=aus&rgn=AUS>.

## Results for the retained inputs

| District | Result | Matching evidence |
|---|---:|---|
| Hume Moreland | 467,993 | Hume 278,885 plus Merri-bek 189,108; 2 of 2 real LGAs matched; one explicit code alias |
| ACT | 484,630 | Unincorporated ACT matched; two named nonspatial pseudo-LGAs excluded |
| East Arnhem | 8,130 | One real LGA; unique exact council-name recovery |

All 80 service areas present in the canonical NDIS dataset have complete
residential LGA matching with the reviewed Moreland alias. No cross-district
real-LGA population-code overlaps were found in the supplied mapping.

The 80-area population sum is **27,593,094**. The caller-provided independent
national population is **27,613,654**, leaving **20,560** outside those area
totals. The usable total across all 92 mapping district labels is 27,608,692;
the residual to the independent country total is 4,962. These residuals are
retained, not allocated or assigned a cause without further evidence.

## Integration contract

`src.ndis_population.rebuild_population_context(mapping, lga_population,
code_aliases, independent_national_population=...)` returns explicit population
values, matching coverage, denominator status, exclusions, alias counts and
audit notes. Missing, overlapping or ambiguous area denominators are `NaN`
with a status starting `quarantined_`.

`merge_audited_population(frame, audited_context)` cannot restore a quarantined
or absent area population from an older seed. An explicitly sourced national
row takes precedence over a stale national seed. Other context fields remain
the caller's responsibility.

`audit_population_context(context, lga_population)` is a conservative fallback
for retained aggregate contexts when the authoritative crosswalk is absent.
Without the crosswalk it cannot infer ACT's nonspatial exclusions or repair a
partly matched multi-LGA district. This difference is intentional.
