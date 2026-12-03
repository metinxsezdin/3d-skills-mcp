"""Live co-design with a running SpeedTree Modeler (Windows).

The Modeler has no scripting API, so the project file on disk is the source of
truth: an edit is written to the open project file and the Modeler is told to
``File > Revert to saved``. Menus are invoked through the accessibility tree;
nothing takes the foreground, the pointer or the keyboard.

What is and is not verified is stated in each result. The reload is confirmed by
the Modeler's own confirmation box closing after its affirmative button was
clicked; the screenshot taken afterwards is what the caller should look at.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
import time
import uuid
import zlib
from pathlib import Path

from .graph import GraphError, SpeedTreeGraph

OPEN_TIMEOUT_SECONDS = 180
_DIALOG_CLOSE_SECONDS = 15


class LiveError(RuntimeError):
    """A refused or failed live action; ``payload`` carries the structured reason."""

    def __init__(self, error, message, **fields):
        super().__init__(message)
        self.payload = {"error": error, "message": message, **fields}


def default_backend():
    if os.name != "nt":
        raise LiveError("unsupported_platform", "The live Modeler session requires Windows.")
    try:
        from .live_win import WindowsBackend
    except ImportError as exc:
        raise LiveError(
            "missing_dependency",
            "The live Modeler session needs the 'comtypes' package on Windows.",
        ) from exc
    return WindowsBackend()


def _state_dir():
    path = Path(tempfile.gettempdir()) / "dcc-mcp-speedtree-live"
    path.mkdir(exist_ok=True)
    return path


def _read_state(pid):
    try:
        return json.loads((_state_dir() / f"{pid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(pid, **changes):
    state = {**_read_state(pid), **changes}
    target = _state_dir() / f"{pid}.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(state), encoding="utf-8")
    temp.replace(target)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _project(path):
    try:
        resolved = Path(path).expanduser().resolve(strict=True)
    except (OSError, TypeError) as exc:
        raise LiveError("document_not_found", f"Project file not found: {path}") from exc
    if resolved.suffix.lower() != ".spm" or not resolved.is_file():
        raise LiveError("unsupported_document", "The live session edits SPM project files.")
    return resolved


def _history_dir(project):
    return project.parent / ".speedtree-live" / project.name


def _snapshots(project):
    folder = _history_dir(project)
    return sorted(folder.glob("*.spm")) if folder.is_dir() else []


def _capture_path(output_path=None):
    if output_path is None:
        return _state_dir() / f"modeler-{uuid.uuid4().hex[:12]}.png"
    target = Path(output_path).expanduser().resolve()
    if target.suffix.lower() != ".png":
        raise LiveError("invalid_output", "The screenshot path must end in .png.")
    if target.exists():
        raise LiveError("output_exists", f"Refusing to overwrite an existing file: {target}")
    if not target.parent.is_dir():
        raise LiveError("invalid_output", "The screenshot directory does not exist.")
    return target


def _instance(backend, process_id):
    instances = backend.instances()
    if process_id is not None:
        match = [i for i in instances if i["process_id"] == process_id]
        if not match:
            raise LiveError(
                "instance_not_found",
                f"No running Modeler window belongs to process {process_id}.",
                instances=instances,
            )
        return match[0]
    if not instances:
        raise LiveError(
            "no_modeler_running",
            "No SpeedTree Modeler is running. Open one with live_open.",
        )
    if len(instances) > 1:
        raise LiveError(
            "ambiguous_instance",
            "Several Modeler windows are running; pass process_id.",
            instances=instances,
        )
    return instances[0]


def _undo_label(backend, instance):
    """The enabled top entry of Edit, or None when the Modeler has no undo history."""
    items = backend.menu_items(instance["process_id"], instance["window_handle"], "Edit")
    if items and items[0]["enabled"]:
        return items[0]["name"]
    return None


def _describe(backend, instance):
    pid, hwnd = instance["process_id"], instance["window_handle"]
    dialogs = backend.dialogs(pid, hwnd)
    state = _read_state(pid)
    result = {
        **instance,
        "documents": backend.documents(hwnd),
        "open_dialogs": dialogs,
        "document_path": state.get("path"),
    }
    if dialogs:
        # A modal box blocks the menus; reading them would hang.
        result["unsaved_changes"] = "unknown_while_dialog_open"
        return result
    label = _undo_label(backend, instance)
    saved = state.get("saved_undo_label")
    unchanged = (
        label is not None
        and label == saved
        and state.get("saved_path")
        and Path(state["saved_path"]).is_file()
        and _sha(state["saved_path"]) == state.get("saved_sha256")
    )
    result["undo_available"] = label
    result["unsaved_changes"] = bool(label) and not unchanged
    return result


def _bound(backend, process_id, path=None):
    """Resolve the instance and prove, as far as the UI allows, which document it shows."""
    instance = _instance(backend, process_id)
    info = _describe(backend, instance)
    if info["open_dialogs"]:
        raise LiveError(
            "modal_dialog_open",
            "The Modeler is showing a dialog; close it before continuing.",
            open_dialogs=info["open_dialogs"],
        )
    if len(info["documents"]) != 1:
        raise LiveError(
            "ambiguous_document",
            "The Modeler must have exactly one project open.",
            documents=info["documents"],
        )
    if path is None:
        if not info["document_path"]:
            raise LiveError(
                "document_path_unknown",
                "This Modeler was not opened by live_open, so only the document name "
                f"({info['documents'][0]}) is visible. Pass the project path.",
            )
        project = _project(info["document_path"])
    else:
        project = _project(path)
    if project.name.casefold() != info["documents"][0].casefold():
        raise LiveError(
            "document_mismatch",
            f"The Modeler shows {info['documents'][0]}, not {project.name}.",
        )
    known = info["document_path"]
    if known and os.path.normcase(known) != os.path.normcase(str(project)):
        raise LiveError(
            "document_mismatch",
            f"This Modeler was opened on {known}, not {project}.",
        )
    info["document_identity"] = "full_path" if known else "file_name_only"
    return instance, info, project


def status(process_id=None, backend=None):
    backend = backend or default_backend()
    instances = backend.instances()
    if process_id is not None:
        instances = [i for i in instances if i["process_id"] == process_id]
    return {"instances": [_describe(backend, i) for i in instances]}


def screenshot(process_id=None, output_path=None, scale=0.6, backend=None):
    backend = backend or default_backend()
    if not isinstance(scale, (int, float)) or not 0.1 <= scale <= 1.0:
        raise LiveError("invalid_scale", "scale must be between 0.1 and 1.0.")
    instance = _instance(backend, process_id)
    target = _capture_path(output_path)
    try:
        image = backend.capture(instance["window_handle"], target, scale)
    except OSError as exc:
        raise LiveError("capture_failed", str(exc)) from exc
    return {**instance, "screenshot": image}


def open_document(
    path, timeout_seconds=OPEN_TIMEOUT_SECONDS, backend=None, background=False, hidden=False
):
    """Start a new Modeler on a project and wait until it shows that document.

    hidden: run it on a separate desktop that is never shown, so it can never appear
    on the user's screen or take focus (all live calls and screenshots still work).
    background (visible Modelers only): start without focus and keep it under the
    user's windows; menu commands can still bring it forward.
    """
    from .export import modeler_executable

    backend = backend or default_backend()
    project = _project(path)
    try:
        executable = modeler_executable()
    except (OSError, ValueError) as exc:
        raise LiveError("modeler_not_configured", str(exc)) from exc
    if hidden:
        pid = backend.launch(executable, project, hidden=True)
    elif background:
        pid = backend.launch(executable, project, background=True)
    else:
        pid = backend.launch(executable, project)
    deadline = time.monotonic() + timeout_seconds
    declined = []
    while time.monotonic() < deadline:
        match = [i for i in backend.instances() if i["process_id"] == pid]
        if match:
            declined += _decline_recovery(backend, pid, match[0]["window_handle"])
        # The document tab appears before generation ends; the menus answer only after.
        if (
            match
            and project.name in backend.documents(match[0]["window_handle"])
            and backend.menu_items(pid, match[0]["window_handle"], "File")
        ):
            if background and not hidden and hasattr(backend, "send_to_back"):
                backend.send_to_back(match[0]["window_handle"])
            _write_state(pid, path=str(project))
            result = {**match[0], "document_path": str(project), "documents": [project.name]}
            if declined:
                result["declined_recovery_prompts"] = declined
            return result
        time.sleep(1.0)
    raise LiveError(
        "open_timeout",
        f"The Modeler did not show {project.name} within {timeout_seconds} seconds.",
        process_id=pid,
    )


def _decline_recovery(backend, pid, hwnd):
    """Answer the start-up crash-recovery question with its last button, "No".

    The Modeler asks "Would you like to load this file now?" (Yes / No (and delete
    the file) / No) when it finds a recovery file from an earlier crash, and waits.
    "No" neither loads nor deletes that file. A started Modeler would otherwise sit
    on the question (unseen, on the hidden desktop) until the open times out."""
    declined = []
    for dialog in backend.dialogs(pid, hwnd):
        if dialog["title"] != "Question":
            continue
        evidence = backend.capture(dialog["window_handle"], _capture_path(), 1.0)
        buttons = backend.dialog_buttons(dialog["window_handle"])
        if len(buttons) == 3:
            backend.click(dialog["window_handle"], *buttons[-1])
            declined.append({"dialog_screenshot": evidence, "answer": "No"})
    return declined


def _reload(backend, instance, settle_seconds):
    """Invoke Revert to saved and confirm the Modeler's own question."""
    pid, hwnd = instance["process_id"], instance["window_handle"]
    try:
        result = backend.invoke_menu(pid, hwnd, "File", "Revert to saved")
    except (LookupError, TimeoutError) as exc:
        raise LiveError("reload_failed", str(exc)) from exc
    dialog = result["dialog"]
    if dialog is None:
        time.sleep(settle_seconds)
        return {"confirmation": "not_requested"}
    evidence = backend.capture(dialog["window_handle"], _capture_path(), 1.0)
    buttons = backend.dialog_buttons(dialog["window_handle"])
    if dialog["title"] != "Warning" or len(buttons) < 2:
        raise LiveError(
            "unexpected_dialog",
            "The Modeler opened a dialog that is not the expected revert confirmation; "
            "it was left open for the user.",
            dialog=dialog,
            dialog_screenshot=evidence,
        )
    backend.click(dialog["window_handle"], *buttons[0])
    deadline = time.monotonic() + _DIALOG_CLOSE_SECONDS
    while backend.window_alive(dialog["window_handle"]):
        if time.monotonic() > deadline:
            raise LiveError(
                "confirmation_not_accepted",
                "The revert confirmation did not close after its first button was clicked.",
                dialog=dialog,
                dialog_screenshot=evidence,
            )
        time.sleep(0.2)
    time.sleep(settle_seconds)
    _write_state(pid, saved_undo_label=None, saved_sha256=None)
    return {"confirmation": "accepted", "dialog_screenshot": evidence}


def _replace_project(project, payload):
    temp = project.with_name(f".{project.name}.{uuid.uuid4().hex[:8]}.tmp")
    temp.write_bytes(payload)
    os.replace(temp, project)


def _after(backend, instance, result, scale):
    try:
        result["screenshot"] = backend.capture(instance["window_handle"], _capture_path(), scale)
    except OSError as exc:
        result["screenshot_error"] = str(exc)
    return result


def _guard_unsaved(info, discard_unsaved):
    if info["unsaved_changes"] and not discard_unsaved:
        raise LiveError(
            "unsaved_changes",
            f"The Modeler has edits that may be unsaved (Edit > {info['undo_available']}). "
            "Reloading discards them: call live_save first, or pass discard_unsaved=true.",
            undo_available=info["undo_available"],
        )


def apply(
    path, operations, process_id=None, discard_unsaved=False, settle_seconds=3.0, backend=None
):
    """Write graph operations into the open project file and reload it in the Modeler."""
    backend = backend or default_backend()
    instance, info, project = _bound(backend, process_id, path)
    _guard_unsaved(info, discard_unsaved)
    try:
        graph = SpeedTreeGraph.load(project)
        receipts = graph.apply(operations)
        payload = graph.to_bytes()
    except GraphError as exc:
        raise LiveError("invalid_operations", str(exc)) from exc
    previous = project.read_bytes()
    if hashlib.sha256(previous).hexdigest() != graph.source_hash:
        raise LiveError("document_changed", "The project file changed while it was being edited.")
    history = _history_dir(project)
    history.mkdir(parents=True, exist_ok=True)
    snapshot = history / f"{len(_snapshots(project)) + 1:04d}.spm"
    snapshot.write_bytes(previous)
    _replace_project(project, payload)
    result = {
        **instance,
        "path": str(project),
        "document_identity": info["document_identity"],
        "operations": receipts,
        "file_written": True,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "undo_snapshots": len(_snapshots(project)),
    }
    try:
        result["reload"] = _reload(backend, instance, settle_seconds)
    except LiveError as exc:
        exc.payload.update(file_written=True, path=str(project), reloaded=False)
        raise
    return _after(backend, instance, result, 0.6)


def revert(process_id=None, path=None, discard_unsaved=False, settle_seconds=3.0, backend=None):
    """Reload the project file from disk into the Modeler."""
    backend = backend or default_backend()
    instance, info, project = _bound(backend, process_id, path)
    _guard_unsaved(info, discard_unsaved)
    result = {**instance, "path": str(project), "document_identity": info["document_identity"]}
    result["reload"] = _reload(backend, instance, settle_seconds)
    return _after(backend, instance, result, 0.6)


def undo(path=None, process_id=None, discard_unsaved=False, settle_seconds=3.0, backend=None):
    """Restore the project file from before the last live_apply and reload it."""
    backend = backend or default_backend()
    instance, info, project = _bound(backend, process_id, path)
    _guard_unsaved(info, discard_unsaved)
    snapshots = _snapshots(project)
    if not snapshots:
        raise LiveError("nothing_to_undo", "No live_apply snapshot exists for this project.")
    payload = snapshots[-1].read_bytes()
    _replace_project(project, payload)
    snapshots[-1].unlink()
    result = {
        **instance,
        "path": str(project),
        "document_identity": info["document_identity"],
        "file_written": True,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "undo_snapshots": len(snapshots) - 1,
    }
    try:
        result["reload"] = _reload(backend, instance, settle_seconds)
    except LiveError as exc:
        exc.payload.update(file_written=True, path=str(project), reloaded=False)
        raise
    return _after(backend, instance, result, 0.6)


def save(process_id=None, path=None, settle_seconds=10.0, backend=None):
    """Have the Modeler save its document and confirm the file was rewritten."""
    backend = backend or default_backend()
    instance, info, project = _bound(backend, process_id, path)
    pid, hwnd = instance["process_id"], instance["window_handle"]
    before = (_sha(project), project.stat().st_mtime_ns)
    try:
        invoked = backend.invoke_menu(pid, hwnd, "File", "Save")
    except (LookupError, TimeoutError) as exc:
        raise LiveError("save_failed", str(exc)) from exc
    if invoked["dialog"] is not None:
        evidence = backend.capture(invoked["dialog"]["window_handle"], _capture_path(), 1.0)
        raise LiveError(
            "unexpected_dialog",
            "Save opened a dialog; it was left open for the user.",
            dialog=invoked["dialog"],
            dialog_screenshot=evidence,
        )
    deadline = time.monotonic() + settle_seconds
    while True:
        try:
            after = (_sha(project), project.stat().st_mtime_ns)
        except OSError:
            after = before  # mid-write
        if after != before:
            break
        if time.monotonic() > deadline:
            raise LiveError(
                "save_not_observed",
                f"The Modeler did not rewrite {project.name} within {settle_seconds} seconds.",
                path=str(project),
            )
        time.sleep(0.25)
    time.sleep(0.5)
    try:
        graph = SpeedTreeGraph.load(project)
    except GraphError as exc:
        raise LiveError("saved_file_unreadable", str(exc), path=str(project)) from exc
    _write_state(
        pid,
        saved_undo_label=_undo_label(backend, instance),
        saved_sha256=graph.source_hash,
        saved_path=str(project),
    )
    return {
        **instance,
        "path": str(project),
        "document_identity": info["document_identity"],
        "saved": True,
        "sha256": graph.source_hash,
        "modeler_version": graph.inspect()["modeler_version"],
    }


def _png(path, width, height, rgb):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b"".join(b"\0" + rgb[y * width * 3 : (y + 1) * width * 3] for y in range(height))
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 6))
        + chunk(b"IEND", b"")
    )


def _viewport_box(width, height, bgra, background, tolerance=6):
    """The viewport: where rows hold long runs of the background colour.

    Panels elsewhere in the window can share the grey, so the box is not simply where
    that colour occurs: each sampled row's longest background run counts when it
    spans 30%+ of the window, and the most common left/right ends of those runs mark
    the viewport (the tree interrupts some rows, never most)."""
    from collections import Counter

    b, g, r = background[2], background[1], background[0]
    step = 2
    runs = []
    for y in range(0, height, 4):
        row = y * width * 4
        best, start = (0, 0, 0), None
        for x in range(0, width, step):
            i = row + x * 4
            hit = (
                abs(bgra[i] - b) <= tolerance
                and abs(bgra[i + 1] - g) <= tolerance
                and abs(bgra[i + 2] - r) <= tolerance
            )
            if hit and start is None:
                start = x
            if (not hit or x + step >= width) and start is not None:
                end = x if not hit else x + step
                if end - start > best[0]:
                    best = (end - start, start, end)
                start = None
        if best[0] >= 0.3 * width:
            runs.append((y, best[1], best[2]))
    if len(runs) < 10:
        return None
    left = Counter(s for _, s, _ in runs).most_common(1)[0][0]
    right = Counter(e for _, _, e in runs).most_common(1)[0][0]
    rows = [y for y, s, e in runs if abs(s - left) <= 8 or abs(e - right) <= 8]
    return left, min(rows), right, min(max(rows) + 1, height)


def _viewport(width, height, bgra, background, tolerance=6):
    """The window's pixels cut to the viewport (see _viewport_box), as RGB."""
    box = _viewport_box(width, height, bgra, background, tolerance) if background else None
    left, top, right, bottom = box or (0, 0, width, height)
    out = bytearray()
    for y in range(top, bottom):
        line = bgra[(y * width + left) * 4 : (y * width + right) * 4]
        rgb = bytearray((right - left) * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = line[2::4], line[1::4], line[0::4]
        out += rgb
    return right - left, bottom - top, bytes(out)


def _wait_until_idle(backend, instance, timeout=120.0):
    """The File menu stays empty while the Modeler computes."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            items = backend.menu_items(instance["process_id"], instance["window_handle"], "File")
            if any(i["name"] == "Save" for i in items):
                return True
        except Exception:  # a busy Modeler can fail an accessibility call
            pass
        time.sleep(1.0)
    return False


def capture_views(
    path=None,
    process_id=None,
    output_dir=None,
    discard_unsaved=False,
    settle_seconds=4.0,
    backend=None,
    ambient_occlusion=False,
):
    """Capture the open project from the front and the side, for comparing with a
    front/side reference drawing; the project file is restored and reloaded after.
    ambient_occlusion runs Tools > Render ambient occlusion before each capture. It is
    not saved in the project, so it is redone per load; in Modeler 10.2 it made no
    visible difference to the viewport (see docs/modeler-file-findings.md)."""
    from .graph_view import capture_projects

    backend = backend or default_backend()
    instance, info, project = _bound(backend, process_id, path)
    _guard_unsaved(info, discard_unsaved)
    folder = Path(output_dir).expanduser().resolve() if output_dir else _state_dir()
    if not folder.is_dir():
        raise LiveError("invalid_output", f"The output directory does not exist: {folder}")
    original = project.read_bytes()
    try:
        copies, background = capture_projects(original)
    except Exception as exc:
        raise LiveError("invalid_project", f"Cannot prepare the views: {exc}") from exc
    views = []
    try:
        for label, payload, how in copies:
            _replace_project(project, payload)
            _reload(backend, instance, settle_seconds)
            _wait_until_idle(backend, instance)
            if ambient_occlusion:  # computed per load, not saved: render it for each view
                backend.invoke_menu(
                    instance["process_id"],
                    instance["window_handle"],
                    "Tools",
                    "Render ambient occlusion",
                    wait_seconds=10,
                )
                _wait_until_idle(backend, instance, timeout=300)
            width, height, bgra = backend.pixels(instance["window_handle"])
            width, height, rgb = _viewport(width, height, bgra, background)
            target = folder / f"{project.stem}-{label}-{uuid.uuid4().hex[:8]}.png"
            _png(target, width, height, rgb)
            views.append(
                {"label": label, "path": str(target), "width": width, "height": height, "how": how}
            )
    finally:
        _replace_project(project, original)
        _reload(backend, instance, settle_seconds)
    return {**instance, "path": str(project), "views": views, "project_restored": True}
