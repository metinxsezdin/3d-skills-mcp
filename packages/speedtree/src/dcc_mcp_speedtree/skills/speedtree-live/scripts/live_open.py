from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_speedtree import live


@skill_entry
def main(path, timeout_seconds=180, visible=False, background=False, **_kwargs):
    try:
        result = live.open_document(
            path, timeout_seconds, background=background, hidden=not visible
        )
    except live.LiveError as exc:
        payload = dict(exc.payload)
        error = payload.pop("error")
        payload.pop("message")
        return skill_error(str(exc), error, **payload)
    return skill_success("Modeler started on the project.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
