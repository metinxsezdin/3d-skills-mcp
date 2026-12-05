"""Windows backend for the live Modeler session: UI Automation, posted clicks, PrintWindow.

Nothing here takes the foreground, moves the pointer or types on the keyboard.
A Modeler started with hidden=True runs on a separate desktop that is never shown:
its windows cannot appear on the user's screen or take focus, even when a menu
command activates them. Calls about such a Modeler run on a thread bound to that
desktop, where UI Automation, window messages and PrintWindow all work.
Menus and buttons are invoked through the accessibility tree the Modeler (Qt)
publishes; its confirmation boxes publish no children, so their buttons are
located in a capture of the box and clicked with posted window messages.
"""

from __future__ import annotations

import ctypes
import functools
import struct
import subprocess
import threading
import time
import zlib
from ctypes import wintypes
from pathlib import Path

MODELER_NAMES = {"speedtree_modeler.exe"}
_MENU_POPUP_SETTLE = 0.6
_MENU_POPUP_WAIT = 5.0

_user = ctypes.WinDLL("user32", use_last_error=True)
_gdi = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
_user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user.IsWindowVisible.argtypes = [wintypes.HWND]
_user.IsWindow.argtypes = [wintypes.HWND]
_user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_user.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
_user.GetDC.argtypes = [wintypes.HWND]
_user.GetDC.restype = wintypes.HDC
_user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi.CreateCompatibleDC.restype = wintypes.HDC
_gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
_gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
_gdi.SelectObject.restype = wintypes.HANDLE
_gdi.DeleteObject.argtypes = [wintypes.HANDLE]
_gdi.DeleteDC.argtypes = [wintypes.HDC]
_gdi.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.UINT,
]
_kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]


HIDDEN_DESKTOP = "DccMcpSpeedTree"
_GENERIC_ALL = 0x10000000
_user.CreateDesktopW.restype = wintypes.HANDLE
_user.CreateDesktopW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
_user.OpenDesktopW.restype = wintypes.HANDLE
_user.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_user.SetThreadDesktop.argtypes = [wintypes.HANDLE]
_desktops = {}  # name -> handle, kept open while this process lives
_local = threading.local()


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


_kernel.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.LPCWSTR,
    ctypes.POINTER(_StartupInfo),
    ctypes.POINTER(_ProcessInformation),
]


def _desktop(name, create=True):
    """A handle to the named desktop (created on first use); None if absent and not created."""
    handle = _desktops.get(name)
    if handle is None:
        handle = (
            _user.CreateDesktopW(name, None, None, 0, _GENERIC_ALL, None)
            if create
            else _user.OpenDesktopW(name, 0, False, _GENERIC_ALL)
        )
        if not handle:
            if not create:
                return None
            raise OSError(ctypes.get_last_error(), f"Cannot create desktop {name}")
        _desktops[name] = handle
    return handle


def _bind_thread(name):
    """Attach the calling (fresh, windowless) thread to a desktop."""
    if not _user.SetThreadDesktop(_desktop(name)):
        raise OSError(ctypes.get_last_error(), f"Cannot attach to desktop {name}")
    _local.desktop = name


def _on_desktop(name, function, *args, **kwargs):
    """Run function on a new thread bound to the named desktop and return its result."""
    outcome = {}

    def run():
        try:
            _bind_thread(name)
            outcome["value"] = function(*args, **kwargs)
        except BaseException as exc:  # handed back to the caller below
            outcome["error"] = exc

    worker = threading.Thread(target=run, daemon=True, name="speedtree-hidden-desktop")
    worker.start()
    worker.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def _routed(locate):
    """Run a backend method on the desktop of the Modeler it is about."""

    def decorate(method):
        @functools.wraps(method)
        def wrapper(self, *args, **kwargs):
            desktop = locate(self, *args)
            if desktop and getattr(_local, "desktop", None) != desktop:
                return _on_desktop(desktop, method, self, *args, **kwargs)
            return method(self, *args, **kwargs)

        return wrapper

    return decorate


def _by_pid(self, pid, *_):
    return self._desktop_of(pid)


def _by_hwnd(self, hwnd, *_):
    owner = wintypes.DWORD()
    _user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    return self._desktop_of(owner.value)


def _uia():
    """Create a UI Automation client for the calling thread."""
    import comtypes
    import comtypes.client

    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as api

    return api, comtypes.client.CreateObject(api.CUIAutomation, interface=api.IUIAutomation)


def _find(api, uia, element, control_type):
    found = element.FindAll(
        api.TreeScope_Descendants,
        uia.CreatePropertyCondition(api.UIA_ControlTypePropertyId, control_type),
    )
    return [found.GetElement(i) for i in range(found.Length)]


def _process_path(pid):
    handle = _kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not _kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        return buffer.value
    finally:
        _kernel.CloseHandle(handle)


def _top_windows(pid=None):
    """Visible top-level windows as (hwnd, pid, title), optionally for one process."""
    result = []

    @_ENUM
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        _user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if (pid is None or owner.value == pid) and _user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            _user.GetWindowTextW(hwnd, title, 512)
            result.append((int(hwnd), owner.value, title.value))
        return True

    _user.EnumWindows(visit, 0)
    return result


def _pixels(hwnd):
    """Return (width, height, BGRA rows top-down) of a window, even when it is covered."""
    rect = wintypes.RECT()
    if not _user.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise OSError("Window is not available for capture")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        raise OSError("Window has no visible area; it may be minimized")
    screen = _user.GetDC(None)
    memory = _gdi.CreateCompatibleDC(screen)
    bitmap = _gdi.CreateCompatibleBitmap(screen, width, height)
    previous = _gdi.SelectObject(memory, bitmap)
    try:
        # PW_RENDERFULLCONTENT also captures the OpenGL viewport.
        if not _user.PrintWindow(hwnd, memory, 2):
            raise OSError("The window refused the capture request")
        header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not _gdi.GetDIBits(memory, bitmap, 0, height, buffer, header, 0):
            raise OSError("The captured window image could not be read")
        return width, height, buffer.raw
    finally:
        _gdi.SelectObject(memory, previous)
        _gdi.DeleteObject(bitmap)
        _gdi.DeleteDC(memory)
        _user.ReleaseDC(None, screen)


def _write_png(path, width, height, bgra, scale=1.0):
    step = max(1, round(1 / scale)) if scale < 1 else 1
    out_width, out_height = len(range(0, width, step)), len(range(0, height, step))
    rows = bytearray()
    stride = width * 4
    for y in range(0, height, step):
        line = bgra[y * stride : (y + 1) * stride]
        rows += b"\0"
        rgb = bytearray(out_width * 3)
        rgb[0::3] = line[2 :: 4 * step]
        rgb[1::3] = line[1 :: 4 * step]
        rgb[2::3] = line[0 :: 4 * step]
        rows += rgb

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", out_width, out_height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + chunk(b"IEND", b"")
    )
    return out_width, out_height


def button_centers(width, height, bgra):
    """Locate the button row of a Modeler message box from its pixels.

    The box draws its buttons right-aligned along the bottom edge on a flat
    background. Scan upwards for the first row that holds wide runs differing
    from that background and return the run centres, left to right.
    """
    stride = width * 4

    def pixel(x, y):
        offset = y * stride + x * 4
        return bgra[offset : offset + 3]

    def differs(a, b):
        return max(abs(a[i] - b[i]) for i in range(3)) > 12

    minimum = max(24, width // 16)
    for y in range(height - 6, height // 2, -1):
        background = pixel(4, y)
        runs, start = [], None
        for x in range(4, width - 2):
            if differs(pixel(x, y), background):
                if start is None:
                    start = x
                last = x
            elif start is not None and x - last > 1:
                runs.append((start, last))
                start = None
        if start is not None:
            runs.append((start, last))
        wide = [(a, b) for a, b in runs if minimum <= b - a <= width * 0.6]
        if wide and len(wide) == len(runs):
            return [((a + b) // 2, y) for a, b in wide]
    return []


class WindowsBackend:
    """Everything the live session needs from the operating system."""

    def __init__(self):
        self._hidden = set()  # process ids of Modelers on the hidden desktop

    def _desktop_of(self, pid):
        return HIDDEN_DESKTOP if pid in self._hidden else None

    def instances(self):
        """Modelers on the user's desktop and on the hidden one."""
        found = self._instances("user")
        if _desktop(HIDDEN_DESKTOP, create=False):
            hidden = _on_desktop(HIDDEN_DESKTOP, self._instances, "hidden")
            self._hidden.update(i["process_id"] for i in hidden)
            found += hidden
        return found

    def _instances(self, desktop):
        result = []
        for hwnd, pid, title in _top_windows():
            path = _process_path(pid)
            if (
                path
                and Path(path).name.casefold() in MODELER_NAMES
                and title.startswith("SpeedTree")
                and "Modeler" in title
            ):
                result.append(
                    {"process_id": pid, "window_handle": hwnd, "title": title, "desktop": desktop}
                )
        return result

    def launch(self, executable, path, background=False, hidden=False):
        if hidden:
            return self._launch_hidden(executable, path)
        startup = None
        if background:  # show the window without taking focus from the user
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 4  # SW_SHOWNOACTIVATE
        return subprocess.Popen(
            [str(executable), str(path)], cwd=str(Path(executable).parent), startupinfo=startup
        ).pid

    def _launch_hidden(self, executable, path):
        _desktop(HIDDEN_DESKTOP)
        startup = _StartupInfo()
        startup.cb = ctypes.sizeof(startup)
        startup.lpDesktop = f"WinSta0\\{HIDDEN_DESKTOP}"
        info = _ProcessInformation()
        command = ctypes.create_unicode_buffer(f'"{executable}" "{path}"')
        if not _kernel.CreateProcessW(
            None,
            command,
            None,
            None,
            False,
            0,
            None,
            str(Path(executable).parent),
            ctypes.byref(startup),
            ctypes.byref(info),
        ):
            raise OSError(ctypes.get_last_error(), "Cannot start the Modeler on the hidden desktop")
        _kernel.CloseHandle(info.hThread)
        _kernel.CloseHandle(info.hProcess)
        self._hidden.add(info.dwProcessId)
        return info.dwProcessId

    @_routed(_by_hwnd)
    def send_to_back(self, hwnd):
        """Put the window under every other window without activating it. PrintWindow
        still captures it there."""
        # HWND_BOTTOM; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        _user.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    @_routed(_by_hwnd)
    def documents(self, hwnd):
        api, uia = _uia()
        root = uia.ElementFromHandle(hwnd)
        return [
            e.CurrentName
            for e in _find(api, uia, root, api.UIA_WindowControlTypeId)
            if e.CurrentName.casefold().endswith((".spm", ".stt"))
        ]

    @_routed(_by_pid)
    def dialogs(self, pid, hwnd):
        """Other titled top-level windows of the process: message boxes and file dialogs."""
        return [
            {"window_handle": h, "title": title}
            for h, _, title in _top_windows(pid)
            if h != hwnd and title and not title.startswith("SpeedTreeModeler")
        ]

    def _expand(self, api, uia, pid, hwnd, menu):
        root = uia.ElementFromHandle(hwnd)
        top = [e for e in _find(api, uia, root, api.UIA_MenuItemControlTypeId)]
        entry = next((e for e in top if e.CurrentName == menu), None)
        if entry is None:
            raise LookupError(f"Menu not found: {menu}")
        pattern = entry.GetCurrentPattern(api.UIA_ExpandCollapsePatternId).QueryInterface(
            api.IUIAutomationExpandCollapsePattern
        )
        pattern.Expand()
        # A Modeler that is still generating opens the popup late or not at all.
        deadline = time.monotonic() + _MENU_POPUP_WAIT
        while True:
            time.sleep(_MENU_POPUP_SETTLE)
            items = []
            for handle, _, _ in _top_windows(pid):
                if handle != hwnd:
                    items += _find(
                        api, uia, uia.ElementFromHandle(handle), api.UIA_MenuItemControlTypeId
                    )
            if items or time.monotonic() > deadline:
                return pattern, items

    @_routed(_by_pid)
    def menu_items(self, pid, hwnd, menu):
        api, uia = _uia()
        pattern, items = self._expand(api, uia, pid, hwnd, menu)
        try:
            return [{"name": e.CurrentName, "enabled": bool(e.CurrentIsEnabled)} for e in items]
        finally:
            pattern.Collapse()
            time.sleep(0.2)

    @_routed(_by_pid)
    def invoke_menu(self, pid, hwnd, menu, item, wait_seconds=4.0):
        """Invoke a menu command; return a dialog it opened, if any.

        A command that opens a modal box keeps the accessibility call blocked
        until the box closes, so the call runs on its own thread.
        """
        before = {d["window_handle"] for d in self.dialogs(pid, hwnd)}
        outcome = {}

        desktop = getattr(_local, "desktop", None)

        def work():
            try:
                if desktop:
                    _bind_thread(desktop)
                api, uia = _uia()
                pattern, items = self._expand(api, uia, pid, hwnd, menu)
                target = next((e for e in items if e.CurrentName == item), None)
                if target is None:
                    pattern.Collapse()
                    outcome["error"] = f"Menu item not found: {menu} > {item}"
                elif not target.CurrentIsEnabled:
                    pattern.Collapse()
                    outcome["error"] = f"Menu item is disabled: {menu} > {item}"
                else:
                    outcome["invoking"] = True
                    target.GetCurrentPattern(api.UIA_InvokePatternId).QueryInterface(
                        api.IUIAutomationInvokePattern
                    ).Invoke()
            except Exception as exc:  # a blocked modal Invoke ends in a COM timeout
                outcome.setdefault("exception", str(exc))
            finally:
                outcome["done"] = True

        threading.Thread(target=work, daemon=True, name="speedtree-live-invoke").start()
        deadline = time.monotonic() + wait_seconds + 20
        settled = None
        while time.monotonic() < deadline:
            if "error" in outcome:
                raise LookupError(outcome["error"])
            new = [d for d in self.dialogs(pid, hwnd) if d["window_handle"] not in before]
            if new and outcome.get("invoking"):
                return {"invoked": True, "dialog": new[0]}
            if outcome.get("done"):
                if "invoking" not in outcome:
                    raise LookupError(outcome.get("exception", "Menu command was not invoked"))
                settled = settled or time.monotonic() + min(wait_seconds, 1.0)
                if time.monotonic() >= settled:
                    return {"invoked": True, "dialog": None}
            time.sleep(0.15)
        raise TimeoutError(f"Modeler did not respond to {menu} > {item}")

    @_routed(_by_hwnd)
    def window_alive(self, hwnd):
        return bool(_user.IsWindow(hwnd) and _user.IsWindowVisible(hwnd))

    @_routed(_by_hwnd)
    def capture(self, hwnd, path, scale=1.0):
        width, height, bgra = _pixels(hwnd)
        out_width, out_height = _write_png(path, width, height, bgra, scale)
        return {"path": str(path), "width": out_width, "height": out_height}

    @_routed(_by_hwnd)
    def pixels(self, hwnd):
        """(width, height, BGRA bytes top-down) of a window, even when covered or hidden."""
        return _pixels(hwnd)

    @_routed(_by_hwnd)
    def dialog_buttons(self, hwnd):
        return button_centers(*_pixels(hwnd))

    @_routed(_by_hwnd)
    def click(self, hwnd, x, y):
        position = (y << 16) | (x & 0xFFFF)
        _user.PostMessageW(hwnd, 0x0200, 0, position)  # WM_MOUSEMOVE
        time.sleep(0.15)
        _user.PostMessageW(hwnd, 0x0201, 1, position)  # WM_LBUTTONDOWN
        time.sleep(0.08)
        _user.PostMessageW(hwnd, 0x0202, 0, position)  # WM_LBUTTONUP
