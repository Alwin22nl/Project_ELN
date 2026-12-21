from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional


@dataclass
class MixBatch:
    batch_nr: str
    mix_date: date
    product_id: int
    initial_weight_kg: Decimal
    initial_vtmo_kg: Decimal
    moisture_ppm: Decimal
    remark: str
    vtmo_kg: Optional[Decimal] = None
    total_vtmo_kg: Optional[Decimal] = None
    new_total_weight_kg: Optional[Decimal] = None
    initial_weight_expression: Optional[str] = None
