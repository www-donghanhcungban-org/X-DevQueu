"""Widget Windows 11: vòng tròn ở góc phải thanh taskbar hiện số việc trong hàng đợi devq.

Chạy: pythonw scripts/widget/taskbar_widget.py [config.json]
Dữ liệu: `wsl.exe -d <distro> -- bash -lc "devq status --json"` mỗi `intervalSeconds` giây.
Màu: xám = rảnh, xanh dương = đang chạy, cam = có việc chờ, đỏ = không đọc được.
Số trong vòng tròn = việc đang chạy + đang chờ. Chuột phải để thoát.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

DEFAULTS = {"distro": "Ubuntu", "command": "devq", "intervalSeconds": 3, "size": 28, "offsetX": 0, "offsetY": 0}
ACTIVE = {"running", "blocked"}


def load_config(path: Path | None) -> dict:
    config = dict(DEFAULTS)
    if path and path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return config
        if isinstance(data, dict):
            config.update({k: data[k] for k in DEFAULTS if type(data.get(k)) is type(DEFAULTS[k])})
    config["intervalSeconds"] = max(1, config["intervalSeconds"])
    config["size"] = min(max(16, config["size"]), 64)
    return config


def summarize(data: object) -> dict:
    """Đếm việc từ kết quả `devq status --json`; dữ liệu lạ thì coi là lỗi."""
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return {"ok": False, "running": 0, "queued": 0, "count": 0}
    states = [j.get("state") for j in jobs if isinstance(j, dict)]
    running, queued = sum(s in ACTIVE for s in states), sum(s == "queued" for s in states)
    return {"ok": True, "running": running, "queued": queued, "count": running + queued}


def color(summary: dict) -> tuple[int, int, int]:
    if not summary["ok"]:
        return (200, 50, 50)
    if summary["queued"]:
        return (230, 140, 20)
    return (40, 120, 220) if summary["running"] else (110, 110, 110)


def label(summary: dict) -> str:
    if not summary["ok"]:
        return "!"
    return str(summary["count"]) if summary["count"] < 100 else "99+"


def fetch(config: dict) -> dict:
    argv = ["wsl.exe", "-d", config["distro"], "--", "bash", "-lc", f"{config['command']} status --json"]
    try:
        out = subprocess.run(argv, capture_output=True, timeout=10, creationflags=0x08000000)
        return summarize(json.loads(out.stdout.decode("utf-8", "replace")))
    except (OSError, subprocess.SubprocessError, ValueError):
        return summarize(None)


def run(config: dict) -> int:  # pragma: no cover - cần Windows và GUI thật
    import ctypes
    from ctypes import wintypes as w

    u, g, k = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
    u.DefWindowProcW.restype = ctypes.c_ssize_t
    u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.CreateWindowExW.restype = w.HWND
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    u.BeginPaint.restype = w.HDC
    k.GetModuleHandleW.restype = w.HINSTANCE
    g.CreateSolidBrush.restype = w.HBRUSH
    g.SelectObject.restype = w.HGDIOBJ
    g.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
    g.GetStockObject.restype = w.HGDIOBJ
    g.CreateFontW.restype = w.HFONT
    P, I = ctypes.c_void_p, ctypes.c_int
    u.FillRect.argtypes = [P, P, P]
    u.EndPaint.argtypes = [w.HWND, P]
    u.DrawTextW.argtypes = [P, w.LPCWSTR, I, P, w.UINT]
    u.InvalidateRect.argtypes = [w.HWND, P, w.BOOL]
    u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, w.BYTE, w.DWORD]
    g.DeleteObject.argtypes = [P]
    g.Ellipse.argtypes = [P, I, I, I, I]
    g.SetBkMode.argtypes = [P, I]
    g.SetTextColor.argtypes = [P, w.COLORREF]
    g.CreateSolidBrush.argtypes = [w.COLORREF]
    g.GetStockObject.argtypes = [I]

    size, state = config["size"], {"s": summarize(None)}
    key = 0x00FF00FF  # màu trong suốt (magenta)
    ex_style = 0x00000080 | 0x00000008 | 0x08000000 | 0x00080000  # TOOLWINDOW|TOPMOST|NOACTIVATE|LAYERED

    def place(hwnd):
        bar = u.FindWindowW("Shell_TrayWnd", None)
        r = w.RECT()
        if not bar or not u.GetWindowRect(bar, ctypes.byref(r)):
            return
        x = r.right - size - config["offsetX"]
        y = r.top + (r.bottom - r.top - size) // 2 + config["offsetY"]
        u.SetWindowPos(hwnd, w.HWND(-1), x, y, size, size, 0x0010 | 0x0040)  # NOACTIVATE|SHOWWINDOW

    def paint(hwnd):
        ps = ctypes.create_string_buffer(72)
        dc = u.BeginPaint(hwnd, ps)
        rect = w.RECT(0, 0, size, size)
        bg = g.CreateSolidBrush(key)
        u.FillRect(dc, ctypes.byref(rect), bg)
        g.DeleteObject(bg)
        red, green, blue = color(state["s"])
        fill = g.CreateSolidBrush(red | green << 8 | blue << 16)
        old = g.SelectObject(dc, fill)
        old_pen = g.SelectObject(dc, g.GetStockObject(8))  # NULL_PEN
        g.Ellipse(dc, 0, 0, size, size)
        g.SelectObject(dc, old_pen)
        g.SelectObject(dc, old)
        g.DeleteObject(fill)
        font = g.CreateFontW(-(size // 2), 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
        old_font = g.SelectObject(dc, font)
        g.SetBkMode(dc, 1)
        g.SetTextColor(dc, 0xFFFFFF)
        u.DrawTextW(dc, label(state["s"]), -1, ctypes.byref(rect), 0x25)  # CENTER|VCENTER|SINGLELINE
        g.SelectObject(dc, old_font)
        g.DeleteObject(font)
        u.EndPaint(hwnd, ps)

    def refresh(hwnd):
        state["s"] = fetch(config)
        u.InvalidateRect(hwnd, None, True)
        place(hwnd)

    wndproc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    def proc(hwnd, msg, wparam, lparam):
        if msg == 0x000F:  # WM_PAINT
            paint(hwnd)
            return 0
        if msg == 0x0113:  # WM_TIMER
            refresh(hwnd)
            return 0
        if msg == 0x0204:  # WM_RBUTTONDOWN
            u.DestroyWindow(hwnd)
            return 0
        if msg == 0x0002:  # WM_DESTROY
            u.PostQuitMessage(0)
            return 0
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    callback = wndproc(proc)

    class WndClass(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("proc", wndproc), ("cb", ctypes.c_int), ("wnd", ctypes.c_int),
                    ("inst", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE), ("bg", w.HANDLE),
                    ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

    inst = k.GetModuleHandleW(None)
    u.LoadCursorW.restype = w.HANDLE
    cursor = u.LoadCursorW(None, ctypes.cast(32512, w.LPCWSTR))  # IDC_ARROW
    cls = WndClass(0, callback, 0, 0, inst, None, cursor, None, None, "DevqWidget")
    u.RegisterClassW(ctypes.byref(cls))
    hwnd = u.CreateWindowExW(ex_style, "DevqWidget", "devq", 0x80000000, 0, 0, size, size, None, None, inst, None)
    if not hwnd:
        return 1
    u.SetLayeredWindowAttributes(hwnd, key, 0, 0x1)  # LWA_COLORKEY
    refresh(hwnd)
    u.SetTimer(hwnd, 1, config["intervalSeconds"] * 1000, None)
    msg = w.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    return 0


def main(argv: list[str]) -> int:  # pragma: no cover
    default = Path(__file__).with_name("config.json")
    return run(load_config(Path(argv[1]) if len(argv) > 1 else default))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv))
