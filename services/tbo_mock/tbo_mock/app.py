"""Mock TBO server. Run: uvicorn tbo_mock.app:app --port 8001"""

from __future__ import annotations

from fastapi import FastAPI

from . import air, experience, hotel, sim, transfer

app = FastAPI(
    title="Mock TBO",
    version="0.1.0",
    description="TBO-shaped Air, Hotel and Transfer APIs on fictional inventory, with /sim demo controls.",
)
app.include_router(air.router, tags=["air"])
app.include_router(hotel.router, tags=["hotel"])
app.include_router(transfer.router, tags=["transfer"])
app.include_router(experience.router, tags=["experience"])
app.include_router(sim.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
