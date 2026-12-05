"""Real subprocess/stdio client for the official SDK v2, also a smoke-test CLI."""
import asyncio
import json
import sys

import anyio
from mcp import Client, StdioServerParameters

from core import ROOT


def server_parameters():
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server.py")])


async def call_tool_async(name, arguments=None):
    with anyio.fail_after(20):
        async with Client(server_parameters()) as client:
            result = await client.call_tool(name, arguments or {})
            if result.is_error:
                raise ValueError("MCP tool failed: " + "; ".join(getattr(c, "text", "") for c in result.content))
            if not isinstance(result.structured_content, dict):
                raise ValueError("MCP server returned no structured object")
            return result.structured_content, {"transport": "stdio", "tool": name,
                                               "protocol_version": client.protocol_version,
                                               "server": client.server_info.name if client.server_info else None}


def call_tool(name, arguments=None):
    try:
        return asyncio.run(call_tool_async(name, arguments))
    except Exception as exc:
        raise OSError("MCP 連線或工具執行失敗。請確認已安裝 requirements.txt，並執行 mcp_client.py 檢查。") from exc


async def diagnose():
    with anyio.fail_after(20):
        async with Client(server_parameters()) as client:
            status = await client.call_tool("get_server_status", {})
            inventory = await client.call_tool("get_inventory", {"product_ids": ["P001"]})
            if status.is_error or inventory.is_error:
                raise RuntimeError("MCP smoke test failed")
            print(json.dumps({"status": status.structured_content,
                              "protocol_version": client.protocol_version,
                              "transport": "stdio", "tools": [t.name for t in (await client.list_tools()).tools],
                              "inventory": inventory.structured_content}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(diagnose())
