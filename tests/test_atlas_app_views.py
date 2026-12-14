"""Application-level regression coverage for each distinct rendering path."""
from pathlib import Path
from streamlit.testing.v1 import AppTest
from ndis_atlas_app import NAV_ITEMS, APP_TITLE, _trend, _atlas_slice, _format_value, _requested_states
from ndis_data import load_canonical,national_rows
from src.update_supply_evidence import publish_competition


def test_every_public_view_renders_without_app_exception():
    entry=str(Path('app/ndis_atlas_app.py'))
    app=AppTest.from_file(entry,default_timeout=90).run()
    assert not app.exception
    masthead = next(item.value for item in app.markdown if f'<h1>{APP_TITLE}</h1>' in item.value)
    assert 'class="gm-bar"' in masthead and 'class="gm-mark"' in masthead
    assert masthead.count('class="atlas-nav-tab ') + masthead.count('class="atlas-nav-tab"') == len(NAV_ITEMS)
    assert masthead.count('aria-current="page"') == 1
    assert any('class="gm-footer"' in item.value for item in app.markdown)
    assert any('--gm-tint: #edf3fa' in item.value for item in app.markdown)
    for indicator in ['Provider concentration — top-ten payment share','Provider presence: quarterly change','Plan utilisation','Plans per 1,000 residents','Mean annualised plan funding','Providers per 1,000 funded plans']:
        app=AppTest.from_file(entry,default_timeout=90)
        app.query_params.update(view='Atlas',metric=indicator)
        app.run()
        assert not app.exception,indicator
    for view in NAV_ITEMS[1:]:
        app=AppTest.from_file(entry,default_timeout=90)
        app.query_params.update(view=view)
        app.run()
        assert not app.exception,view
        expected='Recorded market patterns' if view=='Saturation' else view
        assert any(h.value==expected for h in app.subheader),view


def test_trends_keep_one_unit_per_chart():
    frame,_=load_canonical()
    spec=_trend(national_rows(frame),'mean_plan_utilisation').to_dict()
    assert spec['encoding']['y']['title']=='Utilisation (%)'
    assert spec['encoding']['color']['scale']['domain']==['Australia']


def test_competition_source_has_unique_area_period_class_and_all_current_areas():
    import pandas as pd
    data=pd.read_csv('data/published/provider_competition.csv')
    assert not data.duplicated(['quarter_end_date','ndis_service_area','support_class']).any()
    latest=data.loc[data.quarter_end_date.eq(data.quarter_end_date.max())&data.support_class.eq('ALL')]
    assert latest.ndis_service_area.nunique()==81
    act=latest.loc[latest.ndis_service_area.eq('ACT')].iloc[0]
    assert act.top10_payment_share_pct==23
    assert act.support_period_start=='2025-12-31'
    assert act.support_period_end=='2026-06-30'


def test_atlas_peer_comparison_keeps_reference_when_state_filter_changes():
    import numpy as np
    frame,audit=load_canonical()
    all_areas,metric,reference,_,_=_atlas_slice(frame,audit.latest_quarter,'Provider competition')
    filtered,*_=_atlas_slice(frame,audit.latest_quarter,'Provider competition',['NT'])
    assert reference=='the other-area median'
    assert filtered.state_acronym.eq('NT').all()
    original=all_areas.set_index('ndis_service_area').loc[filtered.ndis_service_area,'_map_score']
    np.testing.assert_allclose(original.to_numpy(),filtered._map_score.to_numpy())
    act=all_areas.loc[all_areas.ndis_service_area.eq('ACT')].iloc[0]
    assert act[metric]==23
    changed,metric,*_=_atlas_slice(frame,audit.latest_quarter,'Provider presence: quarterly change')
    act=changed.loc[changed.ndis_service_area.eq('ACT')].iloc[0]
    history=frame.loc[frame.ndis_service_area.eq('ACT')].sort_values('quarter_end_date')
    expected=(history.active_provider_count_quarter.iloc[-1]/history.active_provider_count_quarter.iloc[-2]-1)*100
    assert np.isclose(act[metric],expected)


def test_atlas_provider_reference_matches_local_rate_pool_and_names_its_basis():
    import pytest
    frame,audit=load_canonical()
    data,metric,reference,what,how=_atlas_slice(frame,audit.latest_quarter,'Providers per 1,000 funded plans',benchmark='National mean')
    assert data.comparison_value.to_numpy()==pytest.approx([data[metric].mean()]*len(data))
    assert reference=='the mean of comparable service-area provider rates'
    assert reference in what and 'national unique-provider ratio is a separate statistic' in how


def test_generated_findings_do_not_manufacture_patterns_from_one_area():
    from ndis_findings import atlas_findings,context_findings
    import pandas as pd
    frame,audit=load_canonical()
    selected,metric,reference,*_=_atlas_slice(frame,audit.latest_quarter,'Provider competition',['ACT'])
    findings=atlas_findings(selected,metric,_format_value,reference)
    assert len(findings)==1
    assert 'ACT' in findings[0] and '23.0%' in findings[0]
    assert 'do not establish a wider pattern' in findings[0]
    suppressed=pd.DataFrame({'Group':['Reported','Suppressed'],'Funded plans':[12,None]})
    findings=context_findings(suppressed,'Funded plans','Group')
    assert len(findings)==3
    assert '1 are suppressed or unavailable' in findings[2]


def test_atlas_table_covers_australia_without_obsolete_state_filter():
    app=AppTest.from_file(str(Path('app/ndis_atlas_app.py')),default_timeout=90)
    app.query_params.update(view='Atlas',states='NT',quarter='FY2025-26 Q3',
                            metric='Plan utilisation',benchmark='Remoteness mean',display='Table')
    app.run()
    assert not app.exception
    assert not app.multiselect
    assert 'states' not in app.query_params
    form=next(item.value for item in app.markdown if '<form class="atlas-filter-stack"' in item.value)
    assert 'value="FY2025-26 Q3" selected' in form
    assert 'value="Remoteness mean" selected' in form
    assert 'value="Table" selected' in form
    assert any('The table contains the same selected observations' in item.value for item in app.caption)
    assert not app.exception
    assert len(app.table)==1
    values=app.table[0].value
    assert list(values)==['Service area','Snapshot','Measure','Observed','Reference value','Difference from reference']
    assert values.Snapshot.eq('FY2025-26 Q3').all()
    assert len(values)==80
    assert values['Service area'].str.endswith('(NT)').any()
    assert values['Service area'].str.endswith('(NSW)').any()
    assert app.query_params['quarter']==['FY2025-26 Q3']


def test_requested_states_accepts_shared_multiselection_and_drops_unknown_values():
    assert _requested_states(['nt,NSW','NT,invalid'],['NSW','NT','QLD'])==['NT','NSW']
    assert _requested_states('', ['NSW','NT'])==[]


def _map_feature(name,x):
    return {'type':'Feature','properties':{'map_key':name,'ndis_service_area':name},
            'geometry':{'type':'Polygon','coordinates':[[[x,-20],[x+.1,-20],[x+.1,-20.1],[x,-20.1],[x,-20]]]}}


def test_filtered_out_map_regions_are_not_links_and_selected_links_keep_context(tmp_path,monkeypatch):
    import json
    import xml.etree.ElementTree as ET
    from urllib.parse import urlparse,parse_qs
    import pandas as pd
    import gm_map
    path=tmp_path/'boundaries.geojson'
    path.write_text(json.dumps({'type':'FeatureCollection','features':[
        _map_feature('Barkly',134),_map_feature('South Western Sydney',151)]}))
    data=pd.DataFrame([{'map_key':'Barkly','ndis_service_area':'Barkly',
                        'quarter':'FY2025-26 Q3','benchmark_basis_label':'Remoteness mean',
                        'mean_plan_utilisation':62,'_map_score':-2}])
    rendered=[]
    monkeypatch.setattr(gm_map.st,'markdown',lambda value,**kwargs:rendered.append(value))
    gm_map.render_australia_svg_map(data,path,'mean_plan_utilisation','Utilisation (%)',{'score_limit':20})
    payload=rendered[0]
    root=ET.fromstring('<root>'+payload+'</root>')
    links=root.findall('.//{http://www.w3.org/2000/svg}a')
    assert len(links)==1
    query=parse_qs(urlparse(links[0].attrib['href']).query)
    assert query['service_area']==['Barkly']
    assert query['quarter']==['FY2025-26 Q3']
    assert query['benchmark']==['Remoteness mean']
    assert 'South Western Sydney' in payload
    assert '62.00%' in payload and '-2.00 percentage points' in payload
    assert 'Not included in this selection.' in payload


def test_provider_change_never_bridges_a_missing_quarter():
    frame,audit=load_canonical()
    dates=frame.quarter_end_date.sort_values().unique()
    frame=frame.loc[~(frame.quarter_end_date.eq(dates[-2])&frame.ndis_service_area.eq('ACT'))]
    changed,metric,*_=_atlas_slice(frame,audit.latest_quarter,'Provider presence: quarterly change')
    assert changed.loc[changed.ndis_service_area.eq('ACT'),metric].isna().all()
    assert changed[metric].notna().any()


def test_missing_first_quarter_provider_change_is_not_reported_as_join_failure(tmp_path,monkeypatch):
    import json
    import pandas as pd
    import gm_map
    path=tmp_path/'boundaries.geojson'
    path.write_text(json.dumps({'type':'FeatureCollection','features':[_map_feature('Barkly',134)]}))
    data=pd.DataFrame([{'map_key':'Barkly','ndis_service_area':'Barkly',
                        'quarter':'FY2023-24 Q4','provider_change_pct':float('nan'),'_map_score':float('nan')}])
    info=[];warnings=[]
    monkeypatch.setattr(gm_map.st,'info',lambda value:info.append(value))
    monkeypatch.setattr(gm_map.st,'warning',lambda value:warnings.append(value))
    gm_map.render_australia_svg_map(data,path,'provider_change_pct','Provider change (%)',{'score_limit':30})
    assert not warnings
    assert any('No prior-quarter provider comparison' in value for value in info)
