import json
import re
import sys
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, unquote, urlsplit
from pathlib import Path

import pandas as pd

from src import config


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import gm_map  # noqa: E402


def test_atlas_renderer_uses_inline_svg_with_clickable_service_area_links(monkeypatch):
    config.AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    geo_path = config.AUDIT_DIR / "_test_streamlit_atlas.geojson"
    geo_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    _feature("Kimberley-Pilbara", 121.0, -21.0),
                    _feature("Brisbane", 153.0, -27.8),
                    _feature("Eastern Adelaide", 138.6, -34.9),
                ],
            }
        ),
        encoding="utf-8",
    )

    filtered = pd.DataFrame(
        [
            {
                "map_key": "Kimberley-Pilbara",
                "ndis_service_area": "Kimberley-Pilbara",
                "service_area_state_label": "Kimberley-Pilbara",
                "quarter_display": "FY2025-26 Q3 (Mar 2026)",
                "plan_gap": -2.5,
                "_map_score": -2.5,
            },
            {
                "map_key": "Brisbane",
                "ndis_service_area": "Brisbane",
                "service_area_state_label": "Brisbane",
                "quarter_display": "FY2025-26 Q3 (Mar 2026)",
                "plan_gap": 3.0,
                "_map_score": 3.0,
            },
            {
                "map_key": "Eastern Adelaide",
                "ndis_service_area": "Eastern Adelaide",
                "service_area_state_label": "Eastern Adelaide",
                "quarter_display": "FY2025-26 Q3 (Mar 2026)",
                "plan_gap": 1.5,
                "_map_score": 1.5,
            },
        ]
    )

    captured = []

    def capture_html(value, **kwargs):
        captured.append((value, kwargs))

    monkeypatch.setattr(gm_map.st, "markdown", capture_html)

    def reject_iframe(*args, **kwargs):
        raise AssertionError('Map links must belong to the main app document')

    monkeypatch.setattr(gm_map.st, "iframe", reject_iframe)

    gm_map.render_australia_svg_map(
        filtered=filtered,
        geo_path=geo_path,
        metric="plan_gap",
        metric_label="Plan coverage gap",
        metric_info={"definition": "Observed funded plans per 1,000 minus benchmark.", "score_limit": 20},
        height=720,
        device="phone",
        orientation="portrait",
    )

    assert captured
    payload, kwargs = captured[0]
    assert payload.startswith("<style>")
    assert not payload.startswith((" ", "\n", "\t"))
    assert '\n' not in payload  # Prevent Markdown from rendering SVG as page text.
    assert "atlas-svg" in payload
    assert "<svg" in payload
    assert payload.count("<path") == 3
    assert payload.count('data-service-area-link="1"') == 3
    assert "view=Service+Area+Trends" in payload
    assert 'target="_self"' in payload
    assert '<script>' not in payload
    assert 'window.location' not in payload
    assert 'min-width: 700px' not in payload
    assert 'min-width:700px' not in payload
    assert 'atlas-frame--compact' in payload
    assert '@container (max-width:700px)' in payload
    assert kwargs['unsafe_allow_html'] is True
    assert '.atlas-frame path' in payload
    assert 'aria-label=' in payload
    assert 'tabindex="0"' in payload
    assert 'a:focus-visible path' in payload
    skip = payload.index('href="#atlas-map-end"')
    assert skip < payload.index('data-service-area-link="1"')
    assert payload.rindex('data-service-area-link="1"') < payload.index('id="atlas-map-end" tabindex="-1"')
    assert 'fixed scale' in payload
    assert '-20.0 (Lower)' in payload
    assert '+20.0 (Higher)' in payload
    assert gm_map._query_for_service_area('Other') == ''
    assert gm_map.LOW_COLOUR == '#854473'
    assert gm_map.HIGH_COLOUR == '#21659b'

    # Geometry stays within every independent SVG canvas, including Adelaide.
    root = ET.fromstring(f'<root>{payload}</root>')
    ns = {'svg': 'http://www.w3.org/2000/svg'}
    panels = root.findall('.//svg:svg', ns)
    assert len(panels) == 6
    for panel in panels:
        _, _, width, height = map(float, panel.attrib['viewBox'].split())
        for path in panel.findall('.//svg:path', ns):
            coordinates = list(map(float, re.findall(r'-?\d+(?:\.\d+)?', path.attrib['d'])))
            assert all(0 <= x <= width for x in coordinates[::2])
            assert all(0 <= y <= height for y in coordinates[1::2])
    adelaide = next(panel for panel in panels if panel.find('svg:title', ns).text == 'Adelaide service areas')
    assert len(adelaide.findall('.//svg:path', ns)) == 1
    legend = root.find('.//div[@class="atlas-legend"]')
    assert legend is not None
    assert legend.findall('.//li')  # Legend text is HTML and does not shrink with SVG coordinates.


def test_area_links_preserve_embed_layout_hints_without_copying_unrelated_parameters():
    query = gm_map._query_for_service_area(
        'South Western Sydney', quarter='FY2025-26 Q4',
        query_hints={'embed': '1', 'device': 'phone', 'orientation': 'portrait', 'unrelated': 'ignore'},
    )
    parsed = parse_qs(query)
    assert parsed['service_area'] == ['South Western Sydney']
    assert parsed['quarter'] == ['FY2025-26 Q4']
    assert parsed['embed'] == ['1']
    assert parsed['device'] == ['phone']
    assert parsed['orientation'] == ['portrait']
    assert 'unrelated' not in parsed


def test_area_link_opens_matching_comparison_and_preserves_atlas_on_return(monkeypatch):
    from ndis_workspace import _view_url
    from ndis_explorer import METRICS

    route = {
        'view': 'Atlas', 'metric': 'Plan utilisation', 'quarter': 'FY2025-26 Q4',
        'benchmark': 'Remoteness mean', 'display': 'Map', 'support_type': 'Speech therapy',
    }
    monkeypatch.setattr(gm_map.st, 'query_params', route)
    query = gm_map._query_for_service_area(
        'ACT', metric='mean_plan_utilisation', quarter=route['quarter'],
        benchmark='the remoteness mean', atlas_benchmark=route['benchmark'],
    )
    trends = {key: values[0] for key, values in parse_qs(urlsplit('?' + query).query).items()}
    assert trends['service_area'] == 'ACT'
    assert trends['support_type'] == 'All supports'
    assert trends['trend_mode'] == 'Benchmark comparison'
    assert trends['benchmark'] == route['benchmark']
    assert trends['measures'] == 'mean_plan_utilisation'
    assert trends['quarter'] == route['quarter']
    query = gm_map._query_for_service_area(
        'ACT', metric='top10_payment_share_pct', quarter=route['quarter'],
        atlas_benchmark=route['benchmark'], query_hints={'embed': 'true'},
    )
    other = parse_qs(urlsplit('?' + query).query)
    assert other['measures'] == [','.join(METRICS)]
    assert other['embed'] == ['true']
    assert other['app_embed'] == ['1']
    monkeypatch.setattr(gm_map.st, 'query_params', trends)
    restored = parse_qs(urlsplit(_view_url('Atlas')).query)
    for key in ('view', 'metric', 'quarter', 'benchmark', 'display'):
        assert restored[key] == [route[key]]


def test_status_hatching_distinguishes_zero_missing_reference_and_excluded_areas(tmp_path, monkeypatch):
    geo_path = tmp_path / 'statuses.geojson'
    geo_path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        _feature('Kimberley-Pilbara', 121, -21),
        _feature('Brisbane', 153, -27.8),
        _feature('Eastern Adelaide', 138.6, -34.9),
        _feature('Excluded district', 130, -25),
    ]}), encoding='utf-8')
    rows = pd.DataFrame([
        {'map_key': 'Kimberley-Pilbara', 'plan_gap': 0., '_map_score': 0.},
        {'map_key': 'Brisbane', 'plan_gap': float('nan'), '_map_score': float('nan')},
        {'map_key': 'Eastern Adelaide', 'plan_gap': 5., '_map_score': float('nan')},
    ])
    captured = []
    monkeypatch.setattr(gm_map.st, 'markdown', lambda value, **kwargs: captured.append(value))
    gm_map.render_australia_svg_map(rows, geo_path, 'plan_gap', 'Plan gap', {'score_limit': 20})
    payload = captured[0]
    root = ET.fromstring(f'<root>{payload}</root>')
    ns = {'svg': 'http://www.w3.org/2000/svg'}
    pattern_ids = []
    statuses = []
    for panel in root.findall('.//svg:svg', ns):
        patterns = {pattern.attrib['id']: pattern for pattern in panel.findall('.//svg:pattern', ns)}
        pattern_ids.extend(patterns)
        # Status fills must resolve inside their own national/inset SVG.
        for path in panel.findall('.//svg:path', ns):
            status = path.attrib['data-map-status']
            statuses.append(status)
            fill = path.attrib['fill']
            if status == 'observed':
                assert fill == gm_map.MID_COLOUR  # A measured zero is unhatched neutral.
            else:
                pattern_id = fill.removeprefix('url(#').removesuffix(')')
                assert pattern_id in patterns
                line = patterns[pattern_id].find('svg:line', ns)
                assert line is not None
                if status == 'missing':
                    assert line.attrib['y1'] != line.attrib['y2']
                    assert pattern_id.endswith('-missing')
                else:
                    assert line.attrib['y1'] == line.attrib['y2']
                    assert pattern_id.endswith('-excluded')
    assert len(pattern_ids) == len(set(pattern_ids))
    assert sorted(statuses) == ['excluded', 'missing', 'missing', 'observed']
    assert 'Unavailable (not zero)' in payload
    assert 'no compatible reference' in payload
    assert 'Not included in this selection.' in payload
    assert 'current state selection' not in payload
    assert 'atlas-swatch--missing' in payload
    assert 'atlas-swatch--not-selected' in payload
    assert payload.count('data-service-area-link="1"') == 3  # Excluded area is not clickable.
    for status in ('missing', 'excluded'):
        # HTML swatches reuse the SVG pattern generator rather than a different CSS hatch.
        swatch = ET.fromstring(unquote(gm_map._status_swatch_uri(status).split(',', 1)[1]))
        assert swatch.find('svg:rect', ns).attrib['fill'] == f'url(#atlas-swatch-{status})'
        expected = ET.fromstring(gm_map._status_pattern_defs('atlas-swatch'))
        actual = swatch.find('svg:defs', ns)
        for target, source in zip(actual, expected):
            assert target.attrib == source.attrib
            assert [child.attrib for child in target] == [child.attrib for child in source]


def test_unavailable_map_keeps_filters_and_embed_context(tmp_path, monkeypatch):
    from types import SimpleNamespace

    path = tmp_path / 'area.geojson'
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [_feature('Barkly', 134, -20)]}))
    rows = pd.DataFrame([{'map_key': 'Barkly', 'provider_change_pct': float('nan')}])
    filters = {
        'metric': 'Quarterly change', 'metrics': ['Plan utilisation', 'Quarterly change'],
        'quarter': 'FY2022-23 Q2', 'quarters': ['FY2026-27 Q1', 'FY2022-23 Q2'],
        'benchmark': 'Previous quarter', 'benchmarks': ['Previous quarter', 'Remoteness mean'],
    }
    rendered = []
    monkeypatch.setattr(gm_map.st, 'markdown', lambda value, **kwargs: rendered.append(value))
    monkeypatch.setattr(gm_map.st, 'context', SimpleNamespace(is_embedded=False))
    monkeypatch.setattr(gm_map.st, 'query_params', {})
    standalone = gm_map.atlas_filter_form_html(filters, standalone=True)
    assert standalone.startswith('<style>') and '\n' not in standalone
    assert '<form ' in standalone and 'name="embed"' not in standalone
    monkeypatch.setattr(gm_map.st, 'context', SimpleNamespace(is_embedded=True))
    monkeypatch.setattr(gm_map.st, 'query_params', {
        '_contexts': 'abc=', 'device': 'phone', 'orientation': 'portrait', 'unrelated': 'ignore',
    })
    def draw(frame):
        rendered.clear()
        gm_map.render_australia_svg_map(frame, path, 'provider_change_pct', 'Change (%)',
                                        {'score_limit': 30}, filter_options=filters)
        assert len(rendered) == 1
        markup = rendered[0]
        assert markup.startswith('<style>') and '\n' not in markup
        assert markup.count('<form ') == 1
        assert 'target="_self"' in markup
        assert 'name="_contexts" value="abc="' in markup
        assert 'name="embed" value="true"' in markup
        assert 'name="app_embed" value="1"' in markup
        assert 'name="device" value="phone"' in markup
        assert 'name="orientation" value="portrait"' in markup
        assert 'unrelated' not in markup
        assert 'value="Table"' in markup
        assert 'value="FY2022-23 Q2" selected' in markup
        assert 'value="Quarterly change" selected' in markup
        assert 'Apply filters' in markup
        return markup

    assert '<svg ' not in draw(rows)
    assert '<svg ' not in draw(rows.iloc[0:0])
    assert 'Change (%) · FY2022-23 Q2 · Previous quarter' in draw(rows.fillna(1.0))

    def unreadable(_path):
        raise OSError('Broken boundaries')

    monkeypatch.setattr(gm_map, '_load_projected_geo', unreadable)
    assert '<svg ' not in draw(rows.fillna(1.0))


def _feature(name: str, x: float, y: float) -> dict:
    return {
        "type": "Feature",
        "properties": {"map_key": name, "ndis_service_area": name},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [x, y],
                    [x + 1.0, y],
                    [x + 1.0, y + 1.0],
                    [x, y + 1.0],
                    [x, y],
                ]
            ],
        },
    }
