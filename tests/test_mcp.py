import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from ytmp3 import catalog, mcp_server


def call(tool, **arguments):
    return asyncio.run(mcp_server.server.call_tool(tool, arguments))


def test_model_sees_why_a_call_failed(monkeypatch):
    def no_album(*_):
        raise catalog.CatalogError("Band has no album 'X'. Available: Debut")

    monkeypatch.setattr(catalog, "artist_songs", no_album)
    with pytest.raises(ToolError, match="Available: Debut"):
        call("download_artist", artist="Band", albums=["X"])


def test_unknown_job(monkeypatch):
    with pytest.raises(ToolError, match="No job '99'"):
        call("download_status", job_id="99")
