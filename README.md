# NDIS Plans and Provider Atlas

The atlas compares recorded NDIS plans, committed funding, utilisation, provider activity and covered payments across service areas and quarters. It does not claim to visualise access or rights metrics. It is not intended to provide a complete picture of workforce capability; workforce context is a possible future extension.

## Run locally

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app\ndis_service_area_dashboard.py
```

Rebuild from retained source files and run checks:

```powershell
python -m src.update_ndis_master --no-download
python -m pytest -q
```

When only fine-service extracts change, `python -m src.build_support_panel` rebuilds that panel separately.

`python -m src.update_ndis_master` checks official NDIA releases before rebuilding. Source periods and per-metric lineage remain explicit when a release is incomplete. See [the master-data updater](docs/master_dataset_update.md) for the acquisition contract.

## Views

| View | Purpose |
| --- | --- |
| Atlas | Geographic differences in recorded indicators, with one row of controls, a full-width map, an internal vertical legend and findings below. Selected-area links open trends with their snapshot and benchmark. |
| Service Area Trends | Four measures in one graph, showing each quarter's signed relative difference from that same quarter's benchmark. Australia is selectable alongside local areas. |
| Service Area Ranking | Signed benchmark differences ordered from most positive to most negative, with area pinning, state filtering and shorter display options. |
| Saturation | Funding density, utilisation and provider presence against spatial references. A configurable margin identifies a neutral **Combined metric pattern**, not a service-adequacy classification. |
| Documentation | What the atlas measures, its scope and how to read the map and comparisons. |
| Reproducibility | Working source, current equations, source receipts, model diagnostics and a code-and-maths ZIP with file hashes. Archived guidance is labelled. |
| Data | Core measures first, optional source fields, coverage by service and filtered/full CSV downloads. |

Selections are retained across compatible views. A missing measure is not zero and is not filled from a broader service class. The first provider-change snapshot has no prior-quarter comparison; that is distinct from a boundary-join failure.

## Evidence and comparisons

The canonical all-support panel is `data/published/master_ndis_service_area_quarter.csv`. The fine-service panel is `data/published/master_ndis_service_area_support_quarter.csv`; each primitive has source, availability and measurement-basis fields.

- **All supports:** the published panel spans 16 quarters from December 2022 to September 2026. Coverage varies by measure and area. Funding is annualised. Provider counts cover registered providers paid by the NDIA for agency-managed activity in the quarter; funded plans include all management types.
- **Support coordination:** four measures for all 80 local service areas and Australia across FY2025-26 Q1-Q4. Funding and providers use a six-month exposure and broader management scope. Exact exposure start/end dates remain unverified; four Barkly utilisation reconciliation discrepancies remain labelled.
- **SIL:** service-specific funded-participant observations, including nine explicit national quarterly counts. Missing local values remain missing. No SIL-only funding, utilisation or provider values are inferred from whole-plan statistics.
- **Other fine services:** reviewed item-payment evidence where available; it does not supply unique funded plans, service budgets, utilisation or provider capacity.

For local areas, **National mean provider density** is the arithmetic mean of compatible same-quarter local-area provider rates, requiring at least two areas. It is not the national unique-provider count divided by national plans, and it never sums provider counts into a national total. National references for the other core metrics use the explicit Australia observation. The Australia selection retains its explicit national provider ratio. Remoteness means use compatible local areas in the same population-dominant class; other-area medians exclude the selected area.

All 80 current service areas have population-composition remoteness classifications rebuilt from Census 2021 mesh-block counts and official allocation files. ACT is Major Cities by this calculation. Mixed-area class shares are retained. These 2021 grouping data are separate from the fixed 2025 ERP rate denominator.

## Forecasts and limits

Persistence competes with Ridge on earlier chronological validation folds. The latest quarter remains untouched for evaluation, followed by production fitting of the selected policy. Explicitly unverified seed observations are excluded from fitting windows and forecast tails. Sparse histories use labelled carry-forwards.

Per-horizon rolling checks report the horizons for which verified observations actually exist. They assess levels and derived rates, not future benchmark-gap accuracy. No calibrated prediction interval or validated service-access outcome is claimed.

## Current documentation

- [Detailed-service dashboard guide](docs/service_type_dashboard.md)
- [Active equations and calculation definitions](docs/calculations.md)
- [Workforce sources: possible future extension](docs/workforce_metrics.md)
- [Geographic and population acquisition](metadata/source_acquisition.md)

`docs/method.md`, legacy Tableau outputs and earlier authoring experiments are retained as historical material. They do not define the active calculations.
