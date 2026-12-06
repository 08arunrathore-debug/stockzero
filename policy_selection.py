"""Choose one demand-target method per horizon using only earlier observations.

This is a small-sample, chronological diagnostic, not a guarantee of optimal
inventory decisions. The final holdout and synthetic ground truth are never
used to select a method. Each horizon shares one choice across its cohort;
short-window per-product selection is deliberately avoided.
"""

import gc
from numbers import Integral

import numpy as np
import pandas as pd

from demand_policy import empirical_cumulative_policy


SELECTION_CAVEAT = (
    'Selection uses a short earlier calibration window and observed sales, '
    'which may understate demand. Cumulative windows can overlap; extreme-tail '
    'coverage and future performance are not established. Lower linear '
    'shortage/overage cost is not proof of an optimal inventory policy. '
    'Validation is conditional on the supplied SKU cohort and fixed economics; '
    'without effective dates their earlier availability is unverified.'
)


def _date(value):
    return pd.Timestamp(value).date().isoformat()


def select_horizon_methods(engine, sales, econ, holdout_start,
                           first_training_week, review_period_weeks,
                           model_factory, stockout_mode='reported',
                           calibration_weeks=8):
    """Return a prior-only model/empirical choice for each required horizon.

    Models fit before the calibration window. Direct labels must end strictly
    before that fit cutoff. Calibration labels end strictly before the final
    holdout; empirical forecasts use only history before each calibration
    origin. Both methods are scored on the same complete, uncensored observed
    cumulative-demand labels. At least three distinct origins and twelve
    matched rows are required; ties or insufficient support choose empirical.

    ``model_factory`` takes no arguments and returns a new model supporting
    ``fit`` and the prediction interface used by ``engine.predict_quantiles``.
    No model object is retained in the returned metadata.
    """
    if (isinstance(calibration_weeks, (bool, np.bool_))
            or not isinstance(calibration_weeks, Integral) or calibration_weeks < 1):
        raise ValueError('calibration_weeks must be a positive integer')
    if (isinstance(review_period_weeks, (bool, np.bool_))
            or not isinstance(review_period_weeks, Integral) or review_period_weeks < 0):
        raise ValueError('review_period_weeks must be a nonnegative integer')
    if stockout_mode not in ('reported', 'heuristic'):
        raise ValueError('stockout_mode must be reported or heuristic')
    holdout_start = pd.Timestamp(holdout_start)
    first_training_week = pd.Timestamp(first_training_week)
    if pd.isna(holdout_start) or pd.isna(first_training_week):
        raise ValueError('Selection cutoff and first training week must be valid dates')
    calibration_start = holdout_start - pd.Timedelta(weeks=int(calibration_weeks))
    leads = pd.to_numeric(econ.Lead_Time_Weeks, errors='coerce').to_numpy(float)
    if not np.isfinite(leads).all() or (leads < 1).any() or (leads % 1 != 0).any():
        raise ValueError('Lead times must be finite positive integers')
    sku_horizons = dict(zip(econ.SKU, leads.astype(int) + int(review_period_weeks)))
    horizons = sorted({1, *sku_horizons.values()})
    # Discard holdout data before either feature or label construction. This is
    # essential even for heuristic flags, which can revise a preceding zero.
    prior = sales.loc[sales.week_date < holdout_start].copy()
    fit_sales = prior.loc[prior.week_date < calibration_start].copy()
    prior_panel = (engine.build_global_panel(prior, econ, stockout_mode=stockout_mode)
                   if not prior.empty else None)
    fit_panel = (engine.build_global_panel(fit_sales, econ, stockout_mode=stockout_mode)
                 if not fit_sales.empty else None)
    histories = {sku: group.sort_values('week_date')
                 for sku, group in prior.groupby('sku', sort=False)}
    decisions = {}
    for horizon in horizons:
        cohort = set(econ.SKU) if horizon == 1 else {
            sku for sku, required in sku_horizons.items() if required == horizon}
        train = (engine.cumulative_training_frame(fit_panel, horizon, first_training_week)
                 if fit_panel is not None else pd.DataFrame())
        calibration = (engine.cumulative_training_frame(prior_panel, horizon, calibration_start)
                       if prior_panel is not None else pd.DataFrame())
        if not calibration.empty:
            calibration = calibration.loc[calibration.sku.isin(cohort)].copy()
        last_training_end = None
        if not train.empty:
            last_training_end = train.week_date.max() + pd.Timedelta(weeks=horizon - 1)
            if last_training_end >= calibration_start:
                raise ValueError('Training cumulative label crosses the calibration cutoff')
        eligible_positions = []
        empirical_targets = []
        ratios = []
        for position, row in enumerate(calibration.itertuples()):
            past = histories[row.sku]
            past = past.loc[past.week_date < row.week_date]
            clean, _ = engine.cleaned_history(
                past.units_sold.to_numpy(float),
                past.stockout.to_numpy() if 'stockout' in past else None,
                infer_stockouts=stockout_mode == 'heuristic')
            ratio = float(row.Unit_Margin_Stockout_Cost /
                          (row.Unit_Margin_Stockout_Cost + row.Weekly_Holding_Cost))
            estimate = empirical_cumulative_policy(clean.to_numpy(), horizon, ratio)
            if estimate['target'] is not None:
                eligible_positions.append(position)
                empirical_targets.append(float(estimate['target']))
                ratios.append(ratio)
        matched = calibration.iloc[eligible_positions].copy()
        rows = len(matched)
        weeks = int(matched.week_date.nunique()) if rows else 0
        last_calibration_end = (matched.week_date.max() + pd.Timedelta(weeks=horizon - 1)
                                if rows else None)
        if last_calibration_end is not None and last_calibration_end >= holdout_start:
            raise ValueError('Calibration cumulative label crosses the final holdout cutoff')
        decision = {
            'selected_method': 'empirical',
            'prior_costs': {'model': None, 'empirical': None},
            'rows': rows,
            'weeks': weeks,
            'training_rows': len(train),
            'cohort_skus': sorted(str(sku) for sku in cohort),
            'horizon_weeks': int(horizon),
            'last_training_label_end': _date(last_training_end) if last_training_end is not None else None,
            'last_calibration_label_end': _date(last_calibration_end) if last_calibration_end is not None else None,
            'calibration_start': _date(calibration_start),
            'calibration_end': _date(holdout_start - pd.Timedelta(weeks=1)),
            'calibration_end_exclusive': _date(holdout_start),
            'decision_before_holdout': True,
            'reason': 'insufficient_calibration_support',
            'scoring_basis': 'complete uncensored observed cumulative sales; no synthetic truth',
            'caveat': SELECTION_CAVEAT,
        }
        if rows:
            actual = matched.cumulative_demand.to_numpy(float)
            cu = matched.Unit_Margin_Stockout_Cost.to_numpy(float)
            co = matched.Weekly_Holding_Cost.to_numpy(float)
            decision['prior_costs']['empirical'] = engine.compute_inventory_cost(
                actual, np.asarray(empirical_targets), cu, co)
        if train.empty:
            decision['reason'] = 'no_complete_precalibration_training_labels'
        elif rows >= 12 and weeks >= 3:
            model = model_factory()
            try:
                if hasattr(engine, 'fit_demand_model'):
                    engine.fit_demand_model(model, train, train.cumulative_demand)
                else:
                    # Frozen callers may predate the shared helper. A scaled
                    # model still declares all required origin metadata.
                    columns = getattr(model, 'input_features', engine.FEATURES)
                    model.fit(train[columns], train.cumulative_demand)
                quantiles = engine.predict_quantiles(model, matched)
                targets = np.array([engine.selected_quantile(q, ratio)
                                    for q, ratio in zip(quantiles, ratios)])
                model_cost = engine.compute_inventory_cost(actual, targets, cu, co)
                if not np.isfinite(model_cost):
                    raise ValueError('Prior model-selection cost is not finite')
                empirical_cost = decision['prior_costs']['empirical']
                if not np.isfinite(empirical_cost):
                    raise ValueError('Prior empirical-selection cost is not finite')
                decision['prior_costs']['model'] = model_cost
                if model_cost < empirical_cost:
                    decision['selected_method'] = 'model'
                    decision['reason'] = 'lower_prior_matched_cost'
                elif model_cost == empirical_cost:
                    decision['reason'] = 'prior_cost_tie_defaults_to_empirical'
                else:
                    decision['reason'] = 'empirical_has_lower_prior_matched_cost'
            finally:
                del model
                gc.collect()
        decisions[int(horizon)] = decision
    return decisions
