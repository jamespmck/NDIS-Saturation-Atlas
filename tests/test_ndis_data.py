from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from ndis_data import (  # noqa: E402
    BASE_FORECAST_METRICS,
    build_one_quarter_forecast,
    forecast_summary,
    load_canonical,
    metric_coverage,
    next_financial_quarter,
    select_forecast_models,
    service_rows,
)


def test_canonical_database_has_complete_latest_dashboard_slice() -> None:
    frame, audit = load_canonical()
    assert audit.latest_quarter == "FY2026-27 Q1"
    assert audit.quarter_count == 16
    assert frame.quarter_end_date.min()==pd.Timestamp('2022-12-31')
    assert audit.latest_service_area_rows == 80
    assert audit.latest_national_rows == 1
    warning_text = " | ".join(audit.warnings)
    assert "remoteness is withheld or not validated" not in warning_text
    latest=frame.loc[frame.quarter.eq(audit.latest_quarter)]
    assert latest.loc[latest.geography_level.eq('NDIS service area'), 'remoteness_benchmark_status'].str.startswith('validated').all()
    assert "lower-bound totals" in warning_text
    assert "national funded plans exceed the service-area sum" in warning_text
    assert "national rolling-12-month payments exceed the service-area sum" in warning_text
    assert len(frame) == 1299
    assert not frame.duplicated(['quarter','ndis_service_area']).any()
    historical_territories=frame.loc[frame.ndis_service_area.eq('Other Territories')]
    assert len(historical_territories)==3
    assert historical_territories.quarter_end_date.max() < frame.quarter_end_date.max()


def test_next_financial_quarter_rolls_to_new_financial_year() -> None:
    label, quarter_end = next_financial_quarter(pd.Timestamp("2026-06-30"))
    assert label == "FY2026-27 Q1"
    assert str(quarter_end.date()) == "2026-09-30"


def test_forecasts_select_models_from_available_rolling_origins() -> None:
    frame, _ = load_canonical()
    selections, predictions = select_forecast_models(frame)

    assert set(selections["metric"]) == set(BASE_FORECAST_METRICS)
    assert selections["backtest_origins"].ge(3).all()
    assert selections["backtest_errors"].ge(3).all()
    assert not predictions.empty
    assert predictions["target_date"].nunique() == selections["backtest_origins"].max()
    assert selections["selection_basis"].str.contains("Persistence|Selected automatically").all()


def test_forecasts_are_coherent_and_include_explicit_national_series() -> None:
    frame, _ = load_canonical()
    forecast = build_one_quarter_forecast(frame)
    assert len(forecast) == 81 * 6
    assert 'Other Territories' not in set(forecast.ndis_service_area)
    assert forecast.latest_actual_quarter.eq('FY2026-27 Q1').all()
    assert forecast["forecast_quarter"].unique().tolist() == ["FY2026-27 Q2"]
    assert forecast.loc[forecast["geography_level"].eq("National"), "ndis_service_area"].eq("Australia").all()

    future = forecast.pivot(index=["geography_level", "ndis_service_area"], columns="metric", values="forecast")
    populations = forecast.loc[forecast["metric"].eq("funded_plans_count")].set_index(
        ["geography_level", "ndis_service_area"]
    )["population_2025_erp"]
    valid_population = populations.gt(0)
    expected_rate = future.loc[valid_population, "funded_plans_count"] / populations.loc[valid_population] * 1000
    assert np.allclose(future.loc[valid_population, "funded_plans_per_1000"], expected_rate)

    expected_payment_per_plan = future["service_area_payment_amount"] / future["funded_plans_count"]
    assert np.allclose(future["payment_amount_per_funded_plan"], expected_payment_per_plan, equal_nan=True)

    summary = forecast_summary(forecast, service_rows(frame)).set_index("metric")
    national = forecast.loc[forecast["geography_level"].eq("National")].set_index("metric")
    assert np.allclose(summary["forecast"], national.loc[summary.index, "forecast"], equal_nan=True)
    assert pd.notna(summary.loc["service_area_payment_amount", "forecast"])
    assert summary.loc["service_area_payment_amount", "local_history_points"] == 9
    assert "insufficient local history" not in summary.loc["service_area_payment_amount", "forecast_status"]
    assert summary["independent_validation_origins"].eq(0).all()
    assert summary["evaluation_basis"].str.contains("No independent post-selection validation").all()


def test_forecast_ranges_are_descriptive_and_backed_by_historical_errors() -> None:
    frame, _ = load_canonical()
    forecast = build_one_quarter_forecast(frame)
    ranged = forecast.dropna(subset=["forecast", "forecast_low", "forecast_high"])

    assert not ranged.empty
    assert ranged["forecast_low"].le(ranged["forecast_high"]).all()
    assert ranged["interval_label"].str.contains("not a confidence interval").all()
    assert ranged["backtest_origins"].ge(3).all()
    assert ranged["backtest_errors"].ge(3).all()
    service_ranges = ranged.loc[ranged["geography_level"].eq("NDIS service area")]
    assert service_ranges["interval_label"].str.contains("this service area's").all()

    national_payment = forecast.loc[
        forecast["geography_level"].eq("National")
        & forecast["metric"].eq("service_area_payment_amount")
    ].iloc[0]
    assert national_payment["backtest_origins"] == 5
    assert pd.notna(national_payment["forecast_low"])
    assert pd.notna(national_payment["forecast_high"])
    assert "not independently validated" in national_payment["interval_label"]


def test_short_history_uses_explicit_persistence_fallback_without_validation_claim() -> None:
    frame, _ = load_canonical()
    national = frame.geography_level.eq('National')
    first_dates = sorted(frame.loc[national & frame.service_area_payment_amount.notna(), "quarter_end_date"].unique())[:3]
    short = frame.loc[frame["quarter_end_date"].isin(first_dates)].copy()
    selections, predictions = select_forecast_models(short)

    assert predictions.empty
    assert selections["selected_model"].eq("Persistence").all()
    assert selections["backtest_origins"].eq(0).all()
    assert selections["selection_basis"].str.contains("fewer than three").all()
    forecast=build_one_quarter_forecast(short)
    payment=forecast.loc[forecast.geography_level.eq('National') & forecast.metric.eq('service_area_payment_amount')].iloc[0]
    assert payment.local_history_points==3
    assert 'insufficient local history' in payment.forecast_status
    assert pd.isna(payment.forecast_low) and pd.isna(payment.forecast_high)


def test_quarantined_population_is_withheld_and_does_not_generate_rate_forecasts(tmp_path) -> None:
    frame, _ = load_canonical()
    area = frame.loc[frame.geography_level.eq('NDIS service area'), 'ndis_service_area'].iloc[0]
    mask = frame.ndis_service_area.eq(area)
    frame.loc[mask, 'population_denominator_status'] = 'quarantined_incomplete_lga_match'
    path = tmp_path / 'quarantined.csv'
    frame.to_csv(path, index=False)
    loaded, audit = load_canonical(path)
    withheld = loaded.loc[loaded.ndis_service_area.eq(area)]
    assert withheld.population_2025_erp.isna().all()
    assert withheld.funded_plans_per_1000.isna().all()
    assert audit.quarantined_population_rows >= 1
    dates = sorted(loaded.quarter_end_date.unique())[:3]
    forecast = build_one_quarter_forecast(loaded.loc[loaded.quarter_end_date.isin(dates)])
    rate = forecast.loc[forecast.ndis_service_area.eq(area) & forecast.metric.eq('funded_plans_per_1000')].iloc[0]
    assert pd.isna(rate.forecast)
    assert pd.isna(rate.forecast_low) and pd.isna(rate.forecast_high)
    assert 'denominator withheld' in rate.forecast_status


def test_unexplained_missing_population_fails_closed(tmp_path) -> None:
    frame, _ = load_canonical()
    index = frame.loc[frame.geography_level.eq('National')].index[-1]
    frame.loc[index, 'population_2025_erp'] = np.nan
    frame.loc[index, 'population_denominator_status'] = 'national_abs_2025_erp'
    path = tmp_path / 'unexplained.csv'
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match='without an explicit quarantined_ status'):
        load_canonical(path)


def test_metric_coverage_reports_real_gaps_and_source_history() -> None:
    frame, _ = load_canonical()
    actual=metric_coverage(frame,'Australia',['providers_per_1000_plans','service_area_payment_amount']).set_index('metric')
    assert actual.loc['providers_per_1000_plans','reported_snapshots']==10
    assert actual.loc['service_area_payment_amount','reported_snapshots']==9
    assert actual.loc['service_area_payment_amount','first_reported_quarter']=='FY2024-25 Q1'
    # Deliberately sparse evidence still reports the gaps, even after backfill.
    dates=sorted(frame.quarter_end_date.unique())
    national=frame.geography_level.eq('National')
    first_provider=frame.loc[national&frame.active_provider_count_quarter.notna(),'quarter_end_date'].min()
    frame.loc[national & ~frame.quarter_end_date.isin([first_provider,*dates[-2:]]),'active_provider_count_quarter']=np.nan
    frame.loc[national & ~frame.quarter_end_date.isin(dates[-2:]),'service_area_payment_amount']=np.nan
    coverage = metric_coverage(frame, 'Australia', ['providers_per_1000_plans', 'service_area_payment_amount']).set_index('metric')
    providers = coverage.loc['providers_per_1000_plans']
    payments = coverage.loc['service_area_payment_amount']
    assert providers.reported_snapshots == 3 and providers.total_snapshots == 16
    assert providers.coverage_label == '3/16 snapshots'
    assert 'FY2024-25 Q1' in providers.missing_quarters
    assert payments.reported_snapshots == 2
    assert payments.first_reported_quarter == 'FY2025-26 Q4'
    assert 'reported snapshots' in providers.source_history
    assert providers.source_periods >= 2


def test_missing_latest_value_is_not_forecast_from_a_stale_observation() -> None:
    frame, _ = load_canonical()
    national = frame.geography_level.eq('National')
    dates = sorted(frame.loc[national & frame.service_area_payment_amount.notna(), 'quarter_end_date'].unique())[:3]
    short = frame.loc[frame.quarter_end_date.isin(dates)].copy()
    mask = short.geography_level.eq('National') & short.quarter_end_date.eq(dates[-1])
    short.loc[mask, 'mean_plan_funding'] = np.nan
    forecast = build_one_quarter_forecast(short)
    row = forecast.loc[forecast.geography_level.eq('National') & forecast.metric.eq('mean_plan_funding')].iloc[0]
    assert pd.isna(row.forecast)
    assert 'latest observation not reported' in row.forecast_status
    assert row.last_reported_quarter == frame.loc[
        national & frame.quarter_end_date.eq(dates[-2]), 'quarter'
    ].iloc[0]
