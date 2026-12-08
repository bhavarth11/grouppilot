"""The one tool layer. The copilot, the web app and outside bots (MCP) all call these tools.

Tools are either "read" (search, look up) or "propose" (create a Change for the agent to approve).
No tool executes a write: execution happens only through POST /changes/{id}/execute with an approval token.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

ToolKind = Literal["read", "propose"]


class GetTripIn(BaseModel):
    trip_id: str


class SearchFlightsIn(BaseModel):
    trip_id: str
    origin: str = Field(description="IATA code, e.g. BOM")
    destination: str = Field(description="IATA code, e.g. GOI")
    date: date
    pax: int = Field(ge=1, le=60, description="Travellers to seat; GroupPilot splits into PNRs of at most 9")
    arrive_by: str | None = Field(default=None, description="HH:MM local; drop flights that land later")


class SearchHotelsIn(BaseModel):
    trip_id: str
    city_code: str = Field(description="TBO city code from the trip, e.g. GOA-IN")
    check_in: date
    check_out: date
    rooms: int = Field(ge=1, le=60)
    adults_per_room: int = Field(default=2, ge=1, le=3)
    refundable_only: bool = False


class SearchTransfersIn(BaseModel):
    trip_id: str
    city_code: str
    date: date
    pax: int = Field(ge=1, le=200)


class QuoteItem(BaseModel):
    option_id: str = Field(description="An option_id returned by a search tool in this conversation")
    travellers: str = Field(default="all", description='"all", "origin:BOM", or comma-separated traveller ids')
    is_topup: bool = Field(default=False, description="Under sponsor_topup, the travellers pay this line themselves")


class BuildQuoteIn(BaseModel):
    trip_id: str
    items: list[QuoteItem]
    markup_pct: float = Field(default=8.0, ge=0, le=40)


class GetQuoteIn(BaseModel):
    quote_id: str


class ProposeBookingIn(BaseModel):
    quote_id: str


class GetChangeIn(BaseModel):
    change_id: str
