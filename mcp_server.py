"""Official MCP Python SDK v2 server. stdout is reserved for MCP messages."""
from importlib.metadata import version
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from core import load_catalog, make_request, reference_plan, audit_response
from chain import load_chain, inventory as chain_inventory, summary as chain_summary, plan_restock, compare_quotes
from review_rules import review_scope
from verify import verify_result

mcp = MCPServer("Stockwise Procurement", instructions="Read inventory and quotes before proposing purchases. All data is simulated; no orders are placed.")


def pinned_chain(expected_data_sha256=None):
    """Load the chain snapshot and refuse to work on a different version than the caller planned with."""
    data = load_chain()
    if expected_data_sha256 and data["data_sha256"] != expected_data_sha256:
        raise ToolError(f"DATA_VERSION_MISMATCH: caller planned with {expected_data_sha256[:12]}, "
                        f"server data is {data['data_sha256'][:12]}. Re-plan with the current snapshot.")
    return data


def check_ids(product_ids):
    known = {p["id"] for p in load_catalog()["products"]}
    unknown = sorted(set(product_ids or []) - known)
    if unknown:
        raise ToolError("Unknown product IDs: " + ", ".join(unknown))


@mcp.tool()
def get_server_status() -> dict[str, Any]:
    """Return the SDK package version and data version for reproducibility."""
    chain = load_chain()
    return {"sdk": "mcp", "sdk_version": version("mcp"), "catalog_version": load_catalog()["version"],
            "chain_version": chain["version"], "branch_count": len(chain["branches"]), "read_only": True}


@mcp.tool()
def get_catalog() -> dict[str, Any]:
    """Get the complete simulated product, inventory, supplier and quote snapshot."""
    return load_catalog()


@mcp.tool()
def get_inventory(product_ids: list[str] | None = None, low_stock_only: bool = False) -> dict[str, Any]:
    """Query stock and restocking needs; omit product_ids to include all products."""
    check_ids(product_ids)
    rows = []
    for p in load_catalog()["products"]:
        if product_ids is not None and p["id"] not in product_ids:
            continue
        need = p["stock"] < p["safety_stock"]
        if not low_stock_only or need:
            rows.append({**p, "required_quantity": p["target_stock"] - p["stock"] if need else 0})
    return {"products": rows}


@mcp.tool()
def get_supplier_quotes(product_id: str) -> dict[str, Any]:
    """Get source quotes including lead days and MOQ; empty quotes means missing data."""
    check_ids([product_id])
    catalog = load_catalog()
    return {"product_id": product_id, "currency": catalog["currency"],
            "quotes": [q for q in catalog["quotes"] if q["product_id"] == product_id],
            "suppliers": catalog["suppliers"]}


@mcp.tool()
def calculate_restock_plan(product_ids: Annotated[list[str], Field(min_length=1)],
                           budget: Annotated[float, Field(ge=0, le=1000000)],
                           deadline_days: Annotated[int, Field(ge=1, le=90)]) -> dict[str, Any]:
    """Calculate minimum full-replenishment cost under MOQ and delivery constraints.

    Returns full_feasible=false when budget or missing quotes prevent full replenishment.
    Reference lines are NOT a budget-feasible partial purchase plan.
    """
    check_ids(product_ids)
    try:
        request = make_request("MCP reference calculation", budget, deadline_days, product_ids)
        return reference_plan(load_catalog(), request)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def validate_purchase_plan(raw_response: str, product_ids: Annotated[list[str], Field(min_length=1)],
                           budget: Annotated[float, Field(ge=0, le=1000000)],
                           deadline_days: Annotated[int, Field(ge=1, le=90)]) -> dict[str, Any]:
    """Check a purchase-plan JSON against source data; does not alter it or place orders.

    Expected JSON: status, summary, items (product_id, supplier_id, quantity, unit_price,
    subtotal, lead_days, reason), total_cost, unmet_needs and warnings.
    """
    check_ids(product_ids)
    try:
        request = make_request("MCP validation", budget, deadline_days, product_ids)
        return audit_response(raw_response, load_catalog(), request)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def list_branches() -> dict[str, Any]:
    """List the ten simulated stationery branches with region and branch ID."""
    return {"branches": load_chain()["branches"], "simulated": True}


@mcp.tool()
def get_chain_catalog() -> dict[str, Any]:
    """Read the complete ten-branch simulated inventory and supplier snapshot."""
    return load_chain()


@mcp.tool()
def get_chain_summary(branch_ids: list[str] | None = None, expected_data_sha256: str | None = None) -> dict[str, Any]:
    """Summarize low/out-of-stock SKUs and transferable surplus per branch."""
    try:
        return chain_summary(branch_ids, data=pinned_chain(expected_data_sha256))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def get_branch_inventory(branch_ids: list[str] | None = None, product_ids: list[str] | None = None,
                         low_stock_only: bool = False, expected_data_sha256: str | None = None) -> dict[str, Any]:
    """Query specific branches/products; None includes all, unknown IDs are rejected."""
    try:
        return chain_inventory(branch_ids, product_ids, low_stock_only, data=pinned_chain(expected_data_sha256))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def plan_chain_restock(branch_ids: list[str] | None = None, product_ids: list[str] | None = None,
                       budget: Annotated[float | None, Field(ge=0, le=1000000)] = None,
                       deadline_days: Annotated[int, Field(ge=1, le=90)] = 7,
                       fill_target: bool = False, allow_transfers: bool = True,
                       expected_data_sha256: str | None = None) -> dict[str, Any]:
    """Recommend chain transfers then purchases under one shared budget.

    Donors retain target stock; each donor's surplus is allocated only once per plan.
    No stock reservation, mutation or order placement. MOQ applies per branch/product.
    """
    try:
        return plan_restock(branch_ids, product_ids, budget, deadline_days, fill_target, allow_transfers,
                            data=pinned_chain(expected_data_sha256))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def compare_supplier_quotes(product_ids: list[str] | None = None,
                            deadline_days: Annotated[int | None, Field(ge=1, le=90)] = None,
                            expected_data_sha256: str | None = None) -> dict[str, Any]:
    """Compare supplier quotes for one or more products; products without quotes are listed, never priced."""
    try:
        return compare_quotes(product_ids, deadline_days, data=pinned_chain(expected_data_sha256))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def check_request_scope(text: str, proposal: dict[str, Any] | None = None, previous: dict[str, Any] | None = None,
                        ui_branch_scope: list[str] | None = None, planner_mode: str = "new",
                        expected_data_sha256: str | None = None) -> dict[str, Any]:
    """System 2 scope review: are the proposal's branches, products and conditions grounded in the words?

    Returns verdict pass, revise (the agent must fix listed issues) or clarify (ask the user), with
    the deterministic grounding, field checks and a suggested requirement. Read-only.
    """
    try:
        data = pinned_chain(expected_data_sha256)
        result = review_scope(text, proposal, previous, ui_branch_scope, data, planner_mode)
        return {**result, "data_sha256": data["data_sha256"]}
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def verify_chain_result(tool: str, arguments: dict[str, Any], result: dict[str, Any],
                        expected_data_sha256: str | None = None) -> dict[str, Any]:
    """System 2 result review: recompute a chain tool result against the pinned snapshot.

    Checks quotes, subtotals, totals, budget, MOQ, lead times, donor surplus, balances and scope.
    Never edits the result.
    """
    try:
        data = pinned_chain(expected_data_sha256)
        return {**verify_result(tool, arguments, result, data), "data_sha256": data["data_sha256"]}
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    mcp.run()
