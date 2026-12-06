"""Explicit periodic-review inventory simulation for diagnostic evaluation."""
import math
from numbers import Integral, Real


def _nonnegative_number(value, name):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f'{name} must be a finite nonnegative number')
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f'{name} must be a finite nonnegative number') from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError(f'{name} must be a finite nonnegative number')
    return result


def _integer(value, name, minimum):
    if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
        raise ValueError(f'{name} must be an integer of at least {minimum}')
    return int(value)


def simulate_inventory(rows, target_column, *, review_weeks=1, shortage_mode='backorder'):
    """Simulate one SKU. At each week start receive, review/order, then meet demand.

    Orders placed at week t arrive at the start of t + lead weeks. Inventory
    position is on-hand + outstanding orders - backorders. Initial on-hand and
    backorders and optional initial_orders are supplied in the first row.
    Each initial order is (arrival week index, quantity).
    ``shortage_mode='backorder'`` carries unmet demand until a delivery fills it.
    ``shortage_mode='lost_sales'`` discards unmet demand and never creates backlog.
    In both modes ``unit_margin`` is a once-per-new-shortfall cost proxy: it is
    not an ongoing backlog penalty, and is not actual lost margin for a sale
    subsequently filled in backorder mode. Holding cost is assessed on ending
    on-hand inventory each week. Initial backlog is not charged again.

    Weekly lead times, the review interval and initial arrival indices must be
    integers; demand, inventory, costs, targets and quantities must be finite
    and nonnegative. Only the first row supplies the initial inventory state.
    """
    review_weeks = _integer(review_weeks, 'review_weeks', 1)
    if shortage_mode not in ('backorder', 'lost_sales'):
        raise ValueError("shortage_mode must be 'backorder' or 'lost_sales'")
    if not rows:
        return []
    on_hand = _nonnegative_number(rows[0]['on_hand'], 'on_hand')
    backlog = _nonnegative_number(rows[0].get('backorders', 0), 'backorders')
    if shortage_mode == 'lost_sales' and backlog:
        raise ValueError('Initial backorders must be zero in lost_sales mode')
    arrivals = {}
    for due, qty in rows[0].get('initial_orders', []):
        due = _integer(due, 'initial order arrival index', 0)
        qty = _nonnegative_number(qty, 'initial order quantity')
        arrivals[due] = arrivals.get(due, 0) + qty
        if not math.isfinite(arrivals[due]):
            raise ValueError('Initial order quantities exceed finite numeric range')
    ledger = []
    for t, row in enumerate(rows):
        lead = _integer(row['lead_weeks'], 'lead_weeks', 1)
        demand = _nonnegative_number(row['demand'], 'demand')
        margin = _nonnegative_number(row['unit_margin'], 'unit_margin')
        holding_rate = _nonnegative_number(row['holding_cost'], 'holding_cost')
        target = _nonnegative_number(row[target_column], target_column)
        for name in ('on_hand', 'backorders'):
            if name in row:
                _nonnegative_number(row[name], name)
        received = arrivals.pop(t, 0)
        on_hand = _nonnegative_number(on_hand + received, 'resulting on_hand')
        filled_backlog = min(on_hand, backlog)
        on_hand -= filled_backlog
        backlog -= filled_backlog
        open_orders = _nonnegative_number(sum(arrivals.values()), 'outstanding order quantity')
        position = on_hand + open_orders - backlog
        if not math.isfinite(position):
            raise ValueError('Inventory position exceeds finite numeric range')
        order = 0
        if t % review_weeks == 0:
            gap = target - position
            if not math.isfinite(gap):
                raise ValueError('Order quantity exceeds finite numeric range')
            order = max(0, math.ceil(gap))
        if order:
            arrivals[t + lead] = arrivals.get(t + lead, 0) + order
        ending_open_orders = _nonnegative_number(sum(arrivals.values()), 'outstanding order quantity')
        fulfilled = min(on_hand, demand)
        on_hand -= fulfilled
        unmet = demand - fulfilled
        new_backorders = unmet if shortage_mode == 'backorder' else 0
        lost_sales = unmet if shortage_mode == 'lost_sales' else 0
        backlog = _nonnegative_number(backlog + new_backorders, 'resulting backorders')
        shortage_cost = _nonnegative_number(unmet * margin, 'shortage cost')
        holding_cost = _nonnegative_number(on_hand * holding_rate, 'holding cost')
        total_cost = _nonnegative_number(shortage_cost + holding_cost, 'total cost')
        ledger.append({'week':row['week'], 'received':received, 'starting_inventory_position':position,
                       'ordered':order, 'open_orders':ending_open_orders, 'demand':demand,
                       'fulfilled':fulfilled, 'filled_backorders':filled_backlog,
                       'unmet_demand':unmet, 'new_backorders':new_backorders, 'backorders':backlog,
                       'lost_sales':lost_sales, 'shortage_mode':shortage_mode,
                       'on_hand':on_hand, 'shortage_cost':shortage_cost, 'holding_cost':holding_cost,
                       'cost':total_cost})
    return ledger
