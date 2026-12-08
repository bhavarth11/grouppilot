"""Deterministic demo inventory for the mock TBO server.

Every schedule, hotel and price here is fictional. It is shaped like TBO's
inventory so GroupPilot can be tested against realistic limits, and it is
generated from a fixed seed so every demo run sees the same numbers.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

AIRPORTS = {
    "BOM": "Mumbai",
    "BLR": "Bengaluru",
    "DEL": "Delhi",
    "GOI": "Goa",
    "UDR": "Udaipur",
    "JAI": "Jaipur",
}

AIRLINES = {
    "6E": {"name": "IndiGo", "lcc": True},
    "QP": {"name": "Akasa Air", "lcc": True},
    "IX": {"name": "Air India Express", "lcc": True},
    "AI": {"name": "Air India", "lcc": False},
}


@dataclass(frozen=True)
class FlightTemplate:
    airline: str
    number: str
    origin: str
    destination: str
    dep: time
    minutes: int
    base_fare: int  # INR per adult, before date variation
    seats: int  # seats left to sell on each day (internal; Search shows at most 9)


def _t(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


# A small fictional timetable. Each template runs every day.
TIMETABLE: list[FlightTemplate] = [
    # Mumbai <-> Goa
    FlightTemplate("6E", "5317", "BOM", "GOI", _t("06:10"), 75, 4300, 31),
    FlightTemplate("QP", "1121", "BOM", "GOI", _t("09:40"), 70, 4650, 22),
    FlightTemplate("AI", "663", "BOM", "GOI", _t("11:25"), 80, 6900, 18),
    FlightTemplate("6E", "6713", "BOM", "GOI", _t("16:55"), 75, 3900, 40),
    FlightTemplate("6E", "5318", "GOI", "BOM", _t("08:20"), 75, 4100, 35),
    FlightTemplate("AI", "664", "GOI", "BOM", _t("13:30"), 80, 6600, 20),
    FlightTemplate("QP", "1122", "GOI", "BOM", _t("19:10"), 70, 4800, 26),
    # Bengaluru <-> Goa
    FlightTemplate("6E", "7091", "BLR", "GOI", _t("07:05"), 70, 3700, 28),
    FlightTemplate("IX", "2817", "BLR", "GOI", _t("10:15"), 75, 3450, 24),
    FlightTemplate("AI", "541", "BLR", "GOI", _t("12:40"), 75, 6200, 16),
    FlightTemplate("6E", "7092", "GOI", "BLR", _t("09:30"), 70, 3800, 30),
    FlightTemplate("IX", "2818", "GOI", "BLR", _t("18:45"), 75, 3600, 22),
    # Delhi <-> Goa
    FlightTemplate("6E", "2134", "DEL", "GOI", _t("05:50"), 150, 7400, 34),
    FlightTemplate("AI", "883", "DEL", "GOI", _t("08:35"), 155, 10900, 21),
    FlightTemplate("QP", "1402", "DEL", "GOI", _t("10:50"), 150, 8100, 19),
    FlightTemplate("6E", "2135", "GOI", "DEL", _t("12:05"), 155, 7600, 33),
    FlightTemplate("AI", "884", "GOI", "DEL", _t("17:20"), 160, 10400, 20),
    # Delhi / Mumbai <-> Udaipur
    FlightTemplate("6E", "2471", "DEL", "UDR", _t("06:30"), 80, 5600, 30),
    FlightTemplate("AI", "471", "DEL", "UDR", _t("10:05"), 85, 8200, 18),
    FlightTemplate("6E", "5123", "BOM", "UDR", _t("07:45"), 75, 5100, 26),
    FlightTemplate("AI", "645", "BOM", "UDR", _t("12:10"), 80, 7900, 16),
    FlightTemplate("6E", "2472", "UDR", "DEL", _t("15:40"), 85, 5900, 30),
    FlightTemplate("6E", "5124", "UDR", "BOM", _t("17:05"), 80, 5300, 26),
    FlightTemplate("AI", "646", "UDR", "BOM", _t("19:30"), 80, 7700, 16),
]


@dataclass(frozen=True)
class RoomTemplate:
    code: str
    name: str
    nightly: int  # INR per room per night, refundable rate, two adults
    rooms: int  # rooms of this type the hotel will sell per night
    max_adults: int = 2


@dataclass(frozen=True)
class HotelTemplate:
    code: str
    name: str
    city_code: str
    city: str
    area: str
    stars: int
    free_cancel_days: int  # refundable rate is free to cancel until this many days before check-in
    rooms: list[RoomTemplate] = field(default_factory=list)
    notes: str = ""


HOTELS: list[HotelTemplate] = [
    HotelTemplate(
        "1000101", "Sea Breeze Resort Candolim", "GOA-IN", "Goa", "Candolim", 4, 7,
        [
            RoomTemplate("DLX", "Deluxe Room, Garden View", 6200, 18),
            RoomTemplate("PRM", "Premium Room, Pool View", 7800, 10),
            RoomTemplate("STE", "Junior Suite", 12500, 3),
        ],
        "Conference hall for 60, 400 m to the beach",
    ),
    HotelTemplate(
        "1000102", "Palm Grove Beach Hotel", "GOA-IN", "Goa", "Calangute", 4, 5,
        [
            RoomTemplate("SUP", "Superior Room", 5400, 20),
            RoomTemplate("DSV", "Deluxe Room, Sea View", 7100, 8),
        ],
        "Beachfront, no conference hall",
    ),
    HotelTemplate(
        "1000103", "Coral Bay Business Hotel", "GOA-IN", "Goa", "Panaji", 4, 3,
        [
            RoomTemplate("EXE", "Executive Room", 5900, 24),
            RoomTemplate("CLB", "Club Room", 8200, 6),
        ],
        "Two meeting rooms, 25 min to the beach",
    ),
    HotelTemplate(
        "1000104", "Laguna Luxe Resort", "GOA-IN", "Goa", "Cavelossim", 5, 14,
        [RoomTemplate("DLX", "Deluxe Room, Lagoon View", 11500, 12)],
        "Ballroom for 120, 50 min from the airport",
    ),
    HotelTemplate(
        "2000201", "Lake Pichola Haveli", "UDR-IN", "Udaipur", "Lal Ghat", 4, 10,
        [
            RoomTemplate("HER", "Heritage Room", 8900, 10),
            RoomTemplate("LKV", "Lake View Room", 12800, 6),
        ],
        "Rooftop for 80 guests",
    ),
    HotelTemplate(
        "2000202", "Aravalli Palace Resort", "UDR-IN", "Udaipur", "Fateh Sagar", 5, 21,
        [
            RoomTemplate("PAL", "Palace Room", 14500, 14),
            RoomTemplate("RYL", "Royal Suite", 26000, 4),
        ],
        "Lawns for 300, wedding team on site",
    ),
    HotelTemplate(
        "2000203", "Fateh Garden Hotel", "UDR-IN", "Udaipur", "Fateh Sagar", 4, 7,
        [RoomTemplate("DLX", "Deluxe Room", 6800, 16)],
        "Five minutes from Aravalli Palace",
    ),
]


@dataclass(frozen=True)
class TransferTemplate:
    code: str
    city_code: str
    vehicle: str
    seats: int
    price: int  # INR per vehicle, one way, airport to hotel zone


TRANSFERS: list[TransferTemplate] = [
    TransferTemplate("GOI-SED", "GOA-IN", "Sedan", 3, 1800),
    TransferTemplate("GOI-TT12", "GOA-IN", "Tempo Traveller, 12 seats", 12, 4500),
    TransferTemplate("GOI-COACH35", "GOA-IN", "Coach, 35 seats", 35, 9500),
    TransferTemplate("UDR-SED", "UDR-IN", "Sedan", 3, 1500),
    TransferTemplate("UDR-TT12", "UDR-IN", "Tempo Traveller, 12 seats", 12, 3800),
    TransferTemplate("UDR-COACH35", "UDR-IN", "Coach, 35 seats", 35, 8200),
]


def _jitter(key: str, spread: float) -> float:
    """A stable multiplier in [1 - spread, 1 + spread] for a given key."""
    h = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)
    return 1 - spread + (h / 0xFFFFFFFF) * 2 * spread


def flight_fare(t: FlightTemplate, day: date) -> int:
    """Adult base fare for a flight on a day. Fares rise as the date gets busier (weekends)."""
    weekend = 1.12 if day.weekday() >= 4 else 1.0
    return int(round(t.base_fare * weekend * _jitter(f"{t.airline}{t.number}{day}", 0.08), -1))


def flights_for(origin: str, destination: str, day: date) -> list[tuple[FlightTemplate, datetime, datetime, int]]:
    out = []
    for t in TIMETABLE:
        if t.origin == origin and t.destination == destination:
            dep = datetime.combine(day, t.dep)
            arr = dep + timedelta(minutes=t.minutes)
            out.append((t, dep, arr, flight_fare(t, day)))
    return out


def hotel_rate(h: HotelTemplate, r: RoomTemplate, night: date) -> int:
    weekend = 1.15 if night.weekday() in (4, 5) else 1.0
    return int(round(r.nightly * weekend * _jitter(f"{h.code}{r.code}{night}", 0.05), -1))


def hotels_in(city_code: str) -> list[HotelTemplate]:
    return [h for h in HOTELS if h.city_code == city_code]


def hotel_by_code(code: str) -> HotelTemplate | None:
    return next((h for h in HOTELS if h.code == code), None)


def transfers_in(city_code: str) -> list[TransferTemplate]:
    return [t for t in TRANSFERS if t.city_code == city_code]


def city_code_for_airport(code: str) -> str | None:
    return {"GOI": "GOA-IN", "UDR": "UDR-IN"}.get(code)
