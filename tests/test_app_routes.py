"""The public navigation, shared routes and honest fine-service coverage."""
import json
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ENTRY='app/ndis_service_area_dashboard.py'
TABS=['Atlas','Service Area Trends','Service Area Ranking','Saturation','Documentation','Reproducibility','Data']


def _app(view='Atlas',**params):
    app=AppTest.from_file(ENTRY,default_timeout=90)
    app.query_params.update({'view':view,**params})
    return app.run()


@pytest.mark.parametrize(
    ('view', 'heading'),
    [
        ('Atlas', None),
        ('Service Area Trends', 'Service Area Trends'),
        ('Service Area Ranking', 'Service Area Ranking'),
        ('Saturation', 'Recorded market patterns'),
        ('Documentation', 'Documentation'),
        ('Reproducibility', 'Reproducibility'),
        ('Data', 'Data'),
    ],
    ids=['atlas', 'trends', 'ranking', 'market-patterns', 'documentation', 'reproducibility', 'data'],
)
def test_public_route_matrix_renders(view, heading):
    app=_app(view)
    assert not app.exception
    if heading is not None:
        assert any(item.value==heading for item in app.subheader)


def test_public_views_and_default_national_four_measure_graph():
    app=_app()
    assert not app.exception
    # Primary navigation is an HTML tab ribbon. Validate routes directly.
    assert len(TABS)==7
    assert not app.tabs
    app=_app('Service Area Trends')
    assert not app.exception
    assert app.selectbox(key='trend_area').value=='Australia'
    assert app.selectbox(key='trend_benchmark').value=='National mean'
    assert app.selectbox(key='trend_benchmark').options==['National mean','Remoteness mean','Other-area median','Historical baseline']
    charts=app.get('vega_lite_chart')
    assert len(charts)==4
    specs=[json.loads(chart.proto.spec) for chart in charts]
    assert app.selectbox(key='trend_mode').value=='Actual values'
    assert all(spec['layer'][0]['encoding']['y']['field']=='value' for spec in specs)
    assert all(spec['autosize']['type']=='fit-x' for spec in specs)


def test_selected_area_snapshot_benchmark_and_support_survive_reload():
    app=_app('Service Areas',service_area='South Western Sydney',quarter='FY2025-26 Q4')
    assert not app.exception
    assert not app.radio
    assert app.selectbox(key='trend_area').value=='South Western Sydney'
    app.selectbox(key='trend_quarter').select('FY2025-26 Q3').run()
    app.selectbox(key='trend_benchmark').select('Other-area median').run()
    app.selectbox(key='trend_support').select('Supported independent living (SIL)').run()
    app.selectbox(key='trend_area').select('ACT').run()
    assert not app.exception
    fresh=_app(**dict(app.query_params))
    assert not fresh.exception
    assert fresh.selectbox(key='trend_area').value=='ACT'
    assert fresh.selectbox(key='trend_quarter').value=='FY2025-26 Q3'
    assert fresh.selectbox(key='trend_benchmark').value=='Other-area median'
    assert fresh.selectbox(key='trend_support').value=='Supported independent living (SIL)'


def test_detailed_speech_filter_does_not_substitute_area_metrics():
    app=_app('Service Area Trends',service_area='South Western Sydney',support_type='Speech therapy')
    assert not app.exception
    choices=app.selectbox(key='trend_support').options
    assert 'Speech therapy' in choices and 'Support coordination' in choices
    assert any(choice.startswith('Supported independent living (SIL)') for choice in choices)
    assert 'Core' not in choices and 'Capacity Building' not in choices
    messages=' '.join(item.value for item in app.info)
    assert 'unavailable' in messages
    assert 'No trend or projection is manufactured' in messages
    assert any('Available service-type payment evidence'==item.label for item in app.expander)


def test_comparison_names_the_last_plotted_observation_when_the_snapshot_has_no_values():
    app=_app('Service Area Trends',service_area='South Western Sydney',support_type='Support coordination',
             benchmark='Remoteness mean',quarter='FY2026-27 Q1')
    assert not app.exception
    assert any('FY2026-27 Q1 · Last plotted observation Jun 2026' in item.value for item in app.caption)


def test_national_support_coordination_uses_its_six_month_source_and_honest_fallback():
    app=_app('Service Area Trends',service_area='Australia',support_type='Support coordination')
    assert not app.exception
    assert len(app.get('vega_lite_chart'))==4
    assert any('six-month exposure' in item.value for item in app.caption)
    from ndis_explorer import METRICS
    panel=pd.read_csv('data/published/master_ndis_service_area_support_quarter.csv',low_memory=False)
    current=panel.loc[panel.ndis_service_area.eq('Australia')&panel.support_type.eq('Support coordination')&panel.quarter.eq(app.selectbox(key='trend_quarter').value)]
    recorded=sum(current[metric].notna().any() for metric in METRICS)
    assert any(f'{recorded}/4 recorded' in item.value for item in app.caption)
    assert app.selectbox(key='trend_mode').value=='Actual values'
    assert app.checkbox(key='trend_show_forecast').disabled


def test_reproducibility_reads_without_loading_projection_models(monkeypatch):
    import ndis_workspace

    def unexpected_projection(*args,**kwargs):
        pytest.fail('Opening Reproducibility must not require model fitting')

    monkeypatch.setattr(ndis_workspace,'_project',unexpected_projection)
    app=_app('Reproducibility')
    assert not app.exception
    assert not app.checkbox(key='load_model_diagnostics').value


def test_trends_only_refits_past_forecast_origins_on_request(monkeypatch):
    import ndis_workspace
    fits=[]
    def fit(*args):
        fits.append(args)
        return None,pd.DataFrame({'metric':['mean_plan_funding']})
    monkeypatch.setattr(ndis_workspace,'_estimate',fit)
    checks=[]
    def backtest(*args):
        checks.append(args)
        return None,pd.DataFrame({'metric':['mean_plan_funding']})
    monkeypatch.setattr(ndis_workspace,'_project',backtest)
    app=_app('Service Area Trends',service_area='ACT',quarter='FY2026-27 Q1',
             trend_mode='Benchmark comparison',show_forecast='True',horizon='4')
    assert not app.exception
    assert fits and not checks
    app.checkbox(key='trend_backtest_All supports_FY2026-27 Q1_4').check().run()
    assert not app.exception
    assert checks==[fits[0]]


def test_stale_area_and_national_comparison_have_meaningful_fallbacks():
    app=_app('Service Area Trends',service_area='Other Territories',quarter='FY2022-23 Q2',
             benchmark='National mean',trend_mode='Benchmark comparison')
    assert not app.exception
    assert app.selectbox(key='trend_area').value=='Australia'
    assert 'Other Territories' not in app.selectbox(key='trend_area').options
    assert app.selectbox(key='trend_benchmark').value=='Historical baseline'
    assert any('requested area is unavailable' in item.value for item in app.caption)
    app.button(key='reset_Service Area Trends').click().run()
    assert not app.exception
    assert app.selectbox(key='trend_mode').value=='Actual values'
    app=_app('Saturation',service_area='Other Territories',quarter='FY2026-27 Q1')
    assert not app.exception
    assert app.selectbox(key='saturation_area').value=='All areas'
    assert 'Other Territories' not in app.selectbox(key='saturation_area').options


def test_payment_fallback_respects_displayed_ranking_and_pin():
    app=_app('Service Area Ranking',support_type='Psychology',service_area='ACT',
             extent='Pinned area only',quarter='FY2026-27 Q1')
    assert not app.exception
    assert len([e for e in app.expander if e.label=='Available service-type payment evidence'])==1
    assert app.dataframe[0].value.ndis_service_area.tolist()==['ACT']
    app.selectbox(key='ranking_area').select('All areas').run()
    assert not app.exception
    assert app.selectbox(key='ranking_extent').value=='All areas'
    assert len(app.dataframe[0].value)>1


def test_navigation_restores_page_specific_chart_selection(monkeypatch):
    import base64
    from urllib.parse import parse_qs,urlsplit
    import ndis_workspace

    contexts={'Service Area Ranking':{'metric':'mean_plan_funding','extent':'Pinned area only'}}
    route={'view':'Service Area Trends','service_area':'ACT','support_type':'All supports',
           'quarter':'FY2026-27 Q1','benchmark':'Other-area median',
           'trend_mode':'Benchmark comparison','measures':'mean_plan_utilisation',
           '_contexts':base64.urlsafe_b64encode(json.dumps(contexts).encode()).decode()}
    monkeypatch.setattr(ndis_workspace.st,'query_params',route)
    ranking=parse_qs(urlsplit(ndis_workspace._view_url('Service Area Ranking')).query)
    assert ranking['metric']==['mean_plan_funding']
    assert ranking['extent']==['Pinned area only']
    assert ranking['service_area']==['ACT']
    assert 'measures' not in ranking and 'trend_mode' not in ranking
    monkeypatch.setattr(ndis_workspace.st,'query_params',{key:values[0] for key,values in ranking.items()})
    trends=parse_qs(urlsplit(ndis_workspace._view_url('Service Area Trends')).query)
    assert trends['measures']==['mean_plan_utilisation']
    assert trends['trend_mode']==['Benchmark comparison']
    assert trends['quarter']==['FY2026-27 Q1']


def test_embedded_links_keep_layout():
    embedded=_app('Service Area Trends',service_area='ACT',support_type='Supported independent living (SIL)',app_embed='1',device='phone',orientation='portrait')
    assert not embedded.exception
    assert not embedded.radio and not embedded.title
    assert not any('class="gm-bar"' in item.value or 'class="gm-footer"' in item.value for item in embedded.markdown)
    embedded.selectbox(key='trend_benchmark').select('Other-area median').run()
    assert embedded.query_params['app_embed'] in ('1',['1'])
    assert embedded.query_params['device'] in ('phone',['phone'])


def test_ranking_and_saturation_keep_missing_service_evidence_explicit():
    app=_app('Service Area Ranking')
    assert not app.exception
    app.selectbox(key='ranking_metric').select('mean_plan_utilisation').run()
    assert not app.exception
    spec=json.loads(app.get('vega_lite_chart')[0].proto.spec)
    assert spec['layer'][0]['encoding']['x']['stack']=='zero'
    assert len(spec['layer'][0]['encoding']['y']['sort'])==80
    app=_app('Saturation')
    assert not app.exception
    app.selectbox(key='saturation_support').select('Speech therapy').run()
    assert not app.exception
    assert any('No combined metric pattern is calculated' in item.value for item in app.info)


def test_investigation_context_survives_views_and_scope_remains_explicit():
    context={'service_area':'South Western Sydney','support_type':'Support coordination','quarter':'FY2025-26 Q3','benchmark':'Remoteness mean','horizon':'3'}
    app=_app('Service Area Trends',**context)
    assert not app.exception
    app=_app('Service Area Ranking',**context)
    assert not app.exception
    assert app.selectbox(key='ranking_area').value=='South Western Sydney'
    assert app.selectbox(key='ranking_quarter').value=='FY2025-26 Q3'
    assert app.selectbox(key='ranking_benchmark').value=='Remoteness mean'
    app=_app('Saturation',**context)
    assert not app.exception
    assert app.selectbox(key='saturation_quarter').value=='FY2025-26 Q3'
    assert app.selectbox(key='saturation_benchmark').value=='Remoteness mean'
    assert app.selectbox(key='saturation_benchmark').options==['National mean','Remoteness mean','Other-area median']
    app=_app('Data',**context)
    assert not app.exception
    assert app.selectbox(key='data_area').value=='South Western Sydney'
    assert app.selectbox(key='data_quarter').value=='FY2025-26 Q3'
    assert any('Workforce data for a future extension'==item.label for item in app.expander)
    app=_app('Service Area Trends',**context)
    assert not app.exception
    assert app.selectbox(key='trend_area').value=='South Western Sydney'
    assert app.selectbox(key='trend_benchmark').value=='Remoteness mean'
    assert app.selectbox(key='trend_quarter').value=='FY2025-26 Q3'
    assert app.query_params['horizon'] in ('3',['3'])
    assert not app.checkbox(key='trend_show_forecast').value
    app=_app('Documentation',**context)
    assert not app.exception
    assert any(item.value=='Documentation' for item in app.subheader)
    documentation=' '.join(item.value for item in app.markdown)
    assert 'Choose a question' in documentation
    assert 'What has changed in an area?' in documentation
    assert 'Terms used in the atlas' in documentation
    assert '**Unavailable:**' in documentation
