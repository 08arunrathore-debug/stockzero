"""Local shadow-cycle evidence. Recording an attestation does not verify savings."""
import hashlib
import json
import re
from datetime import datetime,timezone
from stockzero.domain.schemas import timestamp,quanta,decimal,currency_code

REQUIRED_CONFIRMATIONS=('business_rules','opening_inventory','supplier_terms','source_reconciliation')


def shadow_cycle(*,pilot_id,plan_id,dataset_id,forecast_id,created_at,comparison_at,
                 confirmations,recommended,actual,reviewer_id,acceptance='PENDING',notes=''):
    """Use pseudonymous identifiers; actual purchases remain dated source evidence."""
    for name,value in [('pilot',pilot_id),('reviewer',reviewer_id)]:
        if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',value):raise ValueError('PSEUDONYMOUS_'+name.upper()+'_ID_REQUIRED')
    if not all(isinstance(v,str) and v for v in (plan_id,dataset_id,forecast_id)):raise ValueError('BOUND_SOURCE_IDENTITIES_REQUIRED')
    if not isinstance(notes,str) or len(notes)>10000:raise ValueError('SHADOW_SCOPE_NOTE_LIMIT')
    if acceptance not in ('PENDING','ACCEPTED_SCOPE','REJECTED_SCOPE'):raise ValueError('INVALID_CUSTOMER_ACCEPTANCE_STATE')
    at=timestamp(created_at);compared=timestamp(comparison_at)
    if compared<at:raise ValueError('COMPARISON_BEFORE_SHADOW_CREATION')
    if not isinstance(confirmations,dict) or set(confirmations)!=set(REQUIRED_CONFIRMATIONS) or any(type(v)is not bool for v in confirmations.values()):raise ValueError('EXPLICIT_SHADOW_CONFIRMATIONS_REQUIRED')
    if len(recommended)>10000 or len(actual)>10000:raise ValueError('SHADOW_RESOURCE_LIMIT')
    def purchases(rows,source_required):
        result=[];seen=set()
        for row in rows:
            key=(row['sku_id'],row['location_id'],row['supplier_id'],row['source_id'])
            if key in seen:raise ValueError('DUPLICATE_SHADOW_PURCHASE')
            seen.add(key);ordered=timestamp(row['ordered_at'])
            if ordered>compared:raise ValueError('ACTUAL_PURCHASE_AFTER_COMPARISON')
            if source_required and not row.get('source_id'):raise ValueError('ACTUAL_SOURCE_EVIDENCE_REQUIRED')
            result.append({**dict(zip(('sku_id','location_id','supplier_id','source_id'),key)),
              'ordered_at':ordered.isoformat(),'quantity':quanta(row['quantity']),
              'cost':str(decimal(row['cost'])),'currency':currency_code(row['currency'])})
        return result
    advised=purchases(recommended,False);observed=purchases(actual,True)
    if (observed or acceptance!='PENDING') and compared>datetime.now(timezone.utc):raise ValueError('ACTUAL_COMPARISON_CANNOT_BE_IN_FUTURE')
    if acceptance!='PENDING' and (not all(confirmations.values()) or not observed or not notes.strip()):
        raise ValueError('ACCEPTANCE_REQUIRES_CONFIRMATIONS_ACTUAL_EVIDENCE_AND_SCOPE_NOTE')
    result={'pilot_id':pilot_id,'plan_id':plan_id,'dataset_id':dataset_id,'forecast_id':forecast_id,
      'created_at':at.isoformat(),'comparison_at':compared.isoformat(),'confirmations':confirmations,
      'recommended':advised,'actual':observed,'reviewer_id':reviewer_id,'acceptance':acceptance,
      'notes':notes,'customer_savings_verified':False,'calibration_accepted':False,
      'scope':'Purchase comparison only; observed actual purchases do not establish counterfactual financial savings.'}
    result['record_id']=hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
    return result
