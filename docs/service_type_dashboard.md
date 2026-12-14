# Service dashboard

This is the current guide to Atlas, Service Area Trends, Service Area Ranking, Saturation, Documentation, Reproducibility and Data. The authoritative active equations are in [calculations.md](calculations.md). Earlier methods and implementation-review notes are labelled as archived.

## Scope

The atlas visualises recorded NDIS plans, committed funding, utilisation, provider activity and covered payments. It does not claim to visualise access or rights metrics. It is not intended to provide a complete picture of workforce capability. Regularly refreshed workforce context is a possible future implementation; the source assessment is in [workforce_metrics.md](workforce_metrics.md) and `metadata/workforce_sources.json`.

## Detailed-service coverage

| Selection | Retained evidence | Measurement limits |
| --- | --- | --- |
| All supports | Four core measures across nine quarterly snapshots | Funding is annualised. Providers cover registered NDIA-paid agency-managed activity in the quarter; funded plans cover all management types. |
| Support coordination, local and Australia | Four measures for 80 local areas and Australia across FY2025-26 Q1-Q4 | Funding and providers use six-month exposure and broader management scope. Exact start/end dates remain unverified. Four Barkly utilisation discrepancies are retained and disclosed. |
| Supported independent living (SIL) | Local funded-participant observations and nine explicit national quarterly counts | No service-specific funding, utilisation or provider counts are inferred. Suppressed local counts remain missing; national totals are explicitly sourced rather than summed from local areas. |
| Speech therapy and other item-defined services | Reported payments for reviewed categories or item codes, with suppression and overlapping 12-month windows identified | Item participants overlap. Payment evidence cannot replace unique funded plans, committed budgets, utilisation or provider availability. |

The panel is `data/published/master_ndis_service_area_support_quarter.csv`. Source, availability and measurement basis accompany each primitive. Its provenance JSON records input checksums and service definitions. Service coverage is presented before interpretation. Rebuild with `python -m src.build_support_panel`.

An independently reviewed `data/raw/ndia/service_type_metrics.csv` can supply additional exact service-area primitives. Its contract requires service, quarter, geography, source and compatible measurement basis; unsupported values are not manufactured from payment shares.

## Measures and references

- Plan rate is service-specific funded plans divided by fixed 2025 ERP, multiplied by 1,000.
- Provider density is matching active providers divided by funded plans: per 1,000 in Trends and Ranking, and per 100 in Saturation. It describes recorded activity, not workforce capability.
- Mean funding retains its source reference period. Annualised funding and six-month commitments are not compared as equivalent levels.
- Trends show `100 * (area value / same-quarter reference - 1)`. Zero is the selected reference. Utilisation deviations are relative percentages, not percentage-point differences.
- Ranking uses the same signed relative formula and orders areas from most positive to most negative. Missing comparisons remain unranked. Pinning, state filters and shorter views support reading the full area comparison.
- A local area's National mean provider-density reference is the arithmetic mean of compatible local-area provider rates, with at least two comparable areas. This avoids treating a nationally unique provider count as an equivalent local-market ratio. The reference pool is calculated before display-only geographic filtering. Provider counts are never summed to create a national provider total.
- National references for other core metrics use the explicit Australia observation. Australia itself retains its explicit national provider density; its comparison with its own same-quarter national value is zero.
- Remoteness mean uses comparable same-quarter rates for the same service and population-dominant Census 2021 class, including the selected area and excluding Australia. Another comparable area is required. Other-area median excludes Australia and the selected area.

## Remoteness and population

All 80 current service areas have validated population-composition classifications derived from ABS Census 2021 mesh-block counts, mesh-block-to-SA1 and remoteness allocations, and the official LGA-2021-to-NDIA-district crosswalk. ACT is population-dominant Major Cities. Every class share and unclassified share is retained; a plurality below 50% is labelled as mixed. A tie, no positive population or unclassified population capable of reversing the leading class makes a classification unavailable.

The classification is an area-level whole-LGA approximation. Its Census 2021 population composition does not replace the separate fixed 2025 ERP denominator. Source hashes and validation checks are in `data/audits/remoteness_population_validation_2021.json`.

## Saturation view

The horizontal measure is funded plans per 1,000 residents multiplied by mean committed funding, indexed to the spatial reference. The vertical axis indexes utilisation; bubble size shows providers per 100 plans.

Only three spatial benchmark choices are offered: National mean, Remoteness mean and Other-area median. Historical baseline and Previous quarter answer temporal questions and are not used to assign this spatial pattern.

The label **Combined metric pattern** identifies above-reference funding density together with below-reference utilisation and provider density. The selected margin sets how far each component must extend beyond its reference. It is a transparent descriptive conjunction, not a calibrated access, rights, shortage or adequacy classification. Component values, reference rates and missing evidence remain inspectable. Incomplete records stay unclassified.

## Forecast selection and evaluation

`app/ndis_projection.py` compares persistence with Ridge using earlier chronological validation folds. The latest observed quarter is excluded from selection and retained for one independent policy evaluation; the chosen policy is then fitted for production. Fitting a Ridge model does not automatically make it the selected forecast.

Training windows and forecast tails cannot cross incompatible or missing measurement bases, missing quarters, or explicitly unverified seed observations. Those historical source values remain inspectable in Data but are not treated as verified model inputs. Sparse compatible histories use labelled persistence; unavailable primitives remain unavailable.

Rolling-origin checks report errors separately for horizons with eligible observed evidence, including derived rates where available. Short history leaves longer horizons unevaluated. These checks do not validate future same-quarter benchmark gaps, and no calibrated prediction interval is claimed.

Projection caches include input content, service, horizon and observed-data cutoff. Area and reference transformations are recalculated for the selected context.

## Interaction and evidence inspection

Atlas restores snapshot and benchmark from shared URLs. Measure, Snapshot, Benchmark and Map/Table share one desktop row. The full-width map contains a vertical legend. Five metropolitan insets run across the bottom of the Australia map, using the inset renderer's original geographic scaling. South Western Sydney and Nepean Blue Mountains remain on the Australia map and are excluded from the Sydney inset. Findings and source-period notes follow the map. Documentation contains the scope explanation, and downloads are available in Data. Selected area links preserve their snapshot and benchmark. Missing first-quarter provider-change history is distinguished from a geographic join failure.

Compatible area, service, snapshot and benchmark context is retained across views. Data displays core measures first, with additional source fields available separately. Reproducibility provides working source, the current equations, source receipts and a code-and-maths ZIP with a per-file SHA-256 manifest. Archived files remain labelled rather than silently presented as current guidance.
