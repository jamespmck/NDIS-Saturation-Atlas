"""National headline chart: shared baseline, provider ratio and app integration."""
import json

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from ndis_atlas_app import _national_indexed_data, _national_indexed_chart
from ndis_findings import indexed_trend_findings
from ndis_explorer import METRICS, actual_history_chart


def _history():
    return pd.DataFrame({
        'quarter': ['Q1', 'Q2', 'Q3', 'Q4'],
        'quarter_end_date': pd.to_datetime(['2025-03-31', '2025-06-30', '2025-09-30', '2025-12-31']),
        'funded_plans_count': [1000, 2000, 4000, 0],
        'active_provider_count_quarter': [10, 40, 60, 70],
        'funded_plans_per_1000': [10, 20, 30, 0],
        'mean_plan_funding': [np.nan, 100, 120, 125],
        'mean_plan_utilisation': [75, 80, np.nan, 60],
    })


def test_shared_baseline_uses_provider_per_plan_ratio_and_preserves_gaps():
    data = _national_indexed_data(_history())
    assert set(data.baseline_quarter) == {'Q2'}
    assert set(data.quarter) == {'Q2', 'Q3', 'Q4'}
    assert data.metric.nunique() == 4
    np.testing.assert_allclose(data.loc[data.quarter.eq('Q2'), 'index'], 100)
    providers = data.loc[data.metric.eq('providers_per_1000_plans')].set_index('quarter')
    assert providers.loc['Q2', 'value'] == 20  # 40 / 2,000 * 1,000
    assert providers.loc['Q3', 'value'] == 15  # Provider count grew, but plans grew faster.
    assert providers.loc['Q3', 'index'] == 75
    assert pd.isna(providers.loc['Q4', 'index'])  # Zero plans cannot be a denominator.
    utilisation = data.loc[data.metric.eq('mean_plan_utilisation')].set_index('quarter')
    assert pd.isna(utilisation.loc['Q3', 'index'])
    assert utilisation.loc['Q4', 'segment'] != utilisation.loc['Q2', 'segment']
    assert len(indexed_trend_findings(data)) >= 3
    assert any('missing' in note.lower() or 'reported' in note.lower() for note in indexed_trend_findings(data))
    _national_indexed_chart(data).to_dict(validate=True)
    missing = _history()
    missing['mean_plan_funding'] = np.nan
    assert _national_indexed_data(missing).empty


def test_launch_entry_point_shows_national_observed_levels_in_separate_panels():
    app = AppTest.from_file('app/ndis_service_area_dashboard.py', default_timeout=60)
    app.query_params.update(view='Service Area Trends')
    app.run()
    assert not app.exception
    assert not app.radio
    assert app.selectbox(key='trend_area').value=='Australia'
    charts = app.get('vega_lite_chart')
    assert len(charts) == 4
    assert app.selectbox(key='trend_mode').value=='Actual values'
    for chart in charts:
        spec=json.loads(chart.proto.spec)
        assert spec['layer'][0]['encoding']['y']['field']=='value'
        assert spec['autosize']['type']=='fit-x'
        assert spec['autosize']['contains']=='padding'
        assert not spec['layer'][0]['encoding']['x']['axis']['grid']
    notes = [m.value for m in app.markdown if m.value.startswith('**Key findings**')]
    assert not notes  # Coverage and model diagnostics accompany the combined graph.
    assert all(any(line.startswith('- ') for line in note.splitlines()) for note in notes)


def test_observed_level_chart_keeps_nonzero_values_units_and_missing_history_gaps():
    rows=[]
    dates=pd.to_datetime(['2025-03-31','2025-06-30','2025-09-30'])
    for i,(metric,label) in enumerate(METRICS.items()):
        for date,value in zip(dates,[100+i,np.nan,120+i]):
            rows.append({'metric':metric,'Measure':label,'kind':'Actual','value':value,
                         'quarter_end_date':date,'quarter':str(date.date()),'unit':f'unit {i}',
                         'basis':'compatible source','evidence_status':'Verified'})
    spec=actual_history_chart(pd.DataFrame(rows)).to_dict(validate=True)
    assert len(spec['vconcat'])==4
    for i,panel in enumerate(spec['vconcat']):
        assert panel['layer'][0]['encoding']['y']['title']==f'unit {i}'
        assert panel['layer'][0]['mark']['color']==panel['layer'][1]['mark']['color']
        values=spec['datasets'][panel['data']['name']]
        assert [row['value'] for row in values]==[100+i,120+i]
        assert values[0]['level_segment']!=values[1]['level_segment']
