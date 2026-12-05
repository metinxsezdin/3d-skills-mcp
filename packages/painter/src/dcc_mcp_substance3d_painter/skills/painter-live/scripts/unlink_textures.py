"""Stop refreshing a live-linked layer. The layer and its current textures stay."""

from __future__ import annotations

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_substance3d_painter.live_link import get_live_links


@skill_entry
def main(name: str | None = None, all: bool = False, **_kwargs):  # noqa: A002 - tool argument name.
    if (name is None) == (not all):
        return skill_error("Give either name or all=true", "INVALID_UNLINK_TARGET")
    links = get_live_links()
    try:
        removed = links.unlink(None if all else str(name))
    except KeyError as exc:
        return skill_error("Unknown live texture link", str(exc))
    return skill_success(f"Unlinked {len(removed)} live texture link(s)", unlinked=removed)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
