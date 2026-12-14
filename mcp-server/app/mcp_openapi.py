"""OpenAPI description and REST adapter for the MCP tools.

MCP has no native OpenAPI document: tools are described by a name, a description,
and a JSON Schema for their arguments. This module turns the live FastMCP tool
registry into an OpenAPI 3.1 document so the server can expose a familiar
``/openapi.json`` and Swagger UI, and provides the small result-conversion helper
used by the REST wrapper endpoints.
"""

from __future__ import annotations

import json
from typing import Any

API_VERSION = "1.0.0"
TOOL_TAG = "MCP tools"
SERVICE_TAG = "Service"


def _copy_json(value: Any) -> Any:
    """Return a detached JSON-compatible copy of a schema or payload."""
    return json.loads(json.dumps(value))


def _rewrite_refs(value: Any, mapping: dict[str, str]) -> Any:
    """Rewrite local ``#/$defs/...`` references to document-level component refs."""
    if isinstance(value, dict):
        rewritten: dict[str, Any] = {}
        for key, item in value.items():
            if key == "$ref" and isinstance(item, str):
                rewritten[key] = mapping.get(item, item)
            else:
                rewritten[key] = _rewrite_refs(item, mapping)
        return rewritten
    if isinstance(value, list):
        return [_rewrite_refs(item, mapping) for item in value]
    return value


def _input_schema(tool, components: dict[str, Any]) -> dict[str, Any]:
    schema = _copy_json(tool.inputSchema or {"type": "object", "properties": {}})
    if not isinstance(schema, dict):
        schema = {"type": "object", "properties": {}}

    # OpenAPI resolves ``$ref`` from the document root, so any schema-local
    # definitions are moved into ``components.schemas`` with tool-scoped names.
    definitions = schema.pop("$defs", None) or {}
    if isinstance(definitions, dict) and definitions:
        mapping = {
            f"#/$defs/{name}": f"#/components/schemas/{tool.name}.{name}"
            for name in definitions
        }
        for name, definition in definitions.items():
            components[f"{tool.name}.{name}"] = _rewrite_refs(definition, mapping)
        schema = _rewrite_refs(schema, mapping)

    schema.setdefault("type", "object")
    schema.setdefault("properties", {})
    return schema


def _tool_operation(tool, schema: dict[str, Any]) -> dict[str, Any]:
    description = (tool.description or "").strip()
    wrapper_note = (
        f"REST wrapper for the `{tool.name}` MCP tool. The canonical interface is "
        "MCP Streamable HTTP at `POST /mcp` using JSON-RPC (`tools/list` and "
        "`tools/call`). This endpoint runs the same tool with the same arguments."
    )
    output_schema = _copy_json(tool.outputSchema or {"type": "object", "additionalProperties": True})
    return {
        "tags": [TOOL_TAG],
        "summary": tool.title or tool.name,
        "description": "\n\n".join(part for part in (description, wrapper_note) if part),
        "operationId": f"mcp_tool_{tool.name}",
        "requestBody": {
            "required": bool(schema.get("required")),
            "content": {"application/json": {"schema": schema}},
        },
        "responses": {
            "200": {
                "description": f"Result returned by the `{tool.name}` tool.",
                "content": {"application/json": {"schema": output_schema}},
            },
            "400": {"$ref": "#/components/responses/ToolError"},
            "401": {"$ref": "#/components/responses/Unauthorized"},
            "404": {"$ref": "#/components/responses/ToolNotFound"},
        },
        "x-mcp-tool": tool.name,
    }


def _error_response(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/Error"}}
        },
    }


async def build_openapi_schema(mcp, server_url: str | None = None) -> dict[str, Any]:
    """Build an OpenAPI 3.1 document from the MCP server's registered tools."""
    tools = await mcp.list_tools()
    components: dict[str, Any] = {}
    paths: dict[str, Any] = {
        "/health": {
            "get": {
                "tags": [SERVICE_TAG],
                "summary": "Check MCP API readiness",
                "description": "Reports MCP server readiness and local Ollama availability.",
                "operationId": "health",
                "security": [],
                "responses": {
                    "200": {
                        "description": "MCP server and Ollama status.",
                        "content": {
                            "application/json": {
                                "schema": {"type": "object", "additionalProperties": True}
                            }
                        },
                    }
                },
            }
        },
        "/mcp/auth-check": {
            "get": {
                "tags": [SERVICE_TAG],
                "summary": "Check an MCP API key",
                "description": (
                    "Returns success when the `Authorization: Bearer` key is valid, "
                    "active, unrevoked, and assigned to an active API user."
                ),
                "operationId": "auth_check",
                "responses": {
                    "200": {
                        "description": "The API key is accepted.",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"authenticated": {"type": "boolean"}},
                                    "required": ["authenticated"],
                                }
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                },
            }
        },
        "/mcp/whoami": {
            "get": {
                "tags": [SERVICE_TAG],
                "summary": "Inspect the authenticated MCP API key",
                "description": (
                    "Returns non-secret metadata for the caller's Bearer key including scope, "
                    "owner, rate limit, CIDR allowlist, and expiration."
                ),
                "operationId": "whoami",
                "responses": {
                    "200": {
                        "description": "Metadata for the authenticated MCP API key.",
                        "content": {
                            "application/json": {
                                "schema": {"type": "object", "additionalProperties": True}
                            }
                        },
                    },
                    "401": {"$ref": "#/components/responses/Unauthorized"},
                    "403": {"description": "Client IP address is not permitted for this key."},
                },
            }
        },
    }

    for tool in tools:
        schema = _input_schema(tool, components)
        paths[f"/mcp/tools/{tool.name}"] = {"post": _tool_operation(tool, schema)}

    components["Error"] = {
        "type": "object",
        "properties": {"detail": {"type": "string"}},
        "required": ["detail"],
    }

    schema: dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {
            "title": f"{mcp.name} MCP API",
            "version": API_VERSION,
            "description": (
                "OpenAPI description of the Timetable Analyzer MCP tools. The canonical "
                "interface is MCP Streamable HTTP at `POST /mcp` with an "
                "`Authorization: Bearer <api-key>` header and JSON-RPC methods "
                "`tools/list` and `tools/call`. The `POST /mcp/tools/{tool}` operations "
                "below are REST wrappers that execute the same tools, which makes this "
                "document usable with Postman, Insomnia, and other OpenAPI clients. "
                "See `/mcp/docs` for the MCP connection guide."
            ),
        },
        "tags": [
            {
                "name": TOOL_TAG,
                "description": "REST wrappers that execute the corresponding MCP tool.",
            },
            {
                "name": SERVICE_TAG,
                "description": "Service readiness endpoints.",
            },
        ],
        "security": [{"bearerAuth": []}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": (
                        "MCP API key from the admin dashboard, sent as "
                        "`Authorization: Bearer <api-key>`."
                    ),
                }
            },
            "schemas": components,
            "responses": {
                "ToolError": _error_response("The tool rejected the request or arguments."),
                "Unauthorized": _error_response("Missing, invalid, or revoked API key."),
                "ToolNotFound": _error_response("No MCP tool has that name."),
            },
        },
        "x-mcp": {
            "endpoint": "/mcp",
            "transport": "streamable-http",
            "docs": "/mcp/docs",
            "toolCount": len(tools),
        },
    }
    if server_url:
        schema["servers"] = [{"url": server_url, "description": "This server"}]
    return schema


def tool_result_payload(result: Any) -> Any:
    """Convert an MCP tool result into a JSON-serializable REST response body."""
    if isinstance(result, dict):
        return result
    if isinstance(result, (list, tuple)):
        text_chunks: list[str] = []
        other_blocks: list[Any] = []
        for block in result:
            if getattr(block, "type", None) == "text":
                text_chunks.append(getattr(block, "text", ""))
            elif hasattr(block, "model_dump"):
                other_blocks.append(block.model_dump(mode="json", exclude_none=True, by_alias=True))
            else:
                other_blocks.append(block)

        if not other_blocks and len(text_chunks) == 1:
            try:
                return json.loads(text_chunks[0])
            except (TypeError, ValueError):
                return {"text": text_chunks[0]}

        payload: dict[str, Any] = {"content": other_blocks}
        if text_chunks:
            payload["text"] = "\n".join(text_chunks)
        return payload
    return {"result": result}
