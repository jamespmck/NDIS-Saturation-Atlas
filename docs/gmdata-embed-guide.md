# gmdata.au embed guide

The **NDIS Plans and Provider Atlas** can be embedded in a website iframe. The map itself is rendered inline in the app document, so area links open a profile in that document rather than nesting another copy of the app inside the map.

## Query parameters

- `embed=true&app_embed=1` enables Streamlit embedding and hides the app hero/navigation chrome. Streamlit reserves `embed`; the app retains `app_embed=1` in profile links.
- `view=` selects `Atlas`, `Service Area Trends`, `Service Area Ranking`, `Saturation`, `Reproducibility`, or `Data`. Matching is case insensitive. Legacy `National`, `Overview`, `Service Areas` and `Projections` links resolve to Service Area Trends; `Supply signals` resolves to Saturation; `Data & method` resolves to Reproducibility.
- `device=` provides a layout hint: `monitor`, `tablet`, or `phone`. Width remains responsive.
- `orientation=` provides `landscape` or `portrait` as a layout hint.
- `service_area=` selects a service area, or `Australia` for national trends. Service Area Trends defaults to Australia when no area is selected.
- `quarter=` selects a published snapshot, such as `FY2025-26 Q4`.
- `support_type=` selects a detailed service such as `Speech therapy`, `Support coordination` or `Supported independent living (SIL)`, or `All supports`.
- `benchmark=` selects `Historical baseline`, `National mean`, `Remoteness mean`, `Other-area median` or `Previous quarter` in views that support them. Trends accepts only the same-quarter National mean, Remoteness mean and Other-area median, and defaults to National mean. Ranking and Saturation also default to National mean. Remoteness comparisons require validated classifications; the current retained mapping is quarantined and unavailable comparisons are stated explicitly.
- `horizon=` selects 1-8 future quarters in Trends, default 4. `metric=` selects a ranking metric, for example `mean_plan_utilisation`.

Encode spaces as `+` or `%20`. View and filter controls synchronise the shareable URL. Missing service-specific measures remain unavailable; a filter does not substitute broader class or whole-area data.

## Recommended iframe sizes

| Target | URL parameters | Recommended iframe size |
| --- | --- | --- |
| Atlas | `embed=true&app_embed=1&view=Atlas` | Start at `min-height: 1400px; width: 100%` |
| Phone Atlas | `embed=true&app_embed=1&view=Atlas&device=phone&orientation=portrait` | Allow vertical scrolling; test the actual host width |
| National trends | `embed=true&app_embed=1&view=Service+Area+Trends&service_area=Australia` | Start at `min-height: 1600px; width: 100%` |
| Selected service area | `embed=true&app_embed=1&view=Service+Area+Trends&service_area=South+Western+Sydney&quarter=FY2025-26+Q4` | Allow vertical scrolling |
| Service ranking | `embed=true&app_embed=1&view=Service+Area+Ranking` | Allow vertical scrolling for all areas |
| Reproducibility | `embed=true&app_embed=1&view=Reproducibility` | Allow vertical scrolling |

These heights are host layout starting points, not a guarantee that every section fits. Test desktop, tablet and phone containers. Do not hide overflow to force a fixed-height screenshot.

## Example iframe

```html
<iframe
  title="NDIS Plans and Provider Atlas"
  src="https://YOUR-STREAMLIT-HOST/?embed=true&app_embed=1&view=Atlas"
  style="width: 100%; min-height: 1400px; border: 0;"
  loading="lazy"
></iframe>
```

## Notes

- The national map and each city inset have their own SVG canvas. Insets cannot fall below a combined canvas boundary. The legend and city headings are responsive HTML text rather than text scaled with SVG coordinates.
- City inset panels wrap automatically as the map container narrows. Phone and tablet-portrait hints prefer two columns; very narrow containers use one. The map has no fixed 700 px minimum width.
- The map is a single-line HTML/SVG fragment in the main app document. Native keyboard-focusable links open area profiles and retain the selected snapshot and embedding/layout hints. There is no map iframe or JavaScript navigation fallback.
- The service-area dashboard accepts `service_area=` values matching the NDIS service-area names in the published data.
- Future-quarter estimates use pooled Ridge models on lagged changes where sufficient history exists, or labelled persistence otherwise. They are not official NDIA forecasts or validated measures of local supply adequacy. A single held-out quarter and comparison with persistence are displayed; no calibrated prediction interval is claimed.
- Exact-value tables and area selection provide alternatives to geographic selection. Full independent accessibility testing and disabled-user usability testing remain outstanding.
