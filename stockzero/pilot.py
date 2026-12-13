"""Dataset intake readiness is separate from external operating acceptance."""
from stockzero.domain.schemas import serialize
from stockzero.ingestion.validation import validate_dataset,demand_as_of


def pilot_readiness(dataset,as_of,policy):
    report=validate_dataset(dataset,'advanced',as_of,policy.get('confirmed_absence',()),policy.get('max_snapshot_age_days',0),policy)
    rows=demand_as_of(dataset,as_of);errors=[i for i in report.issues if i.severity=='ERROR']
    available=sum(r.get('coverage') is True and r.get('availability_state')=='OBSERVED_AVAILABLE' for r in rows)
    ready=sum('DATED_PLAN' in c['flags'] for c in report.capabilities.values())
    return {'dataset_id':dataset.run_id,'as_of':report.as_of if hasattr(report,'as_of') else str(as_of),
        'technical_input_status':'VALIDATED_INPUT_SCOPE' if ready and not errors else 'CORRECT_INPUTS_BEFORE_SHADOW_PLANNING',
        'dated_plan_series':ready,'series':len(report.capabilities),'completed_history_rows':len(rows),'observed_available_rows':available,
        'issues':[serialize(i) for i in report.issues],'capabilities':report.capabilities,
        'operational_acceptance':'PENDING_GENUINE_CUSTOMER_SHADOW_CYCLES',
        'commercial_acceptance':'PENDING_CUSTOMER_RECONCILIATION_AND_SIGNOFF',
        'calibration_accepted':False,'savings_verified':False,
        'next_actions':['Confirm source/accounting meanings and units','Review dated stock/receipts/commitments with purchasing owner','Freeze policies and prospective comparison dates','Record buyer overrides, adverse outcomes and matured results','Reconcile monetary evidence and obtain scope-specific sign-off']}
