"""Refresh live-linked layers now instead of waiting for the next poll."""

from __future__ import annotations

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_substance3d_painter.live_link import get_live_links


@skill_entry
def main(name: str | None = None, force: bool = False, **_kwargs):
    import substance_painter.project as project  # Lazy: Painter host only.

    if not project.is_open():
        return skill_error("No Painter project is open", "project.is_open() returned False")
    links = get_live_links()
    try:
        results = links.refresh(name, force=bool(force))
    except KeyError as exc:
        return skill_error("Unknown live texture link", str(exc))
    errors = [item for item in results if item["action"] == "error"]
    if errors:
        return skill_error("Some live textures failed to refresh", errors[0].get("error", ""), events=results)
    refreshed = sum(1 for item in results if item["action"] == "refreshed")
    return skill_success(f"Refreshed {refreshed} texture(s)", events=results, generation=links.generation)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
