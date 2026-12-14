"""Tests for the MCP server's one edit to the mounted tools: the Markdown note.

The OpenAPI document below is HAND-WRITTEN, not a capture of the backend's
spec: two GET routes and one POST, just enough to show which tools gain the
note. Whether the schema names in `_PROSE_SCHEMAS` match the live spec is not
something this file can show.
"""

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

from yertle.mcp.server import MARKDOWN_NOTE, build_server


def _operation(operation_id: str, schema: str) -> dict[str, Any]:
    return {
        "operationId": operation_id,
        "description": f"About {operation_id}.",
        "responses": {
            "200": {
                "description": "OK",
                "content": {
                    "application/json": {"schema": {"$ref": f"#/components/schemas/{schema}"}}
                },
            }
        },
    }


def _object(**properties: str) -> dict[str, Any]:
    return {"type": "object", "properties": {k: {"type": v} for k, v in properties.items()}}


HAND_WRITTEN_SPEC: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {"title": "hand-written", "version": "0"},
    "paths": {
        "/orgs/{org_id}": {
            "get": _operation("get_org", "OrganizationResponse"),
            "post": _operation("update_org", "OrganizationResponse"),
        },
        "/health": {"get": _operation("health", "HealthCheckResponse")},
    },
    "components": {
        "schemas": {
            "OrganizationResponse": _object(name="string", description="string"),
            "HealthCheckResponse": _object(message="string"),
        }
    },
}


def _descriptions() -> dict[str, str]:
    response = MagicMock()
    response.json.return_value = HAND_WRITTEN_SPEC
    with (
        patch("yertle.mcp.server.resolve_credentials", return_value=("token", "http://localhost")),
        patch("yertle.mcp.server.httpx.get", return_value=response),
    ):
        server = build_server()
    return {tool.name: tool.description or "" for tool in asyncio.run(server.list_tools())}


def test_a_tool_that_returns_prose_says_it_is_markdown() -> None:
    assert _descriptions()["get_org"] == f"About get_org.\n\n{MARKDOWN_NOTE}"


def test_other_tools_are_left_alone() -> None:
    """`message` on a health check is a status line, not a commit message."""
    descriptions = _descriptions()
    assert MARKDOWN_NOTE not in descriptions["health"]
    assert set(descriptions) == {"get_org", "health"}, "the server must stay read-only"
