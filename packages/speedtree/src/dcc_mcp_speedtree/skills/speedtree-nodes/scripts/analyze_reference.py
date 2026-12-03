from dcc_mcp_core.skill import skill_entry, skill_success

from dcc_mcp_speedtree.node_tools import analyze_reference


@skill_entry
def main(views, tree_height=22.0, **_kwargs):
    result = analyze_reference(views, tree_height)
    return skill_success("Read the reference drawing.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
