"""Exercise the built wheel, isolated from the checkout's editable package."""

import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

CHECK = r"""
import json
import os
import runpy
from pathlib import Path
import dcc_mcp_speedtree
from dcc_mcp_speedtree.server import SpeedTreeMcpServer

root = Path.cwd().resolve()
package = Path(dcc_mcp_speedtree.__file__).resolve().parent
assert package.is_relative_to(root), (package, root)
skills = package / "skills"
assert (skills / "speedtree-official/metadata/depends.md").is_file()
expected = {"speedtree-discovery": 7, "speedtree-export": 4, "speedtree-official": 0,
            "speedtree-nodes": 12, "speedtree-production": 6, "speedtree-live": 8}
exe = root / "SpeedTree_Modeler.exe"
exe.write_bytes(b"not executable; metadata-only fixture")
server = SpeedTreeMcpServer(executable=str(exe), enable_gateway_failover=False,
                          enable_file_logging=False, enable_telemetry=False)
try:
    server.register_builtin_actions()
    discovered = {item["name"]: item for item in server.search_skills(dcc="speedtree")}
    for name, count in expected.items():
        assert name in discovered, name
        assert discovered[name]["tool_count"] == count, discovered[name]
        assert server.load_skill(name), name
        assert server.get_skill_info(name) is not None, name
    actions = [a for a in server.list_actions("speedtree") if a.get("skill_name") in expected]
    assert len(actions) == sum(expected.values())
    for action in actions:
        script = Path(action["source_file"]).resolve()
        assert script.is_file() and script.is_relative_to(package), script
        if action["name"].startswith("speedtree_live__"):
            continue  # exact live annotations are checked in test_skill_catalog.py
        mutating = action["name"] == "speedtree_export__export_batch"
        assert action["annotations"]["read_only_hint"] is not (
            mutating or action["name"] in {"speedtree_nodes__edit_graph",
                                           "speedtree_nodes__create_project",
                    "speedtree_nodes__create_leaf_mesh",
                    "speedtree_nodes__create_texture",
                    "speedtree_nodes__compare_to_reference",
                                           "speedtree_production__production_generate",
                                           "speedtree_production__prepare_bare_project"})
        assert action["annotations"]["destructive_hint"] is mutating
        if mutating:
            assert action["execution"] == "async" and action["annotations"]["deferred_hint"] is True
    result = runpy.run_path(str(skills / "speedtree-discovery/scripts/inspect_capabilities.py"))["main"]()
    assert result["success"] and result["context"]["full_modeler_coverage"] is False
    assert result["context"]["live_probe_performed"] is False
    source = root / "source.spm"
    source.write_text('<SpeedTree Version="8"><Generators><Generator Type="Tree">'
                      '<GUID>root</GUID><Name>Tree</Name><Level>0</Level><Properties/>'
                      '</Generator></Generators></SpeedTree>', encoding="utf-8")
    node_result = runpy.run_path(str(skills / "speedtree-nodes/scripts/edit_graph.py"))["main"](
        source_path=str(source), output_path=str(root / "edited.spm"),
        operations=[{"op": "rename", "node_id": "root", "name": "Verified tree"}])
    assert node_result["success"], node_result
    assert node_result["context"]["graph"]["generators"][0]["name"] == "Verified tree"
    assert node_result["context"]["source_modified"] is False
    source_before = source.read_bytes()
    production_result = runpy.run_path(str(skills / "speedtree-production/scripts/production_generate.py"))["main"](
        source_path=str(source), output_dir=str(root / "candidate"),
        operations=[{"op": "rename", "node_id": "root", "name": "Production candidate"}],
        brief={"seed": 17})
    assert production_result["success"], production_result
    context = production_result["context"]
    assert context["status"] == "candidate_prepared", context
    assert context["validation"]["modeler_regeneration"] == "not_run"
    assert source.read_bytes() == source_before
    manifest = json.loads(Path(context["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["brief"]["seed"] == 17 and manifest["validation"]["seed_effect"] == "not_verified"
    assert manifest["candidate_graph"]["generators"][0]["name"] == "Production candidate"
    assert Path(context["project_path"]).is_file()
    obj = root / "fixture.obj"
    obj.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nusemtl leaf\nf 1 2 3\nf 1 3 4\n", encoding="utf-8")
    budget = runpy.run_path(str(skills / "speedtree-production/scripts/validate_obj_budget.py"))["main"](
        obj_path=str(obj), material_categories={"leaf": "cards"},
        total_max_triangles=2, category_limits={"cards": {"min": 2, "max": 2}})
    assert budget["success"] and budget["context"]["status"] == "passed", budget
    assert budget["context"]["total_triangles"] == 2
    plane_action = next(action for action in actions
                        if action["name"] == "speedtree_production__validate_card_planes")
    assert plane_action["annotations"]["read_only_hint"] is True
    planes = runpy.run_path(str(skills / "speedtree-production/scripts/validate_card_planes.py"))["main"](
        full_obj=str(obj), material_categories={"leaf": "card"})
    assert planes["success"] and planes["context"]["status"] == "passed", planes
    assert planes["context"]["card_components"] == 1 and planes["context"]["card_triangles"] == 2
    bare = root / "bare.obj"
    bare.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    pair = runpy.run_path(str(skills / "speedtree-production/scripts/validate_obj_pair.py"))["main"](
        full_path=str(obj), bare_path=str(bare), total_max_triangles=2, card_triangles=1)
    assert pair["success"] and pair["context"]["status"] == "passed", pair
    assert pair["context"]["full_minus_bare_triangles"] == 1
    structure_source = root / "structure.spm"
    structure_source.write_text(
        '<SpeedTree Version="8"><Generators>'
        '<Generator Type="Tree"><GUID>root</GUID><Name>root</Name><Properties/></Generator>'
        '<Generator Type="Branch"><GUID>trunk</GUID><Name>trunk</Name><Properties>'
        '<Property><Name>Length</Name><Value>2</Value></Property></Properties></Generator>'
        '<Generator Type="Branch"><GUID>primary</GUID><Name>primary</Name><Properties/></Generator>'
        '</Generators><Links>'
        '<Link><GUID>link1</GUID><SourceGUID>root</SourceGUID><TargetGUID>trunk</TargetGUID></Link>'
        '<Link><GUID>link2</GUID><SourceGUID>trunk</SourceGUID><TargetGUID>primary</TargetGUID></Link>'
        '</Links></SpeedTree>', encoding="utf-8")
    structure = runpy.run_path(str(skills / "speedtree-production/scripts/validate_branch_structure.py"))["main"](
        source_path=str(structure_source), trunk_id="trunk", max_branch_order=2)
    assert structure["success"] and structure["context"]["status"] == "passed", structure
    assert structure["context"]["primary_generators"] == 1
    bare_entry = runpy.run_path(str(skills / "speedtree-production/scripts/prepare_bare_project.py"))
    assert callable(bare_entry["main"])
    live_status = runpy.run_path(str(skills / "speedtree-live/scripts/live_status.py"))["main"]()
    if os.name == "nt":
        assert live_status["success"] is True, live_status
    else:
        assert live_status["error"] == "unsupported_platform", live_status
    print(json.dumps({"wheel_import": True, "discovered_and_loaded": expected,
                      "capability_entry_point": "passed", "node_entry_point": "passed",
                      "production_entry_point": "passed", "budget_entry_point": "passed",
                      "pair_entry_point": "passed", "structure_entry_point": "passed",
                      "bare_entry_point": "present", "planarity_entry_point": "passed",
                      "live_entry_point": "present", "host_probe": False}))
finally:
    server.stop()
"""


def main():
    wheel = Path(sys.argv[1]).resolve(strict=True)
    archives = list(wheel.parent.glob("*.tar.gz"))
    assert len(archives) == 1, "Build the sdist and wheel into the same output directory"
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        for relative in (
            "dcc_mcp_speedtree/skills/speedtree-live/tools.yaml",
            "dcc_mcp_speedtree/skills/speedtree-live/SKILL.md",
            "dcc_mcp_speedtree/skills/speedtree-live/scripts/live_status.py",
        ):
            assert any(name.endswith(relative) for name in names), relative
    with tarfile.open(archives[0]) as archive:
        names = archive.getnames()
        for relative in (
            "docs/capability-audit.md",
            "docs/images/speedtree-to-unreal.png",
            "scripts/check_wheel.py",
            "scripts/build_node_showcases.py",
            "scripts/verify_node_showcases.py",
            "docs/native-capability-matrix.md",
            "docs/images/native-node-workflow.gif",
        ):
            assert any(name.endswith("/" + relative) for name in names), relative
    with tempfile.TemporaryDirectory(prefix="speedtree-wheel-") as temp:
        target = Path(temp)
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "--target", temp, str(wheel)],
            check=True,
        )
        env = dict(os.environ)
        for name in list(env):
            if name.startswith("DCC_MCP_"):
                del env[name]
        env.update(PYTHONPATH=temp, DCC_MCP_DISABLE_DEFAULT_SKILL_PATHS="1")
        subprocess.run([sys.executable, "-c", CHECK], cwd=target, env=env, check=True)


if __name__ == "__main__":
    main()
