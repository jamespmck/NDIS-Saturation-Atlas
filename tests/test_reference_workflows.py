"""End-to-end checks for the source review and downloadable data workflows."""
import json
from io import BytesIO

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import ndis_reference_views as reference
from ndis_explorer import METRICS


def _run_reconciliation(has_warnings):
    from dataclasses import replace
    from ndis_atlas_app import _data_method
    from ndis_data import load_canonical
    frame, audit = load_canonical()
    _data_method(frame, replace(audit, warnings=('Check payment coverage',) if has_warnings else ()))


@pytest.mark.parametrize('has_warnings', [True, False])
def test_reconciliation_with_and_without_audit_warnings(has_warnings):
    app = AppTest.from_function(_run_reconciliation, args=(has_warnings,), default_timeout=60).run()
    assert not app.exception
    messages = [alert.value for alert in app.warning]
    assert any('issue link is public' in message for message in messages)
    assert any('Check payment coverage' in message for message in messages) == has_warnings
    chart = json.loads(app.get('vega_lite_chart')[0].proto.spec)
    line, _, points = chart['layer']
    assert line['encoding']['color'] == points['encoding']['color']
    assert line['encoding']['color']['legend']['columns'] == 1
    assert len(set(points['encoding']['shape']['scale']['range'])) == 3


def _data(**selection):
    app = AppTest.from_file('app/ndis_service_area_dashboard.py', default_timeout=90)
    app.query_params.update(view='Data', **selection)
    app.run()
    assert not app.exception
    return app


def test_concentration_and_source_periods_in_scoped_csv(monkeypatch):
    downloads = {}
    def capture(label, data, **kwargs):
        downloads[kwargs['file_name']] = data
    monkeypatch.setattr(reference.st, 'download_button', capture)
    app = _data(service_area='South Western Sydney', quarter='FY2026-27 Q1')
    preview = app.dataframe[0].value
    assert preview['Top-ten provider payment share (%)'].iloc[0] == 9
    assert pd.api.types.is_numeric_dtype(preview[METRICS['mean_plan_funding']])
    raw = pd.read_csv(BytesIO(downloads['ndis-all-supports-south-western-sydney-fy2026-27-q1.csv']))
    assert len(raw) == 1
    assert raw.iloc[0].top10_payment_share_pct == 9
    assert raw.iloc[0].concentration_support_period_end == '2026-06-30'
    assert raw.iloc[0].concentration_source_url.startswith('https://')
    assert raw.iloc[0].payment_status == 'reported_items_partial_suppression'
    assert 'Lower bound' in preview['Payment coverage'].iloc[0]
    full = downloads['master_ndis_service_area_support_quarter.csv']
    if reference._MODERN_TABLES:
        assert callable(full)
        full = full()
    panel = pd.read_csv(BytesIO(full), low_memory=False)
    source = pd.read_csv('data/published/master_ndis_service_area_support_quarter.csv', low_memory=False)
    assert set(source).issubset(panel)
    keys = ['quarter', 'ndis_service_area', 'support_type']
    pd.testing.assert_frame_equal(panel[keys], source[keys])


@pytest.mark.parametrize('modern', [True, False])
def test_full_csv_retains_bytes_for_deferred_and_inline_downloads(monkeypatch, modern):
    monkeypatch.setattr(reference, '_MODERN_TABLES', modern)
    frame = pd.DataFrame({'Label': ['Australia', 'A, B'], 'Value': [123, None]})
    data = reference._full_csv(frame)
    assert callable(data) == modern
    assert (data() if modern else data) == frame.to_csv(index=False).encode()


def test_payment_only_selection_and_empty_area_do_not_substitute_values():
    app = _data(support_type='Support coordination', service_area='South Western Sydney', quarter='FY2026-27 Q1')
    preview = app.dataframe[0].value
    assert preview.columns[3] == 'Reported 12-month item payments (AUD)'
    assert 'Top-ten provider payment share (%)' not in preview
    assert any('FY2025-26 Q4' in note.value for note in app.caption)
    assert app.table[0].value[METRICS['mean_plan_funding']].iloc[0] == 'Unavailable'
    app.selectbox(key='data_area').select('Other Territories').run()
    assert not app.exception
    assert any('No matching records' in message.value for message in app.info)
    assert not any('selected records' in button.label for button in app.get('download_button'))


def test_data_pagination_resets_when_area_changes():
    app = _data(quarter='All snapshots')
    app.number_input[0].set_value(2).run()
    assert not app.exception
    assert app.number_input[0].value == 2
    app.selectbox(key='data_area').select('ACT').run()
    assert not app.exception
    assert app.number_input[0].value == 1
    assert set(app.table[0].value['Service area']) == {'ACT'}
