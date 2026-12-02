"""End-to-end live session against a real, licensed Modeler.

Opt in, because it starts a GUI application::

    DCC_MCP_SPEEDTREE_LIVE_TESTS=1
    DCC_MCP_SPEEDTREE_EXECUTABLE=<...>/SpeedTree_Modeler.exe
"""

import os
import subprocess
from pathlib import Path

import pytest

from dcc_mcp_speedtree import live
from dcc_mcp_speedtree.graph import SpeedTreeGraph
from dcc_mcp_speedtree.node_tools import edit_graph

EXECUTABLE = os.environ.get("DCC_MCP_SPEEDTREE_EXECUTABLE", "")
pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("DCC_MCP_SPEEDTREE_LIVE_TESTS") != "1" or not EXECUTABLE,
    reason="needs Windows, a configured Modeler and DCC_MCP_SPEEDTREE_LIVE_TESTS=1",
)


@pytest.fixture
def opened(tmp_path):
    sample = Path(EXECUTABLE).parents[1] / "samples/Games/Bush/Bush_Desktop.spm"
    if not sample.is_file():
        pytest.skip("installed Bush_Desktop sample not found")
    project = tmp_path / "live_bush.spm"
    root = next(g for g in SpeedTreeGraph.load(sample).inspect()["generators"])
    edit_graph(sample, project, [{"op": "rename", "node_id": root["id"], "name": root["name"]}])
    instance = live.open_document(project)
    try:
        yield project, instance["process_id"]
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(instance["process_id"]), "/F"],
            capture_output=True,
            check=False,
        )


def test_apply_save_and_undo_in_a_running_modeler(opened):
    project, pid = opened
    original = project.read_bytes()
    fronds = [
        g["id"]
        for g in SpeedTreeGraph.load(project).inspect()["generators"]
        if g["type"] == "Frond"
    ]

    applied = live.apply(
        project, [{"op": "set_hidden", "node_id": i, "hidden": True} for i in fronds], pid
    )

    assert applied["document_identity"] == "full_path"
    assert applied["reload"]["confirmation"] == "accepted"
    assert Path(applied["screenshot"]["path"]).stat().st_size > 10_000
    assert live.status(pid)["instances"][0]["unsaved_changes"] is False

    # The file the Modeler writes back proves it had loaded the edit.
    saved = live.save(pid)
    graph = SpeedTreeGraph.load(project).inspect()
    assert saved["modeler_version"] and graph["modeler_version"] == saved["modeler_version"]
    assert {g["id"] for g in graph["generators"] if g["hidden"]} >= set(fronds)

    undone = live.undo(process_id=pid)
    assert undone["reload"]["confirmation"] == "accepted"
    assert project.read_bytes() == original
