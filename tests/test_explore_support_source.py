from __future__ import annotations

import hashlib
import json
from pathlib import Path

from openpyxl import Workbook
import pandas as pd
import pytest

from src.explore_support_source import (
    CATEGORY, METRICS, NATIONAL_COLUMNS, ROOT, current_service_areas,
    normalise_explore_workbook, normalise_explore_workbooks,
)


def _workbook(path: Path, *, area='ACT', geography_header='Service District',
              participant='100', average='$20.00', commitments='$2,000', payments='$1,000',
              utilisation=50, providers=10, duplicate=False, conflict=False,
              preamble=False, missing_market=False, percent_format=False,
              suppression=False, state='ACT') -> Path:
    """Small synthetic exports exercise source schema, not application internals."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    for sheet_name, metrics in METRICS.items():
        sheet = workbook.create_sheet(sheet_name)
        headers = ['Period', 'State/Territory', geography_header, 'Support Category', *metrics]
        if preamble:
            sheet.append(['Official export title'])
            sheet.append([])
        sheet.append(headers)
        values = {'Active participants': '<11' if suppression else participant,
                  'Average committed support': 'Suppressed' if suppression else average,
                  'Average payments': '$10.00',
                  'Payments': '<$1,000' if suppression else payments,
                  'Committed supports': commitments, 'Utilisation': '..' if suppression else utilisation,
                  'Market concentration': 25, 'Active provider': '<11' if suppression else providers,
                  'Participants per provider': 0}
        row = ['Q4 FY25/26', state, area, CATEGORY, *[values[m] for m in metrics]]
        # All-support rows are additive export artefacts, never the selected category.
        sheet.append(['Q4 FY25/26', state, area, 'All', *[999 for _ in metrics]])
        if not (missing_market and sheet_name == 'Market by Total'):
            sheet.append(row)
            if percent_format and sheet_name == 'Market by Total':
                sheet.cell(sheet.max_row, headers.index('Utilisation') + 1).number_format = '0%'
            if duplicate:
                repeated = row.copy()
                if conflict:
                    repeated[headers.index(next(iter(metrics)))] = '101'
                sheet.append(repeated)
    workbook.save(path)
    return path


def test_retained_genuine_national_workbook_reproduces_existing_csv() -> None:
    path = ROOT / 'data/raw/ndia/explore_support_coordination_national.xlsx'
    existing = pd.read_csv(path.with_suffix('.csv')).fillna('')
    actual, receipt = normalise_explore_workbook(path)
    pd.testing.assert_frame_equal(actual[NATIONAL_COLUMNS].fillna(''), existing,
                                  check_dtype=False, check_exact=False, rtol=1e-12)
    assert receipt['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert receipt['reconciliation_mismatches'] == 0
    assert actual.participants_per_provider_status.str.startswith('unusable_category_zero').all()
    assert len(current_service_areas()) == 80
    assert 'Other Territories' not in current_service_areas()


def test_local_export_with_preamble_has_same_basis_and_excludes_all_supports(tmp_path: Path) -> None:
    path = _workbook(tmp_path / 'local.xlsx', preamble=True)
    frame, receipt = normalise_explore_workbook(path, service_areas=['ACT'])
    row = frame.iloc[0]
    assert len(frame) == 1
    assert row.ndis_service_area == 'ACT'
    assert row.period_source_value == 'Q4 FY25/26'
    assert row.geography_source_value == 'ACT'
    assert row.quarter_end_date == '2026-06-30'
    assert row.active_participants_end_selected_period == 100
    assert row.average_committed_support_6m_aud == 20
    assert row.exposure_months == 6
    assert row.exposure_start_date == row.exposure_end_date == ''
    assert row.reconciliation_status == 'consistent_with_reported_precision'
    assert row.geography_level == 'NDIS service area'
    assert receipt['total_sheets']['ActPrtpnt by Total']['excluded_rows'] == {'All': 1}


def test_suppression_is_missing_with_original_token_not_zero(tmp_path: Path) -> None:
    frame, _ = normalise_explore_workbook(_workbook(tmp_path / 's.xlsx', suppression=True), service_areas=['ACT'])
    row = frame.iloc[0]
    for metric in ['active_participants_end_selected_period', 'average_committed_support_6m_aud',
                   'payments_exposure_aud', 'active_providers_reported_count']:
        assert pd.isna(row[metric])
        assert row[metric + '_status'] == 'suppressed'
    assert row.active_participants_end_selected_period_source_value == '<11'
    assert row.utilisation_exposure_pct_status == 'unavailable_not_reported'
    assert row.utilisation_exposure_pct_source_value == '..'
    assert row.reconciliation_status == 'not_checkable_suppressed_or_missing'


def test_typed_excel_percentage_is_converted_only_with_percent_format(tmp_path: Path) -> None:
    formatted, _ = normalise_explore_workbook(_workbook(tmp_path / 'formatted.xlsx', utilisation=.5, percent_format=True), service_areas=['ACT'])
    unformatted, _ = normalise_explore_workbook(_workbook(tmp_path / 'plain.xlsx', utilisation=.5), service_areas=['ACT'])
    assert formatted.utilisation_exposure_pct.iloc[0] == 50
    assert unformatted.utilisation_exposure_pct.iloc[0] == .5
    assert unformatted.reconciliation_status.iloc[0] == 'mismatch'


def test_identical_duplicates_collapsed_and_contradictory_repeats_rejected(tmp_path: Path) -> None:
    frame, receipt = normalise_explore_workbook(_workbook(tmp_path / 'same.xlsx', duplicate=True), service_areas=['ACT'])
    assert len(frame) == 1
    assert receipt['total_sheets']['Market by Total']['identical_duplicate_rows'] == 1
    with pytest.raises(ValueError, match='contradictory duplicate'):
        normalise_explore_workbook(_workbook(tmp_path / 'conflict.xlsx', duplicate=True, conflict=True), service_areas=['ACT'])


def test_mismatched_family_keys_do_not_silently_drop_observations(tmp_path: Path) -> None:
    # A second market geography exists, but ACT's required category row is absent.
    path = _workbook(tmp_path / 'missing.xlsx', missing_market=True)
    from openpyxl import load_workbook
    workbook = load_workbook(path)
    workbook['Market by Total'].append(['Q4 FY25/26', 'NSW', 'Sydney', CATEGORY, '$1000', '$2000', 50, 25])
    workbook.save(path)
    with pytest.raises(ValueError, match='mismatched area/quarter/category keys'):
        normalise_explore_workbook(path, service_areas=['ACT', 'Sydney'])


def test_unknown_area_rejected_without_guessing_a_mapping(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match='Unknown current service-area label'):
        normalise_explore_workbook(_workbook(tmp_path / 'unknown.xlsx', area='Southwest Sydney'), service_areas=['South Western Sydney'])


def test_observed_district_state_suffix_requires_actual_current_state(tmp_path: Path) -> None:
    path = _workbook(tmp_path / 'label.xlsx', area='Central Coast, NSW', state='NSW')
    frame, _ = normalise_explore_workbook(path, service_areas=['Central Coast'])
    assert frame.ndis_service_area.tolist() == ['Central Coast']
    assert frame.geography_source_value.tolist() == ['Central Coast, NSW']
    with pytest.raises(ValueError, match='Unknown current service-area label'):
        normalise_explore_workbook(_workbook(tmp_path / 'wrong-state.xlsx', area='Central Coast, TAS'),
                                   service_areas=['Central Coast'])
    frame, receipt = normalise_explore_workbook(_workbook(tmp_path / 'punctuation.xlsx',
        area='Caboolture-Strathpine, QLD', state='QLD'), service_areas=['Caboolture/Strathpine'])
    assert frame.ndis_service_area.tolist() == ['Caboolture/Strathpine']
    assert receipt['geography_label_mappings'][0]['geography_source_value'] == 'Caboolture-Strathpine, QLD'


def test_all_australia_normalised_and_state_all_excluded(tmp_path: Path) -> None:
    path = _workbook(tmp_path / 'national.xlsx', area='All Australia', state='All Australia')
    frame, _ = normalise_explore_workbook(path, service_areas=['ACT'])
    assert frame.ndis_service_area.tolist() == ['Australia']
    state_path = _workbook(tmp_path / 'state.xlsx', area='All', state='NSW')
    with pytest.raises(ValueError, match='no exact Support Coordination observations'):
        normalise_explore_workbook(state_path, service_areas=['ACT'])


def test_combined_receipt_has_real_coverage_hashes_and_provider_definition(tmp_path: Path) -> None:
    a = _workbook(tmp_path / 'a.xlsx')
    b = _workbook(tmp_path / 'b.xlsx')
    output = tmp_path / 'combined.csv'
    frame, receipt = normalise_explore_workbooks([a, b], output_path=output, service_areas=['ACT', 'Sydney'],
        expected_quarters=['FY2025-26 Q3', 'FY2025-26 Q4'])
    assert len(frame) == 1
    assert receipt['identical_repeated_observations'] == 1
    assert receipt['coverage']['expected_area_quarter_count'] == 4
    assert receipt['coverage']['observed_area_quarter_count'] == 1
    assert len(receipt['coverage']['missing_area_quarters']) == 3
    assert receipt['normalised_sha256'] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert receipt['provider_definition_observation_source'] == 'root_browser_help_2026-11-10'
    assert 'self-managed' in receipt['provider_definition_current_ui']
    saved = json.loads(output.with_suffix('.provenance.json').read_text())
    assert saved == receipt
    assert set(frame.source_workbook_names.iloc[0].split(';')) == {'a.xlsx', 'b.xlsx'}


def test_contradictory_batches_and_different_suppression_bounds_fail(tmp_path: Path) -> None:
    a = _workbook(tmp_path / 'a.xlsx')
    b = _workbook(tmp_path / 'b.xlsx', providers=11)
    with pytest.raises(ValueError, match='Contradictory duplicate across'):
        normalise_explore_workbooks([a, b], service_areas=['ACT'])
    a = _workbook(tmp_path / 'a.xlsx', suppression=True)
    b = _workbook(tmp_path / 'b.xlsx', suppression=True)
    from openpyxl import load_workbook
    workbook = load_workbook(b)
    workbook['ActPrtpnt by Total']['E3'] = '<5'
    workbook.save(b)
    with pytest.raises(ValueError, match='Contradictory duplicate across'):
        normalise_explore_workbooks([a, b], service_areas=['ACT'])


def test_source_sidecar_hash_mismatch_aborts(tmp_path: Path) -> None:
    path = _workbook(tmp_path / 'source.xlsx')
    path.with_suffix('.provenance.json').write_text(json.dumps({'sha256': 'wrong'}))
    with pytest.raises(ValueError, match='checksum does not match workbook'):
        normalise_explore_workbook(path, service_areas=['ACT'])


def test_reconciliation_mismatch_is_visible_without_replacing_reported_values(tmp_path: Path) -> None:
    path = _workbook(tmp_path / 'mismatch.xlsx', commitments='$3,000')
    frame, receipt = normalise_explore_workbook(path, service_areas=['ACT'])
    assert frame.committed_supports_exposure_aud.iloc[0] == 3000
    assert frame.reconciliation_status.iloc[0] == 'mismatch'
    assert receipt['reconciliation_mismatches'] == 1
    assert 'do_not_reconcile' in frame.reconciliation_note.iloc[0]


def test_positive_payments_with_zero_budget_are_flagged(tmp_path: Path) -> None:
    frame, _ = normalise_explore_workbook(_workbook(tmp_path / 'zero-budget.xlsx',
        commitments='$0', average='$0'), service_areas=['ACT'])
    assert frame.reconciliation_status.iloc[0] == 'mismatch'
    assert frame.reconciliation_note.iloc[0] == 'positive_payments_with_zero_committed_supports'


def test_combined_output_cannot_overwrite_source_acquisition_receipt(tmp_path: Path) -> None:
    path = _workbook(tmp_path / 'source.xlsx')
    with pytest.raises(ValueError, match='must not overwrite a source acquisition receipt'):
        normalise_explore_workbooks([path], output_path=path.with_suffix('.csv'), service_areas=['ACT'])


@pytest.mark.parametrize('bad', ['banana', '-1', '1.5'])
def test_invalid_or_fractional_counts_rejected(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ValueError):
        normalise_explore_workbook(_workbook(tmp_path / 'bad.xlsx', participant=bad), service_areas=['ACT'])
