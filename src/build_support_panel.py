"""Publish service-specific observations without borrowing all-support metrics.

Payment groups below use official item descriptions/categories. They overlap and
are not an exhaustive partition. Payment observations are trailing 12-month flows;
SIL participants are a current-plan stock. Neither is a substitute for the other.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_NDIA_DIR = PROJECT_ROOT / 'data/raw/ndia'
CANONICAL_OUTPUT = PROJECT_ROOT / 'data/published/master_ndis_service_area_quarter.csv'
SUPPORT_OUTPUT = PROJECT_ROOT / 'data/published/master_ndis_service_area_support_quarter.csv'
CORE_METRICS = ('funded_plans_count', 'mean_plan_funding', 'mean_plan_utilisation',
                'active_provider_count_quarter')
SUPPORT_TYPES = ('All supports', 'Speech therapy', 'Occupational therapy',
                 'Physiotherapy', 'Psychology', 'Support coordination',
                 'Supported independent living (SIL)', 'Plan management',
                 'Personal care', 'Community participation', 'Early childhood supports',
                 'Assistive technology', 'Home modifications')
SPEECH_CODES = frozenset({'01_653_0118_1_3', '01_665_0128_1_3',
                         '10_622_0128_5_3', '15_604_0118_1_3',
                         '15_622_0118_1_3', '15_622_0128_1_3'})
PLAN_MANAGEMENT_CODES = frozenset({'14_031_0127_8_3', '14_033_0127_8_3', '14_034_0127_8_3'})
DEFINITIONS = {
    'All supports': 'Official all-support observations; no summation of service types.',
    'Speech therapy': 'Six explicitly identified speech-pathology therapy item codes; excludes speech devices.',
    'Occupational therapy': 'Item description explicitly identifies an occupational therapist.',
    'Physiotherapy': 'Item description explicitly identifies physiotherapy/physiotherapist; excludes exercise physiology.',
    'Psychology': 'Item description explicitly identifies psychology/psychologist.',
    'Support coordination': 'Exact official Support Coordination category.',
    'Supported independent living (SIL)': 'Current-plan SIL-funded participants; payment items explicitly name Supported Independent Living or SIL.',
    'Plan management': 'Explicit plan-management item codes 14_031_0127_8_3, 14_033_0127_8_3, 14_034_0127_8_3.',
    'Personal care': 'Daily Activities items explicitly naming self-care; does not include all Daily Activities or equipment.',
    'Community participation': 'Exact Core and Capacity Building social/community/civic participation categories.',
    'Early childhood supports': 'Daily Activities/CB Daily Activity items explicitly naming early-childhood intervention or EC therapy; excludes equipment.',
    'Assistive technology': 'Exact official Assistive Technology category.',
    'Home modifications': 'Exact official Home Modifications category.',
}
BASES = {
    'funded_plans_count': 'active_participants_with_current_approved_plan_at_quarter_end',
    'mean_plan_funding': 'average_annualised_committed_support_budget_AUD',
    'mean_plan_utilisation': 'aggregate_payments_divided_by_budget_same_source_exposure_percent',
    'active_provider_count_quarter': 'unique_registered_providers_paid_by_NDIA_in_reporting_quarter_agency_managed_only',
}
EXPLORE_BASES = {
    'funded_plans_count': BASES['funded_plans_count'],
    'mean_plan_funding': 'average_committed_support_six_month_exposure_AUD_not_annualised',
    'mean_plan_utilisation': 'aggregate_payments_divided_by_budget_same_six_month_exposure_percent',
    'active_provider_count_quarter': 'unique_active_providers_paid_over_six_month_exposure_agency_plan_and_self_managed',
}
KEYS = ['quarter_end_date', 'ndis_service_area']


def _dates(values: pd.Series) -> pd.Series:
    parsed = pd.to_datetime(values.astype(str), format='mixed', errors='raise')
    if not parsed.dt.is_quarter_end.all():
        raise ValueError('Every service observation must use an exact quarter-end reference date')
    return parsed.dt.strftime('%Y-%m-%d')


def _number(values: pd.Series) -> pd.Series:
    # The September 2026 payments release renders amounts as formatted currency
    # strings (for example ``$46,176,000``), whereas earlier releases supplied
    # plain numerals.  Strip only presentation punctuation; suppression tokens
    # such as ``n/a`` and ``<11`` remain unavailable values.
    cleaned = values.astype(str).str.replace('$', '', regex=False).str.replace(',', '', regex=False)
    return pd.to_numeric(cleaned, errors='coerce')


def _source_receipt(path: Path) -> dict:
    receipt = {'path': str(path.relative_to(PROJECT_ROOT)) if path.is_relative_to(PROJECT_ROOT) else str(path),
               'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'size_bytes': path.stat().st_size}
    manifest = path.with_suffix('.provenance.json')
    if manifest.exists():
        receipt['retained_provenance'] = json.loads(manifest.read_text(encoding='utf-8'))
    return receipt


def retain_sil_source(download: Path, raw_dir: Path = RAW_NDIA_DIR) -> Path:
    """Retain the explicitly acquired official CSV and a checksum receipt."""
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    target = raw_dir / 'sil_participants.csv'
    frame = pd.read_csv(download, dtype=str)
    required = {'RprtDt', 'StateCd', 'SrvcDstrctNm', 'PrtcpntCnt'}
    if not required.issubset(frame):
        raise ValueError('SIL download does not contain the official participant schema')
    shutil.copyfile(download, target)
    receipt = {'source_url': 'https://dataresearch.ndis.gov.au/media/4269/download?attachment=',
               'source_page': 'https://dataresearch.ndis.gov.au/datasets/participant-datasets',
               'source_family': 'sil_participants', 'acquisition_method': 'official_browser_download_retained',
               'retained_at_utc': datetime.now(timezone.utc).isoformat(),
               'retrieval_date': '2026-11-10', 'original_file_name': Path(download).name,
               'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
               'size_bytes': target.stat().st_size, 'row_count': len(frame),
               'definition': 'Active participants with SIL funding in their current NDIS plan.'}
    target.with_suffix('.provenance.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    return target


def _item_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    desc = frame.SuppItemDesc.fillna('').astype(str)
    cat = frame.SuppCatNm.fillna('').astype(str)
    return {
        'All supports': pd.Series(True, index=frame.index),
        'Speech therapy': frame.SuppItemNmbr.isin(SPEECH_CODES),
        'Occupational therapy': desc.str.contains(r'Occupational\s*Therap', case=False, regex=True),
        'Physiotherapy': desc.str.contains(r'Physiotherap', case=False, regex=True),
        'Psychology': desc.str.contains(r'Psycholog', case=False, regex=True),
        'Support coordination': cat.eq('Support Coordination'),
        'Supported independent living (SIL)': desc.str.contains(r'Supported\s*independent\s*living|\bSIL\b|_SIL(?:_|$)', case=False, regex=True),
        'Plan management': frame.SuppItemNmbr.isin(PLAN_MANAGEMENT_CODES),
        'Personal care': cat.eq('Daily Activities') & desc.str.contains(r'self[- ]?care', case=False, regex=True),
        'Community participation': cat.isin(['Social Community and Civic Participation', 'CB Social Community and Civic Participation']),
        'Early childhood supports': cat.isin(['Daily Activities', 'CB Daily Activity']) & desc.str.contains(r'Early\s*Childhood|\bEC\b', case=False, regex=True),
        'Assistive technology': cat.eq('Assistive Technology'),
        'Home modifications': cat.eq('Home Modifications'),
    }


def _payment_observations(path: Path, canonical: pd.DataFrame) -> pd.DataFrame:
    raw = pd.read_csv(path, dtype=str)
    # September 2026 onwards labels the otherwise unchanged participant-count
    # field as ``Count``.  Normalise both official spellings before validation.
    raw = raw.rename(columns={
        'CountOfParticipants': 'CountofParticipants',
        'Count': 'CountofParticipants',
    })
    required = {'RprtDt', 'SuppClass', 'SuppItemNmbr', 'SuppItemDesc', 'SuppCatNm', 'PmtAmt',
                'CountofParticipants', 'RsdsInStateCd', 'RsdsInSrvcDstrctNm',
                'NDISDsbltyGrpNm', 'NDIAAgeBnd'}
    if not required.issubset(raw):
        raise ValueError(f'{path.name}: missing payment schema fields')
    raw = raw.loc[raw.NDISDsbltyGrpNm.eq('ALL') & raw.NDIAAgeBnd.eq('ALL')
                  & raw.SuppItemNmbr.ne('ALL')].copy()
    raw['quarter_end_date'] = _dates(raw.RprtDt)
    raw['ndis_service_area'] = raw.RsdsInSrvcDstrctNm.replace({'ALL': 'Australia'})
    raw['state_acronym'] = raw.RsdsInStateCd.replace({'ALL': 'AU'})
    raw = raw.merge(canonical[KEYS + ['state_acronym']], on=KEYS + ['state_acronym'], how='inner', validate='many_to_one')
    # Self Managed is deliberately reused as an item label across distinct
    # categories/classes. These are separate monetary slices, not duplicates.
    # A code can also have separately published old/new descriptions within
    # the 12-month window (e.g. September 2025 early-childhood item changes).
    # Retain those source rows; their participant counts stay non-unique.
    if raw.duplicated(KEYS + ['SuppClass', 'SuppCatNm', 'SuppItemNmbr', 'SuppItemDesc']).any():
        raise ValueError(f'{path.name}: ambiguous duplicate item/geography/date slices')
    raw['payment'] = _number(raw.PmtAmt)
    raw['participants'] = _number(raw.CountofParticipants)
    raw['suppressed_payment'] = raw.payment.isna().astype(int)
    raw['suppressed_participants'] = raw.participants.isna().astype(int)
    parts = []
    for service, mask in _item_masks(raw).items():
        subset = raw.loc[mask]
        if subset.empty:
            continue
        group = subset.groupby(KEYS, dropna=False)
        out = group.agg(suppressed_item_count=('suppressed_payment', 'sum'),
                        suppressed_participant_item_count=('suppressed_participants', 'sum'),
                        source_item_count=('SuppItemNmbr', 'size'))
        out['reported_item_payments'] = group.payment.sum(min_count=1)
        out['item_participant_count_sum_not_unique'] = group.participants.sum(min_count=1)
        out['support_type'] = service
        out['payment_source'] = path.name
        out['payment_exposure_basis'] = 'preceding_12_months_to_reference_date'
        out['payment_status'] = np.where(out.suppressed_item_count.gt(0), 'reported_items_partial_suppression', 'reported_items')
        parts.append(out.reset_index())
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def _add_sil(panel: pd.DataFrame, canonical: pd.DataFrame, path: Path) -> pd.DataFrame:
    if not path.exists():
        return panel
    sil = pd.read_csv(path, dtype=str)
    if not {'RprtDt', 'StateCd', 'SrvcDstrctNm', 'PrtcpntCnt'}.issubset(sil):
        raise ValueError('SIL participant source schema is incomplete')
    sil['quarter_end_date'] = _dates(sil.RprtDt)
    sil['ndis_service_area'] = sil.SrvcDstrctNm.replace({'ALL': 'Australia'})
    sil['state_acronym'] = sil.StateCd.replace({'ALL': 'AU'})
    sil = sil.merge(canonical[KEYS + ['state_acronym']], on=KEYS + ['state_acronym'], how='inner', validate='many_to_one')
    if sil.duplicated(KEYS).any():
        raise ValueError('SIL participant source contains ambiguous area/date records')
    sil = sil.set_index(KEYS)
    target = panel.support_type.eq('Supported independent living (SIL)')
    row_keys = pd.MultiIndex.from_frame(panel.loc[target, KEYS])
    values = sil.PrtcpntCnt.reindex(row_keys)
    counts = _number(values)
    if counts.dropna().lt(0).any() or (counts.dropna() % 1).ne(0).any():
        raise ValueError('SIL counts must be non-negative integers or suppressed')
    panel.loc[target, 'funded_plans_count'] = counts.to_numpy()
    panel.loc[target, 'funded_plans_count_availability'] = np.where(counts.notna(), 'observed', np.where(values.notna(), 'suppressed', 'unavailable_not_in_retained_sources'))
    panel.loc[target, 'funded_plans_count_source'] = np.where(values.notna(), path.name, '')
    panel.loc[target, 'funded_plans_count_basis'] = 'active_participants_with_SIL_funding_in_current_plan_at_quarter_end'
    return panel


def _merge_explicit_metrics(panel: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Optional independently sourced wide table, never infer missing measures.

    Required key: quarter_end_date, ndis_service_area, support_type. For every
    nonmissing metric require <metric>_source and <metric>_basis. Basis must be
    the canonical basis below (or SIL-specific current-plan count). Incompatible
    six-month commitments/paid-person counts are rejected, not annualised.
    """
    if not path.exists():
        return panel
    raw = pd.read_csv(path, dtype=str)
    keys = KEYS + ['support_type']
    if not set(keys).issubset(raw):
        raise ValueError('Explicit service metrics need exact date, geography and support_type keys')
    raw['quarter_end_date'] = _dates(raw.quarter_end_date)
    if raw.duplicated(keys).any():
        raise ValueError('Explicit service metrics contain duplicate date/geography/type keys')
    if not raw.support_type.isin(SUPPORT_TYPES[1:]).all():
        raise ValueError('Explicit metrics must name a known fine service type; All supports cannot be overwritten')
    present = pd.MultiIndex.from_frame(panel[keys])
    if not pd.MultiIndex.from_frame(raw[keys]).isin(present).all():
        raise ValueError('Explicit service metrics contain unmatched dates or geographies')
    indexed = panel.set_index(keys)
    raw = raw.set_index(keys)
    for metric in CORE_METRICS:
        if metric not in raw:
            continue
        values = _number(raw[metric])
        bad = raw[metric].notna() & values.isna()
        if bad.any():
            raise ValueError(f'{metric}: nonnumeric/suppressed entries must remain empty with a separate status')
        valid = values.notna()
        if not valid.any():
            continue
        for suffix in ('source', 'basis'):
            col = f'{metric}_{suffix}'
            if col not in raw or raw.loc[valid, col].fillna('').str.strip().eq('').any():
                raise ValueError(f'{metric}: explicit source and basis are required')
        allowed = raw.loc[valid, f'{metric}_basis'].eq(BASES[metric])
        if metric == 'funded_plans_count':
            allowed |= ((raw.loc[valid].index.get_level_values('support_type') == 'Supported independent living (SIL)')
                        & raw.loc[valid, f'{metric}_basis'].eq('active_participants_with_SIL_funding_in_current_plan_at_quarter_end'))
        if not allowed.all():
            raise ValueError(f'{metric}: incompatible reference-period/metric basis')
        if not np.isfinite(values[valid]).all() or values[valid].lt(0).any():
            raise ValueError(f'{metric}: values must be finite and non-negative')
        if metric in ('funded_plans_count', 'active_provider_count_quarter') and (values[valid] % 1).ne(0).any():
            raise ValueError(f'{metric}: unique counts must be integral')
        existing = indexed.loc[values[valid].index, metric]
        conflict = existing.notna() & ~np.isclose(existing, values[valid])
        if conflict.any():
            raise ValueError(f'{metric}: explicit extract conflicts with retained observation')
        indexed.loc[values[valid].index, metric] = values[valid]
        indexed.loc[values[valid].index, f'{metric}_availability'] = 'observed'
        for suffix in ('source', 'basis'):
            indexed.loc[values[valid].index, f'{metric}_{suffix}'] = raw.loc[valid, f'{metric}_{suffix}']
    return indexed.reset_index()


def _add_reviewed_explore(panel: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Ingest reviewed national and service-area Support Coordination exports.

    The source's six-month funding/provider basis is deliberately kept distinct
    from canonical annualised budgets and registered quarterly provider counts.
    This exception does not relax the general optional-extract basis contract.
    """
    if not path.exists():
        return panel
    receipt_path = path.with_suffix('.provenance.json')
    if not receipt_path.exists():
        raise ValueError('Reviewed Explore data require their source receipt')
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    if receipt.get('source_url') != 'https://dataresearch.ndis.gov.au/explore-data':
        raise ValueError('Reviewed Explore receipt must identify the official source')
    if receipt.get('normalised_sha256') != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError('Reviewed Explore CSV checksum does not match its receipt')
    definition = receipt.get('provider_definition_current_ui') or receipt.get('current_provider_definition_receipt')
    if not definition:
        raise ValueError('Reviewed Explore provider scope requires the current UI-help provenance')
    raw = pd.read_csv(path)
    mapping = {'funded_plans_count': 'active_participants_end_selected_period',
               'mean_plan_funding': 'average_committed_support_6m_aud',
               'mean_plan_utilisation': 'utilisation_exposure_pct',
               'active_provider_count_quarter': 'active_providers_reported_count'}
    required = set(KEYS + ['geography_level', 'support_category', 'exposure_months',
                           'provider_count_compatibility_status', 'committed_supports_exposure_aud',
                           'payments_exposure_aud', 'exposure_alignment_status', *mapping.values()])
    if not required.issubset(raw):
        raise ValueError('Reviewed Explore source is missing its metric/scope fields')
    raw['quarter_end_date'] = _dates(raw.quarter_end_date)
    geography_valid = ((raw.ndis_service_area.eq('Australia') & raw.geography_level.eq('National'))
                       | (raw.ndis_service_area.ne('Australia') & raw.geography_level.eq('NDIS service area')))
    if (not geography_valid.all()
            or not raw.support_category.eq('Capacity Building - Support Coordination').all()
            or not pd.to_numeric(raw.exposure_months, errors='coerce').eq(6).all()
            or not raw.provider_count_compatibility_status.eq('explore_six_month_all_management_scope_distinct_from_canonical_registered_quarter').all()):
        raise ValueError('Reviewed Explore input must retain its exact geography and verified six-month Support Coordination scope')
    if raw.duplicated(KEYS).any():
        raise ValueError('Reviewed Explore source contains duplicate date/geography keys')
    raw['support_type'] = 'Support coordination'
    keys = KEYS + ['support_type']
    raw = raw.set_index(keys)
    out = panel.set_index(keys)
    if not raw.index.isin(out.index).all():
        raise ValueError('Reviewed Explore dates/geographies do not match the canonical context')
    for metric, source_col in mapping.items():
        values = pd.to_numeric(raw[source_col], errors='coerce')
        statuses = raw.get(source_col + '_status', pd.Series('observed', index=raw.index))
        if (values.isna() & ~statuses.isin(['suppressed', 'missing', 'unavailable', 'unavailable_not_reported'])).any() or not np.isfinite(values.dropna()).all() or values.lt(0).any():
            raise ValueError(f'Reviewed Explore {source_col} requires finite non-negative observations')
        if metric in ('funded_plans_count', 'active_provider_count_quarter') and (values.dropna() % 1).ne(0).any():
            raise ValueError('Reviewed Explore participant/provider counts must be integral')
        existing = out.loc[raw.index, metric]
        if (existing.notna() & values.notna() & ~np.isclose(existing, values)).any():
            raise ValueError(f'Reviewed Explore {metric} conflicts with another retained service observation')
        out.loc[raw.index, metric] = values
        out.loc[raw.index, f'{metric}_availability'] = np.where(values.notna(), 'observed', statuses)
        out.loc[raw.index, f'{metric}_source'] = path.name
        out.loc[raw.index, f'{metric}_basis'] = EXPLORE_BASES[metric]
        if source_col + '_source_value' in raw:
            dest = metric + '_reported_source_value'
            if dest not in out: out[dest] = ''
            out.loc[raw.index, dest] = raw[source_col + '_source_value'].fillna('').astype(str)
    participants = pd.to_numeric(raw.active_participants_end_selected_period, errors='coerce')
    commitments = pd.to_numeric(raw.committed_supports_exposure_aud, errors='coerce')
    payments = pd.to_numeric(raw.payments_exposure_aud, errors='coerce')
    if participants.dropna().lt(0).any() or commitments.dropna().lt(0).any() or payments.dropna().lt(0).any():
        raise ValueError('Reviewed Explore reconciliation cannot contain negative observations')
    check = participants.gt(0) & commitments.notna() & raw.average_committed_support_6m_aud.notna()
    if not np.isclose(commitments[check] / participants[check], raw.loc[check, 'average_committed_support_6m_aud'], rtol=0, atol=.011).all():
        raise ValueError('Reviewed Explore average commitments do not reconcile with the matching participant count')
    check = commitments.gt(0) & payments.notna() & raw.utilisation_exposure_pct.notna()
    mismatches = raw.loc[check].index[~np.isclose(payments[check] / commitments[check] * 100, raw.loc[check, 'utilisation_exposure_pct'], rtol=0, atol=.51)]
    # Only explicitly reviewed, checksum-bound source anomalies can pass. Keep
    # their published utilisation and discrepancy; never replace it by a ratio.
    exceptions = {(str(x['quarter_end_date']), x['ndis_service_area']): x
                  for x in receipt.get('reviewed_reconciliation_exceptions', [])}
    for key in mismatches:
        note = exceptions.get((str(pd.Timestamp(key[0]).date()), key[1]), {})
        if (note.get('metric') != 'mean_plan_utilisation'
                or note.get('reported_payments_exposure_aud') != payments.loc[key]
                or note.get('reported_utilisation_pct') != raw.loc[key, 'utilisation_exposure_pct']):
            raise ValueError('Reviewed Explore utilisation does not reconcile with its matching exposure totals')
    for source in ['reconciliation_status', 'reconciliation_note']:
        if source in raw:
            dest = 'source_' + source
            if dest not in out: out[dest] = ''
            out.loc[raw.index, dest] = raw[source].fillna('')
    # Preserve the original explicitly named exposure observations alongside
    # the core fields. Never multiply six-month funding by two.
    for dest, source in {'mean_committed_support_6m_aud': 'average_committed_support_6m_aud',
                         'payments_exposure_6m_aud': 'payments_exposure_aud',
                         'committed_supports_exposure_6m_aud': 'committed_supports_exposure_aud',
                         'explore_active_providers_reported_count': 'active_providers_reported_count',
                         'source_exposure_alignment_status': 'exposure_alignment_status'}.items():
        if dest not in out:
            out[dest] = np.nan if dest != 'source_exposure_alignment_status' else ''
        out.loc[raw.index, dest] = raw[source]
    for column, value in {
        'funding_reference_months': 6, 'provider_reference_months': 6,
        'provider_management_scope': 'agency_managed_plan_managed_and_self_managed',
        'source_scope_note': 'Support Coordination at the exact selected geography. Funding is six-month exposure commitments per current funded participant, not annualised. Providers cover six months and all management types; not comparable with canonical registered quarterly agency-managed counts.',
        'provider_density_basis': 'six_month_all_management_paid_providers_per_1000_current_SC_funded_participants_same_Explore_filter',
        'excluded_published_ratio_status': 'source_participants_per_provider_zero_ignored_density_recomputed_from_positive_primitive_counts',
    }.items():
        if column not in out:
            out[column] = np.nan if isinstance(value, int) else ''
        out.loc[raw.index, column] = value
    return out.reset_index()


def build_support_panel(canonical: pd.DataFrame, raw_dir: Path = RAW_NDIA_DIR) -> pd.DataFrame:
    """Return one row per canonical date/geography/service, preserving gaps."""
    canonical = canonical.copy()
    required = set(KEYS + ['quarter', 'state_acronym', 'population_2025_erp', *CORE_METRICS])
    if not required.issubset(canonical):
        raise ValueError(f'Canonical panel missing fields: {sorted(required - set(canonical))}')
    canonical['quarter_end_date'] = _dates(canonical.quarter_end_date)
    if canonical.duplicated(KEYS).any():
        raise ValueError('Canonical data must have unique date/geography keys')
    context = [c for c in canonical if c in {'quarter', 'quarter_end_date', 'calendar_year', 'calendar_quarter',
               'financial_year', 'financial_year_quarter', 'geography_level', 'ndis_service_area',
               'state_acronym', 'remoteness_category', 'remoteness_basis', 'remoteness_benchmark_status',
               'population_reference_year', 'is_latest_release', 'source_period_end_date', 'source_release_date'}
               or c.startswith(('population_', 'remoteness_')) or c in {'original_population_2025_erp'}]
    parts = []
    for service in SUPPORT_TYPES:
        part = canonical[context].copy()
        part['support_type'] = service
        part['service_type'] = service
        part['service_type_definition'] = DEFINITIONS[service]
        part['service_type_taxonomy'] = 'all_support_total' if service == 'All supports' else 'overlapping_explicit_item_or_category_group'
        part['service_types_may_overlap'] = service != 'All supports'
        for metric in CORE_METRICS:
            observed = canonical[metric].notna() if service == 'All supports' else pd.Series(False, index=canonical.index)
            part[metric] = canonical[metric] if service == 'All supports' else np.nan
            part[f'{metric}_availability'] = np.where(observed, 'observed', 'unavailable_not_in_retained_sources')
            status = canonical.get(f'{metric}_source_status', pd.Series('canonical_retained_source', index=canonical.index))
            part[f'{metric}_source'] = np.where(observed, 'canonical:' + status.astype(str), '')
            part[f'{metric}_basis'] = BASES[metric] if service == 'All supports' else ''
        parts.append(part)
    panel = pd.concat(parts, ignore_index=True)
    raw_dir = Path(raw_dir)
    panel = _add_sil(panel, canonical, raw_dir / 'sil_participants.csv')
    national_sil = raw_dir / 'sil_national_reviewed.csv'
    if national_sil.exists():
        receipt = json.loads(national_sil.with_suffix('.provenance.json').read_text(encoding='utf-8'))
        if receipt.get('normalised_sha256') != hashlib.sha256(national_sil.read_bytes()).hexdigest():
            raise ValueError('Reviewed national SIL counts do not match the source receipt')
        reviewed = pd.read_csv(national_sil)
        if not (reviewed.ndis_service_area.eq('Australia') & reviewed.support_type.eq('Supported independent living (SIL)')).all():
            raise ValueError('Reviewed national SIL extract must retain its exact geography and service')
        panel = _merge_explicit_metrics(panel, national_sil)
    panel = _add_reviewed_explore(panel, raw_dir / 'explore_support_coordination_national.csv')
    panel = _add_reviewed_explore(panel, raw_dir / 'explore_support_coordination_local.csv')
    panel = _merge_explicit_metrics(panel, raw_dir / 'service_type_metrics.csv')
    observations = [_payment_observations(path, canonical) for path in sorted(raw_dir.glob('payments_????-??-??.csv'))]
    observations = [x for x in observations if not x.empty]
    if observations:
        payments = pd.concat(observations, ignore_index=True)
        if payments.duplicated(KEYS + ['support_type']).any():
            raise ValueError('Multiple payment releases overlap on exact date/geography/type')
        panel = panel.merge(payments, on=KEYS + ['support_type'], how='left', validate='one_to_one')
    for col in ('reported_item_payments', 'suppressed_item_count', 'suppressed_participant_item_count',
                'source_item_count', 'item_participant_count_sum_not_unique'):
        if col not in panel:
            panel[col] = np.nan
    for col in ('payment_source', 'payment_exposure_basis'):
        if col not in panel:
            panel[col] = ''
        panel[col] = panel[col].fillna('')
    if 'payment_status' not in panel:
        panel['payment_status'] = 'unavailable_no_matching_source_items'
    panel['payment_status'] = panel.payment_status.fillna('unavailable_no_matching_source_items')
    population = pd.to_numeric(panel.population_2025_erp, errors='coerce')
    if 'population_denominator_status' in panel:
        population = population.mask(panel.population_denominator_status.fillna('').str.startswith('quarantined_'))
    count = panel.funded_plans_count
    providers = panel.active_provider_count_quarter
    panel['funded_plans_per_1000'] = count / population.where(population.gt(0)) * 1000
    panel['providers_per_1000_plans'] = providers / count.where(count.gt(0)) * 1000
    panel['providers_per_100_plans'] = providers / count.where(count.gt(0)) * 100
    panel['funded_plans_per_active_provider_quarter'] = count / providers.where(providers.gt(0))
    panel['core_metric_observation_count'] = panel[list(CORE_METRICS)].notna().sum(axis=1)
    return panel.sort_values(KEYS + ['support_type']).reset_index(drop=True)


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=path.parent,
                                     prefix=path.name + '.', suffix='.tmp', delete=False) as handle:
        handle.write(text)
        temp = Path(handle.name)
    os.replace(temp, path)


def publish_support_panel(canonical: pd.DataFrame | None = None, raw_dir: Path = RAW_NDIA_DIR,
                          output_path: Path = SUPPORT_OUTPUT) -> pd.DataFrame:
    uses_retained_canonical = canonical is None
    canonical = pd.read_csv(CANONICAL_OUTPUT, low_memory=False) if canonical is None else canonical
    panel = build_support_panel(canonical, raw_dir)
    output_path = Path(output_path)
    csv_text = panel.to_csv(index=False, lineterminator='\n')
    _atomic_text(output_path, csv_text)
    paths = [*sorted(Path(raw_dir).glob('payments_????-??-??.csv'))]
    paths += [p for p in [Path(raw_dir) / 'sil_participants.csv',
                         Path(raw_dir) / 'sil_national_reviewed.csv',
                         Path(raw_dir) / 'sil_national_reviewed.provenance.json',
                         Path(raw_dir) / 'explore_support_coordination_national.csv',
                         Path(raw_dir) / 'explore_support_coordination_national.provenance.json',
                         Path(raw_dir) / 'explore_support_coordination_local.csv',
                         Path(raw_dir) / 'explore_support_coordination_local.provenance.json',
                         Path(raw_dir) / 'service_type_metrics.csv'] if p.exists()]
    receipt = {'generated_at_utc': datetime.now(timezone.utc).isoformat(),
               'grain': 'quarter_end_date, ndis_service_area, support_type',
               'row_count': len(panel), 'quarter_count': panel.quarter_end_date.nunique(),
               'geography_count': panel.ndis_service_area.nunique(), 'support_types': list(SUPPORT_TYPES),
               'output_sha256': hashlib.sha256(csv_text.encode('utf-8')).hexdigest(),
               'canonical_input_kind': 'retained_file' if uses_retained_canonical else 'provided_dataframe',
               'canonical_input_sha256': hashlib.sha256(canonical.to_csv(index=False, lineterminator='\n').encode('utf-8')).hexdigest(),
               'canonical_retained_file': _source_receipt(CANONICAL_OUTPUT) if uses_retained_canonical else None,
               'inputs': [_source_receipt(p) for p in paths],
               'mapping_definitions': DEFINITIONS, 'speech_item_codes': sorted(SPEECH_CODES),
               'builder_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               'core_metric_bases': BASES, 'reviewed_SC_explore_bases': EXPLORE_BASES,
               'limitations': ['Service types overlap; never sum them into an all-support total.',
                              'Item participant counts are not unique across items and are not funded-plan counts.',
                              'Payments are preceding-12-month flows; SIL funded participants are current-plan stocks.',
                              'Suppressed/unpublished measures remain missing; fine types never inherit area/class metrics.',
                              'Reported item payment totals with suppression are incomplete, not full service expenditure.',
                              'Unclassified self-managed payments cannot be assigned to a profession from item descriptions.',
                              'National item-payment subtotals remain missing when only national category aggregates are published.',
                              'National and service-area Support Coordination Explore funding/providers use six-month exposure; never compare their levels directly with annualised funding/quarterly registered provider series.',
                              'Explore exact six-month exposure start/end and any lag remain unverified; no dates are inferred.',
                              'Payment row grain retains class, category, item code and description; codes can have separate historical descriptions.',
                              'Description-based groups are bounded by explicit item descriptions, not exhaustive profession demand.'],
               'availability_counts_by_type': {k: {m: int(g[m].notna().sum()) for m in CORE_METRICS}
                                                for k, g in panel.groupby('support_type')}}
    _atomic_text(output_path.with_suffix('.provenance.json'), json.dumps(receipt, indent=2) + '\n')
    return panel


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sil-download', type=Path)
    parser.add_argument('--raw-dir', type=Path, default=RAW_NDIA_DIR)
    parser.add_argument('--output', type=Path, default=SUPPORT_OUTPUT)
    args = parser.parse_args()
    if args.sil_download:
        retain_sil_source(args.sil_download, args.raw_dir)
    panel = publish_support_panel(raw_dir=args.raw_dir, output_path=args.output)
    print(json.dumps({'path': str(args.output), 'rows': len(panel),
                      'support_types': len(SUPPORT_TYPES), 'quarters': panel.quarter_end_date.nunique()}))


if __name__ == '__main__':
    main()
