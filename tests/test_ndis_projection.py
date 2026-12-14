"""Leakage, fitted learning and missing-safe support-specific projections."""
import numpy as np
import pandas as pd
import pytest

from ndis_projection import BASE_METRICS, FEATURES, _samples, _tail, _learn, project_panel, _project_core, _fit_time_trend, _time_trend_value


def _panel():
    dates = pd.date_range('2024-06-30', periods=9, freq='QE')
    records = []
    for number, area in enumerate([f'Area {i}' for i in range(6)] + ['Australia']):
        for step, date in enumerate(dates):
            records.append({
                'quarter_end_date': date, 'quarter': str(date.to_period('Q')),
                'ndis_service_area': area, 'geography_level': 'National' if area == 'Australia' else 'NDIS service area',
                'state_acronym': 'AU' if area == 'Australia' else 'NSW', 'support_type': 'All supports',
                'population_2025_erp': 10000 * (number + 1), 'population_denominator_status': 'validated',
                'funded_plans_count': (200 + number * 30) * (1 + .025 * step + .004 * step ** 2),
                'mean_plan_funding': (10000 + number * 200) * (1 + .015 * step + .003 * step ** 2),
                'mean_plan_utilisation': 55 + number + .3 * step + .06 * step ** 2,
                'active_provider_count_quarter': (20 + number * 2) * (1 + .012 * step + .002 * step ** 2),
            })
    return pd.DataFrame(records)


def test_fitted_ridge_predicts_real_future_quarters_and_coherent_ratios():
    panel = _panel()
    prediction, diagnostics = project_panel(panel, horizon=4)
    latest = panel.quarter_end_date.max()
    assert prediction.kind.eq('Projection').all()
    assert sorted(prediction.quarter_end_date.unique()) == list(pd.date_range(latest + pd.offsets.QuarterEnd(), periods=4, freq='QE'))
    assert len(prediction) == 7 * 6 * 4
    assert diagnostics.model_fitted.all()
    assert diagnostics.alpha.gt(0).all()
    coefficients = diagnostics[[name+'_coefficient' for name in FEATURES]].to_numpy()
    assert np.isfinite(coefficients).all()
    assert np.abs(coefficients).max() > 1e-4
    assert diagnostics.independent_evaluation_origins.eq(1).all()
    assert diagnostics.evaluation_rows.eq(6).all()  # National is not added to training/evaluation areas.
    assert diagnostics.selection_train_through.lt(diagnostics.evaluation_period).all()
    assert diagnostics.production_train_through.eq(latest).all()
    wide = prediction.pivot(index=['ndis_service_area', 'quarter_end_date'], columns='metric', values='value')
    populations = panel.drop_duplicates('ndis_service_area').set_index('ndis_service_area').population_2025_erp
    expected_rates = wide.funded_plans_count / wide.index.get_level_values('ndis_service_area').map(populations) * 1000
    np.testing.assert_allclose(wide.funded_plans_per_1000, expected_rates)
    np.testing.assert_allclose(wide.providers_per_1000_plans, wide.active_provider_count_quarter / wide.funded_plans_count * 1000)
    assert prediction.loc[prediction.metric.eq('mean_plan_utilisation'), 'value'].between(0, 100).all()
    latest_plans = panel.loc[panel.quarter_end_date.eq(latest)].set_index('ndis_service_area').funded_plans_count
    first = prediction.loc[prediction.metric.eq('funded_plans_count') & prediction.horizon_quarters.eq(1)].set_index('ndis_service_area').value
    assert not np.allclose(first.loc[latest_plans.index], latest_plans)


def test_later_actual_rows_cannot_change_an_as_of_projection():
    panel = _panel()
    cutoff = panel.quarter_end_date.max()
    future = panel.loc[panel.quarter_end_date.eq(cutoff)].copy()
    future.quarter_end_date = cutoff + pd.offsets.QuarterEnd()
    future[list(BASE_METRICS)] *= 10
    base, evidence = project_panel(panel, as_of=cutoff)
    augmented, later_evidence = project_panel(pd.concat([panel, future], ignore_index=True), as_of=cutoff)
    pd.testing.assert_frame_equal(base, augmented)
    pd.testing.assert_frame_equal(evidence, later_evidence)


def test_alpha_selection_does_not_use_the_independent_latest_target():
    panel = _panel()
    _, before = project_panel(panel)
    changed = panel.copy()
    changed.loc[changed.quarter_end_date.eq(changed.quarter_end_date.max()), list(BASE_METRICS)] *= 1.1
    _, after = project_panel(changed)
    np.testing.assert_allclose(before.alpha, after.alpha)
    np.testing.assert_allclose(before.cv_normalised_mae, after.cv_normalised_mae)
    assert not np.allclose(before.evaluation_normalised_mae, after.evaluation_normalised_mae)


def test_missing_latest_denominator_quarantine_and_retired_areas():
    panel = _panel()
    latest = panel.quarter_end_date.max()
    panel.loc[panel.ndis_service_area.eq('Area 0') & panel.quarter_end_date.eq(latest), 'mean_plan_funding'] = np.nan
    panel.loc[panel.ndis_service_area.eq('Area 0') & panel.quarter_end_date.eq(latest), 'active_provider_count_quarter'] = np.nan
    panel.loc[panel.ndis_service_area.eq('Area 1'), 'population_denominator_status'] = 'quarantined_incomplete_lga_match'
    retired = panel.loc[panel.ndis_service_area.eq('Area 2') & panel.quarter_end_date.lt(latest)].copy()
    retired.ndis_service_area = 'Retired area'
    projection, _ = project_panel(pd.concat([panel, retired], ignore_index=True))
    assert 'Retired area' not in projection.ndis_service_area.tolist()
    missing = projection.loc[projection.ndis_service_area.eq('Area 0') & projection.metric.isin(['mean_plan_funding', 'providers_per_1000_plans'])]
    assert missing.value.isna().all()
    assert missing.forecast_status.str.startswith('Unavailable').all()
    quarantined = projection.loc[projection.ndis_service_area.eq('Area 1') & projection.metric.eq('funded_plans_per_1000')]
    assert quarantined.value.isna().all()
    assert quarantined.forecast_status.str.contains('quarantined').all()


def test_support_filter_does_not_copy_missing_metrics_from_all_supports():
    panel = _panel()
    category = panel.copy()
    category.support_type = 'Speech Therapy'
    category.funded_plans_count *= .2
    category.mean_plan_funding = np.nan
    projection, diagnostics = project_panel(pd.concat([panel, category], ignore_index=True), support_type='Speech Therapy')
    assert projection.support_type.eq('Speech Therapy').all()
    assert projection.loc[projection.metric.eq('mean_plan_funding'), 'value'].isna().all()
    assert not diagnostics.set_index('metric').loc['mean_plan_funding', 'model_fitted']
    all_projection, _ = project_panel(panel)
    category_counts = projection.loc[projection.metric.eq('funded_plans_count'), 'value']
    all_counts = all_projection.loc[all_projection.metric.eq('funded_plans_count'), 'value']
    np.testing.assert_allclose(category_counts, all_counts * .2, rtol=.01)


def test_sparse_and_nonconsecutive_histories_are_explicit_persistence_fallbacks():
    panel = _panel()
    dates = sorted(panel.quarter_end_date.unique())
    sparse = panel.loc[panel.ndis_service_area.eq('Area 0') & panel.quarter_end_date.isin(dates[-3:])].copy()
    sparse.ndis_service_area = 'Sparse'
    gap = panel.loc[panel.ndis_service_area.eq('Area 0') & panel.quarter_end_date.isin([dates[-5], dates[-4], dates[-2], dates[-1]])].copy()
    gap.ndis_service_area = 'Gapped'
    projection, _ = project_panel(pd.concat([panel, sparse, gap], ignore_index=True))
    for name in ['Sparse', 'Gapped']:
        selected = projection.loc[projection.ndis_service_area.eq(name) & projection.metric.isin(BASE_METRICS)]
        assert selected.model.eq('Persistence fallback').all()
        assert selected.forecast_status.str.contains('fewer than four consecutive').all()
        assert selected.groupby('metric').value.nunique().eq(1).all()


def test_projection_horizon_and_duplicate_key_guards():
    panel = _panel()
    with pytest.raises(ValueError, match='1 to 8'):
        project_panel(panel, horizon=9)
    with pytest.raises(ValueError, match='duplicate'):
        project_panel(pd.concat([panel, panel.iloc[[0]]], ignore_index=True))


def _with_bases(panel):
    panel = panel.copy()
    for metric in BASE_METRICS:
        panel[metric + '_basis'] = 'stable_' + metric
    return panel


@pytest.mark.parametrize('metric', BASE_METRICS)
def test_training_windows_and_tails_stop_at_primitive_basis_changes(metric):
    history = _with_bases(_panel().loc[lambda p: p.ndis_service_area.eq('Area 0')])
    dates = sorted(history.quarter_end_date.unique())
    assert len(_samples(history, metric)) == 5
    # A training sample contains four lags AND its target; none may span the
    # definition change, including a change on the target observation itself.
    history.loc[history.quarter_end_date.ge(dates[4]), metric + '_basis'] = 'changed_exposure_or_management_scope'
    samples = _samples(history, metric)
    assert samples.target_date.tolist() == [dates[-1]]
    assert _tail(history, metric) == history.loc[history.quarter_end_date.ge(dates[4]), metric].tolist()
    other = next(name for name in BASE_METRICS if name != metric)
    assert len(_samples(history, other)) == 5


@pytest.mark.parametrize('metric', ['mean_plan_funding', 'active_provider_count_quarter'])
def test_recent_exposure_or_provider_scope_change_uses_labelled_persistence(metric):
    panel = _with_bases(_panel())
    dates = sorted(panel.quarter_end_date.unique())
    selected = panel.ndis_service_area.eq('Area 0')
    panel.loc[selected & panel.quarter_end_date.ge(dates[-2]), metric + '_basis'] = 'new_six_month_all_management_scope'
    prediction, _ = project_panel(panel, horizon=2)
    changed = prediction.loc[prediction.ndis_service_area.eq('Area 0') & prediction.metric.eq(metric)]
    latest = panel.loc[selected & panel.quarter_end_date.eq(dates[-1]), metric].iloc[0]
    assert changed.value.eq(latest).all()
    assert changed.model.eq('Persistence fallback').all()
    assert changed.forecast_status.str.contains('latest measurement basis').all()
    untouched = prediction.loc[prediction.ndis_service_area.eq('Area 0') & prediction.metric.eq('funded_plans_count')]
    assert untouched.model.str.startswith('Pooled Ridge').all()


def test_blank_declared_basis_is_not_filled_from_previous_quarters():
    panel = _with_bases(_panel())
    dates = sorted(panel.quarter_end_date.unique())
    selected = panel.ndis_service_area.eq('Area 0')
    panel.loc[selected & panel.quarter_end_date.eq(dates[-1]), 'mean_plan_funding_basis'] = '   '
    panel.loc[selected & panel.quarter_end_date.eq(dates[-2]), 'active_provider_count_quarter_basis'] = None
    history = panel.loc[selected]
    assert _tail(history, 'mean_plan_funding') == []
    assert len(_tail(history, 'active_provider_count_quarter')) == 1
    assert _samples(history, 'active_provider_count_quarter').target_date.max() == dates[-3]
    prediction, diagnostics = project_panel(panel, horizon=2)
    funding = prediction.loc[prediction.ndis_service_area.eq('Area 0') & prediction.metric.eq('mean_plan_funding')]
    assert funding.value.isna().all()
    assert funding.forecast_status.str.contains('no declared measurement basis').all()
    providers = prediction.loc[prediction.ndis_service_area.eq('Area 0') & prediction.metric.eq('active_provider_count_quarter')]
    assert providers.model.eq('Persistence fallback').all()
    assert providers.forecast_status.str.contains('latest measurement basis').all()
    assert diagnostics.basis_continuity_checked.all()


def test_four_consecutive_observations_after_a_basis_change_can_use_fitted_model():
    panel = _with_bases(_panel())
    dates = sorted(panel.quarter_end_date.unique())
    selected = panel.ndis_service_area.eq('Area 0')
    panel.loc[selected & panel.quarter_end_date.ge(dates[-4]), 'active_provider_count_quarter_basis'] = 'new_provider_scope'
    assert len(_tail(panel.loc[selected], 'active_provider_count_quarter')) == 4
    prediction, _ = project_panel(panel, horizon=1)
    providers = prediction.loc[prediction.ndis_service_area.eq('Area 0') & prediction.metric.eq('active_provider_count_quarter')]
    assert providers.model.str.startswith('Pooled Ridge').all()


def test_stable_basis_metadata_preserves_legacy_projection_values():
    panel = _panel()
    legacy, legacy_diagnostics = project_panel(panel, horizon=2)
    checked, checked_diagnostics = project_panel(_with_bases(panel), horizon=2)
    pd.testing.assert_frame_equal(legacy, checked)
    assert not legacy_diagnostics.basis_continuity_checked.any()
    assert checked_diagnostics.basis_continuity_checked.all()
    compare = ['alpha', 'cv_normalised_mae', 'evaluation_normalised_mae', 'intercept',
               *[name for name in checked_diagnostics if name.endswith('_coefficient')]]
    pd.testing.assert_frame_equal(legacy_diagnostics[compare], checked_diagnostics[compare])



def test_persistence_competes_on_development_folds_and_is_not_refitted(monkeypatch):
    import ndis_projection
    panel = _panel()
    panel['mean_plan_funding']=10000.  # A true flat series should retain persistence.
    latest = panel.quarter_end_date.max()
    fitted_target_dates = []
    class PoorCandidate:
        def predict(self, design):
            return np.full(len(design), .5)
    def poor_fit(samples, alpha):
        fitted_target_dates.append(samples.target_date.max())
        return PoorCandidate()
    monkeypatch.setattr(ndis_projection, '_fit', poor_fit)
    model, diagnostic = _learn(panel, 'mean_plan_funding', latest)
    assert model is None
    assert diagnostic['selection_model'] == 'Persistence'
    assert not diagnostic['model_fitted']
    assert diagnostic['ridge_candidate_fitted']
    assert diagnostic['cv_normalised_mae'] == diagnostic['cv_persistence_normalised_mae']
    assert diagnostic['cv_ridge_normalised_mae'] > diagnostic['cv_persistence_normalised_mae']
    assert diagnostic['evaluation_normalised_mae'] == diagnostic['persistence_normalised_mae']
    assert diagnostic['production_training_rows'] == 0
    assert fitted_target_dates and max(fitted_target_dates) < latest


def test_heldout_loss_does_not_reselect_the_development_winner():
    panel = _panel()
    latest = panel.quarter_end_date.max()
    _, before = _learn(panel, 'funded_plans_count', latest)
    panel.loc[panel.quarter_end_date.eq(latest), 'funded_plans_count'] *= .5
    _, after = _learn(panel, 'funded_plans_count', latest)
    assert before['selection_model'] == after['selection_model'] == 'Ridge'
    assert before['alpha'] == after['alpha']
    assert before['cv_normalised_mae'] == after['cv_normalised_mae']
    assert after['evaluation_normalised_mae'] > after['persistence_normalised_mae']
    assert after['model_fitted']


@pytest.mark.parametrize('suffix', ['_source', '_source_status'])
def test_unverified_inherited_sources_break_training_windows_and_projection_tails(suffix):
    panel = _with_bases(_panel())
    field = 'funded_plans_count' + suffix
    panel[field] = 'canonical:official_quarterly_source'
    first, latest = panel.quarter_end_date.min(), panel.quarter_end_date.max()
    panel.loc[panel.quarter_end_date.eq(first), field] = 'canonical:inherited_seed_unverified'
    area = panel.loc[panel.ndis_service_area.eq('Area 0')]
    assert len(_samples(area, 'funded_plans_count')) == 4
    assert len(_tail(area, 'funded_plans_count')) == 8
    panel.loc[panel.ndis_service_area.eq('Area 0') & panel.quarter_end_date.eq(latest), field] = 'inherited_seed_unverified'
    prediction, diagnostic = project_panel(panel, horizon=1)
    selected = prediction.loc[prediction.ndis_service_area.eq('Area 0') & prediction.metric.isin(['funded_plans_count', 'funded_plans_per_1000', 'providers_per_1000_plans'])]
    assert selected.value.isna().all()
    assert selected.forecast_status.str.contains('unverified|missing').all()
    check = diagnostic.set_index('metric').loc['funded_plans_count']
    assert check.source_verification_checked
    assert check.excluded_unverified_observations == 8


def test_horizon_evidence_never_invents_long_horizon_accuracy():
    import json
    _, diagnostic = project_panel(_panel(), horizon=8)
    evidence = [record for payload in diagnostic.horizon_evaluation_json for record in json.loads(payload)]
    assert {record['metric'] for record in evidence} == set(['funded_plans_count', 'mean_plan_funding', 'mean_plan_utilisation', 'active_provider_count_quarter', 'funded_plans_per_1000', 'providers_per_1000_plans'])
    assert any(record['evaluation_rows'] > 0 and record['horizon_quarters'] == 1 for record in evidence)
    long = [record for record in evidence if record['horizon_quarters'] == 8]
    assert all(record['evaluation_rows'] == 0 for record in long)
    assert all(record['status'] == 'no_eligible_verified_evidence' for record in long)
    assert all(record['normalised_level_mae'] is None for record in long)
    assert all(record['learned_model_evidence'] == 'no_ridge_forecasts_evaluated' for record in long)
    assert diagnostic.max_horizon_with_ridge_evaluation.le(5).all()


def test_verified_source_metadata_changes_evidence_not_retained_history():
    panel = _panel()
    original = panel.copy(deep=True)
    for metric in BASE_METRICS:
        panel[metric + '_source'] = 'canonical:official_source'
        panel.loc[panel.quarter_end_date.eq(panel.quarter_end_date.min()), metric + '_source'] = 'canonical:inherited_seed_unverified'
    values = panel[list(BASE_METRICS)].copy()
    _, diagnostic = project_panel(panel, horizon=2)
    pd.testing.assert_frame_equal(panel[list(BASE_METRICS)], values)
    pd.testing.assert_frame_equal(panel[list(BASE_METRICS)], original[list(BASE_METRICS)])
    assert diagnostic.source_verification_checked.all()
    assert diagnostic.excluded_unverified_observations.eq(7).all()


def test_time_trend_uses_earlier_observations_beyond_the_last_four():
    history=_panel().loc[lambda frame:frame.ndis_service_area.eq('Area 0')].copy()
    fitted=_fit_time_trend(history,'mean_plan_funding',.1)
    changed=history.copy()
    changed.loc[changed.index[:-4],'mean_plan_funding']*=.7
    other=_fit_time_trend(changed,'mean_plan_funding',.1)
    next_date=history.quarter_end_date.max()+pd.offsets.QuarterEnd()
    assert fitted['points']==len(history)==9
    assert fitted['first']==history.quarter_end_date.min()
    assert _time_trend_value(fitted,next_date)!=pytest.approx(_time_trend_value(other,next_date))


def test_four_quarter_service_history_can_fit_an_evaluated_full_history_trend():
    panel=_with_bases(_panel())
    panel=panel.loc[panel.quarter_end_date.isin(sorted(panel.quarter_end_date.unique())[-4:])].copy()
    panel['support_type']='Support coordination'
    for metric in BASE_METRICS:
        for _,indices in panel.groupby('ndis_service_area').groups.items():
            base=50. if metric=='mean_plan_utilisation' else 100.
            panel.loc[indices,metric]=base+np.arange(4)*2
    forecast,evidence=_project_core(panel,'Support coordination',4)
    assert evidence.selection_model.eq('Ridge time trend').all()
    assert evidence.independent_evaluation_origins.eq(1).all()
    assert evidence.production_training_rows.eq(24).all()  # Six local areas x all four quarters.
    primitives=forecast.loc[forecast.metric.isin(BASE_METRICS)]
    assert primitives.model.str.startswith('Full-history Ridge').all()
    assert primitives.training_observations.eq(4).all()
    assert primitives.training_first_quarter.eq(panel.quarter_end_date.min()).all()
    assert primitives.groupby(['ndis_service_area','metric']).value.nunique().eq(4).all()


def test_projection_handles_a_latest_basis_gap_without_crashing():
    panel = _with_bases(_panel())
    latest = panel.quarter_end_date.max()
    for metric in BASE_METRICS:
        panel.loc[panel.quarter_end_date.eq(latest), metric] = np.nan
        panel.loc[panel.quarter_end_date.eq(latest), metric + '_basis'] = ''
    forecast, diagnostics = _project_core(panel, horizon=2)
    assert forecast.loc[forecast.metric.isin(BASE_METRICS), 'value'].isna().all()
    assert len(diagnostics) == len(BASE_METRICS)


def test_full_history_candidate_preserves_real_time_gaps_and_excludes_unverified_values():
    panel=_with_bases(_panel()).loc[lambda frame:frame.ndis_service_area.eq('Area 0')].copy()
    panel['mean_plan_funding_source']='official'
    panel.loc[panel.index[0],'mean_plan_funding_source']='inherited_seed_unverified'
    panel=panel.drop(panel.index[3])
    fitted=_fit_time_trend(panel,'mean_plan_funding',.1)
    assert fitted['points']==7
    assert fitted['first']==panel.quarter_end_date.sort_values().iloc[1]
