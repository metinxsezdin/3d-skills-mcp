from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

from dcc_mcp_speedtree import live


@skill_entry
def main(process_id=None, path=None, discard_unsaved=False, settle_seconds=3.0, **_kwargs):
    try:
        result = live.revert(process_id, path, discard_unsaved, settle_seconds)
    except live.LiveError as exc:
        payload = dict(exc.payload)
        error = payload.pop("error")
        payload.pop("message")
        return skill_error(str(exc), error, **payload)
    return skill_success("Project reloaded from disk in the Modeler.", **result)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
