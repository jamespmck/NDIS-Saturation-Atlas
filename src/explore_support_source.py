"""Normalise genuine NDIA Explore exports without changing their measurement basis.

Only the three ``by Total`` sheets are joined. Category, state and national
aggregates are never summed into service districts. Suppression tokens remain
inspectable beside missing numeric values. This module performs no acquisition.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re

from openpyxl import load_workbook
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / 'data/published/master_ndis_service_area_quarter.csv'
PROVIDER_RECEIPT = ROOT / 'data/raw/ndia/explore_support_coordination_national.provenance.json'
SOURCE_URL = 'https://dataresearch.ndis.gov.au/explore-data'
CATEGORY = 'Capacity Building - Support Coordination'
PROVIDER_SCOPE = 'explore_six_month_all_management_scope_distinct_from_canonical_registered_quarter'
METRICS = {
    'ActPrtpnt by Total': {
        'Active participants': 'active_participants_end_selected_period',
        'Average committed support': 'average_committed_support_6m_aud',
        'Average payments': 'average_payments_reported_aud',
    },
    'Market by Total': {
        'Payments': 'payments_exposure_aud',
        'Committed supports': 'committed_supports_exposure_aud',
        'Utilisation': 'utilisation_exposure_pct',
        'Market concentration': 'top10_payment_share_exposure_pct',
    },
    'Provider by Total': {
        'Active provider': 'active_providers_reported_count',
        'Participants per provider': 'participants_per_provider_exported',
    },
}
NATIONAL_COLUMNS = [
    'quarter', 'quarter_end_date', 'geography_level', 'ndis_service_area', 'support_category',
    'active_participants_end_selected_period', 'average_committed_support_6m_aud',
    'average_payments_reported_aud', 'payments_exposure_aud', 'committed_supports_exposure_aud',
    'utilisation_exposure_pct', 'top10_payment_share_exposure_pct', 'active_providers_reported_count',
    'provider_count_compatibility_status', 'participants_per_provider_exported',
    'participants_per_provider_status', 'exposure_months', 'exposure_start_date',
    'exposure_end_date', 'exposure_alignment_status', 'source_scope',
]
KEYS = ['quarter', 'ndis_service_area', 'support_category']
STATES = {'nsw', 'vic', 'qld', 'sa', 'wa', 'tas', 'nt', 'new south wales', 'victoria',
          'queensland', 'south australia', 'western australia', 'tasmania', 'northern territory'}
NATIONAL_NAMES = {'all', 'all australia', 'australia'}
DISTRICT_HEADERS = {'service district', 'service district name', 'ndis service district',
                    'ndis service area', 'service area', 'service area name'}
# Observed in the retained official local_013 and local_022 workbooks. Do not apply broad
# punctuation replacements to geography identifiers.
REVIEWED_DISPLAY_ALIASES = {
    'Caboolture-Strathpine, QLD': ('Caboolture/Strathpine', 'QLD'),
    'Barossa  Light and Lower North, SA': ('Barossa, Light and Lower North', 'SA'),
}


def _text(value) -> str:
    return '' if value is None or pd.isna(value) else str(value).strip()


def _label(value) -> str:
    return ' '.join(_text(value).split()).casefold()


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current_service_areas(canonical_path: Path = CANONICAL) -> list[str]:
    """Use current published local labels, excluding historical-only geographies."""
    frame = pd.read_csv(canonical_path, usecols=['quarter_end_date', 'geography_level', 'ndis_service_area'])
    latest = frame.quarter_end_date.max()
    return sorted(frame.loc[frame.quarter_end_date.eq(latest)
                            & frame.geography_level.eq('NDIS service area'), 'ndis_service_area'].unique())


def _current_geography_aliases(canonical_path: Path, areas: list[str]) -> dict[str, str]:
    """Recognise the portal's observed ``district, STATE`` display labels.

    Only current area/state pairs present in the canonical geography are allowed;
    arbitrary comma suffixes or wrong states are not stripped.
    """
    frame = pd.read_csv(canonical_path, usecols=['quarter_end_date', 'geography_level',
                                               'ndis_service_area', 'state_acronym'])
    frame = frame.loc[frame.quarter_end_date.eq(frame.quarter_end_date.max())
                      & frame.geography_level.eq('NDIS service area') & frame.ndis_service_area.isin(areas)]
    if frame.groupby('ndis_service_area').state_acronym.nunique().gt(1).any():
        raise ValueError('Canonical current geography has contradictory state assignments')
    aliases = {_label(f'{row.ndis_service_area}, {row.state_acronym}'): row.ndis_service_area
               for row in frame.itertuples() if pd.notna(row.state_acronym)}
    for source, (area, state) in REVIEWED_DISPLAY_ALIASES.items():
        if aliases.get(_label(f'{area}, {state}')) == area:
            aliases[_label(source)] = area
    return aliases


def _quarter(value) -> tuple[str, str]:
    value = _text(value)
    match = re.fullmatch(r'Q([1-4])\s+FY(\d{2}|\d{4})/(\d{2}|\d{4})', value, re.I)
    if match:
        q, start, end = match.groups()
    else:
        match = re.fullmatch(r'FY(\d{4})-(\d{2}|\d{4})\s+Q([1-4])', value, re.I)
        if not match:
            raise ValueError(f'Unrecognised official financial-quarter label: {value!r}')
        start, end, q = match.groups()
    start = int(start) + (2000 if len(start) == 2 else 0)
    end = int(end) + (start // 100 * 100 if len(end) == 2 else 0)
    if end != start + 1:
        raise ValueError(f'Invalid financial year: {value!r}')
    q = int(q)
    month, day = {1: (9, 30), 2: (12, 31), 3: (3, 31), 4: (6, 30)}[q]
    year = start if q < 3 else end
    return f'FY{start}-{str(end)[-2:]} Q{q}', f'{year:04d}-{month:02d}-{day:02d}'


def _number(value, metric: str, number_format: str = '') -> tuple[float, str, str]:
    raw = _text(value)
    token = _label(value)
    if token in {'', '-', '–', '—', '..', '...', 'n/a', 'na', 'np', 'not published',
                 'not available', 'not reported', 'not applicable'}:
        return math.nan, 'unavailable_not_reported', raw
    if (re.fullmatch(r'[<>]=?\s*\$?\s*\d[\d,]*(?:\.\d+)?', token)
            or token in {'*', '**', 's', 'c', 'suppressed', 'confidential', 'not for publication'}):
        return math.nan, 'suppressed', raw
    cleaned = re.sub(r'[$,\s%]', '', raw)
    try:
        number = float(cleaned)
    except ValueError as exc:
        raise ValueError(f'Unrecognised value for {metric}: {raw!r}') from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f'Invalid non-negative value for {metric}: {raw!r}')
    if metric.endswith('_pct') and '%' in number_format and '%' not in raw:
        number *= 100  # Only a declared Excel percentage authorises ratio conversion.
    if metric in {'active_participants_end_selected_period', 'active_providers_reported_count'} and not number.is_integer():
        raise ValueError(f'Non-integer count for {metric}: {raw!r}')
    if metric == 'top10_payment_share_exposure_pct' and number > 100:
        raise ValueError(f'Concentration percentage exceeds 100: {raw!r}')
    return number, ('reported_over_100_percent' if metric.endswith('_pct') and number > 100 else 'observed'), raw


def _geography(row: dict, area_lookup: dict[str, str]) -> tuple[str | None, str, str]:
    districts = [h for h in row if _label(h) in DISTRICT_HEADERS]
    if len(districts) > 1:
        raise ValueError('Multiple possible service-district columns')
    state_headers = [h for h in row if _label(h) in {'state/territory', 'state / territory', 'state', 'geography', 'location'}]
    header = districts[0] if districts else state_headers[0] if len(state_headers) == 1 else None
    if header is None:
        raise ValueError('No unambiguous official geography column in Total sheet')
    raw = _label(row[header])
    if raw in area_lookup:
        return area_lookup[raw], _text(row[header]), header
    if raw in NATIONAL_NAMES:
        if districts and state_headers and _label(row[state_headers[0]]) not in NATIONAL_NAMES:
            return None, _text(row[header]), header  # State All is not All Australia.
        return 'Australia', _text(row[header]), header
    if raw in STATES:
        return None, _text(row[header]), header
    raise ValueError(f'Unknown current service-area label: {_text(row[header])!r}')


def _same_records(left: dict, right: dict, columns: list[str]) -> bool:
    for column in columns:
        a, b = left.get(column), right.get(column)
        a_missing, b_missing = pd.isna(a), pd.isna(b)
        if a_missing != b_missing:
            return False
        if a_missing and b_missing:
            # Distinct suppression bounds are contradictory, even though both are NaN.
            if left.get(column + '_source_value') != right.get(column + '_source_value'):
                return False
        elif a != b:
            return False
    return True


def _read_sheet(sheet, metric_map: dict[str, str], area_lookup: dict[str, str]) -> tuple[pd.DataFrame, dict]:
    rows = sheet.iter_rows()
    headers = None
    for index, cells in enumerate(rows):
        names = [_text(c.value) for c in cells]
        if {'Period', 'Support Category', *metric_map}.issubset(names):
            headers = names
            break
        if index >= 29:
            break
    if headers is None:
        raise ValueError(f'{sheet.title}: required Total-sheet headers not found')
    if len([h for h in headers if h]) != len(set(h for h in headers if h)):
        raise ValueError(f'{sheet.title}: duplicate column headers')
    records, rejected, identical = {}, {}, 0
    metrics = list(metric_map.values())
    for cells in rows:
        row = {h: c.value for h, c in zip(headers, cells) if h}
        if not any(v is not None for v in row.values()):
            continue
        category = _text(row.get('Support Category'))
        if _label(category) != _label(CATEGORY):
            rejected[category] = rejected.get(category, 0) + 1
            continue
        area, source_geography, geography_column = _geography(row, area_lookup)
        if area is None:
            rejected['state_geography_aggregate'] = rejected.get('state_geography_aggregate', 0) + 1
            continue
        quarter, end_date = _quarter(row['Period'])
        result = {'quarter': quarter, 'quarter_end_date': end_date,
                  'ndis_service_area': area, 'support_category': CATEGORY,
                  'period_source_value': _text(row['Period']),
                  'geography_source_value': source_geography,
                  'geography_source_column': geography_column}
        cell_by_header = dict(zip(headers, cells))
        for source, target in metric_map.items():
            value, status, raw = _number(row[source], target, cell_by_header[source].number_format)
            result[target], result[target + '_status'], result[target + '_source_value'] = value, status, raw
        key = tuple(result[k] for k in KEYS)
        compare = [c for m in metrics for c in (m, m + '_status')]
        if key in records:
            if not _same_records(records[key], result, compare):
                raise ValueError(f'{sheet.title}: contradictory duplicate observation {key}')
            identical += 1
        else:
            records[key] = result
    if not records:
        raise ValueError(f'{sheet.title}: no exact Support Coordination observations')
    return pd.DataFrame(records.values()), {'retained_rows': len(records), 'excluded_rows': rejected,
                                           'identical_duplicate_rows': identical, 'headers': headers}


def _reconcile(row: pd.Series) -> tuple[str, str]:
    findings, checks = [], 0
    count, average, commitments = (row[x] for x in ('active_participants_end_selected_period',
        'average_committed_support_6m_aud', 'committed_supports_exposure_aud'))
    if all(pd.notna(v) for v in (count, average, commitments)):
        checks += 1
        if abs(count * average - commitments) > count * .005 + .011:
            findings.append('average_commitments_do_not_reconcile_with_end_period_count')
    payments, utilisation = row.payments_exposure_aud, row.utilisation_exposure_pct
    if all(pd.notna(v) for v in (payments, commitments, utilisation)) and commitments > 0:
        checks += 1
        if abs(payments / commitments * 100 - utilisation) > .5000001:
            findings.append('utilisation_does_not_reconcile_with_rounded_exposure_totals')
    elif all(pd.notna(v) for v in (payments, commitments)) and commitments == 0 and payments > 0:
        findings.append('positive_payments_with_zero_committed_supports')
    return ('mismatch' if findings else 'consistent_with_reported_precision' if checks else
            'not_checkable_suppressed_or_missing'), ';'.join(findings)


def normalise_explore_workbook(path: Path, *, service_areas: list[str] | None = None,
                              canonical_path: Path = CANONICAL) -> tuple[pd.DataFrame, dict]:
    """Read one retained official XLSX; return observations and a checksum receipt."""
    path = Path(path)
    areas = current_service_areas(canonical_path) if service_areas is None else service_areas
    lookup = {_label(a): a for a in areas}
    if len(lookup) != len(areas) or 'australia' in lookup:
        raise ValueError('Current local service-area names must be unique and exclude Australia')
    lookup.update(_current_geography_aliases(canonical_path, areas))
    workbook = load_workbook(path, read_only=True, data_only=True)
    frames, sheets = [], {}
    try:
        for sheet, metrics in METRICS.items():
            if sheet not in workbook.sheetnames:
                raise ValueError(f'{path.name}: missing required sheet {sheet}')
            frame, sheets[sheet] = _read_sheet(workbook[sheet], metrics, lookup)
            frames.append(frame)
    finally:
        workbook.close()
    frame = frames[0]
    expected = set(map(tuple, frame[KEYS].to_numpy()))
    for other in frames[1:]:
        if set(map(tuple, other[KEYS].to_numpy())) != expected:
            raise ValueError(f'{path.name}: Total sheets contain mismatched area/quarter/category keys')
        frame = frame.merge(other.drop(columns=['quarter_end_date', 'period_source_value',
                    'geography_source_value', 'geography_source_column']), on=KEYS, validate='one_to_one')
    frame['geography_level'] = frame.ndis_service_area.map(lambda a: 'National' if a == 'Australia' else 'NDIS service area')
    frame['provider_count_compatibility_status'] = PROVIDER_SCOPE
    frame['participants_per_provider_status'] = frame.participants_per_provider_exported_status
    zero_ratio = (frame.participants_per_provider_exported.eq(0)
                  & frame.active_participants_end_selected_period.gt(0) & frame.active_providers_reported_count.gt(0))
    frame.loc[zero_ratio, 'participants_per_provider_status'] = 'unusable_category_zero_despite_positive_numerator_and_denominator'
    frame.loc[frame.participants_per_provider_exported.gt(0), 'participants_per_provider_status'] = 'reported_source_ratio_not_used_for_density'
    frame['exposure_months'] = 6
    frame['exposure_start_date'], frame['exposure_end_date'] = '', ''
    frame['exposure_alignment_status'] = 'exact_start_end_not_exported_or_verified'
    frame['source_scope'] = frame.ndis_service_area.map(lambda a: f'NDIA Explore Data {"national" if a == "Australia" else "service-area"} support-category export')
    frame[['reconciliation_status', 'reconciliation_note']] = frame.apply(_reconcile, axis=1, result_type='expand')
    for count_column in ['active_participants_end_selected_period', 'active_providers_reported_count']:
        frame[count_column] = frame[count_column].astype('Int64')
    frame['source_workbook_names'] = path.name
    frame['source_workbook_sha256s'] = _hash(path)
    extras = [c for c in frame if c not in NATIONAL_COLUMNS]
    frame = frame[NATIONAL_COLUMNS + extras].sort_values(['quarter_end_date', 'ndis_service_area']).reset_index(drop=True)
    receipt = {'source_url': SOURCE_URL, 'file_name': path.name, 'sha256': _hash(path),
               'size_bytes': path.stat().st_size, 'total_sheets': sheets,
               'row_count': len(frame), 'reconciliation_mismatches': int(frame.reconciliation_status.eq('mismatch').sum()),
               'retrieved_at_utc': None, 'retrieval_time_status': 'not_supplied_to_normaliser',
               'actual_export_periods': sorted(frame.period_source_value.unique()),
               'actual_export_geographies': sorted(frame.geography_source_value.unique()),
               'geography_label_mappings': frame[['geography_source_column', 'geography_source_value',
                    'ndis_service_area']].drop_duplicates().to_dict(orient='records')}
    sidecar = path.with_suffix('.provenance.json')
    if sidecar.exists():
        retained = json.loads(sidecar.read_text(encoding='utf-8'))
        if retained.get('sha256') and retained['sha256'] != receipt['sha256']:
            raise ValueError(f'{path.name}: retained source receipt checksum does not match workbook')
        receipt['retained_acquisition_provenance'] = retained
    return frame, receipt


def normalise_explore_workbooks(paths, *, output_path: Path | None = None,
                               canonical_path: Path = CANONICAL, service_areas: list[str] | None = None,
                               include_national: bool = False, expected_areas: list[str] | None = None,
                               expected_quarters: list[str] | None = None,
                               provider_receipt_path: Path = PROVIDER_RECEIPT) -> tuple[pd.DataFrame, dict]:
    """Combine reviewed batches, retaining missing coverage only in the receipt.

    Identical repeated observations are de-duplicated. Contradictory repeats,
    including different suppression bounds, abort publication.
    """
    paths = sorted(set(map(Path, paths)))
    if not paths:
        raise ValueError('At least one genuine retained Explore workbook is required')
    areas = current_service_areas(canonical_path) if service_areas is None else service_areas
    frames, sources = [], []
    for path in paths:
        frame, receipt = normalise_explore_workbook(path, service_areas=areas, canonical_path=canonical_path)
        frames.append(frame)
        sources.append(receipt)
    combined = pd.concat(frames, ignore_index=True)
    excluded_national = int(combined.ndis_service_area.eq('Australia').sum()) if not include_national else 0
    if not include_national:
        combined = combined.loc[combined.ndis_service_area.ne('Australia')]
    if combined.empty:
        raise ValueError('No local Support Coordination observations in the supplied exports')
    rows, duplicates = [], 0
    provenance_columns = {'source_workbook_names', 'source_workbook_sha256s'}
    compare_columns = [c for c in combined if c not in provenance_columns and not c.endswith('_source_value')]
    for key, group in combined.groupby(KEYS, sort=True, dropna=False):
        record = group.iloc[0].to_dict()
        for _, other in group.iloc[1:].iterrows():
            if not _same_records(record, other.to_dict(), compare_columns):
                raise ValueError(f'Contradictory duplicate across Explore exports: {key}')
            duplicates += 1
        for column in provenance_columns:
            record[column] = ';'.join(sorted(set(group[column])))
        rows.append(record)
    combined = pd.DataFrame(rows).sort_values(['quarter_end_date', 'ndis_service_area']).reset_index(drop=True)
    definition = json.loads(Path(provider_receipt_path).read_text(encoding='utf-8'))
    if not definition.get('provider_definition_current_ui') or not definition.get('provider_definition_observation_source'):
        raise ValueError('Current provider-definition provenance is required for six-month provider counts')
    target_areas = (areas + (['Australia'] if include_national else [])) if expected_areas is None else expected_areas
    quarters = sorted(combined.quarter.unique()) if expected_quarters is None else expected_quarters
    expected = {(q, a) for q in quarters for a in target_areas}
    observed = set(map(tuple, combined[['quarter', 'ndis_service_area']].to_numpy()))
    receipt = {'source_url': SOURCE_URL, 'normalised_at_utc': datetime.now(timezone.utc).isoformat(),
               'normalisation': 'One-to-one join of three Total sheets; exact named category only; no sums, interpolation, annualisation or all-support substitution.',
               'sources': sources, 'row_count': len(combined), 'identical_repeated_observations': duplicates,
               'excluded_national_observations': excluded_national,
               'provider_definition_current_ui': definition['provider_definition_current_ui'],
               'provider_definition_observation_source': definition['provider_definition_observation_source'],
               'provider_definition_receipt_sha256': _hash(Path(provider_receipt_path)),
               'metric_basis': definition.get('metric_basis', {}),
               'exposure_alignment_status': 'exact_start_end_not_exported_or_verified',
               'coverage': {'expected_areas': target_areas, 'expected_quarters': quarters,
                            'expected_area_quarter_count': len(expected), 'observed_area_quarter_count': len(observed & expected),
                            'missing_area_quarters': [{'quarter': q, 'ndis_service_area': a} for q, a in sorted(expected - observed)],
                            'unexpected_area_quarters': [{'quarter': q, 'ndis_service_area': a} for q, a in sorted(observed - expected)]},
               'reconciliation_mismatches': combined.loc[combined.reconciliation_status.eq('mismatch'),
                    KEYS + ['reconciliation_note']].to_dict(orient='records'),
               'suppression_counts': {m: int(combined[m + '_status'].eq('suppressed').sum())
                                      for metrics in METRICS.values() for m in metrics.values()}}
    if output_path is not None:
        output_path = Path(output_path)
        if output_path.suffix.lower() != '.csv':
            raise ValueError('Normalised output must be a CSV path')
        if output_path.with_suffix('.xlsx').resolve() in {p.resolve() for p in paths}:
            raise ValueError('Combined output must not overwrite a source acquisition receipt')
        output_path.parent.mkdir(parents=True, exist_ok=True)
        combined.to_csv(output_path, index=False, na_rep='')
        receipt.update(normalised_file_name=output_path.name, normalised_sha256=_hash(output_path))
        output_path.with_suffix('.provenance.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    return combined, receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbooks', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--canonical', type=Path, default=CANONICAL)
    parser.add_argument('--include-national', action='store_true')
    parser.add_argument('--expected-quarter', action='append', dest='expected_quarters')
    args = parser.parse_args()
    frame, receipt = normalise_explore_workbooks(args.workbooks, output_path=args.output,
        canonical_path=args.canonical, include_national=args.include_national, expected_quarters=args.expected_quarters)
    print(json.dumps({'rows': len(frame), 'coverage': receipt['coverage'],
                      'output': str(args.output), 'reconciliation_mismatches': len(receipt['reconciliation_mismatches'])}, indent=2))


if __name__ == '__main__':
    main()
