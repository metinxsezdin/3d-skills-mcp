from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_speedtree.textures import create_texture

OPTIONS = (
    "accent",
    "highlight",
    "width",
    "height",
    "seed",
    "density",
    "waviness",
    "vein_width",
    "normal_path",
    "normal_strength",
    "profile",
)


@skill_entry
def main(output_path, kind, base, **options):
    try:
        result = create_texture(
            output_path, kind, base, **{k: v for k, v in options.items() if k in OPTIONS}
        )
    except (ValueError, OSError) as exc:
        return skill_error(str(exc), "invalid_texture")
    return skill_success("Texture written; use it in an add_material operation.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
