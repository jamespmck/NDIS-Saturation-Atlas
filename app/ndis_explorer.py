"""Comparable four-measure views; no service values are borrowed from parent groups."""
from __future__ import annotations

import numpy as np
import pandas as pd
import altair as alt
from ndis_palette import HIGH, LOW, INK, MEASURE_COLORS, MEASURE_SHAPES

METRICS={
    'funded_plans_per_1000':'Funded plans per 1,000 population',
    'mean_plan_funding':'Mean plan funding',
    'mean_plan_utilisation':'Mean plan utilisation (%)',
    'providers_per_1000_plans':'Active providers per 1,000 funded plans',
}
UNITS={'funded_plans_per_1000':'Plans / 1,000 residents','mean_plan_funding':'AUD / source reference period',
       'mean_plan_utilisation':'%','providers_per_1000_plans':'Providers / 1,000 plans'}
COLOURS=MEASURE_COLORS
BENCHMARKS=['Historical baseline','National mean','Remoteness mean','Other-area median','Previous quarter']
SPATIAL_BENCHMARKS=['National mean','Remoteness mean','Other-area median']
TREND_BENCHMARKS=[*SPATIAL_BENCHMARKS,'Historical baseline']
SATURATION_BENCHMARKS=SPATIAL_BENCHMARKS.copy()
COMBINED_PATTERN='Combined metric pattern'
OTHER_PATTERN='Other recorded pattern'
INCOMPLETE_PATTERN='Incomplete evidence'
REMOTENESS_CLASSES={'Major Cities of Australia','Inner Regional Australia','Outer Regional Australia','Remote Australia','Very Remote Australia'}


def validated_remoteness(frame,date=None):
    """Use explicit validated classifications; never revive the quarantined mapping."""
    if not {'remoteness_category','remoteness_benchmark_status'}.issubset(frame):return pd.Series(dtype='object')
    history=frame if date is None else frame.loc[frame.quarter_end_date.le(date)]
    latest=history.sort_values('quarter_end_date').drop_duplicates('ndis_service_area',keep='last')
    status=latest.remoteness_benchmark_status.fillna('').astype(str).str.casefold()
    valid=(status.eq('validated')|status.str.startswith(('validated_','available_validated')))&latest.remoteness_category.isin(REMOTENESS_CLASSES)
    return latest.loc[valid&latest.ndis_service_area.ne('Australia')].set_index('ndis_service_area').remoteness_category


def _funding_period(value):
    text=str(value).lower()
    if any(word in text for word in ['six_month','six-month','six month','6m','6_month']):return 6
    if 'annual' in text:return 12
    return None


def _metric_basis(frame,area,metric,date):
    field='mean_plan_funding_basis' if metric=='funding_density_per_1000' else metric+'_basis'
    if metric=='funded_plans_per_1000':field='funded_plans_count_basis'
    if metric=='providers_per_1000_plans':field='active_provider_count_quarter_basis'
    if field not in frame:return None
    history=frame.loc[frame.ndis_service_area.eq(area)&frame.quarter_end_date.le(date)].sort_values('quarter_end_date')
    return history[field].iloc[-1] if len(history) and pd.notna(history[field].iloc[-1]) else None


def prepare_panel(panel):
    out=panel.copy()
    out['quarter_end_date']=pd.to_datetime(out.quarter_end_date)
    for field in ['funded_plans_count','population_2025_erp','mean_plan_funding','mean_plan_utilisation','active_provider_count_quarter']:
        if field not in out:out[field]=np.nan
        out[field]=pd.to_numeric(out[field],errors='coerce').replace([np.inf,-np.inf],np.nan)
    population=out.population_2025_erp.where(out.population_2025_erp.gt(0))
    if 'population_denominator_status' in out:
        population=population.mask(out.population_denominator_status.astype(str).str.startswith(('quarantined_','unavailable')))
    out['funded_plans_per_1000']=out.funded_plans_count/population*1000
    out['providers_per_1000_plans']=out.active_provider_count_quarter/out.funded_plans_count.where(out.funded_plans_count.gt(0))*1000
    out['providers_per_100_plans']=out.providers_per_1000_plans/10
    out['funding_density_per_1000']=out.funded_plans_per_1000*out.mean_plan_funding
    periods=out.get('mean_plan_funding_basis',pd.Series('',index=out.index)).map(_funding_period)
    out['funding_unit']=periods.map({12:'AUD / year',6:'AUD / six-month exposure'}).fillna(UNITS['mean_plan_funding'])
    return out


def _basis_primitives(metric):
    if metric=='funded_plans_per_1000':return ('funded_plans_count',)
    if metric=='funding_density_per_1000':return ('funded_plans_count','mean_plan_funding')
    if metric=='providers_per_1000_plans':return ('active_provider_count_quarter','funded_plans_count')
    return (metric,)


def _clean_basis(value):
    return str(value).strip().casefold() if pd.notna(value) and str(value).strip() else None


def _compatible_reference_rows(actual, candidates, area, metric, date):
    """Finite references with the same declared primitive measurement bases.

    Missing columns retain the legacy synthetic-input contract. Missing values
    within a declared column are unknown. Only genuinely future rows inherit
    their area's latest observed basis, never an observed blank from the past.
    """
    values=pd.to_numeric(candidates[metric],errors='coerce')
    candidates=candidates.loc[values.notna()&np.isfinite(values)].copy()
    candidates[metric]=values.loc[candidates.index]
    history=actual.loc[actual.quarter_end_date.le(date)].sort_values('quarter_end_date')
    latest=history.drop_duplicates('ndis_service_area',keep='last').set_index('ndis_service_area')
    for primitive in _basis_primitives(metric):
        field=primitive+'_basis'
        if field not in actual:continue
        target=_clean_basis(latest.loc[area,field]) if area in latest.index else None
        if target is None:return candidates.iloc[:0]
        bases=candidates.get(field,pd.Series(None,index=candidates.index,dtype='object')).map(_clean_basis)
        last_dates=candidates.ndis_service_area.map(latest.quarter_end_date)
        future=candidates.quarter_end_date.gt(last_dates)
        inherited=candidates.ndis_service_area.map(latest[field]).map(_clean_basis)
        bases=bases.where(~(bases.isna()&future),inherited)
        candidates=candidates.loc[bases.eq(target)]
    return candidates


def _reference_details(actual, combined, area, metric, date, benchmark):
    """Reference value, reference label and distinct comparable-area count."""
    if area=='Australia' and metric in {'providers_per_1000_plans','providers_per_100_plans'} and benchmark in {'Remoteness mean','Other-area median'}:
        return np.nan,'National unique-provider rates are not comparable with local-area rates',0
    def compatible(frame):
        return _compatible_reference_rows(actual,frame,area,metric,date)
    if benchmark=='Previous quarter':
        previous=pd.Timestamp(date).to_period('Q')-1
        values=compatible(combined.loc[combined.ndis_service_area.eq(area)&combined.quarter_end_date.dt.to_period('Q').eq(previous)])[metric]
        return (float(values.iloc[0]),str(previous),1) if len(values)==1 else (np.nan,None,0)
    if benchmark=='Historical baseline':
        series=compatible(actual.loc[actual.ndis_service_area.eq(area)&actual[metric].gt(0)]).sort_values('quarter_end_date')
        for primitive in _basis_primitives(metric):
            field=primitive+'_source'
            if field in series:
                series=series.loc[~series[field].fillna('').str.contains('inherited_seed_unverified',case=False)]
        if series.empty:return np.nan,None,0
        return float(series[metric].iloc[0]),str(series.quarter.iloc[0]),1
    current=compatible(combined.loc[combined.quarter_end_date.eq(date)])
    if benchmark=='National mean':
        if metric in {'providers_per_1000_plans','providers_per_100_plans'} and area!='Australia':
            peers=current.loc[current.ndis_service_area.ne('Australia')]
            count=int(peers.ndis_service_area.nunique())
            return (float(peers[metric].mean()),'Mean of comparable service-area provider rates',count) if count>=2 else (np.nan,None,count)
        values=current.loc[current.ndis_service_area.eq('Australia'),metric]
        return (float(values.iloc[0]),str(current.quarter.iloc[0]),1) if len(values)==1 else (np.nan,None,0)
    if benchmark=='Remoteness mean':
        groups=validated_remoteness(actual,date)
        category=groups.get(area)
        if category is None:return np.nan,None,0
        peers=current.loc[current.ndis_service_area.map(groups).eq(category)]
        count=int(peers.ndis_service_area.nunique())
        enough=count>=2 and peers.ndis_service_area.ne(area).any()
        return (float(peers[metric].mean()),category,count) if enough else (np.nan,category,count)
    peers=current.loc[~current.ndis_service_area.isin(['Australia',area])]
    count=int(peers.ndis_service_area.nunique())
    return (float(peers[metric].median()),None,count) if count else (np.nan,None,0)


def _reference(actual, combined, area, metric, date, benchmark):
    """Preserve the two-value contract used by the atlas."""
    value,label,_=_reference_details(actual,combined,area,metric,date,benchmark)
    return value,label


def _snapshot_references(actual,snapshot,metric,benchmark):
    """Reuse compatible peer pools within a snapshot without changing membership.

    Target measurement bases define each pool. Selected-area exclusion for the
    median is still applied separately, and remoteness groups stay date-specific.
    """
    if benchmark not in SPATIAL_BENCHMARKS:
        return [_reference_details(actual,actual,row.ndis_service_area,metric,row.quarter_end_date,benchmark) for row in snapshot.itertuples()]
    histories={};pools={};groups={};references=[]
    fields=[primitive+'_basis' for primitive in _basis_primitives(metric) if primitive+'_basis' in actual]
    for row in snapshot.itertuples():
        area=row.ndis_service_area;date=row.quarter_end_date
        if area=='Australia':
            references.append(_reference_details(actual,actual,area,metric,date,benchmark));continue
        if date not in histories:
            histories[date]=actual.loc[actual.quarter_end_date.le(date)].sort_values('quarter_end_date').drop_duplicates('ndis_service_area',keep='last').set_index('ndis_service_area')
        latest=histories[date]
        key=(date,tuple(_clean_basis(latest.loc[area,field]) if area in latest.index else None for field in fields))
        if key not in pools:
            pools[key]=_compatible_reference_rows(actual,actual.loc[actual.quarter_end_date.eq(date)],area,metric,date)
        current=pools[key]
        if benchmark=='National mean':
            if metric in {'providers_per_1000_plans','providers_per_100_plans'}:
                peers=current.loc[current.ndis_service_area.ne('Australia')]
                count=int(peers.ndis_service_area.nunique())
                reference=(float(peers[metric].mean()),'Mean of comparable service-area provider rates',count) if count>=2 else (np.nan,None,count)
            else:
                values=current.loc[current.ndis_service_area.eq('Australia'),metric]
                reference=(float(values.iloc[0]),str(row.quarter),1) if len(values)==1 else (np.nan,None,0)
        elif benchmark=='Remoteness mean':
            if date not in groups:groups[date]=validated_remoteness(actual,date)
            category=groups[date].get(area)
            if category is None:reference=(np.nan,None,0)
            else:
                peers=current.loc[current.ndis_service_area.map(groups[date]).eq(category)]
                count=int(peers.ndis_service_area.nunique())
                enough=count>=2 and peers.ndis_service_area.ne(area).any()
                reference=(float(peers[metric].mean()),category,count) if enough else (np.nan,category,count)
        else:
            peers=current.loc[~current.ndis_service_area.isin(['Australia',area])]
            count=int(peers.ndis_service_area.nunique())
            reference=(float(peers[metric].median()),None,count) if count else (np.nan,None,0)
        references.append(reference)
    return references


def reference_basis(metric,benchmark,area=None):
    if area=='Australia' and metric in {'providers_per_1000_plans','providers_per_100_plans'} and benchmark in {'Remoteness mean','Other-area median'}:
        return 'No comparable local-area reference for national unique-provider density; inspect national actual values.'
    if benchmark=='National mean' and metric in {'providers_per_1000_plans','providers_per_100_plans'} and area!='Australia':
        return 'Arithmetic mean of comparable service-area provider rates; providers are not summed.'
    if benchmark=='National mean':return 'Explicit Australia observation for the same quarter and measurement basis.'
    if benchmark=='Remoteness mean':return 'Arithmetic mean of comparable same-quarter service-area rates in the population-dominant remoteness class.'
    if benchmark=='Other-area median':return 'Median of comparable same-quarter service-area values excluding the selected area.'
    if benchmark=='Historical baseline':return 'First positive compatible observation excluding explicitly unverified inherited sources.'
    return 'Immediately preceding quarter with a compatible measurement basis.'


def _evidence_status(row,metric):
    sources=[str(row.get(primitive+'_source','')) for primitive in _basis_primitives(metric)]
    return 'Unverified inherited source' if any('inherited_seed_unverified' in value.lower() for value in sources) else 'Retained source observation'


def normalised_history(panel, predictions, area, support_type, benchmark):
    if benchmark not in BENCHMARKS:raise ValueError('Unknown benchmark')
    actual=prepare_panel(panel.loc[panel.support_type.eq(support_type)])
    actual['kind']='Actual';actual['model']='Observed'
    combined=actual.copy()
    if predictions is not None and not predictions.empty:
        projected=predictions.loc[predictions.support_type.eq(support_type)]
        wide=projected.pivot(index=['ndis_service_area','quarter','quarter_end_date'],columns='metric',values='value').reset_index()
        wide['quarter_end_date']=pd.to_datetime(wide.quarter_end_date)
        combined=pd.concat([actual,wide],ignore_index=True,sort=False)
    selected=actual.loc[actual.ndis_service_area.eq(area)].copy()
    rows=[]
    for _,row in selected.iterrows():
        for metric in METRICS:
            reference,reference_quarter,peer_count=_reference_details(actual,combined,area,metric,row.quarter_end_date,benchmark)
            value=row.get(metric,np.nan)
            rows.append({'quarter':row.quarter,'quarter_end_date':row.quarter_end_date,'ndis_service_area':area,
                         'support_type':support_type,'metric':metric,'Measure':METRICS[metric],'value':value,'benchmark':benchmark,
                         'benchmark_value':reference,'benchmark_quarter':reference_quarter,'benchmark_peer_count':peer_count,'index':value/reference*100 if pd.notna(reference) and reference>0 else np.nan,
                         'kind':'Actual','model':'Observed','unit':row.funding_unit if metric=='mean_plan_funding' else UNITS[metric],
                         'basis':_metric_basis(actual,area,metric,row.quarter_end_date),
                         'evidence_status':_evidence_status(row,metric),'benchmark_basis':reference_basis(metric,benchmark,area)})
    if predictions is not None and not predictions.empty:
        future=predictions.loc[predictions.ndis_service_area.eq(area)&predictions.support_type.eq(support_type)&predictions.metric.isin(METRICS)]
        for _,row in future.iterrows():
            date=pd.Timestamp(row.quarter_end_date)
            reference,reference_quarter,peer_count=_reference_details(actual,combined,area,row.metric,date,benchmark)
            rows.append({'quarter':row.quarter,'quarter_end_date':date,'ndis_service_area':area,'support_type':support_type,'benchmark':benchmark,
                         'metric':row.metric,'Measure':METRICS[row.metric],'value':row.value,'benchmark_value':reference,
                         'benchmark_quarter':reference_quarter,'benchmark_peer_count':peer_count,'index':row.value/reference*100 if pd.notna(reference) and reference>0 else np.nan,
                         'kind':'Projection','model':row.model,'unit':selected.funding_unit.iloc[-1] if row.metric=='mean_plan_funding' and len(selected) else UNITS[row.metric],
                         'basis':_metric_basis(actual,area,row.metric,date),'evidence_status':'Model estimate',
                         'training_observations':row.get('training_observations',np.nan),
                         'training_first_quarter':row.get('training_first_quarter',pd.NaT),
                         'training_last_quarter':row.get('training_last_quarter',pd.NaT),
                         'benchmark_basis':reference_basis(row.metric,benchmark,area)})
    if not rows:
        # A bookmarked area may be absent from all snapshots at a new cutoff.
        # Keep the join keys and chart/table fields even when nothing was reported.
        return pd.DataFrame(columns=[
            'quarter','quarter_end_date','ndis_service_area','support_type','metric',
            'Measure','value','benchmark','benchmark_value','benchmark_quarter',
            'benchmark_peer_count','index','kind','model','unit','basis','evidence_status',
            'benchmark_basis','benchmark_gap_pct','segment',
        ]).astype({'quarter_end_date':'datetime64[ns]'})
    data=pd.DataFrame(rows)
    data['benchmark_gap_pct']=data['index']-100
    data.loc[data.benchmark_gap_pct.abs().lt(1e-10),'benchmark_gap_pct']=0.
    data=data.sort_values(['metric','kind','quarter_end_date']).reset_index(drop=True)
    data['segment']=0
    for _,group in data.groupby(['metric','kind']):
        ordinal=group.quarter_end_date.dt.to_period('Q').astype('int64')
        breaks=group['index'].isna()|group['index'].shift().isna()|ordinal.diff().ne(1)|group.basis.fillna('').ne(group.basis.shift().fillna(''))
        data.loc[group.index,'segment']=breaks.cumsum()
    return data


def actual_history_chart(data):
    """Observed levels in separate panels, retaining each measure's source unit."""
    observed=data.loc[data.kind.eq('Actual')].copy()
    # Align the time axes even when a measure starts later or ends earlier.
    # Keep long stretches before *any* selected measure was recorded out of view.
    first=observed.loc[observed.value.notna(),'quarter_end_date'].min()
    last=observed.quarter_end_date.max()
    panels=[]
    for metric,label in METRICS.items():
        group=observed.loc[observed.metric.eq(metric)].sort_values('quarter_end_date').copy()
        if not group.value.notna().any():continue
        ordinal=group.quarter_end_date.dt.to_period('Q').astype('int64')
        breaks=(group.value.isna()|group.value.shift().isna()|ordinal.diff().ne(1)
                |group.basis.fillna('').ne(group.basis.shift().fillna(''))
                |group.unit.fillna('').ne(group.unit.shift().fillna('')))
        group['level_segment']=breaks.cumsum()
        units=group.loc[group.value.notna(),'unit'].dropna().unique()
        unit=str(units[0]) if len(units)==1 else UNITS[metric]
        colour=COLOURS[list(METRICS).index(metric)]
        dates=pd.date_range(first,last,freq='QE')
        stride=max(4,int(np.ceil(len(dates)/8)))
        ticks=sorted(set([first,last,*dates[::stride]]))
        start=first if first<last else first-pd.offsets.QuarterEnd()
        base=alt.Chart(group.loc[group.value.notna()]).encode(
                x=alt.X('quarter_end_date:T',title='Quarter',
                    scale=alt.Scale(domain=[start.isoformat(),last.isoformat()],nice=False),axis=alt.Axis(
                    values=[date.isoformat() for date in ticks],format='%b %Y',
                    labelAngle=-25,labelOverlap='greedy',grid=False)),
                y=alt.Y('value:Q',title=unit,scale=alt.Scale(zero=True)),
                detail='level_segment:N',
                tooltip=['quarter:N','Measure:N',alt.Tooltip('value:Q',title='Observed value',format=',.2f'),
                         'unit:N','basis:N','evidence_status:N'])
        line=base.mark_line(color=colour)
        points=base.mark_point(color=colour,filled=True,
                               shape=MEASURE_SHAPES[list(METRICS).index(metric)],size=45)
        title={'funded_plans_per_1000':'Funded plans per 1,000 residents',
               'providers_per_1000_plans':'Providers per 1,000 plans'}.get(metric,label)
        panels.append((line+points).properties(title=title,height=180))
    if not panels:
        return alt.Chart(pd.DataFrame({'Status':['No observed values']})).mark_text().encode(text='Status:N').properties(height=180)
    return alt.vconcat(*panels,spacing=20).resolve_scale(y='independent')


def trend_chart(data):
    plot=data.loc[data['index'].notna()].copy()
    # Retain the full observed timeline even when a measure or its reference
    # begins later. Explicit quarter-end ticks keep September labelled September.
    observed=data.loc[data.kind.eq('Actual')&data.value.notna()]
    first=pd.Timestamp(observed.quarter_end_date.min() if len(observed) else plot.quarter_end_date.min())
    last=pd.Timestamp(data.loc[data.value.notna(),'quarter_end_date'].max())
    if last<=first:last=first+pd.offsets.QuarterEnd()
    dates=pd.date_range(first,last,freq='QE')
    stride=max(1,int(np.ceil(len(dates)/14)))
    ticks=sorted(set([first,last,*dates[::stride]]))
    historical='benchmark' in data and data.benchmark.eq('Historical baseline').all()
    axis_title='Difference from historical baseline (%)' if historical else 'Difference from same-quarter benchmark (%)'
    measures=[label for metric,label in METRICS.items() if plot.loc[plot.metric.eq(metric),'index'].notna().any()]
    colours=[COLOURS[list(METRICS.values()).index(label)] for label in measures]
    shapes=[MEASURE_SHAPES[list(METRICS.values()).index(label)] for label in measures]
    # Only join the first estimate to an adjacent, compatible observation.
    # The extra line vertex is never a second point or an estimated observation.
    plot['evidence_type']=plot.kind
    plot['line_anchor']=False
    future=plot.loc[plot.kind.eq('Projection')].sort_values('quarter_end_date').drop_duplicates('metric').set_index('metric')
    anchors=[]
    if not future.empty:
        latest=plot.loc[plot.kind.eq('Actual')].sort_values('quarter_end_date').drop_duplicates('metric',keep='last')
        for _,row in latest.iterrows():
            if row.metric not in future.index:continue
            estimate=future.loc[row.metric]
            if row.quarter_end_date+pd.offsets.QuarterEnd()!=estimate.quarter_end_date:continue
            if any(_clean_basis(row[key])!=_clean_basis(estimate[key]) for key in ('basis','unit')):continue
            anchors.append({**row.to_dict(),'kind':'Projection','segment':estimate.segment,'line_anchor':True})
    if anchors:plot=pd.concat([plot,pd.DataFrame(anchors)],ignore_index=True)
    extent=max(1,float(plot.benchmark_gap_pct.abs().max())) if len(plot) else 1.
    base=alt.Chart(plot).encode(
        x=alt.X('quarter_end_date:T',title='Quarter',scale=alt.Scale(domain=[first.isoformat(),last.isoformat()],nice=False),axis=alt.Axis(values=[date.isoformat() for date in ticks],format='%b %Y',labelAngle=-25,labelOverlap='greedy')),
        y=alt.Y('benchmark_gap_pct:Q',title=axis_title,scale=alt.Scale(domain=[-extent*1.05,extent*1.05]),axis=alt.Axis(format='+.2~f')),
        color=alt.Color('Measure:N',scale=alt.Scale(domain=measures,range=colours),legend=alt.Legend(title='Measures',orient='top',columns=1,labelLimit=200,symbolType='stroke',labelExpr="datum.label === 'Funded plans per 1,000 population' ? 'Plans / 1,000 residents' : datum.label === 'Active providers per 1,000 funded plans' ? 'Providers / 1,000 plans' : datum.label")),
        detail=['metric:N','kind:N','segment:N'],
        tooltip=[alt.Tooltip('quarter:N',title='Quarter'),'Measure:N',alt.Tooltip('evidence_type:N',title='Type'),alt.Tooltip('value:Q',title='Original value',format=',.2f'),alt.Tooltip('unit:N',title='Unit'),
                 alt.Tooltip('benchmark_value:Q',title='Benchmark value',format=',.2f'),'benchmark_quarter:N',alt.Tooltip('benchmark_peer_count:Q',title='Comparable reference areas',format='.0f'),alt.Tooltip('benchmark_gap_pct:Q',title='Difference (%)',format='+.2f'),'basis:N','model:N','evidence_status:N','benchmark_basis:N'])
    reference=alt.Chart(pd.DataFrame({'Reference':[0]})).mark_rule(color='#657984',strokeDash=[3,3]).encode(y='Reference:Q')
    # A shape encoding on a line creates an implicit second point layer in
    # Vega-Lite. Only the explicit point layer should draw observation markers.
    lines=base.mark_line(point=False).encode(
        strokeDash=alt.StrokeDash('kind:N',scale=alt.Scale(domain=['Actual','Projection'],range=[[1,0],[6,4]]),
            legend=None if future.empty else alt.Legend(title='Evidence',orient='bottom',
                labelExpr="datum.label === 'Actual' ? 'Observed' : 'Exploratory estimate'")))
    points=base.transform_filter(~alt.datum.line_anchor).mark_point(filled=True,size=45).encode(
        shape=alt.Shape('Measure:N',scale=alt.Scale(domain=measures,range=shapes),legend=None))
    layers=lines+points+reference
    if not future.empty and not observed.empty:
        last=observed.quarter_end_date.max()
        boundary=alt.Chart(pd.DataFrame({'Forecast boundary':[last]})).mark_rule(color='#324660',strokeDash=[6,4]).encode(x='Forecast boundary:T',tooltip=[alt.Tooltip('Forecast boundary:T',title='Last observed quarter')])
        layers=layers+boundary
    return layers.properties(height=600)


def ranking_data(panel,support_type,quarter,metric,benchmark='National mean'):
    actual=prepare_panel(panel.loc[panel.support_type.eq(support_type)])
    snapshot=actual.loc[actual.quarter.eq(quarter)&actual.ndis_service_area.ne('Australia')].copy()
    snapshot['value']=snapshot[metric]
    references=_snapshot_references(actual,snapshot,metric,benchmark)
    snapshot['benchmark_value']=[reference[0] for reference in references]
    snapshot['benchmark_peer_count']=[reference[2] for reference in references]
    snapshot['benchmark_basis']=[reference_basis(metric,benchmark,area) for area in snapshot.ndis_service_area]
    snapshot['index']=snapshot.value/snapshot.benchmark_value.where(snapshot.benchmark_value.gt(0))*100
    snapshot['benchmark_gap_pct']=snapshot['index']-100
    snapshot.loc[snapshot.benchmark_gap_pct.abs().lt(1e-10),'benchmark_gap_pct']=0.
    snapshot['Rank']=snapshot.benchmark_gap_pct.rank(method='min',ascending=False).astype('Int64')
    return snapshot.sort_values(['benchmark_gap_pct','ndis_service_area'],ascending=[False,True],na_position='last')


def ranking_chart(data,metric,selected_area=None):
    order=data.loc[data.benchmark_gap_pct.notna(),'ndis_service_area'].tolist()
    rows=[]
    for row in data.itertuples():
        if pd.isna(row.benchmark_gap_pct):continue
        for segment,value in [('Above benchmark',max(row.benchmark_gap_pct,0)),('Below benchmark',min(row.benchmark_gap_pct,0))]:
            rows.append({'Area':row.ndis_service_area,'Segment':segment,'Relative difference':value,'Original value':row.value,
                         'Benchmark':row.benchmark_value,'Difference (%)':row.benchmark_gap_pct,'benchmark_peer_count':row.benchmark_peer_count,'Selected':row.ndis_service_area==selected_area})
    stacks=pd.DataFrame(rows,columns=['Area','Segment','Relative difference','Original value','Benchmark','Difference (%)','benchmark_peer_count','Selected'])
    extent=max(1,float(data.benchmark_gap_pct.abs().max())) if data.benchmark_gap_pct.notna().any() else 1.
    bars=alt.Chart(stacks).mark_bar(stroke='white',strokeWidth=.2).encode(
        x=alt.X('Relative difference:Q',stack='zero',title='Difference (%)',scale=alt.Scale(domain=[-extent*1.05,extent*1.05]),axis=alt.Axis(format='+.1~f',labelOverlap='greedy')),
        y=alt.Y('Area:N',sort=order,title=None,axis=alt.Axis(labelLimit=alt.ExprRef(expr='containerSize()[0] < 480 ? 86 : 230'))),
        color=alt.Color('Segment:N',scale=alt.Scale(domain=['Above benchmark','Below benchmark'],range=[HIGH,LOW]),legend=None),
        order=alt.Order('Segment:N',sort='descending'),tooltip=['Area:N','Segment:N',alt.Tooltip('Original value:Q',format=',.2f'),alt.Tooltip('Benchmark:Q',format=',.2f'),alt.Tooltip('benchmark_peer_count:Q',title='Comparable reference areas',format='.0f'),alt.Tooltip('Difference (%):Q',format='+.1f')])
    at_reference=data.loc[data.benchmark_gap_pct.eq(0),['ndis_service_area','value','benchmark_value','benchmark_peer_count']].rename(columns={'ndis_service_area':'Area'}).assign(Reference=0,Status='At benchmark')
    equals=alt.Chart(at_reference).mark_point(filled=True,color=HIGH,size=40).encode(x='Reference:Q',y=alt.Y('Area:N',sort=order,title=None),tooltip=['Area:N','Status:N','value:Q','benchmark_value:Q',alt.Tooltip('benchmark_peer_count:Q',title='Comparable reference areas',format='.0f')])
    reference=alt.Chart(pd.DataFrame({'Reference':[0]})).mark_rule(color='#657984',strokeDash=[3,3]).encode(x='Reference:Q')
    layers=bars
    if selected_area in order:
        selected=bars.transform_filter("datum.Selected && datum['Relative difference'] !== 0")
        halo=selected.mark_bar(stroke='white',strokeWidth=7)
        outline=selected.mark_bar(stroke=INK,strokeWidth=3)
        layers=layers+halo+outline
        if at_reference.Area.eq(selected_area).any():
            selected_equal=equals.transform_filter(alt.datum.Area==selected_area)
            layers=layers+selected_equal.mark_point(filled=False,stroke='white',strokeWidth=7,size=150)+selected_equal.mark_point(filled=False,stroke=INK,strokeWidth=3,size=150)
    return (layers+equals+reference).properties(height=max(48,len(order)*23))


def saturation_data(panel,support_type,quarter,benchmark='National mean',margin_pct=0):
    if benchmark not in SATURATION_BENCHMARKS:raise ValueError('Saturation requires a same-quarter spatial benchmark')
    if not np.isfinite(margin_pct) or not 0<=margin_pct<=100:raise ValueError('Comparison margin must be between 0 and 100 percent')
    actual=prepare_panel(panel.loc[panel.support_type.eq(support_type)])
    data=actual.loc[actual.quarter.eq(quarter)&actual.ndis_service_area.ne('Australia')].copy()
    for metric in ['funding_density_per_1000','mean_plan_utilisation','providers_per_1000_plans']:
        references=_snapshot_references(actual,data,metric,benchmark)
        data['reference_'+metric]=[reference[0] for reference in references]
        data['reference_peer_count_'+metric]=[reference[2] for reference in references]
    data['funding_index']=data.funding_density_per_1000/data.reference_funding_density_per_1000.where(data.reference_funding_density_per_1000.gt(0))*100
    data['utilisation_index']=data.mean_plan_utilisation/data.reference_mean_plan_utilisation.where(data.reference_mean_plan_utilisation.gt(0))*100
    data['reference_providers_per_100_plans']=data.reference_providers_per_1000_plans/10
    data['funding_gap_pct']=data.funding_index-100
    data['utilisation_gap_pct']=data.utilisation_index-100
    data['provider_gap_pct']=(data.providers_per_100_plans/data.reference_providers_per_100_plans.where(data.reference_providers_per_100_plans.gt(0))-1)*100
    data['comparison_margin_pct']=float(margin_pct)
    data['provider_benchmark_basis']=reference_basis('providers_per_1000_plans',benchmark)
    complete=data[['funding_index','utilisation_index','providers_per_100_plans','reference_providers_per_100_plans']].notna().all(axis=1)
    data['funding_above_margin']=data.funding_gap_pct.gt(margin_pct)
    data['utilisation_below_margin']=data.utilisation_gap_pct.lt(-margin_pct)
    data['provider_presence_below_margin']=data.provider_gap_pct.lt(-margin_pct)
    signal=data.funding_above_margin&data.utilisation_below_margin&data.provider_presence_below_margin
    data['Pattern']=np.where(~complete,INCOMPLETE_PATTERN,np.where(signal,COMBINED_PATTERN,OTHER_PATTERN))
    return data


def saturation_chart(data,selected_area=None):
    plotted=data.loc[data.Pattern.ne('Incomplete evidence')].copy()
    plotted['Selected']=plotted.ndis_service_area.eq(selected_area)
    points=alt.Chart(plotted).mark_point(filled=True,opacity=.78,stroke='white',strokeWidth=.7).encode(
        x=alt.X('funding_index:Q',title='Funding index',scale=alt.Scale(zero=False),axis=alt.Axis(labelOverlap='greedy')),
        y=alt.Y('utilisation_index:Q',title='Plan utilisation (benchmark = 100)',scale=alt.Scale(zero=False)),
        size=alt.Size('providers_per_100_plans:Q',title='Providers / 100 plans',scale=alt.Scale(range=[45,1400]),legend=alt.Legend(orient='top',columns=3)),
        color=alt.Color('Pattern:N',scale=alt.Scale(domain=[COMBINED_PATTERN,OTHER_PATTERN],range=[LOW,HIGH]),legend=alt.Legend(title=None,orient='bottom',columns=1,labelLimit=300)),
        shape=alt.Shape('Pattern:N',scale=alt.Scale(domain=[COMBINED_PATTERN,OTHER_PATTERN],range=['diamond','circle']),legend=None),
        tooltip=[alt.Tooltip('ndis_service_area:N',title='Area'),'Pattern:N',alt.Tooltip('funded_plans_per_1000:Q',title='Plans / 1,000 residents',format='.2f'),
                 alt.Tooltip('mean_plan_funding:Q',title='Mean funding (AUD, source period)',format=',.0f'),'funding_unit:N',alt.Tooltip('mean_plan_utilisation:Q',title='Utilisation (%)',format='.1f'),
                 alt.Tooltip('providers_per_100_plans:Q',title='Providers / 100 funded plans',format='.2f'),alt.Tooltip('funding_density_per_1000:Q',title='Committed funding / 1,000 residents (AUD)',format=',.0f'),
                 alt.Tooltip('reference_peer_count_funding_density_per_1000:Q',title='Funding reference areas',format='.0f'),
                 alt.Tooltip('reference_peer_count_mean_plan_utilisation:Q',title='Utilisation reference areas',format='.0f'),
                 alt.Tooltip('reference_peer_count_providers_per_1000_plans:Q',title='Provider-density reference areas',format='.0f'),
                 alt.Tooltip('funding_gap_pct:Q',title='Funding difference (%)',format='+.1f'),alt.Tooltip('utilisation_gap_pct:Q',title='Utilisation difference (%)',format='+.1f'),alt.Tooltip('provider_gap_pct:Q',title='Provider presence difference (%)',format='+.1f'),'provider_benchmark_basis:N'])
    reference=alt.Chart(pd.DataFrame({'Reference':[100]}))
    layers=(points+reference.mark_rule(color='#657984',strokeDash=[4,4]).encode(x='Reference:Q')+
            reference.mark_rule(color='#657984',strokeDash=[4,4]).encode(y='Reference:Q'))
    if plotted.Selected.any():
        selected=points.transform_filter(alt.datum.Selected)
        halo=selected.mark_point(filled=False,opacity=1,stroke='white',strokeWidth=7)
        outline=selected.mark_point(filled=False,opacity=1,stroke=INK,strokeWidth=3)
        focus=plotted.loc[plotted.Selected]
        midpoint=(min(100,plotted.funding_index.min())+max(100,plotted.funding_index.max()))/2
        on_right=focus.funding_index.iloc[0]>midpoint
        label=alt.Chart(focus).mark_text(
            align='right' if on_right else 'left',dx=-9 if on_right else 9,dy=-10,color=INK,fontWeight='bold',
            limit=alt.ExprRef(expr='containerSize()[0] < 480 ? 80 : 240')).encode(
                x='funding_index:Q',y='utilisation_index:Q',text='ndis_service_area:N')
        layers=layers+halo+outline+label
    return layers.properties(height=470)
