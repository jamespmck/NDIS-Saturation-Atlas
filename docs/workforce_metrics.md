# Workforce data: possible future extension

Checked **10 November 2026**. Status: **researched, not integrated**.

The atlas visualises recorded NDIS plans, funding, utilisation, provider activity and covered payments. It does not claim to visualise access or rights metrics. It is not intended to provide a complete picture of workforce capability. Workforce context could be added in a future implementation.

## Feasible sources

| Source | Potential use | Feasibility |
| --- | --- | --- |
| [National Health Workforce Dataset](https://hwd.health.gov.au/resources/information/nhwds.html) | Annual OT, physiotherapy and psychology headcount/FTE context | Strongest candidate for observed allied-health supply. Geographic tables require a verified export and licence check. |
| [JSA Internet Vacancy Index](https://www.jobsandskills.gov.au/data/internet-vacancy-index) | Monthly recruitment trends | Public spreadsheets support repeatable refresh. Retain its published occupation groups and regional grain. |
| [Care Sector Demand Map](https://www.health.gov.au/caresectordemandmap/about) | Annual modelled NDIS workforce requirements | Keep SA3 estimates separate from measured supply; acquisition is less suitable for bulk automation. |
| [ABS Jobs in Australia](https://www.abs.gov.au/statistics/labour/jobs/jobs-australia/latest-release) | Annual local labour-market context | Useful background, with considerable lag and broad categories. |
| [NDS Workforce Census](https://www.nds.org.au/insights/publications-and-reports/workforce-census-key-findings-report/) | Annual sector turnover and employment context | Report sample results, not population or local workforce estimates. |

Source dates, fields, geography, access and reuse notes are maintained in [`metadata/workforce_sources.json`](../metadata/workforce_sources.json). A stated refresh schedule is not a guarantee that a newer release has already appeared.

## Integration rules

- Separate **observed supply**, **recruitment activity** and **modelled requirements**. None directly measures spare capacity or capability.
- Start with allied-health headcount/FTE and recruitment trends as contextual information. Do not insert these into the current saturation pattern without a separate measurement design.
- Aggregate compatible LGA observations only after checking geography vintage, worker location, suppression and additivity. Do not divide SA3/SA4 totals between service areas using population shares and describe the result as observed workforce.
- Preserve actual source dates and cadence. Do not interpolate annual observations into apparent quarterly worker counts.
- Speech pathology is outside NHWDS. Support coordination is a role across occupations; SIL is a service model across occupations. They need reviewed mappings and, where appropriate, additional sources.
- Worker-screening clearances are not employed-worker counts. They can include volunteers or students, and remain valid for up to five years. See the [Commission definition](https://www.ndiscommission.gov.au/workforce/worker-screening).
- Old JSA ANZSCO occupation profiles will not receive further updates. The [profiles page](https://www.jobsandskills.gov.au/data/occupation-and-industry-profiles) describes the OSCA transition and the temporary interruption to detailed Labour Force publications. The ongoing IVI is a separate series.
- Confirm dataset-specific reuse terms before acquisition or republication. Public visibility does not establish a reusable bulk-data licence.

No universal, regularly refreshed public measure of fine-service NDIS workforce capacity at service-area level was verified in this review. Adding workforce context would broaden the atlas; it would not turn the existing activity measures into access, rights or capability measures.
