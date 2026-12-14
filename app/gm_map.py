from __future__ import annotations

"""Custom SVG atlas renderer for NDIS service-area geographies.

The renderer separates dense metropolitan regions into insets so the national
view remains readable while still preserving clickable service-area polygons.
It is intentionally deterministic and dependency-light once the GeoDataFrame is
loaded, which makes the map easier to audit than a client-side tile workflow.
"""

import html
import math
import re
import textwrap
from pathlib import Path
from urllib.parse import quote, urlencode

import geopandas as gpd
import pandas as pd
import streamlit as st


from ndis_palette import (INK as GM_NAVY, MUTED as GM_MUTED, BORDER as CONTROL_BORDER,
                          CONTROL as CONTROL_BACKGROUND, LOW as LOW_COLOUR,
                          HIGH as HIGH_COLOUR, TINT, ACCENT)

GM_BORDER = "#C3CFDD"
GM_MISSING = "#CBD1D3"
MID_COLOUR = "#F7F7F7"
MAP_SIMPLIFY_TOLERANCE_M = 1000


RIGHT_INSETS = {
    "Brisbane": [
        "Brisbane",
        "Beenleigh",
        "Caboolture/Strathpine",
        "Robina",
    ],
    "Sydney": [
        "Sydney",
        "North Sydney",
        "South Eastern Sydney",
        "Western Sydney",
        "Central Coast",
    ],
    "Melbourne": [
        "Inner East Melbourne",
        "Outer East Melbourne",
        "North East Melbourne",
        "Western Melbourne",
        "Brimbank Melton",
        "Hume Moreland",
        "Southern Melbourne",
        "Bayside Peninsula",
    ],
}

LEFT_INSETS = {
    "Perth": [
        "North Metro",
        "Central North Metro",
        "Central South Metro",
        "South East Metro",
        "South Metro",
    ],
}

BOTTOM_INSETS = {
    "Adelaide": [
        "Eastern Adelaide",
        "Northern Adelaide",
        "Southern Adelaide",
        "Western Adelaide",
        "Adelaide Hills",
        "Barossa, Light and Lower North",
    ],
}


def _safe_float(value) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        value = float(value)
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    except Exception:
        return None


def _format_number(value, digits: int = 2) -> str:
    value = _safe_float(value)
    if value is None:
        return "no data"
    return f"{value:,.{digits}f}"


def _format_percent(value, digits: int = 1) -> str:
    value = _safe_float(value)
    if value is None:
        return "no data"
    return f"{value:,.{digits}f}%"


def _format_quarter(value) -> str:
    text = str(value).strip()
    match = re.match(r"^(\d{4})Q([1-4])$", text)

    if not match:
        return text

    year = int(match.group(1))
    quarter = int(match.group(2))
    fy_start, fy_end = (year - 1, year) if quarter in {1, 2} else (year, year + 1)
    fy_quarter = {1: 3, 2: 4, 3: 1, 4: 2}[quarter]
    month = {1: "Mar", 2: "Jun", 3: "Sep", 4: "Dec"}[quarter]
    return f"FY{fy_start}-{str(fy_end)[-2:]} Q{fy_quarter} ({month} {year})"


def _title_label(value) -> str:
    text = str(value).strip()

    if not text or text.lower() in {"nan", "none"}:
        return ""

    replacements = {
        "underfunded": "under-funded",
        "under funded": "under-funded",
        "undercovered": "under-covered",
        "under covered": "under-covered",
    }

    for source, target in replacements.items():
        text = re.sub(source, target, text, flags=re.IGNORECASE)

    words = []
    for word in text.split():
        if word.lower() == "and":
            words.append("and")
        else:
            words.append("-".join(part.capitalize() for part in word.split("-")))

    return " ".join(words)


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(v)))):02x}" for v in rgb)


def _lerp_colour(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    ar, ag, ab = _hex_to_rgb(a)
    br, bg, bb = _hex_to_rgb(b)

    return _rgb_to_hex(
        (
            ar + (br - ar) * t,
            ag + (bg - ag) * t,
            ab + (bb - ab) * t,
        )
    )


def _colour_for_score(value, domain: float) -> str:
    score = _safe_float(value)

    if score is None:
        return GM_MISSING

    if domain <= 0:
        domain = 1.0

    clipped = max(-domain, min(domain, score))

    if clipped < 0:
        return _lerp_colour(LOW_COLOUR, MID_COLOUR, (clipped + domain) / domain)

    if clipped > 0:
        return _lerp_colour(MID_COLOUR, HIGH_COLOUR, clipped / domain)

    return MID_COLOUR


def _metric_domain(values: pd.Series) -> float:
    numeric = pd.to_numeric(values, errors="coerce")
    numeric = numeric[numeric.notna()]
    numeric = numeric[~numeric.isin([float("inf"), float("-inf")])]

    if numeric.empty:
        return 1.0

    q = float(numeric.abs().quantile(0.96))

    if q <= 0 or math.isnan(q) or math.isinf(q):
        q = float(numeric.abs().max())

    if q <= 0 or math.isnan(q) or math.isinf(q):
        q = 1.0

    return q


def _padding_bounds(bounds, pad_ratio: float = 0.006):
    min_x, min_y, max_x, max_y = bounds
    width = max(max_x - min_x, 1)
    height = max(max_y - min_y, 1)

    return (
        min_x - (width * pad_ratio),
        min_y - (height * pad_ratio),
        max_x + (width * pad_ratio),
        max_y + (height * pad_ratio),
    )


def _drop_remote_tasman_sea_island_parts(geo: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if geo.empty:
        return geo

    original_crs = geo.crs
    working = geo.copy()

    if working.crs is None:
        working = working.set_crs(epsg=4326)

    lonlat = working.to_crs(epsg=4326).copy()
    exploded = lonlat.explode(index_parts=False).reset_index(drop=True)

    if exploded.empty:
        return working

    centroids = exploded.geometry.representative_point()
    exploded["_centroid_lon"] = centroids.x
    exploded["_part_area_km2"] = exploded.to_crs(epsg=3577).geometry.area / 1_000_000

    remote_tasman_small_part = (
        (exploded["_centroid_lon"] > 154.5)
        & (exploded["_part_area_km2"] < 10000)
    )

    cleaned = exploded.loc[~remote_tasman_small_part, ["map_key", "geometry"]].copy()

    if cleaned.empty:
        return working

    cleaned = gpd.GeoDataFrame(cleaned, geometry="geometry", crs="EPSG:4326")

    if original_crs is not None:
        cleaned = cleaned.to_crs(original_crs)

    return cleaned


@st.cache_data(show_spinner=False)
def _load_projected_geo(geo_path_text: str) -> gpd.GeoDataFrame:
    geo = gpd.read_file(geo_path_text)

    if geo.crs is None:
        geo = geo.set_crs(epsg=4326)

    if "map_key" not in geo.columns:
        if "ndis_service_area" in geo.columns:
            geo["map_key"] = geo["ndis_service_area"].astype(str)
        else:
            raise ValueError("GeoJSON has no map_key or ndis_service_area column.")

    geo = geo[["map_key", "geometry"]].copy()
    geo["map_key"] = geo["map_key"].astype(str)
    geo = _drop_remote_tasman_sea_island_parts(geo)
    geo = geo.dissolve(by="map_key", as_index=False)

    projected = geo.to_crs(epsg=3577)
    projected["geometry"] = projected.geometry.simplify(MAP_SIMPLIFY_TOLERANCE_M, preserve_topology=True)
    projected = projected.loc[projected.geometry.notna() & ~projected.geometry.is_empty].copy()

    return projected


def _project_geometry_to_path(geometry, bounds, map_x, map_y, map_w, map_h) -> str:
    min_x, min_y, max_x, max_y = bounds
    source_w = max(max_x - min_x, 1)
    source_h = max(max_y - min_y, 1)
    scale = min(map_w / source_w, map_h / source_h)

    rendered_w = source_w * scale
    rendered_h = source_h * scale
    offset_x = map_x + ((map_w - rendered_w) / 2)
    offset_y = map_y + ((map_h - rendered_h) / 2)

    def point_to_svg(x, y):
        sx = offset_x + ((x - min_x) * scale)
        sy = offset_y + ((max_y - y) * scale)
        return sx, sy

    def ring_to_path(coords):
        parts = []
        first = True

        for x, y in coords:
            sx, sy = point_to_svg(x, y)

            if first:
                parts.append(f"M {sx:.1f} {sy:.1f}")
                first = False
            else:
                parts.append(f"L {sx:.1f} {sy:.1f}")

        parts.append("Z")
        return " ".join(parts)

    def polygon_to_path(poly):
        pieces = [ring_to_path(poly.exterior.coords)]

        for interior in poly.interiors:
            pieces.append(ring_to_path(interior.coords))

        return " ".join(pieces)

    if geometry is None or geometry.is_empty:
        return ""

    if geometry.geom_type == "Polygon":
        return polygon_to_path(geometry)

    if geometry.geom_type == "MultiPolygon":
        return " ".join(
            polygon_to_path(poly)
            for poly in geometry.geoms
            if not poly.is_empty
        )

    if geometry.geom_type == "GeometryCollection":
        return " ".join(
            _project_geometry_to_path(part, bounds, map_x, map_y, map_w, map_h)
            for part in geometry.geoms
            if part.geom_type in {"Polygon", "MultiPolygon"}
        )

    return ""


def _query_for_service_area(
    service_area: str | None,
    metric: str | None = None,
    quarter: str | None = None,
    benchmark: str | None = None,
    query_hints: dict | None = None,
    atlas_benchmark: str | None = None,
) -> str:
    if service_area is None:
        return ""

    service_area_text = str(service_area).strip()

    if not service_area_text or service_area_text.lower() in {"nan", "none", "missing", "all", "other", "region_missing", "state_missing"}:
        return ""

    if atlas_benchmark:
        # The public map always describes all supports. Open the matching
        # comparison and save the current Atlas filters for the return tab.
        from ndis_workspace import _view_url
        from ndis_explorer import METRICS
        overrides = {
            'service_area': service_area_text,
            'support_type': 'All supports',
            'benchmark': atlas_benchmark,
            'trend_mode': 'Benchmark comparison',
            'measures': metric if metric in METRICS else ','.join(METRICS),
        }
        if pd.notna(quarter):
            overrides['quarter'] = str(quarter)
        if (query_hints or {}).get('embed'):
            overrides.update(embed='true', app_embed='1')
        return _view_url('Service Area Trends', **overrides).removeprefix('?')

    params = {
        "view": "Service Area Trends",
        "service_area": service_area_text,
    }
    if quarter and str(quarter).strip().lower() not in {"nan", "none"}:
        params["quarter"] = str(quarter)
    if benchmark and str(benchmark).strip().lower() not in {"nan", "none"}:
        benchmark_key = str(benchmark).strip().lower()
        benchmark_map = {
            "national mean": "National mean",
            "national median": "National median",
            "remoteness mean": "Remoteness mean",
            "remoteness median": "Remoteness median",
        }
        params["benchmark"] = benchmark_map.get(benchmark_key, str(benchmark))
    if metric:
        params["metric"] = str(metric)
    # Keep an embedded or compact host in the same presentation mode when a
    # geographic link opens a profile. Never copy unrelated query parameters.
    for key in ("embed", "app_embed", "device", "orientation", "_contexts"):
        value = (query_hints or {}).get(key)
        if value:
            params[key] = str(value)
    return urlencode(params)

def _legend_svg(metric_label: str, domain: float, x: int, y: int) -> str:
    steps = [
        (-1.00, "Lower"),
        (-0.50, "Lower"),
        (0.00, "At reference"),
        (0.50, "Higher"),
        (1.00, "Higher"),
    ]

    rect_h = 32
    start_y = y + 74

    parts = [
        f"<text x='{x}' y='{y}' class='legend-title'>Legend</text>",
        f"<text x='{x}' y='{y + 24}' class='legend-subtitle'>{html.escape(metric_label)}</text>",
        f"<text x='{x}' y='{y + 48}' class='legend-note'>Area minus reference; fixed scale. Neither side means adequate.</text>",
    ]

    for index, (score, label) in enumerate(steps):
        value = score * domain
        colour = _colour_for_score(value, domain)
        yy = start_y + (index * rect_h)

        parts.append(
            f"<rect x='{x}' y='{yy}' width='48' height='{rect_h}' fill='{colour}' stroke='{GM_NAVY}' stroke-width='0.45'></rect>"
        )

        if label:
            bound = '≤ ' if score == -1 else '≥ ' if score == 1 else ''
            parts.append(
                f"<text x='{x + 62}' y='{yy + 22}' class='legend-label'>{bound}{value:+,.1f} ({html.escape(label)})</text>"
            )

    no_data_y = start_y + (len(steps) * rect_h) + 18

    parts.append(
        f"<rect x='{x}' y='{no_data_y}' width='48' height='27' fill='{GM_MISSING}' stroke='{GM_NAVY}' stroke-width='0.45'></rect>"
    )
    parts.append(
        f"<text x='{x + 62}' y='{no_data_y + 20}' class='legend-label'>No data</text>"
    )

    return "\n".join(parts)


def _status_pattern_defs(prefix: str) -> str:
    """Use the same non-colour status encoding in map panels and legend samples."""
    return f'''<defs>
        <pattern id="{prefix}-missing" patternUnits="userSpaceOnUse" width="8" height="8">
            <rect width="8" height="8" fill="{GM_MISSING}" />
            <line x1="0" y1="8" x2="8" y2="0" stroke="#657984" stroke-width="1" />
        </pattern>
        <pattern id="{prefix}-excluded" patternUnits="userSpaceOnUse" width="8" height="8">
            <rect width="8" height="8" fill="#FFFFFF" />
            <line x1="0" y1="4" x2="8" y2="4" stroke="#657984" stroke-width="1" />
        </pattern>
    </defs>'''


def _status_swatch_uri(status: str) -> str:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18">'
           f'{_status_pattern_defs("atlas-swatch")}'
           f'<rect width="18" height="18" fill="url(#atlas-swatch-{status})" /></svg>')
    return 'data:image/svg+xml,' + quote(svg, safe='')


def _difference_unit(metric, benchmark):
    if metric == 'provider_change_pct' and benchmark != 'Remoteness mean':
        return '% change'
    return {'top10_payment_share_pct':'percentage points',
            'mean_plan_utilisation':'percentage points',
            'provider_change_pct':'percentage points',
            'mean_plan_funding':'AUD',
            'funded_plans_per_1000':'plans per 1,000 residents',
            'providers_per_1000_plans':'providers per 1,000 plans'}.get(metric,'')


def _path_elements_for_plot(
    plot,
    bounds,
    x,
    y,
    w,
    h,
    domain,
    metric,
    metric_label,
    stroke_width=1.05,
    query_hints=None,
    pattern_prefix=None,
    atlas_benchmark=None,
):
    elements = []

    for _, row in plot.iterrows():
        path = _project_geometry_to_path(row.geometry, bounds, x, y, w, h)

        if not path:
            continue

        fill = _colour_for_score(row.get("_map_score"), domain)

        service_area = row.get("ndis_service_area", row.get("map_key", ""))
        if service_area is None or str(service_area).strip().lower() in {"", "nan", "none"}:
            service_area = row.get("map_key", "")

        area_label = row.get("service_area_state_label", service_area)
        if area_label is None or str(area_label).strip().lower() in {"", "nan", "none"}:
            area_label = service_area

        remoteness = row.get("remoteness_category", "")
        opportunity = row.get("saturation_opportunity_segment", "")
        benchmark_basis = row.get("benchmark_basis_label", "")
        quarter_label = row.get("quarter_display", _format_quarter(row.get("quarter", "")))

        included = row.get('_atlas_in_selection', True)
        included = bool(included) if pd.notna(included) else False
        status = 'excluded' if not included else 'missing' if pd.isna(row.get('_map_score')) else 'observed'
        if pattern_prefix and status != 'observed':
            fill = f'url(#{pattern_prefix}-{status})'
        unit = _difference_unit(metric,atlas_benchmark)
        difference = _format_number(row.get('_map_score'))
        if difference != 'no data' and unit:
            difference += ' ' + unit
        observed = _format_number(row.get(metric))
        if observed != 'no data':
            if metric in {'mean_plan_utilisation','top10_payment_share_pct','provider_change_pct'}:
                observed += '%'
            elif metric == 'mean_plan_funding':
                observed = '$' + observed
        tooltip_lines = [
            str(area_label),
            f"Quarter: {quarter_label}",
            f"Benchmark: {_title_label(benchmark_basis)}",
            f"{metric_label}: {observed}",
            f"Area minus reference: {difference}",
        ]
        if not included:
            tooltip_lines = [str(area_label), 'Not included in this selection.']
        elif pd.isna(row.get(metric)):
            tooltip_lines.append('Status: Unavailable (not zero).')
        elif pd.isna(row.get('_map_score')):
            tooltip_lines.append('Status: Reported value, but no compatible reference for this comparison.')
        tooltip_lines = [
            line for line in tooltip_lines
            if not line.endswith(": ") and not line.endswith(": nan") and "None" not in line
        ]

        tooltip = html.escape("\n".join(tooltip_lines))
        query = _query_for_service_area(
            str(service_area),
            metric=metric,
            quarter=row.get("quarter"),
            benchmark=row.get("benchmark_basis_label"),
            query_hints=query_hints,
            atlas_benchmark=atlas_benchmark,
        ) if included else ''

        state_style = 'stroke-dasharray:4 2;' if not included else ''
        path_svg = (
            f"<path d='{path}' fill='{fill}' stroke='{GM_NAVY}' stroke-width='{stroke_width}' "
            f"vector-effect='non-scaling-stroke' pointer-events='all' role='img' aria-label='{tooltip}' data-map-status='{status}' "
            f"style='cursor:{'pointer' if query else 'default'};{state_style}'>"
            f"<title>{tooltip}</title>"
            f"</path>"
        )

        if query:
            href = f"/?{query}"
            href_escaped = html.escape(href, quote=True)
            elements.append(
                f'<a href="{href_escaped}" target="_self" data-service-area-link="1" tabindex="0" aria-label="{tooltip}">'
                f"{path_svg}"
                f"</a>"
            )
        else:
            elements.append(path_svg)

    return "\n".join(elements)

def _inset_svg(name, plot, service_areas, x, y, w, h, domain, metric, metric_label, pad_ratio=0.0):
    subset = plot.loc[plot["ndis_service_area"].astype(str).isin(service_areas)].copy()

    if subset.empty:
        return f"""
        <g>
            <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" class="inset-panel"></rect>
            <text x="{x + 16}" y="{y + 32}" class="inset-title">{html.escape(name)}</text>
            <text x="{x + 16}" y="{y + 58}" class="inset-note">No matching service-area geometry</text>
        </g>
        """

    bounds = _padding_bounds(tuple(subset.total_bounds), pad_ratio=pad_ratio)

    paths = _path_elements_for_plot(
        subset,
        bounds,
        x + 8,
        y + 38,
        w - 16,
        h - 46,
        domain,
        metric,
        metric_label,
        stroke_width=0.65,
    )

    return f"""
    <g>
        <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" class="inset-panel"></rect>
        <text x="{x + 16}" y="{y + 31}" class="inset-title">{html.escape(name)}</text>
        {paths}
    </g>
    """


def _select_options(options, selected, labels=None) -> str:
    labels = labels or {}
    return "".join(
        f'<option value="{html.escape(str(option), quote=True)}"'
        f'{" selected" if str(option) == str(selected) else ""}>{html.escape(str(labels.get(option, option)))}</option>'
        for option in options
    )


def atlas_filter_form_html(filter_options: dict, *, standalone: bool = False) -> str:
    """Return the compact Atlas filter form used beside the map legend."""
    mode = str(filter_options.get("display", "Map"))
    hints = {key: st.query_params[key] for key in ('_contexts', 'app_embed', 'device', 'orientation')
             if key in st.query_params}
    if st.context.is_embedded:
        hints.update(embed='true', app_embed='1')
    preserved = ''.join(f'<input type="hidden" name="{key}" value="{html.escape(str(value), quote=True)}" />'
                        for key, value in hints.items())
    style = """
        <style>
            .atlas-filter-stack{background:#FFFFFF;color:#071A38;padding:.75rem;border-radius:4px}
            .atlas-filter-stack{display:grid;gap:.45rem;margin:0 0 .9rem}
            .atlas-filter-stack fieldset{border:0;margin:0;padding:0;min-width:0}
            .atlas-filter-stack legend,.atlas-filter-stack .atlas-filter-label{display:block;margin:0 0 .2rem;color:#071A38;font-size:.9rem;font-weight:700}
            .atlas-filter-stack .atlas-filter-radios{display:flex;gap:.65rem;align-items:center}
            .atlas-filter-stack .atlas-filter-radios label{display:flex;align-items:center;gap:.3rem;margin:0;font-size:.875rem}
            .atlas-filter-stack .atlas-filter-field{display:block;margin:0}
            .atlas-filter-stack select{box-sizing:border-box;width:100%;min-width:0;padding:.55rem .5rem;border:1px solid #657984;border-radius:4px;background:#FFFFFF;color:#071A38;font:inherit}
            .atlas-filter-stack button{justify-self:start;padding:.65rem 1.35rem;border:0;border-radius:30px;background:#123965;color:#FFFFFF;font:inherit;min-height:44px;font-size:1rem;font-weight:700;cursor:pointer}
        </style>
    """ if standalone else ""
    form = f"""
        {style}
        <form class="atlas-filter-stack" action="/" method="get" target="_self" aria-label="Atlas filters">
            <input type="hidden" name="view" value="Atlas" />
            {preserved}
            <label class="atlas-filter-field"><span class="atlas-filter-label">Atlas display</span>
                <select name="display" aria-label="Atlas display">{_select_options(('Map','Table'),mode)}</select>
            </label>
            <label class="atlas-filter-field"><span class="atlas-filter-label">Measure</span>
                <select name="metric">{_select_options(filter_options.get("metrics", ()), filter_options.get("metric"), filter_options.get("metric_labels"))}</select>
            </label>
            <label class="atlas-filter-field"><span class="atlas-filter-label">Snapshot</span>
                <select name="quarter">{_select_options(filter_options.get("quarters", ()), filter_options.get("quarter"))}</select>
            </label>
            <label class="atlas-filter-field"><span class="atlas-filter-label">Benchmark</span>
                <select name="benchmark">{_select_options(filter_options.get("benchmarks", ()), filter_options.get("benchmark"))}</select>
            </label>
            <button type="submit">Apply filters</button>
        </form>
    """
    # Blank lines inside a Markdown HTML block can expose the form as code.
    return " ".join(line.strip() for line in form.splitlines() if line.strip())


def render_australia_svg_map(
    filtered: pd.DataFrame,
    geo_path: Path,
    metric: str,
    metric_label: str,
    metric_info: dict,
    height: int = 1080,
    device: str = "monitor",
    orientation: str = "landscape",
    show_description: bool = True,
    filter_options: dict | None = None,
) -> None:
    # The form normally lives in the map. Keep it available if the map cannot
    # be drawn so users can change the selection or switch to the table.
    def fallback_filters():
        if filter_options:
            st.markdown(atlas_filter_form_html(filter_options, standalone=True), unsafe_allow_html=True)

    if filtered is None or filtered.empty:
        fallback_filters()
        st.info("No data for selected filter.")
        return

    try:
        geo = _load_projected_geo(str(geo_path))
    except (ValueError, OSError) as exc:
        fallback_filters()
        st.warning(str(exc))
        return

    observations = filtered.copy()
    observations['_atlas_in_selection'] = True
    plot = geo.merge(observations, on="map_key", how="left", suffixes=("_boundary", ""))

    if "ndis_service_area" not in plot.columns:
        plot["ndis_service_area"] = plot["map_key"].astype(str)
    else:
        plot['ndis_service_area'] = plot.ndis_service_area.fillna(plot.map_key)

    if plot.empty:
        fallback_filters()
        st.warning("No matching geography rows for selected data.")
        return

    if "_map_score" not in plot.columns:
        plot["_map_score"] = pd.to_numeric(plot[metric], errors="coerce")

    plot["_map_score"] = pd.to_numeric(plot["_map_score"], errors="coerce")
    plot[metric] = pd.to_numeric(plot[metric], errors="coerce")

    joined = plot['_atlas_in_selection'].fillna(False).astype(bool)
    if not joined.any():
        fallback_filters()
        st.warning("No selected service-area keys matched the geographic boundaries.")
        with st.expander("Atlas join diagnostic", expanded=False):
            st.write("Example boundary map_key values:", geo["map_key"].dropna().astype(str).head(20).tolist())
            st.write("Example filtered data map_key values:", filtered["map_key"].dropna().astype(str).head(20).tolist() if "map_key" in filtered.columns else "No map_key column")
        return
    if not plot.loc[joined, metric].notna().any():
        fallback_filters()
        if metric == 'provider_change_pct':
            st.info('No prior-quarter provider comparison is available for this snapshot. Choose a later snapshot or another measure.')
        else:
            st.info(f'No reported {metric_label.lower()} values are available for this selection.')
        return
    if not plot.loc[joined, '_map_score'].notna().any():
        st.info('Reported values are available, but no comparable reference values are available for this selection. Grey does not mean zero.')

    fixed_domains = {'funded_plans_per_1000':20.0,'mean_plan_utilisation':20.0,'mean_plan_funding':100000.0,'payment_amount_per_funded_plan':60000.0}
    domain = float(metric_info.get('score_limit', fixed_domains.get(metric, _metric_domain(plot['_map_score']))))
    if not math.isfinite(domain) or domain <= 0:
        raise ValueError('Map score_limit must be a positive finite value')
    plot["_fill_colour"] = plot["_map_score"].map(lambda value: _colour_for_score(value, domain))

    compact_layout = device == "phone" or (device == "tablet" and orientation == "portrait")
    query_hints = {key: st.query_params.get(key) for key in ("app_embed", "device", "orientation", "_contexts")}
    if st.context.is_embedded:
        query_hints['embed'] = 'true'
        query_hints['app_embed'] = '1'
    width = 1220
    national_h = max(760, min(int(height), 1080))

    national_excluded = set()
    for areas in (*RIGHT_INSETS.values(), *LEFT_INSETS.values(), *BOTTOM_INSETS.values()):
        national_excluded.update(areas)
    national_plot = plot.loc[~plot["ndis_service_area"].astype(str).isin(national_excluded)].copy()
    if national_plot.empty:
        national_plot = plot.copy()
    bounds = _padding_bounds(tuple(national_plot.total_bounds), pad_ratio=0.010)
    national_paths = _path_elements_for_plot(
        national_plot, bounds, 16, 16, width - 32, national_h - 32,
        domain, metric, metric_label, stroke_width=0.65, query_hints=query_hints,
        pattern_prefix='atlas-national',
        atlas_benchmark=(filter_options or {}).get('benchmark'),
    )
    description = html.escape(metric_info.get("definition", ""))
    description_markup = f'<p class="atlas-description">{description}</p>' if show_description and description else ''
    filter_markup = atlas_filter_form_html(filter_options) if filter_options else ''
    selection = ' · '.join(str(value) for value in (
        metric_label, (filter_options or {}).get('quarter'), (filter_options or {}).get('benchmark')
    ) if value)
    national_svg = f"""
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {national_h}"
             preserveAspectRatio="xMidYMin meet" class="atlas-svg atlas-national-svg"
             role="group" aria-labelledby="atlas-national-title atlas-national-description">
            <title id="atlas-national-title">Australian service areas</title>
            <desc id="atlas-national-description">Plum is lower and blue higher than the selected reference, not a judgement of adequacy. Diagonal hatching means unavailable or no compatible reference. Horizontal hatching means not included in this selection. Links open service-area trends. Choose Table above the map for exact values.</desc>
            {_status_pattern_defs('atlas-national')}
            <rect x="0" y="0" width="{width}" height="{national_h}" rx="14" class="canvas"></rect>
            <g class="national-map">{national_paths}</g>
        </svg>
    """

    # Each inset has its own canvas and clipping-safe projection. HTML headings
    # and legend labels retain readable font sizes as the layout changes.
    inset_parts = []
    for name, areas in [*LEFT_INSETS.items(), *BOTTOM_INSETS.items(), *RIGHT_INSETS.items()]:
        subset = plot.loc[plot["ndis_service_area"].astype(str).isin(areas)].copy()
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        paths = ""
        if not subset.empty:
            inset_bounds = _padding_bounds(tuple(subset.total_bounds), pad_ratio=0.015)
            paths = _path_elements_for_plot(
                subset, inset_bounds, 8, 8, 414, 284,
                domain, metric, metric_label, stroke_width=0.65, query_hints=query_hints,
                pattern_prefix=f'atlas-inset-{slug}',
                atlas_benchmark=(filter_options or {}).get('benchmark'),
            )
        empty_note = '<p class="atlas-empty-note">No matching service-area geometry</p>' if subset.empty else ''
        inset_parts.append(f"""
            <section class="atlas-inset atlas-inset--{slug}" aria-labelledby="atlas-inset-heading-{slug}">
                <h4 id="atlas-inset-heading-{slug}">{html.escape(name)}</h4>
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 430 300"
                     preserveAspectRatio="xMidYMid meet" class="atlas-svg atlas-inset-svg"
                     role="group" aria-labelledby="atlas-inset-title-{slug}">
                    <title id="atlas-inset-title-{slug}">{html.escape(name)} service areas</title>
                    {_status_pattern_defs(f'atlas-inset-{slug}')}
                    {paths}
                </svg>
                {empty_note}
            </section>
        """)

    unit = _difference_unit(metric,(filter_options or {}).get('benchmark'))
    scale_label = f'Area minus reference ({unit})' if unit else 'Area minus reference'
    legend_items = []
    for score, label in [(-1, "Lower"), (-0.5, "Lower"), (0, "At reference"), (0.5, "Higher"), (1, "Higher")]:
        value = score * domain
        bound = '\u2264 ' if score == -1 else '\u2265 ' if score == 1 else ''
        legend_items.append(
            f'<li><span class="atlas-swatch" aria-hidden="true" style="background:{_colour_for_score(value, domain)}"></span>'
            f'<span>{bound}{value:+,.1f} ({label})</span></li>'
        )
    legend_items.append('<li><span class="atlas-swatch atlas-swatch--missing" aria-hidden="true"></span><span>Unavailable or no compatible reference</span></li>')
    if (~joined).any():
        legend_items.append('<li><span class="atlas-swatch atlas-swatch--not-selected" aria-hidden="true"></span><span>Not included in this selection</span></li>')
    layout_class = ' atlas-frame--compact' if compact_layout else ''
    html_doc = f"""
        <style>
            .atlas-frame {{width:100%;max-width:100%;min-width:0;container-type:inline-size;font-family:'Segoe UI',system-ui,sans-serif}}
            .atlas-frame .atlas-title {{margin:0 0 .35rem;font-size:clamp(25px,2.25vw,35px);letter-spacing:-.03em;font-weight:600;line-height:1.2;color:{GM_NAVY}}}
            .atlas-frame .atlas-description {{margin:0 0 .75rem;color:{GM_MUTED};font-size:.875rem;line-height:1.45}}
            .atlas-frame .atlas-stage {{display:grid;grid-template-columns:minmax(215px,240px) minmax(0,1fr);grid-template-areas:"legend national" "insets insets";align-items:start;gap:.75rem;padding:.75rem;border:1px solid {GM_BORDER};border-radius:0;background:#FFFFFF;color:{GM_NAVY}}}
            .atlas-frame .atlas-legend {{grid-area:legend;min-width:0;padding:1rem;margin:0;background:{TINT};border-radius:4px}}
            .atlas-frame .atlas-map-controls>summary {{display:list-item;cursor:pointer;font-weight:700;padding:.45rem 0}}
            .atlas-frame .atlas-map-controls[open]>summary {{display:none}}
            .atlas-frame .atlas-map-skip {{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}
            .atlas-frame .atlas-map-skip:focus {{position:static;display:inline-block;width:auto;height:auto;clip-path:none;background:white;padding:.5rem}}
            .atlas-frame .atlas-selection {{display:none}}
            .atlas-frame .atlas-filter-stack {{display:grid;gap:.45rem;margin:0 0 .9rem}}
            .atlas-frame .atlas-filter-stack fieldset {{border:0;margin:0;padding:0;min-width:0}}
            .atlas-frame .atlas-filter-stack legend,.atlas-frame .atlas-filter-stack .atlas-filter-label {{display:block;margin:0 0 .2rem;color:{GM_NAVY};font-size:.9rem;font-weight:700}}
            .atlas-frame .atlas-filter-stack .atlas-filter-radios {{display:flex;gap:.65rem;align-items:center}}
            .atlas-frame .atlas-filter-stack .atlas-filter-radios label {{display:flex;align-items:center;gap:.3rem;margin:0;font-size:.875rem}}
            .atlas-frame .atlas-filter-stack .atlas-filter-field {{display:block;margin:0}}
            .atlas-frame .atlas-filter-stack select {{box-sizing:border-box;width:100%;min-width:0;padding:.55rem .5rem;border:1px solid {CONTROL_BORDER};border-radius:4px;background:{CONTROL_BACKGROUND};color:{GM_NAVY};font:inherit}}
            .atlas-frame .atlas-filter-stack button {{justify-self:start;padding:.65rem 1.35rem;border:0;border-radius:30px;background:{ACCENT};color:#FFFFFF;font:inherit;min-height:44px;font-size:1rem;font-weight:700;cursor:pointer}}
            .atlas-frame .atlas-filter-stack button:hover {{background:{GM_NAVY}}}
            .atlas-frame .atlas-legend p {{margin:0 0 .35rem;font-size:.875rem;line-height:1.45;color:{GM_NAVY}}}
            .atlas-frame .atlas-legend ul {{display:flex;flex-direction:column;gap:.55rem;list-style:none;padding:0;margin:.75rem 0 0}}
            .atlas-frame .atlas-legend li {{display:flex;align-items:center;gap:.45rem;font-size:.875rem;line-height:1.4;margin:0;color:{GM_NAVY}}}
            .atlas-frame .atlas-swatch {{display:inline-block;width:18px;height:18px;flex:0 0 18px;border:1px solid {GM_NAVY}}}
            .atlas-frame .atlas-swatch--missing {{background-image:url('{_status_swatch_uri('missing')}')}}
            .atlas-frame .atlas-swatch--not-selected {{background-image:url('{_status_swatch_uri('excluded')}')}}
            .atlas-frame .atlas-svg {{width:100%;max-width:100%;min-width:0;height:auto;display:block}}
            .atlas-frame .atlas-national-svg {{grid-area:national}}
            .atlas-frame .canvas {{fill:#FFFFFF;stroke:none}}
            .atlas-frame .atlas-insets {{grid-area:insets;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:.65rem}}
            .atlas-frame .atlas-inset {{box-sizing:border-box;min-width:0;width:100%;border:1px solid {GM_BORDER};border-radius:4px;background:#FFFFFF;padding:.25rem .25rem .35rem}}
            .atlas-frame .atlas-inset h4 {{margin:0 0 .15rem;padding:0;letter-spacing:normal;color:{GM_NAVY};font-size:.9rem;line-height:1.3}}
            .atlas-frame .atlas-empty-note {{font-size:.8rem;color:{GM_MUTED};margin:.25rem 0}}
            .atlas-frame--compact .atlas-stage {{grid-template-columns:minmax(0,1fr);grid-template-areas:"legend" "national" "insets"}}
            .atlas-frame--compact .atlas-insets {{grid-template-columns:repeat(2,minmax(0,1fr))}}
            @container (max-width:960px) {{.atlas-frame .atlas-insets {{grid-template-columns:repeat(3,minmax(0,1fr))}}}}
            @container (max-width:700px) {{.atlas-frame .atlas-stage {{grid-template-columns:minmax(0,1fr);grid-template-areas:"legend" "national" "insets"}} .atlas-frame .atlas-filter-stack {{grid-template-columns:repeat(2,minmax(0,1fr))}} .atlas-frame .atlas-legend ul {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.35rem .65rem}} .atlas-frame .atlas-insets {{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
            @container (max-width:360px) {{.atlas-frame .atlas-insets {{grid-template-columns:minmax(0,1fr)}}}}
            @container (max-width:700px) {{.atlas-frame .atlas-map-controls[open]>summary,.atlas-frame .atlas-map-controls>summary {{display:list-item;min-height:24px}} .atlas-frame .atlas-selection {{display:block}}}}
            @container (max-width:480px) {{.atlas-frame .atlas-filter-stack,.atlas-frame .atlas-legend ul {{grid-template-columns:minmax(0,1fr)}}}}
            .atlas-frame path {{cursor:pointer;transition:stroke-width 120ms ease}}
            .atlas-frame a:hover path {{stroke-width:3.2;stroke:#000000}}
            .atlas-frame a:focus-visible path {{stroke:#000000;stroke-width:4;stroke-dasharray:6 3;opacity:1}}
            .atlas-frame a:focus-visible {{outline:3px solid #000000}}
        </style>
        <div class="atlas-frame{layout_class}">
            <h3 class="atlas-title">Australian service areas</h3>
            {description_markup}
            <div class="atlas-stage">
                <div class="atlas-legend" role="group" aria-label="Map legend">
                    <p class="atlas-selection">{html.escape(selection)}</p>
                    <details class="atlas-map-controls" open="open"><summary>Filters and legend</summary>
                    {filter_markup}
                    <p><strong>{html.escape(metric_label)}</strong></p>
                    <p>{scale_label} on a fixed scale. Neither side indicates adequacy.</p>
                    <ul>{''.join(legend_items)}</ul>
                    </details>
                    <a class="atlas-map-skip" href="#atlas-map-end" target="_self">Skip service-area links</a>
                </div>
                {national_svg}
                <div class="atlas-insets">{''.join(inset_parts)}</div>
            </div>
            <div id="atlas-map-end" tabindex="-1"></div>
        </div>
    """
    # A single HTML block is essential: multiline SVG tags otherwise become
    # Markdown text. Native links remain in the main app document.
    html_doc = " ".join(line.strip() for line in html_doc.splitlines() if line.strip())
    st.markdown(html_doc, unsafe_allow_html=True)
