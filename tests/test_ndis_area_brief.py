"""Exported briefs preserve the selected evidence and its consequential limits."""
import re

import pandas as pd
import pytest

from ndis_area_brief import generate_area_brief


def _frame():
    return pd.DataFrame([
        {'ndis_service_area': 'Test area', 'state_acronym': 'NSW', 'quarter': 'FY2025-26 Q3', 'quarter_end_date': '2026-03-31',
         'funded_plans_count': 80, 'population_2025_erp': 1000, 'population_denominator_status': 'verified_test_denominator'},
        {'ndis_service_area': 'Test area', 'state_acronym': 'NSW', 'quarter': 'FY2025-26 Q4', 'quarter_end_date': '2026-06-30',
         'funded_plans_count': 100, 'funded_plans_per_1000': 999, 'population_2025_erp': 1000,
         'population_denominator_status': 'verified_test_denominator', 'mean_plan_funding': 50000, 'mean_plan_utilisation': 75,
         'service_area_payment_amount': 2000000, 'active_provider_count_quarter': 10,
         'source_release_date': '2026-08-01', 'source_status': 'Retained official test snapshot',
         'payment_item_row_coverage': .8, 'payment_item_rows_suppressed': 2},
        {'ndis_service_area': 'Australia', 'quarter': 'FY2025-26 Q4', 'quarter_end_date': '2026-06-30',
         'funded_plans_count': 2000, 'population_2025_erp': 100000, 'population_denominator_status': 'national_abs_2025_erp'},
    ])


def test_brief_uses_exact_snapshot_components_and_carries_scope_with_export():
    frame = _frame()
    before = frame.copy(deep=True)
    signals = pd.DataFrame([{'Service area': 'Test area', 'Snapshot': 'FY2025-26 Q4', 'Provider presence': 'Insufficient comparable history',
                             'Utilisation signal': 'Below national utilisation', 'Competition signal': 'At/below area-peer median',
                             'Top-ten payment share (%)': 25, 'Other-area median top-ten share (%)': 30}])
    brief = generate_area_brief(frame, 'Test area', 'FY2025-26 Q4', signals=signals,
                                source_metadata={'Concentration support period': '01 October 2025 to 31 March 2026'})
    assert '<html lang="en-AU">' in brief
    assert 'FY2025-26 Q4' in brief and '01 August 2026' in brief
    assert '01 July 2025 to 30 June 2026' in brief
    assert '01 October 2025 to 31 March 2026' in brief
    assert '999' not in brief  # Stale supplied rate is independently recalculated.
    assert '<td>100.0</td>' in brief
    assert '<td>$20,000</td>' in brief
    assert 'agency-managed participants' in brief
    assert 'Consecutive snapshots overlap' in brief
    assert 'not a shortage rating or priority score' in brief
    assert 'not obtainable revenue' in brief
    assert 'No local evidence has been entered' in brief
    assert re.findall(r'<textarea[^>]*>(.*?)</textarea>', brief, re.S) == [''] * 6
    assert '<script' not in brief and '<form' not in brief
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize('population,status', [(None, 'missing'), (0, 'invalid'), (-100, 'invalid'),
                                             (1000, 'quarantined_unverified_allocation')])
def test_missing_invalid_or_quarantined_population_cannot_republish_a_stale_rate(population, status):
    frame = _frame()
    local = frame.ndis_service_area.eq('Test area') & frame.quarter.eq('FY2025-26 Q4')
    frame.loc[local, 'population_2025_erp'] = population
    frame.loc[local, 'population_denominator_status'] = status
    brief = generate_area_brief(frame, 'Test area', '2026-06-30')
    rate = re.search(r'<td>Funded plans per 1,000 residents</td><td>(.*?)</td>', brief)
    assert rate.group(1) == 'Unavailable'
    assert 'population denominator is missing, non-positive, invalid or quarantined' in brief


def test_brief_rejects_unknown_or_duplicate_snapshots_and_does_not_relabel_old_signals():
    frame = _frame()
    with pytest.raises(ValueError, match='Unknown snapshot'):
        generate_area_brief(frame, 'Test area', 'nonexistent quarter')
    duplicate = pd.concat([frame, frame.iloc[[1]]], ignore_index=True)
    with pytest.raises(ValueError, match='Expected one canonical row'):
        generate_area_brief(duplicate, 'Test area', 'FY2025-26 Q4')
    brief = generate_area_brief(frame, 'Test area', 'FY2025-26 Q4',
                                signals={'Service area': 'Test area', 'Snapshot': 'FY2025-26 Q3', 'Provider presence': 'Old signal must not appear'})
    assert 'Old signal must not appear' not in brief
    assert 'Not supplied for the selected snapshot' in brief


def test_brief_escapes_source_and_context_text_and_retains_suppression():
    frame = _frame()
    frame.loc[frame.ndis_service_area.eq('Test area'), 'ndis_service_area'] = '<script>alert(1)</script>'
    context = {'<img src=x onerror=alert(1)>': pd.DataFrame({'Group': ['<b>Untrusted</b>'], 'Funded plans': [None], 'Published count': ['<11']})}
    brief = generate_area_brief(frame, '<script>alert(1)</script>', 'FY2025-26 Q4', support_evidence=context,
                                source_metadata={'Source URL': 'javascript:alert(1)', 'Data note': '<iframe>bad</iframe>'})
    assert '<script>' not in brief and '<img src=x' not in brief and '<iframe>' not in brief
    assert '&lt;11' in brief and '&lt;b&gt;Untrusted&lt;/b&gt;' in brief
    assert 'href="javascript:' not in brief
    assert '<td>Unavailable</td>' in brief


@pytest.mark.parametrize('identity', [
    {'Service area': 'Test area'},
    {'Snapshot': 'FY2025-26 Q4'},
    {'Service area': 'Different area', 'Snapshot': 'FY2025-26 Q4'},
    {'Service area': 'Test area', 'Snapshot': pd.NA},
])
@pytest.mark.parametrize('container', [dict, pd.Series, lambda item: pd.DataFrame([item])])
def test_incomplete_or_mismatched_signal_identity_never_publishes_a_flag(identity, container):
    signal = container({**identity, 'Provider presence': 'Unrelated flag'})
    brief = generate_area_brief(_frame(), 'Test area', 'FY2025-26 Q4', signals=signal)
    assert 'Unrelated flag' not in brief
    assert 'Not supplied for the selected snapshot' in brief


def test_remoteness_classification_uses_snapshot_validation_and_population_share():
    frame = _frame()
    frame['remoteness_category'] = 'Major Cities of Australia'
    frame['remoteness_reference_year'] = 2021
    frame['remoteness_dominant_population_share'] = .851
    frame['remoteness_benchmark_status'] = 'unavailable_unvalidated_remoteness'
    frame.loc[1, 'remoteness_benchmark_status'] = 'validated_population_weighted_remoteness'
    now = generate_area_brief(frame, 'Test area', 'FY2025-26 Q4')
    assert 'Major Cities of Australia (2021 Census) covers 85.1% of the mapped population' in now
    then = generate_area_brief(frame, 'Test area', 'FY2025-26 Q3')
    assert 'No validated remoteness classification' in then
    assert 'Major Cities of Australia' not in then


def test_lower_bound_notes_follow_the_affected_total_and_per_plan_values_only():
    frame = _frame()
    frame.loc[2, 'service_area_payment_amount'] = 4000000
    frame.loc[2, 'payment_data_status'] = 'official_support_class_aggregate'
    local = generate_area_brief(frame, 'Test area', 'FY2025-26 Q4')
    assert 'Selected area lower bound (2 suppressed rows)</td><td>$2,000,000</td>' in local
    assert 'Selected area lower bound (2 suppressed rows)</td><td>$20,000</td>' in local
    assert 'National reference lower bound' not in local
    frame.loc[1, 'payment_item_rows_suppressed'] = 0
    frame.loc[1, 'payment_data_status'] = 'no_suppressed_item_amounts_detected'
    frame.loc[2, 'payment_data_status'] = 'national_item_sum_fallback_lower_bound'
    national = generate_area_brief(frame, 'Test area', 'FY2025-26 Q4')
    assert 'Selected area lower bound' not in national
    assert national.count('National reference lower bound') == 2
    frame.loc[1, 'service_area_payment_amount'] = None
    frame.loc[1, 'payment_data_status'] = 'lower_bound_suppressed_item_amounts'
    missing = generate_area_brief(frame, 'Test area', 'FY2025-26 Q4')
    assert 'Selected area lower bound' not in missing
