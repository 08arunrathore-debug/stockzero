"""Explicit periodic-review inventory simulation for diagnostic evaluation."""
import math


def simulate_inventory(rows, target_column, *, review_weeks=1):
    """Simulate one SKU. At each week start receive, review/order, then meet demand.

    Orders placed at week t arrive at the start of t + lead weeks. Inventory
    position is on-hand + outstanding orders - backorders. Initial on-hand and
    backorders and optional initial_orders are supplied in the first row.
    Each initial order is (arrival week index, quantity).
    Stockout cost is assessed once on newly unmet demand, even if backordered;
    holding cost is assessed on ending on-hand inventory each week.
    """
    if review_weeks < 1:
        raise ValueError('review_weeks must be positive')
    if not rows:
        return []
    on_hand = float(rows[0]['on_hand'])
    backlog = float(rows[0].get('backorders', 0))
    arrivals = {}
    for due, qty in rows[0].get('initial_orders', []):
        if not isinstance(due, int) or due < 0 or float(qty) < 0:
            raise ValueError('Invalid initial open order')
        arrivals[due] = arrivals.get(due, 0) + float(qty)
    ledger = []
    for t, row in enumerate(rows):
        lead = int(row['lead_weeks'])
        if lead < 1 or any(float(row[k]) < 0 for k in ('demand', 'unit_margin', 'holding_cost', target_column)) or on_hand < 0 or backlog < 0:
            raise ValueError('Invalid demand, costs, target, inventory, or lead time')
        received = arrivals.pop(t, 0)
        on_hand += received
        filled_backlog = min(on_hand, backlog)
        on_hand -= filled_backlog
        backlog -= filled_backlog
        open_orders = sum(arrivals.values())
        position = on_hand + open_orders - backlog
        order = max(0, math.ceil(float(row[target_column]) - position)) if t % review_weeks == 0 else 0
        if order:
            arrivals[t + lead] = arrivals.get(t + lead, 0) + order
        demand = float(row['demand'])
        fulfilled = min(on_hand, demand)
        on_hand -= fulfilled
        unmet = demand - fulfilled
        backlog += unmet
        ledger.append({'week':row['week'], 'received':received, 'starting_inventory_position':position,
                       'ordered':order, 'open_orders':sum(arrivals.values()), 'demand':demand,
                       'fulfilled':fulfilled, 'filled_backorders':filled_backlog, 'new_backorders':unmet, 'backorders':backlog,
                       'on_hand':on_hand, 'cost':unmet*float(row['unit_margin']) + on_hand*float(row['holding_cost'])})
    return ledger
