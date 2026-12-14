from __future__ import annotations

from datetime import date
from pathlib import Path
import hashlib
import io
import json

import pandas as pd
import pytest

from src import update_ndis_master
from src.update_ndis_master import _build_release, _extract_payments, build_canonical_master, financial_quarter, validate_canonical_master


def test_financial_quarter_labels_future_release() -> None:
    assert financial_quarter(date(2026, 6, 30))[:2] == ("FY2025-26", "FY2025-26 Q4")
    assert financial_quarter(date(2026, 9, 30))[:2] == ("FY2026-27", "FY2026-27 Q1")
    assert financial_quarter(date(2027, 3, 31))[:2] == ("FY2026-27", "FY2026-27 Q3")


def test_build_release_uses_total_rows_and_item_payments(tmp_path: Path) -> None:
    plan = pd.DataFrame(
        [
            ["ALL", "ALL", "ALL", "ALL", "ALL", "80,000.00", "700"],
            ["ALL", "ACT", "ALL", "ALL", "ALL", "75,000.00", "100"],
            ["ACT", "ACT", "ALL", "ALL", "ALL", "75,000.00", "<105"],
            ["ALL", "ACT", "Autism", "ALL", "ALL", "50,000.00", "50"],
        ],
        columns=["StateCd", "SrvcDstrctNm", "DsbltyGrpNm", "AgeBnd", "SuppClass", "AvgAnlsdCmtdSuppBdgt", "ActvPrtcpnt"],
    )
    utilisation = pd.DataFrame(
        [
            ["ALL", "ALL", "ALL", "ALL", "ALL", "ALL", "74%"],
            ["ALL", "ACT", "ALL", "ALL", "ALL", "ALL", "72%"],
        ],
        columns=["StateCd", "SrvcDstrctNm", "DsbltyGrpNm", "AgeBnd", "SILorSDA", "suppclass", "Utlstn"],
    )
    payments = pd.DataFrame(
        [
            ["ACT", "Core", "01", "ALL", "ALL", "ALL", 5000],
            ["NSW", "Core", "01", "ALL", "ALL", "ALL", 4000],
            ["ALL", "Core", "01", "ALL", "Autism", "ALL", 9000],
            ["ALL", "Core", "01", "ALL", "ALL", "0 to 8", 9000],
            ["ACT", "Core", "01", "ACT", "ALL", "ALL", 700],
            ["ACT", "Core", "02", "ACT", "ALL", "ALL", 300],
            ["ACT", "ALL", "ALL", "ACT", "ALL", "ALL", 1000],
        ],
        columns=[
            "RsdsInStateCd",
            "SuppCatNm",
            "SuppItemNmbr",
            "RsdsInSrvcDstrctNm",
            "NDISDsbltyGrpNm",
            "NDIAAgeBnd",
            "PmtAmt",
        ],
    )
    providers = pd.DataFrame(
        [
            ["ALL", "ALL", "ALL", "ALL", "ALL", 50],
            ["ALL", "ACT", "ALL", "ALL", "ALL", 10],
        ],
        columns=["StateCd", "SrvcDstrctNm", "DsbltyGrpNm", "AgeBnd", "SuppClass", "PrvdrCnt"],
    )

    paths = {}
    for name, frame in {
        "participant_plan_budgets": plan,
        "plan_utilisation": utilisation,
        "payments": payments,
        "active_providers": providers,
    }.items():
        path = tmp_path / f"{name}_2026-06-30.csv"
        frame.to_csv(path, index=False)
        paths[name] = path

    result = _build_release(date(2026, 6, 30), paths).set_index("ndis_service_area")
    assert set(result.index) == {"Australia", "ACT"}
    assert result.loc["ACT", "funded_plans_count"] == 100
    assert result.loc["ACT", "service_area_payment_amount"] == 1000
    assert result.loc["Australia", "service_area_payment_amount"] == 9000
    assert result.loc["ACT", "active_provider_count_quarter"] == 10
    assert result.loc["ACT", "mean_plan_utilisation"] == 72


def test_published_canonical_master_passes_dashboard_contract() -> None:
    path = Path("data/published/master_ndis_service_area_quarter.csv")
    canonical = pd.read_csv(path, low_memory=False)
    validate_canonical_master(canonical)


def test_payment_extraction_uses_national_aggregate_and_flags_area_lower_bounds(tmp_path: Path) -> None:
    payments = pd.DataFrame(
        [
            ["Core", "ALL", "ALL", "ALL", "ALL", "ALL", "ALL", 1000],
            ["Capital", "ALL", "ALL", "ALL", "ALL", "ALL", "ALL", 200],
            ["Core", "Daily Activities", "01", "ACT", "ACT", "ALL", "ALL", 600],
            ["Core", "Daily Activities", "02", "ACT", "ACT", "ALL", "ALL", pd.NA],
        ],
        columns=[
            "SuppClass", "SuppCatNm", "SuppItemNmbr", "RsdsInStateCd", "RsdsInSrvcDstrctNm",
            "NDISDsbltyGrpNm", "NDIAAgeBnd", "PmtAmt",
        ],
    )
    path = tmp_path / "payments.csv"
    payments.to_csv(path, index=False)
    result = _extract_payments(path).set_index("ndis_service_area")
    assert result.loc["Australia", "service_area_payment_amount"] == 1200
    assert result.loc["Australia", "payment_data_status"] == "official_support_class_aggregate"
    assert result.loc["ACT", "service_area_payment_amount"] == 600
    assert result.loc["ACT", "payment_item_rows_suppressed"] == 1
    assert result.loc["ACT", "payment_data_status"] == "lower_bound_suppressed_item_amounts"


def test_canonical_build_recovers_population_and_validated_remoteness_peers() -> None:
    canonical = build_canonical_master()
    east_arnhem = canonical.loc[canonical["ndis_service_area"].eq("East Arnhem")]
    assert east_arnhem["population_2025_erp"].eq(8130).all()
    assert east_arnhem["population_denominator_status"].eq("recovered_exact_single_lga_abs_2025_erp").all()
    service_rows = canonical.loc[canonical["geography_level"].eq("NDIS service area")]
    assert service_rows.remoteness_benchmark_status.eq('validated_population_weighted_remoteness').all()
    assert service_rows.loc[service_rows.ndis_service_area.eq('ACT'), 'remoteness_category'].eq('Major Cities of Australia').all()
    latest_service_rows = service_rows.loc[service_rows['is_latest_release']]
    assert latest_service_rows.filter(like="benchmark_remoteness_").notna().all().all()
    # Earlier retained source periods have explicit payment/utilisation gaps;
    # absence is disclosed rather than filled from a later release.
    assert service_rows.filter(like="benchmark_remoteness_").isna().any().any()
    assert service_rows.remoteness_reference_year.eq(2021).all()
    assert service_rows.population_reference_year.eq(2025).all()


def test_latest_release_records_period_end_and_verified_publication_date() -> None:
    canonical = build_canonical_master()
    latest = canonical.loc[canonical["is_latest_release"]]
    assert latest["source_period_end_date"].eq("2026-09-30").all()
    assert latest["source_release_date"].eq("2026-11-16").all()


def test_validation_rejects_non_positive_population() -> None:
    canonical = build_canonical_master()
    index = canonical.index[
        canonical["is_latest_release"] & canonical["geography_level"].eq("NDIS service area")
    ][0]
    canonical.loc[index, "population_2025_erp"] = 0
    with pytest.raises(ValueError, match="population denominators"):
        validate_canonical_master(canonical)


def test_write_outputs_replaces_canonical_atomically(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    canonical = build_canonical_master()
    output = tmp_path / "master.csv"
    monkeypatch.setattr(update_ndis_master, "CANONICAL_OUTPUT", output)
    monkeypatch.setattr(update_ndis_master, "SEED_MASTER", tmp_path / "missing-seed.csv")
    update_ndis_master.write_outputs(canonical, update_compatibility=False)
    written = pd.read_csv(output, low_memory=False)
    assert len(written) == len(canonical)
    assert not list(tmp_path.glob("*.tmp"))


def test_historical_download_is_bounded_and_records_source_lineage(tmp_path, monkeypatch):
    releases = {date(2024, 3, 31): {'active_providers': 'https://example/old.csv'},
                date(2024, 6, 30): {'active_providers': 'https://example/baseline.csv'},
                date(2024, 9, 30): {'active_providers': 'https://example/next.csv'}}
    monkeypatch.setattr(update_ndis_master, 'discover_official_sources', lambda **kwargs: releases)
    payload = b'StateCd,SrvcDstrctNm,PrvdrCnt\nALL,ALL,12\n'
    downloaded = []
    monkeypatch.setattr(update_ndis_master, '_request_bytes', lambda url: downloaded.append(url) or payload)
    with pytest.raises(ValueError, match='max_releases'):
        update_ndis_master.download_historical_sources(tmp_path, max_releases=1)
    assert downloaded == []
    result = update_ndis_master.download_historical_sources(tmp_path, max_releases=2)
    assert result == [date(2024, 6, 30), date(2024, 9, 30)]
    assert not any('old.csv' in url for url in downloaded)
    manifest = json.loads((tmp_path / 'active_providers_2024-06-30.provenance.json').read_text())
    assert manifest['sha256'] == hashlib.sha256(payload).hexdigest()
    assert manifest['source_url'] == 'https://example/baseline.csv'
    assert manifest['reference_period_end'] == '2024-06-30'
    assert manifest['retrieved_at_utc']
    before = manifest['retrieved_at_utc']
    update_ndis_master.download_historical_sources(tmp_path, max_releases=2)
    assert len(downloaded) == 2
    assert json.loads((tmp_path / 'active_providers_2024-06-30.provenance.json').read_text())['retrieved_at_utc'] == before


def test_mislabeled_xlsx_preserves_original_and_normalises_percentage_cells(tmp_path):
    import openpyxl
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = 'in'
    sheet.append(['Official utilisation table'])
    sheet.append(['StateCd', 'SrvcDstrctNm', 'DsbltyGrpNm', 'AgeBnd', 'SILorSDA', 'suppclass', 'Utlstn'])
    sheet.append(['ALL', 'ALL', 'ALL', 'ALL', 'ALL', 'ALL', .74])
    sheet.cell(3, 7).number_format = '0%'
    stream = io.BytesIO()
    workbook.save(stream)
    payload = stream.getvalue()
    path = update_ndis_master._install_source_payload(payload, 'plan_utilisation', date(2024, 12, 31), tmp_path,
                                                      'https://official.example/advertised.csv', retrieved_at='2026-11-10T00:00:00+00:00')
    extracted = update_ndis_master._extract_utilisation(path)
    assert extracted.mean_plan_utilisation.iloc[0] == 74
    assert path.with_suffix('.source.xlsx').read_bytes() == payload
    manifest = json.loads(path.with_suffix('.provenance.json').read_text())
    assert manifest['original_sha256'] == hashlib.sha256(payload).hexdigest()
    assert manifest['header_row_1based'] == 2
    assert manifest['normalised_utilisation_unit'] == 'percentage_points'


def test_partial_source_release_never_claims_complete_metrics(tmp_path):
    path = tmp_path / 'participant_plan_budgets_2024-09-30.csv'
    pd.DataFrame([['ALL', 'ALL', 'ALL', 'ALL', 'ALL', 80000, 500]],
                 columns=['StateCd', 'SrvcDstrctNm', 'DsbltyGrpNm', 'AgeBnd', 'SuppClass', 'AvgAnlsdCmtdSuppBdgt', 'ActvPrtcpnt']).to_csv(path, index=False)
    result = _build_release(date(2024, 9, 30), {'participant_plan_budgets': path})
    assert result.funded_plans_count_source_status.iloc[0] == 'official_retained_csv'
    assert result.active_provider_count_quarter.isna().all()
    assert result.active_provider_count_quarter_source_status.eq('unavailable_source_family').all()
    assert result.source_status.str.startswith('Partial official').all()


def test_population_quarantine_survives_build_and_is_required_for_missing_rates():
    # Supply an intentionally incomplete denominator independently of the
    # current authoritative context, which can improve over time.
    context = pd.DataFrame([
        {'ndis_service_area': 'ACT', 'population_2025_erp': 100000,
         'lga_count_population': 2, 'matched_lga_count_population': 1},
        {'ndis_service_area': 'Australia', 'population_2025_erp': 27613654,
         'lga_count_population': 0, 'matched_lga_count_population': 0},
    ])
    canonical = build_canonical_master(population_context=context)
    quarantined = canonical.population_denominator_status.str.startswith('quarantined_')
    assert quarantined.any()
    assert canonical.loc[quarantined, 'population_2025_erp'].isna().all()
    assert canonical.loc[quarantined, 'funded_plans_per_1000'].isna().all()
    validate_canonical_master(canonical)
    bad = canonical.copy()
    bad.loc[quarantined, 'population_denominator_status'] = 'retained_service_area_2025_erp'
    with pytest.raises(ValueError, match='quarantined'):
        validate_canonical_master(bad)


def test_discovery_keeps_complete_historical_releases_and_explicit_partial_option(monkeypatch):
    labels = [
        ('Participant numbers and plan budgets data June 2024', '/plan.csv'),
        ('Utilisation of Plan budgets data June 2024', '/util.csv'),
        ('Payments data June 2024', '/payments.csv'),
        ('Active providers data as at June 2024', '/providers.csv'),
        ('Participant numbers and plan budgets data September 2024', '/partial.csv'),
    ]
    page = ''.join(f'<a href="{url}">{label}</a>' for label, url in labels).encode()
    monkeypatch.setattr(update_ndis_master, '_request_bytes', lambda url: page)
    assert set(update_ndis_master.discover_official_sources()) == {date(2024, 6, 30)}
    assert set(update_ndis_master.discover_official_sources(include_partial=True)) == {date(2024, 6, 30), date(2024, 9, 30)}


def test_compatibility_outputs_refresh_existing_quarters_and_preserve_seed_only_fields(tmp_path, monkeypatch):
    # Isolate the compatibility writer from the separate canonical validation
    # contract. Non-contiguous, shuffled indexes catch accidental row alignment.
    canonical = pd.DataFrame(0, index=[8, 2, 19, 5], columns=update_ndis_master.CANONICAL_COLUMNS)
    canonical['quarter'] = ['FY2023-24 Q4', 'FY2023-24 Q4', 'FY2024-25 Q1', 'FY2024-25 Q1']
    canonical['ndis_service_area'] = ['ACT', 'Australia', 'ACT', 'Australia']
    canonical['state_acronym'] = ['ACT', 'AU', 'ACT', 'AU']
    canonical['remoteness_category'] = ['Not validated', 'National', 'Not validated', 'National']
    canonical['population_2025_erp'] = [2000, 100000, 3000, 101000]
    canonical['funded_plans_count'] = [200, 1000, 330, 1300]
    canonical['funded_plans_per_1000'] = [100, 10, 110, 1300 / 101000 * 1000]
    canonical['mean_plan_utilisation'] = [72, 74, 73, 75]
    seed = pd.DataFrame([
        ['FY2023-24 Q3', 'ACT', 123, 4, 5, 65, 'outside-canonical-history', 800],
        ['FY2023-24 Q4', 'ALL', 10, 1, 2, 60, 'national-history', 850],
        ['FY2023-24 Q4', 'ACT', 20, 2, 3, 61, 'superseded-duplicate', 880],
        ['FY2023-24 Q4', 'ACT', 30, 3, 4, 62, 'latest-area-history', 900],
    ], columns=['quarter', 'ndis_service_area', 'population_2025_erp', 'funded_plans_count',
                'funded_plans_per_1000', 'service_area_mean_plan_utilisation', 'legacy_only',
                'active_provider_count_ever'])
    outputs = [tmp_path / f'compatibility_{n}.csv' for n in range(3)]
    seed.to_csv(outputs[0], index=False)
    monkeypatch.setattr(update_ndis_master, 'SEED_MASTER', outputs[0])
    monkeypatch.setattr(update_ndis_master, 'COMPATIBILITY_OUTPUTS', outputs)
    monkeypatch.setattr(update_ndis_master, 'CANONICAL_OUTPUT', tmp_path / 'canonical.csv')
    monkeypatch.setattr(update_ndis_master, 'validate_canonical_master', lambda frame: None)
    update_ndis_master.write_outputs(canonical)

    for path in outputs:
        written = pd.read_csv(path).set_index(['quarter', 'ndis_service_area'])
        assert len(written) == 5
        assert not written.index.duplicated().any()
        existing = written.loc[('FY2023-24 Q4', 'ACT')]
        assert existing.population_2025_erp == 2000
        assert existing.funded_plans_count == 200
        assert existing.funded_plans_per_1000 == 100
        assert existing.service_area_mean_plan_utilisation == 72
        assert existing.legacy_only == 'latest-area-history'
        assert existing.active_provider_count_ever == 900
        assert written.loc[('FY2023-24 Q4', 'ALL'), 'legacy_only'] == 'national-history'
        assert written.loc[('FY2023-24 Q4', 'ALL'), 'population_2025_erp'] == 100000
        assert written.loc[('FY2024-25 Q1', 'ACT'), 'funded_plans_count'] == 330
        assert pd.isna(written.loc[('FY2024-25 Q1', 'ACT'), 'legacy_only'])
        assert pd.isna(written.loc[('FY2024-25 Q1', 'ACT'), 'active_provider_count_ever'])
        assert written.loc[('FY2023-24 Q3', 'ACT'), 'legacy_only'] == 'outside-canonical-history'
        assert written.loc[('FY2023-24 Q3', 'ACT'), 'population_2025_erp'] == 123
