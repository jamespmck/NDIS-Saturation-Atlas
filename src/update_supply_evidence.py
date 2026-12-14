"""Refresh official top-ten payment concentration without inventing capacity."""
from pathlib import Path
from datetime import datetime, timezone
import json
import hashlib
import tempfile
from urllib.request import Request,urlopen
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
URL='https://dataresearch.ndis.gov.au/media/4231/download?attachment='
RULES_URL='https://dataresearch.ndis.gov.au/media/4259/download?attachment='


def publish_competition(raw_path):
    raw_path=Path(raw_path)
    data=pd.read_csv(raw_path)
    required={'RprtDt','StateCd','SrvcDstrctNm','SuppClass','PymntShareOfTop10','PymntBnd'}
    if not required.issubset(data):raise ValueError('Market concentration schema changed; review required')
    national=data.StateCd.eq('ALL')&data.SrvcDstrctNm.eq('ALL')
    area=data.SrvcDstrctNm.ne('ALL')&data.StateCd.ne('ALL')
    result=data.loc[national|area].copy()
    result['quarter_end_date']=pd.to_datetime(result.RprtDt,format='%d%b%Y',errors='raise')
    result['ndis_service_area']=result.SrvcDstrctNm.str.split('~').str[0].where(~national,'Australia')
    result['ndis_service_area']=result.ndis_service_area.replace({'Caboolture-Strathpine':'Caboolture/Strathpine','Barossa  Light and Lower North':'Barossa, Light and Lower North'})
    result=result.loc[~result.ndis_service_area.isin(['Other','Missing','Region_Missing','State_Missing'])].copy()
    canonical=pd.read_csv(ROOT/'data/published/master_ndis_service_area_quarter.csv')
    states=canonical.drop_duplicates('ndis_service_area',keep='last').set_index('ndis_service_area').state_acronym
    expected_state=result.ndis_service_area.map(states)
    result=result.loc[result.ndis_service_area.eq('Australia') | result.StateCd.eq(expected_state)].copy()
    result['top10_payment_share_pct']=pd.to_numeric(result.PymntShareOfTop10.str.rstrip('%'),errors='coerce')
    if not result.top10_payment_share_pct.dropna().between(0,100).all():raise ValueError('Invalid concentration shares')
    result['support_class']=result.SuppClass
    result['source_url']=URL
    result['rules_url']=RULES_URL
    # Rule: six months of supports, three-month lag, direct provider payments only.
    result['support_period_end']=result.quarter_end_date-pd.offsets.QuarterEnd()
    result['support_period_start']=result.support_period_end-pd.DateOffset(months=6)+pd.Timedelta(days=1)
    result['scope']='Direct-to-provider payments; six months of supports with three-month lag; canonical home-state slice only'
    result['payment_band']=result.PymntBnd
    keys=['quarter_end_date','ndis_service_area','support_class']
    ambiguous=result.duplicated(keys,keep=False)
    omitted_ambiguous_rows=int(ambiguous.sum())
    # Historical aliases sometimes coexist with different shares. Neither is
    # selected arbitrarily, averaged or summed; keep raw evidence for review.
    result=result.loc[~ambiguous].copy()
    columns=keys+['StateCd','top10_payment_share_pct','support_period_start','support_period_end','scope','payment_band','source_url','rules_url']
    dest=ROOT/'data/published/provider_competition.csv'
    with tempfile.NamedTemporaryFile(dir=dest.parent,suffix='.csv',delete=False) as handle:temporary=Path(handle.name)
    result[columns].sort_values(keys).to_csv(temporary,index=False)
    temporary.replace(dest)
    manifest={'source_url':URL,'rules_url':RULES_URL,'retrieved_utc':datetime.now(timezone.utc).isoformat(),'sha256':hashlib.sha256(raw_path.read_bytes()).hexdigest(),'rows':len(result),'omitted_ambiguous_historical_rows':omitted_ambiguous_rows,'latest_snapshot':str(result.quarter_end_date.max().date())}
    (ROOT/'data/published/provider_competition.provenance.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    return result


def refresh_competition():
    destination=ROOT/'data/raw/ndia/market_concentration.csv'
    request=Request(URL,headers={'User-Agent':'NDIS-Plans-and-Provider-Atlas/1.0'})
    with urlopen(request,timeout=30) as response:content=response.read()
    with tempfile.NamedTemporaryFile(dir=destination.parent,suffix='.csv',delete=False) as handle:
        handle.write(content);temporary=Path(handle.name)
    # Validate and publish before replacing the retained source.
    publish_competition(temporary)
    temporary.replace(destination)


def publish_support_context(raw_dir=None):
    """Publish retained support/age/disability slices for deployments without raw files."""
    from app.ndis_supply import support_evidence
    raw_dir=Path(raw_dir) if raw_dir is not None else ROOT/'data/raw/ndia'
    master=pd.read_csv(ROOT/'data/published/master_ndis_service_area_quarter.csv')
    records=[]
    for snapshot,rows in master.loc[master.geography_level.eq('NDIS service area')].groupby('quarter_end_date'):
        if not (raw_dir/f'participant_plan_budgets_{snapshot}.csv').exists():continue
        for area in sorted(rows.ndis_service_area.unique()):
            tables=support_evidence(area,snapshot,use_published=False,raw_dir=raw_dir)
            records.append({'area':area,'snapshot':snapshot,'tables':{name:json.loads(table.to_json(orient='records')) for name,table in tables.items()}})
    destination=ROOT/'data/published/service_area_context.json'
    existing=json.loads(destination.read_text(encoding='utf-8')) if destination.exists() else []
    combined={(r['area'],r['snapshot']):r for r in existing}
    combined.update({(r['area'],r['snapshot']):r for r in records})
    records=[combined[key] for key in sorted(combined)]
    with tempfile.NamedTemporaryFile(dir=destination.parent,suffix='.json',delete=False) as handle:temporary=Path(handle.name)
    temporary.write_text(json.dumps(records,ensure_ascii=True,separators=(',',':'))+'\n',encoding='utf-8')
    temporary.replace(destination)
    return len(records)


if __name__=='__main__':refresh_competition()
