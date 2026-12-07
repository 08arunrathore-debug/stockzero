"""One quantity-rule implementation for planning, simulation and export review."""
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING,localcontext
from fractions import Fraction
from math import lcm
import re
from stockzero.domain.schemas import decimal, quanta, serialize


@dataclass(frozen=True)
class SupplierRule:
    supplier_id: str
    pack_size: int = 1
    order_multiple: int = 1
    moq: int = 0
    line_cap: int | None = None
    total_cap: int | None = None
    allow_split: bool = False
    purchase_to_base: int = 1
    purchase_uom: str = 'base quantum'
    unit_price: Decimal | None = None
    currency: str = ''
    confirmed: bool = False
    policy_version: str = '2.0'
    purchase_unit_price: Decimal | None = None
    price_tiers: tuple = ()
    price_tier_scope: str = 'order_total'

    def __post_init__(self):
        for name in ('pack_size','order_multiple','purchase_to_base'):
            object.__setattr__(self,name,quanta(getattr(self,name),name,positive=True))
        for name in ('moq','line_cap','total_cap'):
            value=getattr(self,name)
            if value is not None:
                object.__setattr__(self,name,quanta(value,name))
        if self.unit_price is not None:
            object.__setattr__(self,'unit_price',decimal(self.unit_price,'unit_price'))
            object.__setattr__(self,'currency',str(self.currency).upper())
            if not re.fullmatch('[A-Z]{3}',self.currency):
                raise ValueError('A three-letter currency is required for prices')
        if self.purchase_unit_price is not None:
            object.__setattr__(self,'purchase_unit_price',decimal(self.purchase_unit_price,'purchase_unit_price'))
            if self.unit_price is None:raise ValueError('Supply the display base price together with the original purchase-unit price')
            object.__setattr__(self,'unit_price',self.purchase_unit_price/self.purchase_to_base)
        if self.price_tier_scope!='order_total':
            raise ValueError('Only explicit all-units order_total price tiers are supported')
        tiers=[];previous=0
        previous_price=Fraction(self.purchase_unit_price)/self.purchase_to_base if self.purchase_unit_price is not None else (Fraction(self.unit_price) if self.unit_price is not None else None)
        for tier in self.price_tiers:
            if not isinstance(tier,dict) or set(tier)-{'min_qty','unit_price','purchase_unit_price'}:
                raise ValueError('Price tiers require min_qty and one explicit price basis')
            threshold=quanta(tier.get('min_qty'),'price tier min_qty',positive=True)
            if threshold<=previous:raise ValueError('Price tier thresholds must be strictly increasing')
            if ('unit_price' in tier)==('purchase_unit_price' in tier):
                raise ValueError('Price tiers require exactly one base or purchase-unit price')
            field='unit_price' if 'unit_price' in tier else 'purchase_unit_price'
            price=decimal(tier[field],'tier price')
            fraction=Fraction(price)/(self.purchase_to_base if field=='purchase_unit_price' else 1)
            if previous_price is None:raise ValueError('A base contract price is required below the first tier')
            if fraction>previous_price:raise ValueError('Quantity-discount prices must not increase')
            tiers.append({'min_qty':threshold,field:price});previous=threshold;previous_price=fraction
        object.__setattr__(self,'price_tiers',tuple(tiers))
        for name in ('allow_split','confirmed'):
            if not isinstance(getattr(self,name),bool):
                raise ValueError(f'{name} must be explicit boolean')

    @classmethod
    def from_record(cls, record):
        return cls(**{name:record[name] for name in cls.__dataclass_fields__ if name in record})


@dataclass(frozen=True)
class OrderContext:
    allow_partial: bool = False
    capacity_remaining: int | None = None
    budget: Decimal | None = None
    max_split_lines: int = 1000

    def __post_init__(self):
        if not isinstance(self.allow_partial,bool):raise ValueError('Partial planning must be explicitly true or false')
        if self.capacity_remaining is not None:object.__setattr__(self,'capacity_remaining',quanta(self.capacity_remaining,'capacity_remaining'))
        if self.budget is not None:object.__setattr__(self,'budget',decimal(self.budget,'budget'))
        object.__setattr__(self,'max_split_lines',quanta(self.max_split_lines,'max_split_lines',positive=True))


@dataclass
class OrderDecision:
    raw_required_qty: Decimal
    feasible_qty: int
    split_lines: list
    purchase_qty: Decimal
    purchase_uom: str
    supplier_id: str
    unit_price: Decimal | None
    currency: str
    estimated_total: Decimal | None
    status: str
    reason_codes: list = field(default_factory=list)
    uncovered_qty: Decimal = Decimal(0)
    added_due_to_constraints: Decimal = Decimal(0)
    policy_version: str = '2.0'

    def to_dict(self):
        return serialize(self)


def unit_price_fraction(rule,quantity=0):
    price=Fraction(rule.purchase_unit_price)/rule.purchase_to_base if rule.purchase_unit_price is not None else (Fraction(rule.unit_price) if rule.unit_price is not None else None)
    for tier in getattr(rule,'price_tiers',()):
        if quantity<tier['min_qty']:break
        price=Fraction(tier['unit_price']) if 'unit_price' in tier else Fraction(tier['purchase_unit_price'])/rule.purchase_to_base
    return price


def affordable_quantity(rule,budget,upper,step=1):
    """All-units discounts make cost nonmonotone at breakpoints; inspect each tier."""
    best=0;thresholds=[0,*[t['min_qty'] for t in rule.price_tiers],upper+1]
    for index,begin in enumerate(thresholds[:-1]):
        end=min(upper,thresholds[index+1]-1)
        if begin>end:continue
        price=unit_price_fraction(rule,begin)
        candidate=end if not price else min(end,int(Fraction(budget)//price))
        candidate=candidate//step*step
        if candidate>=begin:best=max(best,candidate)
    return best


def quantity_cost(rule,quantity):
    price=unit_price_fraction(rule,quantity)
    if price is None:return None
    amount=price*quantity;denominator=amount.denominator
    for factor in (2,5):
        while denominator%factor==0:denominator//=factor
    if denominator!=1:raise ValueError('NONTERMINATING_MONEY_AMOUNT: confirm a compatible purchase lot or explicit money rounding policy')
    with localcontext() as context:
        context.prec=max(64,len(str(abs(amount.numerator)))+len(str(amount.denominator))+8)
        return Decimal(amount.numerator)/Decimal(amount.denominator)


def effective_purchase_unit_price(rule,quantity):
    """Selected all-units tier price, expressed per displayed purchase unit."""
    price=unit_price_fraction(rule,quantity)
    if price is None:return None
    amount=price*rule.purchase_to_base
    with localcontext() as context:
        context.prec=max(64,len(str(abs(amount.numerator)))+len(str(amount.denominator))+8)
        return Decimal(amount.numerator)/Decimal(amount.denominator)


def constrain_order(requirement, supplier_rule, context=None):
    rule= supplier_rule if isinstance(supplier_rule,SupplierRule) else SupplierRule.from_record(supplier_rule)
    context=context or OrderContext()
    if not isinstance(context.allow_partial,bool):
        raise ValueError('Partial planning must be explicitly true or false')
    need=decimal(requirement,'raw requirement',nonnegative=False)
    if abs(need)>10**15:
        raise ValueError('Requirement exceeds supported base-quanta range')
    reasons=[]

    def result(lines,status,extra=()):
        quantity=sum(lines)
        price=unit_price_fraction(rule,quantity)
        display_price=Decimal(price.numerator)/Decimal(price.denominator) if price is not None else None
        return OrderDecision(need,quantity,lines,Decimal(quantity)/rule.purchase_to_base,
            rule.purchase_uom,rule.supplier_id,display_price,rule.currency,
            quantity_cost(rule,quantity),
            status,list(dict.fromkeys([*reasons,*extra])),max(Decimal(0),need-quantity),
            max(Decimal(0),Decimal(quantity)-max(Decimal(0),need)),rule.policy_version)

    if need<=0:
        return result([],'NO_ORDER')
    if not rule.confirmed or not rule.supplier_id:
        return result([],'REVIEW_REQUIRED',['UNKNOWN_SUPPLIER_TERMS'])
    step=lcm(rule.pack_size,rule.order_multiple)
    minimum=max(step,((rule.moq+step-1)//step)*step)
    wanted=max(minimum,int((need/step).to_integral_value(rounding=ROUND_CEILING))*step)
    if wanted>10**15:
        raise ValueError('Rounded requirement exceeds supported quantity range')
    if need%rule.pack_size:
        reasons.append('PACK_ROUND_UP')
    if need%rule.order_multiple:
        reasons.append('MULTIPLE_ROUND_UP')
    if minimum>need:
        reasons.append('MOQ_ROUND_UP')
    maximum=(rule.line_cap//step)*step if rule.line_cap is not None else wanted
    if maximum<minimum:
        return result([],'BLOCKED',['MOQ_CAP_CONFLICT'])
    if rule.allow_split:
        lines_needed=max(1,(wanted+maximum-1)//maximum)
        if lines_needed>quanta(context.max_split_lines,'max_split_lines',positive=True):
            return result([],'BLOCKED',['SPLIT_RESOURCE_LIMIT'])
        wanted=max(wanted,lines_needed*minimum)
    else:
        lines_needed=1
    limits=[]
    if not rule.allow_split:
        limits.append((maximum,'LINE_CAP'))
    if rule.total_cap is not None:
        limits.append((rule.total_cap,'TOTAL_CAP'))
    if context.capacity_remaining is not None:
        limits.append((quanta(context.capacity_remaining,'capacity_remaining'),'HARD_CAPACITY_CONFLICT'))
    if context.budget is not None:
        if rule.unit_price is None:
            return result([],'BLOCKED',['UNKNOWN_PRICE_FOR_BUDGET'])
        budget=decimal(context.budget,'budget')
        if quantity_cost(rule,wanted)>budget:
            limits.append((affordable_quantity(rule,budget,wanted,step),'BUDGET_LIMIT'))
    cap=min([wanted,*[value for value,_ in limits]])//step*step
    exceeded=[code for value,code in limits if wanted>value]
    if exceeded:
        if not context.allow_partial or cap<minimum:
            return result([],'BLOCKED',exceeded)
        wanted=cap
        reasons.extend(exceeded)
    if rule.allow_split:
        lines_needed=max(1,(wanted+maximum-1)//maximum)
        if wanted<lines_needed*minimum:
            # A smaller valid partial allocation may fit in fewer lines.
            if not context.allow_partial:
                return result([],'BLOCKED',['MOQ_CAP_CONFLICT'])
            lines_needed-=1
            wanted=min(wanted,lines_needed*maximum)
        if lines_needed<1 or wanted<minimum:
            return result([],'BLOCKED',['MOQ_CAP_CONFLICT'])
        remaining=wanted
        lines=[]
        for index in range(lines_needed):
            quantity=min(maximum,remaining-(lines_needed-index-1)*minimum)
            lines.append(quantity)
            remaining-=quantity
        if len(lines)>1:
            reasons.append('MAX_LINE_SPLIT')
    else:
        lines=[wanted]
    decision=result(lines,'PARTIAL' if wanted<need else 'FEASIBLE')
    errors=verify_decision(decision,rule,context)
    if errors:
        raise ValueError('Internal invalid constraint decision: '+', '.join(errors))
    return decision


def verify_decision(decision,rule,context=None):
    """Independent acceptance checks; optimizer incumbents must pass this too."""
    context=context or OrderContext()
    errors=[]
    if not isinstance(decision.feasible_qty,int) or isinstance(decision.feasible_qty,bool) or decision.feasible_qty<0:
        return ['INVALID_TOTAL_QUANTITY']
    lines=decision.split_lines
    if decision.feasible_qty!=sum(lines):
        errors.append('SPLIT_TOTAL_MISMATCH')
    if any(not isinstance(q,int) or isinstance(q,bool) or q<=0 or q<rule.moq
           or q%rule.pack_size or q%rule.order_multiple
           or (rule.line_cap is not None and q>rule.line_cap) for q in lines):
        errors.append('INVALID_LINE')
    if len(lines)>1 and not rule.allow_split:
        errors.append('UNAPPROVED_SPLIT')
    if rule.total_cap is not None and decision.feasible_qty>rule.total_cap:
        errors.append('TOTAL_CAP')
    if context.capacity_remaining is not None and decision.feasible_qty>context.capacity_remaining:
        errors.append('HARD_CAPACITY_CONFLICT')
    if context.budget is not None and (decision.estimated_total is None or decision.estimated_total>decimal(context.budget)):
        errors.append('BUDGET_LIMIT')
    if rule.unit_price is not None and decision.estimated_total!=quantity_cost(rule,decision.feasible_qty):
        errors.append('COST_MISMATCH')
    if decision.purchase_qty*rule.purchase_to_base!=decision.feasible_qty:
        errors.append('UOM_MISMATCH')
    if decision.feasible_qty>0 and not rule.confirmed:
        errors.append('UNKNOWN_SUPPLIER_TERMS')
    return errors
