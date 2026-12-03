from dcc_mcp_core.skill import skill_entry, skill_success

from dcc_mcp_speedtree.node_tools import compare_to_reference


@skill_entry
def main(views, output_dir, name="compare", **_kwargs):
    result = compare_to_reference(views, output_dir, name)
    return skill_success("Compared the captures with the reference.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
