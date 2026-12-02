from dcc_mcp_core.skill import skill_entry, skill_success

from dcc_mcp_speedtree.node_tools import create_project


@skill_entry
def main(output_path, template="Games/Blank", speedtree_root=None, **_kwargs):
    result = create_project(output_path, template, speedtree_root)
    return skill_success("New project created from the installed template.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
