"""Chronologically evaluated, pooled Ridge projections for real support panels.

Ridge and persistence compete using chronological development folds.
Models learn dimensionless changes from four consecutive verified quarters.
The latest actual quarter is held out during alpha selection, evaluated once,
then included when refitting the production model. No provider counts are added
across areas; the explicit national series receives its own recursive path.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd


BASE_METRICS = ('funded_plans_count', 'mean_plan_funding', 'mean_plan_utilisation', 'active_provider_count_quarter')
FEATURES = ('lag_change_1', 'lag_change_2', 'lag_change_3')
ALPHAS = (0.1, 1.0, 10.0, 100.0)
MIN_TRAINING_ROWS = 8
OUTPUT_METRICS = ('funded_plans_per_1000', 'mean_plan_funding', 'mean_plan_utilisation',
                  'providers_per_1000_plans', 'funded_plans_count', 'active_provider_count_quarter')


def _quarter(end):
    end = pd.Timestamp(end)
    start = end.year if end.month >= 7 else end.year - 1
    return f'FY{start}-{str(start + 1)[-2:]} Q{ {9: 1, 12: 2, 3: 3, 6: 4}[end.month] }'


def _features(values):
    values = np.asarray(values[-4:], dtype=float)
    scale = max(float(np.mean(np.abs(values))), 1.0)
    return np.diff(values)[::-1] / scale, scale


def _basis_values(history, metric):
    """Declared primitive bases, or None for legacy inputs without metadata.

    A blank declared basis is unknown, not evidence that adjacent observations
    share a definition. Do not fill it from an earlier observation.
    """
    field = metric + '_basis'
    if field not in history:
        return None
    return history[field].astype('string').str.strip().replace('', pd.NA)


def _verified_source(history, metric):
    """Explicit unverified inherited values are evidence gaps for forecasting.

    Retained history is never changed. Inputs without source metadata retain
    the synthetic/legacy contract and disclose that provenance was not checked.
    """
    verified = pd.Series(True, index=history.index)
    for field in (metric + '_source', metric + '_source_status'):
        if field in history:
            verified &= ~history[field].fillna('').astype(str).str.contains('inherited_seed_unverified', case=False, regex=False)
    return verified


def _tail(history, metric):
    """The consecutive reported tail on the latest known measurement basis."""
    history = history.sort_values('quarter_end_date')
    bases = _basis_values(history, metric)
    verified = _verified_source(history, metric)
    if bases is not None and pd.isna(bases.iloc[-1]):
        return []
    latest_basis = bases.iloc[-1] if bases is not None else None
    values, previous = [], None
    for position in range(len(history) - 1, -1, -1):
        if not verified.iloc[position]:
            break
        if bases is not None and (pd.isna(bases.iloc[position]) or bases.iloc[position] != latest_basis):
            break
        row = history.iloc[position]
        value = row[metric]
        period = pd.Timestamp(row.quarter_end_date).to_period('Q').ordinal
        if pd.isna(value) or not np.isfinite(float(value)) or (previous is not None and period != previous - 1):
            break
        values.append(float(value))
        previous = period
    return values[::-1]


def _samples(panel, metric):
    records = []
    # The national aggregate is not an independent extra training geography.
    local = panel.loc[panel.ndis_service_area.ne('Australia')]
    for area, history in local.groupby('ndis_service_area', sort=True):
        history = history.sort_values('quarter_end_date')
        dates = history.quarter_end_date.tolist()
        values = pd.to_numeric(history[metric], errors='coerce').to_numpy(dtype=float)
        bases = _basis_values(history, metric)
        verified = _verified_source(history, metric)
        for index in range(4, len(history)):
            if not verified.iloc[index - 4:index + 1].all():
                continue
            window = values[index - 4:index + 1]
            periods = [pd.Timestamp(date).to_period('Q').ordinal for date in dates[index - 4:index + 1]]
            if not np.isfinite(window).all() or np.diff(periods).tolist() != [1, 1, 1, 1]:
                continue
            if bases is not None:
                window_bases = bases.iloc[index - 4:index + 1]
                if window_bases.isna().any() or window_bases.nunique() != 1:
                    continue
            features, scale = _features(window[:4])
            records.append({'ndis_service_area': area, 'target_date': dates[index],
                            **dict(zip(FEATURES, features)), 'target': (window[4] - window[3]) / scale})
    return pd.DataFrame(records, columns=['ndis_service_area', 'target_date', *FEATURES, 'target'])


def _fit(samples, alpha):
    # Forecasting is an optional, explicitly enabled feature.  Keeping this
    # dependency local means the observed-data atlas still starts on systems
    # where the regression runtime is unavailable.
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    model = make_pipeline(StandardScaler(), Ridge(alpha=float(alpha)))
    model.fit(samples[list(FEATURES)], samples.target)
    return model


def _learn_lag(panel, metric, latest):
    samples = _samples(panel, metric)
    development = samples.loc[samples.target_date.lt(latest)]
    evaluation = samples.loc[samples.target_date.eq(latest)]
    folds = []
    for date in sorted(development.target_date.unique()):
        training = development.loc[development.target_date.lt(date)]
        validation = development.loc[development.target_date.eq(date)]
        if len(training) >= MIN_TRAINING_ROWS and not validation.empty:
            folds.append((training, validation))
    scores = []
    for alpha in ALPHAS:
        errors = []
        for training, validation in folds:
            learned = _fit(training, alpha)
            errors.append(float(np.abs(learned.predict(validation[list(FEATURES)]) - validation.target).mean()))
        if errors:
            scores.append((float(np.mean(errors)), -alpha, alpha))
    diagnostic = {
        'metric': metric, 'model': 'Persistence fallback', 'model_fitted': False,
        'selection_model': 'Persistence fallback', 'selection_reason': 'Insufficient eligible chronological development folds',
        'ridge_candidate_fitted': False, 'ridge_candidate_alpha': np.nan, 'cv_ridge_normalised_mae': np.nan,
        'alpha': np.nan, 'cv_origins': len(folds), 'cv_rows': sum(len(v) for _, v in folds),
        'cv_normalised_mae': np.nan, 'cv_persistence_normalised_mae': np.nan,
        'independent_evaluation_origins': 0, 'independent_validation_origins': 0,
        'evaluation_rows': 0, 'evaluation_normalised_mae': np.nan,
        'persistence_normalised_mae': np.nan, 'beats_persistence_in_evaluation': None,
        'selection_train_through': development.target_date.max() if len(development) else pd.NaT,
        'evaluation_period': latest, 'production_train_through': samples.target_date.max() if len(samples) else pd.NaT,
        'development_rows': len(development), 'production_training_rows': len(samples),
        'training_geographies': samples.ndis_service_area.nunique(),
        'basis_continuity_checked': metric + '_basis' in panel,
        'source_verification_checked': any(metric + suffix in panel for suffix in ('_source', '_source_status')),
        'excluded_unverified_observations': int((~_verified_source(panel, metric) & panel[metric].notna()).sum()),
        'intercept': np.nan, **{name + '_coefficient': np.nan for name in FEATURES},
        'limitations': 'No calibrated prediction intervals. Sparse or non-consecutive histories use persistence. National predictions use the pooled local-area model on the explicit national history; provider counts are never summed.',
    }
    if diagnostic['source_verification_checked']:
        diagnostic['limitations'] += ' Explicit inherited_seed_unverified values are excluded from training windows and projection tails.'
    else:
        diagnostic['limitations'] += ' Source-verification metadata is absent; provenance cannot be checked.'
    if diagnostic['basis_continuity_checked']:
        diagnostic['limitations'] += ' Training windows and projection histories cannot cross a change or missing value in the declared measurement basis.'
    else:
        diagnostic['limitations'] += ' Measurement-basis metadata is absent; continuity cannot be checked.'
    if not scores or len(samples) < MIN_TRAINING_ROWS:
        diagnostic['limitations'] += ' Insufficient chronological training/validation rows for a fitted Ridge model.'
        return None, diagnostic
    cv_score, _, alpha = min(scores)
    persistence_cv = float(np.mean([v.target.abs().mean() for _, v in folds]))
    # Ties prefer persistence. The held-out latest target is never used to
    # choose between policies, including when that evaluation favours Ridge.
    use_ridge = cv_score < persistence_cv - 1e-12
    diagnostic.update(
        model='Pooled Ridge lag regression' if use_ridge else 'Persistence selected by chronological validation',
        model_fitted=use_ridge,
        selection_model='Ridge' if use_ridge else 'Persistence',
        selection_reason='Ridge beats persistence on development folds' if use_ridge else 'Persistence matches or beats Ridge on development folds',
        alpha=alpha if use_ridge else np.nan,
        ridge_candidate_fitted=True, ridge_candidate_alpha=alpha,
        cv_ridge_normalised_mae=cv_score,
        cv_normalised_mae=cv_score if use_ridge else persistence_cv,
        cv_persistence_normalised_mae=persistence_cv)
    selected = _fit(development, alpha) if use_ridge else None
    if len(evaluation):
        persistence = float(evaluation.target.abs().mean())
        error = float(np.abs(selected.predict(evaluation[list(FEATURES)]) - evaluation.target).mean()) if use_ridge else persistence
        diagnostic.update(independent_evaluation_origins=1, independent_validation_origins=1,
                          evaluation_rows=len(evaluation), evaluation_normalised_mae=error,
                          persistence_normalised_mae=persistence, beats_persistence_in_evaluation=error < persistence)
        if use_ridge and error >= persistence:
            diagnostic['limitations'] += ' Selected Ridge did not beat persistence on the independent latest-quarter evaluation.'
    else:
        diagnostic['limitations'] += ' No eligible latest-quarter observations for independent evaluation.'
    if not use_ridge:
        diagnostic['production_training_rows'] = 0
        diagnostic['production_train_through'] = pd.NaT
        return None, diagnostic
    # Only after evaluation is complete may the latest target enter the fit.
    production = _fit(samples, alpha)
    scaler, regression = production.steps[0][1], production.steps[1][1]
    coefficients = regression.coef_ / scaler.scale_
    diagnostic['intercept'] = float(regression.intercept_ - np.dot(coefficients, scaler.mean_))
    diagnostic.update({name + '_coefficient': float(value) for name, value in zip(FEATURES, coefficients)})
    return production, diagnostic


def _trend_history(history,metric):
    """All verified observations in the latest declared measurement regime.

    Missing quarters retain their actual time spacing. Unknown or changed bases
    stop the regime; an explicitly unverified value is excluded, never fitted.
    """
    history=history.sort_values('quarter_end_date')
    if history.empty:return history
    bases=_basis_values(history,metric)
    if bases is not None:
        if pd.isna(bases.iloc[-1]):return history.iloc[:0]
        different=bases.isna()|bases.ne(bases.iloc[-1]).fillna(True)
        if different.any():history=history.iloc[np.flatnonzero(different.to_numpy())[-1]+1:]
    values=pd.to_numeric(history[metric],errors='coerce')
    return history.loc[_verified_source(history,metric)&values.notna()&np.isfinite(values)]


def _fit_time_trend(history,metric,alpha,*,prepared=False):
    if not prepared:history=_trend_history(history,metric)
    if len(history)<2:return None
    x=history.quarter_end_date.dt.to_period('Q').astype('int64').to_numpy(dtype=float)
    y=history[metric].to_numpy(dtype=float)
    return _time_trend_moments(x,y,history.quarter_end_date.iloc[0],history.quarter_end_date.iloc[-1],alpha)


def _time_trend_moments(x,y,first,last,alpha=0.):
    scale=max(float(np.abs(y).mean()),1.)
    y=y/scale;centre=float(x.mean());mean=float(y.mean())
    # Closed-form one-predictor Ridge with an unpenalised intercept. Using
    # quarter ordinals fits the entire trajectory, including real time gaps.
    sxx=float(np.dot(x-centre,x-centre));sxy=float(np.dot(x-centre,y-mean))
    slope=sxy/(sxx+float(alpha))
    return {'centre':centre,'mean':mean,'slope':slope,'scale':scale,'points':len(y),
            'first':first,'last':last,'sxx':sxx,'sxy':sxy}


def _time_trend_value(fitted,date):
    return float(fitted['scale']*(fitted['mean']+fitted['slope']*(pd.Timestamp(date).to_period('Q').ordinal-fitted['centre'])))


def _trend_pairs(panel,metric,dates):
    records=[]
    for area,history in panel.loc[panel.ndis_service_area.ne('Australia')].groupby('ndis_service_area',sort=True):
        history=history.sort_values('quarter_end_date')
        y=pd.to_numeric(history[metric],errors='coerce').to_numpy(dtype=float)
        verified=_verified_source(history,metric).to_numpy()&np.isfinite(y)
        x=history.quarter_end_date.dt.to_period('Q').astype('int64').to_numpy(dtype=float)
        bases=_basis_values(history,metric)
        bases=bases.fillna('__unknown__').to_numpy() if bases is not None else None
        for index in np.flatnonzero(history.quarter_end_date.isin(dates).to_numpy()):
            if not verified[index] or (bases is not None and bases[index]=='__unknown__'):continue
            start=0
            if bases is not None:
                changes=np.flatnonzero(bases[:index]!=bases[index])
                if len(changes):start=int(changes[-1])+1
            positions=np.arange(start,index)[verified[start:index]]
            if len(positions)<2:continue
            fitted=_time_trend_moments(x[positions],y[positions],history.quarter_end_date.iloc[positions[0]],history.quarter_end_date.iloc[positions[-1]])
            records.append({'area':area,'date':history.quarter_end_date.iloc[index],'points':len(positions),
                            'truth':float(y[index]),'last':float(y[positions[-1]]),
                            'scale':max(float(np.abs(y[positions[-4:]]).mean()),1.),'fit':fitted})
    return records


def _learn(panel,metric,latest):
    """Choose lag Ridge, full-history time Ridge or persistence before holdout."""
    panel=panel[[column for column in ['ndis_service_area','quarter_end_date',metric,metric+'_basis',metric+'_source',metric+'_source_status'] if column in panel]].copy()
    lag_model,diagnostic=_learn_lag(panel,metric,latest)
    samples=_samples(panel,metric)
    development=samples.loc[samples.target_date.lt(latest)]
    common_dates=[date for date in sorted(development.target_date.unique())
                  if len(development.loc[development.target_date.lt(date)])>=MIN_TRAINING_ROWS]
    dates=common_dates or sorted(panel.loc[panel.quarter_end_date.lt(latest),'quarter_end_date'].unique())
    pairs=_trend_pairs(panel,metric,dates)
    # One calendar fold is one origin, irrespective of the number of areas.
    counts={date:sum(pair['points'] for pair in pairs if pair['date']==date) for date in dates}
    pairs=[pair for pair in pairs if counts[pair['date']]>=MIN_TRAINING_ROWS]
    diagnostic.update(trend_candidate_fitted=bool(pairs),cv_trend_normalised_mae=np.nan,
                      trend_candidate_alpha=np.nan,time_trend_coefficient=np.nan,
                      full_history_first_observation=pd.NaT,full_history_last_observation=pd.NaT,
                      full_history_observations=0)
    if not pairs:return lag_model,diagnostic
    scores=[]
    for alpha in ALPHAS:
        errors={}
        for pair in pairs:
            fitted={**pair['fit'],'slope':pair['fit']['sxy']/(pair['fit']['sxx']+alpha)}
            value=_bounded(_time_trend_value(fitted,pair['date']),metric)
            errors.setdefault(pair['date'],[]).append(abs(value-pair['truth'])/pair['scale'] if np.isfinite(value) else np.inf)
        scores.append((float(np.mean([np.mean(values) for values in errors.values()])),alpha))
    trend_error,alpha=min(scores,key=lambda item:(item[0],-item[1]))
    persistent={}
    for pair in pairs:persistent.setdefault(pair['date'],[]).append(abs(pair['last']-pair['truth'])/pair['scale'])
    persistence_error=float(np.mean([np.mean(values) for values in persistent.values()]))
    diagnostic.update(cv_trend_normalised_mae=trend_error,trend_candidate_alpha=alpha)
    previous_error=diagnostic['cv_normalised_mae'] if common_dates else persistence_error
    if not np.isfinite(previous_error):previous_error=persistence_error
    if trend_error>=min(previous_error,persistence_error)-1e-12:
        if not common_dates and diagnostic['selection_model']=='Persistence fallback':
            diagnostic.update(selection_model='Persistence',model='Persistence selected by chronological validation',
                              selection_reason='Persistence matches or beats full-history Ridge on development folds',
                              cv_origins=len(persistent),cv_rows=len(pairs),cv_normalised_mae=persistence_error,
                              cv_persistence_normalised_mae=persistence_error)
        return lag_model,diagnostic
    diagnostic.update(model='Full-history Ridge time regression',selection_model='Ridge time trend',
                      selection_reason='Full-history Ridge beats lag Ridge and persistence on chronological development folds',
                      model_fitted=True,alpha=alpha,cv_origins=len(persistent),cv_rows=len(pairs),
                      cv_normalised_mae=trend_error,cv_persistence_normalised_mae=persistence_error,
                      independent_evaluation_origins=0,independent_validation_origins=0,
                      evaluation_rows=0,evaluation_normalised_mae=np.nan,persistence_normalised_mae=np.nan,
                      beats_persistence_in_evaluation=None)
    # Re-evaluate this selected policy on the untouched latest quarter.
    evaluation=_trend_pairs(panel,metric,[latest])
    if evaluation:
        errors=[];baselines=[]
        for pair in evaluation:
            fitted={**pair['fit'],'slope':pair['fit']['sxy']/(pair['fit']['sxx']+alpha)}
            errors.append(abs(_bounded(_time_trend_value(fitted,latest),metric)-pair['truth'])/pair['scale'])
            baselines.append(abs(pair['last']-pair['truth'])/pair['scale'])
        diagnostic.update(independent_evaluation_origins=1,independent_validation_origins=1,
                          evaluation_rows=len(evaluation),evaluation_normalised_mae=float(np.mean(errors)),
                          persistence_normalised_mae=float(np.mean(baselines)),
                          beats_persistence_in_evaluation=bool(np.mean(errors)<np.mean(baselines)))
    fits=[_fit_time_trend(history,metric,alpha) for _,history in panel.loc[panel.ndis_service_area.ne('Australia')].groupby('ndis_service_area')]
    fits=[fitted for fitted in fits if fitted is not None]
    # A selected cutoff can introduce a new snapshot with no declared basis or
    # no value for this metric (for example, a fine service type that only has
    # payment evidence).  Earlier folds may still make the time-trend candidate
    # look viable, but there is no compatible current regime to fit.  Leave the
    # forecast unavailable instead of attempting min/max on an empty fit set.
    if not fits:
        diagnostic.update(
            model='Persistence fallback', model_fitted=False,
            selection_model='Persistence fallback',
            selection_reason='No compatible current measurement-basis history for production fit',
            production_training_rows=0, training_geographies=0,
            production_train_through=pd.NaT,
        )
        diagnostic['limitations'] += ' The selected cutoff has no compatible current-basis local history for this metric; no projection is produced.'
        return None, diagnostic
    diagnostic.update(production_training_rows=sum(fitted['points'] for fitted in fits),training_geographies=len(fits),
                      production_train_through=latest,selection_train_through=max(pair['date'] for pair in pairs),
                      full_history_first_observation=min(fitted['first'] for fitted in fits),
                      full_history_last_observation=max(fitted['last'] for fitted in fits),
                      full_history_observations=sum(fitted['points'] for fitted in fits),
                      time_trend_coefficient=float(np.mean([fitted['slope'] for fitted in fits])))
    diagnostic['limitations']='Full-history per-area Ridge uses every verified observation in the current measurement regime up to the selected cutoff. National history is fitted separately, never summed. Selection uses earlier chronological folds and the latest quarter is a holdout. Sparse history and flat selected references can still produce flat deviations. No calibrated prediction interval.'
    return {'kind':'time_trend','alpha':alpha},diagnostic


def _bounded(value, metric):
    if not np.isfinite(value):
        return np.nan
    if metric in ('funded_plans_count', 'active_provider_count_quarter'):
        return max(0.0, float(value))
    if metric == 'mean_plan_utilisation':
        return min(100.0, max(0.0, float(value)))
    # Do not invent a funding floor or a cap; an impossible result is unavailable.
    return float(value) if value >= 0 else np.nan


def _project_core(panel: pd.DataFrame, support_type='All supports', horizon=4, *, as_of=None):
    """Return future values and honest fitting/evaluation diagnostics.

    ``as_of`` supports reproducible historical checks: later rows are removed
    before feature construction, model selection and fitting. The default uses
    the latest actual quarter for the selected support type.
    """
    if isinstance(horizon, bool) or int(horizon) != horizon or not 1 <= horizon <= 8:
        raise ValueError('Projection horizon must be an integer from 1 to 8 quarters')
    required = {'quarter_end_date', 'ndis_service_area', *BASE_METRICS}
    missing = required.difference(panel)
    if missing:
        raise ValueError('Projection panel is missing required columns: ' + ', '.join(sorted(missing)))
    data = panel.copy()
    if 'support_type' not in data:
        data['support_type'] = 'All supports'
    data = data.loc[data.support_type.eq(support_type)].copy()
    if 'kind' in data:
        data = data.loc[data.kind.astype(str).str.lower().eq('actual')].copy()
    data['quarter_end_date'] = pd.to_datetime(data.quarter_end_date, errors='raise')
    if as_of is not None:
        data = data.loc[data.quarter_end_date.le(pd.Timestamp(as_of))]
    if data.empty:
        return pd.DataFrame(), pd.DataFrame()
    if data.duplicated(['ndis_service_area', 'quarter_end_date']).any():
        raise ValueError('Projection panel contains duplicate area/snapshot keys for this support type')
    for metric in BASE_METRICS:
        data[metric] = pd.to_numeric(data[metric], errors='coerce').replace([np.inf, -np.inf], np.nan)
    data = data.sort_values(['ndis_service_area', 'quarter_end_date'])
    latest = data.quarter_end_date.max()
    if latest.month not in (3, 6, 9, 12) or not latest.is_month_end:
        raise ValueError('Actual snapshots must end on a calendar quarter end')
    models, diagnostics = {}, []
    for metric in BASE_METRICS:
        models[metric], diagnostic = _learn(data, metric, latest)
        diagnostic['support_type'] = support_type
        diagnostics.append(diagnostic)
    records = []
    current = data.loc[data.quarter_end_date.eq(latest)]
    for _, row in current.iterrows():
        history = data.loc[data.ndis_service_area.eq(row.ndis_service_area)]
        tails = {metric: _tail(history, metric) for metric in BASE_METRICS}
        trend_histories={metric:_trend_history(history,metric) for metric in BASE_METRICS}
        statuses, names, time_models = {}, {}, {}
        for metric in BASE_METRICS:
            basis = _basis_values(history, metric)
            diagnostic = next(d for d in diagnostics if d['metric'] == metric)
            if not _verified_source(history, metric).iloc[-1] and pd.notna(row[metric]):
                names[metric], statuses[metric] = 'Unavailable', 'Unavailable: latest required observation is explicitly unverified inherited seed'
            elif basis is not None and pd.isna(basis.iloc[-1]) and pd.notna(row[metric]):
                names[metric], statuses[metric] = 'Unavailable', 'Unavailable: latest required observation has no declared measurement basis'
            elif not tails[metric]:
                names[metric], statuses[metric] = 'Unavailable', 'Unavailable: latest required observation is missing'
            elif diagnostic['selection_model']=='Ridge time trend' and len(trend_histories[metric])>=2:
                fitted=_fit_time_trend(trend_histories[metric],metric,diagnostic['alpha'],prepared=True)
                time_models[metric]=fitted
                names[metric]=f"Full-history Ridge (alpha={diagnostic['alpha']:g})"
                statuses[metric]=f"Fitted on all {fitted['points']} compatible verified observations, {fitted['first']:%Y-%m-%d} to {fitted['last']:%Y-%m-%d}; exploratory time-trend projection"
            elif len(tails[metric]) < 4:
                names[metric], statuses[metric] = 'Persistence fallback', 'Persistence fallback: fewer than four consecutive reported quarters'
                if basis is not None:
                    statuses[metric] += ' on the latest measurement basis'
                if diagnostic['source_verification_checked']:
                    statuses[metric] += ' and verified source history'
            elif diagnostic['selection_model'] == 'Persistence':
                names[metric], statuses[metric] = 'Persistence (selected by validation)', 'Persistence selected: matches or beats Ridge on chronological development folds'
            elif models[metric] is None:
                names[metric], statuses[metric] = 'Persistence fallback', 'Persistence fallback: insufficient pooled chronological training evidence'
            else:
                alpha = next(d['alpha'] for d in diagnostics if d['metric'] == metric)
                names[metric], statuses[metric] = f'Pooled Ridge (alpha={alpha:g})', 'Fitted pooled Ridge projection; experimental, not a calibrated forecast'
        population = pd.to_numeric(pd.Series([row.get('population_2025_erp', np.nan)]), errors='coerce').iloc[0]
        quarantined = str(row.get('population_denominator_status', '')).startswith('quarantined_')
        population = population if pd.notna(population) and population > 0 and not quarantined else np.nan
        used_dates={metric:set() if names[metric]=='Unavailable' else set(frame.quarter_end_date if 'Ridge' in names[metric] else frame.quarter_end_date.tail(1))
                    for metric,frame in trend_histories.items()}
        for step in range(1, int(horizon) + 1):
            values = {}
            for metric in BASE_METRICS:
                tail = tails[metric]
                if not tail:
                    value = np.nan
                elif metric in time_models:
                    value=_bounded(_time_trend_value(time_models[metric],latest+pd.offsets.QuarterEnd(step)),metric)
                elif names[metric].startswith('Pooled Ridge'):
                    features, scale = _features(tail)
                    design = pd.DataFrame([features], columns=FEATURES)
                    value = _bounded(tail[-1] + float(models[metric].predict(design)[0]) * scale, metric)
                else:
                    value = tail[-1]
                values[metric] = value
                if np.isfinite(value):
                    tails[metric].append(value)
                else:
                    tails[metric] = []
            values['funded_plans_per_1000'] = values['funded_plans_count'] / population * 1000 if pd.notna(population) else np.nan
            plans = values['funded_plans_count']
            values['providers_per_1000_plans'] = values['active_provider_count_quarter'] / plans * 1000 if pd.notna(plans) and plans > 0 else np.nan
            end = latest + pd.offsets.QuarterEnd(step)
            for metric in OUTPUT_METRICS:
                if metric == 'funded_plans_per_1000':
                    model = 'Derived from ' + names['funded_plans_count'] + ' and fixed validated population'
                    status = 'Unavailable: population denominator is quarantined or missing' if pd.isna(population) else statuses['funded_plans_count']
                elif metric == 'providers_per_1000_plans':
                    model = f"Derived (plans: {names['funded_plans_count']}; providers: {names['active_provider_count_quarter']})"
                    status = f"Plans: {statuses['funded_plans_count']}; providers: {statuses['active_provider_count_quarter']}"
                else:
                    model, status = names[metric], statuses[metric]
                if pd.isna(values[metric]) and not status.startswith('Unavailable'):
                    status = 'Unavailable: a required projected primitive is missing or invalid'
                primitive='funded_plans_count' if metric=='funded_plans_per_1000' else metric
                used=used_dates['funded_plans_count']&used_dates['active_provider_count_quarter'] if metric=='providers_per_1000_plans' else used_dates[primitive]
                records.append({'quarter': _quarter(end), 'quarter_end_date': end,
                    'ndis_service_area': row.ndis_service_area, 'geography_level': row.get('geography_level', 'National' if row.ndis_service_area == 'Australia' else 'NDIS service area'),
                    'state_acronym': row.get('state_acronym', ''), 'support_type': support_type,
                    'metric': metric, 'value': values[metric], 'kind': 'Projection', 'model': model,
                    'forecast_status': status, 'forecast_origin': latest, 'horizon_quarters': step,
                    'training_observations':len(used),'training_first_quarter':min(used) if used else pd.NaT,
                    'training_last_quarter':max(used) if used else pd.NaT})
    return pd.DataFrame.from_records(records), pd.DataFrame.from_records(diagnostics)



def _observed_outputs(data):
    """Verified target values for the same primitive and derived output units."""
    observed = data.copy()
    for metric in BASE_METRICS:
        observed[metric] = pd.to_numeric(observed[metric], errors='coerce').where(_verified_source(observed, metric))
    population = pd.to_numeric(observed.get('population_2025_erp', pd.Series(np.nan, index=observed.index)), errors='coerce')
    if 'population_denominator_status' in observed:
        population = population.mask(observed.population_denominator_status.astype(str).str.startswith(('quarantined_', 'unavailable')))
    population = population.where(population.gt(0))
    observed['funded_plans_per_1000'] = observed.funded_plans_count / population * 1000
    observed['providers_per_1000_plans'] = observed.active_provider_count_quarter / observed.funded_plans_count.where(observed.funded_plans_count.gt(0)) * 1000
    return observed


def _evaluation_primitives(metric):
    if metric == 'funded_plans_per_1000':
        return ('funded_plans_count',)
    if metric == 'providers_per_1000_plans':
        return ('funded_plans_count', 'active_provider_count_quarter')
    return (metric,)


def _horizon_evidence(data, support_type, horizon):
    """Rolling-origin policy checks; every origin refits from its past only.

    These evaluate output levels/ratios, rather than claiming that a one-step
    primitive holdout validates long-horizon recursive benchmark-gap forecasts.
    Sparse persistence forecasts remain labelled in the evidence. In particular,
    a four-quarter check containing no Ridge forecasts cannot validate Ridge.
    """
    observed = _observed_outputs(data)
    dates = sorted(observed.quarter_end_date.unique())
    errors = []
    samples_by_metric = {metric: _samples(data, metric) for metric in BASE_METRICS}
    for origin in dates[:-1]:
        origin = pd.Timestamp(origin)
        available = min(int(horizon), (pd.Timestamp(dates[-1]).to_period('Q') - origin.to_period('Q')).n)
        if available < 1:
            continue
        # An origin without a chronological model-selection fold cannot test
        # the Ridge-versus-persistence policy; do not inflate horizon evidence
        # with early, forced sparse fallbacks. This also avoids unnecessary fits.
        selectable = False
        for samples in samples_by_metric.values():
            development = samples.loc[samples.target_date.lt(origin)]
            if any(len(development.loc[development.target_date.lt(date)]) >= MIN_TRAINING_ROWS
                   for date in development.target_date.unique()):
                selectable = True
                break
        if not selectable:
            prior=data.loc[data.quarter_end_date.le(origin)]
            selectable=any(len(_trend_history(history,metric))>=4 for _,history in prior.loc[prior.ndis_service_area.ne('Australia')].groupby('ndis_service_area') for metric in BASE_METRICS)
        if not selectable:continue
        forecast, origin_diagnostics = _project_core(data, support_type, available, as_of=origin)
        if forecast.empty:
            continue
        forecast = forecast.loc[forecast.ndis_service_area.ne('Australia')]
        truth_columns = ['ndis_service_area', 'quarter_end_date', *OUTPUT_METRICS,
                         *[metric + '_basis' for metric in BASE_METRICS if metric + '_basis' in observed]]
        truth = observed[truth_columns]
        joined = forecast.merge(truth, on=['ndis_service_area', 'quarter_end_date'], how='inner', validate='many_to_one')
        base = observed.loc[observed.quarter_end_date.eq(origin)].set_index('ndis_service_area')
        policies = origin_diagnostics.set_index('metric').selection_model
        for metric in OUTPUT_METRICS:
            if any(policies.get(primitive, 'Persistence fallback') == 'Persistence fallback' for primitive in _evaluation_primitives(metric)):
                continue
            selected = joined.loc[joined.metric.eq(metric)].copy()
            expected = pd.to_numeric(selected[metric], errors='coerce')
            actual_origin = selected.ndis_service_area.map(base[metric])
            eligible = np.isfinite(selected.value) & np.isfinite(expected) & np.isfinite(actual_origin)
            for primitive in _evaluation_primitives(metric):
                field = primitive + '_basis'
                if field in observed:
                    origin_basis = selected.ndis_service_area.map(base[field]).astype('string').str.strip().replace('', pd.NA)
                    target_basis = selected[field].astype('string').str.strip().replace('', pd.NA)
                    eligible &= origin_basis.notna() & target_basis.notna() & origin_basis.eq(target_basis).fillna(False)
            for index in selected.index[eligible]:
                scale = max(abs(float(actual_origin.loc[index])), 1.0)
                errors.append({'metric': metric, 'horizon_quarters': int(selected.loc[index, 'horizon_quarters']),
                               'origin': origin.isoformat(),
                               'absolute_error': abs(float(selected.loc[index, 'value']) - float(expected.loc[index])),
                               'normalised_level_error': abs(float(selected.loc[index, 'value']) - float(expected.loc[index])) / scale,
                               'persistence_normalised_level_error': abs(float(actual_origin.loc[index]) - float(expected.loc[index])) / scale,
                               'ridge_component': 'Ridge' in selected.loc[index, 'model']})
    frame = pd.DataFrame(errors)
    records = []
    for metric in OUTPUT_METRICS:
        for step in range(1, int(horizon) + 1):
            group = frame.loc[frame.metric.eq(metric) & frame.horizon_quarters.eq(step)] if len(frame) else pd.DataFrame()
            rows = len(group)
            origins = sorted(group.origin.unique()) if rows else []
            learned_rows = int(group.ridge_component.sum()) if rows else 0
            policy_mae = float(group.normalised_level_error.mean()) if rows else np.nan
            persistence_mae = float(group.persistence_normalised_level_error.mean()) if rows else np.nan
            records.append({'metric': metric, 'horizon_quarters': step,
                            'evaluation_origins': len(origins), 'evaluation_rows': rows,
                            'ridge_component_rows': learned_rows,
                            'normalised_level_mae': policy_mae,
                            'persistence_normalised_level_mae': persistence_mae,
                            'relative_error_change_pct': 100 * (policy_mae / persistence_mae - 1) if persistence_mae > 0 else np.nan,
                            'mean_absolute_error': float(group.absolute_error.mean()) if rows else np.nan,
                            'origins': origins,
                            'status': 'limited_rolling_origin_evidence' if rows else 'no_eligible_verified_evidence',
                            'learned_model_evidence': 'limited_rolling_origin_evidence' if learned_rows else 'no_ridge_forecasts_evaluated',
                            'normalisation': 'absolute output-level error divided by max(abs(origin observation), 1)',
                            'scope': 'Chronologically selected-policy local primitive levels and derived rates; origins without model-selection evidence excluded; not selected-benchmark gap accuracy or calibrated intervals'})
    return records


def project_panel(panel: pd.DataFrame, support_type='All supports', horizon=4, *, as_of=None):
    """Project the selected chronological policy and attach horizon evidence.

    Persistence competes in development folds; the latest observed target is
    untouched during that choice. Horizon checks refit the full same policy at
    each past origin and explicitly distinguish sparse persistence from paths
    containing a learned component. No unobserved future accuracy is invented.
    """
    prediction, diagnostics = _project_core(panel, support_type, horizon, as_of=as_of)
    if diagnostics.empty:
        return prediction, diagnostics
    data = panel.copy()
    if 'support_type' not in data:
        data['support_type'] = 'All supports'
    data = data.loc[data.support_type.eq(support_type)].copy()
    if 'kind' in data:
        data = data.loc[data.kind.astype(str).str.lower().eq('actual')].copy()
    data['quarter_end_date'] = pd.to_datetime(data.quarter_end_date)
    if as_of is not None:
        data = data.loc[data.quarter_end_date.le(pd.Timestamp(as_of))]
    evidence = _horizon_evidence(data, support_type, horizon)
    evidence = [{key: (None if isinstance(value, float) and not np.isfinite(value) else value)
                 for key, value in row.items()} for row in evidence]
    associated = {'funded_plans_count': {'funded_plans_count', 'funded_plans_per_1000'},
                  'active_provider_count_quarter': {'active_provider_count_quarter', 'providers_per_1000_plans'}}
    diagnostics['horizon_evaluation_json'] = diagnostics.metric.map(
        lambda metric: json.dumps([row for row in evidence if row['metric'] in associated.get(metric, {metric})], allow_nan=False))
    diagnostics['horizon_evaluation_scope'] = 'Rolling-origin selected-policy primitive levels and derived rates; not selected-benchmark gap accuracy. Origins without chronological model-selection evidence are excluded.'
    diagnostics['requested_horizon_quarters'] = int(horizon)
    diagnostics['max_horizon_with_ridge_evaluation'] = diagnostics.metric.map(
        lambda metric: max((row['horizon_quarters'] for row in evidence if row['metric'] == metric and row['ridge_component_rows'] > 0), default=0))
    return prediction, diagnostics
