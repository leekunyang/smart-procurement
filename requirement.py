"""Structured requirement: the conversation state shared by agents, reviewer and UI."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ACTIONS = ("summary", "inventory", "low_stock", "restock", "quotes")
FIELDS = ("action", "branch_ids", "product_ids", "budget", "deadline_days", "fill_target", "allow_transfers")
# Budget, deadline, top-up and transfer settings only affect restock planning.
CONDITION_FIELDS = ("budget", "deadline_days", "fill_target", "allow_transfers")
DEFAULTS = {"branch_ids": None, "product_ids": None, "budget": None, "deadline_days": 7,
            "fill_target": False, "allow_transfers": True}


class Requirement(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: Literal["summary", "inventory", "low_stock", "restock", "quotes"]
    branch_ids: list[str] | None = None
    product_ids: list[str] | None = None
    budget: float | None = Field(default=None, ge=0, le=1000000)
    deadline_days: int = Field(default=7, ge=1, le=90)
    fill_target: bool = False
    allow_transfers: bool = True

    @field_validator("branch_ids", "product_ids")
    @classmethod
    def non_empty_ids(cls, value):
        if value is None:
            return None
        if not value:
            raise ValueError("empty ID list; use null for all")
        return list(dict.fromkeys(str(v).strip().upper() for v in value))


def canonical(requirement, data):
    """Requirement dict with IDs in catalog order and a full ID set written as None (all)."""
    req = Requirement.model_validate(requirement).model_dump()
    for field, items in (("branch_ids", data["branches"]), ("product_ids", data["products"])):
        order = [i["id"] for i in items]
        if req[field] is not None:
            known = [i for i in order if i in req[field]]
            unknown = [i for i in req[field] if i not in order]
            req[field] = None if not unknown and len(known) == len(order) else known + unknown
    if req["budget"] is not None and req["budget"] == int(req["budget"]):
        req["budget"] = float(int(req["budget"]))
    return req


def unknown_ids(requirement, data):
    branches = {b["id"] for b in data["branches"]}
    products = {p["id"] for p in data["products"]}
    return ([i for i in requirement.get("branch_ids") or [] if i not in branches]
            + [i for i in requirement.get("product_ids") or [] if i not in products])


def changed_fields(before, after):
    if not before:
        return [f for f in FIELDS if after.get(f) != DEFAULTS.get(f, None) or f == "action"]
    return [f for f in FIELDS if before.get(f) != after.get(f)]


def same_value(field, a, b):
    if field in ("branch_ids", "product_ids"):
        return (a is None and b is None) or (a is not None and b is not None and set(a) == set(b))
    if field == "budget":
        return (a is None and b is None) or (a is not None and b is not None and round(float(a), 2) == round(float(b), 2))
    return a == b
