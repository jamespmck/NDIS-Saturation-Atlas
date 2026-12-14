"""Independent, small population-composition examples for district grouping."""

import numpy as np
import pandas as pd
import pytest

from src.ndis_remoteness import CLASSES, SHARE_FIELDS, build_remoteness


def _sources(populations, classes, *, district='Example district'):
    mesh_codes = [f'{10000000000 + n:011d}' for n in range(len(populations))]
    sa1_codes = [f'{20000000000 + n:011d}' for n in range(len(populations))]
    counts = pd.DataFrame({'MB_CODE_2021': mesh_codes, 'Person': populations})
    mesh_sa1 = pd.DataFrame({'MB_CODE_2021': mesh_codes, 'SA1_CODE_2021': sa1_codes})
    mesh_lga = pd.DataFrame({'MB_CODE_2021': mesh_codes, 'LGA_CODE_2021': ['12345'] * len(populations),
                             'LGA_NAME_2021': ['Example LGA'] * len(populations)})
    sa1_ra = pd.DataFrame({'SA1_CODE_2021': sa1_codes, 'RA_NAME_2021': classes})
    districts = pd.DataFrame({'RsdsInSrvcDstrctNm': [district], 'LGACd2021': ['12345'],
                              'LGANm2021': ['Example LGA']})
    return counts, mesh_sa1, mesh_lga, sa1_ra, districts


def test_residents_determine_dominance_even_when_mesh_count_and_land_area_favour_another_class():
    sources = _sources([1000, 1, 1], [CLASSES[0], CLASSES[3], CLASSES[3]])
    # Two almost unpopulated remote blocks cover far more land than the city.
    sources[2]['AREA_ALBERS_SQKM'] = [1, 5000, 5000]
    context, detail, audit = build_remoteness(*sources)
    area = context.iloc[0]
    assert area.remoteness_category == CLASSES[0]
    assert area.remoteness_population_2021 == 1002
    assert area.remoteness_share_major_cities == pytest.approx(1000 / 1002)
    assert area.remoteness_share_remote == pytest.approx(2 / 1002)
    assert area.remoteness_majority_class
    assert detail.mesh_blocks.sum() == 3
    assert detail.population_2021.sum() == 1002
    assert audit['census_usual_residents_2021'] == 1002
    assert audit['assigned_residents_2021'] == 1002
    assert audit['joins_preserve_population'] is True


@pytest.mark.parametrize('source_index,key,label', [
    (0, 'MB_CODE_2021', 'Census counts'),
    (1, 'MB_CODE_2021', 'Mesh-block SA1 allocation'),
    (2, 'MB_CODE_2021', 'Mesh-block LGA allocation'),
    (3, 'SA1_CODE_2021', 'SA1 remoteness allocation'),
])
def test_duplicate_count_or_allocation_keys_are_rejected(source_index, key, label):
    sources = list(_sources([10, 20], [CLASSES[0], CLASSES[1]]))
    sources[source_index] = pd.concat([sources[source_index], sources[source_index].iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match=label):
        build_remoteness(*sources)


def test_cross_district_lga_overlap_is_rejected_before_residents_can_be_replicated():
    sources = list(_sources([10, 20], [CLASSES[0], CLASSES[1]]))
    other = sources[4].assign(RsdsInSrvcDstrctNm='Overlapping district')
    sources[4] = pd.concat([sources[4], other], ignore_index=True)
    with pytest.raises(ValueError, match='overlapping districts are not replicated'):
        build_remoteness(*sources)


def test_identical_district_rows_dedupe_without_double_counting_population():
    sources = list(_sources([100, 20], [CLASSES[0], CLASSES[1]]))
    sources[4] = pd.concat([sources[4], sources[4]], ignore_index=True)
    context, detail, audit = build_remoteness(*sources)
    assert len(context) == 1
    assert context.iloc[0].remoteness_population_2021 == 120
    assert detail.population_2021.sum() == 120
    assert audit['mapped_lgas'] == 1
    assert audit['assigned_residents_2021'] == 120


@pytest.mark.parametrize('unknown', [5, 6])
def test_unknown_population_that_can_tie_or_reverse_the_leader_withholds_classification(unknown):
    context, _, _ = build_remoteness(*_sources([50, 45, unknown], [CLASSES[0], CLASSES[1], 'Unknown']))
    area = context.iloc[0]
    assert area.remoteness_benchmark_status == 'unavailable_ambiguous_population_class'
    assert area.remoteness_category == 'Not classified'
    assert area.remoteness_unclassified_population_2021 == unknown
    assert area.remoteness_population_2021 == 95 + unknown


def test_exact_tie_without_unknown_population_is_withheld():
    context, _, _ = build_remoteness(*_sources([50, 50], [CLASSES[0], CLASSES[1]]))
    assert context.iloc[0].remoteness_category == 'Not classified'
    assert context.iloc[0].remoteness_benchmark_status == 'unavailable_ambiguous_population_class'


@pytest.mark.parametrize('unknown_kind', ['unrecognised_label', 'missing_ra_value', 'missing_ra_record'])
def test_unknown_unable_to_change_leader_stays_in_population_denominator(unknown_kind):
    sources = list(_sources([60, 30, 10], [CLASSES[0], CLASSES[1], 'Unknown']))
    if unknown_kind == 'missing_ra_value':
        sources[3].loc[2, 'RA_NAME_2021'] = None
    elif unknown_kind == 'missing_ra_record':
        sources[3] = sources[3].iloc[:2]
    context, detail, audit = build_remoteness(*sources)
    area = context.iloc[0]
    assert area.remoteness_category == CLASSES[0]
    assert area.remoteness_benchmark_status == 'validated_population_weighted_remoteness'
    assert area.remoteness_population_2021 == 100
    assert area.remoteness_population_coverage == .9
    assert area.remoteness_dominant_population_share == .6  # Not 60/90.
    assert area.remoteness_share_inner_regional == .3
    assert area[list(SHARE_FIELDS)].sum() == pytest.approx(.9)
    assert detail.population_share.sum() == pytest.approx(1)
    assert detail.loc[detail['class'].eq('Unclassified'), 'population_share'].item() == .1
    assert audit['assigned_unclassified_residents_2021'] == 10


def test_population_plurality_does_not_become_a_claim_of_majority():
    context, _, _ = build_remoteness(*_sources([40, 35, 25], CLASSES[:3]))
    area = context.iloc[0]
    assert area.remoteness_category == CLASSES[0]
    assert area.remoteness_dominant_population_share == .4
    assert not area.remoteness_majority_class
    assert 'plurality below 50%' in area.remoteness_geography_note


def test_zero_resident_population_does_not_create_a_valid_class_or_zero_coverage():
    context, detail, _ = build_remoteness(*_sources([0, 0], CLASSES[:2]))
    area = context.iloc[0]
    assert area.remoteness_benchmark_status == 'unavailable_no_resident_population'
    assert area.remoteness_category == 'Not classified'
    assert pd.isna(area.remoteness_population_coverage)
    assert pd.isna(area.remoteness_dominant_population_share)
    assert area[list(SHARE_FIELDS)].isna().all()
    assert detail.population_share.isna().all()


def test_remoteness_reference_population_is_independent_of_fixed_2025_erp_rate_denominators():
    sources = list(_sources([60, 40], CLASSES[:2]))
    baseline, baseline_detail, baseline_audit = build_remoteness(*sources)
    # The district's later ERP is not the Census composition source, even when
    # supplied alongside the mapping and mesh-block input records.
    sources[0]['population_2025_erp'] = [1, 999999999]
    sources[4]['population_2025_erp'] = 999999999
    sources[4]['population_reference_year'] = 2025
    rebuilt, detail, audit = build_remoteness(*sources)
    pd.testing.assert_frame_equal(rebuilt, baseline)
    pd.testing.assert_frame_equal(detail, baseline_detail)
    assert rebuilt.iloc[0].remoteness_reference_year == 2021
    assert rebuilt.iloc[0].remoteness_population_2021 == 100
    assert audit['census_usual_residents_2021'] == baseline_audit['census_usual_residents_2021'] == 100


def test_positive_residents_with_missing_mesh_allocation_are_rejected():
    sources = list(_sources([10, 20], CLASSES[:2]))
    sources[1] = sources[1].iloc[:1]
    with pytest.raises(ValueError, match='Positive resident population is missing'):
        build_remoteness(*sources)


@pytest.mark.parametrize('invalid_population', [np.nan, np.inf, -1])
def test_incomplete_or_invalid_census_populations_are_rejected(invalid_population):
    sources = list(_sources([10, 20], CLASSES[:2]))
    sources[0]['Person'] = [10, invalid_population]
    with pytest.raises(ValueError, match='finite, non-negative and complete'):
        build_remoteness(*sources)
