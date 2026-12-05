"""Painter plugin lifecycle entry points."""

from __future__ import annotations

import logging
from typing import Optional

from dcc_mcp_substance3d_painter._menu import add_menu, remove_menu
from dcc_mcp_substance3d_painter.dispatcher import PainterQtDispatcher
from dcc_mcp_substance3d_painter.live_link import get_live_links, shutdown_live_links
from dcc_mcp_substance3d_painter.server import start_server, stop_server

logger = logging.getLogger(__name__)
_dispatcher: Optional[PainterQtDispatcher] = None


def start_plugin() -> None:
    """Start MCP when Painter enables this plugin."""
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = PainterQtDispatcher()
        _dispatcher.install()
    start_server(_dispatcher)
    add_menu()
    try:
        get_live_links()  # Follow project events so stored live links come back on open.
    except Exception:  # noqa: BLE001 - live links are optional.
        logger.warning("live texture links unavailable", exc_info=True)


def close_plugin() -> None:
    """Stop MCP and detach the Qt timer when Painter disables this plugin."""
    global _dispatcher
    shutdown_live_links()
    remove_menu()
    stop_server()
    if _dispatcher is not None:
        _dispatcher.uninstall()
        _dispatcher = None
