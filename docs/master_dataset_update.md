# Master NDIS dataset update

`data/published/master_ndis_service_area_quarter.csv` is the canonical, user-facing service-area-quarter dataset. It contains one national row and one row for each valid NDIA service area in each quarter. Aggregate placeholders such as `Other`, `Missing` and `Region_Missing` are excluded.

## Update command

```powershell
python -m src.update_ndis_master
```

The command reads the official NDIA participant plan-budget, utilisation, payments and active-provider pages, finds the latest quarter available in all four sources, downloads missing CSVs to `data/raw/ndia/`, and rebuilds the master. It also refreshes the optional provider competition evidence and maintains legacy filenames for compatibility. A failed competition refresh retains the previous evidence with its original snapshot; it is never relabelled as current.

Compatibility outputs refresh overlapping historical snapshots as well as adding new ones. Canonical metrics and population denominators overwrite the corresponding quarter-area values, while fields available only in the legacy seed are preserved by the same quarter-area key. The national key is normalised between canonical `Australia` and legacy `ALL`; duplicate legacy keys use their last retained row. Seed-only snapshots outside the canonical rebuild remain in the compatibility files.

The retained backfill includes `Other Territories` in FY2024-25 Q1, Q2 and Q3. Those three historical rows remain inspectable; the latest snapshot has 80 service areas. A geographic label absent from the latest snapshot is excluded from forward projections.

The Streamlit app reads the canonical file directly. Its data cache includes a content fingerprint, so a successful update is visible after the app reruns without any dashboard-code changes. Publication fails before overwriting the canonical output if the latest quarter does not contain 80 service areas, one national row, unique quarter–area keys, valid dates and complete funded-plan counts.

To rebuild from files already downloaded:

```powershell
python -m src.update_ndis_master --no-download
```

To backfill every complete official release from the atlas baseline, or choose a bounded starting quarter:

```powershell
python -m src.update_ndis_master --backfill
python -m src.update_ndis_master --from-quarter "FY2023-24 Q4" --max-releases 40
python -m src.update_ndis_master --no-download --backfill
```

Historical discovery follows explicitly labelled official archive pages with a fixed page bound. Downloads fail rather than silently truncating a range exceeding `--max-releases`. Every complete retained release is rebuilt. `--include-partial` additionally rebuilds selected available historical families and labels each metric's official, inherited or unavailable status; it does not bypass latest-quarter publication checks. A retained seed value is never used to replace an official suppressed/missing value from a present source family.

Each source CSV has a `.provenance.json` sidecar containing its source family, source URL when verified, reference-period end, retrieval time when recorded, byte count and SHA-256. Existing files with no retrieval receipt explicitly retain an unknown retrieval time. Official downloads advertising CSV but containing an XLSX workbook are detected from their bytes, normalised from the unique matching worksheet/header, and retain the original `.source.xlsx` plus its checksum and transformation details. Numeric Excel percentage cells are converted to percentage points using their workbook formatting.

Population denominators pass a separate coverage audit before rates are calculated. Incomplete or ambiguous service-area denominators are quarantined as missing, with coverage/status/note fields; inherited seed populations are not a fallback. Their population-dependent rates, gaps and baselines remain missing. Publication permits these explicitly flagged missing denominators while rejecting zero/negative denominators, unflagged missing values and inconsistent derived rates.

When `data/raw/ndia/service_district_to_lga_2021.csv` and `metadata/population_reference_2025.json` are present, every rebuild freshly reconstructs population from that mapping and the retained LGA population table. The reference JSON supplies the independently sourced national total and explicit supported LGA-code aliases; a previously saved audit CSV is not silently reused. `--population-context PATH` is an explicit override for an audited/rebuilt context, and `build_canonical_master(population_context=audited_dataframe)` exposes the same integration for controlled local rebuilds.

Normalised source filenames use this pattern:

```text
participant_plan_budgets_YYYY-MM-DD.csv
plan_utilisation_YYYY-MM-DD.csv
payments_YYYY-MM-DD.csv
active_providers_YYYY-MM-DD.csv
```

The scheduled GitHub workflow checks monthly. When a complete new quarter is available, it validates the rebuild and opens a pull request. Q1 2026–27, ending 30 September 2026, will be labelled `FY2026-27 Q1`; the same date-based logic applies to later quarters.

## Measures

- `funded_plans_count` uses the NDIA active-participant total row, consistent with the existing atlas measure.
- `mean_plan_funding` is the published average annualised committed support budget.
- `mean_plan_utilisation` is stored as a percentage from 0 to 100.
- `service_area_payment_amount` covers the preceding 12 months. Area values sum reported support-item payments and are lower bounds where suppressed items are missing. The Australia value uses non-overlapping official support-class aggregates, including the published missing class. Differences include reporting coverage; the app discloses the residual and withholds payment-gap maps.
- `active_provider_count_quarter` is the published active-provider total for the service district.
- Population-based rates use the static ABS 2025 ERP service-area denominator already used by the atlas.
- Benchmark gaps use `benchmark minus observed`, so a positive value means the service area is below the benchmark.
- `data_quality_flag` contains availability, suppression and validation flags. A populated value does not establish source accuracy. Unvalidated remoteness classifications and benchmarks are withheld.

## Competition evidence

`python -m src.update_supply_evidence` refreshes the official market concentration file and publishes `data/published/provider_competition.csv` plus a checksum manifest. It preserves snapshot, support class, payment band, six-month support window and three-month lag. Only direct-to-provider payments are covered. Exact canonical area/home-state matches are used; cross-state slices and ambiguous historical aliases are not arbitrarily combined. The raw source is retained for review.

## Projections

The app reruns rolling-origin selection when the canonical file changes. It models counts, utilisation, annualised funding and 12-month payments, then derives rates from those projected components. National and area series remain distinct. Historical ranges use each geography's own errors, require at least three origins and are descriptive rather than calibrated prediction intervals. Two payment snapshots cannot establish a validated payment growth model.

Participant age/disability breakdowns, support-class payments and provider slices are published to `data/published/service_area_context.json` during the update. Existing historical contexts are retained when their raw files are absent on a deployment. The app can therefore show these contexts without access to ignored raw files.

## Source pages

- <https://dataresearch.ndis.gov.au/datasets/participant-datasets>
- <https://dataresearch.ndis.gov.au/datasets/payments-datasets>
- <https://dataresearch.ndis.gov.au/datasets/provider-datasets>
