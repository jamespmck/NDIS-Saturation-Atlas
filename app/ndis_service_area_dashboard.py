from __future__ import annotations

# The deployment entry point remains stable while the rebuilt application lives
# in a smaller, independently testable module.  st.stop() prevents the retained
# legacy implementation below from executing.
from ndis_atlas_app import main as _run_modern_app

_run_modern_app()

import streamlit as _streamlit

_streamlit.stop()

from pathlib import Path
import html
import json
import re
from urllib.parse import urlencode

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from gm_app_utils import (
    GM_AMBER,
    GM_GREEN,
    GM_NAVY,
    GM_RED,
    GM_SKY,
    benchmark_context_label,
    category_context_label,
    fmt,
    fmt_pct,
    gm_chart,
    metric_axis_title as app_metric_axis_title,
    remoteness_context_label,
    safe_float,
    selected_metric_interpretation as app_selected_metric_interpretation,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_DIR = PROJECT_ROOT / "data" / "published"

MASTER_PATH = PUBLISHED_DIR / "master_ndis_service_area_quarter_all_available_scoped.csv"
SERVICE_TYPE_PATH = PUBLISHED_DIR / "master_ndis_service_area_quarter_service_type_custom.csv"
ATLAS_SOURCE_PATH = PROJECT_ROOT / "outputs" / "tableau_starter" / "atlas_map_source.csv"

MIN_QUARTER = "FY2023-24 Q4"
DEFAULT_BENCHMARK_QUARTER = "FY2023-24 Q4"
FORECAST_HORIZON = 8
OFFICIAL_NDIS_REPORTS_URL = "https://www.ndis.gov.au/publications/quarterly-reports"
OFFICIAL_NDIS_SUPPLEMENTS_URL = "https://dataresearch.ndis.gov.au/reports-and-analyses/quarterly-report-supplements"
EXPECTED_SERVICE_AREA_COUNT = 81
HALF_PANEL_CHART_WIDTH = 560
RANKED_CHART_WIDTH = 760
WIDE_CHART_WIDTH = 980
RESPONSIVE_CHART_WIDTH = "container"
INVALID_SERVICE_AREAS = {"ALL", "Other", "Missing", "Region_Missing", "nan", "None", ""}

PLAN_COL = "service_area_funded_plans_per_1000_population_2025_erp"
UTIL_COL = "service_area_mean_plan_utilisation"
PLAN_COUNT_COL = "funded_plans_count"
POP_COL = "population_2025_erp"
PROVIDER_COUNT_COL = "active_provider_count_quarter"
PROVIDER_SAT_COL = "funded_plans_per_active_provider_quarter"
PARTICIPANT_COUNT_COL = "participant_count"
PARTICIPANTS_PER_1000_COL = "participants_per_1000"
FUNDING_COL = "service_area_mean_plan_funding"
PAYMENT_AMOUNT_COL = "service_area_payment_amount"
PAYMENTS_PER_PLAN_COL = "payment_amount_per_funded_plan"
COMMITTED_SUPPORTS_COL = "committed_supports"
UNSPENT_FUNDING_COL = "unspent_committed_funding"
FUNDING_CONVERSION_COL = "funding_conversion_rate"
PAYMENT_GROWTH_COL = "payment_growth_rate"
PARTICIPANT_GROWTH_COL = "participant_growth_rate"
FUNDED_PLAN_GROWTH_COL = "funded_plan_growth_rate"
DEMAND_SCORE_COL = "classification_demand_score"
CAPACITY_SCORE_COL = "classification_capacity_score"
PERFORMANCE_SCORE_COL = "classification_performance_score"
PURCHASING_SCORE_COL = "classification_purchasing_score"
DENSITY_COL = "community_population_density_per_sqkm"
FORECAST_FLAG_COL = "is_forecast"
FORECAST_METHOD_COL = "forecast_method"

PLAN_GAP_COL = "funded_plans_per_1000_gap_from_national"
UTIL_GAP_COL = "mean_plan_utilisation_gap_from_national"
PROVIDER_GAP_COL = "provider_saturation_gap_from_national"
FUNDING_GAP_COL = "mean_plan_funding_gap_from_benchmark"
PAYMENTS_PER_PLAN_GAP_COL = "payment_amount_per_funded_plan_gap_from_benchmark"

PLAN_BENCHMARK_COL = "plans_per_1000_benchmark_value"
UTIL_BENCHMARK_COL = "mean_utilisation_benchmark_value"
PROVIDER_BENCHMARK_COL = "provider_saturation_benchmark_value"
FUNDING_BENCHMARK_COL = "mean_plan_funding_benchmark_value"
PAYMENTS_PER_PLAN_BENCHMARK_COL = "payment_amount_per_funded_plan_benchmark_value"

SDAC_PER_1000 = 214.0

REMOTENESS_ORDER = [
    "Major Cities of Australia",
    "Inner Regional Australia",
    "Outer Regional Australia",
    "Remote Australia",
    "Very Remote Australia",
    "Unknown",
]

SERVICE_TYPE_ORDER = [
    "Capital",
    "Community Participation Care",
    "Early Childhood Supports",
    "Group Centre Care",
    "High Needs Personal Care",
    "Other Capacity Building",
    "Other Core",
    "Personal Care",
    "Plan Management",
    "Shared Accommodation Supports",
    "Support Coordination",
    "Therapy",
]

METRICS = {
    PLAN_GAP_COL: {
        "label": "Plan coverage gap",
        "short": "Plan coverage gap",
        "definition": "Observed funded plans per 1,000 population minus benchmark funded plans per 1,000 population.",
    },
    UTIL_GAP_COL: {
        "label": "Utilisation gap",
        "short": "Utilisation gap",
        "definition": "Observed mean plan utilisation minus benchmark mean plan utilisation.",
    },
    PROVIDER_GAP_COL: {
        "label": "Provider saturation gap",
        "short": "Provider saturation gap",
        "definition": "Observed funded plans per active provider minus benchmark funded plans per active provider.",
    },
    FUNDING_GAP_COL: {
        "label": "Plan funding gap",
        "short": "Plan funding gap",
        "definition": "Observed mean plan funding relative to benchmark mean plan funding, expressed as a percentage.",
    },
    PAYMENTS_PER_PLAN_GAP_COL: {
        "label": "Per-plan payment gap",
        "short": "Per-plan payment gap",
        "definition": "Observed payments per funded plan minus benchmark payments per funded plan.",
    },
    "plans_per_1000_change_from_baseline": {
        "label": "Plan coverage change",
        "short": "Plan coverage change",
        "definition": "Selected quarter funded plans per 1,000 population minus reference quarter funded plans per 1,000 population.",
    },
    "mean_plan_utilisation_change_from_baseline": {
        "label": "Utilisation change",
        "short": "Utilisation change",
        "definition": "Selected quarter mean plan utilisation minus reference quarter mean plan utilisation.",
    },
    "provider_saturation_change_from_baseline": {
        "label": "Provider saturation change",
        "short": "Provider saturation change",
        "definition": "Selected quarter funded plans per active provider minus reference quarter funded plans per active provider.",
    },
    "mean_plan_funding_change_from_baseline": {
        "label": "Plan funding change",
        "short": "Plan funding change",
        "definition": "Selected quarter mean plan funding minus reference quarter mean plan funding.",
    },
    "payment_amount_per_funded_plan_change_from_baseline": {
        "label": "Per-plan payment change",
        "short": "Per-plan payment change",
        "definition": "Selected quarter payments per funded plan minus reference quarter payments per funded plan.",
    },
}


st.set_page_config(
    page_title="Good Measure | NDIS Market Saturation Atlas",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def quarter_key(value: object) -> tuple[int, int]:
    """Return calendar-year ordering for calendar or financial-year quarter labels."""

    text = str(value).strip()
    calendar_match = re.match(r"^(\d{4})Q([1-4])$", text)
    if calendar_match:
        return (int(calendar_match.group(1)), int(calendar_match.group(2)))

    fy_match = re.match(r"^(?:FY)?(\d{4})-(?:\d{2}|\d{4})\s+Q([1-4])(?:\s*\([^)]+\))?$", text, flags=re.IGNORECASE)
    if fy_match:
        fy_start = int(fy_match.group(1))
        fy_quarter = int(fy_match.group(2))
        calendar_year = fy_start if fy_quarter in {1, 2} else fy_start + 1
        calendar_quarter = {1: 3, 2: 4, 3: 1, 4: 2}[fy_quarter]
        return (calendar_year, calendar_quarter)

    return (9999, 9)


QUARTER_END_MONTH = {
    1: "Mar",
    2: "Jun",
    3: "Sep",
    4: "Dec",
}

CALENDAR_TO_FY_QUARTER = {
    1: 3,
    2: 4,
    3: 1,
    4: 2,
}


def financial_year_for_calendar_quarter(year: int, quarter: int) -> tuple[int, int]:
    if quarter in {1, 2}:
        return year - 1, year
    return year, year + 1


def quarter_display_label(value: object, compact: bool = False) -> str:
    year, quarter = quarter_key(value)
    if year == 9999:
        return str(value)

    fy_start, fy_end = financial_year_for_calendar_quarter(year, quarter)
    fy_quarter = CALENDAR_TO_FY_QUARTER[quarter]
    fy_label = f"FY{fy_start}-{str(fy_end)[-2:]} Q{fy_quarter}"
    ending = f"{QUARTER_END_MONTH[quarter]} {year}"

    if compact:
        return f"{fy_label} ({ending})"
    return f"{fy_label} | quarter ending {ending}"


def quarter_data_label(value: object) -> str:
    year, quarter = quarter_key(value)
    if year == 9999:
        return str(value)

    fy_start, fy_end = financial_year_for_calendar_quarter(year, quarter)
    fy_quarter = CALENDAR_TO_FY_QUARTER[quarter]
    return f"FY{fy_start}-{str(fy_end)[-2:]} Q{fy_quarter}"


def quarter_axis_label(value: object) -> str:
    year, quarter = quarter_key(value)
    if year == 9999:
        return str(value)

    fy_start, fy_end = financial_year_for_calendar_quarter(year, quarter)
    fy_quarter = CALENDAR_TO_FY_QUARTER[quarter]
    return f"FY{str(fy_start)[-2:]}-{str(fy_end)[-2:]} Q{fy_quarter}"


def quarter_axis_order(quarters: list[str]) -> list[str]:
    return [quarter_axis_label(quarter) for quarter in quarters]


def quarter_end_timestamp(value: object) -> pd.Timestamp | pd.NaT:
    year, quarter = quarter_key(value)
    if year == 9999:
        return pd.NaT

    month = {1: 3, 2: 6, 3: 9, 4: 12}[quarter]
    return pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(0)


def add_quarter_display(data: pd.DataFrame, compact: bool = True) -> pd.DataFrame:
    out = data.copy()
    out["quarter_display"] = out["quarter"].map(lambda value: quarter_display_label(value, compact=compact))
    out["quarter_axis"] = out["quarter"].map(quarter_axis_label)
    return out


def file_fingerprint(path: Path) -> str:
    if not path.exists():
        return f"{path.name}:missing"
    stat = path.stat()
    return f"{path.name}:{stat.st_mtime_ns}:{stat.st_size}"


def source_fingerprint() -> str:
    return "|".join(
        [
            file_fingerprint(MASTER_PATH),
            file_fingerprint(SERVICE_TYPE_PATH),
            file_fingerprint(ATLAS_SOURCE_PATH),
        ]
    )


def in_scope(value: object) -> bool:
    return quarter_key(value) >= quarter_key(MIN_QUARTER)


def num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)


def weighted_mean(values: pd.Series, weights: pd.Series | None = None) -> float:
    values = num(values)

    if weights is None:
        return float(values.mean()) if values.notna().any() else np.nan

    weights = num(weights)
    mask = values.notna() & weights.notna() & (weights > 0)

    if not mask.any():
        return float(values.mean()) if values.notna().any() else np.nan

    return float(np.average(values[mask], weights=weights[mask]))


def provider_saturation_ratio(group: pd.DataFrame) -> float:
    plans = num(group.get(PLAN_COUNT_COL, pd.Series(dtype=float))).sum()
    providers = num(group.get(PROVIDER_COUNT_COL, pd.Series(dtype=float))).sum()
    return float(plans / providers) if providers > 0 else np.nan


def payments_per_plan_ratio(group: pd.DataFrame) -> float:
    payments = num(group.get(PAYMENT_AMOUNT_COL, pd.Series(dtype=float))).sum()
    plans = num(group.get(PLAN_COUNT_COL, pd.Series(dtype=float))).sum()
    return float(payments / plans) if plans > 0 else np.nan


def relative_gap_percent(observed: pd.Series | float, benchmark: pd.Series | float) -> pd.Series:
    observed_values = num(observed)
    benchmark_values = num(benchmark)
    return pd.Series(
        np.where(
            benchmark_values.abs() > 0,
            (observed_values - benchmark_values) / benchmark_values * 100,
            np.nan,
        ),
        index=observed_values.index,
    )


def metric_axis_title(metric: str) -> str:
    if metric in {PROVIDER_GAP_COL, "provider_saturation_change_from_baseline"}:
        return f"{METRICS[metric]['label']} (funded plans per active provider)"
    if metric == FUNDING_GAP_COL:
        return f"{METRICS[metric]['label']} (%)"
    if metric in {PAYMENTS_PER_PLAN_GAP_COL, "mean_plan_funding_change_from_baseline", "payment_amount_per_funded_plan_change_from_baseline"}:
        return f"{METRICS[metric]['label']} ($ per funded plan)"
    return app_metric_axis_title(metric, METRICS, PLAN_GAP_COL, UTIL_GAP_COL)


def selected_metric_interpretation(metric: str, value: object) -> str:
    if metric in {PROVIDER_GAP_COL, FUNDING_GAP_COL, PAYMENTS_PER_PLAN_GAP_COL}:
        value = safe_float(value)
        if value is None:
            return "Insufficient data"
        if abs(value) < 0.005:
            return "Near benchmark"
        return "Above selected benchmark" if value > 0 else "Below selected benchmark"
    return app_selected_metric_interpretation(metric, value, PLAN_GAP_COL, UTIL_GAP_COL)


def fmt_money(value: object, digits: int = 0) -> str:
    value = safe_float(value)
    if value is None:
        return "n/a"
    return f"${value:,.{digits}f}"


def fmt_percent(value: object, digits: int = 1) -> str:
    value = safe_float(value)
    if value is None:
        return "n/a"
    return f"{value:,.{digits}f}%"


def metric_format(metric: str) -> str:
    if metric == FUNDING_GAP_COL:
        return ".1f"
    if metric in {PAYMENTS_PER_PLAN_GAP_COL, "mean_plan_funding_change_from_baseline", "payment_amount_per_funded_plan_change_from_baseline"}:
        return "$,.0f"
    return ".2f"


def metric_value_text(metric: str, value: object) -> str:
    if metric == FUNDING_GAP_COL:
        return fmt_percent(value)
    if metric in {PAYMENTS_PER_PLAN_GAP_COL, "mean_plan_funding_change_from_baseline", "payment_amount_per_funded_plan_change_from_baseline"}:
        return fmt_money(value)
    return fmt(value)


def fmt_sum(series: pd.Series, digits: int = 0) -> str:
    values = num(series)
    if not values.notna().any():
        return "n/a"
    return fmt(values.sum(), digits=digits)


def fmt_money_sum(series: pd.Series, digits: int = 0) -> str:
    values = num(series)
    if not values.notna().any():
        return "n/a"
    return fmt_money(values.sum(), digits=digits)


def latest_actual_quarter_label(master: pd.DataFrame) -> str:
    quarters = master["quarter"].dropna().astype(str).unique().tolist()
    return sorted(quarters, key=quarter_key)[-1] if quarters else ""


def data_coverage_notes(master: pd.DataFrame, current: pd.DataFrame | None = None) -> list[str]:
    if master.empty:
        return ["The local published extract is empty."]

    latest_quarter = latest_actual_quarter_label(master)
    latest = master.loc[master["quarter"].astype(str).eq(str(latest_quarter))].copy()
    notes: list[str] = []

    if latest_quarter:
        notes.append(f"Latest local actual quarter: {quarter_display_label(latest_quarter, compact=True)}.")

    latest_area_count = latest["ndis_service_area"].dropna().astype(str).nunique() if "ndis_service_area" in latest.columns else 0
    if latest_area_count != EXPECTED_SERVICE_AREA_COUNT:
        notes.append(
            f"Latest local extract contains {latest_area_count} service areas; project target coverage is {EXPECTED_SERVICE_AREA_COUNT}. "
            "Treat national rankings as local-extract coverage until the missing area is reconciled."
        )

    if PLAN_COL in latest.columns and not latest.empty:
        missing_plan = latest.loc[num(latest[PLAN_COL]).isna(), "service_area_state_label" if "service_area_state_label" in latest.columns else "ndis_service_area"]
        missing_names = [str(value) for value in missing_plan.dropna().unique().tolist()]
        if missing_names:
            shown = ", ".join(missing_names[:4])
            suffix = " and others" if len(missing_names) > 4 else ""
            notes.append(f"Latest-quarter plan coverage is missing for {shown}{suffix}.")

    if PARTICIPANT_COUNT_COL in latest.columns:
        populated = int(num(latest[PARTICIPANT_COUNT_COL]).notna().sum())
        total = int(len(latest))
        if populated == 0 and total:
            notes.append(
                "Participant counts are not populated for the latest local quarter; participant views use earlier available history only."
            )
        elif total and populated < total:
            notes.append(f"Participant counts are populated for {populated:,} of {total:,} latest-quarter service-area rows.")

    target = current if current is not None and not current.empty else latest
    for label, column in [
        ("plan coverage", PLAN_COL),
        ("utilisation", UTIL_COL),
        ("active-provider saturation", PROVIDER_SAT_COL),
        ("mean funding", FUNDING_COL),
        ("payments", PAYMENT_AMOUNT_COL),
    ]:
        if column not in target.columns or target.empty:
            continue
        populated = int(num(target[column]).notna().sum())
        total = int(len(target))
        if populated < total:
            notes.append(f"{label.capitalize()} is populated for {populated:,} of {total:,} rows in the current view.")

    return notes


def render_data_coverage_notes(notes: list[str]) -> None:
    if not notes:
        return
    items = "<br>".join(html.escape(note) for note in notes)
    st.markdown(
        f'<div class="gm-data-note"><strong>Data coverage:</strong><br>{items}</div>',
        unsafe_allow_html=True,
    )


def render_source_status(latest_quarter: str) -> None:
    latest_label = quarter_display_label(latest_quarter, compact=True) if latest_quarter else "not available"
    st.markdown(
        f"""
        <div class="gm-data-note">
            <strong>Source status:</strong><br>
            Local dashboard extract latest actual quarter: {html.escape(latest_label)}.<br>
            Official NDIS release pages: <a href="{OFFICIAL_NDIS_REPORTS_URL}" target="_blank">Quarterly Reports</a>
            and <a href="{OFFICIAL_NDIS_SUPPLEMENTS_URL}" target="_blank">Quarterly Report Supplements</a>.<br>
            Current local files are transformed project extracts. Treat the app as a reproducible analytical prototype until raw official workbook ingestion is fully automated.
        </div>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data(show_spinner=False)
def geography_coverage_audit(app_master: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "quarter",
        "quarter_display",
        "raw_rows",
        "raw_distinct_service_areas",
        "excluded_placeholder_rows",
        "app_included_service_areas",
        "target_service_areas",
        "boundary_service_areas",
        "missing_plan_rows",
        "missing_population_rows",
    ]

    if not MASTER_PATH.exists() or app_master.empty:
        return pd.DataFrame(columns=columns)

    raw = pd.read_csv(MASTER_PATH, low_memory=False)
    if "quarter" not in raw.columns and "reporting_quarter" in raw.columns:
        raw["quarter"] = raw["reporting_quarter"]
    if "ndis_service_area" not in raw.columns:
        return pd.DataFrame(columns=columns)

    raw["quarter"] = raw["quarter"].astype(str)
    raw["ndis_service_area"] = raw["ndis_service_area"].astype(str)
    raw["_is_excluded_placeholder"] = raw["ndis_service_area"].isin(INVALID_SERVICE_AREAS)
    raw["_missing_plan"] = raw.get(PLAN_COUNT_COL, pd.Series(index=raw.index, dtype=float)).isna()
    raw["_missing_population"] = num(raw.get(POP_COL, pd.Series(index=raw.index, dtype=float))).isna() | (num(raw.get(POP_COL, pd.Series(index=raw.index, dtype=float))) <= 0)

    included = app_master.copy()
    included["quarter"] = included["quarter"].astype(str)

    audit = (
        raw.groupby("quarter", as_index=False)
        .agg(
            raw_rows=("ndis_service_area", "size"),
            raw_distinct_service_areas=("ndis_service_area", "nunique"),
            excluded_placeholder_rows=("_is_excluded_placeholder", "sum"),
            missing_plan_rows=("_missing_plan", "sum"),
            missing_population_rows=("_missing_population", "sum"),
        )
    )

    included_counts = (
        included.groupby("quarter", as_index=False)
        .agg(app_included_service_areas=("ndis_service_area", "nunique"))
    )
    audit = audit.merge(included_counts, on="quarter", how="left")
    audit["target_service_areas"] = EXPECTED_SERVICE_AREA_COUNT

    boundary_count = np.nan
    geo_path = locate_geo_file()
    if geo_path is not None and geo_path.suffix.lower() in {".geojson", ".json"}:
        try:
            with open(geo_path, "r", encoding="utf-8") as handle:
                geo = json.load(handle)
            keys = set()
            for feature in geo.get("features", []):
                props = feature.get("properties", {}) or {}
                key = props.get("map_key") or props.get("ndis_service_area")
                if key is not None and str(key).strip():
                    keys.add(str(key))
            boundary_count = len(keys) if keys else np.nan
        except Exception:
            boundary_count = np.nan
    audit["boundary_service_areas"] = boundary_count

    audit = add_quarter_display(audit, compact=True)
    audit = audit.sort_values("quarter", key=lambda series: series.map(quarter_key))
    return audit[columns]


def get_query_param(name: str) -> str | None:
    try:
        value = st.query_params.get(name)
    except Exception:
        value = None

    if isinstance(value, list):
        value = value[0] if value else None

    if value is None or str(value).strip() == "":
        return None

    return str(value)


def normalise_query_choice(value: str | None, allowed: set[str], default: str) -> str:
    if value is None:
        return default

    normalised = str(value).strip().lower()
    return normalised if normalised in allowed else default


def display_profile() -> dict[str, object]:
    device = normalise_query_choice(
        get_query_param("device"),
        {"monitor", "tablet", "phone"},
        "monitor",
    )
    orientation = normalise_query_choice(
        get_query_param("orientation"),
        {"landscape", "portrait"},
        "portrait" if device == "phone" else "landscape",
    )
    embed = get_query_param("embed") == "1"

    atlas_heights = {
        ("monitor", "landscape"): 1160,
        ("monitor", "portrait"): 1120,
        ("tablet", "landscape"): 860,
        ("tablet", "portrait"): 980,
        ("phone", "portrait"): 720,
        ("phone", "landscape"): 560,
    }

    max_widths = {
        "monitor": 1840,
        "tablet": 1120,
        "phone": 520,
    }

    return {
        "device": device,
        "orientation": orientation,
        "embed": embed,
        "atlas_height": atlas_heights.get((device, orientation), 1160),
        "max_width": max_widths.get(device, 1840),
    }


def service_type_group(value: object) -> str:
    if pd.isna(value):
        return "Other Core"

    text = str(value).strip()

    if text in SERVICE_TYPE_ORDER:
        return text

    low = text.lower()

    rules = [
        ("Support Coordination", ["support coordination", "coordination of supports", "recovery coach"]),
        ("Plan Management", ["plan management", "financial intermediary"]),
        ("Therapy", ["therapy", "therapeutic", "psychologist", "physiotherapist", "occupational therapist", "speech", "dietitian"]),
        ("Early Childhood Supports", ["early childhood", "early intervention"]),
        ("Shared Accommodation Supports", ["shared accommodation", "supported independent living", "sil", "sda", "specialist disability accommodation"]),
        ("High Needs Personal Care", ["high needs", "high intensity", "complex care", "overnight", "sleepover"]),
        ("Personal Care", ["personal care", "self-care", "self care", "daily activities", "assistance with daily life", "household tasks"]),
        ("Group Centre Care", ["group centre", "centre based", "centre-based", "group activities", "group activity"]),
        ("Community Participation Care", ["community participation", "social and community", "participate community", "civic participation"]),
        ("Capital", ["capital", "assistive technology", "home modification", "vehicle modification", "equipment"]),
        ("Other Capacity Building", ["capacity building", "improved", "behaviour support", "employment", "relationships", "lifelong learning", "choice and control", "training"]),
        ("Other Core", ["core", "transport", "consumables", "daily living"]),
    ]

    for category, terms in rules:
        if any(term in low for term in terms):
            return category

    return "Other Core"


@st.cache_data(show_spinner=False)
def load_atlas_enrichment() -> pd.DataFrame:
    if not ATLAS_SOURCE_PATH.exists():
        return pd.DataFrame()

    data = pd.read_csv(ATLAS_SOURCE_PATH, low_memory=False)

    if "quarter" not in data.columns or "geography_name" not in data.columns:
        return pd.DataFrame()

    data["quarter"] = data["quarter"].astype(str)
    data["map_key"] = data["geography_name"].astype(str)

    rename_map = {
        "population_count": POP_COL,
        "funded_plan_count": PLAN_COUNT_COL,
        "funded_plans_per_1000": PLAN_COL,
        "mean_plan_utilisation": UTIL_COL,
        "mean_plan_funding": FUNDING_COL,
        "payment_amount": PAYMENT_AMOUNT_COL,
        "payments_per_funded_plan": PAYMENTS_PER_PLAN_COL,
        "active_provider_count": PROVIDER_COUNT_COL,
        "funded_plans_per_active_provider": PROVIDER_SAT_COL,
    }
    data = data.rename(columns={source: target for source, target in rename_map.items() if source in data.columns})

    enrichment_cols = [
        "quarter",
        "map_key",
        PARTICIPANT_COUNT_COL,
        PARTICIPANTS_PER_1000_COL,
        FUNDING_COL,
        PAYMENT_AMOUNT_COL,
        PAYMENTS_PER_PLAN_COL,
        COMMITTED_SUPPORTS_COL,
        UNSPENT_FUNDING_COL,
        FUNDING_CONVERSION_COL,
        PROVIDER_COUNT_COL,
        PROVIDER_SAT_COL,
        "registered_provider_count",
        "active_providers_per_1000_funded_plans",
        "participants_per_active_provider",
        PAYMENT_GROWTH_COL,
        PARTICIPANT_GROWTH_COL,
        FUNDED_PLAN_GROWTH_COL,
        "provider_growth_rate",
        "supply_response_gap",
        DEMAND_SCORE_COL,
        CAPACITY_SCORE_COL,
        PERFORMANCE_SCORE_COL,
        PURCHASING_SCORE_COL,
        "classification_persistent_utilisation_classification",
        "reliability_flag",
        DENSITY_COL,
        "community_available_context_note",
    ]
    enrichment_cols = [col for col in enrichment_cols if col in data.columns]
    data = data[enrichment_cols].copy()

    for col in enrichment_cols:
        if col not in {"quarter", "map_key", "classification_persistent_utilisation_classification", "reliability_flag", "community_available_context_note"}:
            data[col] = num(data[col])

    return data.drop_duplicates(["quarter", "map_key"])


@st.cache_data(show_spinner=False)
def load_master() -> pd.DataFrame:
    if not MASTER_PATH.exists():
        raise FileNotFoundError(f"Main published data not found: {MASTER_PATH}")

    data = pd.read_csv(MASTER_PATH, low_memory=False)

    if "quarter" not in data.columns and "reporting_quarter" in data.columns:
        data["quarter"] = data["reporting_quarter"]

    if "ndis_service_area" not in data.columns and "map_key" in data.columns:
        data["ndis_service_area"] = data["map_key"]

    if "map_key" not in data.columns:
        data["map_key"] = data["ndis_service_area"]

    aliases = {
        "funded_plans_per_1000_population_2025_erp": PLAN_COL,
        "funded_plans_per_1000": PLAN_COL,
        "mean_plan_utilisation": UTIL_COL,
        "mean_plan_funding": FUNDING_COL,
    }

    for source, target in aliases.items():
        if target not in data.columns and source in data.columns:
            data[target] = data[source]

    required = [
        "quarter",
        "map_key",
        "ndis_service_area",
        "remoteness_category",
        POP_COL,
        PLAN_COUNT_COL,
        PLAN_COL,
        UTIL_COL,
    ]

    missing = [col for col in required if col not in data.columns]
    if missing:
        raise ValueError("Main published data missing required columns: " + ", ".join(missing))

    enrichment = load_atlas_enrichment()
    if not enrichment.empty:
        data = data.merge(enrichment, on=["quarter", "map_key"], how="left", suffixes=("", "_enriched"))
        for col in [c for c in enrichment.columns if c not in {"quarter", "map_key"}]:
            enriched_col = f"{col}_enriched"
            if enriched_col not in data.columns:
                continue
            if col in data.columns:
                data[col] = data[col].combine_first(data[enriched_col])
                data = data.drop(columns=[enriched_col])
            else:
                data = data.rename(columns={enriched_col: col})

    data["quarter"] = data["quarter"].astype(str)
    data = data.loc[data["quarter"].map(in_scope)].copy()

    if PROVIDER_COUNT_COL not in data.columns:
        data[PROVIDER_COUNT_COL] = np.nan

    numeric_cols = [
        POP_COL,
        PLAN_COUNT_COL,
        PLAN_COL,
        UTIL_COL,
        FUNDING_COL,
        PROVIDER_COUNT_COL,
        PARTICIPANT_COUNT_COL,
        PARTICIPANTS_PER_1000_COL,
        PAYMENT_AMOUNT_COL,
        PAYMENTS_PER_PLAN_COL,
        COMMITTED_SUPPORTS_COL,
        UNSPENT_FUNDING_COL,
        FUNDING_CONVERSION_COL,
        PAYMENT_GROWTH_COL,
        PARTICIPANT_GROWTH_COL,
        FUNDED_PLAN_GROWTH_COL,
        "provider_growth_rate",
        "supply_response_gap",
        DEMAND_SCORE_COL,
        CAPACITY_SCORE_COL,
        PERFORMANCE_SCORE_COL,
        PURCHASING_SCORE_COL,
        DENSITY_COL,
    ]

    for col in numeric_cols:
        if col not in data.columns:
            data[col] = np.nan
        data[col] = num(data[col])

    data["provider_data_method"] = np.where(
        data[PROVIDER_COUNT_COL].notna(),
        "reported active-provider count",
        "provider count unavailable",
    )

    provider_reference = (
        data.loc[data[PROVIDER_COUNT_COL].notna(), ["map_key", "quarter", PROVIDER_COUNT_COL]]
        .sort_values(["map_key", "quarter"], key=lambda s: s.map(quarter_key) if s.name == "quarter" else s)
        .drop_duplicates("map_key", keep="last")
        .rename(columns={PROVIDER_COUNT_COL: "_latest_provider_count"})
    )

    if not provider_reference.empty:
        data = data.merge(provider_reference[["map_key", "_latest_provider_count"]], on="map_key", how="left")
        missing_provider = data[PROVIDER_COUNT_COL].isna() & data["_latest_provider_count"].notna()
        data.loc[missing_provider, PROVIDER_COUNT_COL] = data.loc[missing_provider, "_latest_provider_count"]
        data.loc[missing_provider, "provider_data_method"] = "latest available active-provider count carried forward"
        data = data.drop(columns=["_latest_provider_count"])

    if PROVIDER_SAT_COL not in data.columns:
        data[PROVIDER_SAT_COL] = np.where(
            data[PROVIDER_COUNT_COL] > 0,
            data[PLAN_COUNT_COL] / data[PROVIDER_COUNT_COL],
            np.nan,
        )
    else:
        data[PROVIDER_SAT_COL] = num(data[PROVIDER_SAT_COL])
        missing_saturation = data[PROVIDER_SAT_COL].isna() & (data[PROVIDER_COUNT_COL] > 0)
        data.loc[missing_saturation, PROVIDER_SAT_COL] = (
            data.loc[missing_saturation, PLAN_COUNT_COL] / data.loc[missing_saturation, PROVIDER_COUNT_COL]
        )

    data["ndis_service_area"] = data["ndis_service_area"].astype(str)
    data["map_key"] = data["map_key"].astype(str)
    data["remoteness_category"] = data["remoteness_category"].fillna("Unknown").astype(str)

    if "service_area_state_label" not in data.columns:
        data["service_area_state_label"] = data["ndis_service_area"]

    data = data.loc[~data["ndis_service_area"].isin(INVALID_SERVICE_AREAS)].copy()
    data = data.drop_duplicates(["quarter", "map_key"]).copy()

    return data


@st.cache_data(show_spinner=False)
def load_service_type() -> pd.DataFrame:
    if not SERVICE_TYPE_PATH.exists():
        return pd.DataFrame()

    data = pd.read_csv(SERVICE_TYPE_PATH, low_memory=False)

    if "quarter" not in data.columns and "reporting_quarter" in data.columns:
        data["quarter"] = data["reporting_quarter"]

    if "map_key" not in data.columns and "ndis_service_area" in data.columns:
        data["map_key"] = data["ndis_service_area"]

    if "service_type_payment_share_of_area_total" not in data.columns:
        return pd.DataFrame()
    if "service_type_payment_amount" not in data.columns:
        data["service_type_payment_amount"] = np.nan

    if "service_type" not in data.columns:
        data["service_type"] = "Other Core"

    data["quarter"] = data["quarter"].astype(str)
    data = data.loc[data["quarter"].map(in_scope)].copy()

    data["ndis_service_area"] = data["ndis_service_area"].astype(str)
    data["map_key"] = data["map_key"].astype(str)
    data["service_type"] = data["service_type"].astype(str)

    if "service_type_group" not in data.columns:
        data["service_type_group"] = data["service_type"].map(service_type_group)
    else:
        data["service_type_group"] = data["service_type_group"].fillna(data["service_type"]).map(service_type_group)

    for col in [
        "service_type_payment_share_of_area_total",
        "service_type_payment_amount",
        "service_type_payment_per_1000_population",
        "population_2025_erp",
    ]:
        if col in data.columns:
            data[col] = num(data[col])

    data = data.loc[~data["ndis_service_area"].isin(INVALID_SERVICE_AREAS)].copy()

    if "service_area_state_label" not in data.columns:
        data["service_area_state_label"] = data["ndis_service_area"]

    return data


def apply_service_category_proxy(
    data: pd.DataFrame,
    service_type_data: pd.DataFrame,
    selected_categories: list[str],
    exclude_selected: bool,
) -> pd.DataFrame:
    out = data.copy()

    out["funded_plans_count_raw"] = out[PLAN_COUNT_COL]
    out["plans_per_1000_raw"] = out[PLAN_COL]
    out["mean_plan_utilisation_raw"] = out[UTIL_COL]
    out["provider_saturation_raw"] = out[PROVIDER_SAT_COL]

    if service_type_data.empty or not selected_categories:
        out["included_service_type_share"] = 1.0
        out["service_type_filter_label"] = "All service categories"
        return out

    selected = set(selected_categories)

    if exclude_selected:
        included = [x for x in SERVICE_TYPE_ORDER if x not in selected]
        label = "All except: " + ", ".join(selected_categories)
    else:
        included = [x for x in SERVICE_TYPE_ORDER if x in selected]
        label = ", ".join(included) if included else "No selected service categories"

    subset = service_type_data.loc[service_type_data["service_type_group"].isin(included)].copy()

    shares = (
        subset.groupby(["quarter", "ndis_service_area"], dropna=False)
        .agg(
            included_service_type_share=("service_type_payment_share_of_area_total", "sum"),
            included_service_type_payment_amount=("service_type_payment_amount", "sum"),
        )
        .reset_index()
    )

    out = out.merge(shares, on=["quarter", "ndis_service_area"], how="left")
    out["included_service_type_share"] = num(out["included_service_type_share"]).fillna(0).clip(0, 1)

    out["service_type_filter_label"] = label
    out[PLAN_COUNT_COL] = out["funded_plans_count_raw"] * out["included_service_type_share"]
    out[PLAN_COL] = out["plans_per_1000_raw"] * out["included_service_type_share"]
    out[UTIL_COL] = out["mean_plan_utilisation_raw"]
    out[PAYMENT_AMOUNT_COL] = num(out["included_service_type_payment_amount"]).fillna(0)
    out[PAYMENTS_PER_PLAN_COL] = np.where(
        num(out[PLAN_COUNT_COL]) > 0,
        num(out[PAYMENT_AMOUNT_COL]) / num(out[PLAN_COUNT_COL]),
        np.nan,
    )
    out[PROVIDER_SAT_COL] = np.where(
        num(out[PROVIDER_COUNT_COL]) > 0,
        num(out[PLAN_COUNT_COL]) / num(out[PROVIDER_COUNT_COL]),
        np.nan,
    )

    return out


def apply_benchmark(data: pd.DataFrame, basis: str, historical_quarter: str) -> pd.DataFrame:
    out = data.copy()

    for col in [
        PLAN_BENCHMARK_COL,
        UTIL_BENCHMARK_COL,
        PROVIDER_BENCHMARK_COL,
        FUNDING_BENCHMARK_COL,
        PAYMENTS_PER_PLAN_BENCHMARK_COL,
        PLAN_GAP_COL,
        UTIL_GAP_COL,
        PROVIDER_GAP_COL,
        FUNDING_GAP_COL,
        PAYMENTS_PER_PLAN_GAP_COL,
    ]:
        out = out.drop(columns=[col], errors="ignore")

    if basis == "National median":
        rows = []

        for quarter, group in out.groupby("quarter", dropna=False):
            rows.append({
                "quarter": quarter,
                PLAN_BENCHMARK_COL: num(group[PLAN_COL]).median(),
                UTIL_BENCHMARK_COL: num(group[UTIL_COL]).median(),
                PROVIDER_BENCHMARK_COL: num(group[PROVIDER_SAT_COL]).median(),
                FUNDING_BENCHMARK_COL: num(group[FUNDING_COL]).median(),
                PAYMENTS_PER_PLAN_BENCHMARK_COL: num(group[PAYMENTS_PER_PLAN_COL]).median(),
            })

        out = out.merge(pd.DataFrame(rows), on="quarter", how="left")
        out["benchmark_basis_label"] = "national median"
        out["benchmark_reference_quarter"] = out["quarter"]

    elif basis == "National mean":
        rows = []

        for quarter, group in out.groupby("quarter", dropna=False):
            pop_sum = num(group[POP_COL]).sum()
            plan_sum = num(group[PLAN_COUNT_COL]).sum()

            rows.append({
                "quarter": quarter,
                PLAN_BENCHMARK_COL: plan_sum / pop_sum * 1000 if pop_sum > 0 else np.nan,
                UTIL_BENCHMARK_COL: weighted_mean(group[UTIL_COL], group[PLAN_COUNT_COL]),
                PROVIDER_BENCHMARK_COL: provider_saturation_ratio(group),
                FUNDING_BENCHMARK_COL: weighted_mean(group[FUNDING_COL], group[PLAN_COUNT_COL]),
                PAYMENTS_PER_PLAN_BENCHMARK_COL: payments_per_plan_ratio(group),
            })

        out = out.merge(pd.DataFrame(rows), on="quarter", how="left")
        out["benchmark_basis_label"] = "national mean"
        out["benchmark_reference_quarter"] = out["quarter"]

    elif basis == "Remoteness median":
        rows = []

        for key, group in out.groupby(["quarter", "remoteness_category"], dropna=False):
            quarter, remoteness = key

            rows.append({
                "quarter": quarter,
                "remoteness_category": remoteness,
                PLAN_BENCHMARK_COL: num(group[PLAN_COL]).median(),
                UTIL_BENCHMARK_COL: num(group[UTIL_COL]).median(),
                PROVIDER_BENCHMARK_COL: num(group[PROVIDER_SAT_COL]).median(),
                FUNDING_BENCHMARK_COL: num(group[FUNDING_COL]).median(),
                PAYMENTS_PER_PLAN_BENCHMARK_COL: num(group[PAYMENTS_PER_PLAN_COL]).median(),
            })

        out = out.merge(pd.DataFrame(rows), on=["quarter", "remoteness_category"], how="left")
        out["benchmark_basis_label"] = "remoteness median"
        out["benchmark_reference_quarter"] = out["quarter"]

    elif basis == "Remoteness mean":
        rows = []

        for key, group in out.groupby(["quarter", "remoteness_category"], dropna=False):
            quarter, remoteness = key
            pop_sum = num(group[POP_COL]).sum()
            plan_sum = num(group[PLAN_COUNT_COL]).sum()

            rows.append({
                "quarter": quarter,
                "remoteness_category": remoteness,
                PLAN_BENCHMARK_COL: plan_sum / pop_sum * 1000 if pop_sum > 0 else np.nan,
                UTIL_BENCHMARK_COL: weighted_mean(group[UTIL_COL], group[PLAN_COUNT_COL]),
                PROVIDER_BENCHMARK_COL: provider_saturation_ratio(group),
                FUNDING_BENCHMARK_COL: weighted_mean(group[FUNDING_COL], group[PLAN_COUNT_COL]),
                PAYMENTS_PER_PLAN_BENCHMARK_COL: payments_per_plan_ratio(group),
            })

        out = out.merge(pd.DataFrame(rows), on=["quarter", "remoteness_category"], how="left")
        out["benchmark_basis_label"] = "remoteness mean"
        out["benchmark_reference_quarter"] = out["quarter"]

    elif basis == "Selected historical quarter":
        ref = (
            out.loc[out["quarter"].astype(str) == str(historical_quarter), ["map_key", PLAN_COL, UTIL_COL, PROVIDER_SAT_COL, FUNDING_COL, PAYMENTS_PER_PLAN_COL]]
            .drop_duplicates("map_key")
            .rename(columns={
                PLAN_COL: PLAN_BENCHMARK_COL,
                UTIL_COL: UTIL_BENCHMARK_COL,
                PROVIDER_SAT_COL: PROVIDER_BENCHMARK_COL,
                FUNDING_COL: FUNDING_BENCHMARK_COL,
                PAYMENTS_PER_PLAN_COL: PAYMENTS_PER_PLAN_BENCHMARK_COL,
            })
        )

        out = out.merge(ref, on="map_key", how="left")
        out["benchmark_basis_label"] = f"historical {quarter_display_label(historical_quarter, compact=True)}"
        out["benchmark_reference_quarter"] = historical_quarter

    else:
        rows = []
        for quarter, group in out.groupby("quarter", dropna=False):
            rows.append({
                "quarter": quarter,
                UTIL_BENCHMARK_COL: weighted_mean(group[UTIL_COL], group[PLAN_COUNT_COL]),
                PROVIDER_BENCHMARK_COL: provider_saturation_ratio(group),
                FUNDING_BENCHMARK_COL: weighted_mean(group[FUNDING_COL], group[PLAN_COUNT_COL]),
                PAYMENTS_PER_PLAN_BENCHMARK_COL: payments_per_plan_ratio(group),
            })

        out = out.merge(pd.DataFrame(rows), on="quarter", how="left")
        out[PLAN_BENCHMARK_COL] = SDAC_PER_1000
        out["benchmark_basis_label"] = "service-area disability estimate 0.214"
        out["benchmark_reference_quarter"] = out["quarter"]

    out[PLAN_GAP_COL] = num(out[PLAN_COL]) - num(out[PLAN_BENCHMARK_COL])
    out[UTIL_GAP_COL] = num(out[UTIL_COL]) - num(out[UTIL_BENCHMARK_COL])
    out[PROVIDER_GAP_COL] = num(out[PROVIDER_SAT_COL]) - num(out[PROVIDER_BENCHMARK_COL])
    out[FUNDING_GAP_COL] = relative_gap_percent(out[FUNDING_COL], out[FUNDING_BENCHMARK_COL])
    out[PAYMENTS_PER_PLAN_GAP_COL] = num(out[PAYMENTS_PER_PLAN_COL]) - num(out[PAYMENTS_PER_PLAN_BENCHMARK_COL])

    plan_lower = out[PLAN_GAP_COL] < 0
    util_lower = out[UTIL_GAP_COL] < 0
    funding_lower = out[FUNDING_GAP_COL] < 0
    provider_load_high = out[PROVIDER_GAP_COL] > 0

    out["market_position_typology"] = np.select(
        [
            plan_lower & util_lower,
            plan_lower & ~util_lower,
            ~plan_lower & util_lower,
            ~plan_lower & ~util_lower,
        ],
        [
            "Lower coverage / lower utilisation",
            "Lower coverage / higher utilisation",
            "Higher coverage / lower utilisation",
            "Higher coverage / higher utilisation",
        ],
        default="Insufficient benchmark data",
    )

    out["saturation_opportunity_segment"] = np.select(
        [
            plan_lower & util_lower & funding_lower,
            plan_lower & funding_lower,
            plan_lower & util_lower,
            util_lower & provider_load_high,
            provider_load_high & ~plan_lower,
            plan_lower,
            util_lower,
            funding_lower,
            ~plan_lower & ~util_lower & ~funding_lower,
        ],
        [
            "Scheme failure risk: low coverage, low utilisation, lower funding",
            "Underfunded and under-covered",
            "Low coverage and low utilisation",
            "Provider load with utilisation barrier",
            "Market opportunity: high provider load",
            "Under-covered",
            "Under-utilised",
            "Lower per-plan funding",
            "Above benchmark on core saturation metrics",
        ],
        default="Insufficient benchmark data",
    )

    out["benchmark_position"] = np.select(
        [out[PLAN_GAP_COL] < 0, out[PLAN_GAP_COL] > 0],
        ["Below benchmark", "Above benchmark"],
        default="At benchmark",
    )

    out.loc[out[PLAN_GAP_COL].isna(), "benchmark_position"] = "Insufficient benchmark data"

    return out


def add_reference_change_measures(data: pd.DataFrame, reference_quarter: str) -> pd.DataFrame:
    out = data.copy()

    reference = (
        out.loc[out["quarter"].astype(str) == str(reference_quarter), ["map_key", PLAN_COL, UTIL_COL, PROVIDER_SAT_COL, FUNDING_COL, PAYMENTS_PER_PLAN_COL]]
        .drop_duplicates("map_key")
        .rename(columns={
            PLAN_COL: "baseline_plans_per_1000",
            UTIL_COL: "baseline_mean_plan_utilisation",
            PROVIDER_SAT_COL: "baseline_provider_saturation",
            FUNDING_COL: "baseline_mean_plan_funding",
            PAYMENTS_PER_PLAN_COL: "baseline_payments_per_funded_plan",
        })
    )

    out = out.drop(
        columns=[c for c in out.columns if c.startswith("baseline_") or c.endswith("_change_from_baseline")],
        errors="ignore",
    )

    out = out.merge(reference, on="map_key", how="left")
    out["plans_per_1000_change_from_baseline"] = num(out[PLAN_COL]) - num(out["baseline_plans_per_1000"])
    out["mean_plan_utilisation_change_from_baseline"] = num(out[UTIL_COL]) - num(out["baseline_mean_plan_utilisation"])
    out["provider_saturation_change_from_baseline"] = num(out[PROVIDER_SAT_COL]) - num(out["baseline_provider_saturation"])
    out["mean_plan_funding_change_from_baseline"] = num(out[FUNDING_COL]) - num(out["baseline_mean_plan_funding"])
    out["payment_amount_per_funded_plan_change_from_baseline"] = num(out[PAYMENTS_PER_PLAN_COL]) - num(out["baseline_payments_per_funded_plan"])
    out["baseline_quarter"] = reference_quarter

    return out


def quarter_to_index(value: object) -> int:
    year, quarter = quarter_key(value)
    return year * 4 + quarter - 1


def index_to_quarter(index: int) -> str:
    year = index // 4
    quarter = index % 4 + 1
    return quarter_data_label(f"{year}Q{quarter}")


def forecast_series(frame: pd.DataFrame, y_col: str, future_indexes: list[int]) -> tuple[list[float], int]:
    available = frame[["quarter", y_col]].copy()
    available[y_col] = num(available[y_col])
    available["_quarter_index"] = available["quarter"].map(quarter_to_index)
    available = available.dropna(subset=[y_col, "_quarter_index"])

    if len(available) < 3 or available["_quarter_index"].nunique() < 2:
        return [np.nan for _ in future_indexes], len(available)

    x = available["_quarter_index"].astype(float).to_numpy()
    y = available[y_col].astype(float).to_numpy()
    slope, intercept = np.polyfit(x, y, 1)
    values = [float(slope * future_index + intercept) for future_index in future_indexes]
    return values, len(available)


def t_critical_95(dof: int) -> float:
    # Two-tailed 95% t critical values for small-sample OLS forecasts.
    table = {
        1: 12.706,
        2: 4.303,
        3: 3.182,
        4: 2.776,
        5: 2.571,
        6: 2.447,
        7: 2.365,
        8: 2.306,
        9: 2.262,
        10: 2.228,
        11: 2.201,
        12: 2.179,
        13: 2.160,
        14: 2.145,
        15: 2.131,
        16: 2.120,
        17: 2.110,
        18: 2.101,
        19: 2.093,
        20: 2.086,
        21: 2.080,
        22: 2.074,
        23: 2.069,
        24: 2.064,
        25: 2.060,
        26: 2.056,
        27: 2.052,
        28: 2.048,
        29: 2.045,
        30: 2.042,
    }
    if dof <= 0:
        return np.nan
    return table.get(int(dof), 1.96)


def add_forecast_confidence_band(
    frame: pd.DataFrame,
    group_cols: list[str] | None = None,
    value_col: str = "value",
) -> pd.DataFrame:
    out = frame.copy()
    group_cols = group_cols or []
    out["ci_lower"] = np.nan
    out["ci_upper"] = np.nan
    out["ci_label"] = "95% CI"
    if FORECAST_FLAG_COL not in out.columns and "period_type" in out.columns:
        out[FORECAST_FLAG_COL] = out["period_type"].astype(str).str.casefold().eq("forecast")
    if FORECAST_FLAG_COL not in out.columns:
        out[FORECAST_FLAG_COL] = False
    if out.empty or value_col not in out.columns:
        return out

    out["_quarter_index"] = out["quarter"].map(quarter_to_index)
    grouped = out.groupby(group_cols, dropna=False) if group_cols else [((), out)]

    for _, group in grouped:
        actual = group.loc[~group[FORECAST_FLAG_COL].astype(bool)].copy()
        actual[value_col] = num(actual[value_col])
        actual = actual.dropna(subset=[value_col, "_quarter_index"])
        if len(actual) < 3 or actual["_quarter_index"].nunique() < 2:
            continue

        x = actual["_quarter_index"].astype(float).to_numpy()
        y = actual[value_col].astype(float).to_numpy()
        slope, intercept = np.polyfit(x, y, 1)
        fitted = slope * x + intercept
        dof = len(actual) - 2
        sxx = float(np.sum((x - x.mean()) ** 2))
        if dof <= 0 or sxx <= 0:
            continue

        residual_se = float(np.sqrt(np.sum((y - fitted) ** 2) / dof))
        critical = t_critical_95(dof)
        forecast_index = group.index[group[FORECAST_FLAG_COL].astype(bool)]

        for row_index in forecast_index:
            x0 = float(out.at[row_index, "_quarter_index"])
            y0 = safe_float(out.at[row_index, value_col])
            if y0 is None:
                continue
            se_mean = residual_se * np.sqrt((1 / len(actual)) + ((x0 - x.mean()) ** 2 / sxx))
            margin = critical * se_mean
            out.at[row_index, "ci_lower"] = y0 - margin
            out.at[row_index, "ci_upper"] = y0 + margin

    return out.drop(columns=["_quarter_index"], errors="ignore")


def add_regression_forecasts(data: pd.DataFrame, horizon: int = 4) -> pd.DataFrame:
    if data.empty:
        return data

    actual = data.copy()
    actual[FORECAST_FLAG_COL] = False
    actual[FORECAST_METHOD_COL] = "Actual reported or prepared data"

    latest_actual_index = max(quarter_to_index(q) for q in actual["quarter"].dropna().astype(str).unique())
    future_indexes = [latest_actual_index + step for step in range(1, horizon + 1)]
    future_quarters = [index_to_quarter(index) for index in future_indexes]

    forecast_cols = [
        PLAN_COUNT_COL,
        PLAN_COL,
        UTIL_COL,
        FUNDING_COL,
        PARTICIPANT_COUNT_COL,
        PARTICIPANTS_PER_1000_COL,
        PAYMENT_AMOUNT_COL,
        PAYMENTS_PER_PLAN_COL,
        COMMITTED_SUPPORTS_COL,
        UNSPENT_FUNDING_COL,
        FUNDING_CONVERSION_COL,
    ]
    forecast_cols = [col for col in forecast_cols if col in actual.columns]

    rows = []

    for _, group in actual.groupby("map_key", dropna=False):
        group = group.sort_values("quarter", key=lambda series: series.map(quarter_key))
        base = group.iloc[-1].copy()
        predictions: dict[str, tuple[list[float], int]] = {
            col: forecast_series(group, col, future_indexes)
            for col in forecast_cols
        }

        for offset, future_quarter in enumerate(future_quarters):
            row = base.copy()
            row["quarter"] = future_quarter
            row[FORECAST_FLAG_COL] = True
            row[FORECAST_METHOD_COL] = "OLS linear regression by service area"

            sample_sizes = []
            for col, (values, sample_size) in predictions.items():
                value = values[offset]
                if col in {PLAN_COUNT_COL, PLAN_COL, PARTICIPANT_COUNT_COL, PARTICIPANTS_PER_1000_COL, FUNDING_COL, PAYMENT_AMOUNT_COL, PAYMENTS_PER_PLAN_COL, COMMITTED_SUPPORTS_COL, UNSPENT_FUNDING_COL}:
                    value = max(0.0, value) if pd.notna(value) else np.nan
                if col == UTIL_COL:
                    value = min(100.0, max(0.0, value)) if pd.notna(value) else np.nan
                if col == FUNDING_CONVERSION_COL:
                    value = min(1.0, max(0.0, value)) if pd.notna(value) else np.nan
                row[col] = value
                sample_sizes.append(sample_size)

            if PROVIDER_COUNT_COL in row and pd.notna(row[PROVIDER_COUNT_COL]) and row[PROVIDER_COUNT_COL] > 0:
                row[PROVIDER_SAT_COL] = row[PLAN_COUNT_COL] / row[PROVIDER_COUNT_COL]

            if sample_sizes:
                row[FORECAST_METHOD_COL] = f"OLS linear regression by service area; max n={max(sample_sizes)} quarters"

            rows.append(row)

    if not rows:
        return actual

    return pd.concat([actual, pd.DataFrame(rows)], ignore_index=True, sort=False)


def filtered_current(data: pd.DataFrame, quarter: str, remoteness: list[str], metric: str) -> pd.DataFrame:
    out = data.loc[data["quarter"].astype(str) == str(quarter)].copy()

    if remoteness:
        out = out.loc[out["remoteness_category"].isin(remoteness)].copy()

    out[metric] = num(out[metric])
    return out


def render_css(profile: dict[str, object] | None = None) -> None:
    profile = profile or display_profile()
    max_width = int(profile.get("max_width", 1840))
    device = str(profile.get("device", "monitor"))
    embed = bool(profile.get("embed", False))
    side_bar_width = "0" if embed else "2.3rem"
    container_padding = {
        "monitor": ("0.55rem", "2.25rem", "2.25rem", "1.2rem"),
        "tablet": ("0.42rem", "1.05rem", "1.05rem", "0.85rem"),
        "phone": ("0.25rem", "0.45rem", "0.45rem", "0.55rem"),
    }.get(device, ("0.55rem", "2.25rem", "2.25rem", "1.2rem"))
    title_size = {"monitor": "1.48rem", "tablet": "1.18rem", "phone": "1.02rem"}.get(device, "1.48rem")
    subtitle_size = {"monitor": "0.86rem", "tablet": "0.78rem", "phone": "0.72rem"}.get(device, "0.86rem")
    hero_display = "none" if embed else "block"
    footer_visibility = "hidden" if embed else "visible"

    css = """
        <style>
        [data-testid="stAppViewContainer"] {
            background:
                linear-gradient(90deg,
                #061A2E 0,
                #061A2E __SIDE_BAR_WIDTH__,
                #F8FAFC __SIDE_BAR_WIDTH__,
                #F8FAFC calc(100% - __SIDE_BAR_WIDTH__),
                #061A2E calc(100% - __SIDE_BAR_WIDTH__),
                #061A2E 100%);
        }

        .block-container {
            max-width: __MAX_WIDTH__px;
            padding-top: __PADDING_TOP__;
            padding-left: __PADDING_LEFT__;
            padding-right: __PADDING_RIGHT__;
            padding-bottom: __PADDING_BOTTOM__;
        }

        .gm-hero {
            display: __HERO_DISPLAY__;
            border: 1px solid rgba(6,26,46,0.12);
            border-radius: 8px;
            padding: 0.82rem 1rem;
            margin-bottom: 0.55rem;
            background: #FFFFFF;
            box-shadow: 0 2px 8px rgba(6,26,46,0.045);
        }

        .gm-kicker {
            text-transform: uppercase;
            letter-spacing: 0.08em;
            font-size: 0.64rem;
            font-weight: 800;
            color: #6B5A45;
            margin-bottom: 0.12rem;
        }

        .gm-title {
            font-size: __TITLE_SIZE__;
            font-weight: 850;
            color: #061A2E;
            margin-bottom: 0.12rem;
        }

        .gm-subtitle {
            color: #26384A;
            line-height: 1.24;
            font-size: __SUBTITLE_SIZE__;
        }

        .gm-nav-tabs {
            background: #061A2E;
            border-radius: 8px;
            padding: 0.38rem;
            margin: 0.45rem 0 0.55rem 0;
            box-shadow: 0 3px 12px rgba(6,26,46,0.14);
        }

        div[data-testid="stSegmentedControl"] {
            width: 100%;
        }

        div[data-testid="stSegmentedControl"] div[role="radiogroup"] {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.35rem;
            width: 100%;
        }

        div[data-testid="stSegmentedControl"] label {
            justify-content: center;
            min-height: 2.25rem;
            border-radius: 10px !important;
            font-weight: 800;
            white-space: nowrap;
            padding-left: 0.2rem !important;
            padding-right: 0.2rem !important;
        }

        div[data-testid="stMetric"] {
            background: #FFFFFF;
            border: 1px solid rgba(6,26,46,0.10);
            border-top: 3px solid #2F6F9F;
            border-radius: 8px;
            padding: 0.55rem 0.68rem;
            min-height: 70px;
            box-shadow: 0 2px 8px rgba(6,26,46,0.04);
        }

        div[data-testid="stMetricValue"] {
            font-size: 1.08rem !important;
            line-height: 1.02 !important;
            color: #061A2E !important;
        }

        div[data-testid="stMetricLabel"] {
            font-size: 0.68rem !important;
            line-height: 1.02 !important;
            color: #566575 !important;
            font-weight: 760 !important;
        }

        div[data-testid="stExpander"] details summary {
            min-height: 1.6rem !important;
            padding-top: 0.12rem !important;
            padding-bottom: 0.12rem !important;
            font-size: 0.84rem !important;
        }

        label {
            font-size: 0.58rem !important;
        }

        div[data-baseweb="select"] > div,
        div[data-baseweb="input"] > div {
            min-height: 1.34rem !important;
            font-size: 0.62rem !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
        }

        .stAlert {
            padding-top: 0.38rem !important;
            padding-bottom: 0.38rem !important;
        }

        .gm-compact-note {
            border-left: 4px solid #F2B705;
            background: rgba(242,183,5,0.10);
            padding: 0.48rem 0.68rem;
            border-radius: 0 8px 8px 0;
            margin: 0.5rem 0 0.6rem 0;
            font-size: 0.86rem;
        }

        .gm-data-note {
            border: 1px solid rgba(6,26,46,0.10);
            border-left: 4px solid #2F6F9F;
            border-radius: 8px;
            background: #FFFFFF;
            padding: 0.55rem 0.72rem;
            margin: 0.4rem 0 0.65rem 0;
            color: #26384A;
            font-size: 0.82rem;
            line-height: 1.35;
        }

        .gm-data-note strong {
            color: #061A2E;
            font-weight: 850;
        }

        .gm-filter-heading {
            color: #061A2E;
            font-size: 0.84rem;
            font-weight: 850;
            margin: 0 0 0.03rem 0;
            padding-left: 0.42rem;
        }

        .gm-filter-subtitle {
            color: #566575;
            font-size: 0.6rem;
            line-height: 1.14;
            margin: 0 0 0.08rem 0;
            padding-left: 0.42rem;
            padding-right: 0.16rem;
        }

        .gm-filter-summary {
            display: flex;
            flex-wrap: wrap;
            gap: 0.38rem;
            align-items: center;
            padding: 0.42rem 0.58rem;
            margin: 0 0 0.45rem 0;
            background: #FFFFFF;
            border: 1px solid rgba(6,26,46,0.10);
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(6,26,46,0.035);
        }

        .gm-filter-label {
            color: #566575;
            font-size: 0.74rem;
            font-weight: 830;
            text-transform: uppercase;
            letter-spacing: 0.045em;
            margin-right: 0.1rem;
        }

        .gm-finding {
            border: 1px solid rgba(6,26,46,0.12);
            border-left: 5px solid #F2B705;
            background: #FFFFFF;
            border-radius: 8px;
            padding: 0.72rem 0.85rem;
            margin: 0.55rem 0 0.7rem 0;
        }

        .gm-finding-title {
            color: #061A2E;
            font-size: 0.95rem;
            font-weight: 850;
            margin-bottom: 0.25rem;
        }

        .gm-finding-body {
            color: #26384A;
            font-size: 0.88rem;
            line-height: 1.38;
        }

        .gm-pill-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.35rem;
            margin-top: 0.45rem;
        }

        .gm-pill {
            border: 1px solid rgba(6,26,46,0.16);
            border-radius: 999px;
            padding: 0.16rem 0.48rem;
            font-size: 0.68rem;
            font-weight: 720;
            color: #061A2E;
            background: #F8FAFC;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 8px !important;
            padding: 0 !important;
            background: #FFFFFF;
            box-shadow: 0 2px 8px rgba(6,26,46,0.035);
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stVerticalBlock"] {
            gap: 0 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stElementContainer"] {
            margin-bottom: 0 !important;
        }

        section[data-testid="stSidebar"] div[data-testid="stElementContainer"],
        div[data-testid="stSidebar"] div[data-testid="stElementContainer"] {
            margin-bottom: 0 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stHorizontalBlock"] {
            gap: 0.02rem !important;
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] label {
            margin-bottom: 0 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-baseweb="select"] > div {
            border-radius: 7px !important;
            min-height: 1.3rem !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-baseweb="select"] > div > div {
            padding-top: 0 !important;
            padding-bottom: 0 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-baseweb="select"] svg {
            width: 0.72rem !important;
            height: 0.72rem !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stRadio"] div[role="radiogroup"] {
            gap: 0.06rem !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stRadio"] label {
            min-height: 1.08rem !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] p {
            margin-bottom: 0.04rem !important;
            line-height: 1.16 !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="stButton"] button {
            height: 0.92rem !important;
            min-height: 0.92rem !important;
            padding: 0 0.025rem !important;
            border-radius: 6px !important;
            font-size: 0.5rem !important;
            font-weight: 760 !important;
            line-height: 0.94 !important;
            white-space: normal !important;
        }

        div[data-testid="stButton"] {
            height: 0.92rem !important;
            margin: 0 !important;
        }

        div[data-testid="stButton"] button {
            height: 0.92rem !important;
            min-height: 0.92rem !important;
            padding: 0 0.025rem !important;
            border-radius: 6px !important;
            font-size: 0.5rem !important;
            font-weight: 760 !important;
            line-height: 0.94 !important;
            white-space: normal !important;
        }

        div[data-testid="stButton"] button p {
            font-size: 0.5rem !important;
            font-weight: 760 !important;
            line-height: 0.94 !important;
            margin: 0 !important;
        }

        div[data-testid="stVegaLiteChart"],
        div[data-testid="stVegaLiteChart"] > div {
            overflow: visible !important;
        }

        div[data-testid="stVegaLiteChart"] svg,
        div[data-testid="stVegaLiteChart"] canvas {
            max-width: 100% !important;
        }

        div[data-testid="column"] {
            padding-left: 0.015rem !important;
            padding-right: 0.015rem !important;
        }

        div[data-testid="stVerticalBlockBorderWrapper"] div[data-testid="column"] {
            padding-left: 0.015rem !important;
            padding-right: 0.015rem !important;
        }

        .gm-control-label {
            color: #061A2E;
            font-size: 0.72rem;
            font-weight: 820;
            line-height: 1.12;
            margin: 0.1rem 0 0.04rem 0;
        }

        .gm-control-help {
            color: #566575;
            font-size: 0.6rem;
            line-height: 1.14;
            margin: 0 0 0.1rem 0;
        }

        .gm-link-grid {
            display: grid;
            gap: 0.08rem;
            margin-bottom: 0.24rem;
        }

        .gm-filter-button {
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 1.22rem;
            padding: 0.03rem 0.06rem;
            border: 1px solid rgba(6,26,46,0.24);
            border-radius: 7px;
            background: #FFFFFF;
            color: #061A2E !important;
            font-size: 0.57rem;
            font-weight: 760;
            line-height: 1.04;
            text-align: center;
            text-decoration: none !important;
        }

        .gm-filter-button.is-active {
            border-color: #F2B705;
            background: #F2B705;
            color: #061A2E !important;
        }

        footer {
            visibility: __FOOTER_VISIBILITY__;
        }

        @media (max-width: 900px) {
            .block-container {
                padding-left: 0.75rem;
                padding-right: 0.75rem;
            }

            div[data-testid="stSegmentedControl"] div[role="radiogroup"] {
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: 0.18rem;
            }

            div[data-testid="stSegmentedControl"] label {
                min-height: 2.05rem;
                white-space: normal;
            }

            div[data-testid="stMetric"] {
                min-height: 58px;
                padding: 0.38rem 0.52rem;
            }

            div[data-testid="stHorizontalBlock"] {
                flex-wrap: wrap !important;
                gap: 0.45rem !important;
            }

            div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                max-width: 100% !important;
            }
        }

        @media (max-width: 560px) {
            .block-container {
                padding-left: 0.42rem;
                padding-right: 0.42rem;
            }

            .gm-nav-tabs {
                padding: 0.28rem;
            }

            div[data-testid="stMetricValue"] {
                font-size: 0.88rem !important;
            }

            div[data-testid="stMetricLabel"] {
                font-size: 0.62rem !important;
            }
        }
        </style>
    """

    replacements = {
        "__SIDE_BAR_WIDTH__": side_bar_width,
        "__MAX_WIDTH__": str(max_width),
        "__PADDING_TOP__": container_padding[0],
        "__PADDING_LEFT__": container_padding[1],
        "__PADDING_RIGHT__": container_padding[2],
        "__PADDING_BOTTOM__": container_padding[3],
        "__HERO_DISPLAY__": hero_display,
        "__TITLE_SIZE__": title_size,
        "__SUBTITLE_SIZE__": subtitle_size,
        "__FOOTER_VISIBILITY__": footer_visibility,
    }

    for token, value in replacements.items():
        css = css.replace(token, value)

    st.markdown(css, unsafe_allow_html=True)

def render_header() -> None:
    st.markdown(
        """
        <div class="gm-hero">
            <div class="gm-kicker">Good Measure technical case study</div>
            <div class="gm-title">NDIS Market Saturation Atlas</div>
            <div class="gm-subtitle">Applied public-data, geospatial and benchmark analysis prototype.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_navigation(active: str) -> str:
    nav_options = ["National Atlas", "National Dashboard", "Service Areas", "How to Use", "Methodology", "Data"]

    if active not in nav_options:
        active = "National Atlas"
    st.session_state["gm_active_view"] = active

    st.markdown('<div class="gm-nav-tabs">', unsafe_allow_html=True)
    selected = st.segmented_control(
        "Navigation",
        nav_options,
        default=active,
        selection_mode="single",
        label_visibility="collapsed",
        width="stretch",
        key=f"gm_nav_control_{re.sub(r'[^a-zA-Z0-9_]+', '_', active)}",
    )
    st.markdown("</div>", unsafe_allow_html=True)

    if selected in nav_options:
        st.session_state["gm_active_view"] = selected
        if selected != active:
            st.query_params["view"] = selected
            st.rerun()

    return st.session_state["gm_active_view"]


def render_filter_summary(
    controls: dict,
    benchmark_context: str,
    category_context: str,
    remoteness_context: str,
    include_area: bool = True,
) -> None:
    metric_label = METRICS[controls["metric"]]["label"]
    area_label = controls["selected_area"] or "Australia"
    pills = [
        quarter_display_label(controls["quarter"], compact=True),
        html.escape(metric_label),
        html.escape(benchmark_context),
        html.escape(category_context),
        html.escape(remoteness_context),
        f"{FORECAST_HORIZON} forecast quarters",
    ]
    if include_area:
        pills.insert(1, html.escape(str(area_label)))
    pill_html = "".join(f'<span class="gm-pill">{pill}</span>' for pill in pills)
    st.markdown(
        f"""
        <div class="gm-filter-summary">
            <span class="gm-filter-label">Current view</span>
            {pill_html}
        </div>
        """,
        unsafe_allow_html=True,
    )
    if controls["selected_categories"]:
        st.caption(
            "Service-category filtering uses published service-type payment share to scope payments and to proxy plan-count intensity. "
            "Utilisation and plan funding remain area-quarter measures because service-type entitlement utilisation is not published at this grain."
        )


def chart_context(
    controls: dict,
    benchmark_context: str,
    category_context: str,
    remoteness_context: str,
    area_label: str | None = None,
    include_metric: bool = False,
) -> str:
    parts = [quarter_display_label(controls["quarter"], compact=True)]
    if area_label and area_label != "Australia":
        parts.append(str(area_label))
    if include_metric:
        parts.append(METRICS[controls["metric"]]["label"])
    parts.extend([benchmark_context, category_context, remoteness_context])
    return " | ".join(str(part) for part in parts if str(part).strip())


def dynamic_title(
    base: str,
    controls: dict,
    benchmark_context: str,
    category_context: str,
    remoteness_context: str,
    area_label: str | None = None,
    include_metric: bool = False,
) -> str:
    return f"{base} | {chart_context(controls, benchmark_context, category_context, remoteness_context, area_label=area_label, include_metric=include_metric)}"


def metric_cards(filtered: pd.DataFrame, metric: str, quarter: str) -> None:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Quarter", quarter_display_label(quarter, compact=True))
    c2.metric("Areas", f"{len(filtered):,}")
    c3.metric("Plan coverage", f"{fmt(num(filtered[PLAN_COL]).median())} per 1,000")
    c4.metric("Utilisation", fmt_pct(num(filtered[UTIL_COL]).mean()))

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Participants", fmt_sum(filtered[PARTICIPANT_COUNT_COL], digits=0))
    c6.metric("Payments", fmt_money_sum(filtered[PAYMENT_AMOUNT_COL]))
    c7.metric("Mean plan funding", fmt_money(num(filtered[FUNDING_COL]).median()))
    c8.metric("Provider load", fmt(num(filtered[PROVIDER_SAT_COL]).median()))


def key_finding(filtered: pd.DataFrame, metric: str, quarter: str, selected_categories: list[str], exclude_selected: bool, remoteness: list[str], service_area_label: str | None = None) -> None:
    if filtered.empty:
        st.info("No key finding available for the current filter set.")
        return

    service_label = "All service categories"
    if selected_categories:
        service_label = ("All except: " if exclude_selected else "") + ", ".join(selected_categories)

    benchmark_label = filtered["benchmark_basis_label"].dropna().astype(str).iloc[0] if "benchmark_basis_label" in filtered.columns and filtered["benchmark_basis_label"].notna().any() else "selected benchmark"
    scope_label = service_area_label or "the current filter set"
    if service_area_label == "Australia":
        scope_label = "Australian service areas in the current filter set"

    metric_value = num(filtered[metric]).median()
    values = num(filtered[metric])
    valid = int(values.notna().sum())

    below = int((values < 0).sum())
    above = int((values > 0).sum())

    strongest = filtered.copy()
    strongest[metric] = num(strongest[metric])
    strongest = strongest.dropna(subset=[metric])
    lead = None
    if not strongest.empty and "service_area_state_label" in strongest.columns:
        lead_row = strongest.reindex(strongest[metric].abs().sort_values(ascending=False).index).iloc[0]
        lead = f"{lead_row['service_area_state_label']} is the largest absolute signal ({fmt(lead_row[metric])}; {selected_metric_interpretation(metric, lead_row[metric]).lower()})."

    title = f"Key finding: {html.escape(str(scope_label))}"
    metric_value_label = metric_value_text(metric, metric_value)
    body = (
        f"In {quarter_display_label(quarter, compact=True)}, {html.escape(str(scope_label))} has a median {html.escape(METRICS[metric]['label'].lower())} "
        f"of {metric_value_label} against the {html.escape(str(benchmark_label))}. "
    )

    if metric in {PLAN_GAP_COL, UTIL_GAP_COL, PROVIDER_GAP_COL, FUNDING_GAP_COL, PAYMENTS_PER_PLAN_GAP_COL}:
        body += f"{below:,} of {valid:,} service areas are below benchmark and {above:,} are above benchmark. "
    else:
        increases = int((values > 0).sum())
        decreases = int((values < 0).sum())
        body += f"{increases:,} of {valid:,} service areas increased since the reference quarter and {decreases:,} decreased. "

    if lead:
        body += html.escape(lead)

    st.markdown(
        f"""
        <div class="gm-finding">
            <div class="gm-finding-title">{title}</div>
            <div class="gm-finding-body">{body}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def choose_visualisation(
    label: str,
    options: list[str],
    key: str,
    default: str | None = None,
    query_param: str | None = None,
) -> str:
    if not options:
        return ""

    requested = get_query_param(query_param) if query_param else None
    if requested not in options and requested:
        requested_normalised = re.sub(r"[^a-z0-9]+", " ", requested.lower()).strip()
        requested = next(
            (
                option
                for option in options
                if re.sub(r"[^a-z0-9]+", " ", option.lower()).strip() == requested_normalised
            ),
            None,
        )

    default = requested if requested in options else (default if default in options else options[0])

    if key in st.session_state and st.session_state[key] not in options:
        del st.session_state[key]
    if query_param and st.session_state.get(key) != default:
        st.session_state[key] = default

    selected = st.segmented_control(
        label,
        options,
        default=default,
        selection_mode="single",
        key=key,
        width="stretch",
    )
    selected = str(selected or default)

    if query_param and selected in options and get_query_param(query_param) != selected:
        st.query_params[query_param] = selected
        st.rerun()

    return selected


def opportunity_score_frame(filtered: pd.DataFrame) -> pd.DataFrame:
    data = filtered.copy()
    required = [PLAN_GAP_COL, FUNDING_GAP_COL, UTIL_GAP_COL, PAYMENTS_PER_PLAN_GAP_COL]
    for column in required:
        data[column] = num(data.get(column, pd.Series(index=data.index, dtype=float)))

    data = data.dropna(subset=required, how="all").copy()
    if data.empty:
        return data

    data["coverage_component"] = data[PLAN_GAP_COL].rank(pct=True)
    data["funding_component"] = data[FUNDING_GAP_COL].rank(pct=True)
    data["low_utilisation_component"] = 1 - data[UTIL_GAP_COL].rank(pct=True)
    data["low_payment_component"] = 1 - data[PAYMENTS_PER_PLAN_GAP_COL].rank(pct=True)
    data["opportunity_score"] = (
        data[["coverage_component", "funding_component", "low_utilisation_component", "low_payment_component"]]
        .mean(axis=1, skipna=True)
        .mul(100)
    )
    data["opportunity_reading"] = pd.cut(
        data["opportunity_score"],
        bins=[-np.inf, 40, 60, 75, np.inf],
        labels=["Lower", "Moderate", "High", "Highest"],
    ).astype(str)
    return data.sort_values("opportunity_score", ascending=False)


def chart_opportunity_ranking(filtered: pd.DataFrame, title: str, limit: int | None = None) -> alt.Chart:
    data = opportunity_score_frame(filtered)
    if limit is not None:
        data = data.head(limit)

    if data.empty:
        data = pd.DataFrame(
            {
                "service_area_state_label": ["No data"],
                "remoteness_category": ["No data"],
                "opportunity_score": [0],
                "opportunity_reading": ["No data"],
                PLAN_GAP_COL: [np.nan],
                FUNDING_GAP_COL: [np.nan],
                UTIL_GAP_COL: [np.nan],
                PAYMENTS_PER_PLAN_GAP_COL: [np.nan],
            }
        )

    y_order = data["service_area_state_label"].tolist()
    height = max(420, len(data) * 22)

    chart = (
        alt.Chart(data)
        .mark_bar(stroke=GM_NAVY, strokeWidth=0.35)
        .encode(
            y=alt.Y(
                "service_area_state_label:N",
                sort=y_order,
                title="Service area",
                axis=alt.Axis(labelLimit=440, labelOverlap=False),
            ),
            x=alt.X(
                "opportunity_score:Q",
                title="Opportunity score (0-100)",
                scale=alt.Scale(domain=[0, 100]),
                axis=alt.Axis(orient="top", tickCount=6),
            ),
            color=alt.Color(
                "opportunity_reading:N",
                title="Opportunity",
                scale=alt.Scale(
                    domain=["Highest", "High", "Moderate", "Lower", "No data"],
                    range=[GM_GREEN, "#6DAA5C", GM_AMBER, "#B8C2CC", "#D9DEE3"],
                ),
            ),
            tooltip=[
                alt.Tooltip("service_area_state_label:N", title="Service area"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("opportunity_score:Q", title="Opportunity score", format=".1f"),
                alt.Tooltip("benchmark_basis_label:N", title="Benchmark basis"),
                alt.Tooltip(f"{PLAN_GAP_COL}:Q", title="Plan coverage gap", format=".2f"),
                alt.Tooltip(f"{FUNDING_GAP_COL}:Q", title="Mean funding gap (%)", format=".1f"),
                alt.Tooltip(f"{UTIL_GAP_COL}:Q", title="Utilisation gap", format=".2f"),
                alt.Tooltip(f"{PAYMENTS_PER_PLAN_GAP_COL}:Q", title="Payment gap", format="$,.0f"),
            ],
        )
        .properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=height)
    )
    return gm_chart(chart)


def chart_ranked(filtered: pd.DataFrame, metric: str, limit: int | None = 25, title: str | None = None) -> alt.Chart:
    data = filtered.copy()
    data[metric] = num(data[metric])
    data["selected_metric_interpretation"] = data[metric].map(lambda value: selected_metric_interpretation(metric, value))
    data = data.sort_values(metric, ascending=False)
    if limit is not None:
        data = data.head(limit)

    if data.empty:
        data = pd.DataFrame({
            "service_area_state_label": ["No data"],
            metric: [0],
            "remoteness_category": ["No data"],
            "selected_metric_interpretation": ["Insufficient data"],
        })

    y_order = data["service_area_state_label"].tolist()
    x_format = metric_format(metric)
    max_abs = float(num(data[metric]).abs().max()) if num(data[metric]).notna().any() else 1.0
    if not np.isfinite(max_abs) or max_abs == 0:
        max_abs = 1.0
    x_domain = [-max_abs * 1.08, max_abs * 1.08]
    chart_height = max(420, len(data) * 22)

    chart = (
        alt.Chart(data)
        .mark_bar(stroke=GM_NAVY, strokeWidth=0.4)
        .encode(
            y=alt.Y(
                "service_area_state_label:N",
                sort=y_order,
                title="Service area",
                axis=alt.Axis(labelLimit=440, labelOverlap=False),
            ),
            x=alt.X(
                f"{metric}:Q",
                title=metric_axis_title(metric),
                scale=alt.Scale(domain=x_domain, zero=True),
                axis=alt.Axis(
                    orient="top",
                    format=x_format,
                    tickCount=7,
                    labelOverlap=True,
                    labelFlush=False,
                    labelPadding=4,
                    titlePadding=10,
                ),
            ),
            color=alt.Color(
                "selected_metric_interpretation:N",
                legend=None,
                scale=alt.Scale(
                    domain=[
                        "Below selected benchmark",
                        "Above selected benchmark",
                        "Increase since reference",
                        "Decrease since reference",
                        "Near benchmark",
                        "No material change",
                        "Insufficient data",
                    ],
                    range=[GM_RED, GM_GREEN, GM_GREEN, GM_RED, GM_AMBER, GM_AMBER, "#B8C2CC"],
                ),
            ),
            tooltip=[
                alt.Tooltip("service_area_state_label:N", title="Service area"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("benchmark_basis_label:N", title="Benchmark basis"),
                alt.Tooltip(f"{metric}:Q", title=METRICS[metric]["label"], format=x_format),
                alt.Tooltip(f"{PLAN_GAP_COL}:Q", title="Plan coverage gap", format=".2f"),
                alt.Tooltip(f"{UTIL_GAP_COL}:Q", title="Utilisation gap", format=".2f"),
                alt.Tooltip(f"{PROVIDER_GAP_COL}:Q", title="Provider gap", format=".2f"),
                alt.Tooltip(f"{FUNDING_GAP_COL}:Q", title="Funding gap (%)", format=".1f"),
                alt.Tooltip("saturation_opportunity_segment:N", title="Opportunity signal"),
                alt.Tooltip("selected_metric_interpretation:N", title="Interpretation"),
            ],
        )
        .properties(
            title=title or f"Service areas ranked by {METRICS[metric]['label']}",
            width=RESPONSIVE_CHART_WIDTH,
            height=chart_height,
        )
    )

    rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(strokeDash=[4, 3]).encode(x="x:Q")
    return gm_chart((chart + rule).properties(width=RESPONSIVE_CHART_WIDTH, height=chart_height))

def chart_scatter(filtered: pd.DataFrame, title: str | None = None) -> alt.Chart:
    data = filtered.copy()
    data[PLAN_COL] = num(data[PLAN_COL])
    data[UTIL_COL] = num(data[UTIL_COL])
    data[PROVIDER_SAT_COL] = num(data[PROVIDER_SAT_COL])
    data[PLAN_BENCHMARK_COL] = num(data[PLAN_BENCHMARK_COL])
    data[UTIL_BENCHMARK_COL] = num(data[UTIL_BENCHMARK_COL])
    data[PROVIDER_BENCHMARK_COL] = num(data[PROVIDER_BENCHMARK_COL])
    data[FUNDING_COL] = num(data[FUNDING_COL])
    data[FUNDING_BENCHMARK_COL] = num(data[FUNDING_BENCHMARK_COL])
    data[PAYMENTS_PER_PLAN_COL] = num(data[PAYMENTS_PER_PLAN_COL])
    data[PAYMENTS_PER_PLAN_BENCHMARK_COL] = num(data[PAYMENTS_PER_PLAN_BENCHMARK_COL])
    data["plan_gap_label"] = data[PLAN_GAP_COL].map(lambda value: selected_metric_interpretation(PLAN_GAP_COL, value))
    data["util_gap_label"] = data[UTIL_GAP_COL].map(lambda value: selected_metric_interpretation(UTIL_GAP_COL, value))

    plan_ref = data[PLAN_BENCHMARK_COL].median() if data[PLAN_BENCHMARK_COL].notna().any() else data[PLAN_COL].median()
    util_ref = data[UTIL_BENCHMARK_COL].median() if data[UTIL_BENCHMARK_COL].notna().any() else data[UTIL_COL].median()
    ref_label = data["benchmark_basis_label"].dropna().astype(str).iloc[0] if "benchmark_basis_label" in data.columns and data["benchmark_basis_label"].notna().any() else "selected benchmark"
    if data[PLAN_BENCHMARK_COL].nunique(dropna=True) > 1 or data[UTIL_BENCHMARK_COL].nunique(dropna=True) > 1:
        ref_label = f"Median {ref_label.lower()} reference"

    points = (
        alt.Chart(data)
        .mark_circle(size=95, opacity=0.75, stroke="#061A2E", strokeWidth=0.4)
        .encode(
            x=alt.X(f"{PLAN_COL}:Q", title="Funded plans per 1,000 population", scale=alt.Scale(zero=False)),
            y=alt.Y(f"{UTIL_COL}:Q", title="Mean plan utilisation", scale=alt.Scale(zero=False)),
            color=alt.Color("saturation_opportunity_segment:N", title="Opportunity signal"),
            tooltip=[
                alt.Tooltip("service_area_state_label:N", title="Service area"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip(f"{PLAN_COL}:Q", title="Plans per 1,000", format=".2f"),
                alt.Tooltip(f"{PLAN_BENCHMARK_COL}:Q", title="Plans benchmark", format=".2f"),
                alt.Tooltip(f"{PLAN_GAP_COL}:Q", title="Plan gap", format=".2f"),
                alt.Tooltip("plan_gap_label:N", title="Plan interpretation"),
                alt.Tooltip(f"{UTIL_COL}:Q", title="Utilisation", format=".2f"),
                alt.Tooltip(f"{UTIL_BENCHMARK_COL}:Q", title="Utilisation benchmark", format=".2f"),
                alt.Tooltip(f"{UTIL_GAP_COL}:Q", title="Utilisation gap", format=".2f"),
                alt.Tooltip("util_gap_label:N", title="Utilisation interpretation"),
                alt.Tooltip(f"{FUNDING_COL}:Q", title="Mean plan funding", format="$,.0f"),
                alt.Tooltip(f"{FUNDING_BENCHMARK_COL}:Q", title="Funding benchmark", format="$,.0f"),
                alt.Tooltip(f"{FUNDING_GAP_COL}:Q", title="Funding gap (%)", format=".1f"),
                alt.Tooltip(f"{PAYMENTS_PER_PLAN_COL}:Q", title="Payments per funded plan", format="$,.0f"),
                alt.Tooltip(f"{PAYMENTS_PER_PLAN_BENCHMARK_COL}:Q", title="Per-plan payment benchmark", format="$,.0f"),
                alt.Tooltip(f"{PAYMENTS_PER_PLAN_GAP_COL}:Q", title="Per-plan payment gap", format="$,.0f"),
                alt.Tooltip(f"{PROVIDER_SAT_COL}:Q", title="Plans per active provider", format=".2f"),
                alt.Tooltip(f"{PROVIDER_BENCHMARK_COL}:Q", title="Provider saturation benchmark", format=".2f"),
                alt.Tooltip(f"{PROVIDER_GAP_COL}:Q", title="Provider saturation gap", format=".2f"),
                alt.Tooltip("saturation_opportunity_segment:N", title="Opportunity signal"),
                alt.Tooltip("provider_data_method:N", title="Provider data method"),
                alt.Tooltip("benchmark_basis_label:N", title="Benchmark basis"),
            ],
        )
        .properties(title=title or "Market position by service area", width=RESPONSIVE_CHART_WIDTH, height=410)
    )

    x_rule = (
        alt.Chart(pd.DataFrame({"x": [plan_ref], "label": [ref_label]}))
        .mark_rule(strokeDash=[6, 4], strokeWidth=1.4, color=GM_NAVY)
        .encode(x="x:Q", tooltip=[alt.Tooltip("label:N", title="Benchmark"), alt.Tooltip("x:Q", title="Plans benchmark", format=".2f")])
    )
    y_rule = (
        alt.Chart(pd.DataFrame({"y": [util_ref], "label": [ref_label]}))
        .mark_rule(strokeDash=[6, 4], strokeWidth=1.4, color=GM_NAVY)
        .encode(y="y:Q", tooltip=[alt.Tooltip("label:N", title="Benchmark"), alt.Tooltip("y:Q", title="Utilisation benchmark", format=".2f")])
    )

    return gm_chart((points + x_rule + y_rule).properties(width=RESPONSIVE_CHART_WIDTH, height=410))


def trend_line(data: pd.DataFrame, y_col: str, title: str, y_title: str) -> alt.Chart:
    trend = (
        data.groupby("quarter", as_index=False)[y_col]
        .mean()
        .sort_values("quarter", key=lambda s: s.map(quarter_key))
    )

    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    label_order = quarter_axis_order(order)

    chart = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.5)
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter", axis=alt.Axis(labelAngle=-35, labelOverlap=False)),
            y=alt.Y(f"{y_col}:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, y_col))),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip(f"{y_col}:Q", title=y_title, format=".2f"),
            ],
        )
        .properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=230)
    )
    return gm_chart(chart)


def should_zero_y_axis(y_title: str, metric_col: str | None = None) -> bool:
    text = f"{y_title} {metric_col or ''}".lower()
    return "per 1,000" in text or "per 1000" in text or metric_col in {PLAN_COL, PARTICIPANTS_PER_1000_COL}


def trend_chart(
    area_all: pd.DataFrame,
    observed_col: str,
    benchmark_col: str,
    title: str,
    y_title: str,
    width: int | str = RESPONSIVE_CHART_WIDTH,
) -> alt.Chart:
    keep_cols = ["quarter", observed_col, benchmark_col]
    if FORECAST_FLAG_COL in area_all.columns:
        keep_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in area_all.columns:
        keep_cols.append(FORECAST_METHOD_COL)

    trend = area_all[keep_cols].copy()
    if FORECAST_FLAG_COL not in trend.columns:
        trend[FORECAST_FLAG_COL] = False
    if FORECAST_METHOD_COL not in trend.columns:
        trend[FORECAST_METHOD_COL] = "Actual reported or prepared data"

    trend[observed_col] = num(trend[observed_col])
    trend[benchmark_col] = num(trend[benchmark_col])
    trend = (
        trend.groupby(["quarter", FORECAST_FLAG_COL, FORECAST_METHOD_COL], as_index=False)
        .agg({observed_col: "mean", benchmark_col: "mean"})
    )
    trend = trend.rename(columns={observed_col: "Observed", benchmark_col: "Benchmark"})
    trend = trend.melt(
        ["quarter", FORECAST_FLAG_COL, FORECAST_METHOD_COL],
        var_name="series",
        value_name="value",
    )
    trend["value"] = num(trend["value"])
    trend["period_type"] = np.where(trend[FORECAST_FLAG_COL], "Forecast", "Actual")
    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    trend = add_forecast_confidence_band(trend, group_cols=["series"])
    label_order = quarter_axis_order(order)

    band = (
        alt.Chart(trend)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.14, interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y("ci_lower:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, observed_col))),
            y2="ci_upper:Q",
            color=alt.Color(
                "series:N",
                title=None,
                scale=alt.Scale(domain=["Observed", "Benchmark"], range=[GM_SKY, GM_NAVY]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("series:N", title="Series"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=".2f"),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=".2f"),
            ],
        )
    )

    line = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.5)
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter", axis=alt.Axis(labelAngle=-35, labelOverlap=False)),
            y=alt.Y("value:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, observed_col))),
            color=alt.Color(
                "series:N",
                title=None,
                scale=alt.Scale(domain=["Observed", "Benchmark"], range=[GM_SKY, GM_NAVY]),
            ),
            strokeDash=alt.StrokeDash(
                "period_type:N",
                legend=None,
                scale=alt.Scale(domain=["Actual", "Forecast"], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("series:N", title="Series"),
                alt.Tooltip("period_type:N", title="Period"),
                alt.Tooltip("value:Q", title=y_title, format=".2f"),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    return gm_chart((band + line).properties(title=title, width=width, height=310))


def national_metric_trend_chart(data: pd.DataFrame, title: str) -> alt.Chart:
    rows = []

    group_cols = ["quarter"]
    if FORECAST_FLAG_COL in data.columns:
        group_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in data.columns:
        group_cols.append(FORECAST_METHOD_COL)

    for key, group in data.groupby(group_cols, dropna=False):
        if not isinstance(key, tuple):
            key = (key,)
        key_map = dict(zip(group_cols, key))
        quarter = key_map["quarter"]
        is_forecast = bool(key_map.get(FORECAST_FLAG_COL, False))
        method = key_map.get(FORECAST_METHOD_COL, "Actual reported or prepared data")
        pop_sum = num(group[POP_COL]).sum()
        plan_sum = num(group[PLAN_COUNT_COL]).sum()
        provider_sum = num(group[PROVIDER_COUNT_COL]).sum()

        rows.extend(
            [
                {
                    "quarter": quarter,
                    "metric": "Funded plans per 1,000",
                    "value": plan_sum / pop_sum * 1000 if pop_sum > 0 else np.nan,
                    "period_type": "Forecast" if is_forecast else "Actual",
                    FORECAST_METHOD_COL: method,
                },
                {
                    "quarter": quarter,
                    "metric": "Mean plan utilisation",
                    "value": weighted_mean(group[UTIL_COL], group[PLAN_COUNT_COL]),
                    "period_type": "Forecast" if is_forecast else "Actual",
                    FORECAST_METHOD_COL: method,
                },
                {
                    "quarter": quarter,
                    "metric": "Provider saturation",
                    "value": plan_sum / provider_sum if provider_sum > 0 else np.nan,
                    "period_type": "Forecast" if is_forecast else "Actual",
                    FORECAST_METHOD_COL: method,
                },
            ]
        )

    trend = pd.DataFrame(rows)
    trend["value"] = num(trend["value"])
    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    trend = add_forecast_confidence_band(trend, group_cols=["metric"])
    label_order = quarter_axis_order(order)

    band = (
        alt.Chart(trend)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.12, interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y("ci_lower:Q", title="Value", scale=alt.Scale(zero=False)),
            y2="ci_upper:Q",
            color=alt.Color(
                "metric:N",
                title="Metric",
                scale=alt.Scale(
                    domain=["Funded plans per 1,000", "Mean plan utilisation", "Provider saturation"],
                    range=["#2F6F9F", "#2E7D32", "#8E44AD"],
                ),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("metric:N", title="Metric"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=".2f"),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=".2f"),
            ],
        )
    )

    line = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.6)
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter", axis=alt.Axis(labelAngle=-35, labelOverlap=False)),
            y=alt.Y("value:Q", title="Value", scale=alt.Scale(zero=False)),
            color=alt.Color(
                "metric:N",
                title="Metric",
                scale=alt.Scale(
                    domain=["Funded plans per 1,000", "Mean plan utilisation", "Provider saturation"],
                    range=["#2F6F9F", "#2E7D32", "#8E44AD"],
                ),
            ),
            strokeDash=alt.StrokeDash(
                "period_type:N",
                legend=None,
                scale=alt.Scale(domain=["Actual", "Forecast"], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("metric:N", title="Metric"),
                alt.Tooltip("period_type:N", title="Period"),
                alt.Tooltip("value:Q", title="Value", format=".2f"),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    return gm_chart((band + line).properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=360))


def aggregate_scope_metric(group: pd.DataFrame, metric_col: str) -> float:
    pop_sum = num(group.get(POP_COL, pd.Series(dtype=float))).sum()
    plan_sum = num(group.get(PLAN_COUNT_COL, pd.Series(dtype=float))).sum()
    provider_sum = num(group.get(PROVIDER_COUNT_COL, pd.Series(dtype=float))).sum()

    if metric_col == PLAN_COL:
        return plan_sum / pop_sum * 1000 if pop_sum > 0 else np.nan
    if metric_col == UTIL_COL:
        return weighted_mean(group[UTIL_COL], group[PLAN_COUNT_COL])
    if metric_col == PROVIDER_SAT_COL:
        return plan_sum / provider_sum if provider_sum > 0 else np.nan
    if metric_col == FUNDING_COL:
        return weighted_mean(group[FUNDING_COL], group[PLAN_COUNT_COL])
    if metric_col == PAYMENTS_PER_PLAN_COL:
        payment_sum = num(group.get(PAYMENT_AMOUNT_COL, pd.Series(dtype=float))).sum()
        return payment_sum / plan_sum if plan_sum > 0 else np.nan
    if metric_col == PARTICIPANTS_PER_1000_COL:
        participant_sum = num(group.get(PARTICIPANT_COUNT_COL, pd.Series(dtype=float))).sum()
        return participant_sum / pop_sum * 1000 if pop_sum > 0 else np.nan
    return num(group[metric_col]).mean()


def aggregate_benchmark_metric(group: pd.DataFrame, benchmark_col: str) -> float:
    if benchmark_col not in group.columns:
        return np.nan

    values = num(group[benchmark_col])
    if not values.notna().any():
        return np.nan

    if benchmark_col == PLAN_BENCHMARK_COL:
        weights = num(group.get(POP_COL, pd.Series(index=group.index, dtype=float)))
    elif benchmark_col in {UTIL_BENCHMARK_COL, FUNDING_BENCHMARK_COL, PAYMENTS_PER_PLAN_BENCHMARK_COL}:
        weights = num(group.get(PLAN_COUNT_COL, pd.Series(index=group.index, dtype=float)))
    elif benchmark_col == PROVIDER_BENCHMARK_COL:
        weights = num(group.get(PROVIDER_COUNT_COL, pd.Series(index=group.index, dtype=float)))
        if not weights.notna().any() or weights.sum() <= 0:
            weights = num(group.get(PLAN_COUNT_COL, pd.Series(index=group.index, dtype=float)))
    else:
        weights = None

    return weighted_mean(values, weights) if weights is not None else float(values.median())


def aggregate_australia_profile(data: pd.DataFrame) -> pd.DataFrame:
    rows = []
    group_cols = ["quarter"]
    if FORECAST_FLAG_COL in data.columns:
        group_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in data.columns:
        group_cols.append(FORECAST_METHOD_COL)

    for key, group in data.groupby(group_cols, dropna=False):
        if not isinstance(key, tuple):
            key = (key,)
        key_map = dict(zip(group_cols, key))
        row = {
            "quarter": key_map["quarter"],
            "ndis_service_area": "Australia",
            "service_area_state_label": "Australia",
            "state_acronym": "AUS",
            "remoteness_category": "All selected remoteness categories",
            FORECAST_FLAG_COL: bool(key_map.get(FORECAST_FLAG_COL, False)),
            FORECAST_METHOD_COL: key_map.get(FORECAST_METHOD_COL, "Actual reported or prepared data"),
            PLAN_COUNT_COL: num(group.get(PLAN_COUNT_COL, pd.Series(dtype=float))).sum(),
            POP_COL: num(group.get(POP_COL, pd.Series(dtype=float))).sum(),
            PROVIDER_COUNT_COL: num(group.get(PROVIDER_COUNT_COL, pd.Series(dtype=float))).sum(),
            PARTICIPANT_COUNT_COL: num(group.get(PARTICIPANT_COUNT_COL, pd.Series(dtype=float))).sum()
            if PARTICIPANT_COUNT_COL in group.columns and num(group[PARTICIPANT_COUNT_COL]).notna().any()
            else np.nan,
            PAYMENT_AMOUNT_COL: num(group.get(PAYMENT_AMOUNT_COL, pd.Series(dtype=float))).sum(),
            UNSPENT_FUNDING_COL: num(group.get(UNSPENT_FUNDING_COL, pd.Series(dtype=float))).sum()
            if UNSPENT_FUNDING_COL in group.columns and num(group[UNSPENT_FUNDING_COL]).notna().any()
            else np.nan,
        }

        for metric_col in [PLAN_COL, UTIL_COL, PROVIDER_SAT_COL, FUNDING_COL, PAYMENTS_PER_PLAN_COL]:
            row[metric_col] = aggregate_scope_metric(group, metric_col)

        row[PARTICIPANTS_PER_1000_COL] = aggregate_scope_metric(group, PARTICIPANTS_PER_1000_COL)

        for benchmark_col in [
            PLAN_BENCHMARK_COL,
            UTIL_BENCHMARK_COL,
            PROVIDER_BENCHMARK_COL,
            FUNDING_BENCHMARK_COL,
            PAYMENTS_PER_PLAN_BENCHMARK_COL,
        ]:
            row[benchmark_col] = aggregate_benchmark_metric(group, benchmark_col)

        row[PLAN_GAP_COL] = row[PLAN_COL] - row[PLAN_BENCHMARK_COL]
        row[UTIL_GAP_COL] = row[UTIL_COL] - row[UTIL_BENCHMARK_COL]
        row[PROVIDER_GAP_COL] = row[PROVIDER_SAT_COL] - row[PROVIDER_BENCHMARK_COL]
        row[FUNDING_GAP_COL] = (
            (row[FUNDING_COL] - row[FUNDING_BENCHMARK_COL]) / row[FUNDING_BENCHMARK_COL] * 100
            if pd.notna(row[FUNDING_COL]) and pd.notna(row[FUNDING_BENCHMARK_COL]) and row[FUNDING_BENCHMARK_COL] != 0
            else np.nan
        )
        row[PAYMENTS_PER_PLAN_GAP_COL] = row[PAYMENTS_PER_PLAN_COL] - row[PAYMENTS_PER_PLAN_BENCHMARK_COL]

        rows.append(row)

    if not rows:
        return pd.DataFrame()

    return pd.DataFrame(rows).sort_values("quarter", key=lambda series: series.map(quarter_key))


def national_single_metric_trend_chart(
    data: pd.DataFrame,
    metric_col: str,
    title: str,
    y_title: str,
    money: bool = False,
) -> alt.Chart:
    rows = []
    group_cols = ["quarter"]
    if FORECAST_FLAG_COL in data.columns:
        group_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in data.columns:
        group_cols.append(FORECAST_METHOD_COL)

    for key, group in data.groupby(group_cols, dropna=False):
        if not isinstance(key, tuple):
            key = (key,)
        key_map = dict(zip(group_cols, key))
        is_forecast = bool(key_map.get(FORECAST_FLAG_COL, False))
        rows.append(
            {
                "quarter": key_map["quarter"],
                "value": aggregate_scope_metric(group, metric_col),
                "period_type": "Forecast" if is_forecast else "Actual",
                FORECAST_METHOD_COL: key_map.get(FORECAST_METHOD_COL, "Actual reported or prepared data"),
            }
        )

    trend = pd.DataFrame(rows)
    trend["value"] = num(trend["value"])
    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    trend = add_forecast_confidence_band(trend)
    label_order = quarter_axis_order(order)
    tooltip_format = "$,.0f" if money else ".2f"
    axis_format = "$,.0f" if money else None

    band = (
        alt.Chart(trend)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.13, color="#2F6F9F", interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y(
                "ci_lower:Q",
                title=y_title,
                scale=alt.Scale(zero=should_zero_y_axis(y_title, metric_col)),
                axis=alt.Axis(format=axis_format) if axis_format else alt.Axis(),
            ),
            y2="ci_upper:Q",
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=tooltip_format),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=tooltip_format),
            ],
        )
    )

    line = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.6)
        .encode(
            x=alt.X(
                "quarter_axis:N",
                sort=label_order,
                title="Financial year quarter",
                axis=alt.Axis(labelAngle=-35, labelOverlap=False),
            ),
            y=alt.Y(
                "value:Q",
                title=y_title,
                scale=alt.Scale(zero=should_zero_y_axis(y_title, metric_col)),
                axis=alt.Axis(format=axis_format) if axis_format else alt.Axis(),
            ),
            color=alt.value("#2F6F9F"),
            strokeDash=alt.StrokeDash(
                "period_type:N",
                legend=None,
                scale=alt.Scale(domain=["Actual", "Forecast"], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("period_type:N", title="Period"),
                alt.Tooltip("value:Q", title=y_title, format=tooltip_format),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    return gm_chart((band + line).properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=260))


def remoteness_trend_chart(data: pd.DataFrame, metric_col: str, title: str, y_title: str) -> alt.Chart:
    rows = []
    group_cols = ["quarter", "remoteness_category"]
    if FORECAST_FLAG_COL in data.columns:
        group_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in data.columns:
        group_cols.append(FORECAST_METHOD_COL)

    for key, group in data.groupby(group_cols, dropna=False):
        key_map = dict(zip(group_cols, key if isinstance(key, tuple) else (key,)))
        quarter = key_map["quarter"]
        remoteness = key_map["remoteness_category"]
        is_forecast = bool(key_map.get(FORECAST_FLAG_COL, False))
        method = key_map.get(FORECAST_METHOD_COL, "Actual reported or prepared data")

        if metric_col == PAYMENT_AMOUNT_COL:
            value = num(group[PAYMENT_AMOUNT_COL]).sum()
        else:
            value = aggregate_scope_metric(group, metric_col)

        rows.append(
            {
                "quarter": quarter,
                "remoteness_category": remoteness,
                "value": value,
                "period_type": "Forecast" if is_forecast else "Actual",
                FORECAST_METHOD_COL: method,
            }
        )

    trend = pd.DataFrame(rows)
    trend["value"] = num(trend["value"])
    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    trend = add_forecast_confidence_band(trend, group_cols=["remoteness_category"])
    label_order = quarter_axis_order(order)

    band = (
        alt.Chart(trend)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.10, interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y("ci_lower:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, metric_col))),
            y2="ci_upper:Q",
            color=alt.Color("remoteness_category:N", title="Remoteness", sort=REMOTENESS_ORDER),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=".2f"),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=".2f"),
            ],
        )
    )

    line = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.3)
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter", axis=alt.Axis(labelAngle=-35, labelOverlap=False)),
            y=alt.Y("value:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, metric_col))),
            color=alt.Color(
                "remoteness_category:N",
                title="Remoteness",
                sort=REMOTENESS_ORDER,
            ),
            strokeDash=alt.StrokeDash(
                "period_type:N",
                legend=None,
                scale=alt.Scale(domain=["Actual", "Forecast"], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("period_type:N", title="Period"),
                alt.Tooltip("value:Q", title=y_title, format=".2f"),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    return gm_chart((band + line).properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=380))


def remoteness_selected_metric_trend_chart(data: pd.DataFrame, metric: str, title: str) -> alt.Chart:
    rows = []
    group_cols = ["quarter", "remoteness_category"]
    if FORECAST_FLAG_COL in data.columns:
        group_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in data.columns:
        group_cols.append(FORECAST_METHOD_COL)

    for key, group in data.groupby(group_cols, dropna=False):
        key_map = dict(zip(group_cols, key if isinstance(key, tuple) else (key,)))
        value = num(group[metric]).median()
        rows.append(
            {
                "quarter": key_map["quarter"],
                "remoteness_category": key_map["remoteness_category"],
                "value": value,
                "period_type": "Forecast" if bool(key_map.get(FORECAST_FLAG_COL, False)) else "Actual",
                FORECAST_METHOD_COL: key_map.get(FORECAST_METHOD_COL, "Actual reported or prepared data"),
            }
        )

    trend = pd.DataFrame(rows)
    trend["value"] = num(trend["value"])
    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    trend = add_forecast_confidence_band(trend, group_cols=["remoteness_category"])
    label_order = quarter_axis_order(order)
    value_format = metric_format(metric)

    band = (
        alt.Chart(trend)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.10, interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y("ci_lower:Q", title=metric_axis_title(metric), scale=alt.Scale(zero=False)),
            y2="ci_upper:Q",
            color=alt.Color("remoteness_category:N", title="Remoteness", sort=REMOTENESS_ORDER),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=value_format),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=value_format),
            ],
        )
    )

    line = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.4)
        .encode(
            x=alt.X(
                "quarter_axis:N",
                sort=label_order,
                title="Financial year quarter",
                axis=alt.Axis(labelAngle=-35, labelOverlap=False, titlePadding=8, values=label_order),
            ),
            y=alt.Y("value:Q", title=metric_axis_title(metric), scale=alt.Scale(zero=False)),
            color=alt.Color("remoteness_category:N", title="Remoteness", sort=REMOTENESS_ORDER),
            strokeDash=alt.StrokeDash(
                "period_type:N",
                legend=None,
                scale=alt.Scale(domain=["Actual", "Forecast"], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("period_type:N", title="Period"),
                alt.Tooltip("value:Q", title=METRICS[metric]["label"], format=value_format),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    rule = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[4, 3], color=GM_NAVY).encode(y="y:Q")
    return gm_chart((band + line + rule).properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=410))


def remoteness_selected_metric_bar_chart(data: pd.DataFrame, metric: str, title: str) -> alt.Chart:
    grouped = (
        data.copy()
        .assign(value=lambda frame: num(frame[metric]))
        .groupby("remoteness_category", as_index=False)
        .agg(value=("value", "median"), service_areas=("ndis_service_area", "nunique"))
    )
    grouped["selected_metric_interpretation"] = grouped["value"].map(lambda value: selected_metric_interpretation(metric, value))
    value_format = metric_format(metric)
    max_abs = float(num(grouped["value"]).abs().max()) if num(grouped["value"]).notna().any() else 1.0
    if not np.isfinite(max_abs) or max_abs == 0:
        max_abs = 1.0
    x_domain = [-max_abs * 1.08, max_abs * 1.08]

    chart = (
        alt.Chart(grouped)
        .mark_bar(stroke=GM_NAVY, strokeWidth=0.4)
        .encode(
            y=alt.Y("remoteness_category:N", sort=REMOTENESS_ORDER, title="Remoteness", axis=alt.Axis(labelLimit=260)),
            x=alt.X(
                "value:Q",
                title=metric_axis_title(metric),
                scale=alt.Scale(domain=x_domain, zero=True),
                axis=alt.Axis(orient="top", format=value_format, labelOverlap=False, titlePadding=8),
            ),
            color=alt.Color(
                "selected_metric_interpretation:N",
                legend=None,
                scale=alt.Scale(
                    domain=[
                        "Below selected benchmark",
                        "Above selected benchmark",
                        "Near benchmark",
                        "Insufficient data",
                    ],
                    range=[GM_RED, GM_GREEN, GM_AMBER, "#B8C2CC"],
                ),
            ),
            tooltip=[
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("service_areas:Q", title="Service areas", format=",.0f"),
                alt.Tooltip("value:Q", title=METRICS[metric]["label"], format=value_format),
                alt.Tooltip("selected_metric_interpretation:N", title="Interpretation"),
            ],
        )
        .properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=300)
    )
    rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(strokeDash=[4, 3], color=GM_NAVY).encode(x="x:Q")
    return gm_chart((chart + rule).properties(width=RESPONSIVE_CHART_WIDTH, height=300))


def single_metric_trend_chart(data: pd.DataFrame, y_col: str, title: str, y_title: str, money: bool = False) -> alt.Chart:
    keep_cols = ["quarter", y_col]
    if FORECAST_FLAG_COL in data.columns:
        keep_cols.append(FORECAST_FLAG_COL)
    if FORECAST_METHOD_COL in data.columns:
        keep_cols.append(FORECAST_METHOD_COL)

    trend = data[keep_cols].copy()
    if FORECAST_FLAG_COL not in trend.columns:
        trend[FORECAST_FLAG_COL] = False
    if FORECAST_METHOD_COL not in trend.columns:
        trend[FORECAST_METHOD_COL] = "Actual reported or prepared data"

    trend["value"] = num(trend[y_col])
    trend["period_type"] = np.where(trend[FORECAST_FLAG_COL], "Forecast", "Actual")
    order = sorted(trend["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    trend = add_quarter_display(trend)
    trend = add_forecast_confidence_band(trend)
    label_order = quarter_axis_order(order)
    tooltip_format = "$,.0f" if money else ".2f"

    band = (
        alt.Chart(trend)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.13, color="#2F6F9F", interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y("ci_lower:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, y_col))),
            y2="ci_upper:Q",
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=tooltip_format),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=tooltip_format),
            ],
        )
    )

    line = (
        alt.Chart(trend)
        .mark_line(point=True, strokeWidth=2.4)
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter", axis=alt.Axis(labelAngle=-35, labelOverlap=False)),
            y=alt.Y("value:Q", title=y_title, scale=alt.Scale(zero=should_zero_y_axis(y_title, y_col))),
            color=alt.value("#2F6F9F"),
            strokeDash=alt.StrokeDash(
                "period_type:N",
                legend=None,
                scale=alt.Scale(domain=["Actual", "Forecast"], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("period_type:N", title="Period"),
                alt.Tooltip("value:Q", title=y_title, format=tooltip_format),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    return gm_chart((band + line).properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=280))


def service_type_trend_chart(
    service_type_data: pd.DataFrame,
    scope_data: pd.DataFrame,
    selected_area: str | None,
    selected_categories: list[str],
    exclude_selected: bool,
    title: str,
) -> None:
    if service_type_data.empty or scope_data.empty:
        st.info("No service-type trend data is available for the current scope.")
        return

    area_values = scope_data["ndis_service_area"].dropna().astype(str).unique().tolist()
    trend = service_type_data.loc[service_type_data["ndis_service_area"].isin(area_values)].copy()

    if selected_area and selected_area != "Australia":
        trend = trend.loc[trend["ndis_service_area"].astype(str).eq(str(selected_area))].copy()

    if selected_categories:
        selected = set(selected_categories)
        if exclude_selected:
            trend = trend.loc[~trend["service_type_group"].isin(selected)].copy()
        else:
            trend = trend.loc[trend["service_type_group"].isin(selected)].copy()

    if trend.empty:
        st.info("No service-type rows match the selected filters.")
        return

    trend["service_type_payment_amount"] = num(trend.get("service_type_payment_amount", pd.Series(dtype=float))).fillna(0)
    grouped = (
        trend.groupby(["quarter", "service_type_group"], as_index=False)
        .agg(payment_amount=("service_type_payment_amount", "sum"))
    )
    totals = grouped.groupby("quarter", as_index=False).agg(total_payment_amount=("payment_amount", "sum"))
    grouped = grouped.merge(totals, on="quarter", how="left")
    grouped["payment_share_percent"] = np.where(
        grouped["total_payment_amount"] > 0,
        grouped["payment_amount"] / grouped["total_payment_amount"] * 100,
        0,
    )

    latest_actual_quarter = sorted(grouped["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)[-1]
    latest_index = quarter_to_index(latest_actual_quarter)
    future_indexes = [latest_index + step for step in range(1, FORECAST_HORIZON + 1)]
    forecast_rows = []
    grouped[FORECAST_FLAG_COL] = False
    grouped[FORECAST_METHOD_COL] = "Actual service-type payment data"

    for service_group, group in grouped.groupby("service_type_group", dropna=False):
        values, sample_size = forecast_series(group, "payment_share_percent", future_indexes)
        amount_values, _ = forecast_series(group, "payment_amount", future_indexes)
        if sample_size < 3:
            continue

        for offset, future_index in enumerate(future_indexes):
            forecast_rows.append(
                {
                    "quarter": index_to_quarter(future_index),
                    "service_type_group": service_group,
                    "payment_amount": max(0.0, amount_values[offset]) if pd.notna(amount_values[offset]) else np.nan,
                    "total_payment_amount": np.nan,
                    "payment_share_percent": min(100.0, max(0.0, values[offset])) if pd.notna(values[offset]) else np.nan,
                    FORECAST_FLAG_COL: True,
                    FORECAST_METHOD_COL: f"OLS linear regression by service category; n={sample_size} quarters",
                }
            )

    if forecast_rows:
        grouped = pd.concat([grouped, pd.DataFrame(forecast_rows)], ignore_index=True, sort=False)

    top_categories = (
        grouped.loc[grouped["quarter"].astype(str).eq(str(latest_actual_quarter))]
        .sort_values("payment_amount", ascending=False)
        .head(8)["service_type_group"]
        .tolist()
    )
    grouped = grouped.loc[grouped["service_type_group"].isin(top_categories)].copy()
    order = sorted(grouped["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    grouped = add_quarter_display(grouped)
    grouped = add_forecast_confidence_band(grouped, group_cols=["service_type_group"], value_col="payment_share_percent")
    label_order = quarter_axis_order(order)

    band = (
        alt.Chart(grouped)
        .transform_filter(f"datum.{FORECAST_FLAG_COL} == true && isValid(datum.ci_lower) && isValid(datum.ci_upper)")
        .mark_area(opacity=0.10, interpolate="linear")
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter"),
            y=alt.Y("ci_lower:Q", title="Payment share (%)", scale=alt.Scale(zero=False)),
            y2="ci_upper:Q",
            color=alt.Color("service_type_group:N", title="Service category"),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("service_type_group:N", title="Service category"),
                alt.Tooltip("ci_lower:Q", title="95% CI lower", format=".1f"),
                alt.Tooltip("ci_upper:Q", title="95% CI upper", format=".1f"),
            ],
        )
    )

    line = (
        alt.Chart(grouped)
        .mark_line(point=True, strokeWidth=2.2)
        .encode(
            x=alt.X("quarter_axis:N", sort=label_order, title="Financial year quarter", axis=alt.Axis(labelAngle=-35, labelOverlap=False)),
            y=alt.Y("payment_share_percent:Q", title="Payment share (%)", scale=alt.Scale(zero=False)),
            color=alt.Color("service_type_group:N", title="Service category"),
            strokeDash=alt.StrokeDash(
                f"{FORECAST_FLAG_COL}:N",
                legend=None,
                scale=alt.Scale(domain=[False, True], range=[[1, 0], [6, 4]]),
            ),
            tooltip=[
                alt.Tooltip("quarter_display:N", title="Quarter"),
                alt.Tooltip("service_type_group:N", title="Service category"),
                alt.Tooltip(f"{FORECAST_FLAG_COL}:N", title="Forecast"),
                alt.Tooltip("payment_share_percent:Q", title="Payment share (%)", format=".1f"),
                alt.Tooltip("payment_amount:Q", title="Payment amount", format="$,.0f"),
                alt.Tooltip(f"{FORECAST_METHOD_COL}:N", title="Method"),
            ],
        )
    )
    st.altair_chart(gm_chart((band + line).properties(title=title, width=RESPONSIVE_CHART_WIDTH, height=380)), width="stretch")
    st.caption("Forecast service-category shares are simple linear projections from available payment history; use them as directional signals, not commitments.")


def payment_share_benchmark_frame(frame: pd.DataFrame, group_cols: list[str], value_name: str = "benchmark_share_percent") -> pd.DataFrame:
    columns = group_cols + ["service_type_group", value_name]

    if frame.empty:
        return pd.DataFrame(columns=columns)

    working = frame.copy()
    working["service_type_group"] = working["service_type_group"].map(service_type_group)
    working["service_type_payment_amount"] = num(working.get("service_type_payment_amount", pd.Series(dtype=float))).fillna(0)
    working["service_type_payment_share_of_area_total"] = num(working.get("service_type_payment_share_of_area_total", pd.Series(dtype=float))).fillna(0)

    if working["service_type_payment_amount"].sum() > 0:
        grouped = (
            working.groupby(group_cols + ["service_type_group"], dropna=False, as_index=False)
            .agg(payment_amount=("service_type_payment_amount", "sum"))
        )

        if group_cols:
            totals = grouped.groupby(group_cols, dropna=False, as_index=False).agg(total_payment_amount=("payment_amount", "sum"))
            grouped = grouped.merge(totals, on=group_cols, how="left")
        else:
            grouped["total_payment_amount"] = grouped["payment_amount"].sum()

        grouped[value_name] = np.where(
            grouped["total_payment_amount"] > 0,
            grouped["payment_amount"] / grouped["total_payment_amount"] * 100,
            0,
        )
        return grouped[columns]

    grouped = (
        working.groupby(group_cols + ["service_type_group"], dropna=False, as_index=False)
        .agg(**{value_name: ("service_type_payment_share_of_area_total", "mean")})
    )
    grouped[value_name] = num(grouped[value_name]).fillna(0) * 100
    return grouped[columns]


def build_service_mix_frame(
    service_type_data: pd.DataFrame,
    current: pd.DataFrame,
    quarter: str,
    selected_area: str | None = None,
    benchmark_basis: str = "National mean",
    benchmark_quarter: str | None = None,
) -> tuple[pd.DataFrame, str]:
    benchmark_quarter = benchmark_quarter or quarter
    categories = pd.DataFrame({"service_type_group": SERVICE_TYPE_ORDER})
    output_columns = [
        "ndis_service_area",
        "service_area_state_label",
        "remoteness_category",
        "service_type_group",
        "payment_share_percent",
        "benchmark_share_percent",
        "payment_share_gap_pp",
        "payment_amount",
    ]

    if service_type_data.empty or current.empty:
        return pd.DataFrame(columns=output_columns), "selected benchmark payment mix"

    areas = current[["ndis_service_area", "service_area_state_label", "remoteness_category"]].drop_duplicates().copy()

    if selected_area and selected_area != "Australia":
        areas = areas.loc[areas["ndis_service_area"].eq(selected_area)].copy()

    if areas.empty:
        return pd.DataFrame(columns=output_columns), "selected benchmark payment mix"

    mix = service_type_data.loc[service_type_data["quarter"].astype(str).eq(str(quarter))].copy()
    mix = mix.loc[mix["ndis_service_area"].isin(areas["ndis_service_area"])].copy()

    if selected_area == "Australia":
        grouped = categories.merge(
            payment_share_benchmark_frame(mix, [], value_name="payment_share_percent"),
            on="service_type_group",
            how="left",
        )
        amounts = (
            mix.groupby("service_type_group", as_index=False)
            .agg(payment_amount=("service_type_payment_amount", "sum"))
        )
        grouped = grouped.merge(amounts, on="service_type_group", how="left")
        grouped["ndis_service_area"] = "Australia"
        grouped["service_area_state_label"] = "Australia"
        grouped["remoteness_category"] = "Selected scope"
    else:
        skeleton = areas.merge(categories, how="cross")
        grouped = (
            mix.groupby(["ndis_service_area", "service_type_group"], dropna=False)
            .agg(
                payment_share=("service_type_payment_share_of_area_total", "sum"),
                payment_amount=("service_type_payment_amount", "sum"),
            )
            .reset_index()
        ) if not mix.empty else pd.DataFrame(columns=["ndis_service_area", "service_type_group", "payment_share", "payment_amount"])

        grouped = skeleton.merge(grouped, on=["ndis_service_area", "service_type_group"], how="left")
        grouped["payment_share"] = num(grouped["payment_share"]).fillna(0)
        grouped["payment_share_percent"] = grouped["payment_share"] * 100
        grouped["payment_amount"] = num(grouped["payment_amount"]).fillna(0)

    if benchmark_basis == "Selected historical quarter":
        hist = service_type_data.loc[service_type_data["quarter"].astype(str).eq(str(benchmark_quarter))].copy()
        hist = hist.loc[hist["ndis_service_area"].isin(areas["ndis_service_area"])].copy()

        if selected_area == "Australia":
            bench = payment_share_benchmark_frame(hist, [])
            grouped = grouped.merge(bench, on="service_type_group", how="left")
        else:
            bench = payment_share_benchmark_frame(hist, ["ndis_service_area"])
            grouped = grouped.merge(bench, on=["ndis_service_area", "service_type_group"], how="left")

        benchmark_label = f"historical {quarter_display_label(benchmark_quarter, compact=True)}"

    elif benchmark_basis in {"Remoteness median", "Remoteness mean"}:
        benchmark_source = service_type_data.loc[service_type_data["quarter"].astype(str).eq(str(quarter))].copy()

        if selected_area == "Australia":
            benchmark_source = benchmark_source.loc[
                benchmark_source["remoteness_category"].isin(areas["remoteness_category"].dropna().unique())
            ].copy()
            bench = payment_share_benchmark_frame(benchmark_source, [])
            grouped = grouped.merge(bench, on="service_type_group", how="left")
            benchmark_label = "selected remoteness-category payment mix"
        else:
            bench = payment_share_benchmark_frame(benchmark_source, ["remoteness_category"])
            grouped = grouped.merge(bench, on=["remoteness_category", "service_type_group"], how="left")
            benchmark_label = "remoteness-category payment mix"

    else:
        benchmark_source = service_type_data.loc[service_type_data["quarter"].astype(str).eq(str(quarter))].copy()
        bench = payment_share_benchmark_frame(benchmark_source, [])
        grouped = grouped.merge(bench, on="service_type_group", how="left")
        benchmark_label = "national payment mix"

    grouped["payment_share_percent"] = num(grouped["payment_share_percent"]).fillna(0)
    grouped["benchmark_share_percent"] = num(grouped["benchmark_share_percent"]).fillna(0)
    grouped["payment_amount"] = num(grouped["payment_amount"]).fillna(0)
    grouped["payment_share_gap_pp"] = grouped["payment_share_percent"] - grouped["benchmark_share_percent"]

    return grouped[output_columns], benchmark_label


def service_mix_chart(
    service_type_data: pd.DataFrame,
    current: pd.DataFrame,
    quarter: str,
    selected_area: str | None = None,
    benchmark_basis: str = "National mean",
    benchmark_quarter: str | None = None,
    title_context: str | None = None,
) -> None:
    grouped, benchmark_label = build_service_mix_frame(
        service_type_data=service_type_data,
        current=current,
        quarter=quarter,
        selected_area=selected_area,
        benchmark_basis=benchmark_basis,
        benchmark_quarter=benchmark_quarter,
    )

    if grouped.empty:
        st.info("No service-category data available for the current scope.")
        return

    strongest_mix = grouped.copy()
    strongest_mix["payment_share_gap_pp"] = num(strongest_mix["payment_share_gap_pp"])
    strongest_mix = strongest_mix.dropna(subset=["payment_share_gap_pp"])
    if not strongest_mix.empty:
        lead_row = strongest_mix.reindex(strongest_mix["payment_share_gap_pp"].abs().sort_values(ascending=False).index).iloc[0]
        lead_area = lead_row.get("service_area_state_label", selected_area or "Selected scope")
        lead_category = lead_row.get("service_type_group", "service category")
        lead_gap = lead_row.get("payment_share_gap_pp")
        lead_gap_value = safe_float(lead_gap)
        if lead_gap_value is None or abs(lead_gap_value) < 0.05:
            finding_body = (
                f"The observed service-category payment mix matches the "
                f"{html.escape(str(benchmark_label))} for this scope. "
                "Payment mix is a composition proxy, not a participant count."
            )
        else:
            direction = "higher" if lead_gap_value > 0 else "lower"
            finding_body = (
                "The largest absolute payment-mix difference is "
                f"<strong>{html.escape(str(lead_category))}</strong> in "
                f"<strong>{html.escape(str(lead_area))}</strong>: "
                f"{fmt(lead_gap, 1)} percentage points {direction} than the "
                f"{html.escape(str(benchmark_label))}. "
                "Payment mix is a composition proxy, not a participant count."
            )
        st.markdown(
            f"""
            <div class="gm-finding">
                <div class="gm-finding-title">Service-category mix signal</div>
                <div class="gm-finding-body">{finding_body}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if selected_area:
        title_area = "Australia" if selected_area == "Australia" else selected_area
        chart_height = max(560, len(SERVICE_TYPE_ORDER) * 42)
        chart = (
            alt.Chart(grouped)
            .mark_bar(stroke="#061A2E", strokeWidth=0.3, cornerRadiusEnd=3)
            .encode(
                y=alt.Y(
                    "service_type_group:N",
                    sort=SERVICE_TYPE_ORDER,
                    title="Service category",
                    scale=alt.Scale(domain=SERVICE_TYPE_ORDER),
                    axis=alt.Axis(
                        labelLimit=720,
                        labelOverlap=False,
                        labelFontSize=12,
                        titleFontSize=12,
                    ),
                ),
                x=alt.X(
                    "payment_share_gap_pp:Q",
                    title=f"Observed share minus {benchmark_label} (percentage points)",
                ),
                color=alt.Color(
                    "payment_share_gap_pp:Q",
                    title="+/- from benchmark (pp)",
                    scale=alt.Scale(scheme="redblue", reverse=True, domainMid=0),
                ),
                tooltip=[
                    alt.Tooltip("service_type_group:N", title="Service category"),
                    alt.Tooltip("payment_share_percent:Q", title="Observed payment share (%)", format=".1f"),
                    alt.Tooltip("benchmark_share_percent:Q", title="Benchmark payment share (%)", format=".1f"),
                    alt.Tooltip("payment_share_gap_pp:Q", title="+/- from benchmark (pp)", format="+.1f"),
                    alt.Tooltip("payment_amount:Q", title="Payment amount", format="$,.0f"),
                ],
            )
            .properties(
                title=f"{title_area}: service-category payment-share +/- from {benchmark_label} | {title_context or quarter_display_label(quarter, compact=True)}",
                width=RESPONSIVE_CHART_WIDTH,
                height=chart_height,
            )
        )

        rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(strokeDash=[4, 3], color="#061A2E").encode(x="x:Q")
        st.altair_chart(gm_chart((chart + rule).properties(width=RESPONSIVE_CHART_WIDTH, height=chart_height)), width="stretch")
        return

    ranked = grouped.copy()
    ranked["absolute_gap_pp"] = num(ranked["payment_share_gap_pp"]).abs()
    ranked["service_area_category"] = (
        ranked["service_area_state_label"].astype(str) + " | " + ranked["service_type_group"].astype(str)
    )
    ranked = ranked.sort_values("absolute_gap_pp", ascending=False).head(35)
    y_order = ranked["service_area_category"].tolist()

    chart = (
        alt.Chart(ranked)
        .mark_bar(stroke="#061A2E", strokeWidth=0.25, cornerRadiusEnd=3)
        .encode(
            y=alt.Y(
                "service_area_category:N",
                sort=y_order,
                title="Service area and service category",
                axis=alt.Axis(labelLimit=520, labelOverlap=False),
            ),
            x=alt.X("payment_share_gap_pp:Q", title=f"Observed share minus {benchmark_label} (percentage points)"),
            color=alt.Color(
                "payment_share_gap_pp:Q",
                title="+/- from benchmark (pp)",
                scale=alt.Scale(scheme="redblue", reverse=True, domainMid=0),
            ),
            tooltip=[
                alt.Tooltip("service_area_state_label:N", title="Service area"),
                alt.Tooltip("remoteness_category:N", title="Remoteness"),
                alt.Tooltip("service_type_group:N", title="Service category"),
                alt.Tooltip("payment_share_percent:Q", title="Observed payment share (%)", format=".1f"),
                alt.Tooltip("benchmark_share_percent:Q", title="Benchmark payment share (%)", format=".1f"),
                alt.Tooltip("payment_share_gap_pp:Q", title="+/- from benchmark (pp)", format="+.1f"),
                alt.Tooltip("payment_amount:Q", title="Payment amount", format="$,.0f"),
            ],
        )
        .properties(
            title=f"Largest service-category payment-share gaps | {title_context or quarter_display_label(quarter, compact=True)} | {benchmark_label}",
            width=RESPONSIVE_CHART_WIDTH,
            height=max(420, len(ranked) * 24),
        )
    )

    rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(strokeDash=[4, 3], color="#061A2E").encode(x="x:Q")
    st.altair_chart(gm_chart((chart + rule).properties(width=RESPONSIVE_CHART_WIDTH, height=max(420, len(ranked) * 24))), width="stretch")


def quarter_options_with_forecast(master: pd.DataFrame, horizon: int) -> tuple[list[str], list[str], str]:
    actual_quarters = sorted(master["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    if not actual_quarters:
        return [], [], ""

    latest_actual = actual_quarters[-1]
    latest_index = quarter_to_index(latest_actual)
    forecast_quarters = [index_to_quarter(latest_index + step) for step in range(1, horizon + 1)]
    return actual_quarters + forecast_quarters, actual_quarters, latest_actual


def build_controls(
    master: pd.DataFrame,
    service_type_data: pd.DataFrame,
    requested_area: str | None = None,
    layout: str = "top",
    active_view: str = "National Atlas",
) -> dict:
    quarters, actual_quarters, latest_actual_quarter = quarter_options_with_forecast(master, FORECAST_HORIZON)
    requested_quarter = quarter_data_label(get_query_param("quarter"))
    default_quarter = requested_quarter if requested_quarter in quarters else latest_actual_quarter
    remoteness_values = [r for r in REMOTENESS_ORDER if r in set(master["remoteness_category"].dropna())]
    remoteness_values += sorted(set(master["remoteness_category"].dropna()) - set(remoteness_values))

    atlas_view = active_view == "National Atlas"
    national_dashboard_view = active_view == "National Dashboard"
    service_areas_view = active_view == "Service Areas"
    data_view = active_view == "Data"
    methodology_view = active_view == "Methodology"
    benchmark_options = [
        "National mean",
        "National median",
        "Remoteness mean",
        "Remoteness median",
    ]
    visible_metric_options = [
        PLAN_GAP_COL,
        UTIL_GAP_COL,
        PROVIDER_GAP_COL,
        FUNDING_GAP_COL,
        PAYMENTS_PER_PLAN_GAP_COL,
    ]

    compact_metric_labels = {
        PLAN_GAP_COL: "Plan Coverage",
        UTIL_GAP_COL: "Plan Utilisation",
        PROVIDER_GAP_COL: "Active Providers",
        FUNDING_GAP_COL: "Mean Funding",
        PAYMENTS_PER_PLAN_GAP_COL: "Payments",
        "plans_per_1000_change_from_baseline": "Coverage delta",
        "mean_plan_utilisation_change_from_baseline": "Utilisation delta",
        "provider_saturation_change_from_baseline": "Provider delta",
        "mean_plan_funding_change_from_baseline": "Funding delta",
        "payment_amount_per_funded_plan_change_from_baseline": "Payments delta",
    }

    compact_benchmark_labels = {
        "National mean": "National Mean",
        "National median": "National Median",
        "Remoteness mean": "Remoteness Mean",
        "Remoteness median": "Remoteness Median",
    }
    compact_category_labels = {
        "All": "All",
        "Community Participation Care": "Community",
        "Early Childhood Supports": "Early Childhood",
        "Group Centre Care": "Group Centre",
        "High Needs Personal Care": "High Needs",
        "Other Capacity Building": "Capacity",
        "Shared Accommodation Supports": "Shared Accom.",
        "Support Coordination": "Coordination",
    }

    requested_benchmark = get_query_param("benchmark")
    default_benchmark = requested_benchmark if requested_benchmark in benchmark_options else benchmark_options[0]
    requested_metric = get_query_param("metric")
    default_metric = requested_metric if requested_metric in visible_metric_options else PLAN_GAP_COL
    requested_category = get_query_param("category")
    service_category_options = ["All"] + SERVICE_TYPE_ORDER
    default_category = requested_category if requested_category in SERVICE_TYPE_ORDER else "All"

    def filter_params(**updates: str) -> dict[str, str]:
        href_quarter = latest_actual_quarter if atlas_view else default_quarter
        params = {
            "view": active_view,
            "quarter": href_quarter,
            "benchmark": default_benchmark,
            "metric": default_metric,
            "category": default_category,
        }
        graph_param = get_query_param("graph")
        if graph_param:
            params["graph"] = graph_param
        if service_areas_view and requested_area:
            params["service_area"] = requested_area
        params.update({key: value for key, value in updates.items() if value is not None})
        return params

    def filter_href(**updates: str) -> str:
        params = filter_params(**updates)
        return "/?" + urlencode(params)

    def compact_link_grid(
        label: str,
        description: str,
        options: list[str],
        selected: str,
        label_func=lambda value: str(value),
        columns: int = 2,
        href_func=None,
        updates_func=None,
    ) -> None:
        if not options:
            return

        updates_func = updates_func or (lambda option: {})

        st.markdown(
            f"""
            <div class="gm-control-label">{html.escape(label)}</div>
            <div class="gm-control-help">{html.escape(description)}</div>
            """,
            unsafe_allow_html=True,
        )

        for start in range(0, len(options), columns):
            row_options = options[start:start + columns]
            row = st.columns(columns, gap=None)

            for index, option in enumerate(row_options):
                text = str(label_func(option))
                button_type = "primary" if option == selected else "secondary"
                key_slug = re.sub(r"[^a-zA-Z0-9_]+", "_", f"{label}_{start}_{index}_{option}")[:120]

                if row[index].button(
                    text,
                    key=f"filter_pill_{key_slug}",
                    type=button_type,
                    use_container_width=True,
                ):
                    if option != selected:
                        next_params = filter_params(**updates_func(option))
                        st.query_params.clear()
                        for key, value in next_params.items():
                            st.query_params[key] = value
                        st.rerun()

    def compact_button_grid(
        label: str,
        options: list[str],
        default: str,
        key: str,
        label_func=lambda value: str(value),
        columns: int = 2,
    ) -> str:
        if not options:
            return default

        if default not in options:
            default = options[0]

        if key not in st.session_state or st.session_state[key] not in options:
            st.session_state[key] = default

        selected = st.session_state[key]
        st.markdown(f'<div class="gm-control-label">{html.escape(label)}</div>', unsafe_allow_html=True)

        for start in range(0, len(options), columns):
            row_options = options[start:start + columns]
            row = st.columns(columns, gap=None)

            for index, option in enumerate(row_options):
                text = label_func(option)
                button_type = "primary" if option == selected else "secondary"

                if row[index].button(
                    str(text),
                    key=f"{key}_{start}_{index}_{abs(hash(str(option))) % 100000}",
                    type=button_type,
                    use_container_width=True,
                ):
                    if option != selected:
                        st.session_state[key] = option
                        st.rerun()

        return str(selected)

    def render_widgets(side: bool) -> dict:
        if side:
            quarter = latest_actual_quarter if atlas_view else default_quarter
            benchmark_basis = default_benchmark if default_benchmark in benchmark_options else benchmark_options[0]
            metric = default_metric

            compact_link_grid(
                "Metric",
                "Choose the KPI used to colour the atlas and rank service areas.",
                visible_metric_options,
                metric,
                label_func=lambda key: compact_metric_labels.get(key, METRICS[key]["short"]),
                columns=1,
                updates_func=lambda value: {"metric": value},
            )

            compact_link_grid(
                "Benchmark",
                "Compare each service area with a national or remoteness-group reference.",
                benchmark_options,
                benchmark_basis,
                label_func=lambda value: compact_benchmark_labels.get(value, value),
                columns=1,
                updates_func=lambda value: {"benchmark": value},
            )
            benchmark_quarter = quarter

            if atlas_view or national_dashboard_view or data_view or methodology_view:
                selected_area = "Australia"
            else:
                st.markdown('<div class="gm-control-label">Service area</div>', unsafe_allow_html=True)
                st.markdown('<div class="gm-control-help">Select one service area profile or Australia for the overall view.</div>', unsafe_allow_html=True)
                area_quarter = quarter if quarter in actual_quarters else latest_actual_quarter
                area_options = ["Australia"] + sorted(
                    master.loc[master["quarter"].astype(str).eq(str(area_quarter)), "ndis_service_area"]
                    .dropna()
                    .astype(str)
                    .unique()
                    .tolist()
                )

                area_index = area_options.index(requested_area) if requested_area and requested_area in area_options else 0
                selected_area = st.selectbox(
                    "Service area",
                    area_options,
                    index=area_index,
                    help="Australia shows the selected national/filter scope. Other options show a single service-area profile.",
                ) if area_options else "Australia"

            if atlas_view or national_dashboard_view or data_view or methodology_view:
                selected_remoteness = remoteness_values
            else:
                st.markdown('<div class="gm-control-label">Remoteness</div>', unsafe_allow_html=True)
                st.markdown('<div class="gm-control-help">Limit the view to selected remoteness categories.</div>', unsafe_allow_html=True)
                remoteness_mode = st.radio("Remoteness", ["All", "Select"], horizontal=True, label_visibility="collapsed")
                if remoteness_mode == "Select":
                    selected_remoteness = st.multiselect(
                        "Remoteness categories",
                        remoteness_values,
                        default=remoteness_values,
                        help="Filter service areas before calculating visible charts and interpretations.",
                    )
                else:
                    selected_remoteness = remoteness_values

            selected_category = default_category
            compact_link_grid(
                "Service categories",
                "Scope payment-share proxy analysis to one service category or all categories.",
                service_category_options,
                selected_category,
                label_func=lambda value: compact_category_labels.get(value, value),
                columns=1,
                updates_func=lambda value: {"category": value},
            )
            if selected_category == "All":
                selected_categories = []
            else:
                selected_categories = [selected_category]
            exclude_selected = False

            if not atlas_view:
                compact_link_grid(
                    "Quarter",
                    "Choose an actual or forecast financial-year quarter.",
                    quarters,
                    default_quarter,
                    label_func=quarter_axis_label,
                    columns=1,
                    updates_func=lambda value: {"quarter": value},
                )

            return {
                "quarter": quarter,
                "benchmark_basis": benchmark_basis,
                "benchmark_quarter": benchmark_quarter,
                "selected_area": selected_area,
                "metric": metric,
                "selected_remoteness": selected_remoteness,
                "selected_categories": selected_categories,
                "exclude_selected": exclude_selected,
            }

        if atlas_view:
            quarter = latest_actual_quarter
            benchmark_basis = default_benchmark if default_benchmark in benchmark_options else benchmark_options[0]
            benchmark_quarter = quarter
            selected_area = "Australia"
            selected_remoteness = remoteness_values
            metric = default_metric

            compact_link_grid(
                "Metric",
                "Choose the KPI used to colour the atlas and rank service areas.",
                visible_metric_options,
                metric,
                label_func=lambda key: compact_metric_labels.get(key, METRICS[key]["short"]),
                columns=3,
                updates_func=lambda value: {"metric": value},
            )

            compact_link_grid(
                "Benchmark",
                "Compare each service area with a national or remoteness-group reference.",
                benchmark_options,
                benchmark_basis,
                label_func=lambda value: compact_benchmark_labels.get(value, value),
                columns=2,
                updates_func=lambda value: {"benchmark": value},
            )

            selected_category = default_category
            compact_link_grid(
                "Service categories",
                "Scope payment-share proxy analysis to one service category or all categories.",
                service_category_options,
                selected_category,
                label_func=lambda value: compact_category_labels.get(value, value),
                columns=3,
                updates_func=lambda value: {"category": value},
            )

            return {
                "quarter": quarter,
                "benchmark_basis": benchmark_basis,
                "benchmark_quarter": benchmark_quarter,
                "selected_area": selected_area,
                "metric": metric,
                "selected_remoteness": selected_remoteness,
                "selected_categories": [] if selected_category == "All" else [selected_category],
                "exclude_selected": False,
            }

        row1 = st.columns([0.72, 1.05, 0.9, 1.55] if (national_dashboard_view or data_view) else [0.72, 1.05, 0.9, 1.22, 1.55])

        quarter = row1[0].selectbox(
            "Quarter",
            quarters,
            index=quarters.index(default_quarter) if default_quarter in quarters else max(len(quarters) - 1, 0),
            format_func=quarter_display_label,
        )

        compact_benchmark_options = benchmark_options
        benchmark_basis = row1[1].radio(
            "Benchmark basis",
            compact_benchmark_options,
            index=0,
            horizontal=True,
            format_func=lambda value: compact_benchmark_labels.get(value, value),
            help="Select the comparator used to calculate benchmark gaps. Gap values are observed minus benchmark.",
        )

        if benchmark_basis == "Selected historical quarter":
            historical_index = actual_quarters.index(DEFAULT_BENCHMARK_QUARTER) if DEFAULT_BENCHMARK_QUARTER in actual_quarters else 0
            benchmark_quarter = row1[2].selectbox(
                "Benchmark quarter",
                actual_quarters,
                index=historical_index,
                format_func=quarter_display_label,
                help="Reference quarter used for historical benchmark and change calculations.",
            )
        else:
            benchmark_quarter = quarter
            row1[2].text_input("Reference", value=quarter_display_label(quarter), disabled=True)

        if national_dashboard_view or data_view:
            selected_area = "Australia"
            metric_column = row1[3]
        else:
            area_quarter = quarter if quarter in actual_quarters else latest_actual_quarter
            area_options = ["Australia"] + sorted(
                master.loc[master["quarter"].astype(str).eq(str(area_quarter)), "ndis_service_area"]
                .dropna()
                .astype(str)
                .unique()
                .tolist()
            )

            area_index = area_options.index(requested_area) if requested_area and requested_area in area_options else 0
            selected_area = row1[3].selectbox(
                "Service area",
                area_options,
                index=area_index,
                help="Australia shows the selected national/filter scope. Other options show a single service-area profile.",
            ) if area_options else "Australia"
            metric_column = row1[4]

        metric = metric_column.selectbox(
            "Primary metric",
            visible_metric_options,
            format_func=lambda key: METRICS[key]["label"],
            help="Controls the atlas colour, ranking chart and headline interpretation.",
        )

        row2 = st.columns([0.95, 1.85, 0.78] if (national_dashboard_view or data_view) else [0.62, 1.7, 0.95, 1.85, 0.78])

        if national_dashboard_view or data_view:
            selected_remoteness = remoteness_values
            category_col = row2[0]
        else:
            remoteness_mode = row2[0].radio("Remoteness", ["All", "Select"], horizontal=True)

            if remoteness_mode == "Select":
                selected_remoteness = row2[1].multiselect(
                    "Remoteness categories",
                    remoteness_values,
                    default=remoteness_values,
                    help="Filter service areas before calculating visible charts and interpretations.",
                )
            else:
                selected_remoteness = remoteness_values
                row2[1].caption("All remoteness categories included.")
            category_col = row2[2]

        with category_col:
            selected_category = default_category
            compact_link_grid(
                "Service categories",
                "Scope payment-share proxy analysis to one service category or all categories.",
                service_category_options,
                selected_category,
                label_func=lambda value: compact_category_labels.get(value, value),
                columns=2,
                updates_func=lambda value: {"category": value},
            )
        selected_categories = [] if selected_category == "All" else [selected_category]
        exclude_selected = False

        return {
            "quarter": quarter,
            "benchmark_basis": benchmark_basis,
            "benchmark_quarter": benchmark_quarter,
            "selected_area": selected_area,
            "metric": metric,
            "selected_remoteness": selected_remoteness,
            "selected_categories": selected_categories,
            "exclude_selected": exclude_selected,
        }

    if layout == "side":
        st.markdown('<div class="gm-filter-heading">Filters</div>', unsafe_allow_html=True)
        if atlas_view:
            filter_subtitle = "Metric, benchmark and service category."
        elif national_dashboard_view:
            filter_subtitle = "Quarter, benchmark, metric and service category."
        elif data_view:
            filter_subtitle = "Inspect source coverage and filtered extract rows."
        else:
            filter_subtitle = "Quarter, benchmark, geography and metric."
        st.markdown(f'<div class="gm-filter-subtitle">{filter_subtitle}</div>', unsafe_allow_html=True)
        with st.container(border=True):
            return render_widgets(side=True)

    if atlas_view:
        with st.expander("Filters", expanded=True):
            return render_widgets(side=False)

    with st.popover("Filters", use_container_width=False):
        return render_widgets(side=False)

@st.cache_data(show_spinner=False)
def locate_geo_file() -> Path | None:
    search_roots = [
        PROJECT_ROOT / "outputs" / "powerbi_map",
        PROJECT_ROOT / "data" / "geo",
        PROJECT_ROOT / "data" / "processed",
        PROJECT_ROOT / "data" / "published",
        PROJECT_ROOT / "data" / "raw",
        PROJECT_ROOT,
    ]

    suffixes = {".geojson", ".json", ".gpkg", ".shp"}
    likely_names = (
        "ndis_service_area_boundaries_simplified.geojson",
        "ndis_service_area_boundaries.geojson",
        "ndis_service_areas_simplified.geojson",
        "ndis_service_areas.geojson",
        "service_areas.geojson",
        "service_area.geojson",
    )

    for root in search_roots:
        if not root.exists():
            continue

        for name in likely_names:
            candidate = root / name
            if candidate.is_file():
                return candidate

    candidates: list[Path] = []

    for root in search_roots:
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue

            name = path.name.lower()

            if "service" in name and ("area" in name or "district" in name or "ndis" in name):
                candidates.append(path)

    if not candidates:
        return None

    return sorted(
        candidates,
        key=lambda p: (
            0 if "powerbi_map" in str(p).lower() else 1,
            0 if p.suffix.lower() == ".geojson" else 1,
            len(str(p)),
            str(p),
        ),
    )[0]


def render_atlas(
    current: pd.DataFrame,
    metric: str,
    profile: dict[str, object] | None = None,
    title_context: str | None = None,
    show_title: bool = True,
) -> None:
    if show_title:
        title_suffix = f" | {title_context}" if title_context else ""
        st.markdown(f"### Atlas: {METRICS[metric]['label']}{title_suffix}")
    profile = profile or display_profile()

    geo_path = locate_geo_file()

    if geo_path is None:
        st.error("No NDIS service-area boundary file was found, so the atlas map cannot render.")
        return

    try:
        from gm_map import render_australia_svg_map

        render_australia_svg_map(
            filtered=current,
            geo_path=geo_path,
            metric=metric,
            metric_label=METRICS[metric]["short"],
            metric_info=METRICS[metric],
            height=int(profile.get("atlas_height", 1160)),
            device=str(profile.get("device", "monitor")),
            orientation=str(profile.get("orientation", "landscape")),
        )

        st.caption(f"Boundary file: {geo_path}")

    except Exception as exc:
        st.error(f"Atlas map could not render: {exc}")


def render_embedded_service_area_canvas(master: pd.DataFrame, service_type_data: pd.DataFrame, requested_area: str) -> None:
    profile = display_profile()
    render_css({**profile, "embed": True})
    st.markdown(
        """
        <style>
        [data-testid="stAppViewContainer"] {
            background: #FFFFFF !important;
        }

        header, footer {
            visibility: hidden;
            height: 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    quarters = sorted(master["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
    requested_quarter = get_query_param("quarter")
    quarter = requested_quarter if requested_quarter in quarters else quarters[-1]

    data = apply_service_category_proxy(master, service_type_data, [], False)
    data = add_regression_forecasts(data, horizon=FORECAST_HORIZON)
    data = apply_benchmark(data, "National median", quarter)
    data = add_reference_change_measures(data, quarter)

    current = filtered_current(
        data=data,
        quarter=quarter,
        remoteness=REMOTENESS_ORDER,
        metric=PLAN_GAP_COL,
    )

    area_current = current.loc[current["ndis_service_area"].astype(str).eq(str(requested_area))].copy()
    area_all = data.loc[data["ndis_service_area"].astype(str).eq(str(requested_area))].copy()

    if area_current.empty:
        st.warning(f"No service-area data found for {requested_area}.")
        return

    label = (
        area_current["service_area_state_label"].iloc[0]
        if "service_area_state_label" in area_current.columns
        else requested_area
    )
    embedded_context = (
        f"{quarter_display_label(quarter, compact=True)} | {label} | "
        "national median benchmark | all service categories | all remoteness categories"
    )

    st.markdown(f"### {html.escape(str(label))}")

    left, middle, right = st.columns(3, gap="large")

    with left:
        st.altair_chart(
            trend_chart(
                area_all,
                PLAN_COL,
                PLAN_BENCHMARK_COL,
                f"{label}: funded plans per 1,000 population | {embedded_context}",
                "Plans per 1,000",
            ),
            width="stretch",
        )

    with middle:
        st.altair_chart(
            trend_chart(
                area_all,
                UTIL_COL,
                UTIL_BENCHMARK_COL,
                f"{label}: mean plan utilisation | {embedded_context}",
                "Mean utilisation (%)",
            ),
            width="stretch",
        )

    with right:
        st.altair_chart(
            trend_chart(
                area_all,
                PROVIDER_SAT_COL,
                PROVIDER_BENCHMARK_COL,
                f"{label}: provider saturation | {embedded_context}",
                "Funded plans per active provider",
            ),
            width="stretch",
        )

    st.markdown("#### Service-type payment share over time")
    service_type_trend_chart(
        service_type_data,
        area_all,
        selected_area=requested_area,
        selected_categories=[],
        exclude_selected=False,
        title=f"{label}: service-category payment mix | {embedded_context}",
    )

    st.markdown("#### Service-category payment benchmark")
    service_mix_chart(
        service_type_data,
        current,
        quarter,
        selected_area=requested_area,
        benchmark_basis="National median",
        benchmark_quarter=quarter,
        title_context=embedded_context,
    )

    metric_cards(area_current, PLAN_GAP_COL, quarter)

    key_finding(
        area_current,
        PLAN_GAP_COL,
        quarter,
        selected_categories=[],
        exclude_selected=False,
        remoteness=REMOTENESS_ORDER,
        service_area_label=str(label),
    )


def render_dashboard_content(
    master: pd.DataFrame,
    service_type_data: pd.DataFrame,
    controls: dict,
    active_view: str,
    profile: dict[str, object],
) -> None:
    data = apply_service_category_proxy(master, service_type_data, controls["selected_categories"], controls["exclude_selected"])
    data = add_regression_forecasts(data, horizon=FORECAST_HORIZON)
    data = apply_benchmark(data, controls["benchmark_basis"], controls["benchmark_quarter"])
    data = add_reference_change_measures(data, controls["benchmark_quarter"])

    current = filtered_current(data, controls["quarter"], controls["selected_remoteness"], controls["metric"])
    trend_scope = data.loc[data["remoteness_category"].isin(controls["selected_remoteness"])].copy()

    benchmark_context = benchmark_context_label(controls["benchmark_basis"], controls["benchmark_quarter"])
    if controls["benchmark_basis"] == "Selected historical quarter":
        benchmark_context = f"historical {quarter_display_label(controls['benchmark_quarter'], compact=True)} benchmark"
    category_context = category_context_label(controls["selected_categories"], controls["exclude_selected"])
    remoteness_context = remoteness_context_label(controls["selected_remoteness"], REMOTENESS_ORDER)
    title_context = chart_context(controls, benchmark_context, category_context, remoteness_context)

    latest_actual_quarter = latest_actual_quarter_label(master)
    forecast_quarters = sorted(
        data.loc[data[FORECAST_FLAG_COL], "quarter"].dropna().astype(str).unique().tolist(),
        key=quarter_key,
    )

    context_notes = []

    if forecast_quarters:
        context_notes.append(
            f"Latest actual quarter in local published data: {quarter_display_label(latest_actual_quarter, compact=True)}. "
            f"Forecast quarters shown: {', '.join(quarter_display_label(q, compact=True) for q in forecast_quarters)}. "
            "Forecasts are directional OLS projections from local history; trend charts shade projected quarters with a 95% confidence interval around the fitted mean forecast, not a prediction interval for all possible future outcomes. "
            "When a new NDIS quarterly extract is added to the published data files, the app will use it as actual history and roll the forecast horizon forward."
        )

    if "provider_data_method" in current.columns and current["provider_data_method"].astype(str).str.contains("carried forward").any():
        context_notes.append(
            "Active-provider and provider-saturation metrics use the latest available active-provider count carried forward where current-quarter provider counts are unavailable."
        )

    if PARTICIPANT_COUNT_COL in current.columns and not num(current[PARTICIPANT_COUNT_COL]).notna().any():
        context_notes.append(
            "Participant-count fields are not populated for the selected quarter in the local dashboard extract. "
            "Plan, utilisation, payment and provider metrics remain available; participant charts use available earlier participant history only."
        )
    if controls["selected_categories"]:
        context_notes.append(
            "Service-category filters use payment share as a proxy to scope plan coverage, funding and market signals; they are not unique participant counts, service-type-specific plan counts, or service-type-specific utilisation rates."
        )
    coverage_notes = data_coverage_notes(master, current)

    def render_context_block(include_coverage: bool = True) -> None:
        render_filter_summary(
            controls,
            benchmark_context,
            category_context,
            remoteness_context,
            include_area=active_view != "National Atlas",
        )
        for note in context_notes:
            st.caption(note)
        if include_coverage:
            render_data_coverage_notes(coverage_notes)

    if active_view == "National Atlas":
        render_atlas(current, controls["metric"], profile=profile, title_context=title_context, show_title=False)
        st.caption(
            f"Map metric: {METRICS[controls['metric']]['label']} | "
            f"{benchmark_context} | {category_context} | {remoteness_context}. "
            "Green is above the selected benchmark; red is below it. Click a service area to open the service-area dashboard."
        )
        render_context_block()

    elif active_view == "National Dashboard":
        st.markdown("#### Visualisation")
        national_graph = choose_visualisation(
            "Show graph",
            [
                "Opportunity ranking",
                "Selected metric ranking",
                "Remoteness comparison",
                "Remoteness trend",
            ],
            key="national_dashboard_graph",
            default="Selected metric ranking",
            query_param="graph",
        )

        if national_graph == "Opportunity ranking":
            st.caption("Opportunity score combines high plan coverage gap, high mean funding gap, low plan utilisation gap, and low payments-per-plan gap. It is a triage signal, not proof of unmet demand or provider opportunity.")
            st.altair_chart(
                chart_opportunity_ranking(
                    current,
                    dynamic_title(
                        "Business and advocacy opportunity ranking",
                        controls,
                        benchmark_context,
                        category_context,
                        remoteness_context,
                    ),
                    limit=None,
                ),
                width="stretch",
            )
        elif national_graph == "Selected metric ranking":
            st.altair_chart(
                chart_ranked(
                    current,
                    controls["metric"],
                    limit=None,
                    title=dynamic_title(
                        f"All service areas ranked by {METRICS[controls['metric']]['label']}",
                        controls,
                        benchmark_context,
                        category_context,
                        remoteness_context,
                    ),
                ),
                width="stretch",
            )
        elif national_graph == "Remoteness comparison":
            st.altair_chart(
                remoteness_selected_metric_bar_chart(
                    current,
                    controls["metric"],
                    dynamic_title(
                        f"Median {METRICS[controls['metric']]['label']} by remoteness",
                        controls,
                        benchmark_context,
                        category_context,
                        remoteness_context,
                    ),
                ),
                width="stretch",
            )
        else:
            st.altair_chart(
                remoteness_selected_metric_trend_chart(
                    trend_scope,
                    controls["metric"],
                    dynamic_title(
                        f"Median {METRICS[controls['metric']]['label']} trend by remoteness",
                        controls,
                        benchmark_context,
                        category_context,
                        remoteness_context,
                    ),
                ),
                width="stretch",
            )

        render_context_block()
        metric_cards(current, controls["metric"], controls["quarter"])
        key_finding(
            current,
            controls["metric"],
            controls["quarter"],
            controls["selected_categories"],
            controls["exclude_selected"],
            controls["selected_remoteness"],
        )

    elif active_view == "Service Areas":
        selected_area = controls["selected_area"]

        if not selected_area:
            st.info("No service area is available for the current quarter.")
            render_context_block()

        else:
            if selected_area == "Australia":
                area_current = current.copy()
                area_all = aggregate_australia_profile(trend_scope)
                label = "Australia"
                service_mix_current = current
                service_mix_area = "Australia"
            else:
                area_current = current.loc[current["ndis_service_area"].eq(selected_area)].copy()
                area_all = data.loc[data["ndis_service_area"].eq(selected_area)].copy()
                label = area_current["service_area_state_label"].iloc[0] if not area_current.empty and "service_area_state_label" in area_current.columns else selected_area
                service_mix_current = current
                service_mix_area = selected_area

            if area_current.empty:
                st.warning("The selected service area is outside the current filter set.")
            else:
                area_context = chart_context(controls, benchmark_context, category_context, remoteness_context, area_label=label)
                service_graph = choose_visualisation(
                    "Show graph",
                    [
                        "Plan coverage trend",
                        "Plan utilisation trend",
                        "Provider saturation trend",
                        "Mean funding trend",
                        "Payments per funded plan trend",
                        "Participants trend",
                        "Payments trend",
                        "Unspent funding trend",
                        "Service-category payment share",
                        "Service-category benchmark",
                ],
                key="service_area_graph",
                query_param="graph",
            )

                if service_graph == "Plan coverage trend":
                    st.altair_chart(
                        trend_chart(
                            area_all,
                            PLAN_COL,
                            PLAN_BENCHMARK_COL,
                            f"{label}: funded plans per 1,000 population | {area_context}",
                            "Plans per 1,000",
                        ),
                        width="stretch",
                    )
                elif service_graph == "Plan utilisation trend":
                    st.altair_chart(
                        trend_chart(
                            area_all,
                            UTIL_COL,
                            UTIL_BENCHMARK_COL,
                            f"{label}: mean plan utilisation | {area_context}",
                            "Mean utilisation (%)",
                        ),
                        width="stretch",
                    )
                elif service_graph == "Provider saturation trend":
                    st.altair_chart(
                        trend_chart(
                            area_all,
                            PROVIDER_SAT_COL,
                            PROVIDER_BENCHMARK_COL,
                            f"{label}: provider saturation | {area_context}",
                            "Funded plans per active provider",
                        ),
                        width="stretch",
                    )
                elif service_graph == "Mean funding trend":
                    st.altair_chart(
                        trend_chart(
                            area_all,
                            FUNDING_COL,
                            FUNDING_BENCHMARK_COL,
                            f"{label}: mean plan funding | {area_context}",
                            "Mean plan funding",
                        ),
                        width="stretch",
                    )
                elif service_graph == "Payments per funded plan trend":
                    st.altair_chart(
                        trend_chart(
                            area_all,
                            PAYMENTS_PER_PLAN_COL,
                            PAYMENTS_PER_PLAN_BENCHMARK_COL,
                            f"{label}: payments per funded plan | {area_context}",
                            "Payments per funded plan",
                        ),
                        width="stretch",
                    )
                elif service_graph == "Participants trend":
                    st.altair_chart(
                        single_metric_trend_chart(
                            area_all,
                            PARTICIPANT_COUNT_COL,
                            f"{label}: participants | {area_context}",
                            "Participants",
                        ),
                        width="stretch",
                    )
                elif service_graph == "Payments trend":
                    st.altair_chart(
                        single_metric_trend_chart(
                            area_all,
                            PAYMENT_AMOUNT_COL,
                            f"{label}: payments | {area_context}",
                            "Payment amount",
                            money=True,
                        ),
                        width="stretch",
                    )
                elif service_graph == "Unspent funding trend":
                    st.altair_chart(
                        single_metric_trend_chart(
                            area_all,
                            UNSPENT_FUNDING_COL,
                            f"{label}: unspent committed funding | {area_context}",
                            "Unspent committed funding",
                            money=True,
                        ),
                        width="stretch",
                    )
                elif service_graph == "Service-category payment share":
                    service_type_trend_chart(
                        service_type_data,
                        trend_scope if selected_area == "Australia" else area_all,
                        selected_area=service_mix_area,
                        selected_categories=controls["selected_categories"],
                        exclude_selected=controls["exclude_selected"],
                        title=f"{label}: service-category payment mix | {area_context}",
                    )
                else:
                    service_mix_chart(
                        service_type_data,
                        service_mix_current,
                        controls["quarter"],
                        selected_area=service_mix_area,
                        benchmark_basis=controls["benchmark_basis"],
                        benchmark_quarter=controls["benchmark_quarter"],
                        title_context=area_context,
                    )

                render_context_block()
                metric_cards(area_current, controls["metric"], controls["quarter"])
                key_finding(
                    area_current,
                    controls["metric"],
                    controls["quarter"],
                    controls["selected_categories"],
                    controls["exclude_selected"],
                    controls["selected_remoteness"],
                    service_area_label=label,
                )

    elif active_view == "How to Use":
        st.markdown("#### How to Use")
        st.caption("A short reading guide for interpreting saturation, benchmarks, opportunity signals, and caveats.")

        render_source_status(latest_actual_quarter)
        render_data_coverage_notes(coverage_notes)

        st.markdown(
            """
            ##### 1. Start with the National Atlas
            Use the atlas to see where each service area sits against the selected benchmark. Red means the service area is below the selected benchmark for the chosen KPI, cream means near benchmark, and green means above benchmark. Click a service area to open the same analytical frame for that area.

            ##### 2. Choose the KPI before interpreting the colour
            - **Plan Coverage** shows funded plans per 1,000 population versus benchmark.
            - **Plan Utilisation** shows mean utilisation versus benchmark.
            - **Active Providers** shows funded plans per active provider as a provider-load proxy.
            - **Mean Funding** shows mean plan funding per funded plan versus benchmark.
            - **Payments** shows payments per funded plan versus benchmark.

            ##### 3. Pick the right benchmark
            National benchmarks compare every service area to a national reference. Remoteness benchmarks compare each service area with the mean or median for its own remoteness category, which is usually fairer for regional, remote, and very remote areas.

            ##### 4. Read opportunity as a triage signal
            The opportunity ranking combines high plan coverage gap, high mean funding gap, low utilisation gap, and low payments-per-plan gap. Use it to decide where to investigate next, then corroborate with local evidence, provider knowledge, participant experience, and policy context.

            ##### 5. Treat service-category filters carefully
            Service-category views use payment-share proxy analysis. They are useful for directional market and advocacy exploration, but they are not direct counts of participants using that support type and they do not prove unmet need.

            ##### 6. Treat forecasts as scenarios, not official projections
            Forecasts are ordinary least squares trend projections from the local history in the extract. Shaded bands show uncertainty around the fitted mean forecast, not the full range of possible future observed outcomes.
            """
        )

        render_context_block(include_coverage=False)

    elif active_view == "Data":
        st.markdown("#### Data")
        st.caption("Source coverage, current filtered rows, and extract completeness for the dashboard data model.")

        actual_quarters = sorted(master["quarter"].dropna().astype(str).unique().tolist(), key=quarter_key)
        service_areas = master["ndis_service_area"].dropna().astype(str).nunique()
        category_field = "service_type_group" if "service_type_group" in service_type_data.columns else "support_category"
        service_categories = service_type_data[category_field].dropna().astype(str).nunique() if category_field in service_type_data.columns else 0

        source_cards = st.columns(4)
        source_cards[0].metric("Service-area rows", f"{len(master):,}")
        source_cards[1].metric("Service-category rows", f"{len(service_type_data):,}")
        source_cards[2].metric("Quarters", f"{len(actual_quarters):,}")
        source_cards[3].metric("Service areas", f"{service_areas:,}")
        render_source_status(latest_actual_quarter)
        render_data_coverage_notes(coverage_notes)

        geography_audit = geography_coverage_audit(master)
        if not geography_audit.empty:
            st.markdown("##### Geography coverage audit")
            st.caption(
                "Compares raw published rows, app-included service areas after placeholder exclusions, "
                "and the boundary-file service-area count used by the atlas."
            )
            st.dataframe(
                geography_audit,
                width="stretch",
                hide_index=True,
                height=min(360, 72 + len(geography_audit) * 35),
            )

        st.markdown("##### Current filtered service-area extract")
        st.caption(
            f"{quarter_display_label(controls['quarter'], compact=True)} | "
            f"{benchmark_context} | {category_context} | {remoteness_context}"
        )

        preview_cols = [
            "quarter",
            "ndis_service_area",
            "state_acronym",
            "service_area_state_label",
            "remoteness_category",
            PLAN_COUNT_COL,
            POP_COL,
            PLAN_COL,
            PLAN_BENCHMARK_COL,
            PLAN_GAP_COL,
            UTIL_COL,
            UTIL_BENCHMARK_COL,
            UTIL_GAP_COL,
            PROVIDER_COUNT_COL,
            PROVIDER_SAT_COL,
            PROVIDER_BENCHMARK_COL,
            PROVIDER_GAP_COL,
            PARTICIPANT_COUNT_COL,
            FUNDING_COL,
            FUNDING_BENCHMARK_COL,
            FUNDING_GAP_COL,
            PAYMENT_AMOUNT_COL,
            PAYMENTS_PER_PLAN_GAP_COL,
            FORECAST_FLAG_COL,
        ]
        preview_cols = [column for column in preview_cols if column in current.columns]
        preview = add_quarter_display(current[preview_cols], compact=True) if preview_cols else current.copy()
        if "quarter_display" in preview.columns:
            ordered_cols = ["quarter_display"] + [column for column in preview.columns if column not in {"quarter_display", "quarter_axis"}]
            preview = preview[ordered_cols]

        st.dataframe(
            preview.sort_values(["quarter_display", "service_area_state_label"] if "service_area_state_label" in preview.columns else preview.columns[:1].tolist()),
            width="stretch",
            hide_index=True,
            height=360,
        )

        completeness_cols = [
            "quarter",
            "ndis_service_area",
            "state_acronym",
            "remoteness_category",
            POP_COL,
            PLAN_COUNT_COL,
            PLAN_COL,
            UTIL_COL,
            PROVIDER_COUNT_COL,
            PROVIDER_SAT_COL,
            PARTICIPANT_COUNT_COL,
            FUNDING_COL,
            PAYMENT_AMOUNT_COL,
            PAYMENTS_PER_PLAN_COL,
        ]
        completeness_cols = [column for column in completeness_cols if column in master.columns]
        if completeness_cols:
            completeness = pd.DataFrame(
                {
                    "Field": completeness_cols,
                    "Completeness": [float(master[column].notna().mean() * 100) for column in completeness_cols],
                }
            )
            st.markdown("##### Published extract completeness")
            st.altair_chart(
                gm_chart(
                    alt.Chart(completeness)
                    .mark_bar(color=GM_GREEN)
                    .encode(
                        x=alt.X("Completeness:Q", title="Rows populated (%)", scale=alt.Scale(domain=[0, 100])),
                        y=alt.Y("Field:N", sort="-x", title=None),
                        tooltip=[
                            alt.Tooltip("Field:N"),
                            alt.Tooltip("Completeness:Q", title="Completeness", format=".1f"),
                        ],
                    )
                    .properties(width=RESPONSIVE_CHART_WIDTH, height=max(280, len(completeness) * 22))
                ),
                width="stretch",
            )

        if st.checkbox("Show raw extract samples", value=False):
            with st.expander("Service-area extract sample", expanded=True):
                sample = add_quarter_display(master.head(150), compact=True)
                st.dataframe(sample, width="stretch", hide_index=True, height=360)

            with st.expander("Service-category extract sample", expanded=True):
                sample = add_quarter_display(service_type_data.head(150), compact=True) if "quarter" in service_type_data.columns else service_type_data.head(150)
                st.dataframe(sample, width="stretch", hide_index=True, height=360)

        render_context_block(include_coverage=False)

    elif active_view == "Methodology":
        st.markdown("#### Methodology")
        st.caption("How the NDIS Market Saturation Atlas converts public NDIS data into benchmarked opportunity signals.")

        latest_label = quarter_display_label(latest_actual_quarter, compact=True) if latest_actual_quarter else "the latest available quarter"
        st.markdown(
            f"""
            ##### Analytical purpose
            The atlas is designed to identify service areas that appear under-covered, under-utilised, under-funded, over-supplied, or market-constrained using public NDIS service-area data. The current national atlas always uses the latest local actual quarter, currently **{latest_label}**, while the dashboard trend views can show historical and forecast quarters.

            ##### Core indicators
            - **Plan Coverage**: funded plans per 1,000 estimated resident population.
            - **Plan Utilisation**: mean plan utilisation for the service area.
            - **Active Providers**: funded plans per active provider, used as the provider-load or saturation proxy.
            - **Mean Funding**: mean plan funding per funded plan.
            - **Payments**: payments per funded plan.

            ##### Definitions
            - **Saturation**: relative position against a selected benchmark, usually read through plan coverage, utilisation, provider load, funding, and payment gaps.
            - **Under-covered**: a service area has lower funded plans per 1,000 population than the selected benchmark.
            - **Under-utilised**: a service area has lower mean plan utilisation than the selected benchmark.
            - **Under-funded**: a service area has lower mean plan funding than the selected benchmark.
            - **Provider load**: funded plans per active provider; higher values suggest more funded plans for each active provider.
            - **Opportunity signal**: a directional classification combining coverage, utilisation, provider, funding, and payment gaps to support market or advocacy exploration.

            ##### Benchmarks
            Each service area can be compared with a **National Mean**, **National Median**, **Remoteness Mean**, or **Remoteness Median**. For remoteness benchmarks, each area is compared with the mean or median for its own remoteness category, not with a single national remoteness figure.

            ##### Gap interpretation
            Metric gaps are calculated as observed service-area values minus the selected benchmark value. Higher values therefore mean the area is above the selected benchmark for that metric; lower values mean it is below benchmark. The atlas colour scale is centred on the selected benchmark so red indicates lower relative position, cream indicates near benchmark, and green indicates higher relative position.

            ##### Service-category filtering
            Service-category filters use payment-share proxy analysis. They are useful for directional market and advocacy exploration, but they are not unique participant counts, service-type-specific plan counts, or service-type-specific utilisation rates. They do not prove service-type-specific unmet need on their own.

            ##### Forecasts
            Forecast quarters are directional ordinary least squares projections from available history. Trend charts shade projected quarters with a 95% confidence interval around the fitted mean forecast, not a prediction interval for all possible future outcomes. They are intended to help frame plausible future movement, not to replace official NDIS releases.

            ##### Provider data
            Active-provider and provider-saturation fields use the latest available active-provider count carried forward when current-quarter provider counts are unavailable. Treat provider metrics as useful supply-side indicators, but interpret quarter-to-quarter provider movement cautiously.

            ##### Geography and coverage
            The map uses the service-area boundary file resolved by the app and excludes placeholder areas from the analytical rows. The Data tab includes a geography coverage audit comparing raw rows, included service areas, target service areas, and boundary-file service-area coverage.
            """
        )

        st.markdown("##### Current data coverage")
        source_cards = st.columns(4)
        source_cards[0].metric("Service-area rows", f"{len(master):,}")
        source_cards[1].metric("Service-category rows", f"{len(service_type_data):,}")
        source_cards[2].metric("Actual quarters", f"{master['quarter'].nunique():,}")
        source_cards[3].metric("Service areas", f"{master['ndis_service_area'].nunique():,}")
        render_source_status(latest_actual_quarter)
        render_data_coverage_notes(coverage_notes)

    st.markdown("---")
    st.caption("Good Measure | For Community")


def main() -> None:
    profile = display_profile()
    render_css(profile)

    embed_mode = get_query_param("embed")
    embedded_area = get_query_param("service_area")
    requested_view = get_query_param("view")

    try:
        master = load_master()
        service_type_data = load_service_type()
    except Exception as exc:
        st.error("The app could not load the published data.")
        st.exception(exc)
        return

    if embed_mode == "1" and embedded_area and not requested_view:
        render_embedded_service_area_canvas(master, service_type_data, embedded_area)
        return

    if not profile["embed"]:
        render_header()

    nav_options = ["National Atlas", "National Dashboard", "Service Areas", "How to Use", "Methodology", "Data"]
    requested_area = get_query_param("service_area")
    view_aliases = {
        "Atlas": "National Atlas",
        "Funded Plans": "National Dashboard",
        "National Metrics": "National Dashboard",
        "National & Remoteness Trends": "National Dashboard",
        "Data quality": "Data",
        "Guide": "How to Use",
        "How to use": "How to Use",
        "How To Use": "How to Use",
        "Method": "Methodology",
        "Methods": "Methodology",
        "Service area": "Service Areas",
        "Service Area": "Service Areas",
    }
    requested_view = view_aliases.get(requested_view, requested_view)

    if requested_view in nav_options:
        active_view = requested_view
    elif requested_area:
        active_view = "Service Areas"
    else:
        active_view = st.session_state.get("gm_active_view", "National Atlas")
        if active_view not in nav_options:
            active_view = "National Atlas"

    if profile["embed"]:
        st.session_state["gm_active_view"] = active_view
    else:
        active_view = render_navigation(active_view)

    filters_on_side = profile["device"] != "phone" and not profile["embed"]
    if filters_on_side:
        filter_col, content_col = st.columns([0.12, 0.88], gap="small")
        with filter_col:
            controls = build_controls(
                master,
                service_type_data,
                requested_area=requested_area,
                layout="side",
                active_view=active_view,
            )
    else:
        controls = build_controls(
            master,
            service_type_data,
            requested_area=requested_area,
            layout="top",
            active_view=active_view,
        )
        content_col = st.container()

    with content_col:
        render_dashboard_content(master, service_type_data, controls, active_view, profile)


if __name__ == "__main__":
    main()

