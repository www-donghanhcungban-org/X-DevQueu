"""Widget taskbar Windows 11 của DevQueue: hai ô CPU và RAM của Windows.

Module này chỉ dùng thư viện chuẩn và độc lập với phần còn lại của gói `devqueue`, nên chạy được bằng
Python của Windows (bản cài được chép ra `%LOCALAPPDATA%\\DevqWidget`) lẫn từ WSL qua `python3 -m devqueue`.

    python -m devqueue install [--start] [--reset-config]   # chép widget, bật tự khởi động khi đăng nhập Windows
    python -m devqueue status | uninstall [--purge]        # xem trạng thái / thoát widget, tắt tự khởi động
    python devqueue/widget.py [run [config.json]]    # (Windows) chạy widget trực tiếp

CPU: % toàn máy Windows kèm xung nhịp (GHz), công suất gói (W) và nhiệt độ (°C) nếu có cảm biến.
RAM: đã dùng/tổng RAM Windows. Hai ô này không phụ thuộc WSL.
Nền và viền theo taskbar.
Cả taskbar thành một cảnh thiên nhiên động (`widget_nature.py`): cá bơi, chim bay, thú chạy nhảy luồn qua các
biểu tượng ứng dụng; đổi cảnh mỗi `natureMinutes` phút (dưới nước, bờ biển, rừng, bầu trời, đồng cỏ, thảo
nguyên). Khi cảnh đang phủ, hai ô trong suốt không viền, nhãn xanh đậm theo màu nền taskbar.
Chuột phải: Làm mới, Đổi cảnh, Bật/tắt cảnh thiên nhiên, Thoát. Cấu hình tuỳ chọn: `config.json` cạnh file
widget (xem DEFAULTS).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULTS = {"intervalSeconds": 1, "size": 32, "offsetX": 0, "offsetY": 0,
            "nature": True, "natureMinutes": 5, "natureFps": 20}
GIB = 1024 ** 3

# Bảng màu theo giao diện taskbar. Khoá "bg" khớp màu taskbar Windows 11 (tối #202020, sáng #F3F3F3).
THEMES = {
    False: {"bg": (32, 32, 32), "bg_alpha": 242, "border": (255, 255, 255), "border_alpha": 48,
            "title": (190, 198, 210), "track": (255, 255, 255), "track_alpha": 42, "shine": 24,
            "green": (56, 220, 134), "yellow": (255, 224, 67),
            "orange": (255, 140, 0), "red": (255, 91, 102), "blue": (90, 170, 255),
            "grey": (150, 155, 170), "text": (240, 242, 248)},
    True: {"bg": (243, 243, 243), "bg_alpha": 242, "border": (0, 0, 0), "border_alpha": 42,
           "title": (73, 82, 96), "track": (0, 0, 0), "track_alpha": 35, "shine": 0,
           "green": (0, 140, 76), "yellow": (153, 108, 0),
           "orange": (255, 140, 0), "red": (200, 30, 50), "blue": (20, 105, 220),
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
    config["natureMinutes"] = min(max(1, config["natureMinutes"]), 120)
    config["natureFps"] = min(max(5, config["natureFps"]), 60)
    return config


NATURE_FILE = "widget_nature.py"


def load_nature(folder: Path | None = None):
    """Nạp module cảnh thiên nhiên nằm cạnh file widget (cả bản trong gói lẫn bản đã cài); thiếu thì None."""
    import importlib.util

    path = (folder or Path(__file__).resolve().parent) / NATURE_FILE
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("devq_widget_nature", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cpu_busy(previous: tuple[int, int, int] | None, current: tuple[int, int, int] | None) -> float | None:
    """CPU % toàn máy Windows giữa hai lần đọc `GetSystemTimes` (idle, kernel gồm cả idle, user)."""
    if previous is None or current is None:
        return None
    idle, kernel, user = (after - before for before, after in zip(previous, current))
    total = kernel + user
    if total <= 0:
        return None
    return min(100.0, max(0.0, (total - idle) / total * 100))


def is_light(rgb: tuple[int, int, int]) -> bool:
    """Nền có sáng không (độ sáng cảm nhận trên 140/255)."""
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 140


def ghz_text(mhz: float | None) -> str:
    return "" if not mhz or mhz <= 0 else f"{mhz / 1000:.2f}GHz"


def load_color(fraction: float | None, theme: dict) -> tuple[int, int, int]:
    """Xanh lá đến 70%, vàng >70%, cam >80%, đỏ >90%."""
    if fraction is None:
        return theme["grey"]
    return (theme["green"] if fraction <= 0.7 else theme["yellow"] if fraction <= 0.8 else
            theme["orange"] if fraction <= 0.9 else theme["red"])


def cpu_values(load, color, watts: float | None, celsius: float | None, theme: dict):
    """Giữ màu % theo tải, tô riêng nhiệt độ. Bỏ qua từng cảm biến thiếu dữ liệu."""
    values = [(load, color)]
    if watts is not None:
        values.append((f"{watts:.0f}W", theme["blue"]))
    if celsius is not None:
        degrees = round(celsius)
        key = "red" if degrees >= 90 else "orange" if degrees >= 80 else "text"
        values.append((f"{degrees}°C", theme[key]))
    return values


def boxes(cpu: float | None, light: bool = False, mhz: float | None = None,
          mem: tuple[float, float] | None = None) -> list[list[tuple[str, str, tuple[int, int, int], float | None]]]:
    """Hai ô, mỗi ô là danh sách cột (tiêu đề, giá trị, màu, tỉ lệ thanh tải 0..1 hoặc None).

    Ô 1 CPU và ô 2 RAM có một cột, của Windows (`mem` = (tổng, còn trống) tính bằng byte).
    """
    theme = THEMES[light]
    cpu_fraction = None if cpu is None else min(max(cpu / 100, 0.0), 1.0)
    cpu_title = " ".join(part for part in ("CPU", ghz_text(mhz)) if part)
    cpu_box = (cpu_title, "--" if cpu is None else f"{cpu:.0f}%", load_color(cpu_fraction, theme), cpu_fraction)
    total, available = mem if mem else (None, None)
    if total is None or available is None or total <= 0:
        ram_box = ("RAM", "--", theme["grey"], None)
    else:
        used = min(max((total - available) / total, 0.0), 1.0)
        ram_box = ("RAM", f"{(total - available) / GIB:.0f}/{total / GIB:.0f}G", load_color(used, theme), used)
    return [[cpu_box], [ram_box]]


def system_is_light() -> bool:  # pragma: no cover - chỉ có trên Windows
    """True nếu taskbar đang dùng giao diện sáng."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return bool(winreg.QueryValueEx(key, "SystemUsesLightTheme")[0])
    except (ImportError, OSError):
        return False


def system_cpu_times() -> tuple[int, int, int] | None:  # pragma: no cover - chỉ có trên Windows
    """(idle, kernel, user) của toàn máy Windows, đơn vị 100 ns."""
    import ctypes
    from ctypes import wintypes as w

    idle, kernel, user = w.FILETIME(), w.FILETIME(), w.FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    return tuple(t.dwHighDateTime << 32 | t.dwLowDateTime for t in (idle, kernel, user))


def system_memory() -> tuple[float, float] | None:  # pragma: no cover - chỉ có trên Windows
    """(tổng, còn trống) RAM vật lý của Windows, đơn vị byte."""
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                    ("available", ctypes.c_uint64), ("page_total", ctypes.c_uint64),
                    ("page_available", ctypes.c_uint64), ("virtual_total", ctypes.c_uint64),
                    ("virtual_available", ctypes.c_uint64), ("extended", ctypes.c_uint64)]

    status = MemoryStatus(ctypes.sizeof(MemoryStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return float(status.total), float(status.available)


def aggregate_actual_frequency(samples) -> float | None:
    """Ưu tiên giá trị tổng Windows; nếu thiếu thì tính trung bình các bộ xử lý hợp lệ."""
    total, values = None, []
    for name, status, value in samples:
        if not name or status not in (0, 1) or not math.isfinite(value) or value <= 0:
            continue
        if name.lower() == "_total":
            total = value
        elif name.rsplit(",", 1)[-1].isdigit():
            values.append(value)
    return total if total is not None else math.fsum(values) / len(values) if values else None


def package_watts(samples) -> float | None:
    """Energy Meter trả mW. Chỉ lấy gói CPU, không cộng lại các miền con PP0, PP1."""
    for name, status, value in samples:
        if (name and name.lower() == "rapl_package0_pkg" and status in (0, 1)
                and math.isfinite(value) and value >= 0):
            return value / 1000
    return None


def package_celsius(samples) -> float | None:
    """Dùng cảm biến gói Intel ESIF (_0), tránh lấy nhầm GPU, vỏ máy hoặc giá trị ngoài thang °C."""
    for name, status, value in samples:
        if (name and name.upper().startswith(r"PCI\VEN_8086&DEV_") and name.endswith("_0")
                and status in (0, 1) and 0 < value <= 125):
            return value
    return None


class PdhCounter:  # pragma: no cover - PDH chỉ có trên Windows
    """Tách truy vấn để lỗi một nguồn dữ liệu không ảnh hưởng các nguồn còn lại."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        self.ct, self.w = ctypes, w
        self.query, self.counter, self.primed = ctypes.c_void_p(), ctypes.c_void_p(), False
        self.pdh = ctypes.WinDLL("pdh")

        class Value(ctypes.Structure):
            _fields_ = [("status", w.DWORD), ("value", ctypes.c_double)]

        class Item(ctypes.Structure):
            _fields_ = [("name", w.LPWSTR), ("value", Value)]

        self.Item = Item
        P = ctypes.c_void_p
        signatures = {
            "PdhOpenQueryW": [w.LPCWSTR, ctypes.c_size_t, P],
            "PdhAddEnglishCounterW": [P, w.LPCWSTR, ctypes.c_size_t, P],
            "PdhCollectQueryData": [P],
            "PdhGetFormattedCounterArrayW": [P, w.DWORD, P, P, P],
            "PdhCloseQuery": [P],
        }
        for name, args in signatures.items():
            fn = getattr(self.pdh, name)
            fn.argtypes, fn.restype = args, ctypes.c_uint32
        if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
            return
        if self.pdh.PdhAddEnglishCounterW(self.query, self.path, 0, ctypes.byref(self.counter)) != 0:
            self.close()

    def sample(self) -> float | None:
        ct, w = self.ct, self.w
        if not self.query.value or self.pdh.PdhCollectQueryData(self.query) != 0:
            return None
        if not self.primed:
            self.primed = True
            return None

        size, count = w.DWORD(), w.DWORD()
        more_data, fmt = 0x800007D2, 0x00000200 | 0x00008000  # PDH_MORE_DATA, DOUBLE | NOCAP100
        get = self.pdh.PdhGetFormattedCounterArrayW
        if get(self.counter, fmt, ct.byref(size), ct.byref(count), None) != more_data or not size.value:
            return None
        for _ in range(2):  # topology có thể đổi giữa lần hỏi kích thước và lần đọc
            buffer = ct.create_string_buffer(size.value)
            status = get(self.counter, fmt, ct.byref(size), ct.byref(count), buffer)
            if status == more_data:
                continue
            if status != 0:
                return None
            items = ct.cast(buffer, ct.POINTER(self.Item))
            return self.aggregate((items[i].name, items[i].value.status, items[i].value.value)
                                  for i in range(count.value))
        return None

    def close(self) -> None:
        if self.query.value:
            self.pdh.PdhCloseQuery(self.query)
            self.query = self.ct.c_void_p()


class ActualFrequency(PdhCounter):
    path = r"\Processor Information(*)\Actual Frequency"
    aggregate = staticmethod(aggregate_actual_frequency)


class PackagePower(PdhCounter):
    path = r"\Energy Meter(*)\Power"
    aggregate = staticmethod(package_watts)


class PackageTemperature(PdhCounter):
    path = r"\EsifDeviceInformation(*)\Temperature"
    aggregate = staticmethod(package_celsius)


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
        "GdipClosePathFigure": [P], "GdipDeletePath": [P], "GdipFillPath": [P, P, P], "GdipDrawPath": [P, P, P], "GdipDrawLine": [P, P, F, F, F, F],
        "GdipCreateFontFamilyFromName": [W, P, P], "GdipCreateFont": [P, F, I, I, P], "GdipDeleteFont": [P],
        "GdipDeleteFontFamily": [P], "GdipCreateStringFormat": [I, I, P], "GdipSetStringFormatAlign": [P, I],
        "GdipSetStringFormatLineAlign": [P, I], "GdipDeleteStringFormat": [P], "GdipDrawString": [P, W, I, P, P, P, P],
        "GdipMeasureString": [P, W, I, P, P, P, P, P, P],
        "GdipSetStringFormatTrimming": [P, I],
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

    # Chỉ một bản widget mỗi phiên đăng nhập: bản thứ hai thoát ngay thay vì vẽ chồng và gọi WSL gấp đôi.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = P
    kernel.CreateMutexW.argtypes = [P, w.BOOL, w.LPCWSTR]
    single_instance = kernel.CreateMutexW(None, False, "Local\\DevqWidget")
    if not single_instance or ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return 0

    try:  # sắc nét trên màn hình có tỉ lệ phóng: tự xử lý DPI thay vì để Windows phóng bitmap
        u.SetProcessDpiAwarenessContext(P(-4))  # PER_MONITOR_AWARE_V2
        scale = u.GetDpiForSystem() / 96
    except (AttributeError, OSError):
        scale = 1.0

    def px(value: float) -> int:
        return max(1, round(value * scale))

    height, gap = px(config["size"]), px(4)
    widths = [px(136), px(82)]  # CPU (% / W / °C), RAM
    width = sum(widths) + gap
    state = {"cpu": None, "times": None, "mem": None, "pos": (0, 0),
             "mhz": None, "watts": None, "celsius": None,
             "light": False, "bg": None}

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
    gp.GdipCreateStringFormat(0x1000 | 0x4000, 0, ctypes.byref(fmt))  # NoWrap | NoClip
    gp.GdipSetStringFormatTrimming(fmt, 0)  # không bỏ bớt ký tự khi chữ chạm mép cột: số liệu luôn hiện đủ
    gp.GdipSetStringFormatAlign(fmt, 1)  # giữa theo chiều ngang
    gp.GdipSetStringFormatLineAlign(fmt, 1)  # giữa theo chiều dọc
    title_font, value_font = P(), P()
    gp.GdipCreateFont(family, F(height * 0.24), 1, 2, ctypes.byref(title_font))  # bold, pixel
    gp.GdipCreateFont(family, F(height * 0.44), 1, 2, ctypes.byref(value_font))

    def label(value, font, rgb, x, y, wd, ht, glow=None, *, font_size, style, emboss=False):
        # Font theo chiều cao nhưng ô có bề rộng cố định: đo để chuỗi dài không tràn qua ô kế tiếp.
        bounds, layout = (F * 4)(), (F * 4)(0, 0, 10000, ht)
        gp.GdipMeasureString(gfx, value, -1, font, layout, fmt, bounds, None, None)
        fitted = P()
        usable = max(1.0, wd - 4 * scale)
        if bounds[2] > usable:
            gp.GdipCreateFont(family, F(font_size * usable / bounds[2]), style, 2, ctypes.byref(fitted))
        actual = fitted if fitted.value else font
        if glow:  # quầng sáng quanh chữ: chữ đậm màu vẫn tách khỏi cảnh, kể cả cảnh tối (biển, rừng)
            for reach, alpha in ((max(1.0, scale * 1.6), 34), (max(1.0, scale * 0.8), 96)):
                halo = solid(glow, alpha)
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-0.7, -0.7), (0.7, -0.7), (-0.7, 0.7), (0.7, 0.7)):
                    gp.GdipDrawString(gfx, value, -1, actual, (F * 4)(x + dx * reach, y + dy * reach, wd, ht), fmt, halo)
                gp.GdipDeleteBrush(halo)
        if emboss:
            # Bóng ngay dưới và ánh sáng ngay trên số tạo cạnh nổi mà không đổi màu biểu thị mức tải.
            for dy, color, alpha in ((max(0.7, scale * 0.65), (0, 0, 0), 125),
                                     (-max(0.5, scale * 0.35), (255, 255, 255), 105)):
                layer = solid(color, alpha)
                gp.GdipDrawString(gfx, value, -1, actual, (F * 4)(x, y + dy, wd, ht), fmt, layer)
                gp.GdipDeleteBrush(layer)
        brush, rect = solid(rgb), (F * 4)(x, y, wd, ht)
        gp.GdipDrawString(gfx, value, -1, actual, rect, fmt, brush)
        gp.GdipDeleteBrush(brush)
        if fitted.value:
            gp.GdipDeleteFont(fitted)

    def render():
        # Cảnh thiên nhiên dùng kính sáng bán trong suốt; các lớp gờ vẫn nằm trong vùng nhận chuột của từng ô.
        clear = bool(panel and panel.enabled and panel.shown and not panel.paused)
        ink, glow = (panel.ink, panel.glow) if clear else (None, None)
        light = True if clear else state["light"]
        theme = THEMES[light]
        gp.GdipGraphicsClear(gfx, 0)
        x, radius, pad = 0.0, height * 0.18, height * 0.24
        cards = boxes(state["cpu"], light, state["mhz"], state["mem"])
        for card_index, (columns, cell) in enumerate(zip(cards, widths)):
            # Lớp dưới là cạnh dày của thẻ; lớp alpha 1 giữ cả mép trong vùng nhận chuột.
            hit = rounded(x + 0.5, 0.5, cell - 1, height - 1, radius)
            fill(hit, solid((0, 0, 0), 1))
            fill(hit, gradient(0, 0, 0, height, (26, 42, 52, 35 if light else 70),
                               (12, 22, 32, 115 if clear else 150)))
            gp.GdipDeletePath(hit)
            face_bottom = max(2.0, height * 0.075)
            card = rounded(x + 1, 0.5, cell - 2, height - face_bottom - 1, radius)
            if clear:
                # Kính mờ nhiều lớp tạo mặt nổi nhưng vẫn để cảnh phía sau hiện qua.
                fill(card, gradient(0, 0, 0, height, (255, 255, 255, 185), (214, 231, 237, 115)))
            else:
                fill(card, solid(state["bg"] or theme["bg"], 255 if state["bg"] else theme["bg_alpha"]))  # nền = màu taskbar
                fill(card, gradient(0, 0, 0, height, (255, 255, 255, 48 if not light else 80),
                                    (0, 0, 0, 32 if not light else 18)))
            if clear:
                pen = P()
                gp.GdipCreatePen1(argb((255, 255, 255), 180), F(max(1.0, scale)), 2, ctypes.byref(pen))
                gp.GdipDrawPath(gfx, pen, card)
                gp.GdipDeletePen(pen)
            else:
                pen = P()
                gp.GdipCreatePen1(argb(theme["border"], theme["border_alpha"]), F(max(1.0, scale * 1.2)), 2,
                                  ctypes.byref(pen))
                gp.GdipDrawPath(gfx, pen, card)  # viền
                gp.GdipDeletePen(pen)
            gp.GdipDeletePath(card)
            # Vệt phản sáng ngắn nằm sát mép trên, tránh đè lên nhãn và số.
            shine = P()
            gp.GdipCreatePen1(argb((255, 255, 255), 135 if clear else 105 if not light else 165),
                              F(max(1.0, scale * 0.7)), 2, ctypes.byref(shine))
            gp.GdipDrawLine(gfx, shine, F(x + radius + 2), F(max(1.0, scale)),
                            F(x + cell - radius - 2), F(max(1.0, scale)))
            gp.GdipDeletePen(shine)
            column_w = cell / len(columns)
            for index, (title, value, rgb, fraction) in enumerate(columns):
                left = x + index * column_w
                if index and not clear:  # đường kẻ ngăn giữa hai cột
                    divider = P()
                    gp.GdipCreatePen1(argb(theme["border"], theme["border_alpha"] // 2), F(max(1.0, scale)), 2,
                                      ctypes.byref(divider))
                    gp.GdipDrawLine(gfx, divider, F(left), F(height * 0.16), F(left), F(height * 0.84))
                    gp.GdipDeletePen(divider)
                # Số cao ~0.72 em, tâm ở 0.54 → đỉnh số ≈ 0.38; tiêu đề đặt tâm ở trung điểm giữa đỉnh box (0) và đỉnh số.
                label(title, title_font, ink or theme["title"], left, height * 0.01, column_w, height * 0.36, glow,
                      font_size=height * 0.24, style=1, emboss=True)
                values = [(value, rgb)]
                if card_index == 0:
                    values = cpu_values(value, rgb, state["watts"], state["celsius"], theme)
                part_w = column_w / len(values)
                for part, (text, color) in enumerate(values):
                    if clear and color in (theme["grey"], theme["text"]):
                        color = ink
                    label(text, value_font, color, left + part * part_w, height * 0.34, part_w, height * 0.40, glow,
                          font_size=height * 0.44, style=1, emboss=True)
                bar_h, bar_y, bar_w = max(2.0, height * 0.09), height * 0.78, column_w - pad * 2
                track = rounded(left + pad, bar_y, bar_w, bar_h, bar_h / 2)
                # Rãnh lõm tối ở trên và sáng ở dưới làm thanh tải nổi rõ trên cả kính lẫn taskbar.
                fill(track, gradient(0, bar_y, 0, bar_y + bar_h, (12, 24, 34, 100 if clear else 90),
                                     (255, 255, 255, 145 if clear else 65)))
                gp.GdipDeletePath(track)
                if fraction is not None and fraction > 0:
                    span = max(bar_h, bar_w * fraction)
                    bar = rounded(left + pad, bar_y, span, bar_h, bar_h / 2)
                    highlight = tuple(min(255, c + 65) for c in rgb)
                    shadow = tuple(round(c * 0.72) for c in rgb)
                    fill(bar, gradient(0, bar_y, 0, bar_y + bar_h, (*highlight, 255), (*shadow, 255)))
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
        state["bar_top"] = r.top
        state["bar"] = (r.left, r.top, r.right, r.bottom)
        state["pos"] = (right - width - round(config["offsetX"] * scale),
                        r.top + (r.bottom - r.top - height) // 2 + round(config["offsetY"] * scale))

    stop, wake = threading.Event(), threading.Event()

    def worker():
        """Luồng nền: lấy dữ liệu mỗi `intervalSeconds` giây rồi báo luồng giao diện vẽ lại."""
        counters = {}
        try:
            for key, reader in (("mhz", ActualFrequency), ("watts", PackagePower), ("celsius", PackageTemperature)):
                try:
                    counters[key] = reader()
                except (OSError, AttributeError):
                    pass
            while not stop.is_set():
                started = time.monotonic()
                times = system_cpu_times()  # CPU, RAM, GHz là của Windows
                state["cpu"], state["times"] = cpu_busy(state["times"], times), times
                state["mem"] = system_memory()
                for key, counter in counters.items():
                    try:
                        state[key] = counter.sample()
                    except OSError:
                        state[key] = None
                if state["bg"] is None:  # chưa lấy được màu taskbar thì theo giao diện hệ thống
                    state["light"] = system_is_light()
                u.PostMessageW(hwnd, 0x8001, 0, 0)  # WM_APP + 1
                wake.wait(max(0.0, config["intervalSeconds"] - (time.monotonic() - started)))
                wake.clear()
        finally:
            for counter in counters.values():
                counter.close()

    g.GetPixel.argtypes = [P, I, I]
    g.GetPixel.restype = w.DWORD

    def sample_taskbar():
        """Màu taskbar thật (khớp cả khi taskbar đổi màu theo hình nền/màu nhấn).

        Lấy ở mép trên taskbar, bên trái widget, nơi biểu tượng ứng dụng không vẽ tới.
        """
        if "bar_top" not in state:
            return None
        x, y = state["pos"][0] - px(6), state["bar_top"] + px(3)
        if x < 0:
            return None
        dc = u.GetDC(None)
        value = g.GetPixel(dc, x, y)
        u.ReleaseDC(None, dc)
        return None if value == 0xFFFFFFFF else (value & 0xFF, value >> 8 & 0xFF, value >> 16 & 0xFF)

    def refresh():
        place()
        # Lớp phủ cảnh che màu taskbar trên màn hình: lấy màu nền từ ảnh chụp riêng taskbar của nó.
        state["bg"] = (panel.taskbar_color if panel else None) or sample_taskbar() or state["bg"]
        if state["bg"]:
            state["light"] = is_light(state["bg"])
        render()
        u.SetWindowPos(hwnd, w.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)  # giữ trên cùng
        if panel and "bar" in state:
            panel.place(state["bar"], state["light"])

    def menu():
        pop = u.CreatePopupMenu()
        u.AppendMenuW(pop, 0, 1, "Làm mới")
        if panel:
            if panel.enabled:
                u.AppendMenuW(pop, 0, 3, f"Đổi cảnh (đang: {panel.scene_title()})")
            u.AppendMenuW(pop, 0, 4, "Tắt cảnh thiên nhiên" if panel.enabled else "Bật cảnh thiên nhiên")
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
        elif choice == 3:
            panel.next_scene()
        elif choice == 4:
            panel.toggle()
            refresh()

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
    panel = None
    if config["nature"]:
        try:  # cảnh thiên nhiên là phần trang trí: lỗi ở đó không được làm hỏng hai ô số liệu
            nature = load_nature()
            panel = nature.Panel(config, scale, hwnd) if nature else None
        except Exception:
            panel = None
    refresh()
    threading.Thread(target=worker, daemon=True).start()
    msg = w.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    stop.set()
    wake.set()
    if panel:
        panel.close()
    gp.GdipDeleteGraphics(gfx)
    gp.GdipDisposeImage(bitmap)
    gp.GdiplusShutdown(token.value)
    return 0


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "DevqWidget"
INSTALLED_NAME = "taskbar_widget.py"


def default_dest() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / NAME


def pythonw_path() -> str:
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return str(candidate if candidate.is_file() else sys.executable)


def run_command(dest: Path, pythonw: str) -> str:
    return f'"{pythonw}" "{dest / INSTALLED_NAME}"'


class WinRegistry:  # pragma: no cover - chỉ có trên Windows
    """Khoá Run của người dùng hiện tại."""

    def get(self, name: str) -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    def set(self, name: str, value: str) -> None:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
            return True
        except OSError:
            return False


def stop_running() -> bool:  # pragma: no cover - chỉ có trên Windows
    """Đóng widget đang chạy (nếu có) bằng WM_CLOSE."""
    import ctypes
    from ctypes import wintypes as w
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = w.HWND
    user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    handle = user32.FindWindowW("DevqWidget", None)
    if handle:
        user32.PostMessageW(handle, 0x0010, 0, 0)
    return bool(handle)


def wait_stopped(seconds: float = 5.0) -> bool:  # pragma: no cover - chỉ có trên Windows
    """Chờ widget cũ thoát hẳn (bản mới có khoá một-bản-duy-nhất, mở sớm sẽ tự thoát)."""
    import ctypes
    import time
    from ctypes import wintypes as w
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = w.HWND
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not user32.FindWindowW("DevqWidget", None):
            return True
        time.sleep(0.1)
    return False


def start(dest: Path, pythonw: str) -> None:  # pragma: no cover - chỉ có trên Windows
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
    subprocess.Popen([pythonw, str(dest / INSTALLED_NAME)], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install(dest: Path, registry, pythonw: str, source: Path | None = None, reset_config: bool = False) -> str:
    """Chép chính file này sang `dest`, tạo config.json mặc định nếu chưa có, rồi bật tự khởi động."""
    source = (source or Path(__file__)).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / INSTALLED_NAME
    if not target.exists() or not source.samefile(target):  # chạy từ chính bản đã cài thì không cần chép
        shutil.copyfile(source, target)
    nature, nature_target = source.with_name(NATURE_FILE), dest / NATURE_FILE
    if nature.is_file() and (not nature_target.exists() or not nature.samefile(nature_target)):
        shutil.copyfile(nature, nature_target)  # cảnh thiên nhiên: widget nạp file này từ cùng thư mục
    config = dest / "config.json"
    if reset_config or not config.exists():
        config.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
    command = run_command(dest, pythonw)
    registry.set(NAME, command)
    return command


def uninstall(dest: Path, registry, purge: bool = False) -> tuple[bool, bool]:
    """Trả về (đã xoá khoá Run, đã xoá thư mục)."""
    removed_key = registry.delete(NAME)
    removed_dir = False
    if purge and dest.is_dir():
        shutil.rmtree(dest)
        removed_dir = True
    return removed_key, removed_dir


def status(dest: Path, registry) -> dict:
    return {"files": (dest / INSTALLED_NAME).is_file(), "config": (dest / "config.json").is_file(),
            "autostart": registry.get(NAME)}


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m devqueue", description="Widget taskbar Windows: CPU và RAM.")
    sub = parser.add_subparsers(dest="action")
    add = sub.add_parser("install", help="chép widget sang %%LOCALAPPDATA%% và bật tự khởi động")
    add.add_argument("--start", action="store_true", help="chạy widget ngay sau khi cài")
    add.add_argument("--reset-config", action="store_true", help="ghi đè config.json đã cài bằng giá trị mặc định")
    sub.add_parser("status", help="xem trạng thái cài đặt")
    remove = sub.add_parser("uninstall", help="thoát widget và tắt tự khởi động")
    remove.add_argument("--purge", action="store_true", help="xoá cả thư mục đã cài (gồm config.json)")
    runner = sub.add_parser("run", help="(Windows) chạy widget trong tiến trình này")
    runner.add_argument("config", nargs="?", type=Path, help="đường dẫn config.json (mặc định: cạnh file widget)")
    args = parser.parse_args(argv)
    if args.action is None:  # không đối số: autostart gọi `pythonw widget.py`
        args = parser.parse_args(["run"])
    return args


def forward(argv: list[str], *, which=shutil.which, runner=subprocess.run) -> int:
    """Từ WSL: chạy cùng lệnh bằng Python của Windows (qua interop), vì registry và taskbar nằm ở Windows."""
    python = which("python.exe")
    if not python:
        print("widget: không tìm thấy python.exe của Windows trong PATH của WSL. "
              "Cài Python cho Windows hoặc chạy lệnh này từ PowerShell.", file=sys.stderr)
        return 1
    try:
        windows_path = runner(["wslpath", "-w", str(Path(__file__).resolve())], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        print(f"widget: không đổi được đường dẫn sang Windows ({error}).", file=sys.stderr)
        return 1
    return runner([python, windows_path, *argv]).returncode


def cli(argv: list[str], *, windows: bool | None = None, registry=None, dest: Path | None = None,
        pythonw: str | None = None, stop=stop_running, wait=wait_stopped, launch=start, runner=None,
        forwarder=forward) -> int:
    """Điểm vào chung cho `python -m devqueue ...` và `python widget.py ...`. Các tham số còn lại để test thay thế."""
    args = parse_args(argv)
    if windows is None:
        windows = sys.platform == "win32"
    if not windows:
        if args.action == "run":
            print("widget: `run` chỉ chạy trên Windows; dùng `python3 -m devqueue install --start`.", file=sys.stderr)
            return 2
        return forwarder(argv)
    dest, pythonw = dest or default_dest(), pythonw or pythonw_path()
    if args.action == "run":
        return (runner or run)(load_config(args.config or Path(__file__).with_name("config.json")))
    if args.action == "install":
        stopped = stop()  # đóng bản cũ để ghi đè được file
        if stopped:
            wait()
        command = install(dest, registry, pythonw, reset_config=args.reset_config)
        print(f"Đã cài vào {dest}\nTự khởi động: {command}")
        if args.start or stopped:
            launch(dest, pythonw)
            print("Đã chạy widget.")
    elif args.action == "uninstall":
        if stop():
            wait()
        removed_key, removed_dir = uninstall(dest, registry, args.purge)
        print(f"Khoá tự khởi động: {'đã xoá' if removed_key else 'không có'}; "
              f"thư mục cài: {'đã xoá' if removed_dir else 'giữ nguyên'}")
    else:
        info = status(dest, registry)
        print(f"Thư mục {dest}: {'có' if info['files'] else 'chưa có'} widget, "
              f"{'có' if info['config'] else 'chưa có'} config\nTự khởi động: {info['autostart'] or 'tắt'}")
    return 0


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - lối vào khi chạy file trực tiếp
    return cli(sys.argv[1:] if argv is None else argv, registry=WinRegistry() if sys.platform == "win32" else None)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
