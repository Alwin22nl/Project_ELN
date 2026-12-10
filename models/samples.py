from dataclasses import dataclass
from datetime import date
from typing import Optional

@dataclass
class Samples:
    batch_nr: str
    prod_date: date
    product_id: int
    afterstorage_required: bool
    remark: str
    mix_batch_id: Optional[int] = None