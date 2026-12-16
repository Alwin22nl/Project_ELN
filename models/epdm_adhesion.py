from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

@dataclass
class EpdmAdhesionPrep:
    sample_id: str
    operator_id: int
    remark: str
    prepared_date: datetime

@dataclass
class EpdmAdhesionTest:
    sample_id: int
    operator_id: int
    remark: str
    europees: Optional[Decimal]
    trc: Optional[Decimal]
    carlisle: Optional[Decimal]
    rubber: Optional[Decimal]
    copper: Optional[Decimal]
    wood: Optional[Decimal]
    aluminium: Optional[Decimal]
    aluminium_anod: Optional[Decimal]
    lead: Optional[Decimal]
    rvs: Optional[Decimal]
    concrete: Optional[Decimal]
    glass: Optional[Decimal]
    pvc: Optional[Decimal]
    pmma: Optional[Decimal]
    pc: Optional[Decimal]