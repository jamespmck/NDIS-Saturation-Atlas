"""Local meeting and submission evidence from an exact service-panel snapshot."""
from __future__ import annotations

import math
import pandas as pd

from ndis_brief_format import format_brief
from ndis_explorer import (BENCHMARKS, METRICS, _basis_primitives, _evidence_status,
                           _reference_details, validated_remoteness)


def _finite(value):
    return pd.notna(value) and math.isfinite(float(value))


def _reference_name(benchmark, metric, label, count):
    if benchmark == 'National mean':
        if metric == 'providers_per_1000_plans':
            return f'the mean of {count} comparable local provider rates'
        return 'Australia'
    if benchmark == 'Remoteness mean':
        return f'the mean across {count} comparable areas including this area'
    if benchmark == 'Other-area median':
        return f'the median of {count} other areas'
    if benchmark == 'Historical baseline':
        return f'the first compatible positive value ({label})'
    return f'the previous quarter ({label})'


def _figure(metric, value):
    if metric == 'mean_plan_funding':
        return f'${value:,.2f}'
    return f'{value:,.2f}' + ('%' if metric == 'mean_plan_utilisation' else '')


def _observations(history, row, metrics, benchmark):
    results, missing = [], []
    area, end = row.ndis_service_area, row.quarter_end_date
    for metric in metrics:
        name = {'funded_plans_per_1000':'The funded plan rate per 1,000 residents',
                'providers_per_1000_plans':'The active provider rate per 1,000 funded plans'}.get(
                    metric, METRICS[metric].replace(' (%)', ''))
        value = row[metric]
        if _evidence_status(row, metric) == 'Unverified inherited source':
            results.append(f'{name} is withheld because the inherited source is unverified.')
            continue
        if not _finite(value):
            reasons = [str(row.get(p + '_availability', '')) for p in _basis_primitives(metric)]
            if any('suppress' in reason for reason in reasons):
                results.append(f'{name} is unavailable because a source value was suppressed.')
            elif metric == 'funded_plans_per_1000' and _finite(row.funded_plans_count):
                results.append('Plan rate unavailable because the population denominator is unusable.')
            else:
                missing.append(name.removeprefix('The ').lower())
            continue
        if any(pd.isna(row.get(p + '_source')) for p in _basis_primitives(metric)):
            results.append(f'{name} is withheld because the source is missing.')
            continue
        local = f'{name} was {_figure(metric, value)}'
        if metric == 'funded_plans_per_1000':
            local += f' ({row.funded_plans_count:,.0f} funded plans, {row.population_2025_erp:,.0f} residents at 2025 population levels)'
        if metric == 'providers_per_1000_plans':
            local += f' ({row.active_provider_count_quarter:,.0f} providers, {row.funded_plans_count:,.0f} funded plans)'
        if metric == 'mean_plan_utilisation' and row.get('source_reconciliation_status') == 'mismatch':
            results.append(local + '. The published percentage could not be reproduced from the source totals. Check with the publisher before citing it.')
            continue
        reference, label, count = _reference_details(history, history, area, metric, end, benchmark)
        if not _finite(reference) or reference <= 0:
            reason = 'The reference was zero' if reference == 0 else 'No compatible positive reference was available'
            results.append(f'{local}. {reason}, so no relative difference is shown.')
            continue
        comparator = _reference_name(benchmark, metric, label, count)
        gap = (value / reference - 1) * 100
        difference = f'{gap:+.1f}% relative difference' if abs(gap) >= .05 else (
            'equal to the reference' if abs(gap) < 1e-10 else 'less than 0.05% apart')
        if metric == 'mean_plan_utilisation' and abs(value-reference) >= .005:
            difference = f'{value-reference:+.2f} percentage points, {difference}'
        results.append(f'{local} compared with {_figure(metric, reference)} for {comparator} ({difference}).')
    if missing:
        results.append('Unavailable for this snapshot — ' + ', '.join(missing) + '. Missing figures do not mean zero.')
    return results


def _payment(row):
    if not _finite(row.reported_item_payments) or row.get('payment_exposure_basis') != 'preceding_12_months_to_reference_date':
        return None
    end = row.quarter_end_date
    start = end - pd.DateOffset(months=12) + pd.Timedelta(days=1)
    count = row.get('suppressed_item_count')
    partial = row.payment_status == 'reported_items_partial_suppression' or (_finite(count) and count > 0)
    amount = f'${row.reported_item_payments:,.0f}'
    if partial:
        excluded = f'{int(count)} item rows were suppressed' if _finite(count) and count > 1 else (
            'one item row was suppressed' if count == 1 else 'some items were suppressed')
        amount = f'at least {amount} ({excluded})'
    return f'Reported item payments from {start:%d %b %Y} to {end:%d %b %Y} totalled {amount}. Adjacent 12-month windows overlap.'


def community_brief(panel, area, support, quarter, benchmark, measures):
    """Use prepared source observations, never projected rows or another service."""
    metrics = list(dict.fromkeys(measures))
    if not metrics or not set(metrics).issubset(METRICS) or benchmark not in BENCHMARKS:
        raise ValueError('Select valid measures and a benchmark.')
    service = panel.loc[panel.support_type.eq(support)]
    if 'kind' in service:
        service = service.loc[service.kind.eq('Actual')]
    selected = service.loc[service.ndis_service_area.eq(area) & service.quarter.eq(quarter)]
    if area in {'Australia', 'All areas'} or len(selected) != 1:
        raise ValueError('Choose a single local service area and an available snapshot.')
    row = selected.iloc[0]
    end = row.quarter_end_date
    if pd.to_datetime(row.get('source_period_end_date'), errors='coerce') != end:
        raise ValueError('The source period does not match this snapshot. Check the source record in Data.')
    history = service.loc[service.quarter_end_date.le(end)]
    local = history.loc[history.ndis_service_area.eq(area)]
    observations = _observations(history, row, metrics, benchmark)
    if not row[metrics].notna().any():
        previous = local.loc[local[metrics].notna().any(axis=1), 'quarter_end_date'].max()
        if pd.notna(previous):
            observations.append(f'The last snapshot with any selected measure was {previous:%d %b %Y}. Select that snapshot to examine it separately.')
    payment = _payment(row)
    if payment:
        observations.append(payment)

    limits = ['These records cannot tell us who went without support, whether providers accept referrals or whether care was safe and suitable.']
    if benchmark == 'Remoteness mean' and row[metrics].notna().any():
        category = validated_remoteness(history, end).get(area)
        if category:
            limits.append(f'The comparison group is {category}, based on the largest share of residents in the 2021 Census. Experiences may differ within the area.')
    if row[metrics].notna().any():
        if support == 'All supports':
            if 'mean_plan_funding' in metrics:
                limits.append('Funding is the annualised committed budget in AUD. It cannot predict provider revenue.')
            if 'providers_per_1000_plans' in metrics:
                limits.append('Provider counts cover registered providers paid by the NDIA for agency-managed participants this quarter. Plans include all management types.')
        elif 'six_month' in str(row.get('mean_plan_funding_basis')):
            limits.append('Funding, utilisation and providers cover six months. The exact exposure dates are unverified. Funding is in AUD for that period. Provider counts span all management types.')
    if payment:
        limits.append('Payments show recorded spending. They cannot establish the number of people served or the level of demand.')

    if support == 'All supports':
        question = 'Which supports do people want to change first? Check travel, cost and communication barriers with local disability-led groups.'
    elif support == 'Support coordination':
        question = 'Can people choose a coordinator and keep support during plan changes? Ask about handovers and gaps between referral and first contact.'
    else:
        question = f'Can people obtain suitable {support.lower()} when and where they choose? Ask about declined referrals, continuity and cultural safety.'
    actions = [question,
        'Ask the local service network to track new referrals for 12 weeks. After a further 30 days, report how many received an appointment offer within 30 days, how many were declined and how many are still waiting.']
    if not row[metrics].notna().any():
        actions.append('Ask the NDIA which missing measures it can publish for this service and area, and when. Request an explanation of any remaining gaps.')
    actions.append('Agree the question with participants first. Include people outside services and record differing views. Get consent before sharing accounts. Remove identifying details and withhold small groups that could identify someone.')
    release = pd.to_datetime(row.get('source_release_date'), errors='coerce')
    publication = f'Released {release:%d %b %Y}' if pd.notna(release) else 'Release date unverified'
    sources = [f'Good Measure, NDIS Plans and Provider Atlas. NDIA service-area records for {quarter}. {publication}. Recheck in Data using the area, service and snapshot above.']
    if row[metrics].notna().any():
        if support == 'All supports':
            if set(metrics) - {'providers_per_1000_plans'}:
                sources.append('https://dataresearch.ndis.gov.au/datasets/participant-datasets')
            if 'providers_per_1000_plans' in metrics:
                sources.append('https://dataresearch.ndis.gov.au/datasets/provider-datasets')
        else:
            sources.append('NDIA Explore service extract — ' + str(row.get('mean_plan_funding_source')))
        if 'funded_plans_per_1000' in metrics:
            sources.append('Population denominator from ABS regional population estimates for 2025.')
    if payment:
        sources.append('https://dataresearch.ndis.gov.au/datasets/payments-datasets')
    state = row.get('state_acronym')
    place = f'{area} ({state})' if pd.notna(state) and state and state != area else area
    return format_brief(
        f'{place} · {support}', f'{quarter} · {end:%d %b %Y} · {benchmark}',
        [('Recorded evidence', observations), ('Limits of the comparison', limits),
         ('Questions and proposed action', actions), ('Sources', sources)])
