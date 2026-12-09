"""Fork: per-action (split mode) tools generated from the consolidated tool's registries."""

from unittest.mock import AsyncMock

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from unraid_mcp.tools.unraid import _ACTION_DISPATCH, _OPERATION_REGISTRY, UnraidInput
from unraid_mcp.tools.unraid_actions import _action_fields, register_unraid_action_tools


@pytest.fixture
def split_server() -> FastMCP:
    mcp = FastMCP("split-test")
    register_unraid_action_tools(mcp)
    return mcp


async def test_one_tool_per_action_plus_help(split_server: FastMCP) -> None:
    async with Client(split_server) as client:
        names = {t.name for t in await client.list_tools()}
    expected = {f"unraid_{a}" for a in _ACTION_DISPATCH} | {"unraid_help"}
    assert names == expected


@pytest.mark.parametrize("action", sorted(_ACTION_DISPATCH))
async def test_schema_matches_adapter_fields(split_server: FastMCP, action: str) -> None:
    async with Client(split_server) as client:
        tools = {t.name: t for t in await client.list_tools()}
    props = set(tools[f"unraid_{action}"].inputSchema["properties"])
    assert props == {"subaction", *_action_fields(action)}
    assert "ctx" not in props


def test_adapter_fields_are_model_fields() -> None:
    for action in _ACTION_DISPATCH:
        assert set(_action_fields(action)) <= set(UnraidInput.model_fields)


def test_docker_exposes_organizer_and_autostart() -> None:
    fields = set(_action_fields("docker"))
    assert {"container_id", "autostart_entries", "organizer_input", "confirm"} <= fields


async def test_invalid_subaction_rejected(split_server: FastMCP) -> None:
    async with Client(split_server) as client:
        with pytest.raises(ToolError):
            await client.call_tool("unraid_vm", {"subaction": "not_a_subaction"})


async def test_single_subaction_defaults(split_server: FastMCP) -> None:
    assert _OPERATION_REGISTRY["user"] == frozenset({"me"})
    async with Client(split_server) as client:
        tools = {t.name: t for t in await client.list_tools()}
    assert "subaction" not in tools["unraid_user"].inputSchema.get("required", [])


async def test_call_dispatches_to_handler(
    split_server: FastMCP, mock_graphql_request: AsyncMock
) -> None:
    mock_graphql_request.return_value = {"vms": {"domains": []}}
    async with Client(split_server) as client:
        await client.call_tool("unraid_vm", {"subaction": "list"})
    assert mock_graphql_request.await_count >= 1
