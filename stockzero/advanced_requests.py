"""Versioned, bounded configuration entry point for advanced local proposals."""
from stockzero.replenishment.constraints import SupplierRule
from stockzero.replenishment.advanced import Batch,continuous_review,project_fefo,transfer_proposals
from stockzero.replenishment.supplier_selection import SupplierAlternative,select_suppliers,select_dated_suppliers,select_historical_suppliers
from stockzero.replenishment.diagnostics import segment_inventory
from stockzero.shadow import shadow_cycle


def run_advanced_request(request):
    if not isinstance(request,dict) or request.get('schema_version')!='1.0':raise ValueError('ADVANCED_REQUEST_SCHEMA_REQUIRED')
    kind=request['kind'];parameters=dict(request['parameters'])
    if kind=='continuous':
        parameters['rule']=SupplierRule.from_record(parameters['rule']);return continuous_review(**parameters)
    if kind=='fefo':
        parameters['batches']=[Batch(**r) for r in parameters['batches']];return project_fefo(**parameters)
    if kind=='suppliers':
        alternatives=[]
        for value in parameters.pop('alternatives'):
            item=dict(value);item['rule']=SupplierRule.from_record(item['rule']);alternatives.append(SupplierAlternative(**item))
        return select_suppliers(alternatives,**parameters)
    if kind=='historical_suppliers':
        from stockzero.domain.schemas import CanonicalDataset
        parameters['dataset']=CanonicalDataset.from_dict(parameters['dataset'])
        return select_historical_suppliers(**parameters)
    if kind=='dated_suppliers':return select_dated_suppliers(**parameters)
    if kind=='segments':return segment_inventory(**parameters)
    if kind=='shadow':return shadow_cycle(**parameters)
    if kind=='transfers':
        for field in ('stock','needs'):
            rows=parameters[field];keys=[(r['sku_id'],r['location_id']) for r in rows]
            if len(keys)!=len(set(keys)):raise ValueError('DUPLICATE_TRANSFER_LOCATION')
            parameters[field]={key:row['quantity'] for key,row in zip(keys,rows)}
        result=transfer_proposals(**parameters)
        for field in ('remaining_excess','uncovered_needs'):
            result[field]=[dict(sku_id=k[0],location_id=k[1],quantity=v) for k,v in result[field].items()]
        return result
    raise ValueError('UNKNOWN_ADVANCED_REQUEST_KIND')
