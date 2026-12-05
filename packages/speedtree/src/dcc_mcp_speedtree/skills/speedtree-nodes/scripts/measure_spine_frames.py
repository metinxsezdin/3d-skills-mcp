from dcc_mcp_core.skill import skill_entry, skill_success

from dcc_mcp_speedtree.node_tools import measure_spine_frames


@skill_entry
def main(source_path, node_ids, **_kwargs):
    result = measure_spine_frames(source_path, node_ids)
    return skill_success("Measured the hand-drawn start frames from the probe leaves.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
