import numpy as np
import pandas as pd
import pytest

from ndis_explorer import (prepare_panel,normalised_history,actual_history_chart,trend_chart,ranking_data,ranking_chart,
                           saturation_data,saturation_chart,METRICS,_reference,_reference_details,_snapshot_references)


def _panel():
    rows=[]
    for quarter,date in [('Q1','2026-03-31'),('Q2','2026-06-30')]:
        for area,plans,population,funding,util,providers in [('Australia',1000,10000,100,60,100),('A',100,1000,200,30,1),('B',50,1000,50,80,20)]:
            rows.append(dict(quarter=quarter,quarter_end_date=date,ndis_service_area=area,support_type='All supports',
                             funded_plans_count=plans,population_2025_erp=population,mean_plan_funding=funding,
                             mean_plan_utilisation=util,active_provider_count_quarter=providers))
    return prepare_panel(pd.DataFrame(rows))


def test_benchmark_is_selected_same_quarter_value_not_first_area_value():
    panel=_panel()
    data=normalised_history(panel,None,'A','All supports','National mean')
    funding=data.loc[data.metric.eq('mean_plan_funding')]
    assert funding.benchmark_value.eq(100).all()
    assert funding['index'].eq(200).all()
    own=normalised_history(panel,None,'A','All supports','Historical baseline')
    assert own['index'].eq(100).all()
    trend_chart(data).to_dict(validate=True)


def test_future_benchmark_uses_projected_reference_and_no_zero_denominator():
    predictions=[]
    for area in ['Australia','A','B']:
        for metric in METRICS:
            value=200 if metric=='mean_plan_funding' else 50
            if area=='A':value*=2
            predictions.append(dict(quarter='Q3',quarter_end_date=pd.Timestamp('2026-09-30'),ndis_service_area=area,
                                    support_type='All supports',metric=metric,value=value,model='Ridge'))
    data=normalised_history(_panel(),pd.DataFrame(predictions),'A','All supports','National mean')
    projected=data.loc[data.kind.eq('Projection')]
    assert projected.loc[projected.metric.ne('providers_per_1000_plans'),'index'].eq(200).all()
    assert projected.loc[projected.metric.eq('providers_per_1000_plans'),'index'].iloc[0]==pytest.approx(200/150*100)
    assert projected.loc[projected.metric.ne('providers_per_1000_plans'),'benchmark_gap_pct'].eq(100).all()
    assert projected.loc[projected.metric.eq('providers_per_1000_plans'),'benchmark_gap_pct'].iloc[0]==pytest.approx(100/75*100-100)
    panel=_panel();panel.loc[panel.ndis_service_area.eq('Australia'),'mean_plan_funding']=0
    data=normalised_history(panel,None,'A','All supports','National mean')
    assert data.loc[data.metric.eq('mean_plan_funding'),'index'].isna().all()


def test_trends_show_each_quarters_deviation_instead_of_absolute_growth():
    panel=_panel()
    panel.loc[panel.ndis_service_area.eq('Australia')&panel.quarter.eq('Q2'),'mean_plan_funding']=200
    panel.loc[panel.ndis_service_area.eq('A')&panel.quarter.eq('Q2'),'mean_plan_funding']=240
    data=normalised_history(panel,None,'A','All supports','National mean')
    funding=data.loc[data.metric.eq('mean_plan_funding')].sort_values('quarter_end_date')
    assert funding.value.tolist()==[200,240]  # The area grows in absolute terms.
    assert funding.benchmark_value.tolist()==[100,200]  # Its benchmark also changes.
    assert funding.benchmark_gap_pct.tolist()==[100,20]  # Relative deviation falls.
    spec=trend_chart(data).to_dict(validate=True)
    assert spec['layer'][0]['encoding']['y']['field']=='benchmark_gap_pct'
    domain=spec['layer'][0]['encoding']['y']['scale']['domain']
    assert domain[0]==-domain[1]


def test_full_timeline_starts_at_earliest_observation_without_requiring_four_shared_measures():
    panel=_panel()
    panel.loc[panel.quarter.eq('Q1'),['mean_plan_funding','mean_plan_utilisation','active_provider_count_quarter']]=np.nan
    data=normalised_history(panel,None,'A','All supports','National mean')
    spec=trend_chart(data).to_dict(validate=True)
    x=spec['layer'][0]['encoding']['x']
    assert x['scale']['domain'][0]=='2026-03-31T00:00:00'
    assert x['scale']['nice'] is False
    assert x['axis']['values'][0]=='2026-03-31T00:00:00'
    assert data.loc[data.metric.eq('funded_plans_per_1000'),'index'].notna().sum()==2


def test_historical_trend_reference_stays_fixed_and_is_labelled_separately():
    panel=_panel()
    panel.loc[panel.ndis_service_area.eq('A')&panel.quarter.eq('Q2'),'mean_plan_funding']=240.
    data=normalised_history(panel,None,'A','All supports','Historical baseline')
    funding=data.loc[data.metric.eq('mean_plan_funding')].sort_values('quarter_end_date')
    assert funding.benchmark_value.tolist()==[200.,200.]
    assert funding.benchmark_gap_pct.tolist()==[0.,20.]
    spec=trend_chart(data).to_dict(validate=True)
    assert spec['layer'][0]['encoding']['y']['title']=='Difference from historical baseline (%)'


def test_previous_quarter_does_not_bridge_missing_quarters():
    panel=_panel()
    panel.loc[panel.quarter.eq('Q2'),'quarter_end_date']=pd.Timestamp('2026-09-30')
    data=normalised_history(panel,None,'A','All supports','Previous quarter')
    assert data['index'].isna().all()


def test_area_absent_at_cutoff_retains_keys_for_source_join_and_value_table():
    panel=_panel()
    data=normalised_history(panel,None,'Other Territories','All supports','National mean')
    keys=['quarter','ndis_service_area','support_type']
    joined=data.merge(panel[keys],on=keys,how='left',validate='many_to_one')
    assert joined.empty
    assert set(normalised_history(panel,None,'A','All supports','National mean'))==set(joined)


def test_actual_panels_share_time_axis_when_providers_start_later():
    panel=_panel()
    panel.loc[panel.quarter.eq('Q1'),'active_provider_count_quarter']=np.nan
    data=normalised_history(panel,None,'A','All supports','National mean')
    spec=actual_history_chart(data).to_dict(validate=True)
    for child in spec['vconcat']:
        assert child['layer'][0]['encoding']['x']['scale']['domain']==['2026-03-31T00:00:00','2026-06-30T00:00:00']
    assert len(spec['datasets'][spec['vconcat'][-1]['data']['name']])==1


@pytest.mark.parametrize('first_date,changed_basis,expected_anchors',[
    ('2026-09-30',False,1),('2026-12-31',False,0),('2026-09-30',True,0),
])
def test_projection_line_joins_only_next_compatible_quarter_and_keeps_actual_tooltip(first_date,changed_basis,expected_anchors):
    data=normalised_history(_panel(),None,'A','All supports','National mean')
    data=data.loc[data.metric.eq('mean_plan_funding')]
    estimate=data.iloc[[-1]].assign(kind='Projection',model='Test',quarter_end_date=pd.Timestamp(first_date))
    if changed_basis:estimate['basis']='changed exposure'
    data=pd.concat([data,estimate],ignore_index=True)
    spec=trend_chart(data).to_dict(validate=True)
    rows=spec['datasets'][spec['data']['name']]
    anchors=[row for row in rows if row['line_anchor']]
    assert len(anchors)==expected_anchors
    assert 'shape' not in spec['layer'][0]['encoding']
    assert spec['layer'][0]['mark']['point'] is False
    assert 'shape' in spec['layer'][1]['encoding']
    assert 'strokeDash' not in spec['layer'][1]['encoding']
    assert all(row['evidence_type']=='Actual' for row in anchors)
    assert sum(row['evidence_type']=='Projection' for row in rows)==1
    assert 'line_anchor' in spec['layer'][1]['transform'][0]['filter']
    assert 'evidence_type' in [tip['field'] for tip in spec['layer'][1]['encoding']['tooltip']]
    assert 'line_anchor' not in data


def test_ranking_stacks_preserve_the_actual_metric_and_all_areas():
    data=ranking_data(_panel(),'All supports','Q2','mean_plan_funding')
    assert data.ndis_service_area.tolist()==['A','B']
    assert data.value.tolist()==[200,50]
    assert data['index'].tolist()==[200,50]
    assert data.benchmark_gap_pct.tolist()==[100,-50]
    spec=ranking_chart(data,'mean_plan_funding').to_dict(validate=True)
    assert spec['layer'][0]['encoding']['x']['stack']=='zero'
    assert spec['layer'][0]['encoding']['y']['sort']==['A','B']
    assert spec['layer'][0]['encoding']['x']['scale']['domain']==[-105,105]
    assert spec['layer'][-1]['encoding']['x']['field']=='Reference'
    pinned=ranking_chart(data,'mean_plan_funding','B').to_dict()['layer']
    assert pinned[1]['mark']['stroke']=='white'
    assert pinned[2]['mark']['stroke']=='#071A38'
    assert 'stroke' not in pinned[2]['encoding']


def test_ranking_orders_by_relative_difference_and_withholds_missing_references():
    panel=_panel()
    panel.loc[panel.ndis_service_area.eq('A')&panel.quarter.eq('Q2'),'mean_plan_funding']=220
    panel.loc[panel.ndis_service_area.eq('B')&panel.quarter.eq('Q2'),'mean_plan_funding']=100
    data=ranking_data(panel,'All supports','Q2','mean_plan_funding','Historical baseline')
    assert data.ndis_service_area.tolist()==['B','A']
    assert np.allclose(data.benchmark_gap_pct,[100,10])
    assert data.Rank.tolist()==[1,2]
    panel.loc[panel.ndis_service_area.eq('B')&panel.quarter.eq('Q1'),'mean_plan_funding']=np.nan
    panel.loc[panel.ndis_service_area.eq('Australia'),'mean_plan_funding']=np.nan
    data=ranking_data(panel,'All supports','Q2','mean_plan_funding','National mean')
    assert data.benchmark_gap_pct.isna().all() and data.Rank.isna().all()


def test_remoteness_mean_uses_only_validated_same_class_service_areas():
    panel=_panel()
    panel['remoteness_category']='Major Cities of Australia'
    panel['remoteness_benchmark_status']='validated'
    data=normalised_history(panel,None,'A','All supports','Remoteness mean')
    funding=data.loc[data.metric.eq('mean_plan_funding')]
    assert funding.benchmark_value.eq(125).all() and funding['index'].eq(160).all()
    panel['remoteness_benchmark_status']='unavailable_unvalidated_remoteness'
    data=normalised_history(panel,None,'A','All supports','Remoteness mean')
    assert data['index'].isna().all()
    panel['remoteness_benchmark_status']='validated'
    panel.loc[panel.ndis_service_area.eq('B'),'remoteness_category']='Inner Regional Australia'
    data=normalised_history(panel,None,'A','All supports','Remoteness mean')
    assert data['benchmark_value'].isna().all()
    assert data['index'].isna().all()
    assert data.benchmark_peer_count.eq(1).all()


def test_saturation_combines_density_utilisation_and_providers_per_100():
    data=saturation_data(_panel(),'All supports','Q2').set_index('ndis_service_area')
    assert data.loc['A','funding_density_per_1000']==20000
    assert data.loc['A','funding_index']==200
    assert data.loc['A','utilisation_index']==50
    assert data.loc['A','providers_per_100_plans']==1
    assert data.loc['A','Pattern']=='Combined metric pattern'
    assert data.loc['B','Pattern']=='Other recorded pattern'
    saturation_chart(data.reset_index()).to_dict(validate=True)
    panel=_panel();panel.loc[panel.ndis_service_area.eq('A'),'active_provider_count_quarter']=np.nan
    assert saturation_data(panel,'All supports','Q2').set_index('ndis_service_area').loc['A','Pattern']=='Incomplete evidence'


def test_market_labels_face_inward_at_the_plot_edges():
    data=saturation_data(_panel(),'All supports','Q2')
    for area,align in [('A','right'),('B','left')]:
        text=saturation_chart(data,area).to_dict(validate=True)['layer'][-1]['mark']
        assert text['align']==align
        assert (text['dx']<0)==(align=='right')


def test_service_type_missing_values_never_borrow_whole_area_figures():
    panel=_panel();speech=panel.copy();speech['support_type']='Speech therapy'
    speech[['funded_plans_count','mean_plan_funding','mean_plan_utilisation','active_provider_count_quarter']]=np.nan
    combined=pd.concat([panel,speech],ignore_index=True)
    data=normalised_history(combined,None,'A','Speech therapy','Historical baseline')
    assert data.value.isna().all() and data['index'].isna().all()
    saturation=saturation_data(combined,'Speech therapy','Q2')
    assert saturation.Pattern.eq('Incomplete evidence').all()


def test_six_month_commitments_are_not_compared_with_annualised_funding():
    panel=_panel()
    panel['mean_plan_funding_basis']='annualised_current_plan_mean'
    panel.loc[panel.ndis_service_area.eq('Australia'),'mean_plan_funding_basis']='average_committed_support_six_month_exposure_AUD_not_annualised'
    data=normalised_history(panel,None,'A','All supports','National mean')
    assert data.loc[data.metric.eq('mean_plan_funding'),'index'].isna().all()
    country=normalised_history(panel,None,'Australia','All supports','Historical baseline')
    assert country.loc[country.metric.eq('mean_plan_funding'),'unit'].eq('AUD / six-month exposure').all()


def _remoteness_panel():
    panel=_panel()
    third=panel.loc[panel.ndis_service_area.eq('B')].copy()
    third.ndis_service_area='C'
    third.funded_plans_count=75
    third.mean_plan_funding=150
    third.mean_plan_utilisation=50
    third.active_provider_count_quarter=8
    panel=prepare_panel(pd.concat([panel,third],ignore_index=True))
    panel['remoteness_category']='Major Cities of Australia'
    panel['remoteness_benchmark_status']='validated_census_population'
    panel['funded_plans_count_basis']='current_approved_plan_participants'
    panel['mean_plan_funding_basis']='annualised_current_plan_mean'
    panel['mean_plan_utilisation_basis']='payments_divided_by_budget_same_annual_exposure'
    panel['active_provider_count_quarter_basis']='registered_paid_quarter_agency_managed'
    return panel


@pytest.mark.parametrize('metric,field',[
    ('funded_plans_per_1000','funded_plans_count_basis'),
    ('mean_plan_funding','mean_plan_funding_basis'),
    ('mean_plan_utilisation','mean_plan_utilisation_basis'),
    ('providers_per_1000_plans','active_provider_count_quarter_basis'),
    ('providers_per_1000_plans','funded_plans_count_basis'),
    ('funding_density_per_1000','funded_plans_count_basis'),
    ('funding_density_per_1000','mean_plan_funding_basis'),
])
def test_remoteness_excludes_incompatible_primitive_scopes_and_ratio_denominators(metric,field):
    panel=_remoteness_panel()
    panel.loc[panel.ndis_service_area.eq('B'),field]='different_six_month_all_management_scope'
    date=panel.quarter_end_date.max()
    value,label,count=_reference_details(panel,panel,'A',metric,date,'Remoteness mean')
    expected=panel.loc[panel.quarter_end_date.eq(date)&panel.ndis_service_area.isin(['A','C']),metric].mean()
    assert value==pytest.approx(expected)
    assert label=='Major Cities of Australia'
    assert count==2
    assert _reference(panel,panel,'A',metric,date,'Remoteness mean')==(value,label)


def test_missing_or_infinite_peers_withhold_reference_instead_of_creating_equality():
    panel=_remoteness_panel()
    panel['mean_plan_funding']=panel.mean_plan_funding.astype(float)
    panel.loc[panel.ndis_service_area.eq('B'),'mean_plan_funding']=np.inf
    panel.loc[panel.ndis_service_area.eq('C'),'mean_plan_funding']=np.nan
    data=normalised_history(panel,None,'A','All supports','Remoteness mean')
    funding=data.loc[data.metric.eq('mean_plan_funding')]
    assert funding.benchmark_peer_count.eq(1).all()
    assert funding.benchmark_value.isna().all()
    assert funding.benchmark_gap_pct.isna().all()
    ranked=ranking_data(panel,'All supports','Q2','mean_plan_funding','Remoteness mean')
    assert ranked.Rank.isna().all()
    assert ranked.benchmark_gap_pct.isna().all()


def test_future_remoteness_references_inherit_latest_area_specific_primitive_bases():
    panel=_remoteness_panel()
    panel.loc[panel.ndis_service_area.eq('B'),'active_provider_count_quarter_basis']='six_month_all_management_scope'
    panel.loc[panel.ndis_service_area.eq('B'),'mean_plan_utilisation_basis']='different_utilisation_exposure'
    predictions=[]
    for area in ['Australia','A','B','C']:
        for metric in METRICS:
            value={'A':20,'B':1000,'C':80,'Australia':200}[area]
            predictions.append(dict(quarter='Q3',quarter_end_date=pd.Timestamp('2026-09-30'),ndis_service_area=area,
                                    support_type='All supports',metric=metric,value=value,model='Ridge'))
    data=normalised_history(panel,pd.DataFrame(predictions),'A','All supports','Remoteness mean')
    future=data.loc[data.kind.eq('Projection')]
    for metric in ['providers_per_1000_plans','mean_plan_utilisation']:
        row=future.loc[future.metric.eq(metric)].iloc[0]
        assert row.benchmark_peer_count==2
        assert row.benchmark_value==50
        assert row.benchmark_gap_pct==pytest.approx(-60)
    spec=trend_chart(data).to_dict(validate=True)
    assert 'benchmark_peer_count' in [tip['field'] for tip in spec['layer'][0]['encoding']['tooltip']]


def test_observed_blank_basis_is_not_replaced_by_older_known_basis():
    panel=_remoteness_panel()
    panel.loc[panel.ndis_service_area.eq('B')&panel.quarter.eq('Q2'),'mean_plan_utilisation_basis']=' '
    date=panel.quarter_end_date.max()
    value,_,count=_reference_details(panel,panel,'A','mean_plan_utilisation',date,'Remoteness mean')
    assert value==40 and count==2
    # Unknown metadata for the selected area makes comparability unknowable.
    panel.loc[panel.ndis_service_area.eq('A')&panel.quarter.eq('Q2'),'mean_plan_utilisation_basis']=None
    value,_,count=_reference_details(panel,panel,'A','mean_plan_utilisation',date,'Remoteness mean')
    assert pd.isna(value) and count==0


def test_peer_counts_are_exposed_for_ranking_saturation_and_missing_comparisons():
    panel=_remoteness_panel()
    ranked=ranking_data(panel,'All supports','Q2','mean_plan_utilisation','Remoteness mean')
    assert ranked.benchmark_peer_count.eq(3).all()
    ranking_spec=ranking_chart(ranked,'mean_plan_utilisation').to_dict(validate=True)
    assert 'benchmark_peer_count' in [tip['field'] for tip in ranking_spec['layer'][0]['encoding']['tooltip']]
    saturation=saturation_data(panel,'All supports','Q2','Remoteness mean')
    peer_columns=[column for column in saturation if column.startswith('reference_peer_count_')]
    assert len(peer_columns)==3
    assert saturation[peer_columns].eq(3).all().all()
    saturation_spec=saturation_chart(saturation).to_dict(validate=True)
    tooltips=[tip['field'] for tip in saturation_spec['layer'][0]['encoding']['tooltip']]
    assert set(peer_columns).issubset(tooltips)
    panel.loc[panel.ndis_service_area.isin(['B','C']),'active_provider_count_quarter']=np.nan
    saturation=saturation_data(panel,'All supports','Q2','Remoteness mean').set_index('ndis_service_area')
    assert saturation.loc['A','reference_peer_count_providers_per_1000_plans']==1
    assert pd.isna(saturation.loc['A','reference_providers_per_1000_plans'])
    assert saturation.loc['A','Pattern']=='Incomplete evidence'


@pytest.mark.parametrize('metric,field',[
    ('mean_plan_utilisation','mean_plan_utilisation_basis'),
    ('providers_per_1000_plans','active_provider_count_quarter_basis'),
])
def test_national_reference_withholds_incompatible_provider_or_utilisation_scope(metric,field):
    panel=_remoteness_panel()
    panel.loc[panel.ndis_service_area.eq('Australia'),field]='incompatible_source_exposure'
    ranked=ranking_data(panel,'All supports','Q2',metric,'National mean')
    if metric=='providers_per_1000_plans':
        locals=panel.loc[panel.quarter.eq('Q2')&panel.ndis_service_area.ne('Australia'),metric]
        assert ranked.benchmark_value.eq(locals.mean()).all()
        assert ranked.benchmark_peer_count.eq(3).all()
    else:
        assert ranked.benchmark_value.isna().all()
        assert ranked.benchmark_peer_count.eq(0).all()
        assert ranked.benchmark_gap_pct.isna().all()


def test_national_local_provider_reference_is_mean_of_compatible_area_rates_not_unique_country_ratio():
    panel=_remoteness_panel()
    current=panel.loc[panel.quarter.eq('Q2')&panel.ndis_service_area.ne('Australia')]
    value,label,count=_reference_details(panel,panel,'A','providers_per_1000_plans',pd.Timestamp('2026-06-30'),'National mean')
    assert value==pytest.approx(current.providers_per_1000_plans.mean())
    assert count==3 and 'service-area' in label
    panel.loc[panel.ndis_service_area.eq('Australia'),'active_provider_count_quarter']=999999
    changed=prepare_panel(panel)
    assert _reference_details(changed,changed,'A','providers_per_1000_plans',pd.Timestamp('2026-06-30'),'National mean')[0]==pytest.approx(value)
    assert pd.isna(_reference_details(changed,changed,'Australia','providers_per_1000_plans',pd.Timestamp('2026-06-30'),'Other-area median')[0])


def test_historical_baseline_skips_unverified_seed_but_keeps_observation_visible():
    panel=_panel();panel['mean_plan_funding_source']='official_retained'
    panel.loc[panel.quarter.eq('Q1'),'mean_plan_funding_source']='canonical:inherited_seed_unverified'
    panel.loc[panel.ndis_service_area.eq('A')&panel.quarter.eq('Q2'),'mean_plan_funding']=300
    data=normalised_history(panel,None,'A','All supports','Historical baseline')
    funding=data.loc[data.metric.eq('mean_plan_funding')]
    assert funding.benchmark_value.eq(300).all()
    assert funding.loc[funding.quarter.eq('Q1'),'value'].iloc[0]==200
    assert funding.loc[funding.quarter.eq('Q1'),'evidence_status'].iloc[0]=='Unverified inherited source'


def test_saturation_margin_is_explicit_and_temporal_modes_are_not_spatial_classifiers():
    panel=_panel()
    loose=saturation_data(panel,'All supports','Q2','Other-area median',0)
    strict=saturation_data(panel,'All supports','Q2','Other-area median',100)
    assert loose.Pattern.eq('Combined metric pattern').sum()>=strict.Pattern.eq('Combined metric pattern').sum()
    assert strict.comparison_margin_pct.eq(100).all()
    assert {'funding_gap_pct','utilisation_gap_pct','provider_gap_pct','provider_benchmark_basis'}.issubset(strict)
    with pytest.raises(ValueError,match='spatial benchmark'):saturation_data(panel,'All supports','Q2','Historical baseline')


def test_shared_snapshot_pools_preserve_each_areas_basis_and_peer_exclusion():
    panel=_remoteness_panel()
    panel.loc[panel.ndis_service_area.eq('B'),'mean_plan_funding_basis']='different_exposure'
    panel.loc[panel.ndis_service_area.eq('C'),'active_provider_count_quarter_basis']=None
    snapshot=panel.loc[panel.quarter.eq('Q2')&panel.ndis_service_area.ne('Australia')]
    for benchmark in ['National mean','Remoteness mean','Other-area median']:
        for metric in [*METRICS,'funding_density_per_1000']:
            shared=_snapshot_references(panel,snapshot,metric,benchmark)
            individual=[_reference_details(panel,panel,row.ndis_service_area,metric,row.quarter_end_date,benchmark) for row in snapshot.itertuples()]
            for actual,expected in zip(shared,individual):
                if pd.isna(expected[0]):assert pd.isna(actual[0])
                else:assert actual[0]==pytest.approx(expected[0])
                assert actual[1:]==expected[1:]
