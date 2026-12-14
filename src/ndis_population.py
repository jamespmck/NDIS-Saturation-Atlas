"""Conservative checks for retained service-area population denominators.

Matching every mapped LGA is necessary, but does not certify the correctness of
the underlying concordance. No name aliases, partial-LGA allocations or special
territory exemptions are inferred here. A quarantined area has no usable
population denominator, even when a seed master still contains a positive one.
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping

import numpy as np
import pandas as pd


POPULATION_AUDIT_COLUMNS = [
    'population_2025_erp',
    'population_denominator_status',
    'population_match_coverage',
    'original_population_2025_erp',
    'population_audit_note',
]


def _number(value: object) -> float:
    try:
        if isinstance(value, (bool, np.bool_)):
            return float('nan')
        result = float(str(value).replace(',', ''))
        return result if math.isfinite(result) else float('nan')
    except (TypeError, ValueError):
        return float('nan')


def _name(value: object) -> str:
    return ' '.join(str(value).strip().casefold().split())


def _area(value: object) -> str:
    text = str(value).strip()
    return 'Australia' if _name(text) in {'all', 'australia'} else text


def audit_population_context(context: pd.DataFrame, lga_population: pd.DataFrame) -> pd.DataFrame:
    """Return one audited context row per area, with unsafe populations withheld.

    ``population_match_coverage`` records the ORIGINAL matched/expected count;
    it remains zero for an exact single-LGA recovery so the retained mismatch
    remains inspectable. The explicit recovery status and note explain why that
    denominator is usable. National population is an independent total and is
    not judged by service-area concordance matching counts.
    """
    if 'ndis_service_area' not in context:
        raise ValueError('Population context requires ndis_service_area')
    required_lga = {'lga_name_abs', 'population_2025_erp'}
    if not required_lga.issubset(lga_population):
        raise ValueError('LGA population requires lga_name_abs and population_2025_erp')

    source = context.copy()
    source['ndis_service_area'] = source.ndis_service_area.map(_area)
    for column in ('population_2025_erp', 'lga_count_population', 'matched_lga_count_population'):
        if column not in source:
            source[column] = np.nan

    lgas = lga_population.copy()
    lgas['_name_key'] = lgas.lga_name_abs.map(_name)
    lga_groups = {name: group for name, group in lgas.groupby('_name_key', sort=False)}
    records = []
    for area, group in source.groupby('ndis_service_area', sort=False, dropna=False):
        row = group.iloc[0].copy()
        original = _number(row.population_2025_erp)
        expected = _number(row.lga_count_population)
        matched = _number(row.matched_lga_count_population)
        counts_valid = (
            math.isfinite(expected) and expected > 0 and expected.is_integer()
            and math.isfinite(matched) and 0 <= matched <= expected and matched.is_integer()
        )
        row['original_population_2025_erp'] = original
        row['population_2025_erp'] = np.nan
        row['population_match_coverage'] = matched / expected if counts_valid else np.nan
        note = ''

        if len(group) > 1:
            status = 'quarantined_ambiguous_context'
            note = f'{len(group)} context records resolve to this area; no row selected as authoritative.'
        elif area == 'Australia':
            if math.isfinite(original) and original > 0:
                status = 'national_abs_2025_erp'
                row['population_2025_erp'] = original
                note = 'Independent retained national population; local LGA matching counts do not validate this total.'
            else:
                status = 'quarantined_missing_population'
                note = 'No positive finite national population is recorded.'
        elif not counts_valid:
            status = 'quarantined_invalid_lga_match_counts'
            note = 'Expected and matched LGA counts must be finite whole numbers with 0 <= matched <= expected.'
        elif expected == matched and math.isfinite(original) and original > 0:
            status = 'retained_service_area_2025_erp_complete_lga_match'
            row['population_2025_erp'] = original
            note = f'All {int(expected)} mapped LGAs matched; underlying boundary/allocation validity is not certified.'
        elif expected == 1 and matched == 0 and not (math.isfinite(original) and original > 0):
            candidate = lga_groups.get(_name(area))
            if candidate is not None and len(candidate) == 1:
                recovered = _number(candidate.iloc[0].population_2025_erp)
                if math.isfinite(recovered) and recovered > 0:
                    status = 'recovered_exact_single_lga_abs_2025_erp'
                    row['population_2025_erp'] = recovered
                    note = 'One mapped LGA; recovered from one exact, case-insensitive LGA-name match. Original matching counts retained.'
                else:
                    status = 'quarantined_missing_population'
                    note = 'Exact single-LGA name match has no positive finite population.'
            elif candidate is not None:
                status = 'quarantined_ambiguous_single_lga_name'
                note = 'More than one LGA record has this exact name; no population selected.'
            else:
                status = 'quarantined_incomplete_lga_match'
                note = '0 of 1 mapped LGAs matched; no exact unique LGA-name recovery is supported.'
        elif matched < expected:
            status = 'quarantined_incomplete_lga_match'
            note = (f'{int(matched)} of {int(expected)} mapped LGAs matched. '
                    'Partial totals are withheld; no missing LGA, renamed code or zero-population territory is inferred.')
        else:
            status = 'quarantined_missing_population'
            note = 'LGA matching counts are complete but the retained population is not positive and finite.'

        row['population_denominator_status'] = status
        row['population_audit_note'] = note
        records.append(row)

    if not records:
        return pd.DataFrame(columns=list(dict.fromkeys([*source.columns, *POPULATION_AUDIT_COLUMNS])))
    return pd.DataFrame(records).reset_index(drop=True)


def merge_audited_population(frame: pd.DataFrame, audited_context: pd.DataFrame) -> pd.DataFrame:
    """Replace denominator fields without reinstating unsafe seed populations.

    Other context fields (for example remoteness) are intentionally untouched.
    Repeated area rows across snapshots are supported. A positive national
    population already present in ``frame`` is preserved as an independent
    national source; a missing area-context row is explicitly quarantined.
    """
    required = {'ndis_service_area', *POPULATION_AUDIT_COLUMNS}
    if not required.issubset(audited_context):
        raise ValueError('Pass the complete result of audit_population_context')
    audited = audited_context[['ndis_service_area', *POPULATION_AUDIT_COLUMNS]].copy()
    audited['ndis_service_area'] = audited.ndis_service_area.map(_area)
    if audited.ndis_service_area.duplicated().any():
        raise ValueError('Audited population must contain unique service areas')
    out = frame.copy()
    out['ndis_service_area'] = out.ndis_service_area.map(_area)
    existing = out.get('population_2025_erp', pd.Series(np.nan, index=out.index)).map(_number)
    out['_independent_national_population'] = existing.where(out.ndis_service_area.eq('Australia'))
    out = out.drop(columns=[c for c in POPULATION_AUDIT_COLUMNS if c in out])
    out = out.merge(audited, on='ndis_service_area', how='left', validate='many_to_one', sort=False)
    missing = out.population_denominator_status.isna()
    out.loc[missing, 'population_denominator_status'] = 'quarantined_missing_population_context'
    out.loc[missing, 'population_audit_note'] = 'No audited population context is available; seed area population is not a fallback.'
    quarantined = out.population_denominator_status.str.startswith('quarantined_', na=False)
    out.loc[quarantined, 'population_2025_erp'] = np.nan
    explicit_national = (out.ndis_service_area.eq('Australia')
                         & out.population_denominator_status.eq('national_abs_2025_erp_independent_source')
                         & out.population_2025_erp.gt(0))
    national = (out.ndis_service_area.eq('Australia') & out._independent_national_population.gt(0)
                & ~explicit_national)
    out.loc[national, 'population_2025_erp'] = out.loc[national, '_independent_national_population']
    out.loc[national, 'population_denominator_status'] = 'national_abs_2025_erp'
    out.loc[national, 'population_audit_note'] = 'Independent national denominator preserved; area matching gaps do not replace it.'
    return out.drop(columns='_independent_national_population')


def _code(value: object) -> str:
    numeric = _number(value)
    return str(int(numeric)) if math.isfinite(numeric) and numeric.is_integer() else str(value).strip()


def _lga_name(value: object) -> str:
    # Council-type/state suffixes are labels, not residential geography.
    text = re.sub(r'\([^)]*\)', '', str(value))
    return re.sub(r'[^a-z0-9]', '', text.casefold())


def rebuild_population_context(
    mapping: pd.DataFrame,
    lga_population: pd.DataFrame,
    code_aliases: Mapping[str, str] | None = None,
    *,
    independent_national_population: float | None = None,
) -> pd.DataFrame:
    """Rebuild full-LGA totals from a supplied authoritative district mapping.

    Code aliases must be supplied explicitly by the caller, backed by retained
    authority. No renamed council/code is guessed. Named ``No usual address``
    and ``Migratory - Offshore - Shipping`` pseudo-LGAs are excluded from the
    residential denominator. Every real LGA must resolve to exactly one current
    population row and one service district. Overlapping assignments are
    quarantined; no allocation fractions are invented.

    These remain static, whole-LGA approximations to service districts. A
    complete match is not certification of quarter-matched population or exact
    boundary concordance. An optional national population must be independently
    sourced by the caller; it is never derived from the service-area sum.
    """
    required_mapping = {'RsdsInSrvcDstrctNm', 'LGACd2021', 'LGANm2021'}
    required_lga = {'lga_code_2021', 'lga_name_abs', 'population_2025_erp'}
    if not required_mapping.issubset(mapping) or not required_lga.issubset(lga_population):
        raise ValueError('District mapping and LGA population schemas are incomplete')
    aliases = {_code(k): _code(v) for k, v in (code_aliases or {}).items()}
    source = mapping.copy()
    source['ndis_service_area'] = source.RsdsInSrvcDstrctNm.map(_area)
    source = source.loc[source.ndis_service_area.ne('Australia')].copy()
    source['_source_code'] = source.LGACd2021.map(_code)
    source['_nonspatial'] = source.LGANm2021.map(_lga_name).str.startswith(
        ('nousualaddress', 'migratoryoffshoreshipping'))
    source = source.drop_duplicates(['ndis_service_area', '_source_code', 'LGANm2021'])
    real = source.loc[~source._nonspatial].copy()
    population = lga_population.copy()
    population['_population_code'] = population.lga_code_2021.map(_code)
    population['_population_name'] = population.lga_name_abs.map(_lga_name)
    by_code = {code: rows for code, rows in population.groupby('_population_code', sort=False)}
    by_name = {name: rows for name, rows in population.groupby('_population_name', sort=False)}
    area_counts = real.groupby('ndis_service_area')._source_code.nunique()
    resolved = []
    for _, row in real.iterrows():
        target = aliases.get(row._source_code, row._source_code)
        candidates = by_code.get(target)
        resolution = 'explicit_code_alias' if row._source_code in aliases else 'exact_code'
        if candidates is None and area_counts[row.ndis_service_area] == 1:
            named = by_name.get(_lga_name(row.LGANm2021))
            if named is not None and len(named) == 1:
                target = named.iloc[0]._population_code
                candidates = by_code.get(target)
                resolution = 'exact_single_lga_name'
        value = np.nan
        if candidates is not None and len(candidates) == 1:
            candidate_value = _number(candidates.iloc[0].population_2025_erp)
            if math.isfinite(candidate_value) and candidate_value >= 0:
                value = candidate_value
        resolved.append({**row.to_dict(), '_population_code': target,
                         '_population_value': value, '_resolution': resolution,
                         '_ambiguous_population': candidates is not None and len(candidates) > 1})
    real = pd.DataFrame(resolved)
    if real.empty:
        real = pd.DataFrame(columns=[*source.columns, '_population_code', '_population_value',
                                     '_resolution', '_ambiguous_population'])
    overlapping = set(real.groupby('_population_code').ndis_service_area.nunique().loc[lambda s: s.gt(1)].index)
    records = []
    for area, all_rows in source.groupby('ndis_service_area', sort=False):
        rows = real.loc[real.ndis_service_area.eq(area)].drop_duplicates('_source_code')
        expected = len(rows)
        matched = int(rows._population_value.notna().sum())
        overlaps = rows._population_code.isin(overlapping)
        ambiguous = rows._ambiguous_population.astype(bool) if expected else pd.Series(dtype=bool)
        valid = expected > 0 and matched == expected and not overlaps.any() and not ambiguous.any()
        value = float(rows._population_value.sum()) if valid else np.nan
        if valid and value <= 0:
            valid = False
            value = np.nan
        if overlaps.any():
            status = 'quarantined_overlapping_lga_allocation'
            note = 'Real LGA population is assigned to multiple districts; authoritative allocation fractions are required.'
        elif ambiguous.any():
            status = 'quarantined_ambiguous_lga_population'
            note = 'A population code has multiple source records; no population is selected.'
        elif expected == 0:
            status = 'quarantined_no_spatial_lgas'
            note = 'Mapping contains only named nonspatial pseudo-LGAs; no residential denominator is calculated.'
        elif matched < expected:
            status = 'quarantined_incomplete_lga_match'
            missing_codes = ', '.join(rows.loc[rows._population_value.isna(), '_source_code'])
            note = f'{matched} of {expected} residential LGAs matched; unresolved source codes: {missing_codes}.'
        elif not valid:
            status = 'quarantined_missing_population'
            note = 'Matched residential LGAs do not produce a positive finite denominator.'
        else:
            recovered_name = rows._resolution.eq('exact_single_lga_name').any()
            status = ('recovered_exact_single_lga_abs_2025_erp' if recovered_name
                      else 'derived_service_area_2025_erp_unique_lga_mapping')
            note = ('All residential LGAs have unique population/district assignments. '
                    'Static whole-LGA approximation; exact service-area boundaries are not certified.')
        records.append({
            'ndis_service_area': area, 'population_2025_erp': value,
            'population_denominator_status': status,
            'population_match_coverage': matched / expected if expected else np.nan,
            'original_population_2025_erp': np.nan,
            'lga_count_population': expected, 'matched_lga_count_population': matched,
            'excluded_nonspatial_lga_count': int(all_rows._nonspatial.sum()),
            'overlapping_population_lga_count': int(overlaps.sum()),
            'explicit_population_alias_count': int(rows._resolution.eq('explicit_code_alias').sum()),
            'population_audit_note': note,
            'population_denominator_method': 'Static ABS 2025 ERP; full LGAs grouped by the retained NDIA 2021 district mapping; unique assignments only.',
        })
    if independent_national_population is not None:
        national = _number(independent_national_population)
        if not math.isfinite(national) or national <= 0:
            raise ValueError('Independent national population must be positive and finite')
        records.append({
            'ndis_service_area': 'Australia', 'population_2025_erp': national,
            'population_denominator_status': 'national_abs_2025_erp_independent_source',
            'population_match_coverage': np.nan, 'original_population_2025_erp': np.nan,
            'population_audit_note': 'Explicit independent national population supplied by caller; not an aggregate of area estimates.',
            'population_denominator_method': 'Independent ABS 2025 national ERP; retain caller source/vintage receipt separately.',
        })
    return pd.DataFrame(records)
