"""Read-only MCP server for the Yertle API.

Spike: mounts every GET endpoint from the backend's live OpenAPI spec as
an MCP tool via `FastMCP.from_openapi(...)`. Authenticates by forwarding
the user's Personal Access Token (`YERTLE_TOKEN`) as a Bearer header.

No hand-written tools, no response transforms, no push wrapper — those
are the next layer once this spike validates the auto-mount path. The one
edit to what the spec provides is `MARKDOWN_NOTE`, appended to the
description of each tool that returns prose.
"""

from __future__ import annotations

import sys

import httpx
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import MCPType, OpenAPITool, RouteMap
from fastmcp.utilities.openapi import HTTPRoute

from yertle.shared.auth import AuthError, resolve_credentials

# Kept to one sentence: a tool description is read by the model on every call.
MARKDOWN_NOTE = (
    "Descriptions and commit message bodies are Markdown (CommonMark plus "
    "~~strikethrough~~; a single newline is a line break; no raw HTML or images)."
)

# The response schemas that carry a prose field: an org, node or pull request
# description, or a commit message. Named here, not found by walking each
# schema for a `description` property, because every schema also has a
# `description` annotation and `message` is as often a status line.
_PROSE_SCHEMAS = frozenset(
    {
        "BranchResponse",
        "CommitDetailsResponse",
        "CommitResponse",
        "NodeFields",
        "NodeResponse",
        "OrganizationResponse",
        "PublicOrganizationResponse",
        "PullRequestResponse",
    }
)


def _note_markdown(route: HTTPRoute, component: object) -> None:
    """Tell the model a tool's prose is Markdown, so it reads and quotes it as such."""
    if isinstance(component, OpenAPITool) and _PROSE_SCHEMAS.intersection(route.response_schemas):
        component.description = f"{component.description or ''}\n\n{MARKDOWN_NOTE}".strip()


def build_server() -> FastMCP:
    """Construct the FastMCP server from the live backend OpenAPI spec.

    Filters to GET-only operations so the mounted surface is read-only by
    construction — any mutating endpoint is excluded before it can be
    called. The hand-written `push_node_state` merge wrapper from the
    old yertle-mcp will return as an explicit tool in a follow-up.
    """
    token, api_url = resolve_credentials()

    spec = httpx.get(f"{api_url}/openapi.json", timeout=10).json()

    client = httpx.AsyncClient(
        base_url=api_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )

    return FastMCP.from_openapi(
        openapi_spec=spec,
        client=client,
        name="yertle",
        mcp_component_fn=_note_markdown,
        route_maps=[
            RouteMap(methods=["GET"], mcp_type=MCPType.TOOL),
            RouteMap(pattern=r".*", mcp_type=MCPType.EXCLUDE),
        ],
    )


def main() -> None:
    """Console-script entry point. Runs the server on stdio.

    Catches `AuthError` so the console-script case still exits with a clean
    user-facing message (matching the previous `sys.exit(...)` behavior),
    not a stack trace.
    """
    try:
        server = build_server()
    except AuthError as e:
        sys.exit(f"yertle-mcp: {e}")
    server.run()  # transport="stdio" by default


if __name__ == "__main__":
    main()
