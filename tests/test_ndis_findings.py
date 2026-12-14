"""Evidence-dependent findings distinguish absent flags, missingness and gaps."""
import numpy as np
import pandas as pd

from ndis_findings import (
    comparison_findings,
    atlas_findings,
    indexed_trend_findings,
    signal_findings,
    trend_findings,
)


def _signal(**changes):
    row = {
        'Service area': 'Example',
        'Provider presence': 'No joint provider decline / plan growth',
        'Utilisation signal': 'At/above national utilisation',
        'Competition signal': 'At/below area-peer median',
        'Observed flags': 0,
        'Evidence available': '3/3 screening measures; quality/workforce absent',
    }
    row.update(changes)
    return row


def _fmt(value, metric, signed=False):
    return f'{value:+.1f}' if signed else f'{value:.1f}'


def _indexed():
    labels = {
        'funded_plans_per_1000': 'Plans per 1,000 residents',
        'mean_plan_funding': 'Mean annualised plan funding',
        'mean_plan_utilisation': 'Mean plan utilisation',
        'providers_per_1000_plans': 'Providers per 1,000 funded plans',
    }
    rows = []
    dates = pd.to_datetime(['2025-03-31', '2025-06-30', '2025-09-30', '2025-12-31'])
    for metric, label in labels.items():
        values = [100, np.nan, np.nan, 95] if metric.startswith('providers_') else [100, 105, 110, 115]
        for index, (date, value) in enumerate(zip(dates, values), start=1):
            rows.append({'metric': metric, 'Measure': label, 'quarter': f'Q{index}',
                         'quarter_end_date': date, 'baseline_quarter': 'Q1', 'index': value})
    return pd.DataFrame(rows)


def test_no_flags_uses_plain_none_observed_finding():
    findings = signal_findings(pd.DataFrame([_signal()]))
    assert len(findings) == 2
    assert findings[0] == 'None of the three screening flags is observed in the selected area.'
    assert not any('most frequent' in finding for finding in findings)
    assert '3 of 3 screening observations are available' in findings[1]


def test_all_missing_evidence_does_not_claim_three_unflagged_measures():
    findings = signal_findings(pd.DataFrame([_signal(**{
        'Provider presence': 'Insufficient comparable history',
        'Utilisation signal': 'Unavailable',
        'Competition signal': 'Not yet available',
    })]))
    assert findings[0] == 'No screening observations are available for the selected areas.'
    assert '0 of 3' in findings[1]
    assert '3 are unavailable' in findings[1]
    assert not any('None of the three screening flags' in finding for finding in findings)


def test_partial_evidence_zero_flags_discloses_coverage_from_statuses():
    signals = pd.DataFrame([_signal(**{
        'Provider presence': 'Insufficient comparable history',
        'Competition signal': None,
        'Evidence available': 'stale or malformed coverage text',
    })]).astype({'Provider presence': 'string', 'Utilisation signal': 'string', 'Competition signal': 'string'})
    findings = signal_findings(signals)
    assert 'in the available data' in findings[0]
    assert '1 of 3' in findings[1]
    assert '2 are unavailable' in findings[1]
    assert 'not an unflagged result' in findings[1]


def test_flag_counts_follow_actual_statuses_and_retain_tied_leaders():
    findings = signal_findings(pd.DataFrame([
        _signal(**{'Provider presence': 'Provider count fell while plans grew',
                   'Utilisation signal': 'Below national utilisation',
                   'Competition signal': 'Unavailable', 'Observed flags': 0}),
        _signal(**{'Service area': 'Second'}),
    ]))
    assert findings[0].startswith('1 of 2 shown areas have at least two observed flags: Example')
    assert 'flags are provider decline alongside plan growth, below-national utilisation' in findings[1]
    assert 'above-peer concentration' not in findings[1]
    assert '5 of 6' in findings[2]


def test_sparse_index_history_adds_coverage_and_does_not_bridge_provider_gap():
    findings = indexed_trend_findings(_indexed())
    assert len(findings) == 4
    assert 'providers per 1,000 funded plans, -5.0%' in findings[1]
    assert '+5.0 index points' in findings[2]
    assert 'Providers per 1,000 funded plans' not in findings[2]
    assert 'Providers per 1,000 funded plans (2 of 4 snapshots reported)' in findings[3]
    assert 'do not establish a continuous trend' in findings[3]


def test_indexed_latest_missing_series_is_unavailable_without_error():
    data = _indexed()
    data = data.loc[~(data.metric.eq('providers_per_1000_plans') & data.quarter.eq('Q4'))]
    findings = indexed_trend_findings(data)
    assert 'providers per 1,000 funded plans, unavailable at the latest snapshot' in findings[1]
    assert indexed_trend_findings(data.iloc[:0]) == ['No shared baseline is available for the selected indexed measures.']


def test_trend_does_not_call_change_across_missing_snapshot_a_single_snapshot_movement():
    history = pd.DataFrame({'quarter': ['Q1', 'Q2', 'Q3'],
                            'quarter_end_date': pd.to_datetime(['2025-03-31', '2025-06-30', '2025-09-30']),
                            'value': [10, np.nan, 30]})
    findings = trend_findings(history, 'value', _fmt)
    assert any('Change since Q1: +20.0 across 2 reported snapshots' in finding for finding in findings)
    assert not any('largest' in finding for finding in findings)
    assert '1 of 3 snapshots have unavailable values' in findings[-1]


def test_unavailable_projection_is_excluded_from_unchanged_count():
    table = pd.DataFrame({'ndis_service_area': ['Stable', 'Unknown'], 'change': [0, np.nan],
                          'latest_actual': [100, 100], 'forecast_low': [90, np.nan],
                          'forecast_high': [110, np.nan]})
    findings = comparison_findings(table, 'value', _fmt)
    assert 'Among 1 comparable areas, 0 increase, 0 decrease and 1 remain unchanged' in findings[1]
    assert '1 selected areas have unavailable projected changes' in findings[-1]
    assert 'missing projections are not unchanged values' in comparison_findings(table.iloc[1:], 'value', _fmt)[0]


def _atlas_history():
    rows=[]
    for name,gaps,values in [('Alpha',[-3,-4,-5,-8],[90,95,96,97]),('Beta',[2,2,2,2],[92,93,94,95])]:
        for number,date,gap,value in zip(range(1,5),pd.date_range('2025-03-31',periods=4,freq='QE'),gaps,values):
            rows.append({'ndis_service_area':name,'quarter':f'Q{number}','quarter_end_date':date,
                         'value':value,'_map_score':gap,'_insight_verified':True})
    return pd.DataFrame(rows)


def test_atlas_identifies_persistent_widening_gap_despite_rising_observed_values():
    history=_atlas_history()
    findings=atlas_findings(history.loc[history.quarter.eq('Q4')],'value',_fmt,'the reference',history=history)
    assert 'Alpha' in findings[0] and '-5.0 in Q3 to -8.0 in Q4' in findings[0]
    assert 'all 4 recent comparable quarters' in findings[0]
    assert 'reference increased by more' in findings[0]


def test_atlas_does_not_bridge_missing_or_unverified_quarters():
    for missing in [True,False]:
        history=_atlas_history()
        prior=history.ndis_service_area.eq('Alpha')&history.quarter.eq('Q3')
        if missing:history=history.loc[~prior]
        else:history.loc[prior,'_insight_verified']=False
        findings=atlas_findings(history.loc[history.quarter.eq('Q4')],'value',_fmt,'the reference',history=history)
        assert not any('Moving further' in text for text in findings)


def test_atlas_distinguishes_number_of_areas_from_funded_plan_scale():
    data=pd.DataFrame({'ndis_service_area':list('ABCDE'),'value':[20,20,20,20,9],
                       '_map_score':[10,10,10,10,-1],'funded_plans_count':[1,1,1,1,96]})
    findings=atlas_findings(data,'value',_fmt,'the reference')
    assert 'smaller districts' in findings[0]
    assert '4 of 5 areas (80%)' in findings[0]
    assert 'contain 4% of reported funded plans' in findings[0]


def test_atlas_joint_pattern_changes_with_the_selected_reference():
    data=pd.DataFrame({'ndis_service_area':['Alpha','Beta'],'top10_payment_share_pct':[78,20],
                       '_map_score':[50,-5],'_insight_gap_mean_plan_utilisation':[-10,2]})
    first=atlas_findings(data,'top10_payment_share_pct',_fmt,'the first reference')
    assert 'High payment concentration and lower budget use coincide' in first[0]
    assert '1 of 2 comparable areas' in first[0] and '10.0 percentage points' in first[0]
    data['_insight_gap_mean_plan_utilisation']=[5,2]
    second=atlas_findings(data,'top10_payment_share_pct',_fmt,'another reference')
    assert first!=second
    assert not any('coincide' in text for text in second)


def test_atlas_explains_provider_density_decline_even_when_provider_numbers_grow():
    data=pd.DataFrame({'ndis_service_area':['Alpha','Beta'],'providers_per_1000_plans':[30,40],
                       '_map_score':[-5,5],'_insight_plan_growth_pct':[10,5],
                       '_insight_provider_growth_pct':[1,10],'_insight_density_change_pct':[-8.2,4.8]})
    findings=atlas_findings(data,'providers_per_1000_plans',_fmt,'the reference')
    assert 'falling behind plan growth in 1 of 2' in findings[0]
    assert 'plans changed by +10.0%' in findings[0] and 'providers by +1.0%' in findings[0]
    assert 'reducing providers per 1,000 plans by 8.2%' in findings[0]
