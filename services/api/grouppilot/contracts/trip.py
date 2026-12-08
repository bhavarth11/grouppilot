"""Trip, people and who pays. Money is always integer paise (1 rupee = 100 paise)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

PayerPreset = Literal["one_payer", "each_pays_own", "sponsor_topup"]
PayerKind = Literal["company", "household", "person", "host"]
PaxType = Literal["adult", "child", "infant"]
TripKind = Literal["corporate_offsite", "wedding", "school", "pilgrimage", "other"]


class Payer(BaseModel):
    id: str
    name: str
    kind: PayerKind
    contact: str | None = None


class Household(BaseModel):
    """The unit that travels and pays together.

    payer_id is the household's own wallet: it pays top-ups, and everything when the preset is each_pays_own.
    billed_to overrides the trip's sponsor for the lines the sponsor would pay (a per-household exception,
    e.g. the groom's family hosting its own side of a wedding).
    """

    id: str
    name: str
    payer_id: str | None = None
    billed_to: str | None = None


class Traveller(BaseModel):
    id: str
    full_name: str
    household_id: str
    pax_type: PaxType = "adult"
    origin: str = Field(description="IATA code of the airport they fly from, e.g. BOM")
    linked_adult_id: str | None = Field(default=None, description="For infants: the adult they fly on")
    date_of_birth: date | None = Field(default=None, description="TBO needs it to ticket children and infants")
    pays_own: bool = Field(default=False, description="Their lines go to their household's payer whatever the preset")
    notes: str | None = None


class Trip(BaseModel):
    id: str
    agency_id: str
    name: str
    kind: TripKind
    destination: str = Field(description="IATA code of the destination airport, e.g. GOI")
    destination_city_code: str = Field(description="TBO hotel city code, e.g. GOA-IN")
    start_date: date
    end_date: date
    must_arrive_by: datetime | None = None
    payer_preset: PayerPreset
    sponsor_payer_id: str | None = Field(default=None, description="Pays by default under one_payer and sponsor_topup")
    brief: str | None = None
    status: Literal["planning", "quoted", "booked", "travelling", "closed"] = "planning"
    version: int = 1


class Agency(BaseModel):
    id: str
    name: str
    city: str


class TripSeed(BaseModel):
    """What a seed file in seeds/ contains."""

    agency: Agency
    trip: Trip
    payers: list[Payer]
    households: list[Household]
    travellers: list[Traveller]
