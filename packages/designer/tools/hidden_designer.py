"""Run Substance 3D Designer on a separate, never-shown Windows desktop.

Nothing Designer opens (its main window, dialogs, progress popups) can appear on the
user's screen or take focus. The embedded MCP server still listens on localhost and
registers itself with the DCC-MCP gateway as usual.

    python tools/hidden_designer.py start [--timeout 180] [--launcher PATH]
    python tools/hidden_designer.py status
    python tools/hidden_designer.py stop
    python tools/hidden_designer.py screenshot OUT.png   # PrintWindow of the hidden main window

``start`` returns once the adapter's service entry is in the live registry and
prints it as JSON. The desktop lives as long as Designer runs on it.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

DESKTOP = "DccMcpDesignerHidden"
EXE_NAME = "Adobe Substance 3D Designer.exe"
DCC_TYPE = "substance3d_designer"
HOME = Path.home() / ".dcc-mcp"
REGISTRY = HOME / "registry-live" / "services.json"
DEFAULT_LAUNCHER = HOME / DCC_TYPE / "launchers" / f"{DCC_TYPE}.cmd"
STATE = HOME / DCC_TYPE / "hidden_session.json"
DEFAULT_CONFIG = (
    Path(os.environ.get("LOCALAPPDATA", ""))
    / "Adobe"
    / "Adobe Substance 3D Designer"
    / "16.0"
    / "default_configuration.sbscfg"
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class STARTUPINFOW(ctypes.Structure):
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


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
user32.OpenDesktopW.restype = wintypes.HANDLE
user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumDesktopWindows.argtypes = [wintypes.HANDLE, WNDENUMPROC, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.UINT,
]
kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.LPCWSTR,
    ctypes.POINTER(STARTUPINFOW),
    ctypes.POINTER(PROCESS_INFORMATION),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

GENERIC_ALL = 0x10000000
CREATE_NO_WINDOW = 0x08000000


def designer_pids() -> list[int]:
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/FO", "CSV", "/NH"], capture_output=True, text=True
    ).stdout
    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].strip('"') == EXE_NAME:
            pids.append(int(parts[1]))
    return pids


def registry_entries() -> list[dict]:
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if e.get("dcc_type") == DCC_TYPE]


def live_entry(pids: list[int]) -> dict | None:
    for entry in registry_entries():
        if entry.get("pid") in pids:
            return entry
    return None


def hidden_pid() -> int | None:
    """PID of the Designer this tool started, if it is still running.

    Other Designer instances (the user's own, on the visible desktop) are never touched.
    """
    try:
        pid = int(json.loads(STATE.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pid if pid in designer_pids() else None


def start(timeout: float, launcher: Path, config: Path | None) -> int:
    pid = hidden_pid()
    if pid:
        entry = live_entry([pid])
        print(json.dumps({"status": "already_running", "pid": pid, "service": entry}, indent=2))
        return 0 if entry else 2
    before = set(designer_pids())
    if before:
        # Designer is single-instance: a second launch hands its arguments to the running
        # instance over IPC and exits, so nothing would start on the hidden desktop.
        print(
            json.dumps(
                {
                    "status": "blocked_by_other_instance",
                    "pids": sorted(before),
                    "why": "Designer allows one instance per user; close the other one first.",
                }
            ),
            file=sys.stderr,
        )
        return 3
    if not launcher.is_file():
        print(f"launcher not found: {launcher} (run the adapter installer first)", file=sys.stderr)
        return 1
    desk = user32.CreateDesktopW(DESKTOP, None, None, 0, GENERIC_ALL, None)
    if not desk:
        raise OSError(ctypes.get_last_error(), "CreateDesktop failed")
    args = f'"{launcher}"'
    if config is not None and config.is_file():
        args += f' --config-file "{config}"'
    line = f'cmd /c "{args}"'
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = f"WinSta0\\{DESKTOP}"
    pi = PROCESS_INFORMATION()
    if not kernel32.CreateProcessW(
        None,
        ctypes.create_unicode_buffer(line),
        None,
        None,
        False,
        CREATE_NO_WINDOW,
        None,
        str(launcher.parent),
        ctypes.byref(si),
        ctypes.byref(pi),
    ):
        user32.CloseDesktop(desk)
        raise OSError(ctypes.get_last_error(), "CreateProcess failed")
    kernel32.CloseHandle(pi.hProcess)
    kernel32.CloseHandle(pi.hThread)
    started = time.monotonic()
    pid = None
    try:
        while time.monotonic() - started < timeout:
            time.sleep(2)
            if pid is None:
                new = [p for p in designer_pids() if p not in before]
                if new:
                    pid = new[0]
                    STATE.write_text(json.dumps({"pid": pid, "desktop": DESKTOP}), encoding="utf-8")
                continue
            if pid not in designer_pids():
                print(json.dumps({"status": "exited", "pid": pid}), file=sys.stderr)
                return 1
            entry = live_entry([pid])
            if entry:
                print(
                    json.dumps(
                        {"status": "ready", "pid": pid, "seconds": round(time.monotonic() - started), "service": entry},
                        indent=2,
                    )
                )
                return 0
        print(json.dumps({"status": "timeout", "pid": pid}), file=sys.stderr)
        return 1
    finally:
        # Designer's own threads keep the desktop alive; our handle is no longer needed.
        user32.CloseDesktop(desk)


def stop() -> int:
    pid = hidden_pid()
    if not pid:
        print("no hidden Designer running")
        return 0
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    STATE.unlink(missing_ok=True)
    print(f"stopped {pid}")
    return 0


def status() -> int:
    pid = hidden_pid()
    print(json.dumps({"pid": pid, "service": live_entry([pid]) if pid else None}, indent=2))
    return 0 if pid else 1


def _hidden_windows() -> list[tuple[int, str, bool]]:
    desk = user32.OpenDesktopW(DESKTOP, 0, False, GENERIC_ALL)
    if not desk:
        return []
    pid = hidden_pid()
    pids = {pid} if pid else set()
    found: list[tuple[int, str, bool]] = []

    @WNDENUMPROC
    def cb(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            found.append((hwnd, buf.value, bool(user32.IsWindowVisible(hwnd))))
        return True

    try:
        user32.EnumDesktopWindows(desk, cb, 0)
    finally:
        user32.CloseDesktop(desk)
    return found


def windows() -> int:
    for hwnd, title, visible in _hidden_windows():
        if title:
            print(f"{hwnd:#x} visible={visible} {title!r}")
    return 0


def _on_hidden_desktop(function, *args):
    """Run function on a fresh thread attached to the hidden desktop.

    Window geometry and PrintWindow do not work across desktops, so capture must run
    from a thread that lives on the same desktop as Designer.
    """
    outcome: dict = {}

    def run() -> None:
        desk = user32.OpenDesktopW(DESKTOP, 0, False, GENERIC_ALL)
        try:
            if not desk or not user32.SetThreadDesktop(desk):
                raise OSError(ctypes.get_last_error(), "cannot attach to the hidden desktop")
            outcome["value"] = function(*args)
        except BaseException as exc:  # handed back to the caller
            outcome["error"] = exc
        finally:
            if desk:
                user32.CloseDesktop(desk)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


def screenshot(out: Path) -> int:
    return _on_hidden_desktop(_screenshot, out)


def _screenshot(out: Path) -> int:
    candidates = [w for w in _hidden_windows() if w[2] and w[1]]
    if not candidates:
        print("no visible Designer window on the hidden desktop", file=sys.stderr)
        return 1

    def area(hwnd: int) -> int:
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return (rect.right - rect.left) * (rect.bottom - rect.top)

    hwnd = max((w[0] for w in candidates if "Designer" in w[1]), key=area, default=candidates[0][0])
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        print("Designer window has no size", file=sys.stderr)
        return 1
    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(hwnd, mem, 2)  # PW_RENDERFULLCONTENT
    header = (ctypes.c_uint32 * 10)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, header, 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    from PIL import Image  # noqa: PLC0415 - optional dependency for screenshots only

    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(out)
    print(f"{out} {w}x{h}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_start = sub.add_parser("start")
    p_start.add_argument("--timeout", type=float, default=180)
    p_start.add_argument("--launcher", type=Path, default=DEFAULT_LAUNCHER)
    p_start.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    sub.add_parser("stop")
    sub.add_parser("status")
    sub.add_parser("windows")
    p_shot = sub.add_parser("screenshot")
    p_shot.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    if args.cmd == "start":
        return start(args.timeout, args.launcher, args.config)
    if args.cmd == "stop":
        return stop()
    if args.cmd == "status":
        return status()
    if args.cmd == "windows":
        return windows()
    return screenshot(args.out)


if __name__ == "__main__":
    sys.exit(main())
