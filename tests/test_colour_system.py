"""Accessibility contracts for the shared palette and rendered chart semantics."""
import pandas as pd
import pytest
from unittest.mock import Mock

import ndis_palette

from ndis_explorer import METRICS, trend_chart
from ndis_palette import (
    PAPER, TINT, INK, MUTED, ACCENT, HIGH, LOW, BORDER, CONTROL,
    MEASURE_COLORS, MEASURE_SHAPES, STATUS_COLORS, chart_theme,
)


def _luminance(colour):
    rgb = [int(colour.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
              for value in rgb]
    return sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))


def _contrast(first, second):
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + .05) / (darker + .05)


@pytest.mark.parametrize('foreground', [INK, MUTED, ACCENT])
@pytest.mark.parametrize('background', [PAPER, TINT, '#FFFFFF', CONTROL])
def test_body_secondary_and_link_text_meet_normal_text_contrast(foreground, background):
    assert _contrast(foreground, background) >= 4.5


@pytest.mark.parametrize('foreground', ['#FFFFFF', PAPER])
def test_header_text_meets_normal_text_contrast(foreground):
    assert _contrast(foreground, INK) >= 4.5


@pytest.mark.parametrize('background', [PAPER, TINT, '#FFFFFF', CONTROL])
def test_interactive_boundaries_and_focus_are_visible(background):
    assert _contrast(BORDER, background) >= 3
    assert _contrast(ACCENT, background) >= 3


@pytest.mark.parametrize('colour', [HIGH, LOW, *MEASURE_COLORS])
def test_chart_marks_contrast_with_white_canvas(colour):
    assert _contrast(colour, '#FFFFFF') >= 3


def test_chart_theme_keeps_small_labels_readable():
    import altair as alt
    chart = alt.Chart(pd.DataFrame({'x': [1], 'y': [2]})).mark_point().encode(x='x:Q', y='y:Q')
    config = chart_theme(chart).to_dict()['config']
    for section in ['axis', 'legend']:
        assert _contrast(config[section]['labelColor'], '#FFFFFF') >= 4.5
        assert _contrast(config[section]['titleColor'], '#FFFFFF') >= 4.5


@pytest.mark.parametrize('kind', ['info', 'warning', 'error', 'success'])
def test_status_text_and_boundary_contrast(kind):
    colours = STATUS_COLORS[kind]
    assert _contrast(colours['ink'], colours['background']) >= 4.5
    assert _contrast(colours['border'], colours['background']) >= 3


@pytest.mark.parametrize('kind,prefix,icon', [
    ('info', 'Information', 'ℹ️'), ('warning', 'Warning', '⚠️'),
    ('error', 'Error', '❌'), ('success', 'Success', '✅'),
])
def test_status_helpers_express_meaning_without_colour(monkeypatch, kind, prefix, icon):
    import streamlit as st
    renderer = Mock(return_value='rendered-status')
    monkeypatch.setattr(st, kind, renderer)
    result = getattr(ndis_palette, kind)('Source period unavailable.')
    renderer.assert_called_once_with(f'{prefix}: Source period unavailable.', icon=icon)
    assert result == 'rendered-status'


@pytest.mark.parametrize('kind', ['info', 'warning', 'error', 'success'])
def test_status_helpers_preserve_explicit_icon_and_options(monkeypatch, kind):
    import streamlit as st
    renderer = Mock()
    monkeypatch.setattr(st, kind, renderer)
    getattr(ndis_palette, kind)('Details', icon='🔎', width='stretch')
    assert renderer.call_args.kwargs == {'icon': '🔎', 'width': 'stretch'}


def _trend_rows(metric_names):
    rows = []
    for metric in metric_names:
        for kind, date, value in [('Actual', '2026-03-31', 20),
                                  ('Actual', '2026-06-30', 22),
                                  ('Projection', '2026-09-30', 24)]:
            rows.append({'metric': metric, 'Measure': METRICS[metric], 'kind': kind,
                         'quarter_end_date': pd.Timestamp(date), 'quarter': date,
                         'value': value, 'index': value * 5, 'benchmark_gap_pct': value * 5 - 100,
                         'segment': 0, 'unit': 'test unit', 'basis': 'test basis',
                         'benchmark': 'National mean', 'benchmark_value': 20,
                         'benchmark_quarter': date, 'benchmark_peer_count': 3,
                         'model': 'Observed' if kind == 'Actual' else 'Exploratory',
                         'evidence_status': 'Verified', 'benchmark_basis': 'same source'})
    return pd.DataFrame(rows)


def _layers(spec):
    for child in spec.get('layer', []):
        yield child
        yield from _layers(child)


def test_measure_identity_and_forecast_encoding_survive_measure_filtering():
    metrics = list(METRICS)
    # Use non-adjacent measures: filtering must not reassign a remaining measure's identity.
    chosen = [metrics[1], metrics[3]]
    layers = list(_layers(trend_chart(_trend_rows(chosen)).to_dict()))
    colours = [layer['encoding']['color'] for layer in layers
               if layer.get('encoding', {}).get('color', {}).get('field') == 'Measure']
    assert colours
    for encoding in colours:
        mapping = dict(zip(encoding['scale']['domain'], encoding['scale']['range']))
        assert mapping == {METRICS[metric]: MEASURE_COLORS[metrics.index(metric)] for metric in chosen}
    shapes = [layer['encoding']['shape'] for layer in layers
              if layer.get('encoding', {}).get('shape', {}).get('field') == 'Measure']
    assert shapes, 'Measure identity needs a non-colour encoding.'
    for encoding in shapes:
        mapping = dict(zip(encoding['scale']['domain'], encoding['scale']['range']))
        assert mapping == {METRICS[metric]: MEASURE_SHAPES[metrics.index(metric)] for metric in chosen}
    dashes = [layer['encoding']['strokeDash'] for layer in layers
              if layer.get('encoding', {}).get('strokeDash', {}).get('field') == 'kind']
    assert dashes, 'Observed and projected values need a non-colour distinction.'
    for encoding in dashes:
        mapping = dict(zip(encoding['scale']['domain'], encoding['scale']['range']))
        assert mapping['Actual'] != mapping['Projection']
