"""Runtime identity as Core 0.22 publishes it, and Painter's version lookup."""

from __future__ import annotations

import sys
import types

import pytest

from dcc_mcp_substance3d_painter import _installer
from dcc_mcp_substance3d_painter.painter_state import painter_version


def _entry(**overrides):
    entry = {
        "instance_id": "abc",
        "mcp_url": "http://127.0.0.1:5000/mcp",
        "dcc_type": "substance3d_painter",
        "adapter_version": "0.6.3",
        "metadata": {"dcc_mcp_instance_type": "gui"},
    }
    entry.update(overrides)
    return entry


def test_entry_pid_prefers_metadata_then_runtime_pid():
    assert _installer._entry_pid(_entry(metadata={"dcc_pid": 11}, runtime_pid=22)) == 11
    # Core 0.22 leaves metadata.dcc_pid unset and reports runtime_pid.
    assert _installer._entry_pid(_entry(runtime_pid=22, parent_pid=22)) == 22
    assert _installer._entry_pid(_entry()) is None
    assert _installer._entry_pid(_entry(runtime_pid=True)) is None
    assert _installer._entry_pid(_entry(runtime_pid=0)) is None


def test_entry_dcc_version_reads_metadata_or_the_top_level_version():
    assert _installer._entry_dcc_version(_entry(metadata={"dcc_version": "12.2.0"}, version="x")) == "12.2.0"
    assert _installer._entry_dcc_version(_entry(version="12.2.0")) == "12.2.0"
    assert _installer._entry_dcc_version(_entry(version="  ")) is None


def test_runtime_identity_accepts_a_core_022_entry():
    identity = _installer._runtime_entry_identity(_entry(runtime_pid=31044, version="12.2.0"))
    assert identity == ("abc", "http://127.0.0.1:5000/mcp", "substance3d_painter", "0.6.3", "31044", "12.2.0")
    assert _installer._runtime_entry_identity(_entry(version="12.2.0")) is None  # no pid at all


@pytest.fixture
def fake_painter(monkeypatch):
    package = types.ModuleType("substance_painter")
    application = types.ModuleType("substance_painter.application")
    package.application = application
    monkeypatch.setitem(sys.modules, "substance_painter", package)
    monkeypatch.setitem(sys.modules, "substance_painter.application", application)
    return application


def test_painter_version_uses_version_info(fake_painter):
    fake_painter.version_info = lambda: (12, 2, 0)
    fake_painter.version = lambda: "Adobe Substance 3D Painter 12.2.0 (build 1234)"
    assert painter_version() == "12.2.0"


def test_painter_version_is_none_without_a_usable_version_info(fake_painter):
    fake_painter.version_info = lambda: ("twelve",)
    assert painter_version() is None


def test_painter_version_is_none_outside_painter(monkeypatch):
    monkeypatch.setitem(sys.modules, "substance_painter", None)
    assert painter_version() is None


class _TextureSet:
    def __init__(self, stacks):
        self._stacks = stacks

    def all_stacks(self):
        return self._stacks


def test_active_stack_falls_back_to_the_only_stack():
    from dcc_mcp_substance3d_painter.painter_state import active_stack

    def raising():
        raise RuntimeError("No active stack")

    only = object()
    hidden = types.SimpleNamespace(get_active_stack=raising, all_texture_sets=lambda: [_TextureSet([only])])
    assert active_stack(hidden) is only
    two = types.SimpleNamespace(get_active_stack=raising, all_texture_sets=lambda: [_TextureSet([1, 2])])
    assert active_stack(two) is None
    active = object()
    assert active_stack(types.SimpleNamespace(get_active_stack=lambda: active)) is active
