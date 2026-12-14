import json

import numpy as np
import pandas as pd
import pytest

from src.build_support_panel import (BASES, CORE_METRICS, SUPPORT_TYPES,
                                     EXPLORE_BASES,
                                     build_support_panel, publish_support_panel)


def canonical():
    return pd.DataFrame({'quarter': ['FY2025-26 Q4'] * 2,
                         'quarter_end_date': ['2026-06-30'] * 2,
                         'ndis_service_area': ['ACT', 'Australia'],
                         'geography_level': ['NDIS service area', 'National'],
                         'state_acronym': ['ACT', 'AU'],
                         'population_2025_erp': [484630, 27613654],
                         'population_denominator_status': ['valid', 'valid'],
                         'funded_plans_count': [12694, 782013],
                         'mean_plan_funding': [76000, 80000],
                         'mean_plan_utilisation': [73, 71],
                         'active_provider_count_quarter': [339, 20000]})


def payments(tmp_path, rows):
    records = []
    for code, desc, amount, count, category in rows:
        records.append({'RprtDt': '30-Jun-26', 'SuppClass': 'Capacity Building',
                        'SuppCatNm': category, 'SuppItemNmbr': code,
                        'SuppItemDesc': desc, 'RsdsInStateCd': 'ACT',
                        'RsdsInSrvcDstrctNm': 'ACT', 'NDISDsbltyGrpNm': 'ALL',
                        'NDIAAgeBnd': 'ALL', 'PmtAmt': amount,
                        'CountOfParticipants': count})
    pd.DataFrame(records).to_csv(tmp_path / 'payments_2026-06-30.csv', index=False)


def test_fine_types_never_inherit_area_metrics_and_absence_is_not_zero(tmp_path):
    panel = build_support_panel(canonical(), tmp_path)
    assert len(panel) == len(SUPPORT_TYPES) * 2
    assert not panel.duplicated(['quarter_end_date', 'ndis_service_area', 'support_type']).any()
    fine = panel[panel.support_type.ne('All supports')]
    assert fine[list(CORE_METRICS)].isna().all().all()
    assert fine.reported_item_payments.isna().all()
    total = panel[panel.support_type.eq('All supports')].set_index('ndis_service_area')
    assert total.loc['ACT', 'funded_plans_count'] == 12694
    assert total.loc['ACT', 'providers_per_1000_plans'] == pytest.approx(339 / 12694 * 1000)


def test_speech_excludes_devices_keeps_suppression_and_nonunique_count_label(tmp_path):
    payments(tmp_path, [
        ('15_622_0128_1_3', 'Therapy - Speech Pathologist', 1000, 20, 'CB Daily Activity'),
        ('15_604_0118_1_3', 'Therapy - Speech Pathologist', np.nan, '<11', 'CB Daily Activity'),
        ('05_221321879_0124_1_2', 'Personal Reader - Speech Output', 999999, 30, 'Assistive Technology'),
        ('15_200_0128_1_3', 'Therapy - Exercise Physiologist', 9000, 40, 'CB Daily Activity'),
    ])
    panel = build_support_panel(canonical(), tmp_path).set_index(['ndis_service_area', 'support_type'])
    speech = panel.loc[('ACT', 'Speech therapy')]
    assert speech.reported_item_payments == 1000
    assert speech.suppressed_item_count == 1
    assert speech.item_participant_count_sum_not_unique == 20
    assert speech.payment_status == 'reported_items_partial_suppression'
    assert pd.isna(speech.funded_plans_count)
    assert pd.isna(panel.loc[('ACT', 'Physiotherapy'), 'reported_item_payments'])


def test_new_payment_count_column_is_normalised(tmp_path):
    payments(tmp_path, [('15_622_0128_1_3', 'Therapy - Speech Pathologist', 1000, 20, 'CB Daily Activity')])
    path = tmp_path / 'payments_2026-06-30.csv'
    raw = pd.read_csv(path).rename(columns={'CountOfParticipants': 'Count'})
    raw.to_csv(path, index=False)
    panel = build_support_panel(canonical(), tmp_path).set_index(['ndis_service_area', 'support_type'])
    assert panel.loc[('ACT', 'Speech therapy'), 'item_participant_count_sum_not_unique'] == 20


def test_formatted_payment_currency_is_normalised(tmp_path):
    payments(tmp_path, [('15_622_0128_1_3', 'Therapy - Speech Pathologist', '$46,176,000', '13,895', 'CB Daily Activity')])
    panel = build_support_panel(canonical(), tmp_path).set_index(['ndis_service_area', 'support_type'])
    speech = panel.loc[('ACT', 'Speech therapy')]
    assert speech.reported_item_payments == 46_176_000
    assert speech.item_participant_count_sum_not_unique == 13_895


def test_sil_counts_match_exact_date_state_and_area_without_national_sum(tmp_path):
    pd.DataFrame({'RprtDt': ['30JUN2026', '31MAR2026'], 'StateCd': ['ACT', 'ACT'],
                  'SrvcDstrctNm': ['ACT', 'ACT'], 'PrtcpntCnt': ['645', '600']}).to_csv(tmp_path / 'sil_participants.csv', index=False)
    panel = build_support_panel(canonical(), tmp_path).set_index(['ndis_service_area', 'support_type'])
    sil = panel.loc[('ACT', 'Supported independent living (SIL)')]
    assert sil.funded_plans_count == 645
    assert sil.funded_plans_per_1000 == pytest.approx(645 / 484630 * 1000)
    assert sil[list(CORE_METRICS[1:])].isna().all()
    assert pd.isna(panel.loc[('Australia', 'Supported independent living (SIL)'), 'funded_plans_count'])


def test_sil_payment_group_does_not_take_all_daily_activities(tmp_path):
    payments(tmp_path, [
        ('01_821_0115_1_1', 'Assistance in Supported Independent Living - Weekly', 1000, 12, 'Daily Activities'),
        ('01_011_0107_1_1', 'Assistance With Self-Care Activities', 9999, 20, 'Daily Activities'),
    ])
    panel = build_support_panel(canonical(), tmp_path).set_index(['ndis_service_area', 'support_type'])
    assert panel.loc[('ACT', 'Supported independent living (SIL)'), 'reported_item_payments'] == 1000
    assert panel.loc[('ACT', 'Personal care'), 'reported_item_payments'] == 9999


def test_payment_scope_excludes_other_state_and_aggregate_slices_and_keeps_all_suppressed_missing(tmp_path):
    payments(tmp_path, [('15_622_0128_1_3', 'Therapy - Speech Pathologist', np.nan, '<11', 'CB Daily Activity')])
    path = tmp_path / 'payments_2026-06-30.csv'
    raw = pd.read_csv(path)
    wrong_state = raw.assign(RsdsInStateCd='NSW', PmtAmt=999999)
    aggregate = raw.assign(SuppItemNmbr='ALL', SuppItemDesc='ALL', PmtAmt=888888)
    pd.concat([raw, wrong_state, aggregate]).to_csv(path, index=False)
    panel = build_support_panel(canonical(), tmp_path)
    speech = panel[(panel.ndis_service_area == 'ACT') & (panel.support_type == 'Speech therapy')].iloc[0]
    assert pd.isna(speech.reported_item_payments)
    assert speech.suppressed_item_count == 1
    assert speech.source_item_count == 1


def test_separately_published_description_versions_are_retained_but_exact_duplicates_fail(tmp_path):
    payments(tmp_path, [
        ('15_622_0128_1_3', 'Therapy - Speech Pathologist', 100, 12, 'CB Daily Activity'),
        ('15_622_0128_1_3', 'Therapy - Speech Pathologist revised description', 200, 13, 'CB Daily Activity'),
    ])
    panel = build_support_panel(canonical(), tmp_path)
    speech = panel[(panel.ndis_service_area == 'ACT') & (panel.support_type == 'Speech therapy')].iloc[0]
    assert speech.reported_item_payments == 300
    assert speech.item_participant_count_sum_not_unique == 25
    path = tmp_path / 'payments_2026-06-30.csv'
    raw = pd.read_csv(path)
    pd.concat([raw, raw.iloc[[0]]]).to_csv(path, index=False)
    with pytest.raises(ValueError, match='ambiguous duplicate'):
        build_support_panel(canonical(), tmp_path)


def test_optional_extract_rejects_duplicates_missing_sources_and_wrong_basis(tmp_path):
    row = {'quarter_end_date': '2026-06-30', 'ndis_service_area': 'ACT',
           'support_type': 'Speech therapy', 'funded_plans_count': 100,
           'funded_plans_count_source': 'official separate extract',
           'funded_plans_count_basis': BASES['funded_plans_count']}
    path = tmp_path / 'service_type_metrics.csv'
    pd.DataFrame([row, row]).to_csv(path, index=False)
    with pytest.raises(ValueError, match='duplicate'):
        build_support_panel(canonical(), tmp_path)
    pd.DataFrame([{**row, 'funded_plans_count_source': ''}]).to_csv(path, index=False)
    with pytest.raises(ValueError, match='source and basis'):
        build_support_panel(canonical(), tmp_path)
    pd.DataFrame([{**row, 'funded_plans_count_basis': 'preceding_12_month_paid_recipients'}]).to_csv(path, index=False)
    with pytest.raises(ValueError, match='incompatible'):
        build_support_panel(canonical(), tmp_path)
    pd.DataFrame([row]).to_csv(path, index=False)
    panel = build_support_panel(canonical(), tmp_path)
    speech = panel[(panel.ndis_service_area == 'ACT') & (panel.support_type == 'Speech therapy')].iloc[0]
    assert speech.funded_plans_count == 100
    assert pd.isna(speech.mean_plan_funding)


def test_quarantined_population_and_zero_counts_cannot_form_ratios(tmp_path):
    frame = canonical()
    frame.loc[0, 'population_denominator_status'] = 'quarantined_incomplete_match'
    frame.loc[1, 'funded_plans_count'] = 0
    panel = build_support_panel(frame, tmp_path)
    total = panel[panel.support_type.eq('All supports')].set_index('ndis_service_area')
    assert pd.isna(total.loc['ACT', 'funded_plans_per_1000'])
    assert pd.isna(total.loc['Australia', 'providers_per_1000_plans'])


def test_publication_records_inputs_mapping_limitations_and_output_checksum(tmp_path):
    import hashlib
    payments(tmp_path, [('15_622_0128_1_3', 'Therapy - Speech Pathologist', 1000, 20, 'CB Daily Activity')])
    output = tmp_path / 'panel.csv'
    panel = publish_support_panel(canonical(), tmp_path, output)
    receipt = json.loads(output.with_suffix('.provenance.json').read_text())
    assert receipt['row_count'] == len(panel)
    assert receipt['output_sha256'] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert len(receipt['speech_item_codes']) == 6
    assert receipt['inputs'][0]['sha256']
    assert receipt['limitations']
    assert receipt['canonical_input_kind'] == 'provided_dataframe'
    assert receipt['canonical_retained_file'] is None


def reviewed_explore(tmp_path, **overrides):
    import hashlib
    row = {'quarter_end_date': '2026-06-30', 'ndis_service_area': 'Australia',
           'geography_level': 'National', 'support_category': 'Capacity Building - Support Coordination',
           'active_participants_end_selected_period': 365119,
           'average_committed_support_6m_aud': 2405.03,
           'utilisation_exposure_pct': 68, 'active_providers_reported_count': 13058,
           'committed_supports_exposure_aud': 878121982.31,
           'payments_exposure_aud': 597129430.19, 'exposure_months': 6,
           'provider_count_compatibility_status': 'explore_six_month_all_management_scope_distinct_from_canonical_registered_quarter',
           'exposure_alignment_status': 'exact_start_end_not_exported_or_verified',
           'participants_per_provider_exported': 0,
           **overrides}
    path = tmp_path / 'explore_support_coordination_national.csv'
    pd.DataFrame([row]).to_csv(path, index=False)
    receipt = {'source_url': 'https://dataresearch.ndis.gov.au/explore-data',
               'normalised_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
               'provider_definition_current_ui': 'Root observed current help: six-month exposure, agency, plan and self-managed participants.',
               'provider_definition_observation_source': 'root_browser_help_2026-11-10'}
    path.with_suffix('.provenance.json').write_text(json.dumps(receipt))
    return path


def test_reviewed_sc_national_metrics_preserve_six_month_basis_without_annualising_or_local_copy(tmp_path):
    reviewed_explore(tmp_path)
    panel = build_support_panel(canonical(), tmp_path).set_index(['ndis_service_area', 'support_type'])
    sc = panel.loc[('Australia', 'Support coordination')]
    assert sc.funded_plans_count == 365119
    assert sc.mean_plan_funding == 2405.03
    assert sc.mean_plan_funding_basis == EXPLORE_BASES['mean_plan_funding']
    assert sc.funding_reference_months == 6
    assert sc.mean_committed_support_6m_aud == 2405.03
    assert sc.mean_plan_utilisation == 68
    assert sc.active_provider_count_quarter == 13058
    assert sc.provider_reference_months == 6
    assert sc.providers_per_1000_plans == pytest.approx(13058 / 365119 * 1000)
    assert sc.funded_plans_per_active_provider_quarter == pytest.approx(365119 / 13058)
    assert 'six_month_all_management' in sc.provider_density_basis
    assert 'zero_ignored' in sc.excluded_published_ratio_status
    assert panel.loc[('ACT', 'Support coordination'), list(CORE_METRICS)].isna().all()
    assert panel.loc[('Australia', 'Speech therapy'), list(CORE_METRICS)].isna().all()
    assert panel.loc[('Australia', 'All supports'), 'mean_plan_funding'] == 80000
    assert panel.loc[('Australia', 'All supports'), 'active_provider_count_quarter'] == 20000


def test_reviewed_sc_extract_requires_scope_receipt_and_internal_reconciliation(tmp_path):
    reviewed_explore(tmp_path, ndis_service_area='ACT')
    with pytest.raises(ValueError, match='exact geography'):
        build_support_panel(canonical(), tmp_path)
    reviewed_explore(tmp_path, average_committed_support_6m_aud=4810.06)
    with pytest.raises(ValueError, match='do not reconcile'):
        build_support_panel(canonical(), tmp_path)
    path = reviewed_explore(tmp_path)
    path.write_text(path.read_text() + '\n')
    with pytest.raises(ValueError, match='checksum'):
        build_support_panel(canonical(), tmp_path)


def test_general_optional_extract_cannot_claim_reviewed_six_month_exception(tmp_path):
    pd.DataFrame([{'quarter_end_date': '2026-06-30', 'ndis_service_area': 'Australia',
                   'support_type': 'Support coordination', 'mean_plan_funding': 2405.03,
                   'mean_plan_funding_source': 'unreviewed.csv',
                   'mean_plan_funding_basis': EXPLORE_BASES['mean_plan_funding']}]).to_csv(tmp_path / 'service_type_metrics.csv', index=False)
    with pytest.raises(ValueError, match='incompatible reference-period'):
        build_support_panel(canonical(), tmp_path)


def test_reviewed_local_sc_keeps_exact_geography_and_explicit_suppression(tmp_path):
    reviewed_explore(tmp_path, ndis_service_area='ACT', geography_level='NDIS service area',
                     active_providers_reported_count=np.nan,
                     active_providers_reported_count_status='suppressed',
                     active_providers_reported_count_source_value='<11')
    panel=build_support_panel(canonical(),tmp_path).set_index(['ndis_service_area','support_type'])
    sc=panel.loc[('ACT','Support coordination')]
    assert sc.funded_plans_count==365119
    assert sc.mean_plan_funding==2405.03
    assert pd.isna(sc.active_provider_count_quarter)
    assert sc.active_provider_count_quarter_availability=='suppressed'
    assert sc.active_provider_count_quarter_reported_source_value=='<11'
    assert pd.isna(sc.providers_per_1000_plans)
    assert panel.loc[('Australia','Support coordination'),list(CORE_METRICS)].isna().all()
