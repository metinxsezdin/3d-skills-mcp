import pytest

pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")

from dcc_mcp_speedtree.graph import GraphError  # noqa: E402
from dcc_mcp_speedtree.node_tools import compare_to_reference  # noqa: E402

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
