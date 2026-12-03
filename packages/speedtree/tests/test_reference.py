import pytest

pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")

from dcc_mcp_speedtree.graph import GraphError  # noqa: E402
from dcc_mcp_speedtree.node_tools import analyze_reference, compare_to_reference  # noqa: E402

BACK = (156, 156, 156)


def tree(path, size, foot, height, crown=(90, 160, 40), offset=0):
    """A flat drawing: brown trunk standing on `foot`, a green disc for the crown."""
    image = Image.new("RGB", size, BACK)
    draw = ImageDraw.Draw(image)
    x, y = foot
    width = 0.12 * height
    draw.rectangle([x - width / 2, y - 0.55 * height, x + width / 2, y], fill=(110, 75, 45))
    r = 0.3 * height
    cx, cy = x + offset, y - height + r
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=crown)
    image.save(path)
    return str(path)


def test_the_same_tree_drawn_at_another_size_and_place_overlaps(tmp_path):
    reference = tree(tmp_path / "ref.png", (400, 400), (200, 380), 300)
    render = tree(tmp_path / "render.png", (900, 600), (300, 560), 480)
    result = compare_to_reference(
        [{"label": "front", "reference": reference, "render": render}], tmp_path / "out", "t"
    )
    [view] = result["views"]
    assert view["iou"]["tree"] > 0.9 and view["iou"]["bark"] > 0.8
    assert view["extent"]["reference"]["top"] == pytest.approx(1.0, abs=0.02)
    trunk = view["trunk"]["render"]["0.1"]
    assert trunk["width"] == pytest.approx(0.12, abs=0.02)
    assert view["colours"]["reference"]["leaf_mid"]["median"] == [90, 160, 40]
    for path in result["images"].values():
        assert Image.open(path).size[0] > 0


def test_a_crown_moved_sideways_overlaps_less(tmp_path):
    reference = tree(tmp_path / "ref.png", (400, 400), (200, 380), 300)
    moved = tree(tmp_path / "moved.png", (400, 400), (200, 380), 300, offset=60)
    same = compare_to_reference(
        [{"reference": reference, "render": reference}], tmp_path / "out", "a"
    )["views"][0]
    worse = compare_to_reference(
        [{"reference": reference, "render": moved}], tmp_path / "out", "b"
    )["views"][0]
    assert same["iou"]["tree"] == pytest.approx(1.0)
    assert worse["iou"]["foliage"] < 0.8


def test_a_crop_cuts_one_view_out_of_a_sheet(tmp_path):
    sheet = Image.new("RGB", (800, 400), BACK)
    sheet.paste(Image.open(tree(tmp_path / "a.png", (400, 400), (200, 380), 300)), (0, 0))
    sheet.save(tmp_path / "sheet.png")
    render = tree(tmp_path / "r.png", (400, 400), (200, 380), 300)
    view = compare_to_reference(
        [
            {
                "reference": str(tmp_path / "sheet.png"),
                "reference_crop": [0, 0, 400, 400],
                "render": render,
            }
        ],
        tmp_path / "out",
    )["views"][0]
    assert view["iou"]["tree"] == pytest.approx(1.0)


def test_missing_images_and_empty_views_are_errors(tmp_path):
    with pytest.raises(GraphError):
        compare_to_reference([{"reference": "nope.png", "render": "nope.png"}], tmp_path)
    blank = tmp_path / "blank.png"
    Image.new("RGB", (100, 100), BACK).save(blank)
    with pytest.raises(GraphError, match="No tree"):
        compare_to_reference([{"reference": str(blank), "render": str(blank)}], tmp_path)


def drawing(path, foot_x, lean, clumps, size=(400, 400)):
    """A trunk from (foot_x, 380) up to y 200, leaning `lean` px, then a limb fork;
    light star clusters at the given centres."""
    image = Image.new("RGB", size, BACK)
    draw = ImageDraw.Draw(image)
    for y in range(200, 381):
        t = (380 - y) / 180
        x = foot_x + lean * t
        draw.line([(x - 20, y), (x + 20, y)], fill=(110, 75, 45))
    draw.line([(foot_x + lean, 200), (foot_x + lean - 120, 140)], fill=(110, 75, 45), width=14)
    draw.line([(foot_x + lean, 200), (foot_x + lean + 120, 150)], fill=(110, 75, 45), width=14)
    for cx, cy in clumps:
        draw.ellipse([cx - 24, cy - 24, cx + 24, cy + 24], fill=(180, 180, 70))
    draw.ellipse([foot_x - 150, 40, foot_x + 150, 120], fill=(60, 75, 35))  # dark crown
    image.save(path)
    return str(path)


def test_analyze_reads_the_trunk_and_clusters_and_drafts_a_skeleton(tmp_path):
    front = drawing(tmp_path / "f.png", 200, 30, [(80, 140), (320, 150)])
    side = drawing(tmp_path / "s.png", 210, -40, [(90, 135), (330, 152)])
    result = analyze_reference(
        [{"label": "front", "reference": front}, {"label": "side", "reference": side}],
        tree_height=20,
    )
    read = result["views"]["front"]
    # measured a little above the ground (4..10% of the height), on a leaning trunk
    assert read["foot"][0] == pytest.approx(200, abs=6) and read["foot"][1] == 380
    xs = {y: x for x, y, _ in read["trunk"]}
    low, high = max(xs), min(xs)
    assert xs[low] < xs[high]  # leans right going up
    assert all(abs(w - 40) <= 3 for x, y, w in read["trunk"] if 260 < y < 360)
    assert 0.4 < read["trunk_fork_height"] < 0.55  # forks at y 200 of a tree 340 tall
    centres = sorted(tuple(c["centre"]) for c in read["clumps"])
    assert len(centres) == 2
    assert centres[0] == pytest.approx((80, 140), abs=6)
    draft = result["skeleton_draft"]
    assert draft["origin"]["front_x"] == pytest.approx(200, abs=6)
    assert draft["origin"]["units_per_px"] == pytest.approx(20 / read["height_px"], rel=0.05)
    assert len(draft["clumps"]) == 2
    left = min(draft["clumps"], key=lambda c: c["front"][0])
    assert left["side"][0] == pytest.approx(90, abs=6)  # paired by height


@pytest.mark.parametrize("lean", [25, -25])
def test_grooves_report_how_the_bark_lines_lean(tmp_path, lean):
    import math

    image = Image.new("RGB", (400, 400), BACK)
    draw = ImageDraw.Draw(image)
    draw.rectangle([170, 60, 230, 380], fill=(120, 82, 50))  # an upright trunk
    slope = math.tan(math.radians(lean))
    for k in range(-40, 40):  # dark grooves leaning `lean` degrees (right going up if +)
        x0 = 170 + k * 9
        draw.line([(x0, 380), (x0 + slope * 320, 60)], fill=(70, 45, 28), width=2)
    draw.rectangle([0, 0, 169, 400], fill=BACK)
    draw.rectangle([231, 0, 400, 400], fill=BACK)
    draw.ellipse([120, 20, 280, 90], fill=(90, 160, 40))
    image.save(tmp_path / "t.png")
    read = analyze_reference([{"reference": str(tmp_path / "t.png")}])["views"]["view 1"]
    angles = [g["angle"] for g in read["trunk_grooves"]]
    assert angles and all(abs(a - lean) < 4 for a in angles[:-1])  # top band meets the crown
    assert abs(angles[-1] - lean) < 8
