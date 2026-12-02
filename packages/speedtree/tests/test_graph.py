import gzip
import xml.etree.ElementTree as ET

import pytest

from dcc_mcp_speedtree.graph import GraphError, SpeedTreeGraph
from dcc_mcp_speedtree.node_tools import (
    create_project,
    edit_graph,
    inspect_authoring_catalog,
    inspect_properties,
)


def document(path, generators, links="", extra=""):
    xml = f'<SpeedTree Version="8"><Generators>{generators}</Generators>{links}{extra}</SpeedTree>'
    path.write_bytes(gzip.compress(xml.encode()))
    return path


def node(identity, kind="Branch"):
    return f'''<Generator Type="{kind}"><GUID>{identity}</GUID><Name>{identity}</Name>
    <Level>0</Level><Hidden>false</Hidden><Extra><Unrecognized>keep</Unrecognized></Extra>
    <Properties><SplineProperty><Name>Spine:Length:Absolute</Name><Value>2</Value>
    <Variance>0</Variance><ProfileSpline><ControlPoint><X>0</X><Y>1</Y></ControlPoint>
    <ControlPoint><X>1</X><Y>0</Y></ControlPoint></ProfileSpline></SplineProperty>
    <Property><Name>Enabled</Name><Value>true</Value></Property></Properties></Generator>'''


@pytest.fixture
def files(tmp_path):
    source = document(
        tmp_path / "source.spm",
        node("root", "Tree"),
        extra="<VendorExtension><Value>untouched</Value></VendorExtension>",
    )
    template = document(tmp_path / "branch.stt", node("template"))
    return source, template, tmp_path / "edited.spm"


def test_add_connect_property_curve_and_reopen(files):
    source, template, output = files
    before = source.read_bytes()
    result = edit_graph(
        source,
        output,
        [
            {"op": "add", "template_path": str(template), "node_id": "trunk", "parent_id": "root"},
            {
                "op": "set_property",
                "node_id": "trunk",
                "name": "Spine:Length:Absolute",
                "value": 7.5,
            },
            {
                "op": "set_property",
                "node_id": "trunk",
                "name": "Spine:Length:Absolute",
                "component": "ProfileSpline/ControlPoint[2]/Y",
                "value": 0.15,
            },
            {"op": "rename", "node_id": "trunk", "name": "Willow trunk"},
        ],
    )
    reloaded = SpeedTreeGraph.load(output)
    trunk = result["operations"][0]["node_id"]
    assert result["operations"][0]["alias"] == "trunk" and trunk != "trunk"
    assert reloaded.resolve("Willow trunk") == trunk
    assert reloaded.get_property(trunk, "Spine:Length:Absolute") == "7.5"
    assert (
        reloaded.get_property(trunk, "Spine:Length:Absolute", "ProfileSpline/ControlPoint[2]/Y")
        == "0.15"
    )
    assert reloaded.root.findtext("VendorExtension/Value") == "untouched"
    assert reloaded._node(trunk).findtext("Extra/Unrecognized") == "keep"
    assert result["graph"]["generators"][1]["level"] == "1"
    assert source.read_bytes() == before
    assert result["source_modified"] is False
    assert result["output"]["requires_modeler_regeneration"] is True


def test_failed_batch_rolls_back_graph(files):
    source, template, _ = files
    graph = SpeedTreeGraph.load(source)
    before = ET.tostring(graph.root)
    with pytest.raises(GraphError, match="Unknown"):
        graph.apply(
            [
                {"op": "add", "template_path": str(template), "node_id": "branch"},
                {"op": "set_property", "node_id": "branch", "name": "invented", "value": 2},
            ]
        )
    assert ET.tostring(graph.root) == before


def test_duplicate_independent_parameters_disconnect_and_cascade(files):
    source, template, _ = files
    graph = SpeedTreeGraph.load(source)
    receipts = graph.apply(
        [
            {"op": "add", "template_path": str(template), "node_id": "a", "parent_id": "root"},
            {"op": "duplicate", "node_id": "a", "new_id": "b", "parent_id": "a"},
            {"op": "set_property", "node_id": "b", "name": "Spine:Length:Absolute", "value": 3},
            {"op": "set_hidden", "node_id": "b", "hidden": True},
        ]
    )
    a, b = receipts[0]["node_id"], receipts[1]["node_id"]
    assert graph.get_property(a, "Spine:Length:Absolute") == "2"
    assert graph.get_property(b, "Spine:Length:Absolute") == "3"
    assert graph._node(b).findtext("Hidden") == "true"
    with pytest.raises(GraphError, match="descendants"):
        graph.apply([{"op": "remove", "node_id": a}])
    with pytest.raises(GraphError, match="cycle"):
        graph.apply([{"op": "connect", "source_id": b, "target_id": a}])
    graph.apply(
        [
            {"op": "disconnect", "source_id": a, "target_id": b},
            {"op": "connect", "source_id": a, "target_id": b},
            {"op": "remove", "node_id": a, "cascade": True},
        ]
    )
    assert len(graph.inspect()["generators"]) == 1
    assert not graph.inspect()["links"]


@pytest.mark.parametrize(
    "component,value",
    [
        ("../GUID", "hijack"),
        ("Name", "other"),
        ("Name[1]", "other"),
        ("Value", "nan"),
        ("Value", float("inf")),
        ("ProfileSpline/ControlPoint/Y", 2),
    ],
)
def test_invalid_scalar_or_path_rejected(files, component, value):
    source, _, _ = files
    graph = SpeedTreeGraph.load(source)
    with pytest.raises(GraphError):
        graph.apply(
            [
                {
                    "op": "set_property",
                    "node_id": "root",
                    "name": "Spine:Length:Absolute",
                    "component": component,
                    "value": value,
                }
            ]
        )


def test_output_and_source_fences(files):
    source, _, output = files
    graph = SpeedTreeGraph.load(source)
    with pytest.raises(GraphError, match="differ"):
        graph.save(source)
    graph.save(output)
    before = output.read_bytes()
    with pytest.raises(FileExistsError):
        graph.save(output)
    assert output.read_bytes() == before
    source.write_bytes(source.read_bytes() + b"changed")
    with pytest.raises(GraphError, match="Source changed"):
        graph.save(output.parent / "other.spm")


@pytest.mark.parametrize(
    "xml",
    [
        b'<SpeedTree Version="99"><Generators/></SpeedTree>',
        b'<!DOCTYPE x [<!ENTITY a "x">]><SpeedTree/>',
        '<!DOCTYPE x [<!ENTITY a "x">]><SpeedTree/>'.encode("utf-16"),
        b"not xml",
    ],
)
def test_reject_unknown_and_unsafe_xml(tmp_path, xml):
    path = tmp_path / "bad.spm"
    path.write_bytes(gzip.compress(xml))
    with pytest.raises(GraphError):
        SpeedTreeGraph.load(path)


def test_decompression_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("dcc_mcp_speedtree.graph.MAX_XML_BYTES", 1024)
    path = tmp_path / "bomb.spm"
    path.write_bytes(gzip.compress(b" " * 1025))
    with pytest.raises(GraphError, match="Expanded"):
        SpeedTreeGraph.load(path)


def test_duplicate_identity_dangling_link_and_root_removal(files):
    source, template, _ = files
    graph = SpeedTreeGraph.load(source)
    with pytest.raises(GraphError):
        graph.apply([{"op": "add", "template_path": str(template), "node_id": "root"}])
    with pytest.raises(GraphError):
        graph.apply([{"op": "connect", "source_id": "root", "target_id": "missing"}])
    with pytest.raises(GraphError, match="root"):
        graph.apply([{"op": "remove", "node_id": "root"}])
    with pytest.raises(GraphError, match="Control"):
        graph.apply([{"op": "add", "template_path": str(template), "node_id": "invalid\x00id"}])


def test_installed_catalog_reports_failures_without_claiming_full_coverage(tmp_path):
    folder = tmp_path / "templates"
    folder.mkdir()
    document(folder / "branch.stt", node("branch"))
    (folder / "unreadable.stt").write_bytes(b"unsupported vendor format")
    catalog = inspect_authoring_catalog(tmp_path)
    assert catalog["inspected_templates"] == 1
    assert catalog["generator_types"][0]["type"] == "Branch"
    assert catalog["generator_types"][0]["property_names"] == ["Enabled", "Spine:Length:Absolute"]
    assert catalog["failures"][0]["template"] == "templates/unreadable.stt"
    assert catalog["all_modeler_capabilities_exposed"] is False


def test_edit_to_another_directory_keeps_texture_references_valid(tmp_path):
    source_dir = tmp_path / "samples" / "Bush"
    (source_dir / "Bark").mkdir(parents=True)
    (source_dir / "Bark" / "Bark.png").write_bytes(b"png")
    assets = (
        "<Assets><Material_v8><Maps><Map><TexFilename>Bark/Bark.png</TexFilename></Map>"
        "<Map><TexFilename>Bark/Gone.png</TexFilename></Map>"
        "<Map><TexFilename></TexFilename></Map></Maps></Material_v8></Assets>"
    )
    source = document(source_dir / "bush.spm", node("root", "Tree"), extra=assets)
    output = tmp_path / "work" / "edited.spm"
    output.parent.mkdir()

    result = edit_graph(source, output, [{"op": "rename", "node_id": "root", "name": "Bush"}])

    assert result["texture_references"] == {"rebased": 1, "missing": ["Bark/Gone.png"]}
    names = [e.text for e in SpeedTreeGraph.load(output).root.iter("TexFilename")]
    assert names[0] == "../samples/Bush/Bark/Bark.png"
    assert (output.parent / names[0]).resolve() == (source_dir / "Bark" / "Bark.png").resolve()
    assert names[1:] == ["Bark/Gone.png", None]


def test_edit_in_same_directory_leaves_texture_references_untouched(tmp_path):
    assets = "<Assets><Material_v8><TexFilename>Bark.png</TexFilename></Material_v8></Assets>"
    (tmp_path / "Bark.png").write_bytes(b"png")
    source = document(tmp_path / "bush.spm", node("root", "Tree"), extra=assets)
    output = tmp_path / "edited.spm"

    result = edit_graph(source, output, [{"op": "rename", "node_id": "root", "name": "Bush"}])

    assert result["texture_references"] == {"rebased": 0, "missing": []}
    assert SpeedTreeGraph.load(output).root.findtext("Assets/Material_v8/TexFilename") == (
        "Bark.png"
    )


def test_new_generators_get_modeler_guids_and_are_addressed_by_alias_or_name(files):
    source, template, _ = files
    graph = SpeedTreeGraph.load(source)
    receipts = graph.apply(
        [
            {"op": "add", "template_path": str(template), "node_id": "trunk", "parent_id": "root"},
            {"op": "rename", "node_id": "trunk", "name": "Trunk"},
            {"op": "duplicate", "node_id": "trunk", "new_id": "limb", "parent_id": "Trunk"},
            {"op": "rename", "node_id": "limb", "name": "Limb"},
            {"op": "add", "template_path": str(template), "name": "Twig", "parent_id": "limb"},
        ]
    )
    ids = [r["node_id"] for r in receipts if r["op"] in {"add", "duplicate"}]
    # Anything but a GUID is collapsed to one shared ID when the Modeler saves.
    assert len(set(ids)) == 3 and all(len(i) == 24 and i.endswith("==") for i in ids)
    assert not any(i.endswith("A==") for i in ids)
    assert [r.get("alias") for r in receipts] == ["trunk", None, "limb", None, None]
    assert graph.resolve("Limb") == ids[1]
    levels = {g["name"]: g["level"] for g in graph.inspect()["generators"]}
    assert levels == {"root": "0", "Trunk": "1", "Limb": "2", "Twig": "3"}

    graph.apply([{"op": "duplicate", "node_id": "Limb", "name": "Limb"}])
    with pytest.raises(GraphError, match="Several generators"):
        graph.apply([{"op": "set_hidden", "node_id": "Limb", "hidden": True}])
    with pytest.raises(GraphError, match="already"):
        graph.apply([{"op": "add", "template_path": str(template), "node_id": "Trunk"}])


def slotted(identity, group):
    return f"""<Generator Type="Branch"><GUID>{identity}</GUID><Name>{identity}</Name>
    <Level>0</Level><Hidden>false</Hidden><Properties>
    <Property><Name>{group}</Name><Value>0</Value></Property>
    <Property><Name>{group}:0:Material</Name><Value>0</Value></Property>
    <SplineProperty><Name>Skin:Radius</Name><Value>1</Value><ProfileSpline>
    <ControlPoint><X>0</X><Y>1</Y><TangentX>1</TangentX><TangentY>0</TangentY><Length>0</Length>
    </ControlPoint></ProfileSpline></SplineProperty></Properties></Generator>"""


@pytest.fixture
def authoring(tmp_path):
    (tmp_path / "bark.png").write_bytes(b"png")
    (tmp_path / "leaf.png").write_bytes(b"png")
    (tmp_path / "leaf_opacity.png").write_bytes(b"png")
    existing = '<Assets><Material_v8 ID="7" Name="Old"/><Mesh ID="9" Name="Card"/><Name/></Assets>'
    return document(
        tmp_path / "tree.spm",
        node("root", "Tree")
        + slotted("trunk", "Materials:Branch")
        + slotted("leaf", "Leaves:Type"),
        extra=existing,
    )


def test_materials_are_created_and_assigned_by_name(authoring, tmp_path):
    result = edit_graph(
        authoring,
        tmp_path / "out.spm",
        [
            {"op": "add_material", "name": "Bark", "color_texture": "bark.png"},
            {
                "op": "add_material",
                "name": "Leaf",
                "color_texture": str(tmp_path / "leaf.png"),
                "opacity_texture": "leaf_opacity.png",
                "color": [0.8, 1, 0.5],
                "two_sided": True,
            },
            {"op": "set_material", "node_id": "trunk", "material": "Bark"},
            {"op": "set_material", "node_id": "leaf", "material": "Leaf"},
        ],
    )
    assert [r.get("material_id") for r in result["operations"]] == [10, 11, 10, 11]
    assert result["operations"][3]["property"] == "Leaves:Type:0:Material"
    leaf = result["graph"]["materials"][2]
    assert leaf["name"] == "Leaf" and leaf["two_sided"] is True
    assert leaf["textures"] == {
        "Color": (tmp_path / "leaf.png").as_posix(),
        "Opacity": (tmp_path / "leaf_opacity.png").as_posix(),
    }
    assert result["graph"]["meshes"] == [{"id": 9, "name": "Card"}]
    saved = SpeedTreeGraph.load(tmp_path / "out.spm")
    assert saved.get_property("trunk", "Materials:Branch:0:Material") == "10"
    assert [e.tag for e in saved.root.find("Assets")][:4] == ["Material_v8"] * 3 + ["Mesh"]
    tint = saved.root.find("Assets/Material_v8[@Name='Leaf']/Map[@Name='Color']")
    assert [tint.findtext("Color" + a) for a in "XYZ"] == ["0.8", "1.0", "0.5"]


RADIUS = {"op": "set_curve", "node_id": "trunk", "name": "Skin:Radius"}


@pytest.mark.parametrize(
    "op",
    [
        {"op": "add_material", "name": "Old"},
        {"op": "add_material", "name": "New", "color_texture": "missing.png"},
        {"op": "add_material", "name": "New", "color_texture": "tree.spm"},
        {"op": "add_material", "name": "New", "color": [2, 0, 0]},
        {"op": "set_material", "node_id": "trunk", "material": "Nope"},
        {"op": "set_material", "node_id": "trunk", "material": "Old", "slot": 1},
        {"op": "set_material", "node_id": "root", "material": "Old"},
        {**RADIUS, "points": [[0, 1]]},
        {**RADIUS, "points": [[0.5, 1], [0.2, 0]]},
        {**RADIUS, "points": [[0, 1], [1, "x"]]},
        {**RADIUS, "name": "Materials:Branch", "points": [[0, 1], [1, 0]]},
    ],
)
def test_invalid_material_and_curve_operations_are_rejected(authoring, op):
    with pytest.raises(GraphError):
        SpeedTreeGraph.load(authoring).apply([op])


def test_set_curve_replaces_all_control_points(authoring):
    graph = SpeedTreeGraph.load(authoring)
    graph.apply([{**RADIUS, "points": [[0, 1], [0.25, 0.6], [1, 0.1]]}])
    points = graph._node("trunk").findall("Properties/SplineProperty/ProfileSpline/ControlPoint")
    assert [(p.findtext("X"), p.findtext("Y")) for p in points] == [
        ("0.0", "1.0"),
        ("0.25", "0.6"),
        ("1.0", "0.1"),
    ]
    assert all([c.tag for c in p] == ["X", "Y", "TangentX", "TangentY", "Length"] for p in points)


def test_properties_can_be_searched_by_words_and_generator_name(authoring):
    found = inspect_properties(authoring, "trunk", query="material branch")
    assert [p["name"] for p in found["properties"]] == [
        "Materials:Branch",
        "Materials:Branch:0:Material",
    ]
    assert (found["matched"], found["total"]) == (2, 3)


def test_create_project_starts_from_an_installed_tree_template(tmp_path):
    install = tmp_path / "SpeedTree"
    (install / "tree_templates" / "Games").mkdir(parents=True)
    (install / "templates").mkdir()
    document(install / "tree_templates" / "Games" / "Blank.spm", node("root", "Tree"))
    document(install / "templates" / "Trunk.stt", node("t"))

    created = create_project(tmp_path / "new.spm", speedtree_root=install)

    assert created["template"] == "Games/Blank" and created["generator_templates"] == 2
    assert [g["type"] for g in created["graph"]["generators"]] == ["Tree"]
    with pytest.raises(GraphError, match="Games/Blank"):
        create_project(tmp_path / "other.spm", template="../x", speedtree_root=install)
    with pytest.raises(FileExistsError):
        create_project(tmp_path / "new.spm", speedtree_root=install)


def test_generator_id_is_found_in_the_spelling_the_modeler_saves(tmp_path):
    saved = document(tmp_path / "saved.spm", node("root", "Tree") + node("2hFiWv8A00iHD7BCuYynB=="))
    graph = SpeedTreeGraph.load(saved)
    assert graph.resolve("2hFiWv8A00iHD7BCuYynBA==") == "2hFiWv8A00iHD7BCuYynB=="
    graph.apply([{"op": "set_hidden", "node_id": "2hFiWv8A00iHD7BCuYynBA==", "hidden": True}])
    assert graph._node("2hFiWv8A00iHD7BCuYynB==").findtext("Hidden") == "true"
