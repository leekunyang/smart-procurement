"""Real subprocess/stdio client for the official SDK v2, also a smoke-test CLI.

Errors are split so the UI can explain them: MCPConnectionError means the server could not be
reached or timed out; MCPToolError means the server answered and rejected the request.
"""
import asyncio
import concurrent.futures
import json
import sys
import threading
from time import perf_counter

import anyio
from mcp import Client, StdioServerParameters

from core import ROOT


class MCPConnectionError(OSError):
    code = "connection_error"


class MCPToolError(ValueError):
    code = "tool_error"


def server_parameters():
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server.py")])


def _result(name, result, client, started):
    if result.is_error:
        raise MCPToolError("; ".join(getattr(c, "text", "") for c in result.content) or f"{name} failed")
    if not isinstance(result.structured_content, dict):
        raise MCPToolError("MCP server returned no structured object")
    return result.structured_content, {"transport": "stdio", "tool": name,
                                       "protocol_version": client.protocol_version,
                                       "server": client.server_info.name if client.server_info else None,
                                       "latency_seconds": round(perf_counter() - started, 3)}


async def call_tool_async(name, arguments=None):
    with anyio.fail_after(20):
        async with Client(server_parameters()) as client:
            started = perf_counter()
            result = await client.call_tool(name, arguments or {})
            return _result(name, result, client, started)


def call_tool(name, arguments=None):
    try:
        return asyncio.run(call_tool_async(name, arguments))
    except MCPToolError:
        raise
    except Exception as exc:
        raise MCPConnectionError("MCP 連線或工具執行失敗。請確認已安裝 requirements.txt，並執行 mcp_client.py 檢查。") from exc


class MCPSession:
    """One MCP server subprocess reused for several tool calls (one System 2 request).

    The asyncio loop runs in a helper thread so synchronous code (Streamlit, LLM calls) can
    call tools between model calls without restarting the server each time.
    """

    def __init__(self, timeout=30):
        self.timeout = timeout
        self.traces = []
        self._loop = self._thread = self._runner = self._closing = self._client = None

    def __enter__(self):
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-session", daemon=True)
        self._thread.start()
        ready = concurrent.futures.Future()
        self._runner = asyncio.run_coroutine_threadsafe(self._run(ready), self._loop)
        try:
            ready.result(timeout=self.timeout)
        except Exception as exc:
            self._stop()
            raise MCPConnectionError("MCP Server 無法啟動或連線逾時。請執行 mcp_client.py 檢查。") from exc
        return self

    async def _run(self, ready):
        self._closing = asyncio.Event()
        try:
            async with Client(server_parameters()) as client:
                self._client = client
                ready.set_result(True)
                await self._closing.wait()
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
            raise

    async def _call(self, name, arguments):
        started = perf_counter()
        result = await self._client.call_tool(name, arguments or {})
        return result, started

    def call(self, name, arguments=None):
        future = asyncio.run_coroutine_threadsafe(self._call(name, arguments), self._loop)
        try:
            result, started = future.result(timeout=self.timeout)
        except Exception as exc:
            raise MCPConnectionError(f"MCP 工具 {name} 連線中斷或逾時。") from exc
        data, trace = _result(name, result, self._client, started)
        self.traces.append(trace)
        return data, trace

    def __exit__(self, *exc_info):
        self._stop()
        return False

    def _stop(self):
        if self._loop is None:
            return
        if self._closing is not None:
            self._loop.call_soon_threadsafe(self._closing.set)
        if self._runner is not None:
            try:
                self._runner.result(timeout=10)
            except Exception:
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
        self._loop.close()
        self._loop = None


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
