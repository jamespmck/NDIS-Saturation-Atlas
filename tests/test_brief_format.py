"""Printable briefs preserve evidence, source links and room for community decisions."""

import xml.etree.ElementTree as ET

from ndis_brief_format import format_brief


def test_plain_and_print_briefs_keep_order_units_and_follow_up_lines():
    title = 'Community & advocacy brief'
    subtitle = 'South Western Sydney · FY2026-27 Q1'
    sections = [
        ('Observation', ['60% compared with 50%.', '+10 percentage points, +20% relative.']),
        ('Limits', ['Provider count unavailable.']),
        ('Discussion', ['What would make support more accessible?']),
        ('Sources', ['https://example.org/ndis?quarter=1&service=all']),
    ]
    plain, html = format_brief(title, subtitle, sections)
    root = ET.fromstring(html)
    assert root.get('lang') == 'en-AU'
    assert root.findtext('head/title') == root.findtext('.//h1') == title
    assert root.findtext('.//header/p') == subtitle
    assert plain.startswith(title + '\n' + subtitle)
    assert [section.findtext('h2') for section in root.findall('.//section')] == [s[0] for s in sections]
    paragraphs = [''.join(p.itertext()) for p in root.findall('.//section/p')]
    assert paragraphs == [text for _, texts in sections for text in texts]
    assert all(text in plain for text in paragraphs)
    labels = ['Agreed action', 'Responsible organisation', 'Review date']
    assert [p.text for p in root.findall('.//footer/p/strong')] == labels
    assert len(root.findall('.//footer/p/span[@aria-hidden="true"]')) == len(labels)
    assert all(label + ' ___' in plain for label in labels)
    assert root.find('head/meta[@name="viewport"]') is not None
    assert '@media print' in html and 'A4 portrait' in html and 'overflow-wrap: anywhere' in html


def test_only_standalone_https_sources_are_linked_and_untrusted_markup_is_literal():
    source = 'https://example.org/data?year=2026&area=ACT'
    content = [
        source, 'See ' + source, 'javascript:alert(1)', 'https://[invalid',
        'https://example.org/" onclick="alert(1)', 'https://user@other.example.org/',
        '<input value="untrusted" />', 'Suppressed (<11)',
    ]
    plain, html = format_brief('<script>test</script>', '<img src="x" />', [('<form>', content)])
    root = ET.fromstring(html)
    assert [(link.get('href'), link.text) for link in root.iter('a')] == [(source, source)]
    assert all(root.find('.//' + tag) is None for tag in ('script', 'form', 'input', 'textarea', 'img'))
    assert root.findtext('.//h1') == '<script>test</script>'
    assert root.findtext('.//h2') == '<form>'
    assert all(text in plain for text in content)
    assert [''.join(p.itertext()) for p in root.findall('.//section/p')] == content
