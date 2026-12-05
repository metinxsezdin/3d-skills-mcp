from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_speedtree import live


@skill_entry
def main(
    process_id=None,
    path=None,
    output_dir=None,
    discard_unsaved=False,
    settle_seconds=4.0,
    ambient_occlusion=False,
    **_kwargs,
):
    try:
        result = live.capture_views(
            path,
            process_id,
            output_dir,
            discard_unsaved,
            settle_seconds,
            ambient_occlusion=ambient_occlusion,
        )
    except live.LiveError as exc:
        payload = dict(exc.payload)
        error = payload.pop("error")
        payload.pop("message")
        return skill_error(str(exc), error, **payload)
    return skill_success("Captured the front and side views; the project is restored.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
