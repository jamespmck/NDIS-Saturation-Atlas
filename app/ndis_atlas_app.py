from __future__ import annotations

from pathlib import Path
import re
import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
from streamlit.components.v1 import html as preview_html
from gm_map import atlas_filter_form_html, render_australia_svg_map
from ndis_data import (CANONICAL_DATA_PATH, METRIC_LABELS, build_one_quarter_forecast,
                       file_fingerprint, forecast_summary, load_canonical, national_rows, service_rows,
                       metric_coverage)
from ndis_supply import supply_signals, support_evidence, competition_evidence
from ndis_area_brief import generate_area_brief
from ndis_workspace import NAV_ITEMS,canonical_view,write_route,render_workspace
from ndis_explorer import BENCHMARKS,prepare_panel,_reference,_snapshot_references
from ndis_palette import MEASURE_COLORS, MEASURE_SHAPES, render_chart, info, warning, error, success
from ndis_findings import (trend_findings,signal_findings,scatter_findings,atlas_findings,
                          context_findings,projection_findings,comparison_findings,reconciliation_findings,
                          indexed_trend_findings)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GEO_PATH = PROJECT_ROOT / 'outputs/powerbi_map/ndis_service_area_boundaries_simplified.geojson'
APP_TITLE = 'NDIS Plans and Provider Atlas'
MEASURES = ['funded_plans_count', 'funded_plans_per_1000', 'mean_plan_utilisation',
            'mean_plan_funding', 'service_area_payment_amount', 'payment_amount_per_funded_plan',
            'active_provider_count_quarter']
ATLAS_METRICS = {
    'Provider concentration — top-ten payment share': ('top10_payment_share_pct', 40),
    'Plan utilisation': ('mean_plan_utilisation', 20),
    'Provider presence: quarterly change': ('provider_change_pct', 30),
    'Plans per 1,000 residents': ('funded_plans_per_1000', 20),
    'Mean annualised plan funding': ('mean_plan_funding', 100000),
    'Providers per 1,000 funded plans': ('providers_per_1000_plans',100),
}
ATLAS_METRIC_ALIASES = {'Provider competition':'Provider concentration — top-ten payment share'}
ATLAS_FILTER_LABELS = {
    'Provider concentration — top-ten payment share': 'Top-ten payment share',
    'Provider presence: quarterly change': 'Provider change (qtr)',
    'Plans per 1,000 residents': 'Plans / 1,000 residents',
    'Mean annualised plan funding': 'Mean annual funding',
    'Providers per 1,000 funded plans': 'Providers / 1,000 plans',
}
LABELS = {**METRIC_LABELS, 'service_area_payment_amount': 'Payments (preceding 12 months)',
          'payment_amount_per_funded_plan': '12-month payments per current plan',
          'mean_plan_funding': 'Mean annualised plan funding',
          'funded_plans_per_1000': 'Plans per 1,000 residents (2025 ERP)',
          'active_provider_count_quarter': 'Active registered providers',
          'top10_payment_share_pct':'Top-ten provider payment share (%)',
          'provider_change_pct':'Quarterly change in active registered providers (%)',
          'providers_per_1000_plans':'Providers per 1,000 funded plans'}
UNITS = {'funded_plans_count': 'Funded plans', 'funded_plans_per_1000': 'Plans / 1,000 residents',
         'mean_plan_utilisation': 'Utilisation (%)', 'mean_plan_funding': 'AUD / year',
         'service_area_payment_amount': 'AUD, preceding 12 months',
         'payment_amount_per_funded_plan': 'AUD / current funded plan',
         'active_provider_count_quarter': 'Active registered providers',
         'top10_payment_share_pct':'Percentage points of top-ten payment share',
         'provider_change_pct':'Provider count change (%)'}


def _requested_view():
    return canonical_view(st.query_params.get('view','Atlas'))


def _write_route(view, **values):
    """Keep links/bookmarks consistent with the visible selection."""
    return write_route(view,**values)


def _navigation_changed():
    view=st.session_state['app_navigation']
    if view=='Atlas':
        _atlas_controls_changed()
    elif view=='Service Areas':
        st.session_state['profile_area']='Australia'
        st.session_state.pop('profile_quarter',None)
        _write_route('Service Areas',service_area='Australia',quarter=None,metric=None,benchmark=None)
    else:
        _write_route(view)


def _profile_changed():
    area=st.session_state.get('profile_area') or 'Australia'
    values={'service_area':area,'quarter':st.session_state.get('profile_quarter')}
    if area=='Australia':
        values.update(metric=None,benchmark=None)
    _write_route('Service Areas',**values)


def _atlas_controls_changed():
    _write_route('Atlas', metric=st.session_state.get('atlas_metric'),
                 quarter=st.session_state.get('atlas_quarter'),
                 states=None,benchmark=st.session_state.get('atlas_benchmark'),
                 display=st.session_state.get('atlas_display','Map'))


def _requested_states(values, available):
    """Restore a shared selection without accepting unknown state labels."""
    if isinstance(values, str):
        values = [values]
    allowed = set(available)
    return list(dict.fromkeys(state for value in values for part in str(value).split(',')
                             if (state := part.strip().upper()) in allowed))


def _coverage_notes(frame, area, metrics):
    coverage = metric_coverage(frame, area=area, metrics=metrics)
    if coverage.empty:
        return
    st.caption('Available history: ' + '  |  '.join(
        f'{row.metric_label}: {row.coverage_label}' for row in coverage.itertuples()))
    with st.expander('History coverage and source periods'):
        columns = ['metric_label', 'coverage_label', 'first_reported_quarter',
                   'latest_reported_quarter', 'missing_quarters', 'source_history']
        st.dataframe(coverage[columns].rename(columns={
            'metric_label': 'Measure', 'coverage_label': 'Reported snapshots',
            'first_reported_quarter': 'First reported', 'latest_reported_quarter': 'Last reported',
            'missing_quarters': 'Missing snapshots', 'source_history': 'Source history'}),
            hide_index=True, width='stretch')


def _competition_period(end):
    evidence = competition_evidence(end)
    if evidence.empty or not {'support_period_start', 'support_period_end'}.issubset(evidence):
        return 'No comparable concentration release is available for this snapshot.'
    periods = evidence[['support_period_start', 'support_period_end']].drop_duplicates()
    return 'Competition support period: ' + '; '.join(
        f'{pd.Timestamp(row.support_period_start):%d %b %Y} to {pd.Timestamp(row.support_period_end):%d %b %Y}'
        for row in periods.itertuples()) + '. Direct-to-provider payment coverage; this differs from the snapshot date.'


def _page_css():
    css = Path(__file__).with_name('gm_atlas.css').read_text(encoding='utf-8')
    st.markdown(f'<style>{css}</style>', unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def _cached_load(path, fingerprint):
    return load_canonical(Path(path))


@st.cache_data(show_spinner=False)
def _cached_forecast(path, fingerprint):
    return build_one_quarter_forecast(load_canonical(Path(path))[0])


def _format_value(value, metric, signed=False):
    if value is None or pd.isna(value): return 'Unavailable'
    value = float(value)
    sign = '+' if signed and value > 0 else ''
    if metric in {'mean_plan_funding', 'payment_amount_per_funded_plan', 'service_area_payment_amount'}:
        if metric == 'service_area_payment_amount' and abs(value) >= 1e9: return f'{sign}${value/1e9:,.2f}b'
        if metric == 'service_area_payment_amount' and abs(value) >= 1e6: return f'{sign}${value/1e6:,.1f}m'
        return f'{sign}${value:,.0f}'
    if metric == 'mean_plan_utilisation': return f'{sign}{value:.1f}' + (' pp' if signed else '%')
    if metric == 'top10_payment_share_pct': return f'{sign}{value:.1f}' + (' pp' if signed else '%')
    if metric == 'provider_change_gap_pp': return f'{sign}{value:.1f} pp'
    if metric == 'provider_change_pct': return f'{sign}{value:.1f}%'
    if metric in {'funded_plans_count', 'active_provider_count_quarter'}: return f'{sign}{value:,.0f}'
    return f'{sign}{value:,.1f}'


def _metric_cards(current, previous, metrics):
    for start in range(0, len(metrics), 3):
        for col, metric in zip(st.columns(min(3, len(metrics)-start)), metrics[start:start+3]):
            now = current.get(metric, np.nan)
            prior = previous.get(metric, np.nan) if previous is not None else np.nan
            change = _format_value(now-prior, metric, True)+' since prior snapshot' if pd.notna(now) and pd.notna(prior) else None
            col.metric(LABELS[metric], _format_value(now, metric), change, delta_color='off')


def _trend(history, metric, national=None):
    data = history[['quarter','quarter_end_date',metric]].copy().rename(columns={metric:'value'})
    data['Series'] = 'Selected area' if national is not None else 'Australia'
    if national is not None:
        comp = national[['quarter','quarter_end_date',metric]].copy().rename(columns={metric:'value'})
        comp['Series'] = 'Australia reference'
        data = pd.concat([data,comp],ignore_index=True)
    axis = alt.Axis(format='$~s' if metric in {'mean_plan_funding','service_area_payment_amount','payment_amount_per_funded_plan'} else ',.1f')
    domain=['Selected area','Australia reference'] if national is not None else ['Australia']
    colours=['#071A38','#995100'] if national is not None else ['#071A38']
    return alt.Chart(data).mark_line(point=True,strokeWidth=2.5).encode(
        x=alt.X('quarter_end_date:T',title='Snapshot',axis=alt.Axis(format='%b %Y',labelAngle=-25)),
        y=alt.Y('value:Q',title=UNITS[metric],scale=alt.Scale(zero=False),axis=axis),
        color=alt.Color('Series:N',scale=alt.Scale(domain=domain,range=colours),legend=alt.Legend(orient='bottom',title=None) if national is not None else None),
        strokeDash=alt.StrokeDash('Series:N',legend=None),
        tooltip=['quarter:N','Series:N',alt.Tooltip('value:Q',title=LABELS[metric],format=',.1f')]
    ).properties(height=240)


def _latest(frame):
    return service_rows(frame).loc[lambda x:x.quarter_end_date.eq(x.quarter_end_date.max())].copy()


def _national_indexed_data(national):
    """Index all four measures to the first shared, positive baseline."""
    labels = {
        'funded_plans_per_1000': 'Plans per 1,000 residents',
        'mean_plan_funding': 'Mean annualised plan funding',
        'mean_plan_utilisation': 'Mean plan utilisation',
        'providers_per_1000_plans': 'Providers per 1,000 funded plans',
    }
    data = national.sort_values('quarter_end_date').copy()
    plans = data.funded_plans_count.where(data.funded_plans_count.gt(0))
    data['providers_per_1000_plans'] = data.active_provider_count_quarter / plans * 1000
    data[list(labels)] = data[list(labels)].replace([np.inf, -np.inf], np.nan)
    shared = data[list(labels)].notna().all(axis=1) & data[list(labels)].gt(0).all(axis=1)
    columns = ['quarter', 'quarter_end_date', 'metric', 'value', 'index', 'Measure', 'Unit', 'baseline_quarter', 'segment']
    if not shared.any():
        return pd.DataFrame(columns=columns)
    baseline = data.loc[shared].iloc[0]
    data = data.loc[data.quarter_end_date.ge(baseline.quarter_end_date)]
    indexed = data.melt(id_vars=['quarter', 'quarter_end_date'], value_vars=list(labels),
                        var_name='metric', value_name='value')
    indexed['index'] = indexed.value / indexed.metric.map(baseline[list(labels)]).astype(float) * 100
    indexed['Measure'] = indexed.metric.map(labels)
    indexed['Unit'] = indexed.metric.map({
        'funded_plans_per_1000': 'Plans / 1,000 residents (2025 ERP)',
        'mean_plan_funding': 'AUD / year',
        'mean_plan_utilisation': '%',
        'providers_per_1000_plans': 'Active registered providers / 1,000 funded plans',
    })
    indexed['baseline_quarter'] = baseline.quarter
    indexed['segment'] = indexed.groupby('metric', sort=False)['index'].transform(lambda s: s.isna().cumsum())
    return indexed


def _national_indexed_chart(data):
    labels = data.Measure.drop_duplicates().tolist()
    lines = alt.Chart(data).mark_line(point=True, strokeWidth=2.5).encode(
        x=alt.X('quarter_end_date:T', title='Snapshot', axis=alt.Axis(format='%b %Y', labelAngle=-25)),
        y=alt.Y('index:Q', title='Index (first shared snapshot = 100)', scale=alt.Scale(zero=False)),
        color=alt.Color('Measure:N', scale=alt.Scale(domain=labels, range=MEASURE_COLORS),
                        legend=alt.Legend(orient='bottom', columns=1, title=None, labelLimit=400)),
        strokeDash=alt.StrokeDash('Measure:N', sort=labels, legend=None),
        detail='segment:N',
        tooltip=[alt.Tooltip('quarter:N', title='Snapshot'), 'Measure:N',
                 alt.Tooltip('index:Q', title='Index', format='.1f'),
                 alt.Tooltip('value:Q', title='Reported / derived value', format=',.2f'),
                 'Unit:N', alt.Tooltip('baseline_quarter:N', title='Baseline snapshot')],
    )
    baseline = alt.Chart(pd.DataFrame({'Baseline': [100]})).mark_rule(
        color='#657984', strokeDash=[4, 4]).encode(y='Baseline:Q')
    return (lines + baseline).properties(height=360)


def _signal_chart(signals, limit=20):
    """A categorical matrix keeps missing evidence distinct from an unflagged value."""
    definitions = {
        'Provider presence': ('Provider', 'Provider count fell while plans grew'),
        'Utilisation signal': ('Utilisation', 'Below national utilisation'),
        'Competition signal': ('Competition', 'Above area-peer median'),
    }
    records = []
    selected = signals.head(limit)
    for _, row in selected.iterrows():
        for field, (label, flagged) in definitions.items():
            status = str(row[field])
            missing = status in {'Unavailable', 'Not yet available', 'Insufficient comparable history'}
            records.append({'Area': row['Service area'], 'Signal': label,
                            'Status': 'Unavailable' if missing else 'Flag observed' if status == flagged else 'Not flagged',
                            'Detail': status, 'State': row['State']})
    data = pd.DataFrame(records)
    chart = alt.Chart(data).mark_point(filled=True,size=150).encode(
        x=alt.X('Signal:N', title=None, sort=[d[0] for d in definitions.values()],
                axis=alt.Axis(labelAngle=0, labelLimit=120)),
        y=alt.Y('Area:N', title=None, sort=selected['Service area'].tolist(), axis=alt.Axis(labelLimit=180,labelOverlap=False)),
        color=alt.Color('Status:N', scale=alt.Scale(domain=['Flag observed', 'Not flagged', 'Unavailable'],
                        range=['#995100', '#21659b', '#8A8F98']), legend=alt.Legend(orient='bottom', title=None)),
        shape=alt.Shape('Status:N', scale=alt.Scale(domain=['Flag observed', 'Not flagged', 'Unavailable'],
                        range=['diamond', 'circle', 'cross']), legend=alt.Legend(orient='bottom',title=None)),
        tooltip=['Area:N', 'State:N', 'Signal:N', 'Status:N', 'Detail:N'],
    ).properties(height=max(95, len(selected)*25))
    return chart


def _supply_scatter(signals):
    data = signals.copy()
    data['Concentration difference'] = data['Top-ten payment share (%)'] - data['Other-area median top-ten share (%)']
    data['Utilisation difference'] = data['Utilisation (%)'] - data['National utilisation (%)']
    data = data.dropna(subset=['Concentration difference', 'Utilisation difference'])
    points = alt.Chart(data).mark_circle(opacity=.8, stroke='white', strokeWidth=.6).encode(
        x=alt.X('Concentration difference:Q', title=['Top-ten share minus other-area median','(percentage points)']),
        y=alt.Y('Utilisation difference:Q', title='Utilisation difference (pp)'),
        color=alt.Color('State:N', scale=alt.Scale(domain=['ACT','NSW','NT','QLD','SA','TAS','VIC','WA'],range=['#4C78A8','#1F4E79','#A33D00','#6B3F8E','#11665C','#596700','#A33063','#6B4D29']),legend=alt.Legend(orient='bottom',columns=4,title=None)),
        size=alt.Size('Funded plans:Q', scale=alt.Scale(range=[45, 650]), legend=None),
        tooltip=['Service area:N', 'State:N', alt.Tooltip('Top-ten payment share (%):Q', format='.0f'),
                 alt.Tooltip('Utilisation (%):Q', format='.1f'), 'Active registered providers:Q', 'Funded plans:Q'],
    )
    zero = alt.Chart(pd.DataFrame({'zero': [0]}))
    return (points + zero.mark_rule(strokeDash=[4,4], color='#657984').encode(x='zero:Q') +
            zero.mark_rule(strokeDash=[4,4], color='#657984').encode(y='zero:Q')).properties(height=350)


def _benchmark_chart(plot, metric, limit=20):
    data = plot.copy()
    data['Difference'] = pd.to_numeric(data['_map_score'], errors='coerce')
    data = data.dropna(subset=['Difference'])
    data = data.loc[data.Difference.abs().nlargest(limit).index].sort_values('Difference')
    chart = alt.Chart(data).mark_bar().encode(
        x=alt.X('Difference:Q', title='Difference from selected reference  |  '+UNITS[metric]),
        y=alt.Y('service_area_state_label:N', title=None, sort=data.service_area_state_label.tolist(), axis=alt.Axis(labelLimit=180,labelOverlap=False)),
        color=alt.condition(alt.datum.Difference < 0, alt.value('#854473'), alt.value('#21659b')),
        tooltip=[alt.Tooltip('service_area_state_label:N', title='Service area'),
                 alt.Tooltip(f'{metric}:Q', title=LABELS[metric], format=',.1f'), alt.Tooltip('Difference:Q', format='+,.1f')],
    )
    zero=alt.Chart(pd.DataFrame({'zero':[0]})).mark_rule(color='#475569').encode(x='zero:Q')
    return (chart+zero).properties(height=max(220,len(data)*25))


def _context_chart(table, value, group):
    data=table.copy()
    data[value]=pd.to_numeric(data[value],errors='coerce')
    tooltip=[alt.Tooltip(f'{group}:N',title='Group'),alt.Tooltip(f'{value}:Q',format=',.1f')]
    if 'Suppressed items' in data: tooltip.append(alt.Tooltip('Suppressed items:Q'))
    return alt.Chart(data.dropna(subset=[value])).mark_bar(color='#071A38',cornerRadiusEnd=3).encode(
        x=alt.X(f'{value}:Q',title=value,axis=alt.Axis(format='$~s' if 'AUD' in value else '~s')),
        y=alt.Y(f'{group}:N',title=None,sort=data[group].tolist(),axis=alt.Axis(labelLimit=180,labelOverlap=False)),
        tooltip=tooltip,
    ).properties(height=max(160,len(data)*27))


def _projection_history(frame, forecast, metric, area='Australia'):
    history=frame.loc[frame.ndis_service_area.eq(area)].sort_values('quarter_end_date')
    row=forecast.loc[forecast.ndis_service_area.eq(area)&forecast.metric.eq(metric)].iloc[0]
    projected=pd.Timestamp(row.forecast_quarter_end_date)
    observed=alt.Chart(history).mark_line(point=True,color='#071A38').encode(
        x=alt.X('quarter_end_date:T',title='Snapshot',axis=alt.Axis(format='%b %Y',labelAngle=-25)),
        y=alt.Y(f'{metric}:Q',title=UNITS[metric],scale=alt.Scale(zero=False)),
        tooltip=['quarter:N',alt.Tooltip(f'{metric}:Q',title='Actual',format=',.1f')])
    segment=pd.DataFrame({'Date':[history.quarter_end_date.iloc[-1],projected],
                          'Value':[row.latest_actual,row.forecast]})
    extension=alt.Chart(segment).mark_line(color='#995100',strokeDash=[5,4]).encode(x='Date:T',y='Value:Q')
    future=pd.DataFrame({'Date':[projected],'Value':[row.forecast],'Low':[row.forecast_low],'High':[row.forecast_high]})
    point=alt.Chart(future).mark_point(shape='diamond',filled=True,size=110,color='#995100').encode(
        x='Date:T',y='Value:Q',tooltip=[alt.Tooltip('Value:Q',title='Projection',format=',.1f'),
        alt.Tooltip('Low:Q',title='Descriptive lower bound',format=',.1f'),alt.Tooltip('High:Q',title='Descriptive upper bound',format=',.1f')])
    interval=alt.Chart(future.dropna(subset=['Low','High'])).mark_rule(color='#995100',strokeWidth=3).encode(x='Date:T',y='Low:Q',y2='High:Q')
    return (observed+extension+interval+point).properties(height=300)


def _projection_comparison(table, metric):
    order=table.sort_values('latest_actual',ascending=False).ndis_service_area.tolist()
    data=table.copy()
    data['Low']=data[['latest_actual','forecast']].min(axis=1)
    data['High']=data[['latest_actual','forecast']].max(axis=1)
    base=alt.Chart(data).encode(y=alt.Y('ndis_service_area:N',title=None,sort=order,axis=alt.Axis(labelLimit=180,labelOverlap=False)))
    ranges=base.transform_filter('isValid(datum.forecast_low) && isValid(datum.forecast_high)').mark_rule(color='#AAB2BF',strokeWidth=5,opacity=.65).encode(x='forecast_low:Q',x2='forecast_high:Q')
    joins=base.mark_rule(color='#657984').encode(x='Low:Q',x2='High:Q')
    long=data.melt(id_vars=['ndis_service_area','forecast_low','forecast_high'],value_vars=['latest_actual','forecast'],var_name='Series',value_name='Value')
    long['Series']=long.Series.map({'latest_actual':'Latest actual','forecast':'Projection'})
    points=alt.Chart(long).mark_point(filled=True,size=85).encode(
        x=alt.X('Value:Q',title=UNITS[metric],scale=alt.Scale(zero=False)),
        y=alt.Y('ndis_service_area:N',title=None,sort=order,axis=alt.Axis(labelLimit=180,labelOverlap=False)),
        color=alt.Color('Series:N',scale=alt.Scale(domain=['Latest actual','Projection'],range=['#071A38','#995100']),legend=alt.Legend(orient='bottom',title=None)),
        shape=alt.Shape('Series:N',scale=alt.Scale(domain=['Latest actual','Projection'],range=['circle','diamond']),legend=None),
        tooltip=[alt.Tooltip('ndis_service_area:N',title='Area'),'Series:N',alt.Tooltip('Value:Q',format=',.1f'),
                 alt.Tooltip('forecast_low:Q',title='Descriptive lower bound',format=',.1f'),alt.Tooltip('forecast_high:Q',title='Descriptive upper bound',format=',.1f')],
    )
    return (ranges+joins+points).properties(height=max(220,len(data)*35))


def _purpose():
    st.caption('Explore potential supply pressure through provider presence, competition and utilisation, alongside quality, workforce availability and capability, and participant knowledge.')
    with st.expander('How to interpret these indicators'):
        st.write('Signals identify questions for investigation. High or low values are not automatically good or bad. Population rates use a fixed 2025 ERP denominator; payments are overlapping 12-month snapshots in nominal dollars. Quality and workforce measures require additional local evidence.')


def _visual_notes(what,how,findings,*,show_what=True,show_interpretation=True):
    """Show only the descriptive findings supported by the selected evidence."""
    if show_what:
        st.caption('What it shows: '+what)
    if findings:
        st.markdown('**Key findings**\n\n'+'\n'.join('- '+finding for finding in findings))
    if show_interpretation:
        with st.expander('Interpretation and appropriate use'):
            st.write(how)


def _atlas_slice(frame,quarter,name,states=(),benchmark=None):
    """Construct measured indicators and their explicitly named comparison basis."""
    name=ATLAS_METRIC_ALIASES.get(name,name)
    measured=prepare_panel(frame)
    services=service_rows(measured)
    plot=services.loc[services.quarter.eq(quarter)].copy()
    end=plot.quarter_end_date.max()
    metric,_=ATLAS_METRICS[name]
    if metric=='top10_payment_share_pct':
        signals=supply_signals(frame.loc[frame.quarter_end_date.le(end)]).set_index('Service area')
        plot[metric]=plot.ndis_service_area.map(signals['Top-ten payment share (%)'])
        plot['comparison_value']=plot.ndis_service_area.map(signals['Other-area median top-ten share (%)'])
        plot['_map_score']=plot[metric]-plot.comparison_value
        reference='the other-area median'
        what='Top-ten provider payment share, compared with the median of other service areas. It covers direct-to-provider payments for six months of supports ending three months before the snapshot.'
        how='Look for places where payment concentration may limit effective choice, then investigate support categories, entry barriers and participant experience. Concentration alone does not establish inadequate supply.'
    elif metric=='provider_change_pct':
        previous=services.loc[services.quarter_end_date.dt.to_period('Q').eq(end.to_period('Q')-1)].set_index('ndis_service_area').active_provider_count_quarter
        prior=plot.ndis_service_area.map(previous).where(lambda x:x.gt(0))
        plot[metric]=(plot.active_provider_count_quarter/prior-1)*100
        plot['_map_score']=plot[metric]
        plot['comparison_value']=0.
        reference='no change from the prior snapshot'
        what='Percentage change in active registered providers since the previous snapshot. Counts cover providers paid by the NDIA for agency-managed participants, not all providers or available capacity.'
        how='Investigate provider losses alongside plan growth, service closures, plan-management changes and local workforce evidence. A falling count can be a screening signal; it is not a capacity estimate.'
    else:
        benchmark=benchmark if benchmark in BENCHMARKS else 'National mean'
        plot['comparison_value']=[reference[0] for reference in _snapshot_references(measured,plot,metric,benchmark)]
        plot['_map_score']=plot[metric]-plot.comparison_value
        reference={'National mean':'the national reference','Other-area median':'the other-area median',
                   'Historical baseline':'the first compatible area baseline','Previous quarter':'the previous quarter',
                   'Remoteness mean':'the remoteness mean'}[benchmark]
        descriptions={
            'mean_plan_utilisation':('Reported plan utilisation compared with the national value for the same snapshot.','Use low utilisation to ask about availability, suitability, administrative delays and participant circumstances; combine it with provider and competition signals.'),
            'funded_plans_per_1000':('Funded plans per 1,000 residents using a fixed 2025 ERP denominator, compared with the national rate.','Use this as context for scheme activity and service-development scale. It is not need-adjusted access or the proportion of eligible people receiving supports.'),
            'mean_plan_funding':('Mean annualised committed plan funding compared with the national value, in nominal dollars.','Investigate disability, age and complex-support mix before interpreting funding differences. Higher budgets do not establish unmet demand or locally available revenue.'),
            'providers_per_1000_plans':('Recorded active providers per 1,000 funded plans.','Provider counts and funded plans have mixed plan-management scope; this is not capacity or caseload.'),
        }
        what,how=descriptions[metric]
        if metric=='providers_per_1000_plans' and benchmark=='National mean':
            reference='the mean of comparable service-area provider rates'
            how+=' The national unique-provider ratio is a separate statistic, not the local-area comparator; provider counts are not summed.'
        what=LABELS[metric]+' compared with '+reference+'.'
    if benchmark=='Remoteness mean' and metric in {'top10_payment_share_pct','provider_change_pct'}:
        plot['comparison_value']=[reference[0] for reference in _snapshot_references(plot,plot,metric,benchmark)]
        plot['_map_score']=plot[metric]-plot.comparison_value
        reference='the remoteness mean'
        what=LABELS[metric]+' compared with '+reference+'. '+what
    plot['benchmark_basis_label']=reference
    plot['quarter_display']=quarter
    plot['selected_benchmark_gap']=-plot['_map_score']
    if states:plot=plot.loc[plot.state_acronym.isin(states)].copy()
    return plot,metric,reference,what,how


def _verified_insight_rows(frame,fields):
    valid=pd.Series(True,index=frame.index)
    for field in fields:
        column=field+'_source_status'
        if column in frame:
            valid &= ~frame[column].fillna('unavailable').astype(str).str.contains(
                'unverified|unavailable|suppressed|withheld|quarantin',case=False,regex=True)
    return valid


@st.cache_data(show_spinner=False)
def _atlas_finding_evidence(frame,quarter,name,benchmark):
    """Recalculate insights from the selected snapshot and its earlier quarters."""
    measured=prepare_panel(frame)
    areas=service_rows(measured)
    end=areas.loc[areas.quarter.eq(quarter),'quarter_end_date'].max()
    quarters=(areas.loc[areas.quarter_end_date.le(end)].sort_values('quarter_end_date')
              .quarter.drop_duplicates().tail(4))
    history=[]
    parents={'funded_plans_per_1000':['funded_plans_count'],
             'providers_per_1000_plans':['funded_plans_count','active_provider_count_quarter'],
             'provider_change_pct':['active_provider_count_quarter']}
    for period in quarters:
        snapshot,metric,*_=_atlas_slice(frame,period,name,benchmark=benchmark)
        snapshot['_insight_verified']=_verified_insight_rows(snapshot,parents.get(metric,[metric]))
        if metric=='provider_change_pct':
            previous_end=(snapshot.quarter_end_date.max().to_period('Q')-1).end_time.normalize()
            previous=areas.loc[areas.quarter_end_date.eq(previous_end)].set_index('ndis_service_area')
            previous_valid=_verified_insight_rows(previous,['active_provider_count_quarter'])
            snapshot['_insight_verified'] &= snapshot.ndis_service_area.map(previous_valid).fillna(False).astype(bool)
        history.append(snapshot)
    history=pd.concat(history,ignore_index=True)
    current=history.loc[history.quarter.eq(quarter)].copy()
    for field in ['mean_plan_utilisation','mean_plan_funding','providers_per_1000_plans']:
        reference=pd.Series([item[0] for item in _snapshot_references(measured,current,field,benchmark)],index=current.index)
        current['_insight_gap_'+field]=(current[field]-reference).where(
            _verified_insight_rows(current,parents.get(field,[field])))
    prior_end=(end.to_period('Q')-1).end_time.normalize()
    previous=areas.loc[areas.quarter_end_date.eq(prior_end)].set_index('ndis_service_area')
    previous=previous.loc[_verified_insight_rows(previous,['funded_plans_count','active_provider_count_quarter'])]
    prior_plans=current.ndis_service_area.map(previous.funded_plans_count).where(lambda values:values.gt(0))
    prior_providers=current.ndis_service_area.map(previous.active_provider_count_quarter).where(lambda values:values.gt(0))
    verified=_verified_insight_rows(current,['funded_plans_count','active_provider_count_quarter'])
    current['_insight_plan_growth_pct']=((current.funded_plans_count/prior_plans-1)*100).where(verified)
    current['_insight_provider_growth_pct']=((current.active_provider_count_quarter/prior_providers-1)*100).where(verified)
    current['_insight_density_change_pct']=((current.providers_per_1000_plans/(prior_providers/prior_plans*1000)-1)*100).where(verified)
    return current,history


def _overview(frame,audit):
    _purpose()
    national=national_rows(frame).sort_values('quarter_end_date')
    current=national.iloc[-1]
    previous=national.iloc[-2] if len(national)>1 else None
    _metric_cards(current,previous,['funded_plans_count','mean_plan_utilisation','active_provider_count_quarter'])
    st.subheader('National change')
    _coverage_notes(frame, 'Australia', ['funded_plans_per_1000', 'mean_plan_funding',
                                        'mean_plan_utilisation', 'providers_per_1000_plans'])
    indexed = _national_indexed_data(national)
    if indexed.empty:
        info('A shared snapshot with positive values for all four measures is required to calculate the index.')
    else:
        render_chart(_national_indexed_chart(indexed), width='stretch')
        _visual_notes(
            f'Four national measures share one graph, each indexed to 100 in {indexed.baseline_quarter.iloc[0]}. '
            'An index of 110 means a 10% increase from that snapshot.',
            'Compare relative changes across plans per 1,000 residents, mean funding, mean utilisation and providers per 1,000 funded plans. '
            'The index compares movement; each measure retains its original unit in the tooltip.',
            indexed_trend_findings(indexed))
        st.caption('Providers per 1,000 funded plans = active registered providers / funded plans * 1,000. '
                   'Provider counts cover agency-managed activity; funded plans include all management types. '
                   'This ratio does not measure caseload, spare capacity or supply adequacy. Missing values remain gaps.')
        with st.expander('National trend values and index'):
            st.dataframe(indexed[['quarter', 'Measure', 'value', 'Unit', 'index']], hide_index=True, width='stretch')
    st.subheader('Area evidence matrix')
    signals=supply_signals(frame)
    st.caption('Areas are listed alphabetically. The observations are descriptive comparisons, not a priority ranking or validated shortage score. Missing evidence does not count as adequate supply.')
    render_chart(_signal_chart(signals,12),width='stretch')
    _visual_notes('Each row is an area and each symbol is a supply-screening observation.',
                  'Look for coinciding flags and missing evidence, then investigate those areas with participants, providers and local planners.',signal_findings(signals.head(12)))
    with st.expander('View supply-signal values'):
        _signal_table(signals.head(12))
    with st.expander('Other national measures'):
        _metric_cards(current,previous,['mean_plan_funding','service_area_payment_amount','payment_amount_per_funded_plan'])


def _signal_table(signals):
    columns=['Service area','State','Observed flags','Provider presence','Utilisation signal','Competition signal','Top-ten payment share (%)','Evidence available']
    columns += [column for column in ['Provider change (%)', 'Funded-plan change (%)',
                'Utilisation difference (pp)', 'Concentration difference (pp)', 'Previous snapshot'] if column in signals]
    st.dataframe(signals[columns],hide_index=True,width='stretch',column_config={'Top-ten payment share (%)':st.column_config.NumberColumn(format='%.0f%%')})


def _supply_view(frame):
    _purpose()
    signals=supply_signals(frame)
    state=st.multiselect('State or territory',sorted(signals.State.unique()),key='supply_states')
    if state:signals=signals.loc[signals.State.isin(state)]
    st.subheader('Concentration and utilisation')
    render_chart(_supply_scatter(signals),width='stretch')
    _visual_notes('Each bubble is an area; size represents funded plans. Dashed lines mark the peer-concentration and national-utilisation comparisons.',
                  'Inspect the lower-right quadrant for coinciding concentration and utilisation signals, then check service mix, participant experience and local barriers.',scatter_findings(signals))
    st.subheader('Area evidence matrix')
    limit=st.select_slider('Areas shown',options=[12,20,40,80],value=20)
    render_chart(_signal_chart(signals,limit),width='stretch')
    _visual_notes('Flags represent provider decline alongside plan growth, below-national utilisation and above-peer concentration. Shapes also distinguish unavailable evidence.',
                  'Compare combinations rather than interpreting one flag as proof of a shortage. Change the state filter or number of areas to focus the investigation.',signal_findings(signals.head(limit)))
    st.caption(f'Showing {min(limit,len(signals))} of {len(signals)} selected areas in alphabetical order. These comparisons do not rank need or service opportunity. Symbols distinguish observed comparisons and unavailable evidence.')
    with st.expander('View all supply-signal values'):
        _signal_table(signals)
    st.caption("Competition uses each area's canonical home-state slice: direct-to-provider payments for six months of supports ending three months before the snapshot. This differs from the 12-month payments measure.")
    st.caption(_competition_period(frame.quarter_end_date.max()))
    st.download_button('Download supply signals and definitions',signals.to_csv(index=False).encode(),file_name='ndis_supply_signals.csv',mime='text/csv')
    st.subheader('How to read the signals')
    st.markdown('''- **Provider presence:** active registered provider counts fell while funded plans grew since the previous snapshot. Counts include only providers paid by the NDIA for agency-managed participants in that quarter. Plan management mix and provider size can affect this signal; it is not a caseload or capacity measure.
- **Utilisation:** below the national reported mean. Investigate availability, suitability, accessibility and administrative or participant factors together.
- **Competition:** the direct-to-provider payment share received by the ten largest providers. A share above the median of other service areas is flagged. National concentration is not a suitable threshold for local markets. The six-month support window ends three months before the snapshot; geography, provider size and service mix affect concentration.
- **Observed flags:** a count of these three transparent rules. No weights, causal interpretation or validated shortage threshold are applied.''')
    with st.expander('Quality, workforce and participant evidence coverage'):
        st.table(pd.DataFrame([
        ['Quality and safeguarding','Not measured in this database','Local quality evidence, complaints and safeguarding findings with appropriate denominators; participant-reported safety and suitability.'],
        ['Workforce availability','Not measured in this database','Vacancies, filled FTE, turnover, travel time and waiting times by occupation and support category.'],
        ['Workforce capability','Not measured in this database','Qualifications, supervision, cultural safety, communication access and specialist skill mix.'],
        ['Participant experience','Not measured in this database','Accessible local evidence about choice, service refusals, waiting, suitability and continuity.'],
        ],columns=['Supply dimension','Coverage','Evidence to add']))
    st.caption('Areas are not assigned favourable quality or workforce ratings when these data are absent. Local evidence should be interpreted with participants and representative organisations before service decisions.')


def _atlas(frame,audit):
    # Rehydrate the widget values before rendering on every visit. Streamlit
    # removes widgets from session state when their view is not rendered.
    quarters=service_rows(frame).sort_values('quarter_end_date').quarter.drop_duplicates().tolist()[::-1]
    route_quarter=str(st.query_params.get('quarter',''))
    previous_quarter=st.session_state.get('atlas_quarter')
    st.session_state['atlas_quarter']=route_quarter if route_quarter in quarters else previous_quarter if previous_quarter in quarters else quarters[0]
    route_metric=ATLAS_METRIC_ALIASES.get(str(st.query_params.get('metric','')),str(st.query_params.get('metric','')))
    route_name=next((name for name,(field,_) in ATLAS_METRICS.items() if route_metric in {name,field}),None)
    st.session_state['atlas_metric']=route_name or st.session_state.get('atlas_metric',next(iter(ATLAS_METRICS)))
    route_display=str(st.query_params.get('display','Map'))
    mode=route_display if route_display in {'Map','Table'} else 'Map'
    st.session_state['atlas_display']=mode
    name=st.session_state['atlas_metric']
    quarter=st.session_state['atlas_quarter']
    choices=['Other-area median','Remoteness mean'] if ATLAS_METRICS[name][0]=='top10_payment_share_pct' else ['Previous quarter','Remoteness mean'] if ATLAS_METRICS[name][0]=='provider_change_pct' else BENCHMARKS
    requested_benchmark=str(st.query_params.get('benchmark',''))
    if requested_benchmark not in choices:requested_benchmark='National mean' if 'National mean' in choices else choices[0]
    st.session_state['atlas_benchmark']=requested_benchmark
    benchmark=st.session_state['atlas_benchmark']
    filter_options={'display':mode,'metric':name,'metrics':list(ATLAS_METRICS),'metric_labels':ATLAS_FILTER_LABELS,
                    'quarter':quarter,'quarters':quarters,'benchmark':benchmark,'benchmarks':choices}
    if (st.query_params.get('quarter') != quarter or st.query_params.get('metric') != name
            or st.query_params.get('benchmark') != benchmark
            or st.query_params.get('display') != mode
            or 'states' in st.query_params):
        _write_route('Atlas',quarter=quarter,metric=name,states=None,benchmark=benchmark,display=mode)
    plot,metric,reference,what,how=_atlas_slice(frame,quarter,name,benchmark=benchmark)
    def format_selection(value,field,signed=False):
        if signed and field=='provider_change_pct' and benchmark=='Remoteness mean':
            field='provider_change_gap_pp'
        return _format_value(value,field,signed)
    _,limit=ATLAS_METRICS[name]
    display=pd.DataFrame({'Service area':plot.service_area_state_label,'Snapshot':quarter,'Measure':LABELS[metric],
                          'Observed':plot[metric].map(lambda v:_format_value(v,metric)),
                          'Reference value':plot['comparison_value'].map(lambda v:_format_value(v,metric)),
                          'Difference from reference':plot['_map_score'].map(lambda v:format_selection(v,metric,True))})
    if mode=='Table' or not GEO_PATH.exists():
        st.markdown(atlas_filter_form_html(filter_options,standalone=True),unsafe_allow_html=True)
        if mode!='Table':
            info('The boundary file is unavailable. Selected observations are shown in the table.')
        st.caption('The table contains the same selected observations and reference differences as the map. Unavailable values remain labelled.')
        if metric=='top10_payment_share_pct':st.caption(_competition_period(pd.to_datetime(plot.quarter_end_date.iloc[0])) )
        st.table(display.sort_values('Service area').reset_index(drop=True))
    else:
        compact=st.session_state.get('compact_map',False)
        render_australia_svg_map(plot,GEO_PATH,metric,LABELS[metric],{'format':',.1f','score_limit':limit,'definition':'Difference from '+reference},height=760 if compact else 950,device='phone' if compact else st.query_params.get('device','monitor'),orientation=st.query_params.get('orientation','portrait' if compact else 'landscape'),show_description=False,filter_options=filter_options)
    insight_data,insight_history=_atlas_finding_evidence(frame,quarter,name,benchmark)
    _visual_notes(what,how,atlas_findings(insight_data,metric,format_selection,reference,history=insight_history),show_what=False,show_interpretation=False)
    with st.expander('Why these findings are shown'):
        st.write('The findings above are rule-based descriptions of the selected map values. They are prompts for local investigation, not classifications of community need, provider performance or service adequacy.')
        st.caption('Selection: '+LABELS[metric]+'; '+quarter+'; benchmark: '+reference+'.')
        st.caption('Interpretation guidance: '+how)
        st.markdown('[Review rules, sources and calculations](?view=Reproducibility)')
    from ndis_workspace import remoteness_notice
    remoteness_notice(frame.loc[frame.quarter.eq(quarter)],benchmark)
    if metric == 'funded_plans_per_1000':
        withheld = plot.loc[plot[metric].isna(), 'ndis_service_area'].tolist()
        if withheld:
            warning('Population-based rates are withheld for: ' + ', '.join(withheld) + '. Their geographic denominators have not passed validation.')


def _service_area_profile(frame,requested_area=None,requested_quarter=None,*,audit=None):
    services=service_rows(frame)
    options=['Australia',*sorted(services.ndis_service_area.unique())]
    if str(st.query_params.get('view','')).strip().casefold() in {'national','overview','national & remoteness trends'}:
        requested_area='Australia'
    st.session_state['profile_area']=requested_area if requested_area in options else 'Australia'
    area=st.selectbox('Service area',options,format_func=lambda value:'Australia (National)' if value=='Australia' else value,
                      key='profile_area',on_change=_profile_changed)
    history=(national_rows(frame) if area=='Australia' else services.loc[services.ndis_service_area.eq(area)]).sort_values('quarter_end_date')
    quarters=history.quarter.tolist()[::-1]
    previous_quarter=st.session_state.get('profile_quarter')
    st.session_state['profile_quarter']=(requested_quarter if requested_quarter in quarters else
                                       previous_quarter if previous_quarter in quarters else quarters[0])
    selected_quarter=st.selectbox('Profile snapshot',quarters,key='profile_quarter',on_change=_profile_changed)
    if st.query_params.get('view') != 'Service Areas' or st.query_params.get('service_area') != area or st.query_params.get('quarter') != selected_quarter:
        _write_route('Service Areas',service_area=area,quarter=selected_quarter)
    cutoff=history.loc[history.quarter.eq(selected_quarter),'quarter_end_date'].iloc[0]
    history=history.loc[history.quarter_end_date.le(cutoff)]
    current=history.iloc[-1];prior=history.iloc[-2] if len(history)>1 else None
    if area=='Australia':
        st.subheader('Australia  |  National')
        st.caption(f'Selected snapshot: {current.quarter}.')
        _overview(frame.loc[frame.quarter_end_date.le(cutoff)],audit)
        return
    st.subheader(f'{area}  |  {current.state_acronym}')
    st.caption(f'Selected snapshot: {current.quarter}. Remoteness grouping is not used for comparison pending validation.')
    if str(current.get('population_denominator_status','')).startswith('quarantined_'):
        warning('Population-based rates are withheld for this area because its geographic denominator is incomplete or ambiguous. Counts and other reported measures remain available.')
    info('Participant experience, service availability, workforce capability and quality are not measured here. No observed comparison establishes adequate support or an investable service opportunity.')
    origin_metric = str(st.query_params.get('metric',''))
    if origin_metric in LABELS:
        st.caption('Opened from Atlas: ' + LABELS[origin_metric] + '. ' + _competition_period(cutoff) if origin_metric == 'top10_payment_share_pct' else 'Opened from Atlas: ' + LABELS[origin_metric])
    signal=supply_signals(frame.loc[frame.quarter_end_date.le(cutoff)]).loc[lambda x:x['Service area'].eq(area)]
    _metric_cards(current,prior,['funded_plans_count','mean_plan_utilisation','active_provider_count_quarter'])
    _coverage_notes(history, area, ['funded_plans_per_1000','mean_plan_utilisation','mean_plan_funding','active_provider_count_quarter','service_area_payment_amount'])
    comp = competition_evidence(cutoff)
    selected_comp = comp.loc[comp.ndis_service_area.eq(area)] if not comp.empty else comp
    source_metadata = selected_comp.iloc[0].to_dict() if not selected_comp.empty else {}
    brief = generate_area_brief(frame, area, selected_quarter, signals=signal,
                               support_evidence=support_evidence(area,cutoff),source_metadata=source_metadata)
    safe_area = re.sub(r'[^a-z0-9]+','_',area.lower()).strip('_')
    st.download_button('Download area investigation brief',brief.encode('utf-8'),
                       file_name=f'{safe_area}_{current.quarter_end_date:%Y_%m_%d}_evidence_brief.html',mime='text/html',on_click='ignore')
    with st.expander('Preview investigation brief'):
        preview_html(brief,height=620,scrolling=True)
    render_chart(_signal_chart(signal,1),width='stretch')
    _visual_notes('The three screening observations for this area and snapshot.',
                  'Use the flagged dimensions to guide local questions; use the charts below to examine trend and participant/support context.',signal_findings(signal))
    with st.expander('View area screening values'):
        _signal_table(signal)
    st.caption('Provider counts cover registered providers paid by the NDIA for agency-managed participants in that quarter. They omit plan-managed and self-managed activity, can overlap between areas, and do not measure spare capacity.')
    st.caption('Area payment values are reported-item lower bounds where amounts are suppressed. National payments use aggregate totals, so payment differences include reporting coverage as well as real variation.')
    national=national_rows(frame).loc[lambda x:x.quarter_end_date.le(cutoff)]
    st.subheader('Trends against the national reference')
    for start in (0,2):
        for col,metric in zip(st.columns(2),['funded_plans_per_1000','mean_plan_utilisation','mean_plan_funding','payment_amount_per_funded_plan'][start:start+2]):
            with col:
                st.write(LABELS[metric]);render_chart(_trend(history,metric,national),width='stretch')
                interpretation=('Area payments can be lower bounds; differences also reflect reporting coverage.' if metric=='payment_amount_per_funded_plan' else 'The selected area and national reference are shown in the same unit.')
                _visual_notes(interpretation,'Check whether the area is moving with or away from the national pattern. Use local evidence to explain the divergence.',trend_findings(history,metric,_format_value,national))
    _support_view(area,current.quarter_end_date)
    st.download_button('Download service-area history',history.to_csv(index=False).encode(),file_name='ndis_area_history.csv',mime='text/csv')


def _support_view(area,end):
    st.subheader('Support mix and participant context')
    evidence=support_evidence(area,end)
    for start in range(0,len(evidence),2):
        for col,(name,table) in zip(st.columns(2),list(evidence.items())[start:start+2]):
            with col:
                st.write(name)
                if table.empty:
                    st.caption('Comparable published rows are unavailable in the retained source.')
                    continue
                group=next((name for name in ('Group','Support category','Support class') if name in table),None)
                if group is None:
                    st.dataframe(table,hide_index=True,width='stretch')
                    continue
                value=next((c for c in table if c=='Funded plans' or c.startswith('Payments (AUD') or c=='Providers'),None)
                if value:
                    render_chart(_context_chart(table,value,group),width='stretch')
                    purpose=('Use the distribution to plan accessible, age-appropriate and specialist services; it describes people with funded plans rather than unmet need.' if group=='Group' else
                             'Use the support mix to focus service-development questions. Provider classes overlap, and reported payment totals can exclude suppressed items.')
                    _visual_notes(f'Reported {value.lower()} by {group.lower()} for the selected area and snapshot.',purpose,context_findings(table,value,group))
                    missing=int(pd.to_numeric(table[value],errors='coerce').isna().sum())
                    if missing:st.caption(f'{missing} '+('group has' if missing==1 else 'groups have')+' suppressed or unavailable values and '+('is' if missing==1 else 'are')+' omitted from the bars.')
                with st.expander('View exact values and suppression details'):
                    st.dataframe(table,hide_index=True,width='stretch')
    st.caption('Support classes, disability groups and age bands overlap across separate breakdowns; do not add them together. Suppressed values remain unavailable. Payment mix describes recorded spending, not unmet demand or local provider revenue.')


def _forecast_view(frame,fingerprint):
    forecast=_cached_forecast(str(CANONICAL_DATA_PATH),fingerprint)
    if forecast.empty:info('Insufficient history for a projection.');return
    summary=forecast_summary(forecast,_latest(frame))
    st.subheader('Experimental one-quarter baseline projections')
    st.caption(f"Projected snapshot: {forecast.forecast_quarter.iloc[0]}")
    metrics=MEASURES[:-1]
    metric=st.selectbox('Projection measure',metrics,format_func=lambda x:LABELS[x])
    row=summary.loc[summary.metric.eq(metric)].iloc[0]
    st.caption(str(row.get('forecast_status','Experimental baseline.')))
    st.caption(f"Reported history: {int(row.get('local_history_points',0))} snapshots. "
               f"Independent post-selection validation origins: {int(row.get('independent_validation_origins',0))}. "
               'Model selection and historical error summaries reuse past observations; predictive reliability has not been independently established.')
    actual=national_rows(frame).sort_values('quarter_end_date').iloc[-1][metric]
    actual_card,projection_card,change_card=st.columns(3)
    actual_card.metric('Latest national actual',_format_value(actual,metric))
    projection_card.metric('Next national projection',_format_value(row.forecast,metric))
    change_card.metric('Projected change',_format_value(row.forecast-actual,metric,True))
    if pd.notna(row.get('forecast_low')):
        st.caption('Descriptive historical-error range: '+_format_value(row.forecast_low,metric)+' to '+_format_value(row.forecast_high,metric)+'. This is not a calibrated prediction interval.')
    else:st.caption('No national range: fewer than three comparable historical evaluation origins.')
    st.subheader('National history and next snapshot')
    render_chart(_projection_history(frame,forecast,metric),width='stretch')
    national_projection=forecast.loc[forecast.ndis_service_area.eq('Australia')&forecast.metric.eq(metric)].iloc[0]
    _visual_notes('The solid line shows actuals. The dashed extension and diamond show the next projection. The whisker shows the historical error range where available.',
                  'Use this as a short-term planning baseline, then stress-test service decisions against local change and uncertainty.',projection_findings(national_projection,metric,_format_value))
    areas=forecast.loc[~forecast.ndis_service_area.eq('Australia')].copy()
    states=st.multiselect('State or territory',sorted(areas.state_acronym.dropna().unique()),key='projection_states')
    table=forecast.loc[forecast.metric.eq(metric)].copy()
    if states:table=table.loc[table.state_acronym.isin(states)]
    table=table.sort_values('ndis_service_area')
    display=pd.DataFrame({'Area':table.ndis_service_area,'Actual':table.latest_actual.map(lambda v:_format_value(v,metric)),
                          'Projection':table.forecast.map(lambda v:_format_value(v,metric)),
                          'Change':table.change.map(lambda v:_format_value(v,metric,True)),'Model':table.model})
    for field,title in [('backtest_origins','Evaluation origins'),('backtest_errors','Errors observed'),('selection_basis','Selection basis')]:
        if field in table:display[title]=table[field]
    if {'forecast_low','forecast_high'}.issubset(table):
        display['Descriptive range']=table.apply(lambda r:f"{_format_value(r.forecast_low,metric)} to {_format_value(r.forecast_high,metric)}" if pd.notna(r.forecast_low) else 'Too little history',axis=1)
    st.subheader('Compare service-area projections')
    comparison=table.loc[~table.ndis_service_area.eq('Australia')]
    choices=sorted(comparison.ndis_service_area.unique())
    defaults=comparison.nlargest(8,'latest_actual').ndis_service_area.tolist()
    selected=st.multiselect('Areas to compare',choices,default=defaults,key='projection_comparison_areas')
    chosen=comparison.loc[comparison.ndis_service_area.isin(selected)]
    if chosen.empty:info('Select at least one service area to compare.')
    else:
        render_chart(_projection_comparison(chosen,metric),width='stretch')
        _visual_notes('Circles are latest actuals, diamonds are projections and grey whiskers are descriptive ranges for each selected area.',
                      'Compare direction, magnitude and historical error before considering staffing, capacity or service-development scenarios.',comparison_findings(chosen,metric,_format_value))
    st.caption('Circles are latest actuals; diamonds are projections. Grey whiskers show descriptive ranges, not calibrated prediction intervals. The default selection contains the eight largest current values within the state filter.')
    with st.expander('Exact values, model selection and historical evaluation'):
        st.write('Simple candidate models are evaluated again when the database changes. Sparse histories use persistence. Ranges describe historical errors for each geography and can be exceeded by future changes. National and service-area projections use separate series and are not constrained to reconcile. Payment projections describe a preceding-12-month snapshot.')
        st.dataframe(display,hide_index=True,width='stretch')
    st.download_button('Download projections and evaluation evidence',forecast.to_csv(index=False).encode(),file_name='ndis_baseline_projections.csv',mime='text/csv')


def _reconciliation(frame):
    records=[]
    for quarter,group in frame.groupby('quarter',sort=False):
        n=national_rows(group);s=service_rows(group)
        if len(n)!=1:continue
        for metric in ['funded_plans_count','population_2025_erp','service_area_payment_amount']:
            total=s[metric].sum(min_count=1);national=n.iloc[0][metric]
            records.append({'Snapshot':quarter,'Measure':metric,'National':national,'Allocated areas':total,'National minus areas':national-total})
    return pd.DataFrame(records)


def _data_method(frame,audit):

    st.subheader('Data coverage and checks')
    st.write(f'{audit.row_count:,} rows  |  {audit.quarter_count} snapshots  |  {audit.latest_service_area_rows} current service areas '
             f'({audit.service_area_count} area labels across history)  |  latest {audit.latest_quarter}')
    st.caption('Automated checks cover required fields, unique area-snapshot keys, latest-area coverage, non-negative counts, valid denominators and derived ratios. These checks do not certify local supply adequacy or source accuracy.')
    for message in audit.warnings:
        warning(message)
    st.subheader('History and geographic coverage')
    _coverage_notes(frame,'Australia', ['funded_plans_count','mean_plan_funding','mean_plan_utilisation',
                                      'active_provider_count_quarter','service_area_payment_amount'])
    geography_columns=[c for c in ['ndis_service_area','population_2025_erp','population_denominator_status',
                                  'population_match_coverage','population_audit_note'] if c in frame]
    with st.expander('Population matching audit by service area'):
        st.dataframe(service_rows(frame).sort_values('quarter_end_date').drop_duplicates('ndis_service_area',keep='last')[geography_columns],hide_index=True,width='stretch')
    st.subheader('National and allocated-area reconciliation')
    st.caption('Differences are retained and disclosed. Unallocated records, suppressed data, rounding or aggregation differences can affect the comparison. The cause of each residual has not been established. Provider counts overlap and are not summed.')
    reconciliation=_reconciliation(frame)
    reconciliation['Allocated share (%)']=reconciliation['Allocated areas']/reconciliation['National'].where(reconciliation['National'].gt(0))*100
    reconciliation['Snapshot date']=reconciliation.Snapshot.map(frame.drop_duplicates('quarter').set_index('quarter').quarter_end_date)
    labels = {'funded_plans_count':'Funded plans','service_area_payment_amount':'Payments (12 months)','population_2025_erp':'2025 population'}
    reconciliation['Measure label']=reconciliation.Measure.map(labels)
    measures = list(labels.values())
    legend = alt.Legend(orient='top', columns=1, labelLimit=190)
    coverage=alt.Chart(reconciliation).encode(
        x=alt.X('Snapshot date:T',title='Snapshot',axis=alt.Axis(format='%b %Y',labelAngle=-25)),
        y=alt.Y('Allocated share (%):Q',title='Share allocated to areas (%)',scale=alt.Scale(zero=False)),
        color=alt.Color('Measure label:N',title=None,legend=legend,
                        scale=alt.Scale(domain=measures,range=MEASURE_COLORS[:len(measures)])),
        tooltip=['Snapshot:N','Measure label:N',alt.Tooltip('Allocated share (%):Q',format='.2f')])
    points=coverage.mark_point(filled=True, size=65).encode(
        shape=alt.Shape('Measure label:N', title=None, legend=legend,
                        scale=alt.Scale(domain=measures, range=MEASURE_SHAPES[:len(measures)])))
    reference=alt.Chart(pd.DataFrame({'Reference':[100]})).mark_rule(strokeDash=[4,4],color='#657984').encode(y='Reference:Q')
    render_chart((coverage.mark_line()+reference+points).properties(height=400),width='stretch')
    _visual_notes('The share of each national total allocated to service areas, with a dashed 100% reference.',
                  'Check completeness before citing area totals. Residuals can reflect allocation, suppression and aggregation differences; do not silently treat them as zero.',reconciliation_findings(reconciliation))
    with st.expander('View reconciliation values'):
        st.dataframe(reconciliation.drop(columns=['Snapshot date','Measure label']),hide_index=True,width='stretch',column_config={c:st.column_config.NumberColumn(format='%,.0f') for c in ['National','Allocated areas','National minus areas']})
    st.subheader('Sources and provenance')
    st.markdown('''- [NDIA participant numbers, budgets and utilisation](https://dataresearch.ndis.gov.au/datasets/participant-datasets)
- [NDIA active providers and market concentration](https://dataresearch.ndis.gov.au/datasets/provider-datasets)
- [NDIA payments and data rules](https://dataresearch.ndis.gov.au/datasets/payments-datasets)
- [ABS regional population](https://www.abs.gov.au/statistics/people/population/regional-population)''')
    provenance=frame[['quarter','source_status','source_release_date']].drop_duplicates().rename(columns={'source_release_date':'Publication date (where verified)'})
    with st.expander('View source coverage by snapshot'):
        st.dataframe(provenance,hide_index=True,width='stretch')
    st.caption('Quarter end is the data reference date, not publication date. Earlier history inherited from the curated master has weaker lineage than quarters rebuilt from retained official files. Denominator: fixed 2025 ERP, allocated through an approximate LGA crosswalk; historical rate changes therefore reflect plan counts rather than population change.')
    st.subheader('Definitions and appropriate use')
    st.markdown('''- **Plans per 1,000:** funded plans / fixed 2025 resident population * 1,000. It is not the proportion of eligible people receiving supports.
- **Utilisation:** reported share of available funding used. Case mix, timing, participant circumstances and supply can affect it.
- **Payments:** recorded amounts over the preceding 12 months; consecutive snapshots overlap. Dollars are nominal. Payments per current plan divide that flow by the snapshot count, not a matched participant cohort.
- **All-support provider presence:** registered providers paid by the NDIA for agency-managed participants in the quarter. Counts omit plan-managed and self-managed activity and are not FTE, available capacity or unique providers across areas. All-plan/provider ratios have mixed scope; benchmark comparisons do not establish available capacity.
- **Competition:** top-ten payment share describes concentration. It does not establish contestability, quality or local service availability.
- **Remoteness:** current peer comparisons use validated population-dominant Census 2021 classifications, with mixed-area composition retained in Data. The earlier inherited mapping remains quarantined; land area and LGA counts do not represent population exposure.
- **Use:** identify areas and support groups for local investigation, commissioning questions and advocacy. Combine signals with participant knowledge, quality and workforce evidence before decisions. No composite adequacy rating is calculated.''')
    with st.expander('Data-quality flags and technical update details'):
        quality=frame.groupby(['quarter','data_quality_flag'],dropna=False).size().reset_index(name='Rows')
        st.dataframe(quality,hide_index=True,width='stretch')
        st.code('python -m src.update_ndis_master')
        st.caption(f'Data fingerprint: {audit.fingerprint}. Canonical file and model evaluation caches invalidate when the file content changes.')
    st.subheader('Accessibility and feedback')
    st.write('The atlas provides a table alternative, keyboard-accessible area selection, labelled indicators and a compact map. Full independent accessibility testing and participant usability testing remain outstanding.')
    warning('The current issue link is public. Do not include participant names, personal circumstances, health information or other identifying details.')
    st.markdown('[Report a data or accessibility issue](https://github.com/jamespmck/NDIS-Saturation-Atlas/issues)')
    st.download_button('Download current database',frame.to_csv(index=False).encode(),file_name=CANONICAL_DATA_PATH.name,mime='text/csv')


def main():
    st.set_page_config(page_title=APP_TITLE,layout='wide',initial_sidebar_state='collapsed')
    _page_css()
    try:
        fingerprint=file_fingerprint(CANONICAL_DATA_PATH)
        frame,audit=_cached_load(str(CANONICAL_DATA_PATH),fingerprint)
    except (FileNotFoundError,ValueError) as exc:
        error(str(exc));st.stop()
    render_workspace(frame,audit,fingerprint,atlas_renderer=_atlas,reproduction_renderer=_data_method)


if __name__=='__main__':main()
