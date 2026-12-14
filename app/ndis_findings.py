"""Source-grounded findings, with detail determined by the available evidence.

These are descriptive calculations, not language-model claims about causality,
market adequacy or individual participants.
"""
import numpy as np
import pandas as pd


def _names(values, limit=3):
    names=[str(v) for v in values]
    return ', '.join(names[:limit])+(' and others' if len(names)>limit else '')


def trend_findings(history,metric,fmt,national=None):
    ordered=history.sort_values('quarter_end_date').copy()
    ordered[metric]=pd.to_numeric(ordered[metric],errors='coerce').replace([np.inf,-np.inf],np.nan)
    valid=ordered.dropna(subset=[metric])
    if valid.empty:return ['No reported values are available for this measure and selection; a change cannot be calculated.']
    first,last=valid.iloc[0],valid.iloc[-1]
    change=last[metric]-first[metric]
    result=[f"The latest reported value is {fmt(last[metric],metric)} in {last.quarter}."]
    if len(valid)>1:
        result.append(f"Change since {first.quarter}: {fmt(change,metric,True)} across {len(valid)} reported snapshots.")
    if national is not None:
        reference=national.loc[national.quarter.eq(last.quarter),metric].dropna()
        result.append(f"The selected area is {fmt(last[metric]-reference.iloc[0],metric,True)} from the national reference." if len(reference) else 'A matching national reference is unavailable.')
    elif len(valid)>1:
        differences=ordered[metric].diff().dropna()
        if not differences.empty:
            index=differences.abs().idxmax()
            result.append(f"The largest change between adjacent reported snapshots was {fmt(differences.loc[index],metric,True)}, ending {ordered.loc[index,'quarter']}.")
    else:result.append('At least two reported snapshots are needed to calculate movement.')
    missing=len(ordered)-len(valid)
    if missing:
        result.append(f'{missing} of {len(ordered)} snapshots have unavailable values. Missing values are not zero, and changes across gaps are not treated as single-snapshot movements.')
    return result


def indexed_trend_findings(data):
    """Describe relative movement and disclose incomplete indexed histories."""
    if data.empty:return ['No shared baseline is available for the selected indexed measures.']
    latest = data.loc[data.quarter_end_date.eq(data.quarter_end_date.max())].set_index('metric')
    baseline = data.baseline_quarter.iloc[0]
    end = latest.quarter.iloc[0]

    def movement(metric):
        if metric not in latest.index:return 'unavailable at the latest snapshot'
        value = latest.loc[metric, 'index']
        return f'{value - 100:+.1f}%' if pd.notna(value) else 'unavailable at the latest snapshot'

    findings = [
        f"Changes from {baseline} to {end}: plans per 1,000 residents, {movement('funded_plans_per_1000')}; "
        f"mean annualised plan funding, {movement('mean_plan_funding')}.",
        f"Over the same period: mean plan utilisation, {movement('mean_plan_utilisation')}; "
        f"providers per 1,000 funded plans, {movement('providers_per_1000_plans')}.",
    ]
    changes = data.sort_values(['metric', 'quarter_end_date']).copy()
    changes['movement'] = changes.groupby('metric')['index'].diff()
    valid = changes.dropna(subset=['movement'])
    if valid.empty:
        findings.append('At least two consecutive reported snapshots are needed to compare snapshot-to-snapshot movement.')
    else:
        largest = valid.loc[valid.movement.abs().idxmax()]
        findings.append(f'The largest snapshot-to-snapshot movement was {largest.Measure}: '
                        f'{largest.movement:+.1f} index points, ending {largest.quarter}.')
    incomplete=[]
    for _,series in data.groupby('metric',sort=False):
        reported=int(series['index'].notna().sum())
        if reported<len(series):
            incomplete.append(f'{series.Measure.iloc[0]} ({reported} of {len(series)} snapshots reported)')
    if incomplete:
        findings.append('Incomplete histories: '+('; '.join(incomplete))+'. Gaps remain unavailable and do not establish a continuous trend.')
    return findings


def signal_findings(signals):
    if signals.empty:return ['No areas match this selection; no screening flags can be compared.']
    definitions=[
        ('Provider presence','provider decline alongside plan growth','Provider count fell while plans grew','No joint provider decline / plan growth'),
        ('Utilisation signal','below-national utilisation','Below national utilisation','At/above national utilisation'),
        ('Competition signal','above-peer concentration','Above area-peer median','At/below area-peer median'),
    ]
    counts={}
    available=0
    flag_count=pd.Series(0,index=signals.index)
    for field,label,flagged,unflagged in definitions:
        values=signals[field]
        flags=values.eq(flagged).fillna(False)
        counts[label]=int(flags.sum())
        flag_count=flag_count+flags.astype(int)
        available+=int(values.isin([flagged,unflagged]).sum())
    possible=3*len(signals)
    missing=possible-available
    coverage=f'{available} of {possible} screening observations are available.'
    if missing:coverage+=f' {missing} are unavailable; absence of evidence is not an unflagged result.'
    coverage+=' These observations do not measure quality, workforce availability or participant experience.'
    if available==0:return ['No screening observations are available for the selected areas.',coverage]
    most=max(counts.values())
    if most==0:
        statement=('None of the three screening flags is observed in the available data.' if missing
                   else 'None of the three screening flags is observed in the selected area.' if len(signals)==1
                   else f'None of the three screening flags is observed across the {len(signals)} selected areas.')
        return [statement,coverage]
    leaders=[name for name,count in counts.items() if count==most]
    coincident=signals.loc[flag_count.ge(2),'Service area']
    return [f"{len(coincident)} of {len(signals)} shown areas have at least two observed flags"+(f": {_names(coincident)}." if len(coincident) else '.'),
            f"The most frequent {'flag is' if len(leaders)==1 else 'flags are'} {_names(leaders)} ({most} areas for each listed flag).",
            coverage]


def scatter_findings(signals):
    data=signals.dropna(subset=['Top-ten payment share (%)','Other-area median top-ten share (%)','Utilisation (%)','National utilisation (%)'])
    if data.empty:return ['No areas have both comparable concentration and utilisation values. Missing values are omitted, not treated as zero.']
    combined=data.loc[data['Top-ten payment share (%)'].gt(data['Other-area median top-ten share (%)']) & data['Utilisation (%)'].lt(data['National utilisation (%)'])]
    concentrated=data.loc[data['Top-ten payment share (%)'].idxmax()]
    low=data.loc[data['Utilisation (%)'].idxmin()]
    findings=[f"{len(combined)} of {len(data)} plotted areas combine above-peer concentration with below-national utilisation"+(f": {_names(combined['Service area'])}." if len(combined) else '.'),
            f"{concentrated['Service area']} has the highest top-ten payment share in this selection ({concentrated['Top-ten payment share (%)']:.0f}%).",
            f"{low['Service area']} has the lowest utilisation in this selection ({low['Utilisation (%)']:.1f}%). These patterns are prompts for local investigation."]
    if len(data)<len(signals):findings.append(f'{len(signals)-len(data)} of {len(signals)} selected areas are omitted because comparable concentration or utilisation evidence is unavailable.')
    return findings


def _atlas_gap_movement(history,metric,fmt,reference):
    """Find widening gaps using consecutive quarters and verified observations."""
    if history is None or history.empty:return None
    data=history.copy()
    data['quarter_end_date']=pd.to_datetime(data.quarter_end_date)
    data=data.loc[data.get('_insight_verified',pd.Series(True,index=data.index)).fillna(False)]
    end=pd.to_datetime(history.quarter_end_date).max()
    prior=(end.to_period('Q')-1).end_time.normalize()
    recent=data.loc[data.quarter_end_date.eq(end)].dropna(subset=[metric,'_map_score'])
    before=data.loc[data.quarter_end_date.eq(prior)].dropna(subset=[metric,'_map_score'])
    pairs=recent.merge(before,on='ndis_service_area',suffixes=('_now','_prior'))
    if pairs.empty:return None
    same_side=pairs._map_score_now.mul(pairs._map_score_prior).gt(0)
    pairs['widening']=pairs._map_score_now.abs()-pairs._map_score_prior.abs()
    # One per cent of the typical observed level screens out rounding noise.
    minimum=max(.01,float(recent[metric].abs().median())*.01)
    candidates=pairs.loc[same_side & pairs.widening.ge(minimum)]
    if candidates.empty:return None
    row=candidates.sort_values(['widening','ndis_service_area'],ascending=[False,True]).iloc[0]
    side='above' if row['_map_score_now']>0 else 'below'
    provider_growth=metric=='provider_change_pct' and reference=='no change from the prior snapshot'
    if provider_growth:
        trend='growth' if side=='above' else 'decline'
        text=(f"Provider {trend} is accelerating in {row.ndis_service_area}: the recorded count changed by "
              f"{fmt(row[metric+'_now'],metric,True)} in {row.quarter_now}, compared with "
              f"{fmt(row[metric+'_prior'],metric,True)} in {row.quarter_prior}.")
    else:
        unit={'funded_plans_per_1000':' plans per 1,000 residents',
              'providers_per_1000_plans':' providers per 1,000 funded plans'}.get(metric,'')
        text=(f"Moving further {side} {reference}: {row.ndis_service_area}'s gap widened from "
              f"{fmt(row['_map_score_prior'],metric,True)} in {row.quarter_prior} to "
              f"{fmt(row['_map_score_now'],metric,True)}{unit} in {row.quarter_now}.")
    area=data.loc[data.ndis_service_area.eq(row.ndis_service_area)].sort_values('quarter_end_date',ascending=False)
    streak=0
    for record in area.itertuples(index=False,name=None):
        values=dict(zip(area.columns,record))
        expected=end.to_period('Q')-streak
        score=values['_map_score']
        if values['quarter_end_date'].to_period('Q')!=expected or pd.isna(score) or score*row['_map_score_now']<=0:break
        streak+=1
    if streak>=3:
        if provider_growth:
            direction='increased' if side=='above' else 'declined'
            text+=f' The recorded provider count has {direction} in each of these {streak} quarters.'
        else:text+=f' It has stayed {side} the reference for all {streak} recent comparable quarters.'
    if not provider_growth and side=='below' and row[metric+'_now']>row[metric+'_prior']:
        text+=' Its reported value increased, while the reference increased by more.'
    return text


def _atlas_joint_pattern(data,metric,fmt,reference):
    """Explain related observations using the selected benchmark throughout."""
    utilisation='_insight_gap_mean_plan_utilisation'
    funding='_insight_gap_mean_plan_funding'
    providers='_insight_gap_providers_per_1000_plans'
    if metric=='top10_payment_share_pct' and utilisation in data:
        complete=data.dropna(subset=[metric,'_map_score',utilisation])
        joint=complete.loc[complete._map_score.gt(0)&complete[utilisation].lt(0)]
        if not joint.empty:
            row=joint.sort_values(['_map_score','ndis_service_area'],ascending=[False,True]).iloc[0]
            return (f'High payment concentration and lower budget use coincide in {len(joint)} of {len(complete)} comparable areas. '
                    f'{row.ndis_service_area}, for example, has a top-ten share of {fmt(row[metric],metric)} and '
                    f'utilisation {abs(row[utilisation]):.1f} percentage points below {reference}. '
                    'This combination warrants checking service mix and whether funded supports are being delivered.')
    if metric in {'mean_plan_funding','mean_plan_utilisation'} and {funding,utilisation}.issubset(data):
        complete=data.dropna(subset=[funding,utilisation])
        joint=complete.loc[complete[funding].gt(0)&complete[utilisation].lt(0)]
        if not joint.empty:
            row=joint.sort_values([utilisation,'ndis_service_area']).iloc[0]
            return (f'Higher budgets coexist with lower utilisation in {len(joint)} of {len(complete)} comparable areas. '
                    f'{row.ndis_service_area} has mean funding {fmt(row[funding],"mean_plan_funding",True)} above '
                    f'{reference}, while utilisation is {abs(row[utilisation]):.1f} percentage points below it. '
                    'Budget size alone does not explain how much funding is used.')
    if metric=='funded_plans_per_1000' and providers in data:
        complete=data.dropna(subset=['_map_score',providers])
        joint=complete.loc[complete._map_score.gt(0)&complete[providers].lt(0)]
        if not joint.empty:
            row=joint.sort_values([providers,'ndis_service_area']).iloc[0]
            return (f'Higher plan density coincides with lower paid-provider density in {len(joint)} of {len(complete)} '
                    f'comparable areas. {row.ndis_service_area} has {fmt(row[metric],metric)} plans per 1,000 residents, '
                    f'and {fmt(row.providers_per_1000_plans,"providers_per_1000_plans")} providers per 1,000 plans. '
                    'The two measures point in different directions relative to the selected reference.')
    growth={'_insight_plan_growth_pct','_insight_provider_growth_pct','_insight_density_change_pct'}
    if metric in {'providers_per_1000_plans','provider_change_pct'} and growth.issubset(data):
        complete=data.dropna(subset=list(growth))
        joint=complete.loc[complete._insight_plan_growth_pct.gt(0)&complete._insight_density_change_pct.lt(-1)]
        if not joint.empty:
            row=joint.sort_values(['_insight_density_change_pct','ndis_service_area']).iloc[0]
            return (f'Provider activity is falling behind plan growth in {len(joint)} of {len(complete)} comparable areas. '
                    f'In {row.ndis_service_area}, plans changed by {row._insight_plan_growth_pct:+.1f}% and recorded '
                    f'providers by {row._insight_provider_growth_pct:+.1f}% since the previous quarter, reducing '
                    f'providers per 1,000 plans by {abs(row._insight_density_change_pct):.1f}%.')
    return None


def _atlas_scale_pattern(data,reference):
    """Distinguish a map's area counts from its funded-plan distribution."""
    if 'funded_plans_count' not in data:return None
    complete=data.dropna(subset=['funded_plans_count','_map_score'])
    complete=complete.loc[complete.funded_plans_count.gt(0)]
    if len(complete)<5:return None
    total=complete.funded_plans_count.sum()
    candidates=[]
    for side,mask in [('above',complete._map_score.gt(0)),('below',complete._map_score.lt(0))]:
        area_share=100*mask.mean()
        plan_share=100*complete.loc[mask,'funded_plans_count'].sum()/total
        if abs(plan_share-area_share)<10:continue
        size='larger' if plan_share>area_share else 'smaller'
        if reference=='no change from the prior snapshot':
            trend='increases' if side=='above' else 'decreases'
            candidates.append((abs(plan_share-area_share),
                f'Provider-count {trend} are concentrated in {size} districts: {int(mask.sum())} of '
                f'{len(complete)} areas ({area_share:.0f}%) recorded {trend}, and they contain '
                f'{plan_share:.0f}% of reported funded plans in those comparable areas.'))
            continue
        candidates.append((abs(plan_share-area_share),
            f'The {side}-reference pattern is concentrated in {size} districts: {int(mask.sum())} of '
            f'{len(complete)} areas ({area_share:.0f}%) are {side} {reference}, but they contain '
            f'{plan_share:.0f}% of reported funded plans in those comparable areas. '
            'Counting coloured districts alone gives a different picture of the scale.'))
    return max(candidates,key=lambda item:item[0])[1] if candidates else None


def atlas_findings(plot,metric,fmt,reference,*,history=None):
    """Prioritise supported divergence, joint patterns and geographic scale."""
    valid=plot.replace([np.inf,-np.inf],np.nan).dropna(subset=[metric,'_map_score'])
    if '_insight_verified' in valid:valid=valid.loc[valid._insight_verified.fillna(False)]
    if valid.empty:return ['No comparable values are available in this selection; an analytical finding cannot be supported.']
    candidates=[_atlas_gap_movement(history,metric,fmt,reference),
                _atlas_joint_pattern(valid,metric,fmt,reference),_atlas_scale_pattern(valid,reference)]
    findings=[text for text in candidates if text]
    if findings:return findings[:3]
    if len(valid)==1:
        row=valid.iloc[0]
        return [f'{row.ndis_service_area}: {fmt(row[metric],metric)}, with a difference of '
                f'{fmt(row["_map_score"],metric,True)} from {reference}. '
                'One area and one snapshot do not establish a wider pattern.']
    return ['The available comparison does not show a supported widening gap, joint-metric pattern or substantial difference between area counts and funded-plan shares. Inspect the values and history before drawing a stronger conclusion.']


def context_findings(table,value,group):
    numeric=pd.to_numeric(table[value],errors='coerce')
    valid=table.loc[numeric.notna()].copy();valid[value]=numeric.dropna()
    if valid.empty:return ['No numeric values are published for these groups. Suppressed or unavailable values are not plotted as zero.']
    high=valid.loc[valid[value].idxmax()];low=valid.loc[valid[value].idxmin()]
    money='AUD' in value
    def display(v):return f'${v:,.0f}' if money else f'{v:,.0f}'
    third=f'{len(valid)} groups have reported values; {len(table)-len(valid)} are suppressed or unavailable.'
    if 'Suppressed items' in table:third+=f" The totals exclude {int(table['Suppressed items'].sum())} suppressed item rows and may be lower bounds."
    elif value=='Providers':third+=' Providers can occur in several support classes; do not add the bars to count unique providers.'
    return [f"{high[group]} has the largest reported value ({display(high[value])}).",
            f"{low[group]} has the smallest reported value ({display(low[value])}).",third]


def projection_findings(row,metric,fmt):
    low,high=row.get('forecast_low',np.nan),row.get('forecast_high',np.nan)
    range_text=(f"The descriptive historical-error range is {fmt(low,metric)} to {fmt(high,metric)}; it is not a calibrated prediction interval."
                if pd.notna(low) and pd.notna(high) else 'No descriptive range is shown because fewer than three comparable evaluation origins are available.')
    return [f"The next projection is {fmt(row.forecast,metric)}, a change of {fmt(row.change,metric,True)} from the latest actual.",
            range_text,f"The applied baseline is {row.model}; {int(row.backtest_origins)} historical evaluation origins are available for this geography and measure."]


def comparison_findings(table,metric,fmt):
    if table.empty:return ['No service areas are selected; no projections can be compared.']
    valid=table.loc[table.change.notna()].copy()
    if valid.empty:return ['No comparable projected changes are available for the selected areas; missing projections are not unchanged values.']
    biggest=valid.loc[valid.change.abs().idxmax()]
    up=int(valid.change.gt(0).sum());down=int(valid.change.lt(0).sum())
    ranges=valid.forecast_low.notna()&valid.forecast_high.notna()
    overlap=(valid.latest_actual.between(valid.forecast_low,valid.forecast_high)&ranges).sum()
    findings=[f"{biggest.ndis_service_area} has the largest absolute projected change among the selected areas with reported projections ({fmt(biggest.change,metric,True)}).",
            f"Among {len(valid)} comparable areas, {up} increase, {down} decrease and {len(valid)-up-down} remain unchanged under these baselines.",
            f"Ranges are available for {int(ranges.sum())} of {len(table)} selected areas; {int(overlap)} ranges include the latest actual. This is descriptive, not a significance test."]
    if len(valid)<len(table):findings.append(f'{len(table)-len(valid)} selected areas have unavailable projected changes and are excluded from the direction counts.')
    return findings


def reconciliation_findings(data):
    if data.empty:return ['No national and allocated-area reconciliation values are available.']
    latest=data.loc[data['Snapshot date'].eq(data['Snapshot date'].max())]
    result=[]
    for metric,label in [('funded_plans_count','Funded plans'),('population_2025_erp','Population'),('service_area_payment_amount','Payments')]:
        rows=latest.loc[latest.Measure.eq(metric)]
        if rows.empty or pd.isna(rows.iloc[0]['Allocated share (%)']):result.append(f'{label}: a comparable national allocation share is unavailable.')
        else:
            row=rows.iloc[0]
            result.append(f"{label}: allocated areas account for {row['Allocated share (%)']:.2f}% of the latest national total; national minus allocated is {row['National minus areas']:,.0f}"+(' AUD.' if metric=='service_area_payment_amount' else '.'))
    return result
