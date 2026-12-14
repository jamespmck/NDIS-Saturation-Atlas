"""Population-composition remoteness for the retained NDIA LGA-2021 districts.

Every Census mesh-block population contributes once. Classification uses the
largest resident-population class, with full shares and coverage retained.
It is an area grouping, not an ABS classification of every district resident.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw/abs/asgs_remoteness_2021'
OUTPUT = ROOT / 'data/processed/service_area_remoteness_population_2021.csv'
DETAIL = OUTPUT.with_name('service_area_remoteness_population_detail_2021.csv')
AUDIT = ROOT / 'data/audits/remoteness_population_validation_2021.json'
MAPPING = ROOT / 'data/raw/ndia/service_district_to_lga_2021.csv'
CLASSES = ('Major Cities of Australia', 'Inner Regional Australia', 'Outer Regional Australia',
           'Remote Australia', 'Very Remote Australia')
SHARE_FIELDS = ('remoteness_share_major_cities', 'remoteness_share_inner_regional',
                'remoteness_share_outer_regional', 'remoteness_share_remote',
                'remoteness_share_very_remote')
ALLOCATION_PAGE = 'https://www.abs.gov.au/statistics/standards/australian-statistical-geography-standard-asgs/edition-3-july-2021-june-2026/access-and-downloads/allocation-files'
SOURCE_URLS = {
    'mesh_block_counts_2021.xlsx': 'https://www.abs.gov.au/census/guide-census-data/mesh-block-counts/2021/Mesh%20Block%20Counts%2C%202021.xlsx',
    'MB_2021_AUST.xlsx': ALLOCATION_PAGE + '/MB_2021_AUST.xlsx',
    'LGA_2021_AUST.xlsx': ALLOCATION_PAGE + '/LGA_2021_AUST.xlsx',
    'RA_2021_AUST.xlsx': ALLOCATION_PAGE + '/RA_2021_AUST.xlsx',
}
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def file_hash(path):
    digest = sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _codes(series):
    return series.astype('string').str.strip().str.replace(r'\.0$', '', regex=True)


def read_xlsx_subset(path, fields, *, census_tables=False):
    """Read selected columns without materialising millions of styled cells."""
    path = Path(path)
    fingerprint = file_hash(path)
    cache = path.with_suffix('.selected.parquet')
    receipt = path.with_suffix('.normalisation.json')
    spec = {'source_sha256': fingerprint, 'fields': list(fields), 'census_tables': census_tables,
            'parser': 'xlsx_selected_columns_v1'}
    if cache.exists() and receipt.exists() and json.loads(receipt.read_text()) == spec:
        return pd.read_parquet(cache)
    records = []
    with ZipFile(path) as archive:
        strings = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            with archive.open('xl/sharedStrings.xml') as source:
                for _, element in ET.iterparse(source, events=['end']):
                    if element.tag == NS + 'si':
                        strings.append(''.join(node.text or '' for node in element.iter(NS + 't')))
                        element.clear()
        relationships = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        targets = {item.get('Id'): item.get('Target') for item in relationships}
        workbook = ET.fromstring(archive.read('xl/workbook.xml'))
        for sheet in workbook.find(NS + 'sheets'):
            if census_tables and not sheet.get('name', '').startswith('Table '):
                continue
            relationship = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            target = targets[relationship]
            target = target.lstrip('/') if target.startswith('/') else str(PurePosixPath('xl') / target)
            columns = None
            with archive.open(target) as source:
                for _, row in ET.iterparse(source, events=['end']):
                    if row.tag != NS + 'row':
                        continue
                    values = {}
                    for cell in row:
                        if cell.tag != NS + 'c':
                            continue
                        column = re.sub(r'\d+', '', cell.get('r', ''))
                        if columns is not None and column not in columns:
                            continue
                        value = cell.find(NS + 'v')
                        text = value.text if value is not None else None
                        if cell.get('t') == 's' and text is not None:
                            text = strings[int(text)]
                        elif cell.get('t') == 'inlineStr':
                            text = ''.join(node.text or '' for node in cell.iter(NS + 't'))
                        values[column] = text
                    if columns is None:
                        headers = {str(value).strip(): column for column, value in values.items()}
                        if set(fields).issubset(headers):
                            columns = {headers[field]: field for field in fields}
                    elif values:
                        record = {field: values.get(column) for column, field in columns.items()}
                        # Footnotes in the Census workbook are not data rows.
                        key = 'MB_CODE_2021' if 'MB_CODE_2021' in fields else 'SA1_CODE_2021'
                        if record.get(key) and re.fullmatch(r'\d{11}', str(record[key])):
                            records.append(record)
                    row.clear()
    if not records:
        raise ValueError(f'No allocation/count records with required fields in {path.name}')
    frame = pd.DataFrame(records)
    frame.to_parquet(cache, index=False)
    receipt.write_text(json.dumps(spec, indent=2), encoding='utf-8')
    return frame


def _unique(frame, key, label):
    if frame[key].isna().any() or frame[key].duplicated().any():
        raise ValueError(f'{label} must have one non-missing record per {key}')


def build_remoteness(counts, mesh_sa1, mesh_lga, sa1_ra, district_mapping):
    counts = counts[['MB_CODE_2021', 'Person']].copy()
    mesh_sa1 = mesh_sa1[['MB_CODE_2021', 'SA1_CODE_2021']].copy()
    mesh_lga = mesh_lga[['MB_CODE_2021', 'LGA_CODE_2021', 'LGA_NAME_2021']].copy()
    sa1_ra = sa1_ra[['SA1_CODE_2021', 'RA_NAME_2021']].copy()
    for frame in (counts, mesh_sa1, mesh_lga, sa1_ra):
        for column in frame:
            if '_CODE_' in column:
                frame[column] = _codes(frame[column])
    counts['Person'] = pd.to_numeric(counts.Person, errors='raise')
    if counts.Person.isna().any() or (~np.isfinite(counts.Person)).any() or counts.Person.lt(0).any():
        raise ValueError('Census person counts must be finite, non-negative and complete')
    for frame, key, label in [(counts, 'MB_CODE_2021', 'Census counts'),
                              (mesh_sa1, 'MB_CODE_2021', 'Mesh-block SA1 allocation'),
                              (mesh_lga, 'MB_CODE_2021', 'Mesh-block LGA allocation'),
                              (sa1_ra, 'SA1_CODE_2021', 'SA1 remoteness allocation')]:
        _unique(frame, key, label)
    mapping = district_mapping[['RsdsInSrvcDstrctNm', 'LGACd2021', 'LGANm2021']].copy()
    mapping.columns = ['ndis_service_area', 'LGA_CODE_2021', 'mapping_lga_name']
    mapping['ndis_service_area'] = mapping.ndis_service_area.astype(str).str.strip()
    mapping['LGA_CODE_2021'] = _codes(mapping.LGA_CODE_2021)
    pseudo = mapping.mapping_lga_name.fillna('').str.casefold().str.contains(r'no usual address|migratory|offshore|shipping')
    mapping = mapping.loc[~pseudo & ~mapping.ndis_service_area.str.casefold().isin(['all', 'australia'])].copy()
    mapping = mapping.drop_duplicates(['ndis_service_area', 'LGA_CODE_2021'])
    _unique(mapping, 'LGA_CODE_2021', 'District/LGA mapping (overlapping districts are not replicated)')
    people = counts.merge(mesh_sa1, on='MB_CODE_2021', how='left', validate='one_to_one')
    people = people.merge(mesh_lga, on='MB_CODE_2021', how='left', validate='one_to_one')
    people = people.merge(sa1_ra, on='SA1_CODE_2021', how='left', validate='many_to_one')
    if len(people) != len(counts) or people.Person.sum() != counts.Person.sum():
        raise ValueError('Allocation joins changed the number of mesh blocks or resident total')
    unlinked = people.LGA_CODE_2021.isna() | people.SA1_CODE_2021.isna()
    if people.loc[unlinked, 'Person'].sum() > 0:
        raise ValueError('Positive resident population is missing a mesh-block LGA/SA1 allocation')
    people = people.merge(mapping[['ndis_service_area', 'LGA_CODE_2021']],
                          on='LGA_CODE_2021', how='left', validate='many_to_one')
    mapped_lgas = set(people.LGA_CODE_2021.dropna())
    missing_lgas = sorted(set(mapping.LGA_CODE_2021) - mapped_lgas)
    if missing_lgas:
        raise ValueError('District mapping contains LGAs absent from the ABS LGA-2021 allocation: ' + ', '.join(missing_lgas))
    assigned = people.loc[people.ndis_service_area.notna()].copy()
    assigned['class'] = assigned.RA_NAME_2021.where(assigned.RA_NAME_2021.isin(CLASSES), 'Unclassified')
    detail = assigned.groupby(['ndis_service_area', 'class'], as_index=False).agg(
        population_2021=('Person', 'sum'), mesh_blocks=('MB_CODE_2021', 'size'))
    records = []
    for area, group in detail.groupby('ndis_service_area', sort=True):
        by_class = group.set_index('class').population_2021
        total = float(group.population_2021.sum())
        unknown = float(by_class.get('Unclassified', 0))
        values = pd.Series({name: float(by_class.get(name, 0)) for name in CLASSES})
        ordered = values.sort_values(ascending=False, kind='stable')
        lead, runner = float(ordered.iloc[0]), float(ordered.iloc[1])
        status = 'validated_population_weighted_remoteness'
        category = ordered.index[0]
        note = 'Population-dominant 2021 Census remoteness class across the mapped whole LGAs.'
        if total <= 0:
            status, category, note = 'unavailable_no_resident_population', 'Not classified', 'No positive Census resident population.'
        elif lead <= 0 or lead - runner <= unknown:
            status, category, note = 'unavailable_ambiguous_population_class', 'Not classified', 'A tie or unclassified population could change the leading class.'
        shares = {field: float(values[name] / total) if total else np.nan
                  for name, field in zip(CLASSES, SHARE_FIELDS)}
        dominant_share = lead / total if total else np.nan
        if status.startswith('validated') and dominant_share < .5:
            note += ' The largest class is a plurality below 50%; this is a mixed area.'
        records.append({'ndis_service_area': area, 'remoteness_category': category,
                        'remoteness_benchmark_status': status,
                        'remoteness_basis': 'Population-weighted 2021 Census usual-resident counts; MB to SA1 to ABS RA2021, and MB to LGA2021 to NDIA service district; population-dominant class.',
                        'remoteness_population_2021': total,
                        'remoteness_unclassified_population_2021': unknown,
                        'remoteness_population_coverage': (total - unknown) / total if total else np.nan,
                        'remoteness_dominant_population_share': dominant_share,
                        'remoteness_majority_class': bool(dominant_share >= .5) if total else False,
                        'remoteness_reference_year': 2021, 'remoteness_geography_note': note, **shares})
    context = pd.DataFrame(records)
    totals = detail.groupby('ndis_service_area').population_2021.sum()
    detail['population_share'] = detail.population_2021 / detail.ndis_service_area.map(totals).replace(0, np.nan)
    audit = {'census_mesh_blocks': len(counts), 'joined_mesh_blocks': len(people),
             'census_usual_residents_2021': float(counts.Person.sum()),
             'assigned_residents_2021': float(assigned.Person.sum()),
             'unassigned_residents_2021': float(people.loc[people.ndis_service_area.isna(), 'Person'].sum()),
             'assigned_unclassified_residents_2021': float(assigned.loc[assigned['class'].eq('Unclassified'), 'Person'].sum()),
             'mapped_lgas': len(mapping), 'service_areas': len(context),
             'validated_service_areas': int(context.remoteness_benchmark_status.str.startswith('validated').sum()),
             'class_counts': context.remoteness_category.value_counts().to_dict(),
             'joins_preserve_population': True, 'overlapping_district_lgas': 0,
             'coverage_policy': 'Unknown residents remain in every area denominator. A class is withheld if unknown population could reverse the leader. Ties and no positive population are withheld.',
             'geography_policy': 'Whole LGA-2021 district approximation; Census 2021 composition is independent of the fixed 2025 ERP rate denominator.',
             'census_confidentiality_note': 'Published mesh-block counts are randomly adjusted by ABS. Their sum need not equal the separately published national Census total.',
             'mesh_block_count_note': 'There are 368,285 Australian mesh blocks. The 368,286 ABS total includes the special-purpose Outside Australia record.'}
    return context, detail, audit


def publish_remoteness_context():
    raw = {name: RAW / name for name in SOURCE_URLS}
    missing = [str(path.relative_to(ROOT)) for path in raw.values() if not path.exists()]
    if missing:
        raise FileNotFoundError('Required official remoteness inputs are absent: ' + ', '.join(missing))
    counts = read_xlsx_subset(raw['mesh_block_counts_2021.xlsx'], ['MB_CODE_2021', 'Person'], census_tables=True)
    mesh_sa1 = read_xlsx_subset(raw['MB_2021_AUST.xlsx'], ['MB_CODE_2021', 'SA1_CODE_2021'])
    mesh_lga = read_xlsx_subset(raw['LGA_2021_AUST.xlsx'], ['MB_CODE_2021', 'LGA_CODE_2021', 'LGA_NAME_2021'])
    sa1_ra = read_xlsx_subset(raw['RA_2021_AUST.xlsx'], ['SA1_CODE_2021', 'RA_NAME_2021'])
    mapping = pd.read_csv(MAPPING, dtype=str)
    context, detail, audit = build_remoteness(counts, mesh_sa1, mesh_lga, sa1_ra, mapping)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    context.to_csv(OUTPUT, index=False)
    detail.to_csv(DETAIL, index=False)
    audit['generated_at_utc'] = datetime.now(timezone.utc).isoformat()
    audit['sources'] = [{'path': path.relative_to(ROOT).as_posix(), 'url': SOURCE_URLS[name],
                         'sha256': file_hash(path), 'bytes': path.stat().st_size}
                        for name, path in raw.items()]
    audit['sources'].append({'path': MAPPING.relative_to(ROOT).as_posix(),
                             'url': 'https://dataresearch.ndis.gov.au/media/3218/download?attachment=',
                             'sha256': file_hash(MAPPING), 'bytes': MAPPING.stat().st_size})
    audit['output_sha256'] = file_hash(OUTPUT)
    audit['detail_sha256'] = file_hash(DETAIL)
    audit['builder_sha256'] = file_hash(Path(__file__))
    AUDIT.write_text(json.dumps(audit, indent=2), encoding='utf-8')
    OUTPUT.with_suffix('.provenance.json').write_text(json.dumps(audit, indent=2), encoding='utf-8')
    return context


def ensure_remoteness_context():
    receipt_path = OUTPUT.with_suffix('.provenance.json')
    if OUTPUT.exists() and DETAIL.exists() and receipt_path.exists():
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        paths = {ROOT / item['path']: item['sha256'] for item in receipt.get('sources', [])}
        if (len(paths) == 5 and all(path.exists() and file_hash(path) == digest for path, digest in paths.items())
                and receipt.get('output_sha256') == file_hash(OUTPUT)
                and receipt.get('detail_sha256') == file_hash(DETAIL)
                and receipt.get('builder_sha256') == file_hash(Path(__file__))):
            return pd.read_csv(OUTPUT)
    return publish_remoteness_context()


if __name__ == '__main__':
    result = publish_remoteness_context()
    print(result[['ndis_service_area', 'remoteness_category', 'remoteness_dominant_population_share']].to_string(index=False))
