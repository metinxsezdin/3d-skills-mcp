"""Live session logic against a scripted backend; no Modeler or Windows API is touched."""

import gzip
from pathlib import Path

import pytest

from dcc_mcp_speedtree import live
from dcc_mcp_speedtree.graph import SpeedTreeGraph

PID, HWND, DIALOG = 4242, 1001, 2002


def project(path, name="Tree"):
    xml = (
        '<SpeedTree Version="8"><Generators><Generator Type="Tree"><GUID>root</GUID>'
        f"<Name>{name}</Name><Level>0</Level><Hidden>false</Hidden><Properties/>"
        "</Generator></Generators></SpeedTree>"
    )
    path.write_bytes(gzip.compress(xml.encode()))
    return path


class FakeModeler:
    """One Modeler window showing ``document``; records what the session asks of it."""

    def __init__(self, document):
        self.document = document
        self.undo, self.confirm, self.on_save = None, True, None
        self.extra_instances, self.open_dialog, self.calls = [], None, []
        self.dialog_title, self.buttons = "Warning", [(350, 125), (415, 125)]
        self.loaded = document.read_bytes()
        self.file_menu_reads = 0

    def instances(self):
        return [
            {"process_id": PID, "window_handle": HWND, "title": "SpeedTree Modeler"}
        ] + self.extra_instances

    def documents(self, hwnd):
        return [self.document.name]

    def dialogs(self, pid, hwnd):
        return [self.open_dialog] if self.open_dialog else []

    def menu_items(self, pid, hwnd, menu):
        assert not self.open_dialog
        if menu == "File":
            self.file_menu_reads += 1
            return [{"name": "Save", "enabled": True}] if self.file_menu_reads > 2 else []
        return [{"name": self.undo or "Nothing to undo", "enabled": bool(self.undo)}]

    def launch(self, executable, path, background=False, hidden=False):
        flags = (("background",) if background else ()) + (("hidden",) if hidden else ())
        self.calls.append(("launch", Path(path).name) + flags)
        return PID

    def send_to_back(self, hwnd):
        self.calls.append(("send_to_back", hwnd))

    def invoke_menu(self, pid, hwnd, menu, item, wait_seconds=4.0):
        self.calls.append(f"{menu} > {item}")
        if item == "Save":
            if self.on_save:
                self.on_save(self)
            return {"invoked": True, "dialog": None}
        if item == "Render ambient occlusion":
            return {"invoked": True, "dialog": None}
        self.open_dialog = {"window_handle": DIALOG, "title": self.dialog_title}
        return {"invoked": True, "dialog": self.open_dialog}

    def capture(self, hwnd, path, scale=1.0):
        return {"path": str(path), "width": 10, "height": 10}

    def pixels(self, hwnd):
        self.calls.append(("pixels", self.document.read_bytes()))
        return 4, 2, bytes([30, 20, 10, 255]) * 8

    def dialog_buttons(self, hwnd):
        return self.buttons

    def click(self, hwnd, x, y):
        self.calls.append(("click", hwnd, x, y))
        if self.confirm and (x, y) == self.buttons[0]:
            self.open_dialog, self.undo = None, None
            self.loaded = self.document.read_bytes()

    def window_alive(self, hwnd):
        return self.open_dialog is not None


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(live, "_state_dir", lambda: state)
    monkeypatch.setattr(live, "_DIALOG_CLOSE_SECONDS", 0.3)


@pytest.fixture
def modeler(tmp_path):
    return FakeModeler(project(tmp_path / "bush.spm"))


RENAME = [{"op": "rename", "node_id": "root", "name": "Edited"}]


def error(call):
    with pytest.raises(live.LiveError) as caught:
        call()
    return caught.value.payload


def test_apply_writes_the_open_project_reloads_it_and_keeps_an_undo_snapshot(modeler):
    path = modeler.document
    before = path.read_bytes()

    result = live.apply(path, RENAME, settle_seconds=0, backend=modeler)

    assert SpeedTreeGraph.load(path).inspect()["generators"][0]["name"] == "Edited"
    assert modeler.loaded == path.read_bytes()
    assert modeler.calls == ["File > Revert to saved", ("click", DIALOG, 350, 125)]
    assert result["reload"]["confirmation"] == "accepted"
    assert result["document_identity"] == "file_name_only"
    assert result["undo_snapshots"] == 1 and "screenshot" in result

    undone = live.undo(path, settle_seconds=0, backend=modeler)

    assert path.read_bytes() == before == modeler.loaded
    assert undone["undo_snapshots"] == 0
    assert error(lambda: live.undo(path, backend=modeler))["error"] == "nothing_to_undo"


def test_reload_is_refused_while_the_modeler_has_possibly_unsaved_edits(modeler):
    modeler.undo = "Undo randomize"
    path = modeler.document
    before = path.read_bytes()

    for call in (
        lambda: live.apply(path, RENAME, backend=modeler),
        lambda: live.revert(path=path, backend=modeler),
        lambda: live.undo(path, backend=modeler),
    ):
        assert error(call)["error"] == "unsaved_changes"
    assert path.read_bytes() == before and modeler.calls == []

    live.apply(path, RENAME, discard_unsaved=True, settle_seconds=0, backend=modeler)
    assert modeler.loaded == path.read_bytes() != before


def test_edits_made_before_a_live_save_are_not_reported_as_unsaved(modeler):
    modeler.undo = "Undo move node"
    modeler.on_save = lambda m: project(m.document, "Saved by Modeler")
    path = modeler.document

    saved = live.save(path=path, settle_seconds=2, backend=modeler)

    assert saved["saved"] is True and modeler.calls == ["File > Save"]
    assert live.status(backend=modeler)["instances"][0]["unsaved_changes"] is False
    modeler.undo = "Undo something newer"
    assert live.status(backend=modeler)["instances"][0]["unsaved_changes"] is True


def test_save_fails_when_the_modeler_does_not_rewrite_the_file(modeler):
    payload = error(lambda: live.save(path=modeler.document, settle_seconds=0.3, backend=modeler))
    assert payload["error"] == "save_not_observed"


def test_invalid_operations_leave_the_file_and_the_modeler_untouched(modeler):
    before = modeler.document.read_bytes()
    bad = [{"op": "rename", "node_id": "missing", "name": "x"}]

    payload = error(lambda: live.apply(modeler.document, bad, backend=modeler))

    assert payload["error"] == "invalid_operations"
    assert modeler.document.read_bytes() == before and modeler.calls == []
    assert not (modeler.document.parent / ".speedtree-live").exists()


def test_a_project_the_modeler_does_not_show_is_refused(modeler, tmp_path):
    other = project(tmp_path / "other.spm")
    assert error(lambda: live.apply(other, RENAME, backend=modeler))["error"] == "document_mismatch"
    # Only the file name is visible for a Modeler the user started.
    assert error(lambda: live.revert(backend=modeler))["error"] == "document_path_unknown"


def test_instance_opened_by_live_open_is_bound_to_its_full_path(modeler, tmp_path):
    live._write_state(PID, path=str(modeler.document.resolve()))
    elsewhere = tmp_path / "copy"
    elsewhere.mkdir()
    twin = project(elsewhere / "bush.spm")

    assert error(lambda: live.apply(twin, RENAME, backend=modeler))["error"] == "document_mismatch"
    result = live.revert(settle_seconds=0, backend=modeler)
    assert result["document_identity"] == "full_path"


def test_several_modelers_require_an_explicit_process(modeler):
    modeler.extra_instances = [{"process_id": 7, "window_handle": 8, "title": "SpeedTree Modeler"}]

    payload = error(lambda: live.apply(modeler.document, RENAME, backend=modeler))
    assert payload["error"] == "ambiguous_instance"
    payload = error(lambda: live.screenshot(process_id=99, backend=modeler))
    assert payload["error"] == "instance_not_found"
    live.apply(modeler.document, RENAME, process_id=PID, settle_seconds=0, backend=modeler)


def test_an_open_dialog_blocks_actions_and_is_reported(modeler):
    modeler.open_dialog = {"window_handle": DIALOG, "title": "Export"}

    payload = error(lambda: live.apply(modeler.document, RENAME, backend=modeler))

    assert payload["error"] == "modal_dialog_open"
    instance = live.status(backend=modeler)["instances"][0]
    assert instance["open_dialogs"] == [modeler.open_dialog]
    assert instance["unsaved_changes"] == "unknown_while_dialog_open"


@pytest.mark.parametrize(
    ("title", "buttons", "confirm", "expected"),
    [
        ("Error", [(1, 1), (2, 2)], True, "unexpected_dialog"),
        ("Warning", [(1, 1)], True, "unexpected_dialog"),
        ("Warning", [(350, 125), (415, 125)], False, "confirmation_not_accepted"),
    ],
)
def test_failed_reload_reports_that_the_file_was_already_written(
    modeler, title, buttons, confirm, expected
):
    modeler.dialog_title, modeler.buttons, modeler.confirm = title, buttons, confirm

    payload = error(lambda: live.apply(modeler.document, RENAME, settle_seconds=0, backend=modeler))

    assert payload["error"] == expected
    assert payload["file_written"] is True and payload["reloaded"] is False
    assert "dialog_screenshot" in payload
    if expected == "unexpected_dialog":
        assert not any(isinstance(c, tuple) for c in modeler.calls)  # left for the user


def test_screenshot_never_overwrites_and_requires_png(modeler, tmp_path):
    existing = tmp_path / "shot.png"
    existing.write_bytes(b"keep")

    payload = error(lambda: live.screenshot(output_path=existing, backend=modeler))
    assert payload["error"] == "output_exists"
    payload = error(lambda: live.screenshot(output_path=tmp_path / "a.jpg", backend=modeler))
    assert payload["error"] == "invalid_output"
    result = live.screenshot(output_path=tmp_path / "new.png", scale=1.0, backend=modeler)
    assert result["screenshot"]["path"].endswith("new.png")


def test_button_row_is_found_in_message_box_pixels():
    try:
        from dcc_mcp_speedtree.live_win import button_centers
    except (ImportError, AttributeError, OSError):
        pytest.skip("Windows-only backend")
    width, height = 450, 142
    background, button, frame = (45, 45, 45, 255), (70, 70, 70, 255), (90, 90, 90, 255)
    rows = [[background] * width for _ in range(height)]
    for y in range(height):  # window frame
        rows[y][0] = rows[y][width - 1] = frame
    rows[height - 1] = [frame] * width
    for left, right in ((221, 280), (285, 381), (386, 444)):
        for y in range(113, 137):
            for x in range(left, right):
                rows[y][x] = button
    for x in range(240, 262, 3):  # label glyphs inside the first button
        rows[125][x] = (230, 230, 230, 255)
    bgra = bytes(channel for row in rows for pixel in row for channel in pixel)

    centers = button_centers(width, height, bgra)

    assert [x for x, _ in centers] == [250, 332, 414]
    assert all(113 <= y < 137 for _, y in centers)


def test_open_waits_until_the_modeler_answers_its_menus(modeler, tmp_path, monkeypatch):
    executable = tmp_path / "SpeedTree_Modeler.exe"
    executable.write_bytes(b"fixture; never launched")
    monkeypatch.setenv("DCC_MCP_SPEEDTREE_EXECUTABLE", str(executable))
    monkeypatch.setattr(live.time, "sleep", lambda _: None)

    opened = live.open_document(modeler.document, timeout_seconds=30, backend=modeler)

    assert modeler.calls == [("launch", "bush.spm")] and modeler.file_menu_reads == 3
    assert opened["document_path"] == str(modeler.document.resolve())
    assert live.revert(settle_seconds=0, backend=modeler)["document_identity"] == "full_path"


def test_open_in_background_never_takes_focus(modeler, tmp_path, monkeypatch):
    executable = tmp_path / "SpeedTree_Modeler.exe"
    executable.write_bytes(b"fixture; never launched")
    monkeypatch.setenv("DCC_MCP_SPEEDTREE_EXECUTABLE", str(executable))
    monkeypatch.setattr(live.time, "sleep", lambda _: None)

    opened = live.open_document(
        modeler.document, timeout_seconds=30, backend=modeler, background=True
    )

    assert modeler.calls == [
        ("launch", "bush.spm", "background"),
        ("send_to_back", opened["window_handle"]),
    ]


def test_open_on_the_hidden_desktop_never_touches_the_users_windows(modeler, tmp_path, monkeypatch):
    executable = tmp_path / "SpeedTree_Modeler.exe"
    executable.write_bytes(b"fixture; never launched")
    monkeypatch.setenv("DCC_MCP_SPEEDTREE_EXECUTABLE", str(executable))
    monkeypatch.setattr(live.time, "sleep", lambda _: None)

    live.open_document(modeler.document, timeout_seconds=30, backend=modeler, hidden=True)

    assert modeler.calls == [("launch", "bush.spm", "hidden")]


@pytest.mark.skipif(not hasattr(__import__("ctypes"), "WinDLL"), reason="Windows only")
def test_calls_about_a_hidden_modeler_run_on_a_thread_bound_to_its_desktop(monkeypatch):
    import threading

    from dcc_mcp_speedtree import live_win

    seen = []

    def bind(name):  # stands in for SetThreadDesktop
        live_win._local.desktop = name

    def windows(pid=None):
        seen.append((threading.current_thread().name, getattr(live_win._local, "desktop", None)))
        return []

    monkeypatch.setattr(live_win, "_bind_thread", bind)
    monkeypatch.setattr(live_win, "_top_windows", windows)
    backend = live_win.WindowsBackend()
    backend._hidden.add(PID)

    assert backend.dialogs(PID, HWND) == []
    assert backend.dialogs(PID + 1, HWND) == []
    assert seen[0] == ("speedtree-hidden-desktop", live_win.HIDDEN_DESKTOP)
    assert seen[1] == (threading.current_thread().name, None)


def test_open_declines_the_crash_recovery_question(modeler, tmp_path, monkeypatch):
    executable = tmp_path / "SpeedTree_Modeler.exe"
    executable.write_bytes(b"fixture; never launched")
    monkeypatch.setenv("DCC_MCP_SPEEDTREE_EXECUTABLE", str(executable))
    monkeypatch.setattr(live.time, "sleep", lambda _: None)
    modeler.open_dialog = {"window_handle": DIALOG, "title": "Question"}
    modeler.buttons = [(260, 135), (370, 135), (480, 135)]  # Yes, No (and delete), No
    clicked = []

    def click(hwnd, x, y):
        clicked.append((hwnd, x, y))
        modeler.open_dialog = None

    modeler.click = click
    opened = live.open_document(modeler.document, timeout_seconds=30, backend=modeler, hidden=True)

    assert clicked == [(DIALOG, 480, 135)]  # the last button: neither load nor delete
    assert opened["declined_recovery_prompts"][0]["answer"] == "No"


def test_capture_views_shoots_front_and_side_and_restores_the_project(modeler, tmp_path):
    from test_view import project as viewport_project

    viewport_project(modeler.document)
    original = modeler.document.read_bytes()
    modeler.loaded = original
    result = live.capture_views(
        modeler.document, output_dir=tmp_path, settle_seconds=0, backend=modeler
    )

    assert [v["label"] for v in result["views"]] == ["front", "side"]
    assert result["views"][1]["how"] == "side orthographic view"  # no hand-drawn trunk
    assert all(Path(v["path"]).read_bytes()[1:4] == b"PNG" for v in result["views"])
    shown = [call[1] for call in modeler.calls if call[0] == "pixels"]
    assert len(shown) == 2 and all(payload != original for payload in shown)
    assert modeler.document.read_bytes() == original and result["project_restored"]
    assert modeler.calls.count("File > Revert to saved") == 3


def test_capture_views_can_render_ambient_occlusion_for_each_view(modeler, tmp_path):
    from test_view import project as viewport_project

    viewport_project(modeler.document)
    modeler.loaded = modeler.document.read_bytes()
    live.capture_views(
        modeler.document,
        output_dir=tmp_path,
        settle_seconds=0,
        backend=modeler,
        ambient_occlusion=True,
    )
    assert modeler.calls.count("Tools > Render ambient occlusion") == 2
