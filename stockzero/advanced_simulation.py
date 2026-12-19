"""Matched synthetic operational study for optional advanced policies.

Truth is supplied externally. Decisions consume only completed past demand.
Lost sales, daily opening receipts, expiry before demand, and closing holding
cost are explicit. This is not an accounting/customer-savings evaluation.
"""
from datetime import datetime,timedelta,timezone
from stockzero.domain.schemas import decimal,quanta,serialize
from stockzero.replenishment.constraints import SupplierRule
from stockzero.replenishment.advanced import continuous_review
from stockzero.replenishment.supplier_selection import SupplierAlternative,select_suppliers


def simulate_advanced(truth,*,policy,opening=10,shelf_life=7,shortage_unit_cost=10,
                      holding_unit_day_cost='.1',budget_per_review=None,unit_acquisition_cost=1):
    if policy not in ('periodic_single','continuous_single','multi_supplier'):raise ValueError('UNKNOWN_ADVANCED_SIMULATION_POLICY')
    if not truth or len(truth)>366:raise ValueError('SIMULATION_CALENDAR_LIMIT')
    opening=quanta(opening);shelf_life=quanta(shelf_life,positive=True)
    shortage_cost=decimal(shortage_unit_cost);holding_rate=decimal(holding_unit_day_cost)
    budget=None if budget_per_review is None else decimal(budget_per_review)
    normal_price=decimal(unit_acquisition_cost)
    batches=[{'qty':opening,'expires':shelf_life,'unit_cost':normal_price}]
    pipeline=[];history=[];ledger=[];orders=[]
    procurement=decimal(0);holding=decimal(0);shortage=decimal(0);expiry_loss=decimal(0)
    total_received=0;total_filled=0;total_expired=0;total_demand=0;cogs=decimal(0);capital=[];absolute_errors=[]
    for day,row in enumerate(truth):
        demand=quanta(row['demand']);received=0;expired=0
        start=sum(b['qty'] for b in batches)
        due=[p for p in pipeline if p['at']==day];pipeline=[p for p in pipeline if p['at']!=day]
        for order in due:
            batches.append({'qty':order['qty'],'expires':day+shelf_life,'unit_cost':order['unit_cost']});received+=order['qty']
        for batch in batches:
            if batch['expires']<=day:
                expired+=batch['qty'];expiry_loss+=batch['qty']*batch['unit_cost'];batch['qty']=0
        # Demand estimate is deliberately transparent and shared across policies.
        mean=sum(history[-4:])/len(history[-4:]) if history else 2.
        active=row.get('active',True)
        if type(active)is not bool:raise ValueError('PRODUCT_ACTIVITY_MUST_BE_EXPLICIT_BOOLEAN')
        if not active and demand:raise ValueError('INACTIVE_PRODUCT_HAS_DEMAND')
        if active:absolute_errors.append(abs(demand-mean))
        stock=sum(b['qty'] for b in batches)
        outstanding=sum(p['ordered_qty'] for p in pipeline)
        review=policy!='periodic_single' or day%4==0
        allocation=[]
        if review and active:
            target=max(1,int(mean*4+.999999));required=max(0,target-stock-outstanding)
            if policy=='multi_supplier':
                # Current supplier capacity/terms are confirmed before ordering;
                # future actual delay/partial truth is not passed into selection.
                alternatives=[SupplierAlternative(SupplierRule('normal',unit_price=normal_price,currency='INR',confirmed=True),quanta(row['normal_capacity'])),
                              SupplierAlternative(SupplierRule('backup',unit_price=2*normal_price,currency='INR',confirmed=True),quanta(row['backup_capacity']))]
                if required:
                    result=select_suppliers(alternatives,[{'probability':1,'demand':required,'received_fraction':{'normal':1,'backup':1}}],
                      maximum_units=min(40,required),shortage_cost=shortage_cost,holding_cost=1,budget=budget,confirmed=True)
                    allocation=[(d['supplier_id'],d['feasible_qty']) for d in result['chosen']['allocations'] if d['feasible_qty']]
            else:
                rule=SupplierRule('normal',unit_price=normal_price,currency='INR',total_cap=quanta(row['normal_capacity']),confirmed=True)
                if policy=='continuous_single':
                    decision=continuous_review(on_hand=stock,outstanding=outstanding,reserved=0,backlog=0,
                      reorder_point=max(0,int(mean*2)),policy='sS',order_up_to=max(target,int(mean*2)),rule=rule,confirmed=True)['decision']
                    qty=decision['feasible_qty']
                else:qty=min(required,quanta(row['normal_capacity']))
                if budget is not None:qty=min(qty,int(budget/normal_price)) if normal_price else qty
                if qty:allocation=[('normal',qty)]
        for supplier,qty in allocation:
            price=normal_price if supplier=='normal' else 2*normal_price;procurement+=qty*price
            delay=quanta(row[supplier+'_delay']);delivered=quanta(row[supplier+'_delivered_cap'])
            amount=min(qty,delivered);arrival=day+delay
            orders.append({'day':day,'supplier_id':supplier,'quantity':qty,'arrival_day':arrival,'received_qty':amount,
                           'cancelled_qty':qty-amount,'cost':str(qty*price)})
            # Actual delivery shortfall is revealed at arrival, not before.
            if arrival==day:
                batches.append({'qty':amount,'expires':day+shelf_life,'unit_cost':price});received+=amount
            else:pipeline.append({'at':arrival,'qty':amount,'ordered_qty':qty,'unit_cost':price})
        need=demand
        for batch in sorted(batches,key=lambda b:b['expires']):
            fill=min(need,batch['qty']);batch['qty']-=fill;need-=fill;cogs+=fill*batch['unit_cost']
        filled=demand-need;end=sum(b['qty'] for b in batches)
        if start+received-expired-filled!=end:raise AssertionError('DAILY_INVENTORY_CONSERVATION_FAILURE')
        total_received+=received;total_filled+=filled;total_expired+=expired;total_demand+=demand
        if opening+total_received-total_filled-total_expired!=end:raise AssertionError('LIFETIME_INVENTORY_CONSERVATION_FAILURE')
        holding+=end*holding_rate;shortage+=need*shortage_cost;capital.append(sum(b['qty']*b['unit_cost'] for b in batches))
        ledger.append({'day':day,'start':start,'received':received,'expired':expired,'demand':demand,
          'filled':filled,'unmet':need,'end':end,'pipeline':sum(p['ordered_qty'] for p in pipeline),'conserved':True})
        if active:history.append(demand)
    average_capital=sum(capital)/len(capital)
    return serialize({'policy':policy,'ledger':ledger,'orders':orders,'all_conserved':True,
      'metrics':{'procurement_cost':procurement,'holding_cost':holding,'shortage_cost':shortage,
        'expiry_writeoff_memo':expiry_loss,'cash_and_penalty_total':procurement+holding+shortage,
        'fill_rate':total_filled/total_demand if total_demand else None,
        'cycle_service':sum(r['unmet']==0 for r in ledger)/len(ledger),
        'turnover_cost_basis':cogs/average_capital if average_capital else None,
        'average_working_capital':average_capital,'order_frequency_per_day':len(orders)/len(truth),
        'forecast_mae':sum(absolute_errors)/len(absolute_errors) if absolute_errors else None,'expired_units':total_expired},
      'assumptions':['Synthetic known demand; no latent-sales recovery. Same history and supplier truth across policies.',
        'Expiry writeoff is a memo component of procurement, not added twice to cash cost.',
        'Cancelled units are charged to procurement in this conservative assumed nonrefundable scenario.',
        'No default promotion or customer savings established.']})


def simulate_transfers(truth,*,enabled,opening_a=100,opening_b=0,lead_days=2,unit_transfer_cost='.2'):
    """Two-location own-state transfer comparison; no invented instant arrivals."""
    from stockzero.replenishment.advanced import transfer_proposals
    if type(enabled)is not bool:raise ValueError('TRANSFER_POLICY_FLAG_REQUIRED')
    if not 1<=len(truth)<=366:raise ValueError('TRANSFER_SIMULATION_LIMIT')
    lead=quanta(lead_days);stock={'A':quanta(opening_a),'B':quanta(opening_b)};initial=sum(stock.values())
    cost=decimal(unit_transfer_cost);transit=[];history={'A':[],'B':[]};ledger=[];proposals=[];filled_total=0;demand_total=0
    holding=decimal(0);shortage=decimal(0);transfer_cost=decimal(0);capital=[]
    for day,row in enumerate(truth):
        start=dict(stock);arrived={'A':0,'B':0};sent={'A':0,'B':0}
        for shipment in [p for p in transit if p['at']==day]:
            stock[shipment['to']]+=shipment['qty'];arrived[shipment['to']]+=shipment['qty']
        transit=[p for p in transit if p['at']!=day]
        if enabled:
            estimates={loc:sum(history[loc][-4:])/len(history[loc][-4:]) if history[loc] else 2. for loc in stock}
            excess={('SKU',loc):max(0,stock[loc]-int(estimates[loc]*(lead+2)+.999999)) for loc in stock}
            needs={('SKU',loc):max(0,int(estimates[loc]*(lead+2)+.999999)-stock[loc]-sum(p['qty'] for p in transit if p['to']==loc)) for loc in stock}
            lanes=[dict(sku_id='SKU',from_location=a,to_location=b,lead_days=lead,unit_cost=cost,capacity=32) for a,b in [('A','B'),('B','A')]]
            result=transfer_proposals(excess,needs,lanes,as_of=origin_date(day),currency='INR',confirmed=True)
            for p in result['proposals']:
                qty=p['quantity'];a=p['from_location'];b=p['to_location'];stock[a]-=qty;sent[a]+=qty;transfer_cost+=cost*qty
                if lead==0:stock[b]+=qty;arrived[b]+=qty
                else:transit.append({'at':day+lead,'to':b,'qty':qty})
                proposals.append({'day':day,**p})
        for loc in stock:
            demand=quanta(row[loc]);fill=min(demand,stock[loc]);stock[loc]-=fill;filled_total+=fill;demand_total+=demand
            if start[loc]+arrived[loc]-sent[loc]-fill!=stock[loc]:raise AssertionError('LOCATION_BALANCE_FAILURE')
            shortage+=(demand-fill)*10;holding+=decimal(stock[loc])*decimal('.1');history[loc].append(demand)
            ledger.append({'day':day,'location':loc,'start':start[loc],'arrived':arrived[loc],'sent':sent[loc],
              'demand':demand,'filled':fill,'unmet':demand-fill,'end':stock[loc]})
        owned=sum(stock.values())+sum(p['qty'] for p in transit);capital.append(owned)
        if initial-filled_total!=owned:raise AssertionError('NETWORK_CONSERVATION_FAILURE')
    return serialize({'enabled':enabled,'ledger':ledger,'proposals':proposals,'all_conserved':True,
      'holding_cost':holding,'shortage_cost':shortage,'transfer_cost':transfer_cost,'total_cost':holding+shortage+transfer_cost,
      'fill_rate':filled_total/demand_total if demand_total else None,'mean_owned_working_capital':sum(capital)/len(capital),
      'scope':'Two locations, same confirmed opening stock and demand truth, fixed transit and costs; no procurement or customer savings.'})


def origin_date(day):
    return (datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(days=day)).isoformat()
