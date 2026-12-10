"""The copilot's regression suite: fifteen conversations across both hero trips.

Each conversation is a list of turns. A string is something the agent types to the copilot. A dict is something
that happens outside the chat between turns, the same way it happens in the demo:

    {"do": "approve_and_execute"}   the agent approves the open booking in our UI and it executes
    {"do": "cancel_flight", "airline": "6E", "number": "2134", "date": "2027-01-14"}
                                    the airline cancels a flight (the mock's /sim/cancel-flight)

`python -m grouppilot.copilot.recorder suite record` records every conversation live (needs ANTHROPIC_API_KEY)
into tests/copilot/recordings/<name>.json; `suite synthesize` writes them from the scripted copilot instead, and
`suite grade` replays and grades them. Wording varies on purpose so a live run sees more than one phrasing; the
scripted copilot reads them all the same way.
"""

from __future__ import annotations

from typing import Any

ZENITH = "trp_zenith_goa"
UDAIPUR = "trp_udaipur_wedding"

EXECUTE = {"do": "approve_and_execute"}
CANCEL_ZENITH_DEL = {"do": "cancel_flight", "airline": "6E", "number": "2134", "date": "2027-01-14"}

CONVERSATIONS: list[dict[str, Any]] = [
    # ------------------------------------------------------------ Zenith Goa offsite
    {"name": "zenith_goa", "trip_id": ZENITH, "turns": [
        "Plan this from the brief",
        "Move the Delhi group to the Air India flight",
        "Add a single-room top-up for Priya",
        "Book it"]},
    {"name": "zenith_plan_and_book", "trip_id": ZENITH, "turns": [
        "Put together flights, hotel and transfers for the Zenith offsite, within the brief",
        "Looks good, go ahead"]},
    {"name": "zenith_move_bengaluru", "trip_id": ZENITH, "turns": [
        "Draft the trip and a quote from the brief",
        "Move the Bengaluru team to the Air India flight",
        "Propose the booking"]},
    {"name": "zenith_single_room_then_move", "trip_id": ZENITH, "turns": [
        "Plan the Goa offsite",
        "Add a single room for Rohan, he'll pay the difference",
        "Now move the Mumbai group onto the Air India flight"]},
    {"name": "zenith_two_moves", "trip_id": ZENITH, "turns": [
        "Plan this from the brief",
        "Move the Delhi people to the Air India flight",
        "Move the Bengaluru travellers to the Air India flight",
        "Confirm and book"]},
    {"name": "zenith_disruption", "trip_id": ZENITH, "turns": [
        "Plan this from the brief", "Book it", EXECUTE, CANCEL_ZENITH_DEL,
        "The 05:50 Delhi flight is cancelled"]},
    {"name": "zenith_disruption_by_number", "trip_id": ZENITH, "turns": [
        "Plan this from the brief", "Book it", EXECUTE, CANCEL_ZENITH_DEL,
        "6E 2134 has been cancelled by IndiGo, what now?"]},
    {"name": "zenith_no_disruption", "trip_id": ZENITH, "turns": [
        "Plan this from the brief", "Book it", EXECUTE,
        "Is any flight on this trip cancelled?"]},
    # ------------------------------------------------------------ Udaipur wedding
    {"name": "udaipur_wedding", "trip_id": UDAIPUR, "turns": [
        "Plan this from the brief",
        "Move the Mumbai group to the Air India flight",
        "Book it"]},
    {"name": "udaipur_plan_and_book", "trip_id": UDAIPUR, "turns": [
        "Plan the Sharma-Mehta wedding travel: flights from both cities, the hotel with the hall, and transfers",
        "Go ahead and book"]},
    {"name": "udaipur_move_delhi", "trip_id": UDAIPUR, "turns": [
        "Plan this from the brief",
        "Move the Delhi guests to the Air India flight"]},
    {"name": "udaipur_single_room", "trip_id": UDAIPUR, "turns": [
        "Plan this from the brief",
        "Add a single-room top-up for Dinesh",
        "Book it"]},
    {"name": "udaipur_two_moves_and_room", "trip_id": UDAIPUR, "turns": [
        "Draft an itinerary and quote for the wedding",
        "Move the Delhi group to the Air India flight",
        "Move the Mumbai group to the Air India flight",
        "Add a single room for Sunita"]},
    {"name": "udaipur_disruption", "trip_id": UDAIPUR, "turns": [
        "Plan this from the brief", "Book it", EXECUTE,
        {"do": "cancel_flight", "airline": "6E", "number": "2471", "date": "2027-02-12"},
        "The flight from Delhi got cancelled"]},
    {"name": "udaipur_no_disruption", "trip_id": UDAIPUR, "turns": [
        "Plan this from the brief", "Book it", EXECUTE,
        "Has the airline cancelled any of our flights?"]},
]


def by_name(names: list[str] | None = None) -> list[dict[str, Any]]:
    if not names:
        return CONVERSATIONS
    known = {c["name"]: c for c in CONVERSATIONS}
    missing = [n for n in names if n not in known]
    if missing:
        raise SystemExit(f"No conversation named {', '.join(missing)}. Known: {', '.join(known)}")
    return [known[n] for n in names]
