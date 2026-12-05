"""Report live texture links, the watcher state and recent refresh events."""

from __future__ import annotations

from dcc_mcp_core.skill import skill_entry, skill_success

from dcc_mcp_substance3d_painter.live_link import get_live_links


@skill_entry
def main(events: int = 20, **_kwargs):
    status = get_live_links().status(events=max(0, min(int(events), 200)))
    return skill_success(f"{len(status['links'])} live texture link(s)", **status)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
