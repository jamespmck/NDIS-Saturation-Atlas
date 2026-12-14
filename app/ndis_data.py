from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CANONICAL_DATA_PATH = PROJECT_ROOT / "data" / "published" / "master_ndis_service_area_quarter.csv"

REQUIRED_COLUMNS = {
    "quarter",
    "quarter_end_date",
    "geography_level",
    "ndis_service_area",
    "state_acronym",
    "remoteness_category",
    "population_2025_erp",
    "funded_plans_count",
    "funded_plans_per_1000",
    "mean_plan_funding",
    "mean_plan_utilisation",
    "service_area_payment_amount",
    "payment_amount_per_funded_plan",
    "active_provider_count_quarter",
    "funded_plans_per_active_provider_quarter",
    "source_release_date",
    "source_status",
    "data_quality_flag",
    "is_latest_release",
}

NUMERIC_COLUMNS = [
    "population_2025_erp",
    "funded_plans_count",
    "funded_plans_per_1000",
    "mean_plan_funding",
    "mean_plan_utilisation",
    "service_area_payment_amount",
    "payment_amount_per_funded_plan",
    "active_provider_count_quarter",
    "funded_plans_per_active_provider_quarter",
]

BASE_FORECAST_METRICS = (
    "funded_plans_count",
    "mean_plan_utilisation",
    "mean_plan_funding",
    "service_area_payment_amount",
)

FORECAST_CANDIDATES = {
    "funded_plans_count": ("Persistence", "Pooled growth", "Mean change 3"),
    "mean_plan_utilisation": ("Persistence", "Mean change 3"),
    "mean_plan_funding": ("Persistence", "Mean change 3"),
    "service_area_payment_amount": ("Persistence", "Pooled growth", "Mean change 3"),
}

# Backwards-compatible description used by the app's method table.  Winners are
# deliberately not hard-coded: build_one_quarter_forecast selects them again
# whenever the canonical file content changes.
FORECAST_MODELS = {
    metric: "Automatically selected from rolling one-quarter backtests"
    for metric in (
        "funded_plans_count", "funded_plans_per_1000", "mean_plan_utilisation",
        "mean_plan_funding", "service_area_payment_amount", "payment_amount_per_funded_plan",
    )
}

MIN_FORECAST_HISTORY = 4
MIN_BACKTEST_ORIGINS = 3
MIN_IMPROVEMENT_OVER_PERSISTENCE = 0.05

METRIC_LABELS = {
    "funded_plans_count": "Funded plans",
    "funded_plans_per_1000": "Funded plans per 1,000 residents",
    "mean_plan_utilisation": "Mean plan utilisation",
    "mean_plan_funding": "Mean plan funding",
    "service_area_payment_amount": "Payments (rolling 12 months)",
    "payment_amount_per_funded_plan": "Payments per funded plan (rolling 12 months)",
    "active_provider_count_quarter": "Active providers",
    "funded_plans_per_active_provider_quarter": "Funded plans per active provider",
}


@dataclass(frozen=True)
class DataAudit:
    path: Path
    fingerprint: str
    row_count: int
    quarter_count: int
    service_area_count: int
    latest_quarter: str
    latest_quarter_end: pd.Timestamp
    latest_release_date: str
    latest_service_area_rows: int
    latest_national_rows: int
    duplicate_keys: int
    warnings: tuple[str, ...]
    quarantined_population_rows: int = 0


def file_fingerprint(path: Path = CANONICAL_DATA_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def load_canonical(path: Path = CANONICAL_DATA_PATH) -> tuple[pd.DataFrame, DataAudit]:
    if not path.exists():
        raise FileNotFoundError(f"Canonical database not found: {path}")

    frame = pd.read_csv(path, low_memory=False)
    missing = sorted(REQUIRED_COLUMNS.difference(frame.columns))
    if missing:
        raise ValueError("Canonical database is missing required columns: " + ", ".join(missing))

    frame["quarter_end_date"] = pd.to_datetime(frame["quarter_end_date"], errors="coerce")
    if frame["quarter_end_date"].isna().any():
        raise ValueError("Canonical database contains an invalid quarter_end_date.")
    for column in NUMERIC_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    # A withheld denominator is an intentional missing value, not zero. Keep
    # every dependent local rate missing even when an older CSV retained it.
    denominator_status = frame.get("population_denominator_status", pd.Series("", index=frame.index)).fillna("").astype(str)
    quarantined = denominator_status.str.startswith("quarantined_")
    local_rate_columns = [column for column in frame if column.startswith(("funded_plans_per_1000", "baseline_funded_plans_per_1000"))]
    frame.loc[quarantined, ["population_2025_erp", *local_rate_columns]] = np.nan
    unexpected_population = ~quarantined & (frame["population_2025_erp"].isna() | frame["population_2025_erp"].le(0))
    if unexpected_population.any():
        raise ValueError(f"Canonical database contains {int(unexpected_population.sum())} missing or non-positive population denominators without an explicit quarantined_ status.")

    national_mask = frame["geography_level"].eq("National") | frame["ndis_service_area"].eq("Australia")
    frame["geography_level"] = np.where(national_mask, "National", "NDIS service area")
    frame["map_key"] = frame["ndis_service_area"].where(~national_mask, "ALL")
    frame["service_area_state_label"] = np.where(
        national_mask,
        "Australia",
        frame["ndis_service_area"].astype(str) + " (" + frame["state_acronym"].fillna("").astype(str) + ")",
    )
    frame = frame.sort_values(["quarter_end_date", "geography_level", "ndis_service_area"]).reset_index(drop=True)

    duplicates = int(frame.duplicated(["quarter", "ndis_service_area"]).sum())
    latest_date = frame["quarter_end_date"].max()
    latest = frame.loc[frame["quarter_end_date"].eq(latest_date)]
    latest_services = latest.loc[latest["geography_level"].eq("NDIS service area")]
    latest_national = latest.loc[latest["geography_level"].eq("National")]
    warnings: list[str] = []
    if duplicates:
        warnings.append(f"{duplicates} duplicate quarter–service area keys")
    if len(latest_services) != 80:
        warnings.append(f"latest quarter has {len(latest_services)} service areas; expected 80")
    if len(latest_national) != 1:
        warnings.append(f"latest quarter has {len(latest_national)} national rows; expected 1")
    if latest_services["funded_plans_count"].isna().any():
        warnings.append("latest quarter contains missing funded-plan counts")
    nonnegative_columns = [
        "population_2025_erp", "funded_plans_count", "funded_plans_per_1000",
        "mean_plan_funding", "service_area_payment_amount", "payment_amount_per_funded_plan",
        "active_provider_count_quarter", "funded_plans_per_active_provider_quarter",
    ]
    negative_cells = int(sum(frame[column].lt(0).sum() for column in nonnegative_columns))
    if negative_cells:
        warnings.append(f"{negative_cells} values expected to be non-negative are negative")
    invalid_utilisation = int((frame["mean_plan_utilisation"].lt(0) | frame["mean_plan_utilisation"].gt(100)).sum())
    if invalid_utilisation:
        warnings.append(f"{invalid_utilisation} mean-utilisation values fall outside 0-100%")
    latest_denominator_status = latest_services.get("population_denominator_status", pd.Series("", index=latest_services.index)).fillna("").astype(str)
    quarantined_latest = int(latest_denominator_status.str.startswith("quarantined_").sum())
    if quarantined_latest:
        warnings.append(f"population denominators and population-derived rates are intentionally withheld for {quarantined_latest} service areas pending geography validation")

    valid_population = frame["population_2025_erp"].gt(0) & frame["funded_plans_count"].notna()
    expected_rate = frame.loc[valid_population, "funded_plans_count"] / frame.loc[valid_population, "population_2025_erp"] * 1000
    rate_error = (frame.loc[valid_population, "funded_plans_per_1000"] - expected_rate).abs()
    if rate_error.gt(1e-5).any():
        warnings.append(f"{int(rate_error.gt(1e-5).sum())} funded-plans-per-1,000 values fail the arithmetic identity check")
    valid_payments = frame["funded_plans_count"].gt(0) & frame["service_area_payment_amount"].notna()
    expected_payment_rate = frame.loc[valid_payments, "service_area_payment_amount"] / frame.loc[valid_payments, "funded_plans_count"]
    payment_rate_error = (frame.loc[valid_payments, "payment_amount_per_funded_plan"] - expected_payment_rate).abs()
    if payment_rate_error.gt(0.01).any():
        warnings.append(f"{int(payment_rate_error.gt(0.01).sum())} payments-per-plan values fail the arithmetic identity check")

    remoteness_unavailable = latest_services["remoteness_category"].fillna("Not provided").astype(str).str.strip().str.lower().isin(
          {"", "not provided", "not validated", "not classified", "withheld", "missing", "unknown"}
    )
    if remoteness_unavailable.any():
        warnings.append(f"latest quarter remoteness is withheld or not validated for {int(remoteness_unavailable.sum())} service areas")
    warnings.append("latest rolling-12-month payment amounts are lower-bound totals because suppressed published item values are excluded")

    if len(latest_national) == 1:
        national_row = latest_national.iloc[0]
        plan_residual = float(national_row["funded_plans_count"] - latest_services["funded_plans_count"].sum(min_count=1))
        payment_residual = float(national_row["service_area_payment_amount"] - latest_services["service_area_payment_amount"].sum(min_count=1))
        if abs(plan_residual) > 0.5:
            warnings.append(f"latest national funded plans exceed the service-area sum by {plan_residual:,.0f}")
        if abs(payment_residual) > 0.5:
            warnings.append(f"latest national rolling-12-month payments exceed the service-area sum by ${payment_residual:,.0f}")

    audit = DataAudit(
        path=path,
        fingerprint=file_fingerprint(path),
        row_count=len(frame),
        quarter_count=int(frame["quarter"].nunique()),
        service_area_count=int(frame.loc[frame["geography_level"].eq("NDIS service area"), "ndis_service_area"].nunique()),
        latest_quarter=str(latest["quarter"].iloc[0]),
        latest_quarter_end=latest_date,
        latest_release_date=str(latest["source_release_date"].dropna().iloc[0]) if latest["source_release_date"].notna().any() else "Not recorded",
        latest_service_area_rows=len(latest_services),
        latest_national_rows=len(latest_national),
        duplicate_keys=duplicates,
        warnings=tuple(warnings),
        quarantined_population_rows=quarantined_latest,
    )
    return frame, audit


def service_rows(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.loc[frame["geography_level"].eq("NDIS service area")].copy()


def national_rows(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.loc[frame["geography_level"].eq("National")].copy()


def metric_coverage(frame: pd.DataFrame, area: str | None = None, metrics: list[str] | None = None) -> pd.DataFrame:
    """Reported snapshots and source history, preserving gaps and source changes.

    This reports availability, not certification of an inherited source. Ratios
    require both their numerator and denominator in the same snapshot.
    """
    data = frame.loc[frame.ndis_service_area.eq(area)].copy() if area is not None else frame.copy()
    labels = {**METRIC_LABELS, "providers_per_1000_plans": "Providers per 1,000 funded plans"}
    chosen = list(metrics) if metrics is not None else list(METRIC_LABELS)
    if "providers_per_1000_plans" in chosen:
        data["providers_per_1000_plans"] = data.active_provider_count_quarter / data.funded_plans_count.where(data.funded_plans_count.gt(0)) * 1000
    unknown = [metric for metric in chosen if metric not in data]
    if unknown:
        raise ValueError("Coverage requested for unavailable metrics: " + ", ".join(unknown))
    records = []
    for (level, name), history in data.groupby(["geography_level", "ndis_service_area"], sort=True):
        history = history.sort_values("quarter_end_date")
        sources = history.get("source_status", pd.Series("Not recorded", index=history.index)).fillna("Not recorded")
        for metric in chosen:
            values = pd.to_numeric(history[metric], errors="coerce")
            reported = values.notna() & np.isfinite(values)
            available = history.loc[reported]
            source_parts = []
            for source in sources.drop_duplicates():
                source_rows = sources.eq(source)
                source_parts.append(f"{source}: {int((reported & source_rows).sum())}/{int(source_rows.sum())} reported snapshots")
            records.append({
                "geography_level": level, "ndis_service_area": name, "metric": metric,
                "metric_label": labels.get(metric, metric), "reported_snapshots": int(reported.sum()),
                "total_snapshots": len(history), "coverage_label": f"{int(reported.sum())}/{len(history)} snapshots",
                "first_reported_quarter": str(available.quarter.iloc[0]) if len(available) else None,
                "latest_reported_quarter": str(available.quarter.iloc[-1]) if len(available) else None,
                "missing_quarters": ", ".join(history.loc[~reported, "quarter"].astype(str)),
                "source_history": "; ".join(source_parts), "source_periods": int(sources.nunique()),
            })
    return pd.DataFrame.from_records(records)


def next_financial_quarter(latest_end: pd.Timestamp) -> tuple[str, pd.Timestamp]:
    next_end = latest_end + pd.offsets.QuarterEnd(startingMonth=6)
    month_to_q = {9: 1, 12: 2, 3: 3, 6: 4}
    q = month_to_q[next_end.month]
    start_year = next_end.year if next_end.month >= 7 else next_end.year - 1
    label = f"FY{start_year}-{str(start_year + 1)[-2:]} Q{q}"
    return label, next_end


def _clip_prediction(value: float, metric: str) -> float:
    if not np.isfinite(value):
        return np.nan
    value = max(0.0, float(value))
    return min(100.0, value) if metric == "mean_plan_utilisation" else value


def _paired_pooled_growth(training: pd.DataFrame, metric: str) -> float:
    dates = sorted(training["quarter_end_date"].dropna().unique())
    if len(dates) < 2:
        return 0.0
    earlier_date, later_date = dates[-2], dates[-1]
    paired = training.loc[
        training["quarter_end_date"].isin([earlier_date, later_date]),
        ["ndis_service_area", "quarter_end_date", metric],
    ].pivot(index="ndis_service_area", columns="quarter_end_date", values=metric).dropna()
    if paired.empty:
        return 0.0
    earlier = float(paired[earlier_date].sum())
    later = float(paired[later_date].sum())
    return later / earlier - 1.0 if earlier else 0.0


def _predict_history(history: pd.DataFrame, metric: str, model: str, pooled_growth: float) -> float:
    values = history.sort_values("quarter_end_date")[metric].dropna().astype(float)
    if values.empty:
        return np.nan
    latest = float(values.iloc[-1])
    if model == "Persistence":
        return _clip_prediction(latest, metric)
    if model == "Pooled growth":
        return _clip_prediction(latest * (1.0 + pooled_growth), metric)
    if model == "Mean change 3" and len(values) >= 4:
        return _clip_prediction(latest + float(values.diff().dropna().tail(3).mean()), metric)
    return np.nan


def _rolling_predictions(services: pd.DataFrame) -> pd.DataFrame:
    dates = sorted(services["quarter_end_date"].dropna().unique())
    records: list[dict[str, object]] = []
    for target_date in dates[MIN_FORECAST_HISTORY:]:
        training = services.loc[services["quarter_end_date"].lt(target_date)]
        actuals = services.loc[services["quarter_end_date"].eq(target_date)]
        histories = list(training.groupby("ndis_service_area", sort=False))
        for metric in BASE_FORECAST_METRICS:
            pooled_growth = _paired_pooled_growth(training, metric)
            actual_by_area = actuals.set_index("ndis_service_area")[metric]
            for model in FORECAST_CANDIDATES[metric]:
                for area, group in histories:
                    if area not in actual_by_area.index or pd.isna(actual_by_area.loc[area]):
                        continue
                    prediction = _predict_history(group, metric, model, pooled_growth)
                    if not np.isfinite(prediction):
                        continue
                    actual = float(actual_by_area.loc[area])
                    records.append(
                        {
                            "target_date": pd.Timestamp(target_date),
                            "ndis_service_area": area,
                            "metric": metric,
                            "model": model,
                            "actual": actual,
                            "forecast": prediction,
                            "error": prediction - actual,
                            "absolute_error": abs(prediction - actual),
                        }
                    )
    return pd.DataFrame.from_records(
        records,
        columns=["target_date", "ndis_service_area", "metric", "model", "actual", "forecast", "error", "absolute_error"],
    )


def select_forecast_models(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Select simple models using equal-weight rolling one-quarter origins.

    Persistence is retained unless an alternative reduces mean origin-level
    WAPE by at least five per cent.  Fewer than three origins is explicitly
    treated as insufficient evidence and always falls back to persistence.
    """
    services = service_rows(frame).sort_values(["ndis_service_area", "quarter_end_date"])
    predictions = _rolling_predictions(services)
    rows: list[dict[str, object]] = []
    for metric in BASE_FORECAST_METRICS:
        metric_predictions = predictions.loc[predictions["metric"].eq(metric)] if not predictions.empty else pd.DataFrame()
        candidates: list[dict[str, object]] = []
        for model in FORECAST_CANDIDATES[metric]:
            subset = metric_predictions.loc[metric_predictions["model"].eq(model)] if not metric_predictions.empty else pd.DataFrame()
            fold_scores: list[float] = []
            if not subset.empty:
                for _, fold in subset.groupby("target_date"):
                    denominator = float(fold["actual"].abs().sum())
                    if denominator:
                        fold_scores.append(float(fold["absolute_error"].sum() / denominator))
            candidates.append(
                {
                    "model": model,
                    "mean_origin_wape": float(np.mean(fold_scores)) if fold_scores else np.nan,
                    "backtest_origins": len(fold_scores),
                    "backtest_errors": len(subset),
                }
            )
        scores = pd.DataFrame(candidates)
        persistence = scores.loc[scores["model"].eq("Persistence")].iloc[0]
        eligible = scores.loc[scores["backtest_origins"].ge(MIN_BACKTEST_ORIGINS) & scores["mean_origin_wape"].notna()]
        selected = persistence
        basis = "Persistence fallback: fewer than three rolling backtest origins."
        if int(persistence["backtest_origins"]) >= MIN_BACKTEST_ORIGINS and not eligible.empty:
            best = eligible.sort_values(["mean_origin_wape", "model"]).iloc[0]
            persistence_wape = float(persistence["mean_origin_wape"])
            improvement = 1.0 - float(best["mean_origin_wape"]) / persistence_wape if persistence_wape else 0.0
            if best["model"] != "Persistence" and improvement >= MIN_IMPROVEMENT_OVER_PERSISTENCE:
                selected = best
                basis = f"Selected automatically: {improvement:.1%} lower mean rolling-origin WAPE than persistence."
            else:
                basis = "Persistence retained: no candidate improved mean rolling-origin WAPE by at least 5%."
        rows.append(
            {
                "metric": metric,
                "selected_model": selected["model"],
                "mean_origin_wape": selected["mean_origin_wape"],
                "backtest_origins": int(selected["backtest_origins"]),
                "backtest_errors": int(selected["backtest_errors"]),
                "selection_basis": basis,
            }
        )
    return pd.DataFrame(rows), predictions


def _selected_error_ranges(
    frame: pd.DataFrame,
    selections: pd.DataFrame,
    predictions: pd.DataFrame,
) -> pd.DataFrame:
    if predictions.empty:
        return pd.DataFrame()
    selection_map = selections.set_index("metric")["selected_model"].to_dict()
    selected = predictions.merge(selections[["metric", "selected_model"]], left_on=["metric", "model"], right_on=["metric", "selected_model"], how="inner")
    error_rows = selected[["target_date", "ndis_service_area", "metric", "actual", "forecast", "error"]].copy()
    error_rows["geography_level"] = "NDIS service area"

    services = service_rows(frame).sort_values("quarter_end_date")
    national = national_rows(frame).sort_values("quarter_end_date")
    national_dates = sorted(national["quarter_end_date"].dropna().unique())
    national_effective_models: dict[str, str] = {}
    for metric in BASE_FORECAST_METRICS:
        selected_model = str(selection_map[metric])
        if int(national[metric].notna().sum()) < MIN_FORECAST_HISTORY:
            selected_model = "Persistence"
        growth = _paired_pooled_growth(services, metric)
        prediction = _predict_history(national, metric, selected_model, growth)
        national_effective_models[metric] = selected_model if np.isfinite(prediction) else "Persistence"

    national_records: list[dict[str, object]] = []
    for target_date in national_dates[MIN_FORECAST_HISTORY:]:
        national_history = national.loc[national["quarter_end_date"].lt(target_date)]
        actual_row = national.loc[national["quarter_end_date"].eq(target_date)]
        service_history = services.loc[services["quarter_end_date"].lt(target_date)]
        if actual_row.empty:
            continue
        for metric in BASE_FORECAST_METRICS:
            actual = actual_row[metric].iloc[0]
            if pd.isna(actual):
                continue
            model = national_effective_models[metric]
            prediction = _predict_history(national_history, metric, model, _paired_pooled_growth(service_history, metric))
            if not np.isfinite(prediction):
                continue
            actual = float(actual)
            national_records.append(
                {
                    "target_date": pd.Timestamp(target_date),
                    "geography_level": "National",
                    "ndis_service_area": "Australia",
                    "metric": metric,
                    "actual": actual,
                    "forecast": prediction,
                    "error": prediction - actual,
                }
            )
    if national_records:
        error_rows = pd.concat([error_rows, pd.DataFrame.from_records(national_records)], ignore_index=True)

    plans = error_rows.loc[error_rows["metric"].eq("funded_plans_count")].rename(columns={"actual": "actual_plans", "forecast": "forecast_plans"})
    payments = error_rows.loc[error_rows["metric"].eq("service_area_payment_amount")].rename(columns={"actual": "actual_payments", "forecast": "forecast_payments"})
    keys = ["target_date", "geography_level", "ndis_service_area"]
    context = pd.concat([service_rows(frame), national_rows(frame)], ignore_index=True)[
        ["quarter_end_date", "geography_level", "ndis_service_area", "population_2025_erp"]
    ].rename(columns={"quarter_end_date": "target_date"})
    derived = plans[keys + ["actual_plans", "forecast_plans"]].merge(context, on=keys, how="left")
    valid_population = pd.to_numeric(derived["population_2025_erp"], errors="coerce").where(lambda values: values.gt(0))
    derived["actual"] = derived["actual_plans"] / valid_population * 1000
    derived["forecast"] = derived["forecast_plans"] / valid_population * 1000
    derived["metric"] = "funded_plans_per_1000"
    derived["error"] = derived["forecast"] - derived["actual"]

    per_plan = payments[keys + ["actual_payments", "forecast_payments"]].merge(
        plans[keys + ["actual_plans", "forecast_plans"]], on=keys, how="inner"
    )
    per_plan["actual"] = per_plan["actual_payments"] / per_plan["actual_plans"].where(per_plan["actual_plans"].gt(0))
    per_plan["forecast"] = per_plan["forecast_payments"] / per_plan["forecast_plans"].where(per_plan["forecast_plans"].gt(0))
    per_plan["metric"] = "payment_amount_per_funded_plan"
    per_plan["error"] = per_plan["forecast"] - per_plan["actual"]

    all_errors = pd.concat(
        [
            error_rows[[*keys, "metric", "actual", "forecast", "error"]],
            derived[[*keys, "metric", "actual", "forecast", "error"]],
            per_plan[[*keys, "metric", "actual", "forecast", "error"]],
        ],
        ignore_index=True,
    ).dropna(subset=["error", "actual"])
    all_errors["relative_error"] = all_errors["error"] / all_errors["actual"].abs().where(all_errors["actual"].ne(0))
    ranges = (
        all_errors.groupby(["geography_level", "ndis_service_area", "metric"], as_index=False)
        .agg(
            historical_error_p10=("error", lambda values: float(values.quantile(0.10))),
            historical_error_p90=("error", lambda values: float(values.quantile(0.90))),
            historical_relative_error_p10=("relative_error", lambda values: float(values.dropna().quantile(0.10))),
            historical_relative_error_p90=("relative_error", lambda values: float(values.dropna().quantile(0.90))),
            backtest_errors=("error", "size"),
            backtest_origins=("target_date", "nunique"),
        )
    )
    insufficient = ranges["backtest_origins"].lt(MIN_BACKTEST_ORIGINS)
    range_columns = [
        "historical_error_p10", "historical_error_p90",
        "historical_relative_error_p10", "historical_relative_error_p90",
    ]
    ranges.loc[insufficient, range_columns] = np.nan
    ranges["range_scope"] = np.where(
        ranges["geography_level"].eq("National"),
        "national rolling-origin errors",
        "this service area's rolling-origin errors",
    )
    return ranges


def build_one_quarter_forecast(frame: pd.DataFrame) -> pd.DataFrame:
    services = service_rows(frame).sort_values(["ndis_service_area", "quarter_end_date"])
    if services.empty:
        return pd.DataFrame()
    dates = sorted(services["quarter_end_date"].dropna().unique())
    if len(dates) < 2:
        raise ValueError("At least two actual quarters are required to build forecasts.")

    selections, backtests = select_forecast_models(frame)
    errors = _selected_error_ranges(frame, selections, backtests)
    selection_map = selections.set_index("metric").to_dict(orient="index")
    error_map = errors.set_index(["geography_level", "ndis_service_area", "metric"]).to_dict(orient="index") if not errors.empty else {}
    latest_date = pd.Timestamp(dates[-1])
    forecast_quarter, forecast_end = next_financial_quarter(latest_date)
    service_growth = {metric: _paired_pooled_growth(services, metric) for metric in BASE_FORECAST_METRICS}
    geographies = pd.concat([services, national_rows(frame)], ignore_index=True, sort=False)

    wide_records: list[dict[str, object]] = []
    for (level, area), group in geographies.groupby(["geography_level", "ndis_service_area"], sort=True):
        group = group.sort_values("quarter_end_date")
        latest_row = group.loc[group["quarter_end_date"].idxmax()]
        # Retired geographic labels remain in history, but are not current
        # observations for a projection from the latest national snapshot.
        if pd.Timestamp(latest_row['quarter_end_date']) != latest_date:
            continue
        record: dict[str, object] = {
            "geography_level": level,
            "ndis_service_area": area,
            "state_acronym": latest_row["state_acronym"],
            "remoteness_category": latest_row["remoteness_category"],
            "population_2025_erp": latest_row["population_2025_erp"],
            "latest_actual_quarter": latest_row["quarter"],
        }
        for metric in BASE_FORECAST_METRICS:
            model = str(selection_map[metric]["selected_model"])
            if pd.isna(latest_row[metric]):
                prediction = np.nan
                effective_model = "Unavailable (latest snapshot not reported)"
            elif int(group[metric].notna().sum()) < MIN_FORECAST_HISTORY:
                prediction = _predict_history(group, metric, "Persistence", service_growth[metric])
                effective_model = "Persistence (insufficient local history for selected model)"
            else:
                prediction = _predict_history(group, metric, model, service_growth[metric])
                effective_model = model
                if not np.isfinite(prediction):
                    prediction = _predict_history(group, metric, "Persistence", service_growth[metric])
                    effective_model = "Persistence (insufficient local history for selected model)"
            record[metric] = prediction
            record[f"{metric}__model"] = effective_model
        population = float(record["population_2025_erp"]) if pd.notna(record["population_2025_erp"]) and float(record["population_2025_erp"]) > 0 else np.nan
        plans = float(record["funded_plans_count"]) if pd.notna(record["funded_plans_count"]) else np.nan
        payments = float(record["service_area_payment_amount"]) if pd.notna(record["service_area_payment_amount"]) else np.nan
        record["funded_plans_per_1000"] = plans / population * 1000 if np.isfinite(plans) and np.isfinite(population) else np.nan
        record["payment_amount_per_funded_plan"] = payments / plans if np.isfinite(payments) and np.isfinite(plans) and plans > 0 else np.nan
        wide_records.append(record)

    future = pd.DataFrame.from_records(wide_records)
    records: list[dict[str, object]] = []
    derived_sources = {
        "funded_plans_per_1000": "Derived from forecast funded plans and the fixed 2025 ERP denominator",
        "payment_amount_per_funded_plan": "Derived from forecast payments and forecast funded plans",
    }
    metric_order = [
        "funded_plans_count", "funded_plans_per_1000", "mean_plan_utilisation",
        "mean_plan_funding", "service_area_payment_amount", "payment_amount_per_funded_plan",
    ]
    for _, future_row in future.iterrows():
        history = geographies.loc[
            geographies["geography_level"].eq(future_row["geography_level"])
            & geographies["ndis_service_area"].eq(future_row["ndis_service_area"])
        ].sort_values("quarter_end_date")
        latest_row = history.iloc[-1]
        for metric in metric_order:
            forecast = future_row[metric]
            latest_value = pd.to_numeric(pd.Series([latest_row[metric]]), errors="coerce").iloc[0]
            selection_metric = metric if metric in BASE_FORECAST_METRICS else None
            if selection_metric:
                details = selection_map[selection_metric]
                model = str(future_row[f"{selection_metric}__model"])
                selection_basis = str(details["selection_basis"])
                if model.startswith("Persistence (insufficient"):
                    selection_basis += " Persistence was used for this geography because the selected model lacked four reported observations."
            else:
                if metric == "funded_plans_per_1000":
                    model = f"{derived_sources[metric]}; funded-plans model: {future_row['funded_plans_count__model']}"
                else:
                    model = (
                        f"{derived_sources[metric]}; payments model: {future_row['service_area_payment_amount__model']}; "
                        f"funded-plans model: {future_row['funded_plans_count__model']}"
                    )
                selection_basis = "Derived coherently; no separate model was fitted."
            if selection_metric:
                history_points = int(history[selection_metric].notna().sum())
                reported_history = history.loc[history[selection_metric].notna()]
            elif metric == "funded_plans_per_1000":
                reported_history = history.loc[history["funded_plans_per_1000"].notna()]
                history_points = len(reported_history)
            else:
                reported_history = history.loc[history["funded_plans_count"].gt(0) & history["service_area_payment_amount"].notna()]
                history_points = len(reported_history)
            if selection_metric and model.startswith("Persistence (insufficient"):
                selection_basis = f"Insufficient local history ({history_points} reported snapshots); latest reported value carried forward. Model-selection results from other geographies do not validate this baseline."
            if pd.isna(forecast):
                forecast_status = "Unavailable: population denominator withheld" if metric == "funded_plans_per_1000" and pd.isna(future_row.population_2025_erp) else "Unavailable: required latest observation not reported"
            elif metric == "payment_amount_per_funded_plan" and history_points < MIN_FORECAST_HISTORY:
                forecast_status = "Derived baseline: insufficient payment history; payments carried forward"
            elif selection_metric and history_points < MIN_FORECAST_HISTORY:
                forecast_status = "Persistence baseline: insufficient local history; latest value carried forward"
            elif selection_metric and model.startswith("Persistence"):
                forecast_status = "Persistence baseline: latest reported value carried forward"
            else:
                forecast_status = "Experimental derived baseline" if not selection_metric else "Experimental selected-model baseline"
            error_details = error_map.get((future_row["geography_level"], future_row["ndis_service_area"], metric), {})
            error_p10 = error_details.get("historical_error_p10", np.nan)
            error_p90 = error_details.get("historical_error_p90", np.nan)
            relative_p10 = error_details.get("historical_relative_error_p10", np.nan)
            relative_p90 = error_details.get("historical_relative_error_p90", np.nan)
            low = forecast / (1.0 + relative_p90) if pd.notna(forecast) and pd.notna(relative_p90) and 1.0 + relative_p90 > 0 else np.nan
            high = forecast / (1.0 + relative_p10) if pd.notna(forecast) and pd.notna(relative_p10) and 1.0 + relative_p10 > 0 else np.nan
            low = _clip_prediction(low, metric) if pd.notna(low) else np.nan
            high = _clip_prediction(high, metric) if pd.notna(high) else np.nan
            range_origins = int(error_details.get("backtest_origins", 0))
            range_scope = str(error_details.get("range_scope", "this geography's rolling-origin errors"))
            if history_points < MIN_FORECAST_HISTORY or range_origins < MIN_BACKTEST_ORIGINS or pd.isna(forecast):
                low, high = np.nan, np.nan
            interval_label = (
                f"Descriptive historical error range from {range_scope} (10th-90th percentile); not a confidence interval; not independently validated after model selection"
                if range_origins >= MIN_BACKTEST_ORIGINS and history_points >= MIN_FORECAST_HISTORY and pd.notna(forecast)
                else f"No historical error range: fewer than {MIN_BACKTEST_ORIGINS} comparable rolling backtest origins for this geography and effective model"
            )
            if pd.isna(forecast):
                interval_label = "No historical error range: the required latest value or valid denominator is unavailable"
            change = forecast - float(latest_value) if pd.notna(forecast) and pd.notna(latest_value) else np.nan
            records.append(
                {
                    "forecast_quarter": forecast_quarter,
                    "forecast_quarter_end_date": forecast_end,
                    "geography_level": future_row["geography_level"],
                    "ndis_service_area": future_row["ndis_service_area"],
                    "state_acronym": future_row["state_acronym"],
                    "remoteness_category": future_row["remoteness_category"],
                    "population_2025_erp": future_row["population_2025_erp"],
                    "metric": metric,
                    "metric_label": METRIC_LABELS[metric],
                    "latest_actual_quarter": future_row["latest_actual_quarter"],
                    "latest_actual": latest_value,
                    "forecast": forecast,
                    "change": change,
                    "change_pct": change / float(latest_value) if pd.notna(change) and float(latest_value) != 0 else np.nan,
                    "model": model,
                    "selection_basis": selection_basis,
                    "forecast_status": forecast_status,
                    "local_history_points": history_points,
                    "last_reported_quarter": str(reported_history.quarter.iloc[-1]) if len(reported_history) else None,
                    "backtest_origins": range_origins,
                    "independent_validation_origins": 0,
                    "evaluation_basis": "Historical rolling-origin errors; candidate selection uses the same history. No independent post-selection validation has been performed.",
                    "backtest_errors": int(error_details.get("backtest_errors", 0)),
                    "historical_error_p10": error_p10,
                    "historical_error_p90": error_p90,
                    "historical_relative_error_p10": relative_p10,
                    "historical_relative_error_p90": relative_p90,
                    "forecast_low": low,
                    "forecast_high": high,
                    "interval_label": interval_label,
                }
            )
    return pd.DataFrame.from_records(records)


def forecast_summary(forecast: pd.DataFrame, latest_services: pd.DataFrame) -> pd.DataFrame:
    del latest_services  # Retained for backwards-compatible callers.
    if forecast.empty:
        return pd.DataFrame()
    if "geography_level" in forecast.columns:
        national = forecast.loc[forecast["geography_level"].eq("National")].copy()
        if not national.empty:
            return national[[
                "metric", "metric_label", "forecast", "forecast_low", "forecast_high", "model",
                "selection_basis", "backtest_origins", "backtest_errors", "interval_label", "forecast_quarter",
                "forecast_status", "local_history_points", "last_reported_quarter", "independent_validation_origins", "evaluation_basis",
            ]].reset_index(drop=True)
    raise ValueError("Forecast output does not contain an explicit National series.")
