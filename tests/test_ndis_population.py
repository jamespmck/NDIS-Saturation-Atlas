import numpy as np
import pandas as pd

from src.ndis_population import audit_population_context, merge_audited_population, rebuild_population_context


def _context(rows):
    return pd.DataFrame(rows, columns=['ndis_service_area', 'population_2025_erp',
                                       'lga_count_population', 'matched_lga_count_population'])


def _lgas():
    return pd.DataFrame({'lga_name_abs': ['East Arnhem', 'Hume', 'Merri-bek'],
                         'population_2025_erp': [8130, 278885, 189108]})


def test_partial_lga_match_is_quarantined_without_inventing_a_renamed_lga():
    audit = audit_population_context(_context([
        ['Hume Moreland', 278885, 2, 1], ['ACT', 484630, 3, 1],
        ['Complete', 10000, 2, 2], ['ALL', 27411454, 562, 542],
    ]), _lgas()).set_index('ndis_service_area')
    for area in ['Hume Moreland', 'ACT']:
        assert pd.isna(audit.loc[area, 'population_2025_erp'])
        assert audit.loc[area, 'population_denominator_status'] == 'quarantined_incomplete_lga_match'
    assert audit.loc['Hume Moreland', 'original_population_2025_erp'] == 278885
    assert audit.loc['Hume Moreland', 'population_match_coverage'] == .5
    assert audit.loc['ACT', 'population_match_coverage'] == 1 / 3
    assert audit.loc['Complete', 'population_2025_erp'] == 10000
    assert audit.loc['Australia', 'population_2025_erp'] == 27411454


def test_exact_unique_single_lga_recovery_retains_the_original_match_coverage():
    audit = audit_population_context(_context([
        ['East Arnhem', 0, 1, 0], ['Hume Moreland', np.nan, 2, 0],
    ]), _lgas()).set_index('ndis_service_area')
    assert audit.loc['East Arnhem', 'population_2025_erp'] == 8130
    assert audit.loc['East Arnhem', 'population_match_coverage'] == 0
    assert audit.loc['East Arnhem', 'population_denominator_status'] == 'recovered_exact_single_lga_abs_2025_erp'
    assert pd.isna(audit.loc['Hume Moreland', 'population_2025_erp'])


def test_ambiguous_source_records_and_invalid_counts_do_not_become_denominators():
    lgas = pd.concat([_lgas(), _lgas().iloc[[0]]], ignore_index=True)
    audit = audit_population_context(_context([
        ['East Arnhem', 0, 1, 0], ['Duplicate', 100, 1, 1], ['Duplicate', 200, 1, 1],
        ['Impossible', 9000, 2, 3], ['Unknown', 9000, np.nan, np.nan],
        ['Fractional count', 9000, 2.5, 2.5], ['Infinite', np.inf, 1, 1],
    ]), lgas)
    assert audit.ndis_service_area.is_unique
    assert audit.population_2025_erp.isna().all()
    by_area = audit.set_index('ndis_service_area')
    assert by_area.loc['East Arnhem', 'population_denominator_status'] == 'quarantined_ambiguous_single_lga_name'
    assert by_area.loc['Duplicate', 'population_denominator_status'] == 'quarantined_ambiguous_context'


def test_merge_does_not_restore_seed_population_for_quarantined_or_missing_areas():
    audit = audit_population_context(_context([
        ['Hume Moreland', 278885, 2, 1], ['East Arnhem', 0, 1, 0],
        ['Australia', 27000000, 562, 542],
    ]), _lgas())
    seed = pd.DataFrame({'ndis_service_area': ['Hume Moreland', 'Hume Moreland', 'Unknown area', 'East Arnhem', 'Australia'],
                         'quarter': ['Q1', 'Q2', 'Q2', 'Q2', 'Q2'],
                         'population_2025_erp': [278885, 467993, 9999, 500, 27411454]})
    merged = merge_audited_population(seed, audit)
    assert merged.loc[merged.ndis_service_area.isin(['Hume Moreland', 'Unknown area']), 'population_2025_erp'].isna().all()
    assert merged.loc[merged.ndis_service_area.eq('East Arnhem'), 'population_2025_erp'].iloc[0] == 8130
    assert merged.loc[merged.ndis_service_area.eq('Australia'), 'population_2025_erp'].iloc[0] == 27411454
    assert merged.loc[merged.ndis_service_area.eq('Unknown area'), 'population_denominator_status'].iloc[0] == 'quarantined_missing_population_context'


def test_current_context_audit_withholds_unresolved_partial_denominators():
    context = pd.read_csv('data/processed/service_area_geography_context_2021_2025.csv')
    lgas = pd.read_csv('data/processed/lga_population_2025_erp.csv')
    canonical = pd.read_csv('data/published/master_ndis_service_area_quarter.csv')
    names = canonical.loc[canonical.geography_level.eq('NDIS service area') & canonical.is_latest_release, 'ndis_service_area'].unique()
    audit = audit_population_context(context, lgas).set_index('ndis_service_area').loc[names]
    assert len(audit) == 80
    unresolved_partial = (audit.matched_lga_count_population.lt(audit.lga_count_population)
                          & ~audit.population_denominator_status.eq('recovered_exact_single_lga_abs_2025_erp'))
    assert audit.loc[unresolved_partial, 'population_2025_erp'].isna().all()
    usable = ~audit.population_denominator_status.str.startswith('quarantined_')
    assert audit.loc[usable, 'population_2025_erp'].gt(0).all()


def _mapping(rows):
    return pd.DataFrame(rows, columns=['RsdsInSrvcDstrctNm', 'LGACd2021', 'LGANm2021'])


def test_rebuild_requires_an_explicit_code_alias_and_excludes_nonspatial_lgas():
    mapping = _mapping([
        ['Hume Moreland', '23270', 'Hume (C)'], ['Hume Moreland', '25250', 'Moreland (C)'],
        ['ACT', '89399', 'Unincorporated ACT'],
        ['ACT', '89799', 'Migratory - Offshore - Shipping (ACT)'], ['ACT', '89499', 'NO usual address (ACT)'],
    ])
    population = pd.DataFrame({'lga_code_2021': ['23270', '24700', '89399'],
                               'lga_name_abs': ['Hume', 'Merri-bek', 'Unincorporated ACT'],
                               'population_2025_erp': [278885, 189108, 484630]})
    withheld = rebuild_population_context(mapping, population).set_index('ndis_service_area')
    assert pd.isna(withheld.loc['Hume Moreland', 'population_2025_erp'])
    assert withheld.loc['Hume Moreland', 'population_match_coverage'] == .5
    fixed = rebuild_population_context(mapping, population, {'25250': '24700'},
                                       independent_national_population=27613654).set_index('ndis_service_area')
    assert fixed.loc['Hume Moreland', 'population_2025_erp'] == 467993
    assert fixed.loc['Hume Moreland', 'explicit_population_alias_count'] == 1
    assert fixed.loc['ACT', 'population_2025_erp'] == 484630
    assert fixed.loc['ACT', 'lga_count_population'] == 1
    assert fixed.loc['ACT', 'excluded_nonspatial_lga_count'] == 2
    assert fixed.loc['Australia', 'population_2025_erp'] == 27613654
    seed = pd.DataFrame({'ndis_service_area': ['Australia'], 'population_2025_erp': [27411454]})
    merged = merge_audited_population(seed, fixed.reset_index())
    assert merged.population_2025_erp.iloc[0] == 27613654


def test_rebuild_quarantines_cross_district_overlaps_instead_of_inventing_weights():
    mapping = _mapping([['Area A', '1', 'Shared LGA'], ['Area B', '2', 'Old shared LGA']])
    population = pd.DataFrame({'lga_code_2021': ['1'], 'lga_name_abs': ['Shared LGA'],
                               'population_2025_erp': [10000]})
    audit = rebuild_population_context(mapping, population, {'2': '1'})
    assert audit.population_2025_erp.isna().all()
    assert audit.population_denominator_status.eq('quarantined_overlapping_lga_allocation').all()
    assert audit.overlapping_population_lga_count.eq(1).all()


def test_authoritative_mapping_rebuild_covers_all_current_areas_without_overlap():
    mapping = pd.read_csv('data/raw/ndia/service_district_to_lga_2021.csv', dtype=str)
    population = pd.read_csv('data/processed/lga_population_2025_erp.csv')
    canonical = pd.read_csv('data/published/master_ndis_service_area_quarter.csv')
    names = canonical.loc[canonical.geography_level.eq('NDIS service area') & canonical.is_latest_release, 'ndis_service_area'].unique()
    audit = rebuild_population_context(mapping, population, {'25250': '24700'},
                                       independent_national_population=27613654).set_index('ndis_service_area')
    areas = audit.loc[names]
    assert len(areas) == 80
    assert areas.population_2025_erp.notna().all()
    assert areas.population_match_coverage.eq(1).all()
    assert areas.overlapping_population_lga_count.eq(0).all()
    assert areas.loc['Hume Moreland', 'population_2025_erp'] == 467993
    assert areas.loc['ACT', 'excluded_nonspatial_lga_count'] == 2
    assert areas.loc['East Arnhem', 'population_2025_erp'] == 8130
