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
from dcc_mcp_speedtree.leaf_mesh import create_leaf_mesh
from dcc_mcp_speedtree.node_tools import create_project, edit_graph, inspect_graph
from dcc_mcp_speedtree.textures import create_texture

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


def test_tree_built_from_an_empty_project_survives_a_modeler_save(tmp_path):
    install = Path(EXECUTABLE).parents[1]
    templates = install / "templates/combined"
    bark = install / "samples/Games/Bush/Bark/Bark_2.png"
    if not bark.is_file():
        pytest.skip("installed Bush sample textures not found")
    blank, project = tmp_path / "blank.spm", tmp_path / "scratch.spm"
    create_project(blank)
    built = edit_graph(
        blank,
        project,
        [
            {"op": "add_material", "name": "Bark", "color_texture": str(bark)},
            {
                "op": "add",
                "template_path": str(templates / "____Trunks/_Old.stt"),
                "node_id": "trunk",
                "parent_id": "Tree",
                "name": "Trunk",
            },
            {
                "op": "add",
                "template_path": str(templates / "___Branches/__Big.stt"),
                "parent_id": "trunk",
                "name": "Big branches",
            },
            {"op": "set_material", "node_id": "trunk", "material": "Bark"},
            {
                "op": "set_curve",
                "node_id": "trunk",
                "name": "Skin:Radius:Absolute",
                "points": [[0, 1], [0.2, 0.6], [1, 0.3]],
            },
        ],
    )
    instance = live.open_document(project)
    try:
        live.save(instance["process_id"])
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(instance["process_id"]), "/F"],
            capture_output=True,
            check=False,
        )

    saved = inspect_graph(project)
    # Free-form IDs would have been collapsed into one here.
    assert [g["id"] for g in saved["generators"]] == [g["id"] for g in built["graph"]["generators"]]
    assert [g["name"] for g in saved["generators"]] == ["Tree", "Trunk", "Big branches"]
    assert len(saved["links"]) == 2
    assert saved["materials"][0]["name"] == "Bark" and "Color" in saved["materials"][0]["textures"]
    trunk = SpeedTreeGraph.load(project)
    assert trunk.get_property("Trunk", "Materials:Branch:0:Material") == "1"
    profile = "ProfileSpline/ControlPoint[2]/X"
    assert float(trunk.get_property("Trunk", "Skin:Radius:Absolute", profile)) == pytest.approx(0.2)


def test_embedded_mesh_and_material_set_are_used_and_kept_by_the_modeler(tmp_path):
    templates = Path(EXECUTABLE).parents[1] / "templates/combined"
    create_texture(tmp_path / "bark.png", "streaks", [0.5, 0.33, 0.19], width=64, height=64)
    for name, base in (("light", [0.6, 0.7, 0.1]), ("dark", [0.1, 0.3, 0.1])):
        create_texture(tmp_path / f"{name}.png", "gradient", base, width=16, height=64)
    create_leaf_mesh(tmp_path / "rosette.obj", leaves=6)
    blank, project = tmp_path / "blank.spm", tmp_path / "stylized.spm"
    create_project(blank)

    def add(template, alias, parent):
        return {
            "op": "add",
            "template_path": str(templates / template),
            "node_id": alias,
            "parent_id": parent,
            "name": alias.title(),
        }

    edit_graph(
        blank,
        project,
        [
            {"op": "add_material", "name": "Bark", "color_texture": "bark.png"},
            {
                "op": "add_material",
                "name": "Light",
                "color_texture": "light.png",
                "two_sided": True,
            },
            {"op": "add_material", "name": "Dark", "color_texture": "dark.png", "two_sided": True},
            {"op": "add_material_set", "name": "Foliage", "members": ["Light", "Dark"]},
            {"op": "add_mesh", "name": "Rosette", "path": "rosette.obj"},
            add("____Trunks/_Old.stt", "trunk", "Tree"),
            add("___Leaves/_Scattered.stt", "mixed", "trunk"),
            add("___Leaves/_Scattered.stt", "plain", "trunk"),
            {"op": "set_material", "node_id": "trunk", "material": "Bark"},
            {"op": "set_material", "node_id": "mixed", "material": "Foliage"},
            {"op": "set_mesh", "node_id": "mixed", "mesh": "Rosette"},
            {"op": "set_material", "node_id": "plain", "material": "Light"},
            {"op": "set_mesh", "node_id": "plain", "mesh": "Rosette"},
        ],
    )
    instance = live.open_document(project)
    try:
        live.save(instance["process_id"])
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(instance["process_id"]), "/F"],
            capture_output=True,
            check=False,
        )

    saved = inspect_graph(project)
    materials = {m["name"]: m for m in saved["materials"]}
    mesh = saved["meshes"][0]["id"]
    assert saved["meshes"][0]["name"] == "Rosette"
    assert materials["Foliage"]["set_member_ids"] == [
        materials["Light"]["id"],
        materials["Dark"]["id"],
    ]
    assert mesh in materials["Light"]["mesh_ids"] and mesh in materials["Dark"]["mesh_ids"]
    graph = SpeedTreeGraph.load(project)
    # The Modeler resets a mesh it will not use to -10; the plain leaf keeps its mesh.
    assert graph.get_property("Plain", "Leaves:Type:0:Mesh") == str(mesh)
    assert graph.get_property("Mixed", "Leaves:Type:0:Material") == str(materials["Foliage"]["id"])
    stored = graph.root.find("Assets/Mesh/EmbeddedData_v7")
    assert stored is not None and int(stored.get("NumVertices")) > 0
