"""Restore retained O/Q quarterly evidence without inventing absent measures."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import numpy as np
import pandas as pd

METRICS=('funded_plans_count','mean_plan_funding','mean_plan_utilisation')


def _number(value):
    if value is None:return np.nan
    text=str(value).strip().replace(',','').replace('$','').replace('%','')
    if not text or text.startswith('<') or text.lower() in {'n/a','na','none'}:return np.nan
    try:return float(text)
    except ValueError:return np.nan


def _area(value,valid_areas):
    text=re.sub(r'\s+',' ',str(value or '')).strip()
    if text.lower() in {'total','national total','national','australia'}:return 'Australia'
    if re.match(r'^TAS\s*-\s*',text):
        text='TAS '+re.sub(r'^TAS\s*-\s*','',text)
    text=re.sub(r'^(?:NSW|VIC|QLD|WA|SA|TAS|ACT|NT)\s*-\s*','',text)
    text={'Hume/Moreland':'Hume Moreland','Australian Capital Territory':'ACT'}.get(text,text)
    return text if text in valid_areas else None


def _table(path,sheet,required):
    # NDIA archives contain both Strict and Transitional OOXML. Read their
    # declared XML relationships directly; retain original bytes and hashes.
    local=lambda element:element.tag.rsplit('}',1)[-1]
    with ZipFile(path) as archive:
        workbook=ET.fromstring(archive.read('xl/workbook.xml'))
        sheets={element.attrib['name']:next(value for key,value in element.attrib.items() if key.endswith('}id')) for element in workbook.iter() if local(element)=='sheet'}
        name=sheet if sheet in sheets else f'Table {path.name[0]}.{sheet[-1]}'
        if name not in sheets:raise ValueError(f'{path.name}: required worksheet {name} is absent')
        relationships=ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        target=next(element.attrib['Target'] for element in relationships if element.attrib.get('Id')==sheets[name])
        target=target.lstrip('/') if target.startswith('/') else 'xl/'+target
        strings=[]
        if 'xl/sharedStrings.xml' in archive.namelist():
            strings=[''.join(element.text or '' for element in item.iter() if local(element)=='t') for item in ET.fromstring(archive.read('xl/sharedStrings.xml'))]
        styles=ET.fromstring(archive.read('xl/styles.xml'))
        formats={9:'0%',10:'0.00%'}
        formats.update({int(element.attrib['numFmtId']):element.attrib['formatCode'] for element in styles.iter() if local(element)=='numFmt'})
        xfs=next(element for element in styles if local(element)=='cellXfs')
        style_formats=[formats.get(int(element.attrib.get('numFmtId',0)),'') for element in xfs]
        rows=[];percentages={};numbers=[]
        for row in ET.fromstring(archive.read(target)).iter():
            if local(row)!='row' or int(row.attrib.get('r',0))>500:continue
            values=[None]*64
            for cell in row:
                if local(cell)!='c':continue
                letters=re.match(r'[A-Z]+',cell.attrib['r']).group()
                column=0
                for letter in letters:column=column*26+ord(letter)-64
                if column>64:continue
                column-=1;kind=cell.attrib.get('t')
                raw=next((element.text for element in cell if local(element)=='v'),None)
                if kind=='s':value=strings[int(raw)] if raw is not None else None
                elif kind=='inlineStr':value=''.join(element.text or '' for element in cell.iter() if local(element)=='t')
                elif kind=='str':value=raw
                else:
                    try:value=float(raw) if raw is not None else None
                    except (TypeError,ValueError):value=raw
                values[column]=value
                if isinstance(value,(int,float)):
                    percentages[(len(rows),column)]='%' in style_formats[int(cell.attrib.get('s',0))]
            rows.append(values);numbers.append(int(row.attrib['r']))
        for i,row in enumerate(rows[:12]):
            columns={re.sub(r'\s+',' ',str(value)).strip().casefold():j for j,value in enumerate(row) if value is not None}
            if all(name in columns for name in required):
                column=columns[required[0]]
                numeric_row=next((j for j in range(i+1,len(rows)) if isinstance(rows[j][column],(int,float))),None)
                percentage=percentages.get((numeric_row,column),False)
                return rows[i+1:],columns,numbers[i+1:],percentage,str(rows[0][0] or '')
        raise ValueError(f'{path.name}/{name}: historical table schema was not recognised')


def historical_supplement_rows(raw_dir:Path,valid_areas:set[str]):
    directory=Path(raw_dir)/'historical_supplements'
    manifest=directory/'source_receipts.json'
    if not manifest.exists():return pd.DataFrame(),{}
    receipts={row['file_name']:row for row in json.loads(manifest.read_text(encoding='utf-8'))}
    files=sorted(directory.glob('O_*.xlsx'))
    records=[];checks=[]
    for path in files:
        end=pd.Timestamp(path.stem[2:]);utilisation=directory/f'Q_{end:%Y-%m-%d}.xlsx'
        if not utilisation.exists():continue
        for source in [path,utilisation]:
            receipt=receipts.get(source.name,{})
            if (not receipt.get('source_url','').startswith('https://dataresearch.ndis.gov.au/media/')
                    or receipt.get('reference_period_end')!=str(end.date())
                    or hashlib.sha256(source.read_bytes()).hexdigest()!=receipt.get('sha256')):
                raise ValueError(f'{source.name}: official historical receipt/checksum mismatch')
        values={};reference_notes=[]
        specifications=[(path,'Table1','total active participants','funded_plans_count'),
                        (path,'Table2','average annualised committed supports','mean_plan_funding'),
                        (utilisation,'Table1','total (total)','mean_plan_utilisation')]
        for source,sheet,heading,metric in specifications:
            rows,columns,row_numbers,percentage,title=_table(source,sheet,[heading])
            if metric=='mean_plan_utilisation' and not percentage:
                raise ValueError(f'{source.name}: utilisation percentage-cell units were not verified')
            declared_month=re.search(r'\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b',title,re.I)
            conflict=bool(declared_month and pd.Timestamp(f'{declared_month[1]} 1 {declared_month[2]}').to_period('M')!=end.to_period('M'))
            if conflict:reference_notes.append({'source_file':source.name,'table_title':title,'status':'withheld_conflicting_reference_month'})
            seen={}
            for number,row in zip(row_numbers,rows):
                area=_area(row[0],valid_areas)
                if area is None:continue
                value=_number(row[columns[heading]])
                if conflict:value=np.nan
                if metric=='mean_plan_utilisation' and pd.notna(value):
                    # These official workbook cells store proportions with a
                    # percentage number format; convert once, never by magnitude.
                    value*=100
                if pd.notna(value) and (value<0 or (metric=='mean_plan_utilisation' and value>100)):
                    raise ValueError(f'{source.name}: impossible {metric} for {area}')
                if metric=='funded_plans_count' and pd.notna(value) and value%1:
                    raise ValueError(f'{source.name}: non-integral participant count')
                if area in seen and area!='ACT':
                    raise ValueError(f'{source.name}: ambiguous duplicate service district {area}')
                # O tables repeat ACT first as a state total, then as its
                # constituent service district. Retain the latter district row.
                seen[area]=number
                record=values.setdefault(area,{'quarter_end_date':end,'ndis_service_area':area})
                record[metric]=value
                record[metric+'_source_status']=(f'official_retained_supplement:{source.name}#{sheet}:row{number}' if pd.notna(value) else
                                                'unavailable_conflicting_reference_month' if conflict else 'unavailable_official_supplement_cell')
        national=values.get('Australia',{})
        if any(pd.isna(national.get(metric)) for metric in METRICS if national.get(metric+'_source_status')!='unavailable_conflicting_reference_month'):
            raise ValueError(f'{end.date()}: explicit national historical references are incomplete')
        for area,row in values.items():
            fy=end.year if end.month>=7 else end.year-1
            fq={9:1,12:2,3:3,6:4}[end.month]
            row.update(quarter=f'FY{fy}-{str(fy+1)[-2:]} Q{fq}',financial_year=f'FY{fy}-{str(fy+1)[-2:]}',
                       financial_year_quarter=fq,calendar_year=end.year,calendar_quarter=end.quarter,
                       geography_level='National' if area=='Australia' else 'NDIS service area',
                       state_acronym='AU' if area=='Australia' else pd.NA,
                       source_period_end_date=end,source_release_date=pd.NA,
                       source_status='Official retained historical supplements O/Q',
                       payment_data_status='unavailable_historical_payment_source',
                       active_provider_count_quarter=np.nan,service_area_payment_amount=np.nan,
                       active_provider_count_quarter_source_status='unavailable_historical_provider_source',
                       service_area_payment_amount_source_status='unavailable_historical_payment_source')
            records.append(row)
        checks.append({'quarter_end_date':str(end.date()),'areas':len(values)-1,
                       'explicit_national_reference':True,'source_files':[path.name,utilisation.name],'reference_notes':reference_notes})
    result=pd.DataFrame(records)
    if not result.empty and result.duplicated(['quarter_end_date','ndis_service_area']).any():raise ValueError('Duplicate restored historical area/quarter')
    return result,{'source_manifest':str(manifest),'quarters':checks,'rows':len(result),
                   'scope':'Plans, rounded annualised funding and reported utilisation only. Providers/payments are not inferred. ACT state totals are excluded in favour of the following district row.'}


def merge_historical_supplements(current:pd.DataFrame,historical:pd.DataFrame):
    if historical.empty:return current
    keys=['quarter','ndis_service_area']
    observed=current.set_index(keys);older=historical.set_index(keys)
    result=pd.concat([older.loc[~older.index.isin(observed.index)],observed],sort=False)
    shared=observed.index.intersection(older.index)
    for metric in METRICS:
        status=metric+'_source_status'
        replace=observed.loc[shared,status].fillna('').isin(['inherited_seed_unverified','unavailable_in_seed','unavailable_source_family'])
        replace&=older.loc[shared,metric].notna()
        selected=shared[replace]
        result.loc[selected,[metric,status]]=older.loc[selected,[metric,status]]
    return result.reset_index()
