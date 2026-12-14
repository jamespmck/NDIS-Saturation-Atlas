"""Self-contained, printable evidence briefs from a selected atlas snapshot.

This module performs no file, network or Streamlit operations. A brief records
published observations and unanswered local questions; it does not manufacture
participant evidence, capacity estimates or service-development recommendations.
"""
from __future__ import annotations

from collections.abc import Mapping
from html import escape
import math
from urllib.parse import urlsplit

import pandas as pd


_SOURCES = (
    ('NDIA participant numbers, budgets and utilisation', 'https://dataresearch.ndis.gov.au/datasets/participant-datasets'),
    ('NDIA provider activity and market concentration', 'https://dataresearch.ndis.gov.au/datasets/provider-datasets'),
    ('NDIA payment datasets', 'https://dataresearch.ndis.gov.au/datasets/payments-datasets'),
    ('ABS regional population', 'https://www.abs.gov.au/statistics/people/population/regional-population'),
)
_INVALID_POPULATION = ('quarantin', 'invalid', 'withheld', 'unvalidat', 'unverified',
                       'unavailable', 'missing', 'not validated', 'not_verified',
                       'not_valid', 'unresolved', 'rejected')


def _text(value, missing='Not recorded'):
    if value is None:
        return missing
    try:
        if pd.isna(value):
            return missing
    except (TypeError, ValueError):
        pass
    result = str(value).strip()
    return result if result and result.lower() not in {'nan', 'nat', 'none', '<na>'} else missing


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _display(value, unit='count'):
    number = _number(value)
    if number is None:
        return 'Unavailable'
    if unit == 'money':
        return f'${number:,.0f}'
    if unit == 'percent':
        return f'{number:,.1f}%'
    if unit == 'rate':
        return f'{number:,.1f}'
    return f'{number:,.0f}'


def _date(value):
    try:
        stamp = pd.Timestamp(value)
        return stamp.strftime('%d %B %Y') if pd.notna(stamp) else 'Not recorded'
    except (TypeError, ValueError):
        return 'Not recorded'


def _population(row):
    population = _number(row.get('population_2025_erp'))
    status = _text(row.get('population_denominator_status'))
    quality = _text(row.get('data_quality_flag'), '').lower()
    invalid = any(token in status.lower() for token in _INVALID_POPULATION)
    invalid = invalid or any(token in quality for token in ('population_quarantin', 'population_invalid', 'invalid_population', 'population_withheld'))
    valid = population is not None and population > 0 and not invalid
    if not valid:
        return None, 'Unavailable: the population denominator is missing, non-positive, invalid or quarantined.'
    return population, status


def _rate(row):
    population, _ = _population(row)
    plans = _number(row.get('funded_plans_count'))
    # Recalculate from the components: a stale derived field must not bypass
    # a missing or quarantined denominator.
    return plans / population * 1000 if population is not None and plans is not None and plans >= 0 else None


def _payment_per_plan(row):
    plans = _number(row.get('funded_plans_count'))
    payments = _number(row.get('service_area_payment_amount'))
    return payments / plans if payments is not None and plans is not None and plans > 0 else None


def _payment_label(label, row, national, *, per_plan=False):
    """Flag only reported amounts affected by suppression or a lower-bound source."""
    notes = []
    for name, record in [('Selected area', row), ('National reference', national)]:
        value = _payment_per_plan(record) if per_plan else _number(record.get('service_area_payment_amount'))
        if value is None:
            continue
        status = _text(record.get('payment_data_status'), '').casefold()
        suppressed = _number(record.get('payment_item_rows_suppressed')) or 0
        if suppressed > 0 or 'lower_bound' in status:
            note = f'{name} lower bound'
            if suppressed > 0:
                note += f' ({suppressed:,.0f} suppressed {"row" if suppressed == 1 else "rows"})'
            notes.append(note)
    return ' · '.join([label, *notes])


def _remoteness_description(row):
    status = _text(row.get('remoteness_benchmark_status'), '').casefold()
    category = _text(row.get('remoteness_category'), '')
    validated = status == 'validated' or status.startswith(('validated_', 'available_validated'))
    if not validated or category not in {
        'Major Cities of Australia', 'Inner Regional Australia', 'Outer Regional Australia',
        'Remote Australia', 'Very Remote Australia',
    }:
        return 'No validated remoteness classification is available for this snapshot.'
    year = _number(row.get('remoteness_reference_year'))
    share = _number(row.get('remoteness_dominant_population_share'))
    detail = f' ({year:.0f} Census)' if year is not None else ''
    if share is not None and 0 <= share <= 1:
        detail += f' covers {share:.1%} of the mapped population'
    return f'{category}{detail}. This area-level classification does not describe every resident.'


def _table(headers, rows, caption):
    head = ''.join(f'<th scope="col">{escape(str(h))}</th>' for h in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(_text(v, "Unavailable"))}</td>' for v in row) + '</tr>' for row in rows)
    return f'<div class="table-scroll"><table><caption>{escape(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _select_snapshot(frame, area, snapshot):
    required = {'ndis_service_area', 'quarter', 'quarter_end_date'}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError('Area brief requires columns: ' + ', '.join(missing))
    local = frame.loc[frame.ndis_service_area.eq(area)].copy()
    if local.empty:
        raise ValueError(f'No canonical rows found for service area: {area}')
    dates = pd.to_datetime(local.quarter_end_date, errors='coerce')
    matched = local.loc[local.quarter.astype(str).eq(str(snapshot))]
    if matched.empty:
        try:
            target = pd.Timestamp(snapshot)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'Unknown snapshot for {area}: {snapshot}') from exc
        matched = local.loc[dates.eq(target)]
    if len(matched) != 1:
        raise ValueError(f'Expected one canonical row for {area} at {snapshot}; found {len(matched)}')
    row = matched.iloc[0]
    end = pd.Timestamp(row.quarter_end_date)
    if pd.isna(end):
        raise ValueError('Selected snapshot has an invalid quarter-end date')
    reference = frame.loc[frame.ndis_service_area.eq('Australia') & pd.to_datetime(frame.quarter_end_date, errors='coerce').eq(end)]
    if len(reference) > 1:
        raise ValueError('Selected snapshot contains duplicate national reference rows')
    return row, reference.iloc[0] if len(reference) else pd.Series(dtype=object), end


def _signal_record(signals, area, quarter):
    if signals is None:
        return None
    if isinstance(signals, pd.DataFrame):
        if not {'Service area', 'Snapshot'}.issubset(signals):
            return None
        selected = signals.loc[signals['Service area'].eq(area) & signals['Snapshot'].astype(str).eq(str(quarter))]
        if len(selected) != 1:
            return None
        return selected.iloc[0]
    if isinstance(signals, (pd.Series, Mapping)):
        if 'Service area' not in signals or 'Snapshot' not in signals:
            return None
        if str(signals['Service area']) != area or str(signals['Snapshot']) != str(quarter):
            return None
        return signals
    raise TypeError('signals must be an area signal mapping, DataFrame, or None')


def generate_area_brief(frame: pd.DataFrame, area: str, snapshot, *, signals=None,
                        support_evidence: Mapping[str, pd.DataFrame] | None = None,
                        source_metadata: Mapping[str, object] | None = None) -> str:
    """Return a complete printable HTML brief for one exact area and snapshot.

    ``snapshot`` accepts the canonical quarter label or exact quarter-end date.
    Optional ``signals`` must match the selected area/snapshot. Optional support
    tables must already be selected for that same area/snapshot by the caller.
    ``source_metadata`` adds supplied provenance, such as concentration support
    period dates or a canonical file fingerprint. All input text is escaped.
    """
    row, national, end = _select_snapshot(frame, area, snapshot)
    quarter = _text(row.quarter)
    state = _text(row.get('state_acronym'), '')
    area_title = area + (f' · {state}' if state else '')
    population, population_status = _population(row)
    publication = _date(row.get('source_release_date'))
    payment_start = end - pd.DateOffset(months=12) + pd.Timedelta(days=1)

    metrics = (
        ('Funded plans', row.get('funded_plans_count'), national.get('funded_plans_count'), 'count',
         'People recorded with active funded plans at this snapshot; not an estimate of all people needing support.'),
        ('Funded plans per 1,000 residents', _rate(row), _rate(national), 'rate',
         'Funded plans ÷ usable fixed 2025 ERP denominator × 1,000. Unavailable when the denominator is missing, invalid or quarantined; not need-adjusted access.'),
        ('Mean annualised plan funding', row.get('mean_plan_funding'), national.get('mean_plan_funding'), 'money',
         'Published annualised committed budget, in nominal AUD; not recorded expenditure or obtainable provider revenue.'),
        ('Mean plan utilisation', row.get('mean_plan_utilisation'), national.get('mean_plan_utilisation'), 'percent',
         'Reported use of available funding; case mix, timing, participant circumstances and supply may affect this measure.'),
        (_payment_label('Payments: preceding 12 months', row, national), row.get('service_area_payment_amount'), national.get('service_area_payment_amount'), 'money',
         'Area figures can be reported-item lower bounds where values are suppressed. National aggregates have a different coverage basis. Consecutive snapshots overlap.'),
        (_payment_label('12-month payments per current funded plan', row, national, per_plan=True), _payment_per_plan(row), _payment_per_plan(national), 'money',
         'A payment flow divided by the current plan count, not a matched participant cohort; it inherits payment coverage limits.'),
        ('Active registered providers', row.get('active_provider_count_quarter'), national.get('active_provider_count_quarter'), 'count',
         'Registered providers paid by the NDIA for agency-managed participants in the quarter. Counts overlap between areas and do not measure spare capacity, FTE or caseload.'),
    )
    observed_table = _table(
        ('Measure', 'Selected area', 'National reference', 'Definition and scope'),
        [(label, _display(local, unit), _display(reference, unit), scope) for label, local, reference, unit, scope in metrics],
        f'Observed administrative measures at {quarter}; national figures are descriptive references, not adequacy targets.')

    signal = _signal_record(signals, area, quarter)
    signal_rows = []
    for field in ('Provider presence', 'Utilisation signal', 'Competition signal', 'Evidence available'):
        signal_rows.append((field, signal.get(field, 'Unavailable for the selected snapshot') if signal is not None else 'Not supplied for the selected snapshot'))
    if signal is not None:
        signal_rows.extend((
            ('Top-ten provider payment share', _display(signal.get('Top-ten payment share (%)'), 'percent')),
            ('Other-area median top-ten payment share', _display(signal.get('Other-area median top-ten share (%)'), 'percent')),
        ))
    screening_table = _table(('Observation', 'Selected snapshot evidence'), signal_rows,
                             'Descriptive screening observations — not a shortage rating or priority score.')

    coverage = [
        ('Snapshot / data reference date', f'{quarter} — {_date(end)}'),
        ('Recorded publication date', publication + ('; do not substitute the snapshot date' if publication == 'Not recorded' else '')),
        ('Payment support period', f'{_date(payment_start)} to {_date(end)}; preceding 12 months'),
        ('Provider activity period', f'Quarter ending {_date(end)}; agency-managed payment activity only'),
        ('Concentration support period', 'Exact dates must be taken from the supplied source details below; if absent, they are not verified in this brief. Concentration is a six-month support measure with a three-month lag.'),
        ('Population reference', f'2025 ERP; retained denominator: {_display(population)}'),
        ('Population denominator status', population_status),
        ('Population interpretation', 'Even a usable denominator is a geographic estimate, not disability prevalence or NDIS eligibility. Check the allocation method before citing a local rate.'),
        ('Remoteness classification', _remoteness_description(row)),
        ('Canonical source status', _text(row.get('source_status'))),
        ('Data-quality flags', _text(row.get('data_quality_flag'), 'No flag recorded; this does not certify source accuracy')),
        ('Payment coverage status', _text(row.get('payment_data_status'))),
        ('Suppressed payment item rows', _text(row.get('payment_item_rows_suppressed'))),
        ('Reported payment item coverage', _display(_number(row.get('payment_item_row_coverage')) * 100, 'percent') if _number(row.get('payment_item_row_coverage')) is not None else 'Unavailable'),
    ]
    if source_metadata:
        coverage.extend((_text(key).replace('_', ' '), _text(value)) for key, value in source_metadata.items())
    coverage_table = _table(('Source or coverage detail', 'Recorded basis'), coverage, 'Periods, provenance and coverage travel with this exported brief.')

    support_parts = []
    for name, table in (support_evidence or {}).items():
        support_parts.append(f'<h3>{escape(str(name))}</h3>')
        if not isinstance(table, pd.DataFrame) or table.empty:
            support_parts.append('<p>Comparable published rows were not supplied for the selected area and snapshot.</p>')
        else:
            support_parts.append(_table(tuple(map(str, table.columns)), table.itertuples(index=False, name=None), str(name)))
    if not support_parts:
        support_parts.append('<p>No support or participant breakdowns were supplied for this exact area and snapshot.</p>')

    gap_rows = (
        ('Available service capacity', 'Not measured by administrative provider counts', 'Waiting time, service refusals, available hours, service location, travel and accessible referral pathways.'),
        ('Quality and safeguarding', 'Not measured in this brief', 'Participant-reported safety and suitability, complaints and safeguarding evidence interpreted with appropriate context.'),
        ('Workforce availability and capability', 'Not measured in this brief', 'Filled/vacant FTE, turnover, skills, supervision, cultural safety, communication access and specialist capability.'),
        ('Participant experience and agency', 'No local evidence has been entered', 'Accessible, consent-based accounts of choice, waiting, continuity, service fit and priorities, including people who are not using services.'),
    )
    gap_table = _table(('Evidence dimension', 'Current status', 'Evidence to investigate locally'), gap_rows,
                       'Missing evidence remains unknown; it is not a favourable assessment.')
    questions = (
        'Which particular support and participant-defined outcome is being investigated? Avoid treating all NDIS spending as one service market.',
        'Who is waiting, being refused, travelling or going without a suitable service, and whose experience is absent from current records?',
        'What do participants and representative organisations identify as priorities? Offer accessible ways to contribute, with consent and appropriate recognition of expertise.',
        'Which relevant providers have available capacity, appropriate capability and accessible referral pathways, rather than merely recorded payment activity?',
        'How do plan management, funded support categories, age, disability, language, cultural safety and travel affect actual access?',
        'What local quality, safeguarding and workforce evidence supports or challenges the administrative pattern?',
        'For a proposed service, what workforce, costs, feasible referral assumptions and participant choices would support delivery? Budgets and historic payments are not obtainable revenue.',
        'What evidence would change the interpretation, who will obtain it, and when will participants and partners review the findings?',
    )
    question_list = '<ol>' + ''.join(f'<li>{escape(q)}</li>' for q in questions) + '</ol>'
    record_fields = (
        ('record-date', 'Date and recorder / organisation'),
        ('record-question', 'Specific question and support / community in scope'),
        ('record-source', 'Evidence source, method, coverage and consent arrangements'),
        ('record-evidence', 'Observed evidence or account — leave blank until collected'),
        ('record-limits', 'Limitations, missing perspectives and conflicting evidence'),
        ('record-action', 'Participant-informed interpretation, agreed next action, owner and review date'),
    )
    record_form = '<fieldset><legend>Blank local evidence record</legend>' + ''.join(
        f'<div class="record-field"><label for="{field}">{escape(label)}</label><textarea id="{field}" name="{field}" rows="3"></textarea></div>'
        for field, label in record_fields) + '</fieldset>'
    source_links = '<ul>' + ''.join(f'<li><a href="{escape(url, quote=True)}">{escape(label)}</a></li>' for label, url in _SOURCES) + '</ul>'
    if source_metadata:
        supplied_links = []
        for label, value in source_metadata.items():
            url = str(value)
            if urlsplit(url).scheme in {'http', 'https'} and urlsplit(url).netloc:
                supplied_links.append(f'<li><a href="{escape(url, quote=True)}">{escape(str(label))}</a></li>')
        if supplied_links:
            source_links += '<ul>' + ''.join(supplied_links) + '</ul>'

    return f'''<!doctype html>
<html lang="en-AU"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(area_title)} — NDIS area investigation brief — {escape(quarter)}</title>
<style>
body{{font-family:'Segoe UI',system-ui,sans-serif;color:#324660;background:#ffffff;line-height:1.55;margin:0}}
main{{max-width:1120px;margin:auto;padding:2rem}}h1,h2,h3{{color:#071a38;line-height:1.25}}
h1{{font-size:1.9rem}}h2{{margin-top:2rem;font-size:1.4rem}}h3{{font-size:1.1rem}}
.eyebrow{{font-weight:bold;color:#123965}}.scope{{border-left:5px solid #df9121;padding:.7rem 1rem;background:#fffbea}}
table{{width:100%;border-collapse:collapse;margin:1rem 0;font-size:.94rem}}caption{{text-align:left;font-weight:bold;margin-bottom:.5rem}}
th,td{{text-align:left;vertical-align:top;border:1px solid #c3cfdd;padding:.6rem;overflow-wrap:anywhere}}th{{background:#edf3fa}}
.table-scroll{{overflow-x:auto}}a{{color:#123965}}a:focus-visible,textarea:focus-visible{{outline:3px solid #9c6500;outline-offset:2px}}
li{{margin:.4rem 0}}fieldset{{border:1px solid #657984;padding:1rem}}legend,label{{font-weight:bold}}
.record-field{{margin-bottom:1rem;break-inside:avoid}}label{{display:block}}textarea{{box-sizing:border-box;width:100%;font:inherit;min-height:5rem;border:1px solid #657984;background:white;color:#071a38}}
.small{{font-size:.9rem;color:#324660}}@media(max-width:650px){{main{{padding:1rem}}h1{{font-size:1.5rem}}}}
@media print{{@page{{size:A4 landscape;margin:14mm}}main{{max-width:none;padding:0}}body{{font-size:10pt;background:white}}h2,h3,caption{{break-after:avoid}}tr,.scope{{break-inside:avoid}}.table-scroll{{overflow:visible}}a{{color:inherit;text-decoration:underline}}textarea{{resize:none;overflow:visible}}}}
</style></head><body><main>
<header><p class="eyebrow">Good Measure | For Community</p><h1>{escape(area_title)}<br>Area investigation brief</h1>
<p><strong>Selected snapshot:</strong> {escape(quarter)} · {_date(end)}</p></header>
<p class="scope">This brief supports local investigation, advocacy and sector planning. Administrative patterns do not establish unmet need, service adequacy, quality, spare capacity or a commercial opportunity. Descriptive screening flags are not a priority score. No local consultation or service-availability assessment is claimed.</p>
<h2>1. Observed values and their limits</h2>{observed_table}
<h2>2. Screening observations</h2>{screening_table}
<p>Concentration describes the payment share of the ten largest providers within its published scope. An above-peer share does not by itself establish restricted choice, and a below-peer share does not establish adequate choice.</p>
<h2>3. Source periods, population and coverage</h2>{coverage_table}{source_links}
<h2>4. Support and participant context</h2>{''.join(support_parts)}
<p class="small">Separate age, disability, payment and provider breakdowns must not be added together or interpreted as a joint participant subgroup. Provider classes overlap. Suppressed values remain unavailable; reported-item payment sums may be lower bounds. Recorded support mix does not identify unmet demand or obtainable provider revenue.</p>
<h2>5. Evidence still needed</h2>{gap_table}
<h2>6. Local investigation questions</h2>{question_list}
<h2>7. Local evidence record</h2>
<p>No local evidence has been entered. Complete the blank fields only after collecting and checking evidence. Keep identifiable personal or health information out of this shareable brief; arrange consent, safe storage and any participant review separately. Entries stay in this browser document and are not submitted to a service. Use the browser's print command to retain a completed paper or PDF record.</p>
{record_form}
<footer><p class="small">Prepared from the exact selected canonical snapshot and any context supplied by the atlas. A snapshot date is not a publication date. Refresh the evidence and its local interpretation before a later decision.</p></footer>
</main></body></html>'''
