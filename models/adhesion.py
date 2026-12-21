from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

@dataclass
class AdhesionPrep:
    sample_id: str
    operator_id: int
    remark: str
    prepared_date: datetime

@dataclass
class AdhesionTest:
    sample_id: int
    operator_id: int
    remark: str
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