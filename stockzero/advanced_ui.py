"""Optional local decision tools with explicit data confirmation and bound results."""
from datetime import date
import hashlib
import json
import pandas as pd
import streamlit as st
from stockzero.domain.schemas import serialize
from stockzero.replenishment.constraints import SupplierRule
from stockzero.replenishment.advanced import Batch,continuous_review,project_fefo,transfer_proposals
from stockzero.replenishment.supplier_selection import SupplierAlternative,select_suppliers


def _show_result(kind,payload,action,confirmed):
    signature=hashlib.sha256(json.dumps(serialize(payload),sort_keys=True).encode()).hexdigest()
    key='advanced_result_'+kind
    if st.session_state.get(key,{}).get('signature')!=signature:st.session_state.pop(key,None)
    if st.button('Calculate '+kind,disabled=not confirmed,key='advanced_run_'+kind):
        try:
            value=action()
            st.session_state[key]={'signature':signature,'result':value}
        except (ValueError,TypeError,KeyError) as exc:st.error('Check the confirmed inputs: '+str(exc))
    saved=st.session_state.get(key)
    if saved:
        value=saved['result']
        if kind=='continuous review':
            st.metric('Inventory position',value['inventory_position'])
            st.metric('Proposed order units',value['decision']['feasible_qty'])
            st.write('Reorder point reached.' if value['triggered'] else 'Inventory position is above the reorder point.')
            st.caption('Quantity calculation only. Confirm prices, supplier calendar and receipt timing in the dated purchase plan.')
        elif kind=='batch expiry':
            st.metric('Fulfilled units',value['fulfilled']);st.metric('Expired units',value['expired_units'])
            st.metric('Unmet units',value['unmet']);st.dataframe(pd.DataFrame(value['events']),hide_index=True)
        elif kind=='supplier comparison':
            st.write('Lowest modeled cost within the confirmed quantity bounds:')
            if value['chosen']:
                st.metric('Estimated scenario cost ('+value['currency']+')',value['chosen']['expected_total_cost'])
                st.dataframe(pd.DataFrame(value['chosen']['allocations']),hide_index=True)
            st.caption('Compare alternatives below. Scenario costs are assumptions, not verified service probabilities.')
        elif kind=='location transfers':st.dataframe(pd.DataFrame(value['proposals']),hide_index=True)
        st.json(value,expanded=False)
        reviewer=st.text_input('Proposal reviewer',key='advanced_reviewer_'+kind)
        notes=st.text_input('Proposal review notes',key='advanced_review_notes_'+kind)
        if st.button('Record proposal review',disabled=not reviewer.strip() or not notes.strip(),key='advanced_review_'+kind):
            from datetime import datetime,timezone
            from stockzero.storage import LocalStore
            result_hash=hashlib.sha256(json.dumps(serialize(value),sort_keys=True).encode()).hexdigest()
            saved['review']={'reviewer':reviewer.strip(),'notes':notes.strip(),'at':datetime.now(timezone.utc).isoformat(),
              'input_signature':signature,'result_sha256':result_hash,'scope':'Manual proposal review, not an automatically issued purchase order'}
            saved['inputs']=serialize(payload)
            LocalStore().save('proposals',signature,saved)
            st.success('Proposal review recorded locally. No order was sent.')
        st.download_button('Download '+kind+' comparison',json.dumps(serialize(saved),indent=2),
          'stockzero_'+kind.replace(' ','_')+'.json','application/json',key='advanced_download_'+kind)
        st.caption('Local proposal only. These inputs and results are separate from the approved purchase-order workflow.')


def render_advanced_tools():
    with st.expander('Advanced inventory decision tools',expanded=False):
        st.write('Use confirmed units and one currency. These optional tools do not send orders or change an approved purchase plan.')
        tool=st.selectbox('Decision tool',['Continuous review','Batch expiry','Supplier comparison','Location transfers'],key='advanced_tool')
        if tool=='Continuous review':
            supplier_id=st.text_input('Confirmed supplier identifier',key='advanced_continuous_supplier')
            policy=st.selectbox('Reorder policy',['sQ','sS'],key='advanced_policy')
            values={name:st.number_input(label,min_value=0,value=value,key='advanced_'+name) for name,label,value in [
              ('on_hand','Usable on hand',0),('outstanding','Confirmed outstanding supply',0),
              ('reserved','Reserved units (excluding backlog)',0),('backlog','Backlog units',0),
              ('reorder_point','Reorder point',0)]}
            target=st.number_input('Fixed order quantity' if policy=='sQ' else 'Order-up-to quantity',min_value=1,value=10,key='advanced_target')
            pack=st.number_input('Purchase pack in base units',min_value=1,value=1,key='advanced_pack')
            confirmed=st.checkbox('I confirm the stock, disjoint commitments and reorder rule',key='advanced_continuous_confirm')
            payload={**values,'supplier_id':supplier_id,'policy':policy,'target':target,'pack':pack,'confirmed':confirmed}
            _show_result('continuous review',payload,lambda:continuous_review(**values,policy=policy,
                fixed_quantity=target if policy=='sQ' else None,order_up_to=target if policy=='sS' else None,
                rule=SupplierRule(supplier_id,pack_size=pack,confirmed=True),confirmed=confirmed),confirmed and bool(supplier_id.strip()))
        elif tool=='Batch expiry':
            st.caption('Dates use ISO format. Expiry happens before demand at the same timestamp; future receipts remain unavailable.')
            origin=st.text_input('Batch projection origin',value=date.today().isoformat(),key='advanced_batch_origin')
            batches=st.data_editor(pd.DataFrame(columns=['batch_id','quantity','received_at','expires_at','unit_cost']),
              num_rows='dynamic',key='advanced_batches')
            demands=st.data_editor(pd.DataFrame(columns=['at','quantity']),num_rows='dynamic',key='advanced_batch_demand')
            days=st.number_input('Minimum remaining shelf life in days',min_value=0,value=0,key='advanced_shelf_days')
            confirmed=st.checkbox('I confirm batches, costs, expiry dates and demand timing',key='advanced_batch_confirm')
            rows=batches.to_dict('records');demand=demands.to_dict('records')
            payload={'batches':rows,'demands':demand,'origin':origin,'minimum_remaining_days':days,'confirmed':confirmed}
            _show_result('batch expiry',payload,lambda:project_fefo([Batch(**r) for r in rows],demand,as_of=origin,
              minimum_remaining_days=days,confirmed=confirmed),confirmed and bool(rows) and bool(demand))
        elif tool=='Location transfers':
            st.caption('Supply excess after local commitments. Confirm that destination needs remain valid when transfers arrive.')
            origin=st.text_input('Transfer departure date',value=date.today().isoformat(),key='advanced_transfer_origin')
            currency=st.text_input('Transfer cost currency',value='INR',max_chars=3,key='advanced_transfer_currency')
            locations=st.data_editor(pd.DataFrame(columns=['sku_id','location_id','excess','need']),num_rows='dynamic',key='advanced_transfer_stock')
            lanes=st.data_editor(pd.DataFrame(columns=['sku_id','from_location','to_location','lead_days','unit_cost','capacity']),num_rows='dynamic',key='advanced_transfer_lanes')
            confirmed=st.checkbox('I confirm local excess, arrival-time needs, transit times and costs',key='advanced_transfer_confirm')
            records=locations.to_dict('records');routes=lanes.to_dict('records')
            payload={'locations':records,'lanes':routes,'origin':origin,'currency':currency,'confirmed':confirmed}
            def calculate_transfers():
                keys=[(r['sku_id'],r['location_id']) for r in records]
                if len(keys)!=len(set(keys)):raise ValueError('DUPLICATE_LOCATION_STOCK')
                excess={key:r['excess'] for key,r in zip(keys,records)}
                needs={key:r['need'] for key,r in zip(keys,records)}
                result=transfer_proposals(excess,needs,routes,as_of=origin,currency=currency,confirmed=confirmed)
                for field in ('remaining_excess','uncovered_needs'):
                    result[field]=[{'sku_id':key[0],'location_id':key[1],'quantity':value} for key,value in result[field].items()]
                return result
            _show_result('location transfers',payload,calculate_transfers,confirmed and bool(records) and bool(routes))
        else:
            st.caption('Arrival fractions are explicit planning assumptions within the protection period. They are not inferred supplier reliability probabilities.')
            rows=st.data_editor(pd.DataFrame(columns=['supplier_id','unit_price','capacity','pack_size','moq','fixed_cost','minimum_spend']),
              num_rows='dynamic',key='advanced_suppliers')
            currency=st.text_input('Comparison currency code',value='INR',max_chars=3,key='advanced_currency')
            demand=st.number_input('Protection-period demand in base units',min_value=0,value=10,key='advanced_supplier_demand')
            maximum=st.number_input('Maximum total purchase units',min_value=1,max_value=2000,value=20,key='advanced_supplier_max')
            shortage=st.number_input('Cost per unmet unit',min_value=0.,value=10.,key='advanced_shortage_cost')
            holding=st.number_input('Cost per excess unit for this period',min_value=0.,value=1.,key='advanced_holding_cost')
            confirmed=st.checkbox('I confirm supplier terms, calendar eligibility and full arrival within the period',key='advanced_supplier_confirm')
            records=rows.to_dict('records');payload={'suppliers':records,'currency':currency,'demand':demand,
              'maximum':maximum,'shortage':shortage,'holding':holding,'confirmed':confirmed}
            def calculate():
                alternatives=[]
                for r in records:
                    rule=SupplierRule(r['supplier_id'],unit_price=r['unit_price'],currency=currency,pack_size=r['pack_size'],moq=r['moq'],confirmed=True)
                    alternatives.append(SupplierAlternative(rule,r['capacity'],fixed_cost=r['fixed_cost'],minimum_spend=r['minimum_spend']))
                scenarios=[{'probability':1,'demand':demand,'received_fraction':{a.rule.supplier_id:1 for a in alternatives}}]
                return select_suppliers(alternatives,scenarios,maximum_units=maximum,shortage_cost=shortage,holding_cost=holding,confirmed=confirmed)
            _show_result('supplier comparison',payload,calculate,confirmed and bool(records))


def render_shadow_tools(store):
    from stockzero.shadow import shadow_cycle,REQUIRED_CONFIRMATIONS
    from datetime import datetime,timezone
    with st.expander('Customer shadow-cycle record',expanded=False):
        reviewed=st.session_state.get('p2_reviewed')
        from stockzero.replenishment.policy import PlanResult
        if not isinstance(reviewed,tuple) or len(reviewed)!=2 or not isinstance(reviewed[0],PlanResult) or reviewed[0].reviewed is not True:
            st.info('Review and export a dated plan first. Then record actual purchases and buyer acceptance against that exact plan.')
            return
        plan=reviewed[0]
        st.caption('Use pseudonymous pilot and reviewer IDs. Purchase comparisons do not prove savings or calibrated service.')
        pilot=st.text_input('Pseudonymous pilot ID',key='shadow_pilot_id')
        reviewer=st.text_input('Pseudonymous buyer ID',key='shadow_reviewer_id')
        compared=st.text_input('Comparison timestamp (ISO)',value=datetime.now(timezone.utc).isoformat(),key='shadow_comparison_at')
        labels={'business_rules':'Business rules confirmed by buyer','opening_inventory':'Opening inventory reconciled',
          'supplier_terms':'Supplier terms confirmed','source_reconciliation':'Actual-purchase sources reconciled'}
        confirmations={key:st.checkbox(labels[key],key='shadow_confirm_'+key) for key in REQUIRED_CONFIRMATIONS}
        actual=st.data_editor(pd.DataFrame(columns=['sku_id','location_id','supplier_id','source_id','ordered_at','quantity','cost','currency']),
          num_rows='dynamic',key='shadow_actual_purchases').to_dict('records')
        acceptance=st.selectbox('Buyer acceptance status',['PENDING','ACCEPTED_SCOPE','REJECTED_SCOPE'],key='shadow_acceptance')
        notes=st.text_area('Buyer scope, overrides and unresolved issues',key='shadow_notes')
        recommended=[{'sku_id':line['sku_id'],'location_id':line['location_id'],'supplier_id':line['supplier_id'],
          'source_id':plan.run_id+'_'+str(i),'ordered_at':line['order_at'],'quantity':line['feasible_qty'],
          'cost':line['estimated_total'],'currency':line['currency']} for i,line in enumerate(plan.lines)
          if line['feasible_qty'] and line.get('estimated_total') is not None]
        payload={'pilot_id':pilot,'plan_id':plan.run_id,'dataset_id':plan.dataset_id,'forecast_id':plan.forecast_id,
          'created_at':plan.review_records[-1]['at'],'comparison_at':compared,'confirmations':confirmations,
          'recommended':recommended,'actual':actual,'reviewer_id':reviewer,'acceptance':acceptance,'notes':notes}
        if st.button('Save shadow comparison locally',disabled=not pilot or not reviewer,key='shadow_save'):
            try:
                record=shadow_cycle(**payload)
                store.save('shadow_cycles',record['record_id'],record)
                st.success('Shadow comparison saved. Financial savings remain unverified.')
            except (ValueError,KeyError,TypeError) as exc:st.error('Check shadow evidence: '+str(exc))
