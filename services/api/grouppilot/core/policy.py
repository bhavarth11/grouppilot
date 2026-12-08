"""Loads policy/policy.yaml. The safe write layer and the quote builder read rules from here, never from
constants in code."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from ..config import get_settings

REPO = Path(__file__).resolve().parents[4]


class Policy(BaseModel):
    raw: dict[str, Any]

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @property
    def token_ttl_minutes(self) -> int:
        return int(self.get("approvals.token_ttl_minutes", 15))

    @property
    def execution_order(self) -> list[str]:
        return list(self.get("execution.order", []))

    @property
    def max_attempts(self) -> int:
        return int(self.get("execution.max_attempts", 3))

    @property
    def max_pax_per_pnr(self) -> int:
        return int(self.get("air.max_pax_per_pnr", 9))

    @property
    def group_desk_rooms(self) -> int:
        return int(self.get("hotel.group_desk_rooms", 9))

    @property
    def infant_fare_estimate_paise(self) -> int:
        return int(self.get("air.infant_fare_estimate_inr", 1750)) * 100

    @property
    def kill_switch(self) -> bool:
        return bool(self.get("kill_switch.enabled", False))


def policy_file() -> Path:
    p = Path(get_settings().policy_path)
    return p if p.is_absolute() else REPO / p


@lru_cache
def get_policy() -> Policy:
    with policy_file().open() as f:
        return Policy(raw=yaml.safe_load(f) or {})


def reload_policy() -> Policy:
    get_policy.cache_clear()
    return get_policy()
