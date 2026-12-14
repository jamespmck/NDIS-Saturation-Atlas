"""Inspectable supply-screening indicators from retained official snapshots.

No shortage, quality or workforce values are imputed. Separate breakdowns are
never summed together. Missing/suppressed values remain missing.
"""
from pathlib import Path
from functools import lru_cache
import hashlib
import json
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw/ndia'


def _number(values):
    return pd.to_numeric(values.astype('string').str.replace(',','',regex=False).str.replace('%','',regex=False),errors='coerce')


@lru_cache(maxsize=24)
def _read(path, fingerprint):
    return pd.read_csv(path,low_memory=False)


@lru_cache(maxsize=64)
def _source_digest(path, size, modified_ns):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _source(family,end,raw_dir=RAW):
    path=Path(raw_dir)/f'{family}_{pd.Timestamp(end).date().isoformat()}.csv'
    if not path.exists():return pd.DataFrame()
    stamp=path.stat()
    digest=_source_digest(str(path),stamp.st_size,stamp.st_mtime_ns)
    return _read(str(path),digest).copy()


def competition_evidence(end):
    """Only accept a reviewed, explicit long-form concentration contract.

    Raw provider-level payments are not available; do not derive HHI or top-ten
    shares from active provider counts. Unreviewed raw schema is kept separate.
    """
    path=ROOT/'data/published/provider_competition.csv'
    columns=['quarter_end_date','ndis_service_area','top10_payment_share_pct','source_url']
    if not path.exists():return pd.DataFrame(columns=columns)
    frame=pd.read_csv(path)
    if not set(columns).issubset(frame):return pd.DataFrame(columns=columns)
    frame=frame.loc[pd.to_datetime(frame.quarter_end_date).eq(pd.Timestamp(end)) & frame.support_class.eq('ALL')].copy()
    frame['top10_payment_share_pct']=_number(frame.top10_payment_share_pct).where(lambda x:x.between(0,100))
    if frame.ndis_service_area.duplicated().any():raise ValueError('Duplicate area competition records')
    return frame


def supply_signals(frame):
    latest=frame.loc[frame.quarter_end_date.eq(frame.quarter_end_date.max())]
    national=latest.loc[latest.geography_level.eq('National')].iloc[0]
    area=latest.loc[latest.geography_level.eq('NDIS service area')].copy()
    competition=competition_evidence(latest.quarter_end_date.max())
    share=competition.set_index('ndis_service_area').top10_payment_share_pct
    national_share=share.get('Australia',np.nan)
    ratio=national.funded_plans_count/national.active_provider_count_quarter if national.active_provider_count_quarter>0 else np.nan
    rows=[]
    for _,r in area.iterrows():
        prior_rows=frame.loc[frame.ndis_service_area.eq(r.ndis_service_area)&frame.quarter_end_date.lt(r.quarter_end_date)].sort_values('quarter_end_date')
        prior=prior_rows.iloc[-1] if len(prior_rows) else None
        providers=r.active_provider_count_quarter
        local_ratio=r.funded_plans_count/providers if providers>0 else np.nan
        presence=prior is not None and pd.notna(providers) and pd.notna(prior.active_provider_count_quarter) and pd.notna(prior.funded_plans_count) and pd.notna(r.funded_plans_count)
        util=pd.notna(r.mean_plan_utilisation) and pd.notna(national.mean_plan_utilisation)
        local_share=share.get(r.ndis_service_area,np.nan)
        peer_shares=share.drop(index=['Australia',r.ndis_service_area],errors='ignore').dropna()
        peer_median=peer_shares.median() if len(peer_shares)>=5 else np.nan
        comp=pd.notna(local_share) and pd.notna(peer_median)
        presence_flag=bool(providers<prior.active_provider_count_quarter and r.funded_plans_count>prior.funded_plans_count) if presence else False
        util_flag=bool(r.mean_plan_utilisation<national.mean_plan_utilisation) if util else False
        comp_flag=bool(local_share>peer_median) if comp else False
        provider_change=(providers/prior.active_provider_count_quarter-1)*100 if presence and prior.active_provider_count_quarter>0 else np.nan
        plan_change=(r.funded_plans_count/prior.funded_plans_count-1)*100 if presence and prior.funded_plans_count>0 else np.nan
        rows.append({'Service area':r.ndis_service_area,'State':r.state_acronym,
            'Observed flags':sum([presence_flag,util_flag,comp_flag]),
            'Provider presence':('Provider count fell while plans grew' if presence_flag else 'No joint provider decline / plan growth') if presence else 'Insufficient comparable history',
            'Utilisation signal':('Below national utilisation' if util_flag else 'At/above national utilisation') if util else 'Unavailable',
            'Competition signal':('Above area-peer median' if comp_flag else 'At/below area-peer median') if comp else 'Not yet available',
            'Evidence available':f'{sum([presence,util,comp])}/3 screening measures; quality/workforce absent',
            'Provider change (%)':provider_change,'Funded-plan change (%)':plan_change,
            'Utilisation difference (pp)':r.mean_plan_utilisation-national.mean_plan_utilisation if util else np.nan,
            'Concentration difference (pp)':local_share-peer_median if comp else np.nan,
            'Previous snapshot':str(prior.quarter) if prior is not None else 'Unavailable',
            'Snapshot':str(r.quarter),'Funded plans':r.funded_plans_count,'Active registered providers':providers,
            'All plans per agency-payment registered provider (mixed scope, not caseload)':local_ratio,'National mixed-scope ratio':ratio,
            'Utilisation (%)':r.mean_plan_utilisation,'National utilisation (%)':national.mean_plan_utilisation,
            'Top-ten payment share (%)':local_share,'National top-ten share (%)':national_share,'Other-area median top-ten share (%)':peer_median,
            'Quality':'Not measured','Workforce availability':'Not measured','Workforce capability':'Not measured',
            'Interpretation':'Screening flags only; not a validated shortage rating. Provider counts overlap between areas.'})
    return pd.DataFrame(rows).sort_values('Service area').reset_index(drop=True)


@lru_cache(maxsize=4)
def _published_context(path,fingerprint):
    records=json.loads(Path(path).read_text(encoding='utf-8'))
    return {(r['area'],r['snapshot']):r['tables'] for r in records}


def _payment_breakdowns(payments, area, end):
    """Disjoint age/disability slices; never add state or support subtotals."""
    from src.update_ndis_master import _normalise_area

    titles = {
        'SuppClass': ('Support class', 'Payments by support class (preceding 12 months)'),
        'SuppCatNm': ('Support category', 'Payments by support category (preceding 12 months)'),
    }
    empty = {title: pd.DataFrame() for _, title in titles.values()}
    required = {'RsdsInStateCd', 'RsdsInSrvcDstrctNm', 'NDISDsbltyGrpNm', 'NDIAAgeBnd',
                'SuppClass', 'SuppCatNm', 'SuppItemNmbr', 'PmtAmt'}
    if not required.issubset(payments):
        return empty
    base = payments.loc[_normalise_area(payments.RsdsInSrvcDstrctNm).eq(area)
                        & payments.NDISDsbltyGrpNm.eq('ALL') & payments.NDIAAgeBnd.eq('ALL')].copy()
    if 'RprtDt' in base:
        base = base.loc[pd.to_datetime(base.RprtDt, errors='coerce').eq(pd.Timestamp(end))]
    # Prefer an explicit all-state service-area slice if supplied. Otherwise
    # accept exactly one state; ambiguous cross-state rows are not summed.
    if base.RsdsInStateCd.eq('ALL').any():
        base = base.loc[base.RsdsInStateCd.eq('ALL')]
    elif base.RsdsInStateCd.nunique(dropna=False) != 1:
        return empty
    items = base.loc[base.SuppItemNmbr.ne('ALL') & base.SuppClass.ne('ALL') & base.SuppCatNm.ne('ALL')].copy()
    # "Self Managed" is a published item label repeated across disjoint
    # categories. Only repeated class/category/item keys are ambiguous.
    duplicate_items = items.duplicated(['SuppClass', 'SuppCatNm', 'SuppItemNmbr'], keep=False).any()
    output = {}
    for group, (label, title) in titles.items():
        aggregate = base.loc[base.SuppItemNmbr.eq('ALL') & base[group].ne('ALL') & base.SuppClass.ne('ALL')]
        if group == 'SuppClass':
            aggregate = aggregate.loc[aggregate.SuppCatNm.eq('ALL')]
        if 'SuppItemDesc' in aggregate:
            aggregate = aggregate.loc[aggregate.SuppItemDesc.eq('ALL')]
        if not aggregate.empty:
            if aggregate[group].duplicated().any():
                output[title] = pd.DataFrame()  # Conflicting published totals require review.
                continue
            amounts = _number(aggregate.PmtAmt)
            output[title] = pd.DataFrame({label: aggregate[group], 'Payments (AUD)': amounts,
                'Published amount': aggregate.PmtAmt, 'Suppressed published rows': amounts.isna().astype(int),
                'Basis': 'Published support subtotal; suppressed amounts remain unavailable'}).reset_index(drop=True)
        elif not items.empty and not duplicate_items:
            selected = items.loc[items[group].notna()].copy()
            selected['_payment'] = _number(selected.PmtAmt)
            selected['_suppressed'] = selected._payment.isna().astype(int)
            table = selected.groupby(group, as_index=False).agg(**{
                'Payments (AUD, reported items)': ('_payment', lambda values: values.sum(min_count=1)),
                'Reported items': ('_payment', 'count'), 'Suppressed items': ('_suppressed', 'sum'),
            }).rename(columns={group: label})
            table['Basis'] = 'Reported item sum; lower bound where suppressed; preceding 12 months'
            output[title] = table
        else:
            output[title] = pd.DataFrame()
    return output


def _present_context(tables):
    """Use readable display labels while retaining published labels for inspection."""
    output={}
    for title,table in tables.items():
        table=table.copy()
        if 'Group' in table:
            if 'primary disability' in title.lower():
                missing=table.Group.eq('DsbltyGrp_Missing')
                if missing.any():
                    table['Published group']=table.Group
                    table.loc[missing,'Group']='Primary disability not reported'
            elif 'age band' in title.lower():
                order=pd.to_numeric(table.Group.astype(str).str.extract(r'^(\d+)',expand=False),errors='coerce')
                table=table.assign(_age_start=order).sort_values('_age_start',kind='stable',na_position='last').drop(columns='_age_start')
        output[title]=table.reset_index(drop=True)
    return output


def support_evidence(area,end,*,use_published=True,raw_dir=RAW):
    path=ROOT/'data/published/service_area_context.json'
    if use_published and path.exists():
        context=_published_context(str(path),hashlib.sha256(path.read_bytes()).hexdigest())
        tables=context.get((area,str(pd.Timestamp(end).date())))
        if tables is not None:return _present_context({name:pd.DataFrame(rows) for name,rows in tables.items()})
    output={}
    plans=_source('participant_plan_budgets',end,raw_dir)
    if not plans.empty:
        base=plans.loc[plans.StateCd.eq('ALL')&plans.SrvcDstrctNm.eq(area)&plans.SuppClass.eq('ALL')]
        for dimension,other,title in [('DsbltyGrpNm','AgeBnd','Funded plans by primary disability group'),('AgeBnd','DsbltyGrpNm','Funded plans by age band')]:
            d=base.loc[base[other].eq('ALL')&base[dimension].ne('ALL')].copy()
            output[title]=pd.DataFrame({'Group':d[dimension],'Funded plans':_number(d.ActvPrtcpnt),'Mean annualised funding (AUD)':_number(d.AvgAnlsdCmtdSuppBdgt),'Published count':d.ActvPrtcpnt})
    payments=_source('payments',end,raw_dir)
    if not payments.empty:
        output.update(_payment_breakdowns(payments, area, end))
    providers=_source('active_providers',end,raw_dir)
    if not providers.empty:
        d=providers.loc[providers.StateCd.eq('ALL')&providers.SrvcDstrctNm.eq(area)&providers.DsbltyGrpNm.eq('ALL')&providers.AgeBnd.eq('ALL')&providers.SuppClass.ne('ALL')].copy()
        output['Active registered providers by support class (overlapping)']=pd.DataFrame({'Support class':d.SuppClass,'Providers':_number(d.PrvdrCnt),'Published count':d.PrvdrCnt})
    return _present_context(output or {'Support and participant breakdowns':pd.DataFrame()})
