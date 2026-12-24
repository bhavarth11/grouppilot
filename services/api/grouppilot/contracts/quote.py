"""Options from supplier searches, and the priced quote built from them."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Product = Literal["air", "hotel", "transfer", "experience"]


class SupplierRef(BaseModel):
    """Everything needed to re-price or book this option at TBO later."""

    supplier: Literal["tbo"] = "tbo"
    trace_id: str | None = None
    result_index: str | None = None
    booking_code: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class FlightOption(BaseModel):
    option_id: str
    origin: str
    destination: str
    airline: str
    flight_number: str
    departs_at: datetime
    arrives_at: datetime
    is_lcc: bool
    can_hold: bool = Field(description="Full-service fares can be held until last_ticket_date; low-cost fares can't")
    last_ticket_date: datetime | None = None
    seats_shown: int = Field(description="TBO shows at most 9")
    pax: int
    total_paise: int
    per_pax_paise: int
    cancellation: str | None = None
    ref: SupplierRef


class HotelOption(BaseModel):
    option_id: str
    hotel_code: str
    hotel_name: str
    stars: int
    area: str
    room_name: str
    rooms: int
    nights: int
    meal: str
    refundable: bool
    cancel_by: datetime | None = Field(description="Last moment to cancel without charge")
    total_paise: int
    per_room_night_paise: int
    notes: str | None = None
    ref: SupplierRef


class TransferOption(BaseModel):
    option_id: str
    service_date: date | None = None
    vehicle: str
    vehicles: int
    max_pax: int
    total_paise: int
    cancellation: str
    ref: SupplierRef


class ExperienceOption(BaseModel):
    option_id: str
    name: str
    service_date: date
    starts: str = Field(description="HH:MM")
    hours: float
    pax: int
    total_paise: int
    per_pax_paise: int
    cancellation: str
    ref: SupplierRef


class QuoteLine(BaseModel):
    product: Product
    option_id: str
    description: str
    travellers: list[str] = Field(description="Traveller ids this line covers")
    amount_paise: int
    payer_id: str
    is_topup: bool = False
    refundable: bool = True
    cancel_by: datetime | None = None


class PayerTotal(BaseModel):
    payer_id: str
    payer_name: str
    amount_paise: int


class Quote(BaseModel):
    id: str
    trip_id: str
    status: Literal["draft", "sent", "accepted", "superseded"] = "draft"
    lines: list[QuoteLine]
    supplier_total_paise: int
    markup_pct: float
    markup_paise: int
    total_paise: int
    per_head_paise: int
    by_payer: list[PayerTotal]
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime
