"""Per-action Unraid tools (fork feature, selected with UNRAID_MCP_TOOL_MODE=split).

Alternative registration to the single consolidated `unraid` tool
(`register_unraid_tool` in `unraid.py`). Exposes each action as its own MCP tool
(`unraid_system`, `unraid_docker`, `unraid_array`, ...) so a client can call
`unraid_docker(subaction="list")` instead of `unraid(action="docker", subaction="list")`.

Nothing here is hand-maintained per action. Each tool is generated from the
upstream structures that already drive the consolidated tool:

* ``_ACTION_DISPATCH``: the adapter for each action. The parameters a tool exposes
  are exactly the ``inp.<field>`` attributes its adapter reads.
* ``UnraidInput``: field types, defaults and descriptions for those parameters.
* ``_OPERATION_REGISTRY``: the valid subactions, used for validation and the docstring.

So when upstream adds an action, a subaction or a parameter, the split tools pick
it up on the next merge without edits here. Only one of `register_unraid_tool` /
`register_unraid_action_tools` should be active at a time (selected in `server.py`).
"""

import inspect
from collections.abc import Callable
from typing import Any

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError

from ..core.utils import validate_subaction
from ._health import _handle_health
from .unraid import _ACTION_DISPATCH, _HELP_TEXT, _OPERATION_REGISTRY, UnraidInput


# One-line summaries for the tool descriptions. Actions missing here still get a
# tool, with a generic summary.
_SUMMARIES: dict[str, str] = {
    "system": "Server info, metrics, network, UPS",
    "health": "Health checks, connection test, diagnostics, setup",
    "array": "Parity checks, array start/stop, disk add/remove/mount",
    "disk": "Shares, physical disks, log files, flash backup",
    "docker": "Container lifecycle, updates, organizer, networks",
    "vm": "Virtual machine lifecycle",
    "notification": "Notification list, create, archive, delete",
    "key": "API keys, roles and permissions",
    "plugin": "Plugin list, add, remove, install",
    "rclone": "Rclone remotes",
    "setting": "System settings, UPS, SSH, temperature, time, identity",
    "connect": "Unraid Connect and remote access",
    "onboarding": "Onboarding and internal boot",
    "customization": "Theme, locale, SSO and setup state",
    "oidc": "OIDC providers and sessions",
    "user": "Current authenticated user",
    "live": "Real-time WebSocket subscription snapshots",
    "subscriptions": "WebSocket subscription diagnostics",
}

_ActionImpl = Callable[..., Any]


def _action_fields(action: str) -> list[str]:
    """UnraidInput fields the action's dispatch adapter reads, in model order."""
    names = set(getattr(_ACTION_DISPATCH[action], "__code__").co_names)  # noqa: B009
    return [f for f in UnraidInput.model_fields if f in names and f not in ("action", "subaction")]


def _build_signature(action: str, fields: list[str]) -> inspect.Signature:
    subs = _OPERATION_REGISTRY[action]
    sub_default = next(iter(subs)) if len(subs) == 1 else inspect.Parameter.empty
    params = [
        inspect.Parameter(
            "subaction",
            inspect.Parameter.KEYWORD_ONLY,
            annotation=str,
            default=sub_default,
        )
    ]
    for name in fields:
        info = UnraidInput.model_fields[name]
        params.append(
            inspect.Parameter(
                name,
                inspect.Parameter.KEYWORD_ONLY,
                annotation=info.annotation,
                default=info.get_default(call_default_factory=True),
            )
        )
    params.append(
        inspect.Parameter(
            "ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context | None, default=None
        )
    )
    return inspect.Signature(params, return_annotation=dict[str, Any] | str)


def _build_doc(action: str) -> str:
    subs = sorted(_OPERATION_REGISTRY[action])
    summary = _SUMMARIES.get(action, f"Unraid {action} operations")
    return (
        f"{summary} ({len(subs)} subactions).\n\n"
        f"Subactions: {', '.join(subs)}.\n"
        "Destructive subactions need confirm=True. Call unraid_help for the full reference."
    )


def _make_tool(
    action: str,
    error_stats_provider: Callable[[], dict[str, Any]] | None,
) -> _ActionImpl:
    fields = _action_fields(action)
    allowed = set(_OPERATION_REGISTRY[action])
    dispatch = _ACTION_DISPATCH[action]

    async def tool(**kwargs: Any) -> dict[str, Any] | str:
        ctx = kwargs.pop("ctx", None)
        subaction = kwargs.pop("subaction")
        validate_subaction(subaction, allowed, action)
        if action == "health":
            return await _handle_health(subaction, ctx, error_stats_provider=error_stats_provider)
        inp = UnraidInput(action=action, subaction=subaction, **kwargs)
        return await dispatch(inp, ctx)

    sig = _build_signature(action, fields)
    tool.__name__ = f"unraid_{action}"
    tool.__qualname__ = tool.__name__
    tool.__doc__ = _build_doc(action)
    setattr(tool, "__signature__", sig)  # noqa: B010
    tool.__annotations__ = {p.name: p.annotation for p in sig.parameters.values()} | {
        "return": sig.return_annotation
    }
    return tool


def register_unraid_action_tools(
    mcp: FastMCP,
    *,
    error_stats_provider: Callable[[], dict[str, Any]] | None = None,
) -> None:
    """Register one MCP tool per Unraid action, plus `unraid_help`."""
    missing = set(_ACTION_DISPATCH) - set(_OPERATION_REGISTRY)
    if missing:
        raise ToolError(f"Actions without a subaction registry: {sorted(missing)}")

    for action in _ACTION_DISPATCH:
        mcp.tool(_make_tool(action, error_stats_provider), timeout=120)

    @mcp.tool(timeout=120)
    async def unraid_help() -> str:
        """Return the full Markdown action/subaction reference for these tools."""
        return _HELP_TEXT
