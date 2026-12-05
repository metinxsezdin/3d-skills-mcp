from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_speedtree.leaf_mesh import create_leaf_mesh

SHAPE = ("leaves", "length", "width", "spread", "droop", "fold", "point", "segments", "rings")


@skill_entry
def main(output_path, **shape):
    try:
        result = create_leaf_mesh(output_path, **{k: v for k, v in shape.items() if k in SHAPE})
    except (ValueError, OSError) as exc:
        return skill_error(str(exc), "invalid_leaf_mesh")
    return skill_success("Leaf mesh written; embed it with the add_mesh operation.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
