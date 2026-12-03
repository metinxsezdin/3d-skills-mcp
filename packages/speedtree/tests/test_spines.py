import base64
import gzip
import math
import random
import struct
import xml.etree.ElementTree as ET

import pytest

from dcc_mcp_speedtree import spines
from dcc_mcp_speedtree.graph import GraphError
from dcc_mcp_speedtree.node_tools import edit_graph, measure_spine_frames


def node(generator, name, extra="<m_bAllowForces>true</m_bAllowForces>"):
    return (
        f'<Node Type="Branch"><GeneratorGUID>{generator}</GeneratorGUID>'
        f"<Name>{name}</Name><Extra>{extra}</Extra><Properties /></Node>"
    )


def at(prefix, p):
    return f"{prefix}_node_(X:{p[0]:.6f}, Y:{p[1]:.6f}, Z:{p[2]:.6f})"


def project(path, nodes):
    xml = (
        '<SpeedTree Version="8"><Generators>'
        '<Generator Type="Tree"><GUID>root</GUID><Name>Tree</Name><Properties /></Generator>'
        '<Generator Type="Branch"><GUID>limb</GUID><Name>Limb</Name><Properties /></Generator>'
        '<Generator Type="Leaf"><GUID>probe</GUID><Name>Probe Limb</Name><Properties />'
        "</Generator></Generators>"
        "<Links><Link><SourceGUID>root</SourceGUID><TargetGUID>limb</TargetGUID><GUID>l1</GUID></Link>"
        "<Link><SourceGUID>limb</SourceGUID><TargetGUID>probe</TargetGUID><GUID>l2</GUID></Link></Links>"
        f"<Nodes>{nodes}</Nodes></SpeedTree>"
    )
    path.write_bytes(gzip.compress(xml.encode()))
    return path


def floats(text):
    raw = base64.b64decode(text)
    values = struct.unpack(f"<{len(raw) // 4}f", raw)
    return [values[i : i + 3] for i in range(0, len(values), 3)]


def hand_drawn(path):
    root = ET.fromstring(gzip.decompress(path.read_bytes()))
    limb = next(n for n in root.iter("Node") if n.findtext("GeneratorGUID") == "limb")
    return limb.find("Extra")


ROLL = ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))  # local x = world +Y


def test_catmull_rom_controls_pass_through_every_point():
    points = [(0, 0, 0), (1, 2, 0), (3, 2, 1), (4, 0, 2)]
    controls = spines.bezier_controls(points)
    assert len(controls) == 3 * (len(points) - 1) + 1
    assert [controls[3 * i] for i in range(len(points))] == [tuple(map(float, p)) for p in points]


def test_draw_spine_writes_the_curve_in_the_node_frame(tmp_path):
    start = (1.0, 2.0, 3.0)
    source = project(tmp_path / "a.spm", node("limb", at("Limb", start)))
    world = [[1.5, 2.0, 3.0], [1.0, 5.0, 4.0], [0.0, 8.0, 6.0]]
    receipt = edit_graph(
        source,
        tmp_path / "b.spm",
        [{"op": "draw_spine", "node_id": "Limb", "points": world, "frame": ROLL, "percent": 0.4}],
    )["operations"][0]
    assert receipt["control_points"] == 7 and receipt["start"] == list(start)

    extra = hand_drawn(tmp_path / "b.spm")
    block = extra.find("HandDrawn")
    local = floats(block.findtext("TransformedControlPoints"))
    back = [
        tuple(start[j] + sum(q[i] * ROLL[i][j] for i in range(3)) for j in range(3)) for q in local
    ]
    # the traced start moves onto the node's start; the shift fades out at the tip
    assert back[0] == pytest.approx(start, abs=1e-5)
    assert back[-1] == pytest.approx(world[-1], abs=1e-5)
    assert back[3] == pytest.approx((1.0 - 0.5 * 0.25, 5.0, 4.0), abs=1e-5)
    assert block.findtext("m_fAbsoluteStartPercent") == "0.4"
    assert extra.findtext("m_bAllowForces") == "false"


def test_probe_draws_the_three_legged_curve(tmp_path):
    source = project(tmp_path / "a.spm", node("limb", at("Limb", (0, 0, 0))))
    edit_graph(source, tmp_path / "b.spm", [{"op": "draw_spine", "node_id": "Limb", "probe": True}])
    block = hand_drawn(tmp_path / "b.spm").find("HandDrawn")
    drawn = [c for q in floats(block.findtext("TransformedControlPoints")) for c in q]
    assert drawn == pytest.approx([c for q in spines.PROBE for c in q])


@pytest.mark.parametrize(
    "op, nodes",
    [
        ({"op": "draw_spine", "node_id": "Limb", "probe": True}, ""),
        (
            {"op": "draw_spine", "node_id": "Limb", "probe": True},
            node("limb", at("Limb", (0, 0, 0))) + node("limb", at("Limb", (1, 0, 0))),
        ),
        ({"op": "draw_spine", "node_id": "Limb", "points": [[0, 0, 0]]}, None),
        (
            {
                "op": "draw_spine",
                "node_id": "Limb",
                "points": [[0, 0, 0], [1, 1, 1]],
                "frame": [[1, 0, 0], [1, 0, 0], [0, 0, 1]],
            },
            None,
        ),
        ({"op": "draw_spine", "node_id": "Limb", "probe": True, "points": [[0, 0, 0]] * 2}, None),
        ({"op": "draw_spine", "node_id": "Limb", "probe": True, "percent": 2}, None),
    ],
)
def test_invalid_spines_are_rejected(tmp_path, op, nodes):
    if nodes is None:
        nodes = node("limb", at("Limb", (0, 0, 0)))
    with pytest.raises(GraphError):
        edit_graph(project(tmp_path / "a.spm", nodes), tmp_path / "b.spm", [op])


def test_measure_recovers_the_frame_from_probe_leaves(tmp_path):
    rng = random.Random(5)
    frame = spines._random_rotation(rng)
    start = (2.0, -1.0, 7.5)
    corners = spines._polyline(spines.PROBE)
    leaves = []
    for k in range(40):  # 40 leaves evenly along the probe, as the Modeler places them
        s = k / 39 * (len(corners) - 1)
        i = min(int(s), len(corners) - 2)
        a, b = corners[i], corners[i + 1]
        local = tuple(a[j] + (b[j] - a[j]) * (s - i) for j in range(3))
        world = tuple(start[j] + sum(local[m] * frame[m][j] for m in range(3)) for j in range(3))
        leaves.append(node("probe", at("Probe Limb", world)))
    source = project(tmp_path / "a.spm", node("limb", at("Limb", start)) + "".join(leaves))

    result = measure_spine_frames(source, ["Limb"])
    [measured] = result["frames"]
    assert measured["name"] == "Limb" and measured["probe_leaves"] == 40
    assert measured["error"] < 0.05
    flat = [v for row in measured["frame"] for v in row]
    assert flat == pytest.approx([v for row in frame for v in row], abs=1e-3)
    assert measured["start"] == pytest.approx(start)
    det = sum(
        frame[0][i]
        * (
            frame[1][(i + 1) % 3] * frame[2][(i + 2) % 3]
            - frame[1][(i + 2) % 3] * frame[2][(i + 1) % 3]
        )
        for i in range(3)
    )
    assert math.isclose(det, 1.0, abs_tol=1e-9)


def test_measure_needs_probe_leaves(tmp_path):
    source = project(tmp_path / "a.spm", node("limb", at("Limb", (0, 0, 0))))
    with pytest.raises(GraphError, match="probe leaves"):
        measure_spine_frames(source, ["Limb"])


def probe_leaves(generator, prefix, start, frame, count=40):
    corners = spines._polyline(spines.PROBE)
    out = []
    for k in range(count):
        s = k / (count - 1) * (len(corners) - 1)
        i = min(int(s), len(corners) - 2)
        a, b = corners[i], corners[i + 1]
        local = tuple(a[j] + (b[j] - a[j]) * (s - i) for j in range(3))
        world = tuple(start[j] + sum(local[m] * frame[m][j] for m in range(3)) for j in range(3))
        out.append(node(generator, at(prefix, world)))
    return "".join(out)


def test_a_badly_probed_branch_takes_its_roll_from_a_sibling(tmp_path):
    turn = math.radians(30)
    rolled = (
        (math.cos(turn), math.sin(turn), 0.0),
        (-math.sin(turn), math.cos(turn), 0.0),
        (0.0, 0.0, 1.0),
    )
    generators = "".join(
        f'<Generator Type="{kind}"><GUID>{guid}</GUID><Name>{name}</Name><Properties /></Generator>'
        for kind, guid, name in (
            ("Tree", "root", "Tree"),
            ("Branch", "trunk", "Trunk"),
            ("Branch", "limb", "Limb"),
            ("Branch", "foot", "Root"),
            ("Leaf", "pl", "Probe Limb"),
            ("Leaf", "pr", "Probe Root"),
        )
    )
    links = "".join(
        f"<Link><SourceGUID>{a}</SourceGUID><TargetGUID>{b}</TargetGUID><GUID>k{i}</GUID></Link>"
        for i, (a, b) in enumerate(
            [
                ("root", "trunk"),
                ("trunk", "limb"),
                ("trunk", "foot"),
                ("limb", "pl"),
                ("foot", "pr"),
            ]
        )
    )
    rng = random.Random(1)
    scattered = "".join(  # a root probe that hit the ground: leaves anywhere
        node("pr", at("Probe Root", (rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(0, 1))))
        for _ in range(40)
    )
    nodes = (
        node("trunk", at("Trunk", (0, 0, 0)))
        + node("limb", at("Limb", (0, 0, 5)))
        + node("foot", at("Root", (0, 0, 1)))
        + probe_leaves("pl", "Probe Limb", (0, 0, 5), rolled)
        + scattered
    )
    source = tmp_path / "a.spm"
    source.write_bytes(
        gzip.compress(
            f'<SpeedTree Version="8"><Generators>{generators}</Generators><Links>{links}</Links>'
            f"<Nodes>{nodes}</Nodes></SpeedTree>".encode()
        )
    )
    drawn = tmp_path / "b.spm"  # the trunk's spine: straight up, start frame = world axes
    edit_graph(
        source, drawn, [{"op": "draw_spine", "node_id": "Trunk", "points": [[0, 0, 0], [0, 0, 10]]}]
    )

    frames = {f["name"]: f for f in measure_spine_frames(drawn, ["Limb", "Root"])["frames"]}
    assert frames["Limb"]["method"] == "probe" and frames["Limb"]["error"] < 0.05
    assert frames["Root"]["method"] == "sibling:Limb"
    flat = [v for row in frames["Root"]["frame"] for v in row]
    assert flat == pytest.approx([v for row in rolled for v in row], abs=2e-3)
