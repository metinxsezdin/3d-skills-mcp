"""Compare Modeler captures of a tree with a reference drawing (front and side).

Each view is cut to the tree, scaled so both trees have the same height, and placed
with the trunk's foot on the same point. Then it reports how well the silhouettes
overlap (IoU for the whole tree, the bark and the foliage), how far the extents
differ, the trunk's width and centre at several heights, and the median colour of
bark and of light, mid and dark leaves. Images written: overlay (render over the
reference with the reference's outlines), difference map (yellow = both, red =
reference only, blue = render only) and a side-by-side strip.

Needs Pillow and numpy (``pip install dcc-mcp-speedtree[compare]``).
"""

from __future__ import annotations

from pathlib import Path

CANVAS = (640, 520)
FOOT = (320, 490)
HEIGHT = 440
TRUNK_LEVELS = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3)


class ReferenceError(ValueError):
    pass


def _libraries():
    try:
        import numpy as np
        from PIL import Image, ImageFilter
    except ImportError as exc:  # optional extra
        raise ReferenceError(
            "Comparing images needs Pillow and numpy: pip install dcc-mcp-speedtree[compare]"
        ) from exc
    return np, Image, ImageFilter


def _load(path, box=None):
    np, Image, _ = _libraries()
    path = Path(path)
    if not path.is_file():
        raise ReferenceError(f"Image not found: {path}")
    image = Image.open(path).convert("RGB")
    if box is not None:
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            raise ReferenceError("crop must be [left, top, right, bottom]")
        image = image.crop(tuple(int(v) for v in box))
    return np.asarray(image)


def _background(rgb):
    """The most common colour: a drawing or viewport is mostly background, and its
    edges can carry frames or borders of another colour."""
    np, _, _ = _libraries()
    sample = rgb[::4, ::4].reshape(-1, 3).astype(np.int32) // 4
    keys = sample[:, 0] * 4096 + sample[:, 1] * 64 + sample[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    key = int(values[np.argmax(counts)])
    return np.array([key // 4096, key // 64 % 64, key % 64]) * 4 + 2


def _masks(rgb, background):
    """tree, bark, foliage, and the leaf classes light / mid / dark."""
    np, _, _ = _libraries()
    a = rgb.astype(np.int32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    tree = np.abs(a - background).max(axis=2) > 24
    foliage = tree & (g > r + 4)
    bark = tree & (r > g + 8)
    leaf = tree & (g >= r - 4) & (g > b + 15)
    s = r + g
    return {
        "tree": tree,
        "bark": bark,
        "foliage": foliage,
        "leaf_light": leaf & (s > 330),
        "leaf_mid": leaf & (s <= 330) & (s > 230),
        "leaf_dark": leaf & (s <= 230),
    }


def _clean(mask, grow=5):
    np, Image, ImageFilter = _libraries()
    image = Image.fromarray((mask * 255).astype(np.uint8))
    image = image.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(grow))
    return np.asarray(image) > 127


def _place(rgb):
    """The view scaled to HEIGHT and shifted so its trunk foot sits on FOOT."""
    np, Image, _ = _libraries()
    background = _background(rgb)
    masks = _masks(rgb, background)
    tree, bark = _clean(masks["tree"]), _clean(masks["bark"], 3)
    rows = np.where(tree.any(axis=1))[0]
    bark_rows = np.where(bark.any(axis=1))[0]
    if len(rows) == 0 or len(bark_rows) == 0:
        raise ReferenceError("No tree (or no bark) found against the background")
    top, foot_y = rows[0], bark_rows[-1]
    band = bark[int(foot_y - 0.10 * (foot_y - top)) : int(foot_y - 0.04 * (foot_y - top)) + 1]
    columns = np.where(band)[1]
    foot_x = float(np.median(columns)) if len(columns) else float(np.median(np.where(bark)[1]))
    scale = HEIGHT / max(foot_y - top, 1)
    image = Image.fromarray(rgb)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    fill = tuple(int(v) for v in background)
    canvas = Image.new("RGB", CANVAS, fill)
    canvas.paste(image, (round(FOOT[0] - foot_x * scale), round(FOOT[1] - foot_y * scale)))
    return np.asarray(canvas), np.array(fill)


def _iou(a, b):
    return float((a & b).sum() / max((a | b).sum(), 1))


def _extent(mask):
    np, _, _ = _libraries()
    cols, rows = np.where(mask.any(axis=0))[0], np.where(mask.any(axis=1))[0]
    if len(cols) == 0:
        return None
    return {
        "left": round(float(cols[0] - FOOT[0]) / HEIGHT, 3),
        "right": round(float(cols[-1] - FOOT[0]) / HEIGHT, 3),
        "top": round(float(FOOT[1] - rows[0]) / HEIGHT, 3),
    }


def _trunk(bark):
    """Trunk left/right edge and width at fractions of the tree height (tree heights)."""
    np, _, _ = _libraries()
    out = {}
    for level in TRUNK_LEVELS:
        y = int(FOOT[1] - level * HEIGHT)
        xs = np.where(bark[y])[0]
        if len(xs) == 0:
            continue
        runs = np.split(xs, np.where(np.diff(xs) > 3)[0] + 1)
        run = min(
            runs,
            key=lambda r: (
                0 if r[0] <= FOOT[0] <= r[-1] else min(abs(r[0] - FOOT[0]), abs(r[-1] - FOOT[0]))
            ),
        )
        out[str(level)] = {
            "left": round(float(run[0] - FOOT[0]) / HEIGHT, 3),
            "right": round(float(run[-1] - FOOT[0]) / HEIGHT, 3),
            "width": round(float(run[-1] - run[0]) / HEIGHT, 3),
        }
    return out


def _colours(rgb, masks):
    np, _, _ = _libraries()
    out = {}
    for name in ("bark", "leaf_light", "leaf_mid", "leaf_dark"):
        pixels = rgb[masks[name]]
        if len(pixels):
            out[name] = {
                "median": [int(v) for v in np.median(pixels, axis=0)],
                "share": round(float(masks[name].sum() / max(masks["tree"].sum(), 1)), 3),
            }
    return out


def _outline(mask):
    np, Image, ImageFilter = _libraries()
    grown = (
        np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5)))
        > 127
    )
    return grown & ~mask


def compare_views(views, output_dir, name="compare"):
    """views: [{"label", "reference", "reference_crop"?, "render", "render_crop"?}, ...]."""
    np, Image, _ = _libraries()
    if not isinstance(views, list) or not 1 <= len(views) <= 4:
        raise ReferenceError("Give 1..4 views")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    report, overlays, diffs, strips = [], [], [], []
    for view in views:
        want, want_bg = _place(_load(view["reference"], view.get("reference_crop")))
        got, got_bg = _place(_load(view["render"], view.get("render_crop")))
        wm, gm = _masks(want, want_bg), _masks(got, got_bg)
        clean = {k: (_clean(wm[k]), _clean(gm[k])) for k in ("tree", "bark", "foliage")}
        report.append(
            {
                "label": view.get("label", f"view {len(report) + 1}"),
                "iou": {k: round(_iou(*v), 3) for k, v in clean.items()},
                "extent": {
                    "reference": _extent(clean["tree"][0]),
                    "render": _extent(clean["tree"][1]),
                },
                "trunk": {
                    "reference": _trunk(clean["bark"][0]),
                    "render": _trunk(clean["bark"][1]),
                },
                "colours": {"reference": _colours(want, wm), "render": _colours(got, gm)},
            }
        )
        blend = (0.45 * want + 0.55 * got).astype(np.uint8)
        blend[_outline(clean["foliage"][0])] = (255, 255, 255)
        blend[_outline(clean["bark"][0])] = (255, 0, 0)
        overlays.append(np.concatenate([want, blend], axis=0))
        w, g = clean["tree"]
        diff = np.full(w.shape + (3,), 235, np.uint8)
        diff[w & g], diff[w & ~g], diff[~w & g] = (230, 200, 40), (220, 40, 40), (40, 90, 220)
        diffs.append(diff)
        strips += [want, got]
    paths = {}
    for key, panels, axis in (
        ("overlay", overlays, 1),
        ("diff", diffs, 1),
        ("side_by_side", strips, 1),
    ):
        path = output / f"{name}_{key}.png"
        Image.fromarray(np.concatenate(panels, axis=axis)).save(path)
        paths[key] = str(path)
    return {"views": report, "images": paths}
