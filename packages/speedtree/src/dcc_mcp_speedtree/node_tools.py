"""Typed file-authoring entry points shared by the packaged node tools."""

from __future__ import annotations

from pathlib import Path

from . import graph_assets, graph_view, spines
from .graph import GraphError, SpeedTreeGraph


def inspect_graph(source_path):
    graph = SpeedTreeGraph.load(source_path)
    return {**graph.inspect(), **graph_assets.describe(graph)}


def inspect_nodes(source_path):
    """Where the Modeler placed each generator's nodes; needs a Modeler-saved project."""
    graph = SpeedTreeGraph.load(source_path)
    generators = graph_view.node_positions(graph)
    return {
        "source_sha256": graph.source_hash,
        "generators": generators,
        "generated": bool(generators),
        "live_probe_performed": False,
    }


def measure_spine_frames(source_path, node_ids):
    """Fit each listed generator's hand-drawn start frame from its probe leaves."""
    if not isinstance(node_ids, list) or not 1 <= len(node_ids) <= 64:
        raise GraphError("node_ids must list 1..64 generators")
    graph = SpeedTreeGraph.load(source_path)
    frames = spines.measure_frames(graph, [graph.resolve(n) for n in node_ids])
    return {
        "source_sha256": graph.source_hash,
        "frames": frames,
        "worst_error": max(f["error"] for f in frames),
        "live_probe_performed": False,
    }


def inspect_properties(source_path, node_id, query=None):
    """Read a generator's properties; ``query`` keeps names containing every word."""
    graph = SpeedTreeGraph.load(source_path)
    node_id = graph.resolve(node_id)
    properties = graph.properties(node_id)
    total = len(properties)
    if query is not None:
        if not isinstance(query, str) or not query.strip():
            raise GraphError("query must be a nonempty string")
        words = query.casefold().split()
        properties = [p for p in properties if all(w in p["name"].casefold() for w in words)]
    return {
        "node_id": node_id,
        "source_sha256": graph.source_hash,
        "properties": properties,
        "matched": len(properties),
        "total": total,
        "live_probe_performed": False,
    }


def _speedtree_root(speedtree_root=None):
    if speedtree_root is not None:
        return Path(speedtree_root).expanduser().resolve(strict=True)
    from .export import modeler_executable

    return modeler_executable().parents[1]


def create_project(output_path, template="Games/Blank", speedtree_root=None):
    """Start a new project from an installed tree template (an empty tree by default)."""
    root = _speedtree_root(speedtree_root)
    folder = (root / "tree_templates").resolve()
    available = sorted(
        p.relative_to(folder).with_suffix("").as_posix() for p in folder.rglob("*.spm")
    )
    if not isinstance(template, str) or template not in available:
        raise GraphError(f"Unknown tree template: {template}; available: {available}")
    graph = SpeedTreeGraph.load(folder / (template + ".spm"))
    textures = graph.rebase_texture_paths(output_path)
    saved = graph.save(output_path)
    readback = SpeedTreeGraph.load(output_path)
    return {
        "output": saved,
        "template": template,
        "texture_references": textures,
        "graph": {**readback.inspect(), **graph_assets.describe(readback)},
        "generator_templates": discover_templates(root)["count"],
    }


def edit_graph(source_path, output_path, operations):
    graph = SpeedTreeGraph.load(source_path)
    receipts = graph.apply(operations)
    textures = graph.rebase_texture_paths(output_path)
    saved = graph.save(output_path)
    readback = SpeedTreeGraph.load(output_path)
    return {
        "output": saved,
        "operations": receipts,
        "texture_references": textures,
        "graph": {**readback.inspect(), **graph_assets.describe(readback)},
        "source_modified": False,
        "live_probe_performed": False,
    }


def discover_templates(speedtree_root):
    root = Path(speedtree_root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Expected the installed SpeedTree content directory")
    result = []
    for folder, suffix in (("templates", ".stt"), ("tree_templates", ".spm")):
        for path in sorted((root / folder).rglob("*")):
            if path.suffix.lower() == suffix and path.is_file():
                result.append(
                    {
                        "path": str(path),
                        "relative_path": path.relative_to(root).as_posix(),
                        "kind": "generator" if suffix == ".stt" else "project",
                    }
                )
    return {"templates": result, "count": len(result), "mutated": False}


def inspect_authoring_catalog(speedtree_root):
    """Report the actual installed generator/property surface, including failures."""
    templates = discover_templates(speedtree_root)["templates"]
    types, failures = {}, []
    inspected = 0
    for item in templates:
        if item["kind"] != "generator":
            continue
        try:
            graph = SpeedTreeGraph.load(item["path"])
            for generator in graph.inspect()["generators"]:
                entry = types.setdefault(generator["type"], {"templates": [], "properties": set()})
                entry["templates"].append(item["relative_path"])
                entry["properties"].update(p["name"] for p in graph.properties(generator["id"]))
            inspected += 1
        except (ValueError, OSError) as exc:
            failures.append({"template": item["relative_path"], "error": str(exc)})
    return {
        "schema": "speedtree.authoring-catalog.v1",
        "inspected_templates": inspected,
        "generator_types": [
            {
                "type": kind,
                "templates": sorted(set(entry["templates"])),
                "property_names": sorted(entry["properties"]),
                "property_count": len(entry["properties"]),
            }
            for kind, entry in sorted(types.items())
        ],
        "failures": failures,
        "coverage": "serialized_generator_properties_only",
        "all_modeler_capabilities_exposed": False,
        "geometry_validation": "per_recipe_required",
        "live_probe_performed": False,
    }


def compare_to_reference(views, output_dir, name="compare"):
    """Overlay Modeler captures on a reference drawing; see reference.compare_views."""
    from .reference import ReferenceError, compare_views

    try:
        return compare_views(views, output_dir, name)
    except ReferenceError as exc:
        raise GraphError(str(exc)) from exc


def analyze_reference(views, tree_height=22.0):
    """Read a front/side reference drawing; see reference.analyze_views."""
    from .reference import ReferenceError, analyze_views

    try:
        return analyze_views(views, tree_height)
    except ReferenceError as exc:
        raise GraphError(str(exc)) from exc
