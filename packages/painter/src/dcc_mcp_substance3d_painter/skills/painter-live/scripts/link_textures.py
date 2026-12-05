"""Bind texture files to a Painter fill layer and keep the layer in step with them."""

from __future__ import annotations

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_substance3d_painter.live_link import canonical_channel, get_live_links, validate_texture_path
from dcc_mcp_substance3d_painter.painter_state import resolve_stack


@skill_entry
def main(
    name: str,
    maps: dict,
    layer_uid: int | None = None,
    texture_set: str | None = None,
    stack: str | None = None,
    interval_ms: int | None = None,
    **_kwargs,
):
    try:
        if not isinstance(maps, dict) or not maps:
            raise ValueError("maps must map at least one channel to a texture file")
        files = {}
        for channel, path in maps.items():
            key = canonical_channel(channel)
            if key in files:
                raise ValueError(f"channel {key} is given more than once")
            files[key] = validate_texture_path(path)
    except (TypeError, ValueError) as exc:
        return skill_error("Invalid live texture maps", str(exc))

    import substance_painter.layerstack as layerstack  # Lazy: Painter host only.
    import substance_painter.project as project
    import substance_painter.textureset as textureset

    if not project.is_open():
        return skill_error("No Painter project is open", "project.is_open() returned False")
    links = get_live_links()
    try:
        if interval_ms is not None:
            links.set_interval(int(interval_ms))
        for channel in files:
            links.host.channel(channel)
    except (TypeError, ValueError) as exc:
        return skill_error("Invalid live link settings", str(exc))

    created = False
    if layer_uid is None:
        try:
            target = resolve_stack(textureset, texture_set, stack)
        except (RuntimeError, ValueError) as exc:
            return skill_error("Painter texture-set stack not found", str(exc))
        layer = layerstack.insert_fill(layerstack.InsertPosition.from_textureset_stack(target))
        layer.set_name(str(name))
        layer_uid = int(layer.uid())
        created = True
    try:
        link = links.link(str(name), int(layer_uid), files)
    except (KeyError, RuntimeError, TypeError, ValueError) as exc:
        return skill_error("Live texture link failed", str(exc), layer_uid=int(layer_uid), created_layer=created)
    status = links.status(events=0)
    return skill_success(
        "Linked texture files to the Painter layer; it refreshes when they change",
        layer_uid=int(layer_uid),
        created_layer=created,
        link=link.to_dict(),
        watching=status["watching"],
        interval_ms=status["interval_ms"],
    )


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
