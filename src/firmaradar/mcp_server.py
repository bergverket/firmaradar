"""A minimal Model Context Protocol (MCP) server over stdio, with no dependencies.

Lets AI assistants and agents that speak MCP look up Norwegian companies, their accounts and
their websites. Start it with `firmaradar-mcp`.
"""
from __future__ import annotations

import json
import sys
import traceback

from . import __version__, brreg, website

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "lookup_company",
        "description": "Look up a Norwegian company in Enhetsregisteret (Brønnøysund) by its 9-digit "
                       "organisation number. Returns name, form, industry, address, employees, website.",
        "inputSchema": {"type": "object", "properties": {"orgnr": {"type": "string"}}, "required": ["orgnr"]},
    },
    {
        "name": "search_companies",
        "description": "Search Norwegian companies in Enhetsregisteret, newest registrations first. "
                       "Filter by name, municipality numbers (e.g. 0301 Oslo), NACE industry prefixes "
                       "(e.g. 47 retail) and registration date.",
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string"},
            "municipalities": {"type": "array", "items": {"type": "string"}},
            "industries": {"type": "array", "items": {"type": "string"}},
            "org_forms": {"type": "array", "items": {"type": "string"}},
            "registered_from": {"type": "string", "description": "YYYY-MM-DD"},
            "limit": {"type": "integer", "default": 20, "maximum": 200},
        }},
    },
    {
        "name": "get_accounts",
        "description": "Latest annual accounts (revenue, operating result, net result, equity) from "
                       "Regnskapsregisteret. Only companies that file accounts (AS, ASA, ...) have them.",
        "inputSchema": {"type": "object", "properties": {"orgnr": {"type": "string"}}, "required": ["orgnr"]},
    },
    {
        "name": "audit_website",
        "description": "Fetch a website's front page and report: up/down/parked, platform (Shopify, Wix, "
                       "WordPress ...), https, mobile viewport, online shop, copyright year, social links "
                       "and generic contact info.",
        "inputSchema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
    },
]


def call_tool(name: str, args: dict):
    if name == "lookup_company":
        c = brreg.get_company(args["orgnr"])
        return c.to_dict() if c else {"error": "not found"}
    if name == "search_companies":
        cs = brreg.search_companies(
            name=args.get("name", ""), municipalities=args.get("municipalities") or (),
            industries=args.get("industries") or (), org_forms=args.get("org_forms") or (),
            registered_from=args.get("registered_from", ""), limit=min(int(args.get("limit", 20)), 200))
        return [c.to_dict() for c in cs]
    if name == "get_accounts":
        acc = brreg.get_accounts(args["orgnr"])
        return acc.to_dict() if acc else {"error": "no accounts found"}
    if name == "audit_website":
        return website.audit(args["url"]).to_dict()
    raise KeyError(name)


def handle(msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # notification, e.g. notifications/initialized
        return None
    if method == "initialize":
        result = {"protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL_VERSION),
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "firmaradar", "version": __version__}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = msg.get("params", {})
        try:
            data = call_tool(params.get("name", ""), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}]}
        except KeyError as ex:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool or argument: {ex}"}}
        except Exception as ex:  # report tool failures to the model instead of crashing
            result = {"isError": True, "content": [{"type": "text", "text": f"{type(ex).__name__}: {ex}"}]}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            reply = handle(json.loads(line))
        except Exception:
            traceback.print_exc(file=sys.stderr)
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
