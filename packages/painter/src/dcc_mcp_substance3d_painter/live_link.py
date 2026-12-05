"""Live texture links: keep Painter layer sources in step with texture files on disk.

A link binds channels of one fill layer to image files (for example the maps a Substance
Designer graph renders). A Qt timer on Painter's main thread polls the files. When a file
changes and then stays unchanged for one more poll, so that a half-written file is never
read, it is imported again as a project resource and swapped into the layer stacks with
``resource.update_layer_stack_resource``. Painter names project resource versions by
content hash, and the swap retires the old version, so repeated refreshes do not pile up
copies in the project.

``resource.reload_modified_resources_async`` is not used: for project-embedded textures it
neither emits ``ReloadResourcesEnded`` nor changes the layer source (Painter 12.2).

Links are stored in the project metadata, so they come back when the project is reopened.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

METADATA_CONTEXT = "dcc_mcp_live_link"
METADATA_KEY = "links"
DEFAULT_INTERVAL_MS = 500
MIN_INTERVAL_MS = 100
MAX_INTERVAL_MS = 60_000
MAX_EVENTS = 200
TEXTURE_SUFFIXES = frozenset({".bmp", ".exr", ".jpeg", ".jpg", ".png", ".psd", ".tga", ".tif", ".tiff"})

Signature = tuple[int, int]

# Friendly names accepted for Painter ChannelType members (which are also accepted as-is).
CHANNEL_ALIASES = {
    "base_color": "BaseColor",
    "basecolor": "BaseColor",
    "albedo": "BaseColor",
    "color": "BaseColor",
    "normal": "Normal",
    "roughness": "Roughness",
    "metallic": "Metallic",
    "ambient_occlusion": "AO",
    "ao": "AO",
    "height": "Height",
    "opacity": "Opacity",
    "emissive": "Emissive",
    "specular": "Specular",
    "glossiness": "Glossiness",
}
# Formats for channels a stack does not have yet; anything else gets L8.
CHANNEL_FORMATS = {"BaseColor": "sRGB8", "Emissive": "sRGB8", "Specular": "sRGB8", "Normal": "RGB8", "Height": "L16"}


def canonical_channel(name: str) -> str:
    text = str(name).strip()
    if not text:
        raise ValueError("channel names must not be empty")
    return CHANNEL_ALIASES.get(text.lower(), text)


def file_signature(path: Path) -> Optional[Signature]:
    """Return (mtime_ns, size) of a non-empty regular file, or None."""
    try:
        stat = path.stat()
    except OSError:
        return None
    if stat.st_size <= 0:
        return None
    return (int(stat.st_mtime_ns), int(stat.st_size))


def resource_key(url: str) -> str:
    """Resource URL without its context segment (``resource://project0/x?v`` -> ``x?v``).

    The context name of project resources can differ after the project is reopened.
    """
    text = str(url)
    prefix = "resource://"
    if text.startswith(prefix):
        _, _, rest = text[len(prefix) :].partition("/")
        return rest
    return text


def validate_texture_path(value: str) -> Path:
    path = Path(str(value)).expanduser()
    if path.suffix.lower() not in TEXTURE_SUFFIXES:
        raise ValueError(f"unsupported texture file type: {path.name}")
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        raise ValueError(f"texture file does not exist: {path}") from None
    if not resolved.is_file():
        raise ValueError(f"texture path is not a file: {resolved}")
    return resolved


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class Binding:
    channel: str
    path: Path
    resource_url: str
    signature: Optional[Signature]
    pending: Optional[Signature] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "path": str(self.path),
            "resource_url": self.resource_url,
            "signature": list(self.signature) if self.signature else None,
            "pending": self.pending is not None,
        }


@dataclass
class Link:
    name: str
    layer_uid: int
    bindings: dict[str, Binding]
    refreshes: int = 0
    last_refresh: Optional[str] = None
    last_error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "layer_uid": self.layer_uid,
            "refreshes": self.refreshes,
            "last_refresh": self.last_refresh,
            "last_error": self.last_error,
            "bindings": [binding.to_dict() for binding in self.bindings.values()],
        }


class PainterHost:
    """The Painter calls a live link needs; tests replace it with a fake."""

    def __init__(self) -> None:
        self._timer: Any = None

    def project_ready(self) -> bool:
        import substance_painter.project as project  # Lazy: Painter host only.

        return bool(project.is_open()) and bool(project.is_in_edition_state())

    def channel(self, name: str) -> Any:
        import substance_painter.textureset as textureset

        member = getattr(textureset.ChannelType, str(name), None)
        if member is None:
            raise ValueError(f"unknown Painter channel: {name}")
        return member

    def import_texture(self, path: Path, name: str, group: str) -> str:
        import substance_painter.resource as resource

        imported = resource.import_project_resource(str(path), resource.Usage.TEXTURE, name=name, group=group)
        return str(imported.identifier().url())

    def swap(self, old_url: str, new_url: str) -> list[str]:
        import substance_painter.resource as resource

        new_id = resource.ResourceID.from_url(new_url)
        matches = [item for item in resource.Resource.retrieve(new_id) if str(item.identifier().url()) == new_url]
        if not matches:
            raise RuntimeError(f"imported resource is not retrievable: {new_url}")
        replaced = resource.update_layer_stack_resource(resource.ResourceID.from_url(old_url), matches[0])
        return [str(item.url()) for item in replaced]

    @staticmethod
    def _node(layer_uid: int) -> Any:
        import substance_painter.layerstack as layerstack

        nodes = layerstack.get_node_by_uid(int(layer_uid))
        if nodes is not None and not isinstance(nodes, (list, tuple)):
            nodes = [nodes]
        return nodes[0] if nodes else None

    def bind_layer(self, layer_uid: int, urls: dict[str, str]) -> None:
        """Make ``urls`` the bitmap sources of a fill layer's channels."""
        import substance_painter.resource as resource
        import substance_painter.textureset as textureset

        node = self._node(layer_uid)
        if node is None:
            raise ValueError(f"layer {layer_uid} was not found")
        members = {channel: self.channel(channel) for channel in urls}
        stack = node.get_stack()
        for channel, member in members.items():
            if not stack.has_channel(member):
                stack.add_channel(member, getattr(textureset.ChannelFormat, CHANNEL_FORMATS.get(channel, "L8")))
        # Assigning active_channels resets the sources of the layer, so it happens once,
        # before any source is set.
        active = set(node.active_channels)
        if not set(members.values()) <= active:
            node.active_channels = active | set(members.values())
        for channel, member in members.items():
            node.set_source(member, resource.ResourceID.from_url(urls[channel]))

    def layer_source_url(self, layer_uid: int, channel: str) -> Optional[str]:
        node = self._node(layer_uid)
        if node is None:
            return None
        try:
            source = node.get_source(self.channel(channel))
            return str(source.resource_id.url())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return None

    def project_resource_urls(self) -> list[str]:
        import substance_painter.resource as resource

        return [str(item.url()) for item in resource.list_project_resources()]

    def load_metadata(self) -> list[dict[str, Any]]:
        import substance_painter.project as project

        value = project.Metadata(METADATA_CONTEXT).get(METADATA_KEY)
        return list(value) if isinstance(value, list) else []

    def save_metadata(self, links: list[dict[str, Any]]) -> None:
        import substance_painter.project as project

        project.Metadata(METADATA_CONTEXT).set(METADATA_KEY, links)

    def start_timer(self, interval_ms: int, callback: Callable[[], None]) -> None:
        if self._timer is None:
            try:
                from PySide6.QtCore import QTimer  # Lazy: provided by current Painter.
            except ImportError:
                from PySide2.QtCore import QTimer

            self._timer = QTimer()
            self._timer.timeout.connect(callback)
        self._timer.setInterval(int(interval_ms))
        if not self._timer.isActive():
            self._timer.start()

    def stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.stop()

    def timer_active(self) -> bool:
        return self._timer is not None and bool(self._timer.isActive())

    def connect_project_events(self, on_ready: Callable[[], None], on_closing: Callable[[], None]) -> bool:
        try:
            import substance_painter.event as event
        except ImportError:
            return False
        # The dispatcher keeps weak references, so the callbacks live on this object.
        self._subscriptions = [
            (event.ProjectEditionEntered, lambda _e: on_ready()),
            (event.ProjectAboutToClose, lambda _e: on_closing()),
        ]
        for event_cls, callback in self._subscriptions:
            event.DISPATCHER.connect(event_cls, callback)
        return True

    def disconnect_project_events(self) -> None:
        subscriptions = getattr(self, "_subscriptions", [])
        if not subscriptions:
            return
        import substance_painter.event as event

        for event_cls, callback in subscriptions:
            try:
                event.DISPATCHER.disconnect(event_cls, callback)
            except Exception:  # noqa: BLE001 - already gone.
                pass
        self._subscriptions = []


@dataclass
class LiveLinks:
    """All live links of the open project plus the poll timer that drives them."""

    host: Any = field(default_factory=PainterHost)
    interval_ms: int = DEFAULT_INTERVAL_MS
    links: dict[str, Link] = field(default_factory=dict)
    events: deque = field(default_factory=lambda: deque(maxlen=MAX_EVENTS))
    generation: int = 0
    events_connected: bool = False

    # -- lifecycle -------------------------------------------------------------------

    def install(self) -> None:
        """Follow project open/close; restore links stored in an already open project."""
        if not self.events_connected:
            self.events_connected = bool(self.host.connect_project_events(self.restore, self.forget))
        try:
            if self.host.project_ready() and not self.links:
                self.restore()
        except Exception:  # noqa: BLE001 - no project yet, or services still starting.
            logger.debug("live link restore skipped", exc_info=True)

    def shutdown(self) -> None:
        self.host.stop_timer()
        if self.events_connected:
            self.host.disconnect_project_events()
            self.events_connected = False
        self.links.clear()

    def forget(self) -> None:
        """Drop links without touching metadata (the project is closing)."""
        self.links.clear()
        self.host.stop_timer()

    def set_interval(self, interval_ms: int) -> None:
        value = int(interval_ms)
        if not MIN_INTERVAL_MS <= value <= MAX_INTERVAL_MS:
            raise ValueError(f"interval_ms must be between {MIN_INTERVAL_MS} and {MAX_INTERVAL_MS}")
        self.interval_ms = value
        self._sync_timer()

    def _sync_timer(self) -> None:
        if self.links:
            self.host.start_timer(self.interval_ms, self.poll)
        else:
            self.host.stop_timer()

    # -- linking ---------------------------------------------------------------------

    def link(self, name: str, layer_uid: int, files: dict[str, Path]) -> Link:
        """Import ``files`` into the layer's channels and start watching them."""
        clean = str(name).strip()
        if not 1 <= len(clean) <= 128:
            raise ValueError("link name must be 1-128 characters")
        if not files:
            raise ValueError("at least one channel file is required")
        for channel in files:
            self.host.channel(channel)  # Validate every channel before changing anything.
        previous = self.links.get(clean)
        bindings: dict[str, Binding] = {}
        for channel, path in files.items():
            signature = file_signature(path)
            url = self.host.import_texture(path, f"{clean}_{channel}", clean)
            old = previous.bindings.get(channel) if previous is not None else None
            if old is not None and old.resource_url != url:
                self.host.swap(old.resource_url, url)
            bindings[channel] = Binding(channel, path, url, signature)
        self.host.bind_layer(int(layer_uid), {channel: item.resource_url for channel, item in bindings.items()})
        wrong = [
            channel
            for channel, item in bindings.items()
            if self.host.layer_source_url(int(layer_uid), channel) != item.resource_url
        ]
        if wrong:
            raise RuntimeError(f"layer {layer_uid} does not read back the linked texture for {', '.join(wrong)}")
        link = Link(clean, int(layer_uid), bindings, last_refresh=_now())
        self.links[clean] = link
        self._event(clean, None, "linked", layer_uid=int(layer_uid), channels=sorted(bindings))
        self._persist()
        self._sync_timer()
        return link

    def unlink(self, name: Optional[str] = None) -> list[str]:
        names = list(self.links) if name is None else [str(name)]
        missing = [item for item in names if item not in self.links]
        if missing:
            raise KeyError(f"no live link named {missing[0]!r}")
        for item in names:
            del self.links[item]
            self._event(item, None, "unlinked")
        self._persist()
        self._sync_timer()
        return names

    # -- polling ---------------------------------------------------------------------

    def poll(self) -> list[dict[str, Any]]:
        """Timer callback: refresh bindings whose file changed and has settled."""
        try:
            if not self.links or not self.host.project_ready():
                return []
        except Exception:  # noqa: BLE001 - project closing or services restarting.
            return []
        due: list[tuple[Link, Binding, Signature]] = []
        for link in self.links.values():
            for binding in link.bindings.values():
                current = file_signature(binding.path)
                if current is None or current == binding.signature:
                    binding.pending = None
                    continue
                if binding.pending != current:
                    binding.pending = current  # Wait one more poll: the writer may not be done.
                    continue
                due.append((link, binding, current))
        return self._refresh(due)

    def refresh(self, name: Optional[str] = None, force: bool = False) -> list[dict[str, Any]]:
        """Refresh now: changed files, or every bound file with ``force``."""
        if name is not None and str(name) not in self.links:
            raise KeyError(f"no live link named {name!r}")
        selected = [self.links[str(name)]] if name is not None else list(self.links.values())
        due = []
        for link in selected:
            for binding in link.bindings.values():
                current = file_signature(binding.path)
                if current is None:
                    self._event(link.name, binding.channel, "missing", path=str(binding.path))
                    continue
                if force or current != binding.signature:
                    due.append((link, binding, current))
        return self._refresh(due)

    def _refresh(self, due: list[tuple[Link, Binding, Signature]]) -> list[dict[str, Any]]:
        results = []
        for link, binding, current in due:
            started = time.perf_counter()
            try:
                new_url = self.host.import_texture(binding.path, f"{link.name}_{binding.channel}", link.name)
                replaced: list[str] = []
                if new_url != binding.resource_url:
                    replaced = self.host.swap(binding.resource_url, new_url)
            except Exception as exc:  # noqa: BLE001 - report and wait for the next change.
                binding.signature = current
                binding.pending = None
                link.last_error = f"{binding.channel}: {exc}"
                results.append(self._event(link.name, binding.channel, "error", error=str(exc)))
                continue
            action = "refreshed" if new_url != binding.resource_url else "unchanged"
            old_url = binding.resource_url
            binding.resource_url = new_url
            binding.signature = current
            binding.pending = None
            link.refreshes += 1
            link.last_refresh = _now()
            link.last_error = None
            if action == "refreshed":
                self.generation += 1
            # None when the layer is gone (the swap still updated any other user).
            source = self.host.layer_source_url(link.layer_uid, binding.channel)
            layer_updated = None if source is None else source == new_url
            if layer_updated is False:
                link.last_error = f"{binding.channel}: layer {link.layer_uid} reads {source}"
            results.append(
                self._event(
                    link.name,
                    binding.channel,
                    action,
                    old_url=old_url,
                    resource_url=new_url,
                    replaced=len(replaced),
                    layer_updated=layer_updated,
                    ms=round((time.perf_counter() - started) * 1000, 1),
                )
            )
        if results:
            self._persist()
        return results

    # -- persistence -----------------------------------------------------------------

    def _persist(self) -> None:
        payload = [
            {
                "name": link.name,
                "layer_uid": link.layer_uid,
                "bindings": [
                    {
                        "channel": binding.channel,
                        "path": str(binding.path),
                        "resource_url": binding.resource_url,
                        "signature": [str(part) for part in binding.signature] if binding.signature else None,
                    }
                    for binding in link.bindings.values()
                ],
            }
            for link in self.links.values()
        ]
        try:
            self.host.save_metadata(payload)
        except Exception as exc:  # noqa: BLE001 - live updates keep working without it.
            logger.warning("live link metadata not saved: %s", exc)

    def restore(self) -> list[str]:
        """Rebuild links from the project metadata (called when a project is ready)."""
        self.links.clear()
        try:
            stored = self.host.load_metadata()
            known = {resource_key(url): url for url in self.host.project_resource_urls()}
        except Exception:  # noqa: BLE001 - no project or no metadata.
            self._sync_timer()
            return []
        restored = []
        for entry in stored:
            try:
                name = str(entry["name"])
                bindings = {}
                for item in entry["bindings"]:
                    url = known.get(resource_key(item["resource_url"]))
                    if url is None:
                        self._event(name, item.get("channel"), "dropped", reason="resource no longer in project")
                        continue
                    raw = item.get("signature")
                    signature = (int(raw[0]), int(raw[1])) if raw else None
                    bindings[str(item["channel"])] = Binding(str(item["channel"]), Path(item["path"]), url, signature)
                if bindings:
                    self.links[name] = Link(name, int(entry["layer_uid"]), bindings)
                    restored.append(name)
            except (KeyError, TypeError, ValueError, IndexError):
                continue
        if restored:
            self._event(None, None, "restored", links=restored)
        self._sync_timer()
        return restored

    # -- reporting -------------------------------------------------------------------

    def _event(self, link: Optional[str], channel: Optional[str], action: str, **details: Any) -> dict[str, Any]:
        entry = {"time": _now(), "link": link, "channel": channel, "action": action, **details}
        self.events.append(entry)
        return entry

    def status(self, events: int = 20) -> dict[str, Any]:
        recent = list(self.events)[-max(0, int(events)) :] if events else []
        return {
            "watching": self.host.timer_active(),
            "interval_ms": self.interval_ms,
            "generation": self.generation,
            "links": [link.to_dict() for link in self.links.values()],
            "events": recent,
        }


_live_links: Optional[LiveLinks] = None


def get_live_links() -> LiveLinks:
    """The process-wide live links (created and hooked to project events on first use)."""
    global _live_links
    if _live_links is None:
        _live_links = LiveLinks()
        _live_links.install()
    return _live_links


def shutdown_live_links() -> None:
    global _live_links
    if _live_links is not None:
        _live_links.shutdown()
        _live_links = None
