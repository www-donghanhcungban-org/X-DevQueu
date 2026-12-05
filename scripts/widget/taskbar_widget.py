"""Widget Windows 11: sát khay hệ thống trên taskbar, ba ô chữ nhật CPU, RAM và số việc chờ của devq.

Chạy: pythonw scripts/widget/taskbar_widget.py [config.json]
Dữ liệu: `wsl.exe -d <distro> -- bash -lc "devq status --json"` mỗi `intervalSeconds` giây.
Ô CPU: % CPU của các job devq, kèm xung nhịp hiện tại (GHz) của CPU Windows. Ô RAM: đã dùng/tổng của WSL.
Ô CHỜ: số việc đang chờ trong hàng đợi (cam nếu có việc chờ, xanh nếu 0 chờ nhưng đang chạy, xám khi rảnh,
đỏ `!` khi không đọc được). Nền và viền theo giao diện sáng/tối của taskbar. Chuột phải: Làm mới, Thoát.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

DEFAULTS = {"distro": "Ubuntu", "command": "devq", "intervalSeconds": 1, "size": 40, "offsetX": 0, "offsetY": 0}
ACTIVE = {"running", "blocked"}
GIB = 1024 ** 3

# Bảng màu theo giao diện taskbar. Khoá "bg" khớp màu taskbar Windows 11 (tối #202020, sáng #F3F3F3).
THEMES = {
    False: {"bg": (32, 32, 32), "bg_alpha": 242, "border": (255, 255, 255), "border_alpha": 78,
            "title": (170, 175, 190), "track": (255, 255, 255), "track_alpha": 34, "shine": 34,
            "green": (80, 220, 160), "amber": (255, 190, 60), "red": (255, 95, 95), "blue": (90, 170, 255),
            "grey": (150, 155, 170), "text": (240, 242, 248)},
    True: {"bg": (243, 243, 243), "bg_alpha": 242, "border": (0, 0, 0), "border_alpha": 70,
           "title": (88, 94, 110), "track": (0, 0, 0), "track_alpha": 28, "shine": 0,
           "green": (16, 150, 100), "amber": (200, 120, 0), "red": (210, 45, 45), "blue": (20, 105, 220),
           "grey": (110, 115, 130), "text": (28, 30, 38)},
}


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
    config["size"] = min(max(24, config["size"]), 44)
    return config


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def summarize(data: object) -> dict:
    """Đếm việc và đọc tài nguyên từ `devq status --json`; dữ liệu lạ thì coi là lỗi."""
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return {"ok": False, "running": 0, "queued": 0, "count": 0}
    states = [j.get("state") for j in jobs if isinstance(j, dict)]
    running, queued = sum(s in ACTIVE for s in states), sum(s == "queued" for s in states)
    memory = data.get("memory") if isinstance(data.get("memory"), dict) else {}
    metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
    policy = data.get("policy") if isinstance(data.get("policy"), dict) else {}
    return {"ok": True, "running": running, "queued": queued, "count": running + queued,
            "mem_total": _number(memory.get("total")), "mem_available": _number(memory.get("available")),
            "cpu_seconds": _number(metrics.get("cpu_seconds")), "capacity": _number(policy.get("cpu_capacity"))}


def cpu_percent(previous: dict | None, current: dict, seconds: float) -> float | None:
    """CPU % của job devq giữa hai lần đọc, tính trên tổng số lõi mà devq quản lý."""
    if not previous or seconds <= 0:
        return None
    before, after = previous.get("cpu_seconds"), current.get("cpu_seconds")
    if before is None or after is None or after < before:
        return None
    capacity = current.get("capacity") or 1.0
    return min(100.0, (after - before) / seconds / capacity * 100)


def is_light(rgb: tuple[int, int, int]) -> bool:
    """Nền có sáng không (độ sáng cảm nhận trên 140/255)."""
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 140


def ghz_text(mhz: float | None) -> str:
    return "" if not mhz or mhz <= 0 else f"{mhz / 1000:.1f}GHz"


def load_color(fraction: float | None, theme: dict) -> tuple[int, int, int]:
    """Màu theo mức tải: xanh lá dưới 60%, vàng dưới 85%, đỏ từ 85%."""
    if fraction is None:
        return theme["grey"]
    return theme["green"] if fraction < 0.6 else theme["amber"] if fraction < 0.85 else theme["red"]


def boxes(summary: dict, cpu: float | None, light: bool = False,
          mhz: float | None = None) -> list[tuple[str, str, tuple[int, int, int], float | None]]:
    """Ba ô: (tiêu đề, giá trị, màu, tỉ lệ thanh tải 0..1 hoặc None) cho CPU, RAM, CHỜ."""
    theme = THEMES[light]
    cpu_fraction = None if cpu is None else min(max(cpu / 100, 0.0), 1.0)
    cpu_title = " ".join(part for part in ("CPU", ghz_text(mhz)) if part)
    cpu_box = (cpu_title, "--" if cpu is None else f"{cpu:.0f}%", load_color(cpu_fraction, theme), cpu_fraction)
    total, available = summary.get("mem_total"), summary.get("mem_available")
    if not summary["ok"] or total is None or available is None or total <= 0:
        ram_box = ("RAM", "--", theme["grey"], None)
    else:
        used = min(max((total - available) / total, 0.0), 1.0)
        ram_box = ("RAM", f"{(total - available) / GIB:.1f}/{total / GIB:.0f}G", load_color(used, theme), used)
    if not summary["ok"]:
        wait_box = ("CHỜ", "!", theme["red"], None)
    elif summary["queued"]:
        queued = summary["queued"]
        wait_box = ("CHỜ", str(queued) if queued < 100 else "99+", theme["amber"], min(queued / 10, 1.0))
    else:
        wait_box = ("CHỜ", "0", theme["blue"] if summary["running"] else theme["grey"], None)
    return [cpu_box, ram_box, wait_box]


def fetch(config: dict) -> dict:
    argv = ["wsl.exe", "-d", config["distro"], "--", "bash", "-lc", f"{config['command']} status --json"]
    try:
        out = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=10,
                             creationflags=0x08000000)
        return summarize(json.loads(out.stdout.decode("utf-8", "replace")))
    except (OSError, subprocess.SubprocessError, ValueError):
        return summarize(None)


def system_is_light() -> bool:  # pragma: no cover - chỉ có trên Windows
    """True nếu taskbar đang dùng giao diện sáng."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return bool(winreg.QueryValueEx(key, "SystemUsesLightTheme")[0])
    except (ImportError, OSError):
        return False


def cpu_mhz() -> float | None:  # pragma: no cover - chỉ có trên Windows
    """Xung nhịp hiện tại cao nhất trong các luồng CPU của Windows (MHz)."""
    import ctypes
    import os
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint32) for n in
                    ("number", "max_mhz", "current_mhz", "mhz_limit", "max_idle", "current_idle")]

    count = os.cpu_count() or 1
    buffer = (Info * count)()
    call = ctypes.windll.powrprof.CallNtPowerInformation
    call.argtypes = [ctypes.c_int, ctypes.c_void_p, w.ULONG, ctypes.c_void_p, w.ULONG]
    if call(11, None, 0, ctypes.byref(buffer), ctypes.sizeof(buffer)) != 0:  # ProcessorInformation
        return None
    return float(max(item.current_mhz for item in buffer)) or None


def run(config: dict) -> int:  # pragma: no cover - cần Windows và GUI thật
    import ctypes
    import threading
    import time
    from ctypes import wintypes as w

    u, g, k, gp = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32, ctypes.windll.gdiplus
    P, I, F, UI, W = ctypes.c_void_p, ctypes.c_int, ctypes.c_float, ctypes.c_uint, ctypes.c_wchar_p
    signatures = {
        "GdiplusStartup": [P, P, P], "GdiplusShutdown": [P], "GdipCreateBitmapFromScan0": [I, I, I, I, P, P],
        "GdipGetImageGraphicsContext": [P, P], "GdipSetSmoothingMode": [P, I], "GdipSetTextRenderingHint": [P, I],
        "GdipSetPixelOffsetMode": [P, I], "GdipGraphicsClear": [P, UI], "GdipCreateSolidFill": [UI, P],
        "GdipDeleteBrush": [P], "GdipCreateLineBrush": [P, P, UI, UI, I, P], "GdipCreatePen1": [UI, F, I, P],
        "GdipDeletePen": [P], "GdipCreatePath": [I, P], "GdipAddPathArc": [P, F, F, F, F, F, F],
        "GdipClosePathFigure": [P], "GdipDeletePath": [P], "GdipFillPath": [P, P, P], "GdipDrawPath": [P, P, P],
        "GdipCreateFontFamilyFromName": [W, P, P], "GdipCreateFont": [P, F, I, I, P], "GdipDeleteFont": [P],
        "GdipDeleteFontFamily": [P], "GdipCreateStringFormat": [I, I, P], "GdipSetStringFormatAlign": [P, I],
        "GdipSetStringFormatLineAlign": [P, I], "GdipDeleteStringFormat": [P], "GdipDrawString": [P, W, I, P, P, P, P],
        "GdipDeleteGraphics": [P], "GdipDisposeImage": [P],
    }
    for name, argtypes in signatures.items():
        getattr(gp, name).argtypes = argtypes
    u.DefWindowProcW.restype = ctypes.c_ssize_t
    u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.CreateWindowExW.restype = w.HWND
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, I, I, I, I, w.HWND, w.HMENU,
                                  w.HINSTANCE, w.LPVOID]
    u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    u.FindWindowExW.restype = w.HWND
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, I, I, I, I, w.UINT]
    u.UpdateLayeredWindow.argtypes = [w.HWND, P, P, P, P, P, w.COLORREF, P, w.DWORD]
    u.CreatePopupMenu.restype = P
    u.AppendMenuW.argtypes = [P, w.UINT, P, w.LPCWSTR]
    u.TrackPopupMenu.argtypes = [P, w.UINT, I, I, I, w.HWND, P]
    u.DestroyMenu.argtypes = [P]
    u.SetForegroundWindow.argtypes = [w.HWND]
    u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    u.SetProcessDpiAwarenessContext.argtypes = [P]
    u.GetDC.restype = P
    u.ReleaseDC.argtypes = [w.HWND, P]
    k.GetModuleHandleW.restype = w.HINSTANCE
    g.CreateCompatibleDC.restype = P
    g.CreateCompatibleDC.argtypes = [P]
    g.CreateDIBSection.restype = P
    g.CreateDIBSection.argtypes = [P, P, w.UINT, P, P, w.DWORD]
    g.SelectObject.restype = P
    g.SelectObject.argtypes = [P, P]

    try:  # sắc nét trên màn hình có tỉ lệ phóng: tự xử lý DPI thay vì để Windows phóng bitmap
        u.SetProcessDpiAwarenessContext(P(-4))  # PER_MONITOR_AWARE_V2
        scale = u.GetDpiForSystem() / 96
    except (AttributeError, OSError):
        scale = 1.0

    def px(value: float) -> int:
        return max(1, round(value * scale))

    height, gap = px(config["size"]), px(4)
    widths = [px(78), px(96), px(58)]  # CPU, RAM, CHỜ
    width = sum(widths) + gap * 2
    state = {"s": summarize(None), "cpu": None, "prev": None, "t": 0.0, "pos": (0, 0), "mhz": None, "light": False, "bg": None}

    class GpInput(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("callback", P), ("no_thread", I), ("no_codecs", I)]

    token = ctypes.c_size_t()
    gp.GdiplusStartup(ctypes.byref(token), ctypes.byref(GpInput(1, None, 0, 0)), None)

    class BitmapInfo(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
                    ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                    ("image", ctypes.c_uint32), ("xppm", ctypes.c_int32), ("yppm", ctypes.c_int32),
                    ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]

    screen = u.GetDC(None)
    memdc = g.CreateCompatibleDC(screen)
    pixels = P()
    dib = g.CreateDIBSection(memdc, ctypes.byref(BitmapInfo(40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)),
                             0, ctypes.byref(pixels), None, 0)
    u.ReleaseDC(None, screen)
    g.SelectObject(memdc, dib)
    bitmap, gfx = P(), P()
    gp.GdipCreateBitmapFromScan0(width, height, width * 4, 0x000E200B, pixels, ctypes.byref(bitmap))  # PARGB
    gp.GdipGetImageGraphicsContext(bitmap, ctypes.byref(gfx))
    gp.GdipSetSmoothingMode(gfx, 4)  # chống răng cưa
    gp.GdipSetPixelOffsetMode(gfx, 2)
    gp.GdipSetTextRenderingHint(gfx, 4)  # ANTIALIAS

    def argb(rgb, alpha=255):
        return alpha << 24 | rgb[0] << 16 | rgb[1] << 8 | rgb[2]

    def solid(rgb, alpha=255):
        brush = P()
        gp.GdipCreateSolidFill(argb(rgb, alpha), ctypes.byref(brush))
        return brush

    def gradient(x1, y1, x2, y2, top, bottom):
        brush = P()
        gp.GdipCreateLineBrush((F * 2)(x1, y1), (F * 2)(x2, y2), argb(top[:3], top[3]), argb(bottom[:3], bottom[3]), 0, ctypes.byref(brush))
        return brush

    def rounded(x, y, wd, ht, radius):
        path, d = P(), radius * 2
        gp.GdipCreatePath(0, ctypes.byref(path))
        for ax, ay, start in ((x, y, 180), (x + wd - d, y, 270), (x + wd - d, y + ht - d, 0), (x, y + ht - d, 90)):
            gp.GdipAddPathArc(path, ax, ay, d, d, start, 90)
        gp.GdipClosePathFigure(path)
        return path

    def fill(path, brush):
        gp.GdipFillPath(gfx, brush, path)
        gp.GdipDeleteBrush(brush)

    family, fmt = P(), P()
    gp.GdipCreateFontFamilyFromName("Segoe UI", None, ctypes.byref(family))
    gp.GdipCreateStringFormat(0x1000, 0, ctypes.byref(fmt))  # NoWrap
    gp.GdipSetStringFormatLineAlign(fmt, 1)  # giữa theo chiều dọc
    title_font, value_font = P(), P()
    gp.GdipCreateFont(family, F(height * 0.215), 1, 2, ctypes.byref(title_font))  # bold, pixel
    gp.GdipCreateFont(family, F(height * 0.40), 1, 2, ctypes.byref(value_font))

    def label(value, font, rgb, x, y, wd, ht):
        brush, rect = solid(rgb), (F * 4)(x, y, wd, ht)
        gp.GdipDrawString(gfx, value, -1, font, rect, fmt, brush)
        gp.GdipDeleteBrush(brush)

    def render():
        theme = THEMES[state["light"]]
        gp.GdipGraphicsClear(gfx, 0)
        x, radius, pad = 0.0, height * 0.10, height * 0.22
        for (title, value, rgb, fraction), cell in zip(
                boxes(state["s"], state["cpu"], state["light"], state["mhz"]), widths):
            card = rounded(x + 0.5, 0.5, cell - 1, height - 1, radius)
            fill(card, solid(state["bg"] or theme["bg"], 255 if state["bg"] else theme["bg_alpha"]))  # nền = màu taskbar
            if theme["shine"]:
                fill(card, gradient(0, 0, 0, height, (255, 255, 255, theme["shine"]), (255, 255, 255, 3)))
            pen = P()
            gp.GdipCreatePen1(argb(theme["border"], theme["border_alpha"]), F(max(1.0, scale * 1.2)), 2,
                              ctypes.byref(pen))
            gp.GdipDrawPath(gfx, pen, card)  # viền
            gp.GdipDeletePen(pen)
            gp.GdipDeletePath(card)
            label(title, title_font, theme["title"], x + pad, height * 0.07, cell - pad, height * 0.36)
            label(value, value_font, rgb, x + pad, height * 0.34, cell - pad, height * 0.40)
            bar_h, bar_y, bar_w = max(3.0, height * 0.075), height * 0.80, cell - pad * 2
            track = rounded(x + pad, bar_y, bar_w, bar_h, bar_h / 2)
            fill(track, solid(theme["track"], theme["track_alpha"]))
            gp.GdipDeletePath(track)
            if fraction is not None:
                span = max(bar_h, bar_w * fraction)
                bar = rounded(x + pad, bar_y, span, bar_h, bar_h / 2)
                shade = tuple(min(255, c + 45) for c in rgb) if not state["light"] else rgb
                fill(bar, gradient(x + pad, 0, x + pad + span + 1, 0, (*rgb, 255), (*shade, 255)))
                gp.GdipDeletePath(bar)
            x += cell + gap
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)  # AC_SRC_OVER, alpha từng điểm ảnh
        pos, size = (ctypes.c_long * 2)(*state["pos"]), (ctypes.c_long * 2)(width, height)
        origin = (ctypes.c_long * 2)(0, 0)
        u.UpdateLayeredWindow(hwnd, None, pos, size, memdc, origin, 0, blend, 2)  # ULW_ALPHA

    def place():
        bar = u.FindWindowW("Shell_TrayWnd", None)
        r = w.RECT()
        if not bar or not u.GetWindowRect(bar, ctypes.byref(r)):
            return
        right = r.right
        tray = u.FindWindowExW(bar, None, "TrayNotifyWnd", None)
        t = w.RECT()
        if tray and u.GetWindowRect(tray, ctypes.byref(t)) and r.left < t.left < r.right:
            right = t.left  # neo sát mép trái khay hệ thống
        state["pos"] = (right - width - round(config["offsetX"] * scale),
                        r.top + (r.bottom - r.top - height) // 2 + round(config["offsetY"] * scale))

    stop, wake = threading.Event(), threading.Event()

    def worker():
        """Luồng nền: lấy dữ liệu mỗi `intervalSeconds` giây rồi báo luồng giao diện vẽ lại."""
        while not stop.is_set():
            started = time.monotonic()
            current = fetch(config)
            now = time.monotonic()
            state["cpu"] = cpu_percent(state["prev"], current, now - state["t"])
            state["prev"], state["t"], state["s"] = (current if current["ok"] else None), now, current
            state["mhz"] = cpu_mhz()
            if state["bg"] is None:  # chưa lấy được màu taskbar thì theo giao diện hệ thống
                state["light"] = system_is_light()
            u.PostMessageW(hwnd, 0x8001, 0, 0)  # WM_APP + 1
            wake.wait(max(0.0, config["intervalSeconds"] - (time.monotonic() - started)))
            wake.clear()

    g.GetPixel.argtypes = [P, I, I]
    g.GetPixel.restype = w.DWORD

    def sample_taskbar():
        """Màu taskbar thật ngay bên trái widget (khớp cả khi taskbar đổi màu theo hình nền/màu nhấn)."""
        x, y = state["pos"][0] - px(6), state["pos"][1] + height // 2
        if x < 0:
            return None
        dc = u.GetDC(None)
        value = g.GetPixel(dc, x, y)
        u.ReleaseDC(None, dc)
        return None if value == 0xFFFFFFFF else (value & 0xFF, value >> 8 & 0xFF, value >> 16 & 0xFF)

    def refresh():
        place()
        state["bg"] = sample_taskbar() or state["bg"]
        if state["bg"]:
            state["light"] = is_light(state["bg"])
        render()
        u.SetWindowPos(hwnd, w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)  # giữ trên cùng

    def menu():
        pop = u.CreatePopupMenu()
        u.AppendMenuW(pop, 0, 1, "Làm mới")
        u.AppendMenuW(pop, 0, 2, "Thoát")
        point = w.POINT()
        u.GetCursorPos(ctypes.byref(point))
        u.SetForegroundWindow(hwnd)
        choice = u.TrackPopupMenu(pop, 0x0100 | 0x0020, point.x, point.y, 0, hwnd, None)  # RETURNCMD|BOTTOMALIGN
        u.DestroyMenu(pop)
        if choice == 1:
            wake.set()
        elif choice == 2:
            u.DestroyWindow(hwnd)

    wndproc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    def proc(handle, msg, wparam, lparam):
        if msg == 0x8001:  # có dữ liệu mới từ luồng nền
            refresh()
            return 0
        if msg == 0x0205:  # WM_RBUTTONUP
            menu()
            return 0
        if msg == 0x0002:  # WM_DESTROY
            u.PostQuitMessage(0)
            return 0
        return u.DefWindowProcW(handle, msg, wparam, lparam)

    callback = wndproc(proc)

    class WndClass(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("proc", wndproc), ("cb", ctypes.c_int), ("wnd", ctypes.c_int),
                    ("inst", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE), ("bg", w.HANDLE),
                    ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

    inst = k.GetModuleHandleW(None)
    u.LoadCursorW.restype = w.HANDLE
    cursor = u.LoadCursorW(None, ctypes.cast(32512, w.LPCWSTR))  # IDC_ARROW
    u.RegisterClassW(ctypes.byref(WndClass(0, callback, 0, 0, inst, None, cursor, None, None, "DevqWidget")))
    ex_style = 0x00000080 | 0x00000008 | 0x08000000 | 0x00080000  # TOOLWINDOW|TOPMOST|NOACTIVATE|LAYERED
    hwnd = u.CreateWindowExW(ex_style, "DevqWidget", "devq", 0x80000000, 0, 0, width, height, None, None, inst, None)
    if not hwnd:
        return 1
    refresh()
    threading.Thread(target=worker, daemon=True).start()
    msg = w.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    stop.set()
    wake.set()
    gp.GdipDeleteGraphics(gfx)
    gp.GdipDisposeImage(bitmap)
    gp.GdiplusShutdown(token)
    return 0


def main(argv: list[str]) -> int:  # pragma: no cover
    default = Path(__file__).with_name("config.json")
    return run(load_config(Path(argv[1]) if len(argv) > 1 else default))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv))
