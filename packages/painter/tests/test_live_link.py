"""Live texture links, driven through a fake Painter host."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

from dcc_mcp_substance3d_painter import live_link
from dcc_mcp_substance3d_painter.live_link import LiveLinks, canonical_channel, file_signature, resource_key

SKILL = Path(__file__).parent.parent / "src" / "dcc_mcp_substance3d_painter" / "skills" / "painter-live"


class FakeHost:
    """Content-addressed resources like Painter's: the URL version is a hash of the bytes."""

    def __init__(self, context: str = "project0") -> None:
        self.context = context
        self.ready = True
        self.resources: set[str] = set()
        self.sources: dict[tuple[int, str], str] = {}
        self.swaps: list[tuple[str, str]] = []
        self.metadata: list = []
        self.timer = False
        self.interval = None
        self.fail_import = False
        self.drop_channels: set[str] = set()

    def project_ready(self):
        return self.ready

    def channel(self, name):
        if name not in {"BaseColor", "Normal", "Roughness", "Height"}:
            raise ValueError(f"unknown Painter channel: {name}")
        return name

    def import_texture(self, path, name, group):
        if self.fail_import:
            raise RuntimeError("import failed")
        digest = hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
        url = f"resource://{self.context}/{name}?version={digest}.image"
        self.resources.add(url)
        return url

    def swap(self, old_url, new_url):
        self.swaps.append((old_url, new_url))
        replaced = [key for key, value in self.sources.items() if value == old_url]
        for key in replaced:
            self.sources[key] = new_url
        self.resources.discard(old_url)
        return [old_url] if replaced else []

    def bind_layer(self, layer_uid, urls):
        for channel, url in urls.items():
            if channel not in self.drop_channels:
                self.sources[(layer_uid, channel)] = url

    def layer_source_url(self, layer_uid, channel):
        return self.sources.get((layer_uid, channel))

    def project_resource_urls(self):
        return sorted(self.resources)

    def load_metadata(self):
        return list(self.metadata)

    def save_metadata(self, links):
        self.metadata = links

    def start_timer(self, interval_ms, callback):
        self.timer, self.interval = True, interval_ms

    def stop_timer(self):
        self.timer = False

    def timer_active(self):
        return self.timer

    def connect_project_events(self, on_ready, on_closing):
        return True

    def disconnect_project_events(self):
        pass


def _write(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    stat = path.stat()
    # Bump mtime explicitly: two writes in one clock tick must still look different.
    bumped = getattr(_write, "tick", stat.st_mtime_ns) + 1_000_000
    _write.tick = bumped
    os.utime(path, ns=(bumped, bumped))
    return path


@pytest.fixture
def setup(tmp_path):
    host = FakeHost()
    links = LiveLinks(host=host)
    color = _write(tmp_path / "bark.png", b"color-1")
    normal = _write(tmp_path / "bark_n.png", b"normal-1")
    return links, host, color, normal


def test_helpers():
    assert canonical_channel("base_color") == "BaseColor"
    assert canonical_channel(" AO ") == "AO"
    assert canonical_channel("Emissive") == "Emissive"
    with pytest.raises(ValueError):
        canonical_channel("  ")
    assert resource_key("resource://project0/bark?version=1.image") == "bark?version=1.image"
    assert resource_key("resource://project3/bark?version=1.image") == "bark?version=1.image"


def test_file_signature(tmp_path):
    assert file_signature(tmp_path / "missing.png") is None
    assert file_signature(_write(tmp_path / "empty.png", b"")) is None
    signature = file_signature(_write(tmp_path / "a.png", b"abc"))
    assert signature is not None and signature[1] == 3


def test_validate_texture_path(tmp_path):
    good = _write(tmp_path / "a.png", b"x")
    assert live_link.validate_texture_path(str(good)) == good.resolve()
    with pytest.raises(ValueError, match="unsupported"):
        live_link.validate_texture_path(str(_write(tmp_path / "a.txt", b"x")))
    with pytest.raises(ValueError, match="does not exist"):
        live_link.validate_texture_path(str(tmp_path / "missing.png"))


def test_link_binds_sources_persists_and_starts_watching(setup):
    links, host, color, normal = setup
    link = links.link("bark", 7, {"BaseColor": color, "Normal": normal})
    assert set(link.bindings) == {"BaseColor", "Normal"}
    assert host.sources[(7, "BaseColor")] == link.bindings["BaseColor"].resource_url
    assert host.timer and host.interval == live_link.DEFAULT_INTERVAL_MS
    assert [entry["name"] for entry in host.metadata] == ["bark"]
    assert links.status()["watching"] is True


def test_link_fails_when_the_layer_does_not_read_back_a_texture(setup):
    links, host, color, normal = setup
    host.drop_channels = {"BaseColor"}  # Painter resets a source, as active_channels= does.
    with pytest.raises(RuntimeError, match="BaseColor"):
        links.link("bark", 7, {"BaseColor": color, "Normal": normal})
    assert not links.links


def test_refresh_reports_whether_the_layer_follows(setup):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    _write(color, b"color-2")
    links.poll()
    assert links.poll()[0]["layer_updated"] is True
    host.sources[(7, "BaseColor")] = "resource://project0/manual?version=x.image"  # User re-sourced it.
    _write(color, b"color-3")
    links.poll()
    event = links.poll()[0]
    assert event["action"] == "refreshed" and event["layer_updated"] is False
    assert "manual" in links.links["bark"].last_error
    del host.sources[(7, "BaseColor")]  # Layer deleted.
    _write(color, b"color-4")
    links.poll()
    assert links.poll()[0]["layer_updated"] is None


def test_link_rejects_unknown_channels_before_importing(setup):
    links, host, color, _ = setup
    with pytest.raises(ValueError, match="unknown Painter channel"):
        links.link("bark", 7, {"BaseColor": color, "Sparkle": color})
    assert not host.resources and not links.links


def test_poll_waits_for_the_file_to_settle_then_swaps(setup):
    links, host, color, normal = setup
    links.link("bark", 7, {"BaseColor": color, "Normal": normal})
    old = host.sources[(7, "BaseColor")]

    assert links.poll() == []  # Nothing changed.
    _write(color, b"color-2")
    assert links.poll() == []  # Changed: wait one poll in case the writer is not done.
    events = links.poll()
    assert [event["action"] for event in events] == ["refreshed"]
    assert events[0]["channel"] == "BaseColor" and events[0]["old_url"] == old
    assert host.sources[(7, "BaseColor")] == events[0]["resource_url"] != old
    assert old not in host.resources
    assert links.generation == 1
    assert links.poll() == []  # Settled: no repeat refresh.
    stored = {item["channel"]: item["resource_url"] for item in host.metadata[0]["bindings"]}
    assert stored["BaseColor"] == host.sources[(7, "BaseColor")]


def test_poll_restarts_the_wait_while_the_file_keeps_changing(setup):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    _write(color, b"color-2")
    assert links.poll() == []
    _write(color, b"color-3")
    assert links.poll() == []  # Still being written.
    assert [event["action"] for event in links.poll()] == ["refreshed"]
    assert host.sources[(7, "BaseColor")].endswith(hashlib.sha1(b"color-3").hexdigest()[:12] + ".image")


def test_rewriting_identical_pixels_does_not_swap(setup):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    _write(color, b"color-1")  # Same bytes, new mtime.
    links.poll()
    assert [event["action"] for event in links.poll()] == ["unchanged"]
    assert host.swaps == [] and links.generation == 0


def test_poll_skips_while_the_project_is_busy(setup):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    _write(color, b"color-2")
    host.ready = False
    assert links.poll() == [] and links.poll() == []
    host.ready = True
    links.poll()
    assert [event["action"] for event in links.poll()] == ["refreshed"]


def test_refresh_error_is_reported_and_not_retried_until_the_next_change(setup):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    _write(color, b"color-2")
    host.fail_import = True
    links.poll()
    events = links.poll()
    assert events[0]["action"] == "error" and "import failed" in events[0]["error"]
    assert links.links["bark"].last_error == "BaseColor: import failed"
    host.fail_import = False
    assert links.poll() == [] and links.poll() == []
    _write(color, b"color-3")
    links.poll()
    assert [event["action"] for event in links.poll()] == ["refreshed"]
    assert links.links["bark"].last_error is None


def test_manual_refresh_and_force(setup):
    links, host, color, normal = setup
    links.link("bark", 7, {"BaseColor": color, "Normal": normal})
    assert links.refresh() == []
    _write(normal, b"normal-2")
    assert [(e["channel"], e["action"]) for e in links.refresh("bark")] == [("Normal", "refreshed")]
    forced = links.refresh(force=True)
    assert sorted(e["action"] for e in forced) == ["unchanged", "unchanged"]
    with pytest.raises(KeyError):
        links.refresh("other")


def test_missing_file_is_reported_on_manual_refresh(setup):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    color.unlink()
    assert links.poll() == []
    assert links.refresh() == []
    assert links.status()["events"][-1]["action"] == "missing"


def test_relinking_the_same_name_swaps_the_old_resource(setup, tmp_path):
    links, host, color, _ = setup
    links.link("bark", 7, {"BaseColor": color})
    old = host.sources[(7, "BaseColor")]
    other = _write(tmp_path / "other.png", b"other")
    links.link("bark", 7, {"BaseColor": other})
    assert host.swaps == [(old, host.sources[(7, "BaseColor")])]
    assert len(links.links) == 1


def test_unlink_stops_the_timer_when_nothing_is_left(setup):
    links, host, color, normal = setup
    links.link("a", 1, {"BaseColor": color})
    links.link("b", 2, {"Normal": normal})
    assert links.unlink("a") == ["a"] and host.timer
    with pytest.raises(KeyError):
        links.unlink("a")
    assert links.unlink() == ["b"] and not host.timer
    assert host.metadata == []


def test_restore_maps_a_new_project_context_and_drops_missing_resources(setup):
    links, host, color, normal = setup
    links.link("bark", 7, {"BaseColor": color, "Normal": normal})
    stored = host.metadata
    reopened = FakeHost(context="project1")
    reopened.metadata = stored
    for url in host.resources:
        if "_BaseColor" in url:
            reopened.resources.add(url.replace("project0", "project1"))
    restored = LiveLinks(host=reopened)
    assert restored.restore() == ["bark"]
    binding = restored.links["bark"].bindings["BaseColor"]
    assert binding.resource_url.startswith("resource://project1/")
    assert "Normal" not in restored.links["bark"].bindings
    assert reopened.timer
    actions = [event["action"] for event in restored.status()["events"]]
    assert actions == ["dropped", "restored"]
    # A file changed while the project was closed is picked up by the next polls.
    _write(color, b"color-2")
    restored.poll()
    assert [event["action"] for event in restored.poll()] == ["refreshed"]


def test_set_interval_bounds(setup):
    links, host, color, _ = setup
    with pytest.raises(ValueError):
        links.set_interval(10)
    links.link("bark", 7, {"BaseColor": color})
    links.set_interval(250)
    assert host.interval == 250


def _load(script: str) -> ModuleType:
    path = SKILL / "scripts" / f"{script}.py"
    spec = importlib.util.spec_from_file_location(f"painter_live_{script}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_link_textures_rejects_bad_maps_before_touching_painter(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "substance_painter", None)  # Any host access would fail.
    module = _load("link_textures")
    assert module.main(name="bark", maps={})["success"] is False
    assert "unsupported" in module.main(name="bark", maps={"base_color": str(tmp_path / "a.txt")})["error"]
    good = _write(tmp_path / "a.png", b"x")
    twice = module.main(name="bark", maps={"base_color": str(good), "BaseColor": str(good)})
    assert "more than once" in twice["error"]


def test_unlink_textures_needs_exactly_one_target():
    module = _load("unlink_textures")
    assert module.main()["success"] is False
    assert module.main(name="bark", all=True)["success"] is False


def test_tools_yaml_matches_the_scripts():
    import inspect

    import yaml

    manifest = yaml.safe_load((SKILL / "tools.yaml").read_text(encoding="utf-8"))
    for tool in manifest["tools"]:
        module = _load(Path(tool["source_file"]).stem)
        parameters = {
            name
            for name, param in inspect.signature(inspect.unwrap(module.main)).parameters.items()
            if param.kind is not param.VAR_KEYWORD
        }
        assert set(tool["input_schema"].get("properties", {})) == parameters, tool["name"]
