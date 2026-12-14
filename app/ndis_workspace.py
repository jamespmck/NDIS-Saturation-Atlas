"""The public atlas views, with explicit service-level evidence coverage."""
from __future__ import annotations

import json
import base64
import re
from urllib.parse import urlencode
from html import escape
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
from ndis_palette import INK, render_chart, info, warning, error, success

from ndis_data import file_fingerprint
from ndis_projection import _project_core, project_panel
from ndis_reproducibility import render_code_and_maths
from ndis_explorer import (METRICS,UNITS,BENCHMARKS,TREND_BENCHMARKS,prepare_panel,normalised_history,trend_chart,actual_history_chart,
                           ranking_data,ranking_chart,saturation_data,saturation_chart,validated_remoteness,
                           SATURATION_BENCHMARKS,COMBINED_PATTERN,OTHER_PATTERN,INCOMPLETE_PATTERN)

ROOT=Path(__file__).resolve().parents[1]
PANEL_PATH=ROOT/'data/published/master_ndis_service_area_support_quarter.csv'
NAV_ITEMS=['Atlas','Service Area Trends','Service Area Ranking','Saturation','Documentation','Reproducibility','Data']
NAV_LABELS={'Saturation':'Market patterns'}
COMPACT_LABELS=['Atlas','Trends','Ranking','Patterns','Guide','Methods','Data']
ALIASES={'service areas':'Service Area Trends','service area':'Service Area Trends',
         'national':'Service Area Trends','overview':'Service Area Trends','national & remoteness trends':'Service Area Trends',
         'projections':'Service Area Trends','supply signals':'Saturation','market patterns':'Saturation',
         'data & method':'Reproducibility'}
BENCH_ALIASES={'the other-area median':'Other-area median','the national reference':'National mean',
               'national mean':'National mean','historical baseline':'Historical baseline','other-area median':'Other-area median',
               'remoteness mean':'Remoteness mean','the remoteness mean':'Remoteness mean'}
FIELDS={
    'Atlas':{'quarter','metric','benchmark','display'},
    'Service Area Trends':{'service_area','support_type','benchmark','quarter','horizon','show_forecast','trend_mode','measures'},
    'Service Area Ranking':{'support_type','quarter','metric','benchmark','service_area','states','extent'},
    'Saturation':{'support_type','quarter','benchmark','margin','service_area'},
    'Documentation':set(),
    'Reproducibility':set(),
    'Data':{'support_type','quarter','service_area'},
}
CONTROLS={
    'Service Area Trends':{'service_area':'trend_area','support_type':'trend_support','benchmark':'trend_benchmark','quarter':'trend_quarter','horizon':'trend_horizon','show_forecast':'trend_show_forecast','trend_mode':'trend_mode','measures':'trend_measures'},
    'Service Area Ranking':{'support_type':'ranking_support','quarter':'ranking_quarter','metric':'ranking_metric','benchmark':'ranking_benchmark','service_area':'ranking_area','states':'ranking_states','extent':'ranking_extent'},
    'Saturation':{'support_type':'saturation_support','quarter':'saturation_quarter','benchmark':'saturation_benchmark','margin':'saturation_margin','service_area':'saturation_area'},
    'Data':{'support_type':'data_support','quarter':'data_quarter','service_area':'data_area'},
}
SHARED_FIELDS={'service_area','support_type','quarter','benchmark','horizon','states'}


def canonical_view(value):
    text=str(value).strip().casefold()
    return {item.casefold():item for item in NAV_ITEMS}.get(text,ALIASES.get(text,'Atlas'))


def write_route(view,**values):
    view=canonical_view(view)
    params={key:value for key,value in dict(st.query_params).items() if key not in set().union(*FIELDS.values()) or key in SHARED_FIELDS}
    for key in FIELDS[view]:
        if key in st.query_params:params[key]=st.query_params[key]
    params['view']=view
    for key,value in values.items():
        if key=='measures' and value==[]:params[key]=''
        elif value is None or value=='' or value==[]:params.pop(key,None)
        elif key in FIELDS[view] or key in SHARED_FIELDS:params[key]=','.join(map(str,value)) if isinstance(value,(list,tuple)) else value
    st.query_params.from_dict(params)
    st.session_state['_loaded_app_route']=tuple(sorted((key,str(value)) for key,value in st.query_params.items()))


def _changed(view):
    if view=='Service Area Trends':
        st.session_state.pop('trend_values_page',None)
    write_route(view,**{field:st.session_state.get(key) for field,key in CONTROLS[view].items()})


def _nav_changed():
    view=st.session_state['app_navigation']
    previous=canonical_view(st.query_params.get('view','Atlas'))
    contexts=st.session_state.setdefault('_view_contexts',{})
    contexts[previous]=dict(st.query_params)
    values={key:value for key,value in contexts.get(view,{}).items() if key in FIELDS[view]}
    values.update({key:st.query_params[key] for key in SHARED_FIELDS if key in st.query_params})
    if view=='Service Area Trends':
        if values.get('service_area') in {None,'All areas'}:
            values['service_area']='Australia'
            if view not in contexts:values['benchmark']='National mean'
        if values.get('benchmark') not in TREND_BENCHMARKS:values['benchmark']='National mean'
    elif view=='Saturation' and values.get('benchmark') not in SATURATION_BENCHMARKS:
        values['benchmark']='National mean'
    write_route(view,**values)


def _brand():
    return ('<span class="gm-brand"><span class="gm-mark" aria-hidden="true">'
            '<i></i><i></i><i></i></span>Good Measure</span>')


def _navigation_tabs(active_view: str) -> None:
    """Real page links carry a bounded, filter-only history across full reloads."""
    tabs = []
    for item,short in zip(NAV_ITEMS,COMPACT_LABELS):
        active_class = ' atlas-nav-tab--active' if item == active_view else ''
        current = ' aria-current="page"' if item == active_view else ''
        label = escape(NAV_LABELS.get(item,item))
        tabs.append(
            f'<a href="{escape(_view_url(item),quote=True)}" target="_self" class="atlas-nav-tab{active_class}"{current} aria-label="{label}">'
            f'<span class="nav-full">{label}</span><span class="nav-short">{short}</span></a>'
        )
    home = escape(_view_url('Atlas'), quote=True)
    st.markdown(
        f'<div class="gm-bar" id="atlas-top"><a class="gm-home" href="{home}" target="_self" '
        f'aria-label="Good Measure, Atlas home">{_brand()}</a>'
        f'<nav class="atlas-nav-tabs" aria-label="Atlas views">{"".join(tabs)}</nav></div>'
        '<div class="gm-intro"><h1>NDIS Plans and Provider Atlas</h1></div>',
        unsafe_allow_html=True,
    )


def _view_url(view, **overrides):
    try:
        raw=str(st.query_params.get('_contexts',''))
        contexts=json.loads(base64.urlsafe_b64decode(raw.encode()).decode()) if raw and len(raw)<20000 else {}
        if not isinstance(contexts,dict):contexts={}
    except (ValueError,UnicodeError,RecursionError):contexts={}
    # Whitelist both routes and fields: the URL stores selections, never data.
    contexts={name:{k:v for k,v in values.items() if k in FIELDS[name] and isinstance(v,(str,int,float,bool))}
              for name,values in contexts.items() if name in FIELDS and isinstance(values,dict)}
    current=canonical_view(st.query_params.get('view','Atlas'))
    contexts[current]={field:str(st.query_params[field]) for field in FIELDS[current] if field in st.query_params}
    values={field:st.query_params[field] for field in SHARED_FIELDS if field in FIELDS[view] and field in st.query_params}
    values.update(contexts.get(view,{}))
    values.update(overrides)
    params={key:st.query_params[key] for key in ('app_embed','device','orientation',*SHARED_FIELDS) if key in st.query_params}
    params.update(values)
    params.update(view=view,_contexts=base64.urlsafe_b64encode(json.dumps(contexts,separators=(',',':')).encode()).decode())
    return '?'+urlencode(params)+'#atlas-main'


def _reset_filters(view):
    if view=='Service Area Trends':
        st.session_state.pop('trend_values_page',None)
    params={key:value for key,value in st.query_params.items() if key not in FIELDS[view]}
    st.query_params.from_dict(params)


def _canvas(view):
    with st.container(key='analysis_canvas'):
        rail,plot=st.columns([1,4],gap='medium')
    with rail:
        with st.expander('Filters',expanded=True):
            controls=st.container(key='analysis_filters')
            st.button('Reset filters',key='reset_'+view,on_click=_reset_filters,args=(view,))
    return controls,plot


def _export(data,label,stem,view,**selection):
    if data.empty:return
    output=data.copy()
    for field,value in selection.items():
        output['selection_'+field]=value
    slug=re.sub(r'[^a-zA-Z0-9]+','_', '_'.join(str(v) for v in selection.values())).strip('_')[:140]
    st.download_button(label,output.to_csv(index=False).encode(),file_name=f'{stem}_{slug}.csv',mime='text/csv',on_click='ignore',key='export_'+view+'_'+stem)


def _area_action(area,support,quarter,benchmark):
    if area in {'All areas','Australia'}:return
    st.markdown(f'<a target="_self" href="{escape(_view_url("Service Area Trends",service_area=area,support_type=support,quarter=quarter,benchmark=benchmark),quote=True)}">View {escape(area)} trends →</a>',unsafe_allow_html=True)


def _community_brief(service,area,support,quarter,benchmark,measures,*,visible=True):
    from ndis_community import community_brief
    from ndis_reference_views import _slug

    with st.expander('Community and advocacy brief'):
        if area in {'Australia','All areas'} or not visible:
            st.write('Choose a local service area in Filters to prepare a printable meeting note or submission.' if area=='Australia'
                     else 'Pin an area included in the displayed ranking to prepare a printable meeting note or submission.')
            return
        if not measures:
            st.write('Select at least one measure in Filters to prepare a brief.')
            return
        try:
            text,document=community_brief(service,area,support,quarter,benchmark,measures)
        except ValueError as exc:
            warning(f'Brief unavailable. {exc}')
            return
        name=_slug(f'{area}-{support}-{quarter}-{benchmark}-brief')
        st.caption('Copy the text or download it for a meeting or submission. The brief uses the selected snapshot and excludes estimates.')
        with st.container(horizontal=True):
            st.download_button('Printable brief (HTML)',document.encode('utf-8'),file_name=name+'.html',
                               mime='text/html',on_click='ignore',key='community_html')
            st.download_button('Plain text (TXT)',text.encode('utf-8'),file_name=name+'.txt',
                               mime='text/plain',on_click='ignore',key='community_text')
        with st.container(key='community_copy'):
            st.code(text,language=None,wrap_lines=True,height=340)
        url=_view_url('Data',service_area=area,support_type=support,quarter=quarter)
        st.markdown(f'<a href="{escape(url,quote=True)}" target="_self">Check the source record in Data →</a>',unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def _load_panel(path,fingerprint):
    del fingerprint
    frame=pd.read_csv(path,low_memory=False)
    required={'quarter','quarter_end_date','ndis_service_area','support_type',*METRICS}
    missing=required-set(frame)
    if missing:raise ValueError('Service panel is missing '+', '.join(sorted(missing)))
    if frame.duplicated(['quarter','ndis_service_area','support_type']).any():raise ValueError('Duplicate service-area/type/snapshot keys in service panel.')
    return prepare_panel(frame)


# Keep repeated changes of pin, visible measures and states responsive. Pass
# only the selected service's rows so the cache keys include every observation.
_trend_history=st.cache_data(show_spinner=False,max_entries=32)(normalised_history)
_ranked_snapshot=st.cache_data(show_spinner=False,max_entries=32)(ranking_data)
_market_snapshot=st.cache_data(show_spinner=False,max_entries=32)(saturation_data)


@st.cache_data(show_spinner='Fitting and checking quarterly projection models…')
def _project(path,fingerprint,support,horizon,as_of,model_version):
    del model_version
    return project_panel(_load_panel(path,fingerprint),support_type=support,horizon=horizon,as_of=as_of)


@st.cache_data(show_spinner='Fitting quarterly estimates…',max_entries=12)
def _estimate(path,fingerprint,support,horizon,as_of,model_version):
    # project_panel runs this same fit before refitting at every past origin.
    # Keep the held-out checks with the plot and load the extra refits on demand.
    del model_version
    return _project_core(_load_panel(path,fingerprint),support_type=support,horizon=horizon,as_of=as_of)


def _choice(label,options,key,field,view,default=None,format_func=None):
    options=list(options)
    selected=str(st.query_params.get(field,''))
    if field=='benchmark':selected=BENCH_ALIASES.get(selected.casefold(),selected)
    if selected not in options:
        fallback=default if default in options else options[0]
        if selected and field=='benchmark':
            st.caption(f'This benchmark is unavailable here. Showing {fallback}.')
        elif field=='service_area' and selected not in {'','Australia','All areas'}:
            st.caption(f'The requested area is unavailable for this snapshot. Showing {fallback}.')
        selected=fallback
    st.session_state[key]=selected
    args={'key':key,'on_change':_changed,'args':(view,)}
    if format_func is not None:args['format_func']=format_func
    return st.selectbox(label,options,**args)


def _sync(view):
    values={field:st.session_state.get(key) for field,key in CONTROLS[view].items()}
    def normal(value):
        return ','.join(map(str,value)) if isinstance(value,(list,tuple)) else '' if value is None else str(value)
    if any(normal(st.query_params.get(key,''))!=normal(value) for key,value in values.items()):write_route(view,**values)


def _types(panel):
    available=sorted(set(panel.support_type.dropna())-{'All supports'})
    return ['All supports',*available]


def _service_label(panel,name):
    return name


def _coverage_notice(panel,support,quarter=None,area=None):
    group=panel.loc[panel.support_type.eq(support)]
    if quarter is not None:group=group.loc[group.quarter.eq(quarter)]
    if area is not None:group=group.loc[group.ndis_service_area.eq(area)]
    count=sum(group[metric].notna().any() for metric in METRICS)
    if count<4:
        info(f'{support}: {count} of 4 comparison measures available for this selection. Available item-payment evidence is shown separately; missing plan, funding, utilisation or provider measures remain blank.')


def _benchmark_notice(benchmark):
    if benchmark=='National mean':
        st.caption('Provider presence is compared with the mean of comparable service-area provider rates. The unique Australia provider count is retained as a separate national statistic; providers are not summed across areas.')


def _documentation():
    from ndis_reference_views import documentation
    documentation(_view_url)


def remoteness_notice(panel,benchmark,area=None):
    if benchmark!='Remoteness mean':return
    groups=validated_remoteness(panel)
    if area=='Australia':
        info('Remoteness mean compares service areas within the same remoteness class. Select an individual service area for this benchmark.')
    elif groups.empty:
        warning('Remoteness mean is unavailable because the loaded service-area remoteness classifications have not been validated. No remoteness peer benchmark is calculated from the quarantined mapping.')
    elif area is not None and area not in groups:
        warning('The selected service area has no validated remoteness classification, so its remoteness benchmark is unavailable.')
    else:
        st.caption('Remoteness mean is the arithmetic mean of available same-quarter values in the same population-dominant Census 2021 remoteness class, including the selected area. At least one other comparable area is required. Australia and incompatible measurement bases are excluded. Future references use projected peer values.')
        if area is not None:
            row=panel.loc[panel.ndis_service_area.eq(area)].sort_values('quarter_end_date').iloc[-1]
            share=row.get('remoteness_dominant_population_share',float('nan'))
            if pd.notna(share):
                st.caption(f"{area}: {groups[area]}; {share:.1%} of Census 2021 residents. This describes the mapped whole-LGA service area; mixed-area composition is retained in Data.")


def _quarters(panel,support):
    return panel.loc[panel.support_type.eq(support)].sort_values('quarter_end_date').quarter.drop_duplicates().tolist()[::-1]


def _support_context(panel,support,area=None):
    if support=='All supports':
        st.caption('All-support mean plan funding is annualised. Provider counts cover registered providers paid by the NDIA for agency-managed participants in the quarter. The funded-plan denominator includes all management types; this ratio describes recorded presence, not available capacity.')
        return
    selected=panel.loc[panel.support_type.eq(support)]
    if area is not None:selected=selected.loc[selected.ndis_service_area.eq(area)]
    available=[label for metric,label in METRICS.items() if selected[metric].notna().any()]
    missing=[label for metric,label in METRICS.items() if not selected[metric].notna().any()]
    if missing:info('Service-specific measures unavailable in the loaded sources: '+ '; '.join(missing)+'. Broader area or support-class values are not substituted.')
    if available:st.caption('Reported service-specific history: '+ '; '.join(available)+'.')
    if 'source_reconciliation_status' in selected:
        flagged=selected.loc[selected.source_reconciliation_status.eq('mismatch')]
        if len(flagged):
            warning(f"Source reconciliation warning: {len(flagged)} Barkly support coordination observations report utilisation that cannot be reconstructed from the exported payment and commitment totals. Published utilisation is retained; source values and discrepancy notes remain in Data.")
    if 'mean_plan_funding_basis' in selected and selected.mean_plan_funding_basis.fillna('').str.contains('six_month|six-month|6m',case=False).any():
        st.caption('This service extract uses mean committed funding over a six-month exposure period, not annualised funding. Its provider count also covers a six-month exposure and broader payment-management scope. Compare within this service and source basis; do not compare its raw values with all-support quarterly/annualised values.')
    st.caption('Payment-item participant counts are not unique across items and are not treated as funded-plan counts. Service definitions and reference periods are recorded in Reproducibility and Data.')


def _projection_notes(diagnostics):
    if diagnostics.empty:return
    if {'model_fitted','beats_persistence_in_evaluation','metric'}.issubset(diagnostics):
        fitted=diagnostics.loc[diagnostics.model_fitted.fillna(False)]
        selected=diagnostics.get('selection_model',pd.Series('Persistence fallback',index=diagnostics.index))
        chosen_persistence=int(selected.eq('Persistence').sum())
        fallback=int(selected.eq('Persistence fallback').sum())
        if chosen_persistence:
            st.caption(f'Carry-forward was selected for {chosen_persistence} primitive series using earlier chronological validation. Ridge is used only when it beats that candidate in those folds.')
        if fitted.empty and not chosen_persistence:
            warning('No learned model can be fitted for this service from the loaded history. Any available future values carry forward the last observation; they are not machine-learned projections.')
        elif len(fitted):
            st.caption(f'Ridge selected for {len(fitted)} of the 4 primitive series. Ratios use the selected primitive methods; unavailable series remain unavailable.')
        if fallback and chosen_persistence:st.caption(f'{fallback} further series have insufficient model-selection history and use labelled fallback where an observation exists.')
        worse=fitted.loc[fitted.beats_persistence_in_evaluation.eq(False),'metric'].tolist()
        labels={'funded_plans_count':'funded-plan counts','mean_plan_funding':'mean funding',
                'mean_plan_utilisation':'utilisation','active_provider_count_quarter':'provider counts'}
        if worse:warning('In the held-out quarter, fitted models for '+', '.join(labels.get(metric,metric) for metric in worse)+' did not outperform carrying forward the last observed value. Treat future lines as exploratory estimates.')
    st.caption('Forecasts are exploratory. Short-horizon level/rate checks do not establish accuracy of future benchmark gaps. Longer recursive paths have no calibrated prediction interval.')
    with st.expander('Projection evidence and model checks'):
        st.dataframe(diagnostics,hide_index=True,width='stretch')
        st.write('Full-history Ridge time trends, pooled Ridge lag regression and carry-forward compete in earlier chronological folds. The time-trend candidate fits every verified observation in the current measurement regime; lag regression learns from every eligible historical window. The latest quarter stays untouched during selection, then evaluates the selected policy. Production models are refitted through the selected actuals cutoff. Unverified inherited observations remain excluded.')
        if 'horizon_evaluation_json' in diagnostics:
            records=[]
            for value in diagnostics.horizon_evaluation_json.dropna():records.extend(json.loads(value))
            if records:
                evidence=pd.DataFrame(records).drop_duplicates(['metric','horizon_quarters'])
                st.dataframe(evidence,hide_index=True,width='stretch')
                st.caption('Backtests report the actual origins and observations available at each horizon. Empty horizons have no eligible verified evidence; these are not confidence intervals or validation of benchmark-gap forecasts.')


def _payment_context(panel,support,area=None,quarter=None,expanded=False):
    if support=='All supports' or 'reported_item_payments' not in panel:return
    data=panel.loc[panel.support_type.eq(support)].copy()
    if area is not None:data=data.loc[data.ndis_service_area.eq(area)]
    if quarter is not None:data=data.loc[data.quarter.eq(quarter)&data.ndis_service_area.ne('Australia')]
    if data.reported_item_payments.notna().sum()==0:return
    with st.expander('Available service-type payment evidence',expanded=expanded):
        st.caption('Reported payments cover the preceding 12 months, with overlapping windows. Suppressed item amounts are excluded, so sums may be lower bounds. These amounts are spending, not plan budgets or unmet demand.')
        if quarter is None:
            chart=alt.Chart(data).mark_line(point=True,color=INK).encode(
                x=alt.X('quarter_end_date:T',title='Snapshot'),y=alt.Y('reported_item_payments:Q',title='Reported 12-month payments (AUD)'),
                tooltip=['quarter:N',alt.Tooltip('reported_item_payments:Q',format=',.0f')]).properties(height=400)
        else:
            chart=alt.Chart(data).mark_bar(color=INK,size=16).encode(
                x=alt.X('reported_item_payments:Q',title='Payments (AUD)',axis=alt.Axis(format='~s',labelOverlap='greedy')),
                y=alt.Y('ndis_service_area:N',sort='-x',title=None,axis=alt.Axis(labelLimit=alt.ExprRef(expr='containerSize()[0] < 480 ? 86 : 230'))),tooltip=['ndis_service_area:N',alt.Tooltip('reported_item_payments:Q',format=',.0f')]).properties(height=max(50,len(data)*21))
        if quarter is not None and len(data)>24:
            with st.container(height=570,border=False,key='payment_scroll'):
                render_chart(chart,width='stretch')
        else:
            render_chart(chart,width='stretch')
        columns=[c for c in ['quarter','ndis_service_area','reported_item_payments','suppressed_item_count','item_participant_count_sum_not_unique'] if c in data]
        st.dataframe(data[columns],hide_index=True,width='stretch')


def _trend_values(data):
    columns=[c for c in ['quarter','Measure','kind','value','unit','benchmark_value','benchmark_gap_pct','benchmark_peer_count','source_period_end_date','funding_reference_months','provider_reference_months','basis','evidence_status'] if c in data]
    table=data[columns].rename(columns={'quarter':'Quarter','value':'Observed / estimated value','unit':'Unit','benchmark_value':'Reference value','benchmark_gap_pct':'Difference (%)','benchmark_peer_count':'Reference areas','basis':'Source basis','kind':'Type','evidence_status':'Evidence'})
    pages=max(1,int(np.ceil(len(table)/40)))
    st.session_state['trend_values_page']=min(pages,max(1,int(st.session_state.get('trend_values_page',1))))
    page=st.number_input('Values page',min_value=1,max_value=pages,key='trend_values_page')
    st.caption(f'{len(table)} rows · page {page} of {pages}')
    from ndis_reference_views import _display
    st.table(_display(table.iloc[(page-1)*40:page*40]))


def _national_actuals(actual,support):
    national=actual.loc[actual.support_type.eq(support)&actual.ndis_service_area.eq('Australia')].sort_values('quarter_end_date')
    if national.empty:return
    current=national.iloc[-1];previous=national.iloc[-2] if len(national)>1 else None
    columns=st.columns(4)
    for column,(metric,label) in zip(columns,METRICS.items()):
        value=current[metric]
        shown='Unavailable' if pd.isna(value) else f'{value:,.1f}' if metric!='mean_plan_funding' else f'${value:,.0f}'
        if metric=='mean_plan_utilisation' and pd.notna(value):shown+=' %'
        delta=None
        if previous is not None and pd.notna(value) and pd.notna(previous[metric]) and previous[metric]>0:
            delta=f'{100*(value/previous[metric]-1):+.1f}% from previous quarter'
        column.metric(label,shown,delta,delta_color='off')
    with st.expander('National actual values by quarter'):
        st.dataframe(national[['quarter',*METRICS]].rename(columns=METRICS),hide_index=True,width='stretch')


def _trends(panel,panel_hash):
    view='Service Area Trends'
    st.subheader(view)
    controls,plot=_canvas(view)
    with controls:
        area_slot=st.empty()
        support=_choice('Service type',_types(panel),'trend_support','support_type',view,'All supports')
        quarter=_choice('Actuals through',_quarters(panel,support),'trend_quarter','quarter',view)
        snapshot=panel.loc[panel.support_type.eq(support)&panel.quarter.eq(quarter)]
        areas=sorted(snapshot.ndis_service_area.unique(),key=lambda name:(name!='Australia',name))
        with area_slot.container():
            area=_choice('Service area',areas,'trend_area','service_area',view,'Australia',lambda name:'Australia (National)' if name=='Australia' else name)
        mode=_choice('Chart',['Actual values','Benchmark comparison'],'trend_mode','trend_mode',view,'Actual values' if area=='Australia' else 'Benchmark comparison')
        national_comparison=area=='Australia' and mode=='Benchmark comparison'
        choices=['Historical baseline','Other-area median'] if national_comparison else TREND_BENCHMARKS
        benchmark=_choice('Benchmark',choices,'trend_benchmark','benchmark',view,'Historical baseline' if national_comparison else 'National mean')
        if national_comparison and benchmark=='Other-area median':
            st.caption('The national provider rate cannot be compared with local provider rates.')
        requested_measures=str(st.query_params.get('measures',','.join(METRICS))).split(',')
        st.session_state['trend_measures']=list(dict.fromkeys(m for m in requested_measures if m in METRICS))
        short_labels={'funded_plans_per_1000':'Plan rate','mean_plan_funding':'Mean funding',
                      'mean_plan_utilisation':'Utilisation','providers_per_1000_plans':'Provider rate'}
        measures=st.multiselect('Measures',list(METRICS),format_func=short_labels.get,key='trend_measures',on_change=_changed,args=(view,))
        requested=str(st.query_params.get('show_forecast','')).strip().casefold()
        st.session_state['trend_show_forecast']=mode!='Actual values' and requested in {'1','true','yes','on'}
        show_forecast=st.checkbox('Show exploratory estimates',key='trend_show_forecast',on_change=_changed,args=(view,),disabled=mode=='Actual values')
        try:horizon=int(st.query_params.get('horizon',4))
        except ValueError:horizon=4
        st.session_state['trend_horizon']=min(8,max(1,horizon))
        if show_forecast and mode!='Actual values':
            horizon=st.select_slider('Future quarters',options=list(range(1,9)),key='trend_horizon',on_change=_changed,args=(view,))
        else:
            horizon=st.session_state['trend_horizon']
    _sync(view)
    cutoff=panel.loc[panel.quarter.eq(quarter),'quarter_end_date'].iloc[0]
    actual=panel.loc[panel.quarter_end_date.le(cutoff)&panel.support_type.eq(support)]
    if show_forecast and mode!='Actual values':
        try:
            model_inputs=(str(PANEL_PATH),panel_hash,support,horizon,str(cutoff.date()),file_fingerprint(ROOT/'app/ndis_projection.py'))
            predictions,diagnostics=_estimate(*model_inputs)
        except (ImportError, OSError) as exc:
            predictions,diagnostics=None,pd.DataFrame()
            with plot:warning('Estimates are unavailable. Observed history remains available.')
            with st.expander('Model diagnostic details'):st.code(str(exc))
    else:
        predictions,diagnostics=None,pd.DataFrame()
    data=_trend_history(actual,predictions,area,support,benchmark)
    keys=['quarter','ndis_service_area','support_type']
    source_fields=[c for c in actual if c not in data and (c.startswith('source_') or c.endswith(('_source','_availability','_reference_months')) or c=='provider_management_scope')]
    data=data.merge(actual[keys+source_fields],on=keys,how='left',validate='many_to_one')
    available=data.loc[data.kind.eq('Actual')&data.value.notna()]
    current=data.loc[data.quarter.eq(quarter)&data.kind.eq('Actual')]
    count=current.loc[current.value.notna(),'metric'].nunique()
    comparable=current.loc[current['index'].notna(),'metric'].nunique()
    with controls:
        st.caption(f'{area} · {quarter}: {count}/4 recorded; {comparable}/4 comparable.')
        if len(available):st.caption(f'Last observation: {available.quarter_end_date.max():%b %Y}.')
        selected=actual.loc[actual.support_type.eq(support)&actual.ndis_service_area.eq(area)]
        if 'mean_plan_funding_basis' in selected and selected.mean_plan_funding_basis.fillna('').str.contains('six_month|six-month|6m',case=False).any():
            st.caption('Funding and provider source: six-month exposure.')
        elif support=='All supports':st.caption('Funding: annualised. Provider presence: quarterly agency-managed payments.')
    shown=data.loc[data.metric.isin(measures)]
    plotted=shown.loc[shown['value' if mode=='Actual values' else 'index'].notna()]
    valid=not plotted.empty
    with plot:
        description=benchmark if mode=='Benchmark comparison' else mode
        scope=f'{area} · {support} · {description} · {quarter}'
        last_observed=plotted.loc[plotted.kind.eq('Actual'),'quarter_end_date'].max()
        if pd.notna(last_observed) and last_observed<cutoff:
            scope+=f' · Last plotted observation {last_observed:%b %Y}'
        last_estimate=plotted.loc[plotted.kind.eq('Projection'),'quarter_end_date'].max()
        if pd.notna(last_estimate):
            scope+=f' · Estimates to {last_estimate:%b %Y}'
        st.caption(scope)
        if valid:
            render_chart(actual_history_chart(shown) if mode=='Actual values' else trend_chart(shown),width='stretch')
        elif not measures:info('Select a measure to display.')
        else:
            info('Comparable measures are unavailable for this selection. No trend or projection is manufactured.')
            _payment_context(actual,support,area,expanded=True)
        _community_brief(actual,area,support,quarter,benchmark,measures)
        if not shown.empty:
            with st.expander('Values — current chart selection'):
                _trend_values(shown)
    if mode=='Actual values':st.caption('Observed values in source units. Estimates are available in Benchmark comparison.')
    with st.expander('Benchmark, source periods and service coverage'):
        if len(available):
            st.caption(f"Observed history: {available.quarter_end_date.min():%b %Y} to {available.quarter_end_date.max():%b %Y}, {available.quarter_end_date.nunique()} quarterly snapshots. Every available quarter is retained; missing measures remain gaps.")
        st.caption("Relative difference from each measure's earliest positive, compatible source observation (%)." if benchmark=='Historical baseline' else 'Relative difference from the same-quarter benchmark (%). Solid lines show observations; dashed lines show future estimates.')
        if data.get('evidence_status',pd.Series(dtype=str)).eq('Unverified inherited source').any():
            st.caption('Some inherited observations remain unverified. They stay labelled in historical values and are excluded from model fitting and historical-baseline references.')
        remoteness_notice(actual,benchmark,area)
        _support_context(actual,support,area)
        st.caption("Difference (%) = 100 * (area value / reference - 1), including for utilisation. Historical baseline holds each measure's first positive compatible reference fixed; other options compare each observed or projected quarter with that same quarter's reference.")
        if len(diagnostics):
            methods=diagnostics.get('selection_model',pd.Series('Persistence fallback',index=diagnostics.index)).value_counts()
            st.caption('Forecast methods: '+', '.join(f'{name}: {count}' for name,count in methods.items())+f'. The {horizon}-quarter path is exploratory.')
    if not diagnostics.empty:
        if st.checkbox('Run additional historical checks for each forecast horizon',
                       key=f'trend_backtest_{support}_{quarter}_{horizon}',
                       help='Refits the models at earlier quarters. This can take several minutes. The displayed estimates stay the same.'):
            try:
                _,diagnostics=_project(*model_inputs)
            except (ImportError,OSError) as exc:
                warning('Additional checks are unavailable. The original held-out checks remain below.')
                with st.expander('Technical diagnostic details'):st.code(str(exc))
    _projection_notes(diagnostics)
    if predictions is not None and not predictions.empty and 'training_observations' in predictions:
        with st.expander('History used for this area\'s projections'):
            history=predictions.loc[predictions.ndis_service_area.eq(area)&predictions.metric.isin(METRICS),['metric','model','training_observations','training_first_quarter','training_last_quarter']].drop_duplicates('metric')
            st.table(history.rename(columns={'metric':'Measure','model':'Selected method','training_observations':'Observed quarters used','training_first_quarter':'First quarter','training_last_quarter':'Last quarter'}).replace({'Measure':METRICS}))
            st.caption('Time trends use the complete compatible observed history. Lag models learn from all eligible pooled windows. A flat relative forecast can also result when the area and its projected benchmark grow at similar rates.')
    _export(shown,'Download displayed trend values','ndis_trends',view,service_area=area,support_type=support,quarter=quarter,benchmark=benchmark,chart_mode=mode)
    if valid:_payment_context(actual,support,area)
    # Detailed area context remains available within this view, without another navigation tab.
    if area!='Australia':st.caption('Use Data to inspect the recorded source values and availability for this service and area.')


def _ranking(panel):
    view='Service Area Ranking';st.subheader(view)
    controls,plot=_canvas(view)
    with controls:
        support=_choice('Service type',_types(panel),'ranking_support','support_type',view,'All supports')
        quarter=_choice('Snapshot',_quarters(panel,support),'ranking_quarter','quarter',view)
        metric=_choice('Metric',list(METRICS),'ranking_metric','metric',view,next(iter(METRICS)),METRICS.get)
        benchmark=_choice('Benchmark',BENCHMARKS,'ranking_benchmark','benchmark',view,'National mean')
        service=panel.loc[panel.support_type.eq(support)]
        data=_ranked_snapshot(service,support,quarter,metric,benchmark)
        area=_choice('Find and pin an area',['All areas',*sorted(data.ndis_service_area)],'ranking_area','service_area',view,'All areas')
        state_options=sorted(data.state_acronym.dropna().unique()) if 'state_acronym' in data else []
        requested=[part.strip() for raw in st.query_params.get_all('states') for part in str(raw).split(',')]
        st.session_state['ranking_states']=list(dict.fromkeys(state for state in requested if state in state_options))
        states=st.multiselect('State or territory',state_options,key='ranking_states',on_change=_changed,args=(view,))
        extents=['All areas','Largest 10 positive and 10 negative']
        if area!='All areas':extents.append('Pinned area only')
        shown=_choice('Areas shown',extents,'ranking_extent','extent',view,'All areas')
    _sync(view)
    visible=data.loc[data.state_acronym.isin(states)] if states and 'state_acronym' in data else data
    if shown=='Pinned area only':
        visible=visible.loc[visible.ndis_service_area.eq(area)]
    elif shown!='All areas':
        positive=visible.loc[visible.benchmark_gap_pct.gt(0)].head(10)
        negative=visible.loc[visible.benchmark_gap_pct.lt(0)].tail(10)
        visible=pd.concat([positive,negative,visible.loc[visible.ndis_service_area.eq(area)]]).drop_duplicates('ndis_service_area').sort_values(['benchmark_gap_pct','ndis_service_area'],ascending=[False,True],na_position='last')
    pin=''
    if area!='All areas':
        selected=data.loc[data.ndis_service_area.eq(area)].iloc[0]
        with controls:
            rank='Unranked' if pd.isna(selected.Rank) else f'Rank {selected.Rank}'
            unit=selected.get('funding_unit',UNITS[metric]) if metric=='mean_plan_funding' else UNITS[metric]
            value='No recorded value' if pd.isna(selected.value) else f'{selected.value:,.2f} {unit}'
            gap='No comparison available' if pd.isna(selected.benchmark_gap_pct) else f'{selected.benchmark_gap_pct:+.1f}% from reference'
            st.markdown(f'**{area}** · {rank}  \n{value}')
            if area not in visible.ndis_service_area.values:
                st.caption('Pinned area is outside the display filters.')
            else:
                pin=f'{area} · {rank} · {gap}. '
            _area_action(area,support,quarter,benchmark)
    missing=visible.loc[visible.benchmark_gap_pct.isna()]
    with controls:st.caption(f'{len(visible)} of {len(data)} areas selected · {len(missing)} unavailable.')
    with plot:
        st.caption(f'{METRICS[metric]} · {support} · {quarter} · {benchmark}')
        has_comparison=visible.benchmark_gap_pct.notna().any()
        if has_comparison:
            st.caption(pin+'Blue bars show values above the reference, plum below. Dots mark equality.')
            with st.container(height=650 if visible.benchmark_gap_pct.count()>23 else 'content',border=False,key='ranking_scroll'):
                render_chart(ranking_chart(visible,metric,area),width='stretch')
        elif visible.empty:
            info('No areas match these filters. Choose All areas under Areas shown or clear the state filter.')
        else:
            info((f'{area} has no comparison for this selection. ' if shown=='Pinned area only' else 'No comparable areas in this selection. ')+'Try a different metric, service type or snapshot.')
            _payment_context(visible,support,quarter=quarter,expanded=True)
        _community_brief(service,area,support,quarter,benchmark,[metric],visible=area in visible.ndis_service_area.values)
        if len(missing):
            with st.expander(f'Unavailable comparisons — {len(missing)} areas'):
                st.table(missing[['ndis_service_area','value','benchmark_value']].rename(columns={'ndis_service_area':'Service area','value':'Recorded value','benchmark_value':'Reference'}).astype(object).fillna('Unavailable'))
        with st.expander('Values — displayed ranking'):
            st.table(visible[['Rank','ndis_service_area','value','benchmark_value','benchmark_gap_pct']].reset_index(drop=True).rename(columns={'ndis_service_area':'Service area','value':UNITS[metric],'benchmark_value':'Reference value','benchmark_gap_pct':'Difference (%)'}).astype(object).fillna('Unavailable'))
    with st.expander('How this ranking works'):
        _coverage_notice(panel,support,quarter)
        _benchmark_notice(benchmark)
        remoteness_notice(panel.loc[panel.quarter_end_date.le(data.quarter_end_date.max())],benchmark)
        _support_context(panel,support)
        st.caption('Difference (%) = (area value / benchmark - 1) * 100. Positive bars extend right and negative bars left. All-area ranks are retained when filters change.')
    with st.expander('All service areas and ranking values'):
        st.table(data[['Rank','ndis_service_area','value','benchmark_value','benchmark_gap_pct']].reset_index(drop=True))
    _export(visible,'Download displayed ranking','ndis_ranking_displayed',view,support_type=support,quarter=quarter,benchmark=benchmark,selected_metric=metric)
    _export(data,'Download all-area ranking','ndis_ranking_all',view,support_type=support,quarter=quarter,benchmark=benchmark,selected_metric=metric)
    if has_comparison:_payment_context(visible,support,quarter=quarter)


def _saturation(panel):
    view='Saturation';st.subheader('Recorded market patterns')
    controls,plot=_canvas(view)
    with controls:
        support=_choice('Service type',_types(panel),'saturation_support','support_type',view,'All supports')
        quarter=_choice('Snapshot',_quarters(panel,support),'saturation_quarter','quarter',view)
        benchmark=_choice('Benchmark',SATURATION_BENCHMARKS,'saturation_benchmark','benchmark',view,'National mean')
        try:margin=float(st.query_params.get('margin',0))
        except ValueError:margin=0.
        st.session_state['saturation_margin']=min(100.,max(0.,margin))
        margin=st.number_input('Comparison margin (%)',min_value=0.,max_value=100.,step=1.,key='saturation_margin',on_change=_changed,args=(view,))
        snapshot=panel.loc[panel.support_type.eq(support)&panel.quarter.eq(quarter)]
        options=['All areas',*sorted(set(snapshot.ndis_service_area)-{'Australia'})]
        area=_choice('Find and pin an area',options,'saturation_area','service_area',view,'All areas')
    _sync(view)
    service=panel.loc[panel.support_type.eq(support)]
    data=_market_snapshot(service,support,quarter,benchmark,margin)
    complete=data.Pattern.ne(INCOMPLETE_PATTERN)
    count=int(data.Pattern.eq(COMBINED_PATTERN).sum())
    with controls:
        st.caption(f'{quarter} · {int(complete.sum())}/{len(data)} areas comparable · {count} combined patterns.')
        _area_action(area,support,quarter,benchmark)
    with plot:
        context=f'{support} · {quarter} · {benchmark}'
        if area!='All areas':context=f'{area} · {context}'
        if margin:context+=f' · {margin:g}% margin'
        st.caption(context)
        if complete.any():
            render_chart(saturation_chart(data,area),width='stretch')
            st.caption('The funding index compares committed funding per 1,000 residents. Both axes use 100 as the reference. Larger bubbles show more recorded providers per 100 funded plans. Diamonds mark the combined pattern.')
        else:
            info('The four comparable service-specific measures required for this comparison are unavailable. No combined metric pattern is calculated.')
            _payment_context(panel,support,quarter=quarter,expanded=True)
        if area!='All areas':
            selected=data.loc[data.ndis_service_area.eq(area)].reset_index(drop=True)
            st.table(selected[['ndis_service_area','funding_gap_pct','utilisation_gap_pct','providers_per_100_plans','Pattern']].rename(columns={'ndis_service_area':'Pinned area','funding_gap_pct':'Funding difference (%)','utilisation_gap_pct':'Utilisation difference (%)','providers_per_100_plans':'Providers / 100 plans'}).astype(object).fillna('Unavailable'))
    columns=['ndis_service_area',*METRICS,'providers_per_100_plans','funding_density_per_1000','funding_gap_pct','utilisation_gap_pct','provider_gap_pct','comparison_margin_pct','Pattern']
    with plot:
        with st.expander('Values — market patterns and unavailable areas'):
            st.table(data[columns].sort_values('ndis_service_area').rename(columns={**METRICS,'ndis_service_area':'Service area','providers_per_100_plans':'Providers / 100 plans','funding_gap_pct':'Funding difference (%)','utilisation_gap_pct':'Utilisation difference (%)','provider_gap_pct':'Provider difference (%)','comparison_margin_pct':'Margin (%)','funding_density_per_1000':'Committed funding / 1,000 residents'}).astype(object).fillna('Unavailable'))
    _export(data,'Download market-pattern values — all areas','ndis_market_patterns',view,support_type=support,quarter=quarter,benchmark=benchmark,margin=margin)
    with st.expander('Benchmark sensitivity and measurement periods'):
        _coverage_notice(panel,support,quarter)
        _benchmark_notice(benchmark)
        remoteness_notice(panel.loc[panel.quarter_end_date.le(data.quarter_end_date.max())],benchmark)
        st.caption('Horizontal position is committed funding per 1,000 residents; vertical position is utilisation; bubble size is active providers per 100 funded plans. Both axes use the selected benchmark = 100.')
        sensitivity=[]
        for name in SATURATION_BENCHMARKS:
            result=data if name==benchmark else _market_snapshot(service,support,quarter,name,margin)
            sensitivity.append({'Benchmark':name,'Combined metric pattern':int(result.Pattern.eq(COMBINED_PATTERN).sum()),'Incomplete':int(result.Pattern.eq(INCOMPLETE_PATTERN).sum()),'Margin (%)':margin})
        st.table(pd.DataFrame(sensitivity))
        st.caption('These references describe different comparison groups; counts are not calibrated classifications of service adequacy. The same plan count enters both funding density and provider density, so the conditions are not independent evidence.')
        _support_context(panel,support)
    if complete.any():_payment_context(panel,support,quarter=quarter)


def _reproducibility(frame,audit,panel,panel_hash,reproduction_renderer):
    with st.container(key='reading_content'):
        _reproducibility_body(frame,audit,panel,panel_hash,reproduction_renderer)


def _reproducibility_body(frame,audit,panel,panel_hash,reproduction_renderer):
    st.subheader('Reproducibility')
    st.markdown('[Sources](#sources-and-provenance) · [Calculations](#mathematical-definitions) · [Model checks](#model-checks) · [Code and downloads](#code-repository) · [Data checks](#data-coverage-and-checks)')
    render_code_and_maths(ROOT)
    st.markdown('''- **Plan rate:** service-specific funded plans ÷ fixed 2025 resident population × 1,000.
- **Provider density:** service-specific active providers ÷ service-specific funded plans × 1,000 in Trends/Ranking, or × 100 in Saturation.
- **Benchmark index:** value ÷ a positive comparable benchmark × 100. Missing and zero denominators are withheld.
- **Trend and ranking deviation:** benchmark index - 100, expressed as a relative percentage difference. Zero is the selected benchmark. Trends compare each quarter with that same quarter’s national or peer reference; ranking orders areas from most positive to most negative.
- **Remoteness mean:** arithmetic mean of comparable same-quarter values for the same service and population-dominant Census 2021 remoteness class. Includes the selected area, excludes Australia, and requires at least one other comparable area. The retained population composition is built from ABS mesh-block counts and allocation files; mixed areas retain every class share.
- **Funding density:** funded plans per 1,000 residents × mean plan funding. This is committed funding, not provider revenue or measured demand.
- **Service taxonomy:** individual services are identified from reviewed source categories or explicit item codes. Class-level or area-level numbers are never copied into a finer service type.
- **Periods:** quarterly snapshots, annualised budgets, rolling payment windows and six-month exposure statistics are different measures. Read the per-metric basis fields before comparison.''')
    st.subheader('Model checks')
    st.write('Each primitive series selects full-history Ridge time regression, pooled Ridge lag regression or carry-forward using earlier chronological folds. Production fitting uses all eligible history through the selected cutoff. The latest quarter is reserved for evaluation during selection. Unverified inherited observations are excluded. Ratios use the selected primitive methods and valid population denominators.')
    support=st.selectbox('Projection evidence for service type',_types(panel),key='repro_support')
    if st.checkbox('Load model diagnostics',key='load_model_diagnostics'):
        try:
            _,diagnostics=_project(str(PANEL_PATH),panel_hash,support,4,str(panel.quarter_end_date.max().date()),file_fingerprint(ROOT/'app/ndis_projection.py'))
            _projection_notes(diagnostics)
        except (ImportError,OSError) as exc:
            info('Model diagnostics are unavailable. Sources, calculations and data checks remain available.')
            with st.expander('Technical diagnostic details'):st.code(str(exc))
    st.code('python -m src.update_ndis_master --no-download\npython -m src.build_support_panel\npython -m streamlit run app/ndis_service_area_dashboard.py')
    with st.expander('Service taxonomy and source receipt'):
        provenance=PANEL_PATH.with_suffix('.provenance.json')
        if provenance.exists():st.json(json.loads(provenance.read_text(encoding='utf-8')))
        else:st.caption('No service-panel source receipt is available.')
    with st.expander('Remoteness validation and population composition'):
        path=ROOT/'data/audits/remoteness_population_validation_2021.json'
        if path.exists():st.json(json.loads(path.read_text(encoding='utf-8')))
        fields=[c for c in panel if c.startswith('remoteness_')]
        context=panel[['ndis_service_area',*fields]].drop_duplicates('ndis_service_area').sort_values('ndis_service_area')
        st.dataframe(context,hide_index=True,width='stretch')
        st.download_button('Download remoteness classifications and population shares',context.to_csv(index=False).encode(),file_name='service_area_remoteness_population_2021.csv',mime='text/csv',on_click='ignore')
    reproduction_renderer(frame,audit)
    _workforce_sources()


def _workforce_sources():
    path=ROOT/'metadata/workforce_sources.json'
    if not path.exists():return
    metadata=json.loads(path.read_text(encoding='utf-8'))
    with st.expander('Workforce data for a future extension'):
        st.write('The current atlas does not intend to give a complete picture of workforce capability. These sources could support a future extension; they are not included as workforce measurements in the current graphs.')
        for source in metadata['sources']:
            metrics=', '.join(source['useful_metrics']) if isinstance(source['useful_metrics'],list) else source['useful_metrics']
            st.markdown(f"**[{source['name']}]({source['url']})** — {source['cadence']}. {metrics}. {source['main_limit']}")
        st.caption('Observed practitioner supply, recruitment advertisements and modelled workforce requirements must remain separate. Source geography and period must be retained; broad workforce estimates will not be allocated to service areas and labelled observed.')


def _data(panel,frame):
    from ndis_reference_views import data_view
    data_view(panel,frame,choice=_choice,types=_types,service_label=_service_label,sync=_sync,metrics=METRICS,panel_path=PANEL_PATH)
    _workforce_sources()


def render_workspace(frame,audit,fingerprint,*,atlas_renderer,reproduction_renderer):
    del fingerprint
    signature=tuple(sorted((key,str(value)) for key,value in st.query_params.items()))
    if st.session_state.get('_loaded_app_route')!=signature or st.session_state.get('app_navigation') not in NAV_ITEMS:
        st.session_state['app_navigation']=canonical_view(st.query_params.get('view','Atlas'))
        st.session_state['_loaded_app_route']=signature
    embedded=bool(st.context.is_embedded) or str(st.query_params.get('app_embed','')).lower() in {'1','true','yes'}
    if embedded:
        st.query_params['app_embed']='1'
        st.markdown('<style>header[data-testid="stHeader"]{display:none}.block-container{padding-top:.5rem}</style>',unsafe_allow_html=True)
        view=st.session_state['app_navigation']
    else:
        st.markdown('<a class="atlas-skip-link" href="#atlas-main">Skip to main content</a>',unsafe_allow_html=True)
        view=st.session_state['app_navigation']
        with st.container(key='masthead'):
            _navigation_tabs(view)
    st.markdown('<div id="atlas-main" tabindex="-1"></div>',unsafe_allow_html=True)
    _render_view(view,frame,audit,atlas_renderer,reproduction_renderer)
    if not embedded:
        st.markdown(
            f'<footer class="gm-footer">{_brand()}<span>For Community</span>'
            '<a href="#atlas-top" target="_self">Back to top ↑</a></footer>',
            unsafe_allow_html=True,
        )


def _render_view(view,frame,audit,atlas_renderer,reproduction_renderer):
    if view=='Atlas':
        atlas_renderer(frame,audit)
        from ndis_canvas_behavior import responsive_canvas
        responsive_canvas(kind='Atlas')
        return
    if view=='Documentation':
        _documentation()
        return
    try:
        panel_hash=file_fingerprint(PANEL_PATH)
        panel=_load_panel(str(PANEL_PATH),panel_hash)
    except (FileNotFoundError,ValueError) as exc:
        error('The service-type panel needs to be rebuilt: '+str(exc))
        st.code('python -m src.build_support_panel');return
    if view=='Service Area Trends':_trends(panel,panel_hash)
    elif view=='Service Area Ranking':_ranking(panel)
    elif view=='Saturation':_saturation(panel)
    elif view=='Reproducibility':_reproducibility(frame,audit,panel,panel_hash,reproduction_renderer)
    else:_data(panel,frame)
    if view in {'Service Area Trends','Service Area Ranking','Saturation'}:
        from ndis_canvas_behavior import responsive_canvas
        responsive_canvas(st.query_params.get('service_area'))
