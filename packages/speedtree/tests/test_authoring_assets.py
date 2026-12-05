"""Leaf meshes, stylized textures, embedded mesh assets and material sets."""

import base64
import gzip
import struct
import zlib

import pytest

from dcc_mcp_speedtree.graph import GraphError, SpeedTreeGraph
from dcc_mcp_speedtree.graph_meshes import read_obj
from dcc_mcp_speedtree.leaf_mesh import create_leaf_mesh
from dcc_mcp_speedtree.node_tools import edit_graph
from dcc_mcp_speedtree.textures import create_texture


def generator(identity, kind, group, mesh_slot=True):
    mesh = (
        f"<Property><Name>{group}:0:Mesh</Name><Value>-10</Value></Property>" if mesh_slot else ""
    )
    return f"""<Generator Type="{kind}"><GUID>{identity}</GUID><Name>{identity}</Name>
    <Level>0</Level><Hidden>false</Hidden><Properties>
    <Property><Name>{group}:0:Material</Name><Value>0</Value></Property>{mesh}
    </Properties></Generator>"""


@pytest.fixture
def project(tmp_path):
    xml = (
        '<SpeedTree Version="8"><Assets><Material_v8 ID="1" Name="Light"/>'
        '<Material_v8 ID="2" Name="Dark"/><Name/></Assets><Generators>'
        '<Generator Type="Tree"><GUID>root</GUID><Name>root</Name><Properties/></Generator>'
        + generator("leaves", "Leaf Mesh", "Leaves:Type")
        + generator("trunk", "Branch", "Materials:Branch", mesh_slot=False)
        + "</Generators></SpeedTree>"
    )
    path = tmp_path / "tree.spm"
    path.write_bytes(gzip.compress(xml.encode()))
    create_leaf_mesh(tmp_path / "rosette.obj", leaves=3, segments=2)
    return path


def test_rosette_grows_from_the_origin_along_y(tmp_path):
    made = create_leaf_mesh(
        tmp_path / "r.obj", leaves=5, length=2.0, spread=90, droop=0, segments=4
    )

    vertices, polygons = read_obj(tmp_path / "r.obj")
    assert made["vertices"] == len(vertices) == 5 * 5 * 3
    assert made["triangles"] == len(polygons) == 5 * 4 * 2 * 2
    assert all(len(p) == 3 for p in polygons) and all(n is not None for _, _, n in vertices)
    # A flat star: every leaf lies in the XZ plane and reaches its full length.
    assert made["radius"] == pytest.approx(2.0, abs=1e-3)
    assert max(abs(position[1]) for position, _, _ in vertices) < 0.2
    assert all(0 <= u <= 1 and 0 <= v <= 1 for _, (u, v), _ in vertices)

    upright = create_leaf_mesh(tmp_path / "bud.obj", leaves=1, spread=0, droop=0)
    assert upright["height"] == pytest.approx(1.0) and upright["radius"] < 0.2


@pytest.mark.parametrize(
    "shape",
    [{"leaves": 0}, {"leaves": 2.5}, {"spread": 200}, {"segments": 1}, {"rings": 9}, {"width": 0}],
)
def test_invalid_leaf_shapes_are_rejected(tmp_path, shape):
    with pytest.raises(ValueError):
        create_leaf_mesh(tmp_path / "bad.obj", **shape)
    assert not (tmp_path / "bad.obj").exists()


def test_leaf_mesh_and_texture_never_overwrite(tmp_path):
    create_leaf_mesh(tmp_path / "a.obj")
    create_texture(tmp_path / "a.png", "streaks", [0.5, 0.3, 0.2], width=16, height=16)
    with pytest.raises(FileExistsError):
        create_leaf_mesh(tmp_path / "a.obj")
    with pytest.raises(FileExistsError):
        create_texture(tmp_path / "a.png", "streaks", [0.5, 0.3, 0.2], width=16, height=16)
    with pytest.raises(ValueError, match="obj"):
        create_leaf_mesh(tmp_path / "a.fbx")


def pixels(path):
    raw = path.read_bytes()
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", raw[16:24])
    data = zlib.decompress(raw[raw.index(b"IDAT") + 4 : raw.index(b"IEND") - 8])
    stride = width * 3 + 1
    return width, height, [data[y * stride + 1 : (y + 1) * stride] for y in range(height)]


def test_streaks_use_exactly_the_three_given_tones(tmp_path):
    base, dark, light = [0.5, 0.25, 0.0], [0.25, 0.0, 0.0], [1.0, 0.5, 0.25]
    made = create_texture(tmp_path / "bark.png", "streaks", base, dark, light, width=64, height=32)

    width, height, rows = pixels(tmp_path / "bark.png")
    assert (width, height) == (64, 32) == (made["width"], made["height"])
    tones = {row[i : i + 3] for row in rows for i in range(0, len(row), 3)}
    assert tones == {bytes([128, 64, 0]), bytes([64, 0, 0]), bytes([255, 128, 64])}
    again = tmp_path / "again.png"
    create_texture(again, "streaks", base, dark, light, width=64, height=32)
    assert again.read_bytes() == (tmp_path / "bark.png").read_bytes()
    other = tmp_path / "other.png"
    create_texture(other, "streaks", base, dark, light, width=64, height=32, seed=2)
    assert other.read_bytes() != again.read_bytes()


def test_gradient_runs_from_stem_at_the_bottom_to_tip_at_the_top(tmp_path):
    create_texture(
        tmp_path / "leaf.png",
        "gradient",
        [0.0, 0.2, 0.0],
        [1.0, 1.0, 0.0],
        [1.0, 1.0, 1.0],
        width=33,
        height=16,
    )
    _, _, rows = pixels(tmp_path / "leaf.png")
    assert rows[0][0:3] == bytes([255, 255, 0]) and rows[-1][0:3] == bytes([0, 51, 0])
    middle = rows[-1][16 * 3 : 17 * 3]
    assert middle[2] > 150  # the midrib is drawn in the highlight colour


def test_painted_leaf_fills_its_outline_with_a_rim_and_writes_a_normal_map(tmp_path):
    base, rim = [0.7, 0.7, 0.3], [0.2, 0.2, 0.1]
    made = create_texture(
        tmp_path / "leaf.png",
        "leaf",
        base,
        rim,
        width=64,
        height=128,
        normal_path=tmp_path / "leaf_n.png",
    )
    assert made["normal_path"].endswith("leaf_n.png")
    _, _, rows = pixels(tmp_path / "leaf.png")
    _, _, normals = pixels(tmp_path / "leaf_n.png")
    middle = rows[64][32 * 3 : 33 * 3]
    assert abs(middle[0] - 0.7 * 255) < 40 and middle[2] < middle[0]  # the leaf colour
    assert rows[64][0:3] == bytes([51, 51, 26])  # outside the outline: the rim colour
    stem, tip = rows[-1][32 * 3 : 33 * 3], rows[2][32 * 3 : 33 * 3]
    assert tip[0] > stem[0]  # lighter towards the tip (row 0 is the tip)
    flat = normals[64][0:3]  # beyond the blade the surface is flat: (0, 0, 1)
    assert flat == bytes([128, 128, 255])
    left, right = normals[64][20 * 3], normals[64][44 * 3]
    assert left < 128 < right or right < 128 < left  # the dome leans the two halves apart


def test_ridges_tile_and_carry_a_normal_map(tmp_path):
    create_texture(
        tmp_path / "bark.png",
        "ridges",
        [0.45, 0.33, 0.24],
        width=64,
        height=64,
        density=4,
        normal_path=tmp_path / "bark_n.png",
    )
    _, _, rows = pixels(tmp_path / "bark.png")
    _, _, normals = pixels(tmp_path / "bark_n.png")
    assert len(rows) == 64 and len(normals) == 64
    tones = {row[i : i + 3] for row in rows for i in range(0, len(row), 3)}
    assert len(tones) > 20  # shaded ridges, not flat tones
    assert max(abs(a - b) for a, b in zip(rows[0], rows[-1])) < 60  # tiles vertically


@pytest.mark.parametrize(
    "arguments",
    [
        {"kind": "streaks", "base": [0, 0, 0], "normal_path": "n.png"},
        {"kind": "leaf", "base": [0, 0, 0], "profile": [0.5]},
        {"kind": "leaf", "base": [0, 0, 0], "normal_strength": 0},
        {"kind": "noise", "base": [0, 0, 0]},
        {"kind": "streaks", "base": [0, 0]},
        {"kind": "streaks", "base": [0, 0, 2]},
        {"kind": "streaks", "base": [0, 0, 0], "width": 4},
        {"kind": "gradient", "base": [0, 0, 0], "vein_width": 3},
    ],
)
def test_invalid_textures_are_rejected(tmp_path, arguments):
    with pytest.raises(ValueError):
        create_texture(tmp_path / "t.png", **arguments)


def decode(mesh, tag, fmt):
    raw = base64.b64decode(mesh.findtext(f"EmbeddedData_v7/{tag}"))
    return struct.unpack(f"<{len(raw) // 4}{fmt}", raw)


def test_mesh_is_embedded_and_listed_under_the_generators_material(project, tmp_path):
    result = edit_graph(
        project,
        tmp_path / "out.spm",
        [
            {"op": "add_mesh", "name": "Rosette", "path": "rosette.obj"},
            {"op": "set_material", "node_id": "leaves", "material": "Light"},
            {"op": "set_mesh", "node_id": "leaves", "mesh": "Rosette"},
        ],
    )
    added, _, chosen = result["operations"]
    assert added == {
        "op": "add_mesh",
        "mesh_id": 3,
        "name": "Rosette",
        "vertices": 27,
        "triangles": 24,
    }
    assert chosen["property"] == "Leaves:Type:0:Mesh" and chosen["attached_to_material_id"] == 1
    assert result["graph"]["meshes"] == [{"id": 3, "name": "Rosette"}]
    assert [m["mesh_ids"] for m in result["graph"]["materials"]] == [[3], []]

    saved = SpeedTreeGraph.load(tmp_path / "out.spm")
    assert saved.get_property("leaves", "Leaves:Type:0:Mesh") == "3"
    mesh = saved.root.find("Assets/Mesh")
    data = mesh.find("EmbeddedData_v7")
    assert mesh.findtext("Embedded") == "true" and not mesh.findtext("Filename")
    floats = decode(mesh, "Vertices", "f")
    assert len(floats) == 27 * 37 and int(data.get("NumVertices")) == 27
    assert floats[16:19] == (1.0, 1.0, 1.0) and floats[12:14] == floats[19:21]  # colour, UV twice
    indices, quads = decode(mesh, "Indices", "i"), decode(mesh, "QuadIndices", "i")
    assert len(indices) == 72 == int(data.get("NumIndices")) and max(indices) == 26
    assert len(quads) == 96 == int(data.get("NumQuadIndices"))
    low_y, high_y = decode(mesh, "Extents", "f")[1], decode(mesh, "Extents", "f")[4]
    assert low_y == pytest.approx(0, abs=1e-6) and high_y > 0.3


def test_material_set_mixes_members_and_carries_the_mesh_for_them(project, tmp_path):
    result = edit_graph(
        project,
        tmp_path / "out.spm",
        [
            {"op": "add_mesh", "name": "Rosette", "path": str(tmp_path / "rosette.obj")},
            {
                "op": "add_material_set",
                "name": "Foliage",
                "members": ["Light", {"material": "Dark", "weight": 2.5}],
            },
            {"op": "set_material", "node_id": "leaves", "material": "Foliage"},
            {"op": "set_mesh", "node_id": "leaves", "mesh": "Rosette"},
        ],
    )
    foliage = result["graph"]["materials"][2]
    assert foliage["name"] == "Foliage" and foliage["set_member_ids"] == [1, 2]
    saved = SpeedTreeGraph.load(tmp_path / "out.spm")
    group = saved.root.find("Assets/Material_v8[@Name='Foliage']")
    assert group.findtext("IsGroup") == "true"
    assert [m.findtext("Weight") for m in group.findall("Members/Member")] == ["1.0", "2.5"]
    # A generator using a set cannot name a mesh: it draws each member's own.
    assert saved.get_property("leaves", "Leaves:Type:0:Mesh") == "-10"
    assert [m.findtext("CutoutMeshID") for m in saved.root.findall("Assets/Material_v8")[:2]] == [
        "3",
        "3",
    ]


def test_choosing_the_material_after_the_mesh_keeps_the_mesh_usable(project, tmp_path):
    result = edit_graph(
        project,
        tmp_path / "out.spm",
        [
            {"op": "add_mesh", "name": "Rosette", "path": "rosette.obj"},
            {"op": "set_material", "node_id": "leaves", "material": "Light"},
            {"op": "set_mesh", "node_id": "leaves", "mesh": "Rosette"},
            {"op": "set_material", "node_id": "leaves", "material": "Dark"},
            {"op": "set_mesh", "node_id": "leaves", "mesh": -10},
        ],
    )
    assert [m["mesh_ids"] for m in result["graph"]["materials"]] == [[3], [3]]
    saved = SpeedTreeGraph.load(tmp_path / "out.spm")
    assert saved.get_property("leaves", "Leaves:Type:0:Mesh") == "-10"


@pytest.mark.parametrize(
    "operations",
    [
        [{"op": "add_mesh", "name": "M", "path": "missing.obj"}],
        [{"op": "add_mesh", "name": "M", "path": "tree.spm"}],
        [{"op": "add_mesh", "name": "M", "path": "empty.obj"}],
        [{"op": "add_mesh", "name": "M", "path": "rosette.obj"}] * 2,
        [{"op": "set_mesh", "node_id": "leaves", "mesh": "Nope"}],
        [{"op": "set_mesh", "node_id": "leaves", "mesh": 99}],
        [
            {"op": "add_mesh", "name": "M", "path": "rosette.obj"},
            {"op": "set_mesh", "node_id": "trunk", "mesh": "M"},
        ],
        [
            {"op": "add_mesh", "name": "M", "path": "rosette.obj"},
            {"op": "set_mesh", "node_id": "leaves", "mesh": "M"},
        ],
        [{"op": "add_material_set", "name": "S", "members": ["Light"]}],
        [{"op": "add_material_set", "name": "S", "members": ["Light", "Light"]}],
        [{"op": "add_material_set", "name": "S", "members": ["Light", "Nope"]}],
        [{"op": "add_material_set", "name": "Light", "members": ["Light", "Dark"]}],
        [
            {
                "op": "add_material_set",
                "name": "S",
                "members": ["Light", {"material": "Dark", "weight": 0}],
            }
        ],
        [
            {"op": "add_material_set", "name": "S", "members": ["Light", "Dark"]},
            {"op": "add_material_set", "name": "T", "members": ["Light", "S"]},
        ],
    ],
)
def test_invalid_mesh_and_set_operations_change_nothing(project, operations):
    (project.parent / "empty.obj").write_text("v 0 0 0\n", encoding="ascii")
    graph = SpeedTreeGraph.load(project)
    before = graph.to_bytes()
    with pytest.raises(GraphError):
        graph.apply(operations)
    assert graph.to_bytes() == before


def test_obj_reader_handles_quads_polygons_and_missing_normals(tmp_path):
    path = tmp_path / "shape.obj"
    path.write_text(
        "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 0.5 2 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
        "f 1/1 2/2 3/3 4/4\nf -5/1 -4/2 -3/3 -2/4 -1/4\n",
        encoding="ascii",
    )
    vertices, polygons = read_obj(path)
    assert polygons[0] == (0, 1, 2, 3) and len(polygons) == 4  # the pentagon is fanned
    assert len(vertices) == 5 and all(normal is None for _, _, normal in vertices)
